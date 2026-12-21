"""Analyzes a repository's modules into their workspaces."""

import gc
import json
import os
import shutil
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from xml.etree.ElementTree import ParseError

from sextant.api.child_process import ScannedInChild, in_child
from sextant.api.errors import ConfigurationError, DetectionError, SextantError
from sextant.api.layout import (
    modules_json_path,
    remove_module_results,
    remove_other_layout,
    workspace_dir_of,
)
from sextant.api.memory import PeakWatch, Shares, shares_of
from sextant.api.module_identity import catalog_hash, commit_of
from sextant.api.results import AnalyzeOptions, AnalyzeResult, ModuleOutcome
from sextant.api.rows import rows_of
from sextant.application.ports.detector import (
    Detector,
    ModuleModel,
    RepositoryModel,
    detect_repository,
    select_detector,
)
from sextant.application.ports.progress import NullProgress, Progress
from sextant.application.ports.scanner import Scanner, select_scanner
from sextant.application.ports.selection import NoAdapterError
from sextant.application.stages.analyze import Adapters, AnalyzeChoices
from sextant.application.stages.analyze import AnalyzeResult as _StageAnalyzeResult
from sextant.application.stages.analyze import analyze as _analyze_stage
from sextant.domain.facts import DeclaredShapeFact, EmbeddedDescriptorFact
from sextant.egress.render.metadata import METADATA_READS, write_metadata
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.detect.gradle import GradleDetector
from sextant.ingress.detect.maven import MavenDetector
from sextant.ingress.detect.python import PythonDetector
from sextant.ingress.detect.sextant_config import SextantConfigError
from sextant.ingress.extract.jvm.generated_naming import JvmGeneratedNaming
from sextant.ingress.extract.jvm.scanner import AsmScanner
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.ingress.interpret.descriptors import interpret_descriptors
from sextant.ingress.read.registry import READERS
from sextant.resources import catalogs_dir, code_identity, extractor_jar
from sextant.storage.duckdb.workspace import DuckDbOutOfMemory, DuckDbWorkspace, load_into


class FirstAccepting:
    """Detectors of one language, of which one reads a repository: the first that accepts
    it (`select_detector`). Ruling R32: `detect_repository` runs every detector, so two
    builds of one language in one folder (a `pom.xml` beside a `build.gradle`) would both
    run, and the second's failure or a clashing id would refuse what one build read before.
    Grouped, they keep the registry's order as the statement of which is authoritative,
    exactly as before detectors of other languages were added."""

    def __init__(self, *detectors: Detector) -> None:
        self.detectors = detectors

    def accepts(self, path: Path) -> bool:
        return any(detector.accepts(path) for detector in self.detectors)

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        return select_detector(self.detectors, path).detect(path, allow_resolve=allow_resolve)


# The one real `Detector` registry (2M Task 2 review): a future detector
# added to only one of two hand-kept lists would send the other path to
# `detect_repository`'s own uncaught `NoAdapterError`. Every detector that `accepts()`
# is run and the modules are merged, so order only sets the order of the modules. The JVM
# builds are one choice (ruling R32): order is precedence among them (`select_detector`
# picks the first that `accepts()`): Maven before Gradle, as before Python was added.
_DETECTORS: list[Detector] = [
    FirstAccepting(MavenDetector(), GradleDetector()),
    PythonDetector(),
]


def _root_relative(root: Path, target: Path) -> str:
    """`target`, spelled relative to `root` (2M Task 2 fix round 1, F5) —
    `os.path.relpath`, never `Path.relative_to`: a `<module>` may climb OUT
    of the aggregator's own directory, and `relative_to` refuses anything
    that is not a strict descendant. Both resolved first, so the spelling
    is the SAME regardless of whether `root`/`target` reached here as
    relative or absolute strings."""
    return os.path.relpath(target.resolve(), start=root.resolve())


def _skip_reason(module: ModuleModel) -> str | None:
    """Why a module is skip-listed rather than analyzed, or `None` when it
    should be analyzed (2M design §2, amended by the 2026-09-04 user ruling).

    **A leaf `<packaging>pom</packaging>` is now the only skip**, and it is
    not a judgement about the module's purpose: Maven's own declaration that
    the module produces no jar means there is provably nothing to scan. The
    former `kind == "library"` skip is gone with the publishing inference that
    fed it (see `gradle_model._classify`) — no detector returns `library`
    any more. Everything with code is analyzed, `undetermined` included: a
    module nothing references simply yields facts nobody links to, which
    costs a little time and risks nothing, while skipping one that IS
    referenced loses its outbound clients and shapes entirely."""
    # First, because the build tool's own words say WHY (Android design M5): a module
    # that was not built also has no classes, and the rules below would give only that.
    if module.build_failure is not None:
        return module.build_failure
    # Next, for the same reason: the detector's own words for a module that was built and
    # holds nothing to read say more than its packaging (Android outbound Task 7).
    if module.skip_reason is not None:
        return module.skip_reason
    if module.packaging == "pom":
        return "packaging is pom"
    # The same evidence in another build's words (OI-273 fix round 1): no source root on
    # disk and no compiled output on disk is provably nothing to scan. A Gradle build that
    # applies a compiling plugin in `subprojects { }` gives a folder-only project
    # (`:services`, holding `:services:orders`) a classes directory it never creates;
    # analysed, it had no language and the refusal stopped the whole reactor. A module
    # WITH source and no classes is not this case: it is unbuilt, and stays refused.
    if not module.source_roots and not any(d.is_dir() for d in module.output_dirs):
        return "no source and no compiled classes: nothing to scan"
    # Classes in a language no registered scanner reads — an Akka/Pekko actor module, say
    # (OI-273 fix round 3). Asked here, BEFORE anything is written, of the same
    # registry and the same rule the scan stage selects by: the module is skipped with the
    # scanner choice's own words, and the reactor goes on to the modules it can read.
    try:
        select_scanner(_scanners(), module.languages)
    except NoAdapterError as refused:
        return str(refused)
    return None


def _scanners(shares: Shares | None = None) -> list[Scanner]:
    """The one scanner registry: what the scan stage chooses from, and what `_skip_reason`
    asks before a module is analysed, so the two can never disagree."""
    if shares is None:
        return [AsmScanner(extractor_jar), PythonScanner()]
    return [AsmScanner(extractor_jar, shares.extractor_heap_mb), ScannedInChild(PythonScanner())]


def _workspace(path: Path, shares: Shares | None) -> DuckDbWorkspace:
    if shares is None:
        return DuckDbWorkspace(path)
    return DuckDbWorkspace(
        path,
        shares.resolve_mb,
        load=lambda file, fact_root: in_child(load_into, file, fact_root, shares.load_mb),
        cached_rows=shares.cached_rows,
    )


def _module_json_row(outcome: ModuleOutcome) -> dict[str, object]:
    """One `modules.json` row — the five keys the CLI's own `_module_row`
    wrote, and `results`, the one key the user approved adding (Android
    design M6): the module's results folder, relative to the repository root,
    on every row. `endpoints` is not one of them, since it never was."""
    return {
        "dir": outcome.dir,
        "module_id": outcome.module_id,
        "kind": outcome.kind,
        "analyzed": outcome.analyzed,
        "skip_reason": outcome.skip_reason,
        "results": outcome.results,
    }


class _KnownModuleDetector:
    """Adapts one already-detected `ModuleModel` back into the `Detector`
    Protocol, so the stage's own internal `select_detector(...).detect(path)`
    call (M00's "one module, one workspace, one command" contract) is
    satisfied from data the caller already has, rather than invoking the
    real detector a second time (2M Task 2 review's hard gate)."""

    def __init__(self, module: ModuleModel, notes: tuple[str, ...]) -> None:
        self._module = module
        self._notes = notes

    def accepts(self, path: Path) -> bool:
        return True

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        return RepositoryModel(root=self._module.root, modules=(self._module,), notes=self._notes)


class _JvmDescriptorInterpreter:
    """The `DescriptorInterpreter` port, adapted: binds the JVM's own
    generated-class naming — constructed only here, per ARCHITECTURE §10's
    JVM-confinement rule — into `interpret_descriptors`."""

    def __init__(self) -> None:
        self._naming = JvmGeneratedNaming()

    def interpret(
        self, descriptors: Sequence[EmbeddedDescriptorFact]
    ) -> tuple[list[DeclaredShapeFact], list[str]]:
        return interpret_descriptors(descriptors, self._naming)


# The garbage collector's thresholds while a module is analysed (plan 2 task 9b): a young
# collection every 10,000 net allocations rather than 2,000, and a full one at most every 100
# middle collections rather than 10. The scan and the resolve each build a heap of millions of
# objects that live to the end of the stage (library syntax trees, facts, the value index), so
# at the defaults the collector walked that heap again and again and found almost nothing to
# free: on polar 31 full collections took about 12 s of a 65 s run, and those in the resolve
# freed nothing. Measured there: 65.1 s to 56.0 s, the peak memory the same (4.1 GB). When the
# collector runs never changes what it frees, so no output moves.
_ANALYZE_GC_THRESHOLDS = (10_000, 10, 100)


@contextmanager
def _fewer_collections() -> Iterator[None]:
    """The analysis's collector thresholds (`_ANALYZE_GC_THRESHOLDS`), and the caller's back
    after it, however it ends."""
    before = gc.get_threshold()
    gc.set_threshold(*_ANALYZE_GC_THRESHOLDS)
    try:
        yield
    finally:
        gc.set_threshold(*before)


def _run_analyze(
    path: Path,
    module: ModuleModel,
    notes: tuple[str, ...],
    workspace_dir: Path,
    options: AnalyzeOptions,
    progress_factory: Callable[[], AbstractContextManager[Progress]] | None,
    ignore_root: Path | None = None,
) -> _StageAnalyzeResult:
    """One module, analyzed into one workspace (`workspace_dir`, whatever
    `options` asked for), and its `metadata.json`
    written — the body every `analyze` invocation shares, whether `path` is
    a single-module root or one module inside a just-walked reactor.

    `ignore_root` is the root a `.sextantignore` sits at and every pattern in
    it is written against (D04 §3, `A-M16`). It is the module's own root for a
    single-module repository — where the two coincide, which is the case D04
    describes — and the REACTOR root for a submodule, which is the case that
    was wrong: a reactor-root ignore file reached no submodule at all, and a
    pattern written relative to the reactor root would not have matched if it
    had. Defaulted to `path` so every existing caller is unchanged."""
    render_dir = workspace_dir / "render"
    if render_dir.is_dir():
        shutil.rmtree(render_dir)
    # The stamp vouches for a COMPLETE analysis, so it goes before the first write: a
    # re-analyze killed mid-run must leave a workspace the read gate refuses, never a
    # half-rewritten one the first run's surviving stamp would pass off as current.
    (workspace_dir / "metadata.json").unlink(missing_ok=True)
    factory = progress_factory or (lambda: nullcontext(NullProgress()))
    shares = None if options.memory_limit_mb is None else shares_of(options.memory_limit_mb)
    workspace = _workspace(workspace_dir / "workspace.duckdb", shares)
    try:
        with factory() as progress, _fewer_collections():
            result = _analyzed(
                path,
                workspace,
                workspace_dir,
                progress,
                [_KnownModuleDetector(module, notes)],
                _scanners(shares),
                options,
                ignore_root or path,
            )
        write_metadata(
            workspace_dir / "metadata.json",
            result,
            rows_of(workspace, METADATA_READS),
            commit_of(path),
            # Recorded here, where the catalogs this run used are in hand; `export` copies it.
            catalog_hash=catalog_hash(catalogs_dir()),
        )
    finally:
        workspace.close()
    return result


def _analyzed(
    path: Path,
    workspace: DuckDbWorkspace,
    workspace_dir: Path,
    progress: Progress,
    detectors: Sequence[Detector],
    scanners: Sequence[Scanner],
    options: AnalyzeOptions,
    ignore_root: Path,
) -> _StageAnalyzeResult:
    """`analyze`, with the one failure a USER caused turned into the message
    a user reads: a malformed `.sextant.yml` is Sextant's own input written
    wrong (D04 §2a's refusal)."""
    try:
        return _analyze_stage(
            path=path,
            workspace=workspace,
            adapters=Adapters(
                detectors=detectors,
                scanners=scanners,
                catalogs=YamlCatalogSource(catalogs_dir()),
                readers=READERS,
                interpret=_JvmDescriptorInterpreter(),
            ),
            fact_root=workspace_dir / "facts",
            progress=progress,
            choices=AnalyzeChoices(
                allow_resolve=options.allow_resolve,
                shadow=options.shadow,
                ignore_root=ignore_root,
                # What the resolve reads that the stage cannot see (OI-325): the catalogs, as
                # `metadata.json` records them, and Sextant's own code.
                resolve_inputs=f"{catalog_hash(catalogs_dir())} {code_identity()}",
            ),
        )
    except SextantConfigError as refused:
        raise ConfigurationError(str(refused)) from refused
    except DuckDbOutOfMemory as exhausted:
        if options.memory_limit_mb is None:
            raise
        raise SextantError(
            f"DuckDB ran out of memory under --memory-limit {options.memory_limit_mb}. "
            "A larger --memory-limit avoids this."
        ) from exhausted


def _analyze_reactor(
    path: Path,
    model: RepositoryModel,
    options: AnalyzeOptions,
    progress_factory: Callable[[], AbstractContextManager[Progress]] | None,
    on_module: Callable[[str], None] | None,
    peaks: PeakWatch | None = None,
) -> tuple[ModuleOutcome, ...]:
    """Every module a just-walked reactor named that is not KNOWN not to be
    a service, each analyzed into its own `<module-dir>/.sextant` workspace
    exactly as a single-module run would (2M design §2). `modules.json` then
    names every module found, analyzed or not. One failing module fails
    loudly and stops the walk: `modules.json` is written only once every
    module that was going to be analyzed has been, and any STALE inventory
    from a PRIOR run is removed at the start. A skipped module's own results
    from a PRIOR run are removed too, so nothing reads them as current."""
    modules_path = modules_json_path(path)
    modules_path.unlink(missing_ok=True)

    outcomes: list[ModuleOutcome] = []
    for module in model.modules:
        relative_dir = _root_relative(path, module.root)
        # Several modules can come from one folder (Android design M6), so each row names
        # its results folder, a skipped module's too.
        workspace_dir = workspace_dir_of(module.root, None, module.results_name)
        results = Path(_root_relative(path, workspace_dir)).as_posix()
        reason = _skip_reason(module)
        if reason is not None:
            # The results an earlier run left are not this run's (Android design M5): a
            # part that now fails to build must not be read as analysed.
            remove_module_results(workspace_dir)
            if on_module is not None:
                on_module(f"skipped {relative_dir} ({module.module_id}): {reason}")
            outcomes.append(
                ModuleOutcome(
                    relative_dir, module.module_id, module.kind, False, reason, None, results
                )
            )
            continue
        remove_other_layout(module.root, module.results_name)
        try:
            stage_result = _run_analyze(
                module.root,
                module,
                model.notes,
                workspace_dir,
                options,
                peaks.watching(module.module_id, progress_factory) if peaks else progress_factory,
                # `A-M16`: the reactor root, not the submodule's. D04 §3 is
                # emphatic — "One file, at the repository root, and every
                # pattern in it is matched against a path made relative to
                # THAT root" — and loading at `module.root` meant a
                # reactor-root `.sextantignore` reached no submodule at all.
                ignore_root=path,
            )
        except Exception as failure:  # deliberately broad, see below
            # A batch run's own failure must name WHICH module failed — left
            # uncaught, the module's own exception would read as this
            # command crashing rather than as that module's analysis
            # failing, with no way to tell which of several modules it was.
            raise DetectionError(
                f"{relative_dir} ({module.module_id}) failed to analyze: {failure}"
            ) from failure
        if peaks is not None:
            peaks.look(module.module_id, "metadata")
        endpoints = stage_result.report.endpoint_count
        if on_module is not None:
            # A reactor walk records shadow rows PER MODULE, into each module's own
            # workspace, so a single number on the `AnalyzeResult` could not name them —
            # this line can, and it is the only place a reader learns a submodule recorded
            # anything at all. Appended ONLY under `--shadow`, so the ordinary line is
            # exactly what it has always been.
            recorded = (
                f", {stage_result.report.value_resolutions} shadow rows" if options.shadow else ""
            )
            on_module(
                f"analyzed {relative_dir} ({module.module_id}): {endpoints} endpoints{recorded}"
            )
        outcomes.append(
            ModuleOutcome(
                relative_dir, module.module_id, module.kind, True, None, endpoints, results
            )
        )

    outcomes.sort(key=lambda outcome: outcome.dir)
    modules_path.parent.mkdir(parents=True, exist_ok=True)
    modules_path.write_text(
        json.dumps({"modules": [_module_json_row(o) for o in outcomes]}, indent=2) + "\n",
        encoding="utf-8",
    )
    return tuple(outcomes)


def analyze_with_progress(
    path: Path,
    *,
    workspace_dir: Path | None,
    allow_resolve: bool,
    progress_factory: Callable[[], AbstractContextManager[Progress]] | None = None,
    on_module: Callable[[str], None] | None = None,
    # Spec 2026-09-22 §7a: the CLI's `--shadow`, carried to `resolve` and read
    # nowhere else. It adds one pass that writes one table nothing reads, and
    # moves no row in `endpoints`, `endpoint_metadata` or `shapes`.
    shadow: bool = False,
    # OI-493: the CLI's `--memory-limit`, split once by `shares_of` where each lever is built.
    memory_limit_mb: int | None = None,
) -> tuple[AnalyzeResult, bool]:
    """`analyze`'s own composition, shared by the public `analyze()` and
    `cli/app.py`'s `module_analyze`. Returns `(result, multi_module)` —
    `multi_module` is not part of the public `AnalyzeResult` (the facade
    treats a single module and a one-child reactor identically), but the
    CLI's own thin wrapper still needs it to pick its two different print
    formats, the one difference between the CLI's and the library's own
    idea of "done"."""
    # Absolute from here on: a detector runs the project's own build tool with the
    # project as its working directory (`./gradlew`), and a relative path typed at the
    # CLI names nothing from there (OI-273 round 2).
    path = path.absolute()
    options = AnalyzeOptions(
        allow_resolve=allow_resolve,
        shadow=shadow,
        workspace_dir=workspace_dir,
        memory_limit_mb=memory_limit_mb,
    )
    if memory_limit_mb is not None:
        shares_of(memory_limit_mb)  # refuses one that is too small, before anything runs
    # Detection runs FIRST, before anything below creates so much as a
    # directory (2M design §2): a refused detection must be discovered
    # ahead of any workspace write, or a repository Sextant cannot analyze
    # would still leave one behind.
    try:
        model = detect_repository(_DETECTORS, path, allow_resolve=allow_resolve)
    except (SextantConfigError, ValueError, ParseError) as refused:
        raise DetectionError(str(refused)) from refused

    peaks = None if memory_limit_mb is None else PeakWatch(memory_limit_mb)
    if model.multi_module:
        # `--workspace` names ONE module's workspace (M00); a multi-module
        # root has no single workspace of its own to name.
        if workspace_dir is not None:
            raise DetectionError(
                f"{path} is a multi-module root — --workspace is refused there; it names "
                "one module's workspace, and every module here gets its own"
            )
        modules = _analyze_reactor(
            path,
            model,
            options,
            progress_factory,
            on_module,
            peaks,
        )
        warning = None if peaks is None else peaks.warning()
        return AnalyzeResult(modules=modules, memory_warning=warning), True

    module = model.modules[0]
    # The reactor's skip, stated for a single module too (OI-273 fix rounds 2 and 3): there
    # is no other module to go on to, so it is a refusal naming the reason — never a
    # traceback out of the scanner choice, and asked before anything is written, so no
    # workspace is left behind without its `metadata.json`.
    reason = _skip_reason(module)
    if reason is not None:
        raise DetectionError(f"{path} ({module.module_id}) is not analyzed: {reason}")
    resolved_workspace_dir = workspace_dir_of(path, workspace_dir, module.results_name)
    if workspace_dir is None:
        remove_other_layout(path, module.results_name)
    stage_result = _run_analyze(
        path,
        module,
        model.notes,
        resolved_workspace_dir,
        options,
        peaks.watching(module.module_id, progress_factory) if peaks else progress_factory,
    )
    if peaks is not None:
        peaks.look(module.module_id, "metadata")
    outcome = ModuleOutcome(
        dir=_root_relative(path, module.root),
        module_id=module.module_id,
        kind=module.kind,
        analyzed=True,
        skip_reason=None,
        endpoints=stage_result.report.endpoint_count,
    )
    return AnalyzeResult(
        modules=(outcome,),
        value_resolutions=stage_result.report.value_resolutions,
        memory_warning=None if peaks is None else peaks.warning(),
    ), False


def analyze(
    path: Path, *, allow_resolve: bool = False, options: AnalyzeOptions | None = None
) -> AnalyzeResult:
    """Analyzes `path` into its own `.sextant` workspace (or, for a
    multi-module root, every module it names into ITS own workspace) — the
    library equivalent of `sextant module analyze`. Silent: no progress is
    printed anywhere. Raises `DetectionError` where the CLI would refuse.

    `options` carries every knob; `allow_resolve` alone is the earlier form, kept for
    compatibility. Given both, with the flag set, it raises `ConfigurationError` rather
    than choose between them."""
    if options is None:
        options = AnalyzeOptions(allow_resolve=allow_resolve)
    elif allow_resolve:
        raise ConfigurationError(
            "analyze was given allow_resolve=True and an AnalyzeOptions — set "
            "allow_resolve on the options object alone"
        )
    result, _multi_module = analyze_with_progress(
        path,
        workspace_dir=options.workspace_dir,
        allow_resolve=options.allow_resolve,
        shadow=options.shadow,
        memory_limit_mb=options.memory_limit_mb,
    )
    return result
