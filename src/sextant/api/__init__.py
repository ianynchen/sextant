"""Sextant as a library (2N Task 5, spec §5b): the verbs the CLI's own
`module analyze`/`render`/`enrich`/`export`/`diff` commands are thin wrappers
over — `analyze`, `render`, `enrich`/`enrich_async`, `export`, `diff` — each a
plain, synchronous function returning a small frozen result object, never
printing anything and never raising `SystemExit`. `system_analyze` wraps
`system analyze`; `observability` (which boundary kinds an analysis could see)
and `query` (six module-scope questions about a symbol) have no command of
their own. Group H (spec 2026-10-22-boundary-vocabulary-and-diff, FR-21–FR-24)
added `diff`, `observability`, `query` and the two options objects,
`AnalyzeOptions` and `DiffOptions`.

**Built by extraction, not duplication.** Every composition that used to live
inline inside a `click` command body in `cli/app.py` — the reactor loop
`module analyze` walks, the tool-jail and door logic `module enrich`
composes, the read-back-and-reassemble `render`/`export` share — moved here,
its OWN observable behavior held fixed (nothing a `click` command printed
moved earlier or later, no message text changed), so `cli/app.py`'s own
commands could shrink to: parse flags, call one function below, translate a
`SextantError` into a `click.ClickException` carrying the SAME message, then
print the result. The existing CLI test suite, untouched, is the proof
(2M's own discipline, restated for this task): a refactor is safe when the
pins around it never moved. Fix round 1's own MAJOR-1 restored one such pin
this extraction had actually MOVED (a report `cli/app.py` used to print
before a later step could still fail, left printing only after that step —
see `_enrich`'s own docstring) — the claim above is the target this module
is now held to, not a claim that the first pass got there untested.

**The v1 contract, stated plainly:**

- **Synchronous.** `enrich_async` is the one exception (see below); every
  other verb blocks until its work is done and returns.
- **Quiet.** No progress callbacks, no `rich` console output — that stays a
  `cli`-only concern (`RichProgress`, injected into the CLI's own calls
  through the same `Progress` port `application.stages.analyze` already
  defines, never imported by this module).
- **Not thread-safe per module.** One workspace (`<module>/.sextant`) is one
  file tree; two calls against the same module at the same time are
  undefined, the same "one module, one workspace, one command" rule M00
  already states for the CLI.
- **Embedded `enrich` defaults to `auth="api-key"`.** The CLI's own default
  is `subscription` (a developer's logged-in machine); a library host is a
  service with no login to hand Tradewind, so the facade's own default is
  the opposite one, deliberately — see the module's own `enrich` docstring.

**`enrich_async`.** Task 4's own adapter review carried this forward
(ledgered there, implemented here): `TradewindAgent.run` is `asyncio.run`
wrapping the whole client/session/turn lifecycle, and `asyncio.run` raises
when called from a thread that already has a running event loop — exactly
the thread an async service's own request handler runs on. `enrich_async`
awaits the very same `enrich` composition, run on a worker thread
(`asyncio.to_thread`) — a thread with no event loop of its own, so the
adapter's own `asyncio.run` succeeds there — rather than re-driving Tradewind
through some second, parallel async code path this module would then have to
keep in sync with the sync one by hand. Calling the plain, synchronous
`enrich` FROM a running loop is left to fail exactly as it already does:
`TradewindAgent.run`'s own `except Exception` wraps `asyncio.run`'s
`RuntimeError` into an `EnrichmentAgentError`, which this module turns into
an `EnrichmentError` the same way every other agent failure becomes one — no
special-casing needed, and no `nest_asyncio` dependency added.

**`enrich_async`'s own two real costs (fix round 1, MODERATE-4) — neither
free, both worth stating plainly rather than leaving this read as pure
upside over the sync `enrich`.** First, `asyncio.to_thread` runs the call on
the default executor's own thread pool: one thread sits blocked for the
FULL duration of a real run — a live model call, potentially minutes — for
every concurrent `enrich_async` call, so a service issuing many at once can
exhaust that pool (sized by `ThreadPoolExecutor`'s own default,
`min(32, os.cpu_count() + 4)`) well before it exhausts anything else, and
every call queued behind a full pool simply waits. Second, it is not
cancellable in the way a native coroutine is: cancelling the `await` (a
timeout, a client disconnect) does not stop the underlying thread — Python
gives no API to interrupt one — so the worker keeps running to completion
regardless, including writing the overlay and both rendered documents to
disk, unseen by the caller that already gave up on it. Accepted for v1 as
stated (review round 1): the real fix is a native async entry point on the
`EnrichmentAgent` port itself (a `run_async` alongside `run`), ledgered as
future work, not this task's.

**The `SextantError` family.** The spec asks for "a typed `SextantError`
family", not naming the members — this module picks five, grouped by what a
caller could sensibly want to catch and retry or report differently, not one
subclass per refusal site:

- `DetectionError` — `analyze`'s own refusals: a detector could not read the
  repository (a malformed `pom.xml`, a `<modules>` cycle), a multi-module
  root was asked for a single `--workspace`, or one module inside a reactor
  walk failed (named, the walk stopped).
- `NotAnalyzedError` — `render`/`enrich`/`export`/`query`, pointed at a
  workspace `analyze` never wrote to, at a multi-module root instead of one of
  its modules, or at one whose recorded stamps say a different Sextant build
  derived it (D01 §7's re-derivation rule, enforced at the read gate); also
  `diff` and `observability`, given a path that is neither a workspace nor a
  bundle.
- `ConfigurationError` — Sextant's own on-disk artifacts written wrong: a
  malformed `.sextant.yml` (`redact:`, `enrich:`), a malformed
  `.sextant-enrichment.json` overlay, or a `redact:` rule that breaks a
  claim's own schema when rendering. Also a call this module cannot honour as
  asked: `query` naming a question that is not one of the six or a symbol the
  workspace does not hold, and `analyze` given both its flag and an options
  object.
- `EnrichmentError` — everything specific to `enrich`'s own run: the
  mutually-exclusive doors, a workspace with no rendered document, the tool
  jail's own setup, an unknown `--agent` name, a missing model, the agent's
  own construction or run failing, or an answer that will not validate.
- `DiffRefusedError` — `diff`'s own refusal to compare: a stamp absent on one
  side, a schema or vocabulary version that differs, two different modules, or
  a producer change (Sextant version, catalog hash, redaction rule set) the
  caller did not allow with `DiffOptions(allow_producer_change=True)`. The
  message names the stamps and both values.

Every one of these carries the exact string the CLI already prints for the
same refusal — this module raises it; `cli/app.py` is the only place that
still turns it into a `click.ClickException`.
"""

import gc
import json
import os
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any, cast
from xml.etree.ElementTree import ParseError

from sextant.api.boundary_diff import diff
from sextant.api.bundles import _export as _export
from sextant.api.bundles import export
from sextant.api.enrichment import _enrich as _enrich
from sextant.api.enrichment import enrich, enrich_async
from sextant.api.errors import (
    ConfigurationError,
    DetectionError,
    DiffRefusedError,
    EnrichmentError,
    NotAnalyzedError,
    SextantError,
)
from sextant.api.layout import (
    _modules_json_path,
    _remove_module_results,
    _remove_other_layout,
    _results_of,
    _stale_stamps,
    _workspace_dir_of,
)
from sextant.api.module_identity import _catalog_hash, _commit_of, _module_commit_of
from sextant.api.module_settings import _redactor_for
from sextant.api.observability_map import observability
from sextant.api.questions import QUESTIONS, query
from sextant.api.rendering import _render as _render
from sextant.api.rendering import render
from sextant.api.results import (
    AnalyzeOptions,
    AnalyzeResult,
    DiffOptions,
    DiffResult,
    EnrichResult,
    ExportResult,
    ModuleOutcome,
    RenderResult,
    SystemResult,
)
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
from sextant.application.stages.analyze import AnalyzeResult as _StageAnalyzeResult
from sextant.application.stages.analyze import analyze as _analyze_stage
from sextant.application.stitch import gateway_links as _gateway_links
from sextant.application.stitch import match as _match_links
from sextant.application.stitch import participants_of as _participants_of
from sextant.application.stitch import route_model as _route_model
from sextant.application.stitch import uncalled as _uncalled_endpoints
from sextant.application.stitch import with_registered_names as _with_registered_names
from sextant.application.stitch.links import Link
from sextant.domain.facts import DeclaredShapeFact, EmbeddedDescriptorFact
from sextant.egress.render.metadata import write_metadata
from sextant.egress.render.system import render_system_document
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
from sextant.storage.duckdb.workspace import (
    DuckDbOutOfMemory,
    DuckDbWorkspace,
    StaleParticipantError,
)

# The public names (structure refactor, Global Constraints).
__all__ = [
    "DEFAULT_ENVIRONMENT",
    "QUESTIONS",
    "AnalyzeOptions",
    "AnalyzeResult",
    "ConfigurationError",
    "DetectionError",
    "DiffOptions",
    "DiffRefusedError",
    "DiffResult",
    "EnrichResult",
    "EnrichmentError",
    "ExportResult",
    "FirstAccepting",
    "ModuleOutcome",
    "NotAnalyzedError",
    "RenderResult",
    "SextantError",
    "SystemResult",
    "analyze",
    "diff",
    "enrich",
    "enrich_async",
    "export",
    "observability",
    "query",
    "render",
    "system_analyze",
]


# --------------------------------------------------------------------------
# The composition root's own registries and helpers — moved from `cli/app.py`
# (2N Task 5): each one's own rationale, carried here as the docstring or
# comment it already had there — restated, not reinvented, and updated only
# where the refusal it raises changed shape (a typed `SextantError` now,
# never `click.ClickException` directly).
# --------------------------------------------------------------------------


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
    fed it (see `GradleDetector._classify`) — no detector returns `library`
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


# OI-493: the one split, measured 2026-11-20 — extraction (JVM) and the resolve peak do not
# overlap; the AST-cache share converts at the measured ~0.5 MiB mean parsed module (not fed, see `_scanners`). DuckDB
# gets at least 768 MiB: polar's `load_facts` fails below ~640 (608 fails, 640 completes,
# 2026-11-21) and a capped run must complete, so a small limit overshoots rather than errors.
def _memory_shares(limit_mb: int) -> tuple[int, int, int]:
    """(jvm_xmx_mb, duckdb_mb, ast_cache_entries)"""
    return limit_mb // 2, max(768, limit_mb // 4), max(32, (limit_mb // 4) * 2)


def _scanners(memory_limit_mb: int | None = None) -> list[Scanner]:
    """The one scanner registry: what the scan stage chooses from, and what `_skip_reason`
    asks before a module is analysed, so the two can never disagree."""
    if memory_limit_mb is None:
        return [AsmScanner(extractor_jar), PythonScanner()]
    jvm_mb = _memory_shares(memory_limit_mb)[0]
    # The cache share is not fed: it moved no peak on polar (2026-11-21, OI-493).
    return [AsmScanner(extractor_jar, jvm_mb), PythonScanner()]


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


# --------------------------------------------------------------------------
# analyze
# --------------------------------------------------------------------------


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
    allow_resolve: bool,
    progress_factory: Callable[[], AbstractContextManager[Progress]] | None,
    ignore_root: Path | None = None,
    shadow: bool = False,
    memory_limit_mb: int | None = None,
) -> _StageAnalyzeResult:
    """One module, analyzed into one workspace, and its `metadata.json`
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
    workspace = DuckDbWorkspace(
        workspace_dir / "workspace.duckdb",
        None if memory_limit_mb is None else _memory_shares(memory_limit_mb)[1],
    )
    try:
        with factory() as progress, _fewer_collections():
            result = _analyzed(
                path,
                workspace,
                workspace_dir,
                progress,
                [_KnownModuleDetector(module, notes)],
                allow_resolve=allow_resolve,
                ignore_root=ignore_root or path,
                shadow=shadow,
                memory_limit_mb=memory_limit_mb,
            )
        write_metadata(
            workspace_dir / "metadata.json",
            result.module,
            result.report,
            result.scanners,
            _commit_of(path),
            result.uncovered,
            resolved_config=workspace.query("resolved_config"),
            schema_sources_not_compiled=result.schema_sources_not_compiled,
            descriptors_not_interpreted=result.descriptors_not_interpreted,
            libraries_not_scanned=result.libraries_not_scanned,
            detect_notes=result.notes,
            # Recorded here, where the catalogs this run used are in hand; `export` copies it.
            catalog_hash=_catalog_hash(catalogs_dir()),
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
    allow_resolve: bool = False,
    ignore_root: Path | None = None,
    shadow: bool = False,
    memory_limit_mb: int | None = None,
) -> _StageAnalyzeResult:
    """`analyze`, with the one failure a USER caused turned into the message
    a user reads: a malformed `.sextant.yml` is Sextant's own input written
    wrong (D04 §2a's refusal)."""
    try:
        return _analyze_stage(
            path=path,
            workspace=workspace,
            detectors=detectors,
            scanners=_scanners(memory_limit_mb),
            catalogs=YamlCatalogSource(catalogs_dir()),
            fact_root=workspace_dir / "facts",
            progress=progress,
            readers=READERS,
            interpret=_JvmDescriptorInterpreter(),
            allow_resolve=allow_resolve,
            ignore_root=ignore_root,
            shadow=shadow,
            # What the resolve reads that the stage cannot see (OI-325): the catalogs, as
            # `metadata.json` records them, and Sextant's own code.
            resolve_inputs=f"{_catalog_hash(catalogs_dir())} {code_identity()}",
        )
    except SextantConfigError as refused:
        raise ConfigurationError(str(refused)) from refused
    except DuckDbOutOfMemory as exhausted:
        if memory_limit_mb is None:
            raise
        raise SextantError(
            f"DuckDB ran out of memory under --memory-limit {memory_limit_mb} (its share is "
            f"{_memory_shares(memory_limit_mb)[1]} MiB). A larger --memory-limit avoids this."
        ) from exhausted


def _analyze_reactor(
    path: Path,
    model: RepositoryModel,
    allow_resolve: bool,
    progress_factory: Callable[[], AbstractContextManager[Progress]] | None,
    on_module: Callable[[str], None] | None,
    shadow: bool = False,
    memory_limit_mb: int | None = None,
) -> tuple[ModuleOutcome, ...]:
    """Every module a just-walked reactor named that is not KNOWN not to be
    a service, each analyzed into its own `<module-dir>/.sextant` workspace
    exactly as a single-module run would (2M design §2). `modules.json` then
    names every module found, analyzed or not. One failing module fails
    loudly and stops the walk: `modules.json` is written only once every
    module that was going to be analyzed has been, and any STALE inventory
    from a PRIOR run is removed at the start. A skipped module's own results
    from a PRIOR run are removed too, so nothing reads them as current."""
    modules_path = _modules_json_path(path)
    modules_path.unlink(missing_ok=True)

    outcomes: list[ModuleOutcome] = []
    for module in model.modules:
        relative_dir = _root_relative(path, module.root)
        # Several modules can come from one folder (Android design M6), so each row names
        # its results folder, a skipped module's too.
        workspace_dir = _workspace_dir_of(module.root, None, module.results_name)
        results = Path(_root_relative(path, workspace_dir)).as_posix()
        reason = _skip_reason(module)
        if reason is not None:
            # The results an earlier run left are not this run's (Android design M5): a
            # part that now fails to build must not be read as analysed.
            _remove_module_results(workspace_dir)
            if on_module is not None:
                on_module(f"skipped {relative_dir} ({module.module_id}): {reason}")
            outcomes.append(
                ModuleOutcome(
                    relative_dir, module.module_id, module.kind, False, reason, None, results
                )
            )
            continue
        _remove_other_layout(module.root, module.results_name)
        try:
            stage_result = _run_analyze(
                module.root,
                module,
                model.notes,
                workspace_dir,
                allow_resolve,
                progress_factory,
                # `A-M16`: the reactor root, not the submodule's. D04 §3 is
                # emphatic — "One file, at the repository root, and every
                # pattern in it is matched against a path made relative to
                # THAT root" — and loading at `module.root` meant a
                # reactor-root `.sextantignore` reached no submodule at all.
                ignore_root=path,
                shadow=shadow,
                memory_limit_mb=memory_limit_mb,
            )
        except Exception as failure:  # deliberately broad, see below
            # A batch run's own failure must name WHICH module failed — left
            # uncaught, the module's own exception would read as this
            # command crashing rather than as that module's analysis
            # failing, with no way to tell which of several modules it was.
            raise DetectionError(
                f"{relative_dir} ({module.module_id}) failed to analyze: {failure}"
            ) from failure
        endpoints = len(stage_result.report.endpoints)
        if on_module is not None:
            # A reactor walk records shadow rows PER MODULE, into each module's own
            # workspace, so a single number on the `AnalyzeResult` could not name them —
            # this line can, and it is the only place a reader learns a submodule recorded
            # anything at all. Appended ONLY under `--shadow`, so the ordinary line is
            # exactly what it has always been.
            recorded = f", {stage_result.report.value_resolutions} shadow rows" if shadow else ""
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


def _analyze(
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
    # OI-493: the CLI's `--memory-limit`, split once by `_memory_shares` where each lever is built.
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
    # Detection runs FIRST, before anything below creates so much as a
    # directory (2M design §2): a refused detection must be discovered
    # ahead of any workspace write, or a repository Sextant cannot analyze
    # would still leave one behind.
    try:
        model = detect_repository(_DETECTORS, path, allow_resolve=allow_resolve)
    except (SextantConfigError, ValueError, ParseError) as refused:
        raise DetectionError(str(refused)) from refused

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
            allow_resolve,
            progress_factory,
            on_module,
            shadow=shadow,
            memory_limit_mb=memory_limit_mb,
        )
        return AnalyzeResult(modules=modules), True

    module = model.modules[0]
    # The reactor's skip, stated for a single module too (OI-273 fix rounds 2 and 3): there
    # is no other module to go on to, so it is a refusal naming the reason — never a
    # traceback out of the scanner choice, and asked before anything is written, so no
    # workspace is left behind without its `metadata.json`.
    reason = _skip_reason(module)
    if reason is not None:
        raise DetectionError(f"{path} ({module.module_id}) is not analyzed: {reason}")
    resolved_workspace_dir = _workspace_dir_of(path, workspace_dir, module.results_name)
    if workspace_dir is None:
        _remove_other_layout(path, module.results_name)
    stage_result = _run_analyze(
        path,
        module,
        model.notes,
        resolved_workspace_dir,
        allow_resolve,
        progress_factory,
        shadow=shadow,
        memory_limit_mb=memory_limit_mb,
    )
    outcome = ModuleOutcome(
        dir=_root_relative(path, module.root),
        module_id=module.module_id,
        kind=module.kind,
        analyzed=True,
        skip_reason=None,
        endpoints=len(stage_result.report.endpoints),
    )
    return AnalyzeResult(
        modules=(outcome,), value_resolutions=stage_result.report.value_resolutions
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
    result, _multi_module = _analyze(
        path,
        workspace_dir=options.workspace_dir,
        allow_resolve=options.allow_resolve,
        shadow=options.shadow,
        memory_limit_mb=options.memory_limit_mb,
    )
    return result


def _with_conditions(
    links: tuple[Link, ...],
    conditions: Sequence[Mapping[str, Any]],
    presence: Sequence[Mapping[str, Any]],
) -> tuple[Link, ...]:
    """Each link with the `(environment, holds)` pairs of where each of its ends EXISTS: the
    inbound endpoint it reaches (`to_conditions`) and the outbound call it is made from
    (`from_conditions`). `conditions` are the participants' own `endpoint_conditions` through
    the federated view, which names each row's bean; the verdict is that bean's
    `bean_presence` (OR across its routes, AND within one) — never the per-condition rows,
    which read two exclusive factories as "exists nowhere". An inbound end joins on
    (participant, method, path), the identity an inbound row carries; an outbound end adds its
    caller, since two callers may reach one address. A link whose end carries no condition
    keeps the empty tuple. Direction is chosen explicitly: the view carries every direction,
    and an outbound row of the same participant under the same method and path is a call it
    makes, not the endpoint a link reaches."""
    verdicts: dict[tuple[str, str], dict[str, str]] = {}
    for row in presence:
        key = (str(row["participant"]), str(row["bean"]))
        verdicts.setdefault(key, {})[str(row["environment"])] = str(row["holds"])
    inbound: dict[tuple[str, str | None, str | None], set[str]] = {}
    outbound: dict[tuple[str, str | None, str | None, str | None], set[str]] = {}
    for row in conditions:
        participant = str(row["participant"])
        method = None if row["method"] is None else str(row["method"])
        path = None if row["path"] is None else str(row["path"])
        if row["direction"] == "inbound":
            inbound.setdefault((participant, method, path), set()).add(str(row["bean"]))
        elif row["direction"] == "outbound":
            caller = None if row["caller"] is None else str(row["caller"])
            outbound.setdefault((participant, method, path, caller), set()).add(str(row["bean"]))

    def existence(participant: str, beans: set[str]) -> tuple[tuple[str, str], ...]:
        per_environment: dict[str, set[str]] = {}
        for bean in sorted(beans):
            for environment, holds in verdicts.get((participant, bean), {}).items():
                per_environment.setdefault(environment, set()).add(holds)
        return tuple(
            (
                environment,
                "true" if "true" in held else "false" if held == {"false"} else "unresolved",
            )
            for environment, held in sorted(per_environment.items())
        )

    return tuple(
        replace(
            link,
            to_conditions=existence(
                link.to_participant,
                inbound.get((link.to_participant, link.to_method, link.to_path), set()),
            ),
            from_conditions=existence(
                link.from_participant,
                outbound.get(
                    (link.from_participant, link.from_method, link.from_path, link.from_caller),
                    set(),
                ),
            ),
        )
        for link in links
    )


# --------------------------------------------------------------------------
# system analyze
# --------------------------------------------------------------------------

# The system scope's own files, beside the module layout `analyze` writes. A reactor root
# may itself be a module, so neither name collides with one: `modules.json` already lives
# here and this is its tier's workspace and document.
_SYSTEM_WORKSPACE = "system.duckdb"
_SYSTEM_DOCUMENT = "system.md"

# The environment every comparison resolves values for where the caller names none (`M06`
# step 0, user decision 7). `default` is the profile a Spring module has with none activated,
# which is also what `config_model`'s own `default_profile` calls it.
DEFAULT_ENVIRONMENT = "default"


def system_analyze(path: Path, *, environment: str = DEFAULT_ENVIRONMENT) -> SystemResult:
    """Link the modules of the reactor at `path` to each other — the library equivalent of
    `sextant system analyze`.

    **It analyses nothing.** `M05`'s own division of labour, which this path keeps for one
    reactor: the participant set is the `modules.json` that `module analyze` already wrote,
    and each participant's graph is the workspace it already left. A module with no workspace
    is a participant marked absent with that reason, never a module quietly left out —
    `M06` attributes an unmatched call into an absent participant to the gap rather than to
    the architecture, and it can only do that if the participant has a row.

    Raises `NotAnalyzedError` where the reactor root carries no `modules.json` at all, which
    is the same refusal `render` makes for the same reason: there is nothing to read, and
    saying "no links" would be a claim about the system rather than about the run.
    """
    root = path.resolve()
    modules_json = _modules_json_path(root)
    if not modules_json.exists():
        raise NotAnalyzedError(
            f"no analysis found at {root}: `system analyze` reads the `modules.json` that "
            f"`module analyze` writes at a reactor root. Run "
            f"`sextant module analyze {root}` first."
        )
    entries = cast(
        list[dict[str, Any]], json.loads(modules_json.read_text(encoding="utf-8"))["modules"]
    )
    # The module folder of each participant that has a workspace, by workspace: its
    # `.sextant.yml` names that participant's redaction rules. Kept apart from the
    # workspace path because a results folder can be a sub-folder of `.sextant` (M6).
    module_roots: dict[Path, Path] = {}
    for entry in entries:
        module_root = root / str(entry.get("dir") or "")
        candidate = _results_of(root, entry) / "workspace.duckdb"
        entry["location"] = candidate if candidate.exists() else None
        entry["commit_id"] = _module_commit_of(module_root) if candidate.exists() else None
        if candidate.exists():
            module_roots[candidate] = module_root
    participants = _participants_of(entries)
    # A participant's workspace written by a different build is refused, by the stamps
    # `render` refuses a module's own by (`_stale_stamps`, OI-24): its derived rows are
    # another derivation's, and the system tier reads them as they are. Until 2026-10-23
    # nothing here looked, so a workspace analysed before the userinfo fix fed its
    # credential peers straight into the system document. Before the redactors are built
    # because a stale module's `.sextant.yml` is not the reason to report.
    for participant in participants:
        if participant.present and participant.location is not None:
            metadata_path = participant.location.parent / "metadata.json"
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                metadata = None
            if not isinstance(metadata, dict):
                # Not a different build's: an analysis that never finished writing.
                raise NotAnalyzedError(
                    f"participant `{participant.name}` has a workspace and no readable "
                    f"`metadata.json`, so its analysis did not finish — re-run "
                    f"`sextant module analyze {root}`."
                )
            stale = _stale_stamps(metadata)
            if stale:
                raise NotAnalyzedError(
                    f"participant `{participant.name}` was analysed by a different Sextant "
                    f"build ({'; '.join(stale)}), so its derived tables are a different "
                    f"vintage from this one — re-run `sextant module analyze {root}`."
                )
    # The system document is an exit and prints every participant's rows, so it masks by
    # every rule set any of them declares, widened by the reactor root's own.
    redactor = _redactor_for(root)
    for participant in participants:
        if participant.present and participant.location is not None:
            redactor = redactor.union(_redactor_for(module_roots[participant.location]))

    system_dir = root / ".sextant"
    system_dir.mkdir(parents=True, exist_ok=True)
    workspace_path = system_dir / _SYSTEM_WORKSPACE
    # Rebuilt per run rather than reopened: the two native tables are replaced whole anyway,
    # and a stale ATTACH set is the one piece of state a reset cannot reach.
    workspace_path.unlink(missing_ok=True)
    workspace = DuckDbWorkspace(workspace_path)
    try:
        try:
            workspace.federate(
                {p.name: p.location for p in participants if p.present and p.location is not None}
            )
        except StaleParticipantError as stale:
            # The same refusal `render` makes for a workspace another build derived (D01
            # §7): nothing here this build can read, run `analyze`.
            raise NotAnalyzedError(str(stale)) from stale
        endpoints = workspace.query("system_endpoints")
        config = workspace.query("system_config", environment=environment)
        # WHICH key holds a module's registered name is framework knowledge, so a catalog
        # declares it and this only asks for the answer (`participant_name_key`).
        _catalogs = YamlCatalogSource(catalogs_dir()).load()
        key = next(
            (catalog.participant_name_key for catalog in _catalogs if catalog.participant_name_key),
            None,
        )
        participants = _with_registered_names(participants, config, key)
        hosted = frozenset(
            (
                str(row["participant"]),
                str(row["protocol"]),
                None if row["method"] is None else str(row["method"]),
                str(row["path"]),
            )
            for row in workspace.query("system_endpoint_hosts")
        )
        links, unmatched = _match_links(participants, endpoints, hosted)
        # **A gateway route's prefix, joined to the paths the service it names serves.** It
        # runs after the matcher and adds to it rather than replacing anything: the
        # participant-level link the `lb://` row already produced stays, because the
        # dependency is real whether or not the composition is licensed, and the routes it
        # could not compose are REFUSALS rather than silence.
        names = {
            name: participant.name
            for participant in participants
            if participant.present
            for name in participant.answers_to()
        }
        model = next(
            (
                found
                for catalog in _catalogs
                if (found := _route_model(catalog.matches)) is not None
            ),
            None,
        )
        composed, refusals = _gateway_links(config, endpoints, model, names)
        links = (*links, *composed)
        # Spec 2026-10-21-conditional-controllers (ruling 2): a condition is a property of
        # the endpoint and travels with it as data. Nothing above read it; each link now
        # carries where each end exists — the inbound endpoint, and (spec 2026-10-22-
        # conditional-beans §3) the calling bean — so the system document can state them
        # beside the link, and nothing is dropped for it.
        links = _with_conditions(
            links,
            workspace.query("system_endpoint_conditions"),
            workspace.query("system_bean_presence"),
        )
        uncalled = _uncalled_endpoints(endpoints, links)
        workspace.derive("participants_reset")
        workspace.derive("participants_insert", rows=[p.row() for p in participants])
        workspace.derive("links_reset")
        if links:
            workspace.derive("links_insert", rows=[link.row() for link in links])
    finally:
        workspace.close()

    render_dir = system_dir / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    document = render_dir / _SYSTEM_DOCUMENT
    document.write_text(
        render_system_document(
            participants,
            links,
            unmatched,
            uncalled,
            refusals,
            environment=environment,
            redactor=redactor,
        ),
        encoding="utf-8",
    )
    return SystemResult(
        document=document,
        workspace=workspace_path,
        participants=len(participants),
        links=len(links),
        unmatched=len(unmatched),
        uncalled=len(uncalled),
        route_refusals=len(refusals),
    )
