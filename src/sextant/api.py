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

import asyncio
import gc
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast
from xml.etree.ElementTree import ParseError

from pydantic import ValidationError

from sextant.agents import AGENT_REGISTRY, DEFAULT_MAX_TURNS
from sextant.application.boundary.diff import Diff, DiffRefused, diff_sources
from sextant.application.boundary.observability import ObservabilityMap, observability_of
from sextant.application.boundary.source import BoundarySource, NotABoundarySource
from sextant.application.enrich.tools import ToolDefinition, ToolExecutor
from sextant.application.enrich.validate import stale_claims
from sextant.application.ports.detector import (
    Detector,
    ModuleModel,
    RepositoryModel,
    detect_repository,
    select_detector,
)
from sextant.application.ports.enrichment import EnrichmentAgentError
from sextant.application.ports.progress import NullProgress, Progress
from sextant.application.ports.scanner import Scanner, select_scanner
from sextant.application.ports.selection import NoAdapterError
from sextant.application.query.questions import QUESTIONS as _QUESTIONS
from sextant.application.query.questions import QuestionRefused, answer
from sextant.application.query.trace import traces_of
from sextant.application.resolve.endpoints import SkippedCatalog
from sextant.application.resolve.pipeline import ResolveReport, coverage_of
from sextant.application.stages import enrich as enrich_stage
from sextant.application.stages.analyze import AnalyzeResult as _StageAnalyzeResult
from sextant.application.stages.analyze import analyze as _analyze_stage
from sextant.application.stitch import (
    gateway_links as _gateway_links,
)
from sextant.application.stitch import (
    match as _match_links,
)
from sextant.application.stitch import (
    participants_of as _participants_of,
)
from sextant.application.stitch import (
    route_model as _route_model,
)
from sextant.application.stitch import (
    uncalled as _uncalled_endpoints,
)
from sextant.application.stitch import (
    with_registered_names as _with_registered_names,
)
from sextant.application.stitch.links import Link
from sextant.domain.enrichment import EnrichmentOverlay, enrichment_file, load_overlay
from sextant.domain.facts import DeclaredShapeFact, EmbeddedDescriptorFact
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.redaction import RedactionError, Redactor
from sextant.domain.version import FACT_SCHEMA_VERSION, GRAPH_SCHEMA_VERSION, SEXTANT_VERSION
from sextant.egress.export.index import write_index
from sextant.egress.export.manifest import write_manifest
from sextant.egress.render.claim_interleave import ClaimRedactionError
from sextant.egress.render.document import assemble_module_document
from sextant.egress.render.document_model import AssembledDocument
from sextant.egress.render.html import html_document
from sextant.egress.render.markdown_lines import markdown_document
from sextant.egress.render.metadata import write_metadata
from sextant.egress.render.system import render_system_document
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.detect.gradle import GradleDetector
from sextant.ingress.detect.maven import MavenDetector
from sextant.ingress.detect.python import PythonDetector
from sextant.ingress.detect.sextant_config import (
    EnrichDefaults,
    SextantConfigError,
    read_enrich_defaults,
    read_redaction_rules,
)
from sextant.ingress.extract.jvm.generated_naming import JvmGeneratedNaming
from sextant.ingress.extract.jvm.scanner import AsmScanner
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.ingress.interpret.descriptors import interpret_descriptors
from sextant.ingress.read.registry import READERS
from sextant.resources import catalogs_dir, code_identity, extractor_jar, instructions_path
from sextant.storage.duckdb.read_only import open_read_only
from sextant.storage.duckdb.workspace import (
    DuckDbOutOfMemory,
    DuckDbWorkspace,
    StaleParticipantError,
)

# --------------------------------------------------------------------------
# The SextantError family (module docstring above states the grouping).
# --------------------------------------------------------------------------


class SextantError(RuntimeError):
    """Base of every refusal the verbs below raise — never
    `SystemExit`, never a bare `ValueError`/`RuntimeError` from underneath.
    `str(error)` is always the exact message the CLI prints for the same
    refusal."""


class DetectionError(SextantError):
    """`analyze` could not detect, or could not walk, the repository at
    `path` — see the module docstring's family summary."""


class NotAnalyzedError(SextantError):
    """`render`/`enrich`/`export` were pointed at a workspace `analyze`
    never wrote, at a multi-module root instead of one of its modules, or at
    one a DIFFERENT Sextant build wrote (OI-24, D01 §7) — all three are the
    same answer to the caller: there is no analysis here this build can
    read, run `analyze`."""


class ConfigurationError(SextantError):
    """One of Sextant's own on-disk artifacts — `.sextant.yml`,
    `.sextant-enrichment.json` — is written in a way this module cannot
    read, or (renderer-side) a `redact:` rule collides with a claim's own
    schema; or a call's own arguments name nothing this module has (an
    unknown `query` question or symbol) or contradict each other (`analyze`
    given both `allow_resolve` and `options`)."""


class EnrichmentError(SextantError):
    """`enrich` could not complete: a door conflict, a missing rendered
    document, the tool jail's own setup, an unknown agent or missing model,
    the agent's own construction or run, or an answer that will not
    validate."""


class DiffRefusedError(SextantError):
    """`diff` refused to compare the two sides: a stamp absent on one, a
    schema or vocabulary version that differs, two different modules, or a
    producer change the caller did not allow. The message is the refusal's own
    text, which names the stamps."""


# --------------------------------------------------------------------------
# Result objects — frozen, no methods, nothing printed by any of them.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AnalyzeOptions:
    """How `analyze` runs — the knobs the CLI has (spec 2026-10-22 §5), and a fourth,
    `memory_limit_mb`, ordered by the user 2026-11-21 (spec
    `docs/superpowers/specs/2026-11-21-memory-limit-flag-design.md`). `allow_resolve` lets
    detection ask the build tool online once (`--allow-resolve`); `shadow` records the candidate value conversions (`--shadow`);
    `workspace_dir` puts a single module's workspace there instead of `<path>/.sextant`
    (`--workspace`), and is refused for a multi-module root as the CLI refuses it."""

    allow_resolve: bool = False
    shadow: bool = False
    workspace_dir: Path | None = None
    memory_limit_mb: int | None = None


@dataclass(frozen=True)
class ModuleOutcome:
    """One module's own row in an `AnalyzeResult` — the same information
    `modules.json` records for a reactor's own walk (`dir`, `module_id`,
    `kind`, `analyzed`, `skip_reason`, `results`), plus `endpoints`: the count
    `analyze` found, or `None` for a module that was skip-listed rather than
    analyzed. A true single-module `analyze` (no `<modules>` reactor at
    `path`) still returns exactly one of these — the facade never special-
    cases "one module" the way the CLI's own JSON-only line does.

    `results` is the module's results folder, relative to the reactor root
    (Android design M6): `core/.sextant`, or `core/.sextant/jvm` where the
    folder holds more than one module. A reactor walk sets it on every row,
    because `modules.json` records it. A single-module run writes no
    `modules.json` and leaves it `None`. Last and defaulted, so a caller that
    builds one by position keeps working."""

    dir: str
    module_id: str
    kind: str
    analyzed: bool
    skip_reason: str | None
    endpoints: int | None
    results: str | None = None


@dataclass(frozen=True)
class AnalyzeResult:
    """`analyze`'s own outcome: every module the walk considered, root-
    relative, in the same order `modules.json` would list them (sorted by
    `dir`) for a reactor, or the one module `path` itself is otherwise.

    `value_resolutions` is spec 2026-09-22 §7a's shadow row count — how many
    candidate conversions the walk recorded. `0` on any run without `--shadow`,
    and `None` for a REACTOR walk, where there is no single number to give: each
    module records into its OWN workspace, and those counts go to `on_module`
    instead, one line per module. Deliberately NOT on `ModuleOutcome`: that
    dataclass is what `modules.json` records, and a published inventory is
    exactly what shadow mode must not move."""

    modules: tuple[ModuleOutcome, ...]
    value_resolutions: int | None = None


@dataclass(frozen=True)
class RenderResult:
    """`render`'s own outcome: the two documents it wrote, both already
    masked by the module's own redaction rules."""

    markdown: Path
    html: Path


@dataclass(frozen=True)
class SystemResult:
    """`system_analyze`'s own outcome: the document it wrote and what it found.

    The counts are the ones a reader checks the run by — `links` against the participants
    they expected to see connected, and `unmatched` against the calls they know leave the
    system. `document` is the primary artifact: the table is intermediary and a blank
    document is a failed run however green the table is (user ruling, 2026-10-17)."""

    document: Path
    workspace: Path
    participants: int
    links: int
    unmatched: int
    uncalled: int
    # Gateway routes whose prefix could not be composed with the service's paths. Counted
    # beside the links because a run with many is one whose gateway the document describes
    # less completely than its link count suggests.
    route_refusals: int


@dataclass(frozen=True)
class EnrichResult:
    """`enrich`'s own outcome. `overlay` is the primary artifact the call
    wrote: `.sextant-enrichment.json`'s path for a live run or an `--ingest`
    run, or the composed brief's own path (`enrich-brief.json`) for
    `dry_run=True`, which writes no overlay at all — `accepted`/`refused`/
    `partial_reason` are all zero/`None` in that case, since no answer was
    ever validated. `accepted`/`refused` count claims, not runs;
    `partial_reason` is `None` for a clean answer."""

    overlay: Path | None
    accepted: int
    refused: int
    partial_reason: str | None


@dataclass(frozen=True)
class ExportResult:
    """`export`'s own outcome: the bundle directory it wrote (Parquet, fact
    files, the manifest, and either rendered document that already existed)."""

    bundle: Path


@dataclass(frozen=True)
class DiffOptions:
    """What `diff` may do beyond comparing like with like. `allow_producer_change`
    lets a diff proceed across a different Sextant version, catalog hash or
    redaction rule set — refused by default because such a diff can report rows
    that changed with no code change — and then labels it `producer_changed`."""

    allow_producer_change: bool = False


@dataclass(frozen=True)
class DiffResult:
    """`diff`'s own outcome: the diff itself, and the file it was written to
    (`None` when no `out` was given)."""

    diff: Diff
    written: Path | None


@dataclass(frozen=True)
class _EnrichOutcome:
    """The internal composition's own result — a superset of the public
    `EnrichResult`, carrying what only `cli/app.py`'s thin wrapper needs to
    print: both dry-run paths (the public result folds down to one), and the
    other two written documents. The per-claim refusal report itself is NOT
    a field here (fix round 1, MAJOR-1) — it is handed to `on_report` at the
    one moment BASE printed it, inside `_enrich` itself, before this object
    is even built; carrying it here too would let a caller print it a
    second time, or read it after a run whose later assembly step failed
    and never returned one."""

    overlay_path: Path | None
    brief_path: Path | None
    instructions_copy_path: Path | None
    markdown: Path | None
    html: Path | None
    accepted: int
    refused: int
    partial_reason: str | None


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


def _modules_json_path(path: Path) -> Path:
    """`modules.json`'s own location (ARCHITECTURE §8's file layout:
    `<repo-root>/.sextant/modules.json`) — named once so the write site in
    `_analyze_reactor` and the read site in `_refuse_if_unanalyzed`'s
    refusal cannot drift apart."""
    return path / ".sextant" / "modules.json"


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


def _git(path: Path, *args: str) -> str:
    """One git query, or `"unknown"` — also when no `git` binary exists at all
    (a slim CI container), which `subprocess.run` raises as `OSError` rather
    than reporting as a non-zero exit."""
    try:
        result = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    return result.stdout.strip() or "unknown"


def _commit_of(path: Path) -> str:
    return _git(path, "rev-parse", "--short", "HEAD")


def _remote_of(path: Path) -> str:
    return _git(path, "remote", "get-url", "origin")


def _module_commit_of(path: Path) -> str:
    return _git(path, "log", "-1", "--format=%H", "--", ".")


def _catalog_hash(catalogs: Path) -> str:
    """The identity of the framework knowledge a run was produced with: every file
    under the catalogs folder, by its path from that folder and its bytes, in sorted
    order.

    The model folders beside the catalogs (`shape-models/`, D02 §1b; `bean-models/`,
    §1c; `step-models/`, spec 2026-09-21 §5; `value-models/`, §1f; `client-models/`,
    spec 2026-10-26 §3g; `server-models/` and `type-models/`) hold knowledge no catalog
    repeats, so an edit to any of them is an edit to what the run read. The whole tree
    is walked rather than a list of folders: the list named five and missed
    `server-models/` and `type-models/`, which `yaml_source` reads, so a re-run kept a
    resolve its changed `server.servlet.context-path` rule would not give (OI-325 fix
    round 1). A folder added later is walked without this function changing. The path
    is included, not just the file name, so a model and a catalog of the same name
    cannot collide; each part is prefixed by its length, so two trees cannot spell one
    stream of bytes.
    """
    digest = hashlib.sha256()
    for path in sorted(catalogs.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(catalogs).as_posix().encode("utf-8")
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big") + relative)
        digest.update(len(data).to_bytes(8, "big") + data)
    return "sha256:" + digest.hexdigest()


def _workspace_dir_of(
    path: Path, workspace_dir: Path | None, results_name: str | None = None
) -> Path:
    """Where the results of the module at `path` go — the one place that states the
    layout (Android design M6). `workspace_dir` when the caller gives one
    (`--workspace`). Else `<path>/.sextant/<results_name>` for a module whose folder
    holds more than one module, and `<path>/.sextant` for a module alone in its folder."""
    if workspace_dir is not None:
        return workspace_dir
    if results_name is not None:
        return path / ".sextant" / results_name
    return path / ".sextant"


# What one module's analysis, render, enrich and export write at the top of its results
# folder. A repository root's `.sextant` also holds `modules.json`, `system.duckdb` and the
# system document, so a removal names these and nothing else. `bundles/` is kept: an export
# is read only where a person names it, never as the current analysis.
_MODULE_RESULT_FILES = (
    "workspace.duckdb",
    "workspace.duckdb.wal",
    "metadata.json",
    "enrich-brief.json",
    "enrich-instructions.md",
    "enrich-transcript.jsonl",
)
_MODULE_RESULT_FOLDERS = ("facts",)
_MODULE_RENDERED = ("architecture.md", "architecture.html")


def _remove_other_layout(path: Path, results_name: str | None) -> None:
    """Removes the results the OTHER layout left in `<path>/.sextant` (Android design
    M6), so a single-module command never reads them as current. A module written to
    `<path>/.sextant/<results_name>` removes the one-module results at the top of
    `<path>/.sextant`. A module written to `<path>/.sextant` removes each sub-folder that
    holds a `workspace.duckdb`. Call it only for the default location, never for a
    `--workspace` the caller named."""
    sextant = _workspace_dir_of(path, None)
    if not sextant.is_dir():
        return
    if results_name is None:
        for child in sextant.iterdir():
            if child.is_dir() and (child / "workspace.duckdb").is_file():
                shutil.rmtree(child)
        return
    _remove_module_results(sextant)


def _remove_module_results(folder: Path) -> None:
    """Removes the results of one module from `folder`: the named files and folders above,
    and nothing else. A repository root's `modules.json`, `system.duckdb` and system
    document stay."""
    for name in _MODULE_RESULT_FILES:
        (folder / name).unlink(missing_ok=True)
    for name in _MODULE_RESULT_FOLDERS:
        if (folder / name).is_dir():
            shutil.rmtree(folder / name)
    for name in _MODULE_RENDERED:
        (folder / "render" / name).unlink(missing_ok=True)


def _results_of(root: Path, entry: Mapping[str, object]) -> Path:
    """The results folder of one `modules.json` row, for the repository at `root`
    (Android design M6): the row's `results`, which is relative to `root`. A row
    without it was written before the key existed, and means `<dir>/.sextant`."""
    results = entry.get("results")
    if results:
        return root / str(results)
    return _workspace_dir_of(root / str(entry.get("dir") or ""), None)


def _modules_sharing(workspace_dir: Path) -> list[tuple[str, Path]]:
    """The modules whose results are in sub-folders of `workspace_dir`, as
    `(module id, results folder)` sorted by id — empty where `workspace_dir`
    holds one module's results itself, or none (Android design M6). A
    single-module command at a folder of several modules uses this to name each
    one; it never picks one."""
    if (workspace_dir / "workspace.duckdb").is_file() or not workspace_dir.is_dir():
        return []
    found = []
    for results in sorted(workspace_dir.iterdir()):
        if not (results / "workspace.duckdb").is_file():
            continue
        try:
            metadata = json.loads((results / "metadata.json").read_text(encoding="utf-8"))
            module_id = str(metadata["module"]["id"])
        except (OSError, ValueError, KeyError, TypeError):
            # An analysis that did not finish writing: its folder name identifies it.
            module_id = results.name
        found.append((module_id, results))
    return sorted(found)


def _refuse_if_shared(
    path: Path, workspace_dir: Path, how: Callable[[Path], str], then: str = ""
) -> None:
    """Refuses a single-module command at a folder that holds several modules'
    results (Android design M6). It names each module with `how(results folder)`,
    the way to give that module to this command, and adds `then` after the list."""
    sharing = _modules_sharing(workspace_dir)
    if sharing:
        listed = ", ".join(f"{module_id} ({how(results)})" for module_id, results in sharing)
        raise NotAnalyzedError(f"{path} holds {len(sharing)} modules: {listed}{then}")


def _refuse_if_shared_folder(path: Path) -> None:
    """The refusal of `_refuse_if_shared` for a command that takes a results folder
    itself (`diff`, `observability`): `path` is the module folder or its `.sextant`."""
    for folder in (path, _workspace_dir_of(path, None)):
        _refuse_if_shared(path, folder, str, " — pass the results folder itself")


def _stale_stamps(metadata: dict[str, Any]) -> tuple[str, ...]:
    """Which of the three stamps `metadata.json` carries disagree with the
    build now running — empty for a workspace this build could have written
    (OI-24, D01 §7).

    **The rule was documentation until here.** D01 §7 says every result
    records what produced it and *"any Sextant version change re-derives,
    because derivation logic may have changed and there is no cheap way to
    know"*, and its table gives `graph_schema_version` (derived tables) and
    `fact_schema_version` (facts, and everything after) their own
    invalidation costs. All three were WRITTEN — by `egress/render/metadata.py`
    — and read back for comparison by nothing, so the gate below checked only
    that two files exist.

    **Compared, never repaired.** A mismatch is answered by a refusal naming
    the stamp, not by a silent re-analysis: re-deriving inside a `render`
    would make the verb that promises to read what `analyze` left behind
    (M00's "no analysis" rule) the one that quietly re-runs the pipeline. The
    reader is told which stamp moved and what to run.

    An ABSENT stamp is a mismatch, not an exemption. `write_metadata` has
    always written all three, so a document missing one was written by
    something else — and treating `None` as "close enough" is exactly the
    silent acceptance this exists to stop.
    """
    provenance = metadata.get("provenance", {})
    recorded = (
        # `schema_version` at the top level, not under `provenance`:
        # `write_metadata` puts the graph stamp there, and D01 §7's table
        # calls it the workspace's own rather than a document's.
        ("graph_schema_version", metadata.get("schema_version"), GRAPH_SCHEMA_VERSION),
        ("sextant_version", provenance.get("sextant_version"), SEXTANT_VERSION),
        ("fact_schema_version", provenance.get("fact_schema_version"), FACT_SCHEMA_VERSION),
    )
    return tuple(
        f"{name} is {found!r}, this build is {running!r}"
        for name, found, running in recorded
        if found != running
    )


def _refuse_if_unanalyzed(
    path: Path,
    workspace_dir: Path,
    how: Callable[[Path], str] = lambda results: f"--workspace {results}",
) -> None:
    """The `no analysis found` refusal `render`/`enrich`/`export` share
    (M00's "no analysis" rule). Widened for a multi-module root (2M design
    §2): `modules.json`'s presence with no per-module workspace at
    `workspace_dir` means the caller pointed at the reactor root rather than
    at one of the modules it names, so the refusal reads out that list
    instead of the generic message.

    **And widened again for a STALE one** (OI-24). A workspace whose stamps
    do not match this build is refused here rather than read: its derived
    tables were built by different derivation logic, and a table this build
    added is simply absent from it — which reads as a module that has none,
    not as a workspace that predates the table. `## Traces` is the first
    section where that becomes a wrong answer a reader would act on rather
    than a silence nobody could see.
    """
    metadata_path = workspace_dir / "metadata.json"
    db_path = workspace_dir / "workspace.duckdb"
    if metadata_path.is_file() and db_path.is_file():
        stale = _stale_stamps(json.loads(metadata_path.read_text(encoding="utf-8")))
        if stale:
            raise NotAnalyzedError(
                f"the analysis at {workspace_dir} was produced by a different Sextant "
                f"build ({'; '.join(stale)}), so its derived tables are a different "
                f"vintage from this one — re-run `sextant module analyze {path}`."
            )
        return
    _refuse_if_shared(path, workspace_dir, how)
    modules_path = _modules_json_path(path)
    if modules_path.is_file():
        modules = json.loads(modules_path.read_text(encoding="utf-8"))["modules"]
        dirs = ", ".join(sorted(str(module["dir"]) for module in modules))
        raise NotAnalyzedError(
            f"{path} is a multi-module root; analyze it, then run this command against "
            f"one of: {dirs}"
        )
    raise NotAnalyzedError(
        f"no analysis found at {workspace_dir} — run `sextant module analyze {path}` first."
    )


def _redactor_for(path: Path) -> Redactor:
    """The redactor both EXITS use (2K design §1): the built-in rule set,
    widened by this module's own `.sextant.yml`. Built at the composition root
    so render and export mask by one set and the manifest can name it.

    Both refusals become the message a caller reads, the same way
    `_analyzed` turns a malformed `.sextant.yml` into one: a `redact:`
    section written wrong is a mistake in the analysed repository, and a
    stack trace would report it as a crash in the tool."""
    try:
        return Redactor.from_rules(read_redaction_rules(path))
    except (SextantConfigError, RedactionError) as refused:
        raise ConfigurationError(str(refused)) from refused


def _results_name_of(path: Path, workspace_dir: Path | None) -> str | None:
    """The `results_name` of the module whose results are in `workspace_dir` (Android
    design M7): the folder name where `workspace_dir` is a sub-folder of
    `<path>/.sextant`, else `None`. It picks the module's description file."""
    if workspace_dir is None:
        return None
    if workspace_dir.resolve().parent == _workspace_dir_of(path, None).resolve():
        return workspace_dir.name
    return None


def _overlay_for(path: Path, results_name: str | None = None) -> EnrichmentOverlay | None:
    """The module's enrichment overlay, or `None` where it has none (2K
    design §6). An overlay that is present and malformed becomes the message
    a caller reads, for the reason `_redactor_for` turns a bad `redact:`
    section into one: it is Sextant's own program artifact written wrong,
    and a stack trace would report it as a crash in the tool."""
    try:
        return load_overlay(path, results_name)
    except ValidationError as refused:
        raise ConfigurationError(
            f"{enrichment_file(path, results_name)} is not a valid overlay: {refused}"
        ) from refused


def _enrich_defaults_for(path: Path) -> EnrichDefaults:
    """This module's `enrich:` defaults (2K design §3), or a message a
    caller reads instead of a stack trace — the same turn `_redactor_for`
    gives a bad `redact:` section, for the same reason (D04 §2a's
    refusal)."""
    try:
        return read_enrich_defaults(path)
    except SextantConfigError as refused:
        raise ConfigurationError(str(refused)) from refused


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


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------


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


def _reconstructed_report(
    path: Path, workspace: DuckDbWorkspace, metadata: dict[str, Any]
) -> tuple[ModuleModel, ResolveReport]:
    """`analyze`'s own `ModuleModel`/`ResolveReport`, read back from
    `metadata.json` and the workspace rather than re-derived — the "no
    analysis" rule (M00) `render` and `enrich` both keep: neither
    re-detects, re-scans, or re-resolves."""
    module_info = metadata["module"]
    reconstructed = ModuleModel(
        module_id=module_info["id"],
        coordinates=module_info["id"],
        version="unknown",
        root=path,
        kind=module_info["kind"],
        languages=frozenset(module_info["languages"]),
        source_roots=(),
        output_dirs=(),
        libraries_not_resolved=tuple(metadata.get("libraries_not_resolved", [])),
        # Absent from a `metadata.json` written before 2026-10-21, and then the declared
        # set is what that analysis had — which is what the defaults say.
        dependency_source=module_info.get("dependency_source", "declared"),
        dependency_source_reason=module_info.get("dependency_source_reason"),
    )
    skipped_catalogs = [
        SkippedCatalog(
            skipped["catalog_id"],
            tuple(skipped["missing_capabilities"]),
            # Absent from a `metadata.json` written before 2026-10-22; nothing was recorded.
            tuple(skipped.get("feeds", ())),
            # Absent before the final review of 2026-10-22: `None`, which the map counts
            # as a gap and says so.
            skipped.get("cause"),
        )
        for skipped in metadata.get("skipped_catalogs", [])
    ]
    report = ResolveReport(
        facts_loaded=cast(int, workspace.query("facts")[0]["facts"]),
        endpoints=workspace.query("endpoints"),
        # F8 §9.5 (W38). The DISTRIBUTIONS too, not just the document counts: `render`
        # reads the workspace back rather than re-resolving, so a summary composed only in
        # `resolve/pipeline.py` reached `metadata.json` and never the document a person
        # opens — which is the reader the standing instrument exists for.
        coverage=coverage_of(workspace),
        skipped_catalogs=skipped_catalogs,
        shapes=workspace.query("shapes"),
        # Read back off the workspace, exactly as `endpoints` and `shapes` are,
        # so `render` shows the two non-wire sections without re-resolving
        # (M00's "no analysis" rule). Not from `metadata.json`: these are rows,
        # and the workspace is where rows live.
        scheduled_work=workspace.query("scheduled_work"),
        resolved_schedules=workspace.query("resolved_schedules"),
        error_handlers=workspace.query("error_handlers"),
        bean_conditions=workspace.query("bean_conditions"),
        bean_presence=workspace.query("bean_presence"),
        symbol_beans=workspace.query("symbol_beans"),
        candidate_presence=workspace.query("candidate_presence"),
        endpoint_existence=workspace.query("endpoint_existence"),
        config_existence=workspace.query("config_existence"),
        unexpanded_types=tuple(metadata.get("shapes", {}).get("unexpanded_types", [])),
    )
    return reconstructed, report


def _assembled_sections(
    path: Path,
    workspace: DuckDbWorkspace,
    metadata: dict[str, Any],
    redactor: Redactor,
    overlay: EnrichmentOverlay | None,
    stale: frozenset[int],
) -> tuple[AssembledDocument, str]:
    """One assembly, called by both `render` and `enrich` (2K design §8:
    "the same code path, so the two can never disagree").

    It passes no display choice down at all: there is one document, the
    complete one, for the person and for the model alike. `render --brief`
    was the one exception and was deleted rather than repaired (GUIDELINES
    §8.4's audit list) — it drew a prefix of `## Traces` in table order, which
    is an arbitrary cut presented as a reduced document."""
    reconstructed, report = _reconstructed_report(path, workspace, metadata)
    sections = assemble_module_document(
        reconstructed,
        report,
        _commit_of(path),
        tuple(metadata.get("uncovered", [])),
        shape_fields=workspace.query("shape_fields"),
        type_hierarchy=workspace.query("type_hierarchy"),
        resolved_config=workspace.query("resolved_config"),
        open_questions=workspace.query("open_questions"),
        library_symbols=workspace.query("library_symbols"),
        libraries_not_scanned=tuple(metadata.get("libraries_not_scanned", [])),
        redactor=redactor,
        overlay=overlay,
        stale=stale,
        # `G-74`'s join, read back rather than re-derived: `reachable_throws` is a
        # `call_edges`/`reachability`-shaped answer, and deciding it a second time here
        # would be the same derivation-in-egress `traces` below already refuses.
        reachable_throws=workspace.query("reachable_throws"),
        # The walk runs HERE, at the composition root, and its answer is
        # handed to the renderer as data (2Q `G4`/`I3`). `traces_of` reads the
        # workspace once for all roots — the three projections it builds are
        # the expensive part and the walk itself is not — and `egress` never
        # sees a workspace at all, which is what keeps "Egress is read-only"
        # true of a section whose whole content is a graph traversal.
        #
        # Not "re-analysis" in M00's sense: `roots`, `call_edges` and
        # `return_flows` are rows `analyze` already derived, and this reads
        # them exactly as `endpoints` and `shapes` are read back above.
        traces=traces_of(workspace),
    )
    return sections, reconstructed.module_id


def _write_rendered_outputs(
    workspace_dir: Path, sections: AssembledDocument, module_id: str
) -> tuple[Path, Path]:
    render_dir = workspace_dir / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    markdown_target = render_dir / "architecture.md"
    markdown_target.write_text(markdown_document(sections), encoding="utf-8")
    html_target = render_dir / "architecture.html"
    html_target.write_text(html_document(sections, module_id), encoding="utf-8")
    return markdown_target, html_target


def _stale_of(
    overlay: EnrichmentOverlay | None, workspace: DuckDbWorkspace, path: Path, redactor: Redactor
) -> frozenset[int]:
    """The positions in `overlay.claims` whose referents no longer exist
    against `workspace` as it stands now (2K design §6) — empty where there
    is no overlay at all."""
    if overlay is None:
        return frozenset()
    return frozenset(refusal.index for refusal in stale_claims(overlay, workspace, path, redactor))


def _render(path: Path, *, workspace_dir: Path | None) -> RenderResult:
    """`render`'s own composition, shared by the public `render()` and
    `cli/app.py`'s `module_render`. Reads the workspace `analyze` left
    behind — it never re-detects, re-scans, or re-resolves (M00).

    It takes no display flag: there is one document and it is the complete
    one (GUIDELINES §8.4)."""
    resolved_workspace_dir = _workspace_dir_of(path, workspace_dir)
    _refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    redactor = _redactor_for(path)
    overlay = _overlay_for(path, _results_name_of(path, workspace_dir))

    workspace = DuckDbWorkspace(db_path)
    try:
        try:
            stale = _stale_of(overlay, workspace, path, redactor)
            sections, module_id = _assembled_sections(
                path, workspace, metadata, redactor, overlay, stale
            )
        except ClaimRedactionError as refused:
            raise ConfigurationError(str(refused)) from refused
        markdown_target, html_target = _write_rendered_outputs(
            resolved_workspace_dir, sections, module_id
        )
    finally:
        workspace.close()
    return RenderResult(markdown=markdown_target, html=html_target)


def render(path: Path) -> RenderResult:
    """Renders the workspace `analyze` left at `path` — the library
    equivalent of `sextant module render`. Raises `NotAnalyzedError` where
    the CLI would refuse for the same reason, `ConfigurationError` for a bad
    `.sextant.yml`/overlay.

    There is one document and it is the complete one: this function carries
    no display parameter, and `## Traces` draws every trace."""
    return _render(path, workspace_dir=None)


# --------------------------------------------------------------------------
# enrich / enrich_async
# --------------------------------------------------------------------------


def _jailed_roots_of(path: Path, workspace_dir: Path) -> tuple[Path, Path, Path]:
    """The three roots 2K design §4 names: the module's own source, its fact
    root, and its rendered outputs — the exact layout `ToolExecutor.__init__`
    is built to accept (its own docstring: "the module root together with
    its own `.sextant/facts` and `.sextant/render`"). `.sextantignore` is
    loaded for `path` alone, so every root here has to sit under it — true of
    the default `--workspace` layout, and refused loudly by `ToolExecutor`
    itself (caught in `_tool_executor_for`) for a `--workspace` pointed
    anywhere else."""
    return (path, workspace_dir / "facts", workspace_dir / "render")


def _tool_executor_for(path: Path, workspace_dir: Path, redactor: Redactor) -> ToolExecutor:
    try:
        return ToolExecutor(_jailed_roots_of(path, workspace_dir), redactor, IgnoreRules.load(path))
    # `ToolExecutor.__init__` also calls `Path.home()` (2K Task 7 fix round
    # 3), which raises `RuntimeError` rather than `ValueError` when no home
    # directory can be resolved — a container image with no `HOME` set,
    # above all (2K Task 8 review). Caught into the same message, for the
    # same reason every other refusal in this module is: an environment the
    # caller wiring this jail up needs to fix, not a crash in the tool.
    except (ValueError, RuntimeError) as refused:
        raise EnrichmentError(str(refused)) from refused


def _tool_definition_json(definition: ToolDefinition) -> dict[str, object]:
    return {
        "name": definition.name,
        "description": definition.description,
        "schema": definition.schema,
    }


def _enrich(
    path: Path,
    *,
    workspace_dir: Path | None,
    agent_flag: str | None,
    model_flag: str | None,
    max_turns_flag: int | None,
    auth_flag: str | None,
    dry_run: bool,
    ingest_path: Path | None,
    on_report: Callable[[str], None] | None = None,
) -> _EnrichOutcome:
    """`enrich`'s own composition, shared by the public `enrich()`/
    `enrich_async()` and `cli/app.py`'s `module_enrich`. Composes the brief,
    runs the agent (or a `dry_run`/`ingest_path` door), validates the answer
    by construction, writes `.sextant-enrichment.json`, and auto-assembles
    both rendered outputs — one call, done (2K design §8: "no second render
    command").

    `on_report` (fix round 1, MAJOR-1) is called, one line per call, with
    each per-claim refusal and — where the run was partial — the partial
    line, at the exact point BASE's own `module_enrich` printed them: after
    the overlay and transcript are written, but BEFORE the final assembly
    that can still raise `EnrichmentError` (a `redact:` rule wide enough to
    break the surviving overlay's own claim schema). The extraction's first
    pass moved that report to `cli/app.py`, printed only after `_enrich`
    returned — which lost it precisely when assembly failed afterward, the
    one case a user most needs to see WHICH claims made it in before reading
    why the run then errored. `None` (the public `enrich()`/`enrich_async()`
    never pass one) prints nothing, matching the facade's own "quiet"
    contract; `cli/app.py`'s thin wrapper passes `click.echo`, the same
    shape `on_module` already uses for `analyze`."""
    if dry_run and ingest_path is not None:
        raise EnrichmentError("--dry-run and --ingest are mutually exclusive")

    # `ToolExecutor` resolves its jailed roots to absolute paths and checks
    # them against `IgnoreRules.load`'s own `repo_root` unresolved (2K Task
    # 5) — a relative `path` would make every root fail that check even
    # though it is genuinely contained. Resolved once, here, so `path` and
    # everything built from it agree on one spelling for the rest of this
    # call.
    path = path.resolve()
    resolved_workspace_dir = _workspace_dir_of(path, workspace_dir)
    _refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"

    redactor = _redactor_for(path)
    defaults = _enrich_defaults_for(path)
    # `is None`, never `or` (2K Task 7 fix round 1, minor): a flag's own
    # falsy-but-meaningful value — `max_turns=0` above all — must reach
    # `TradewindAgent`'s own validation as what it is.
    agent_name = agent_flag if agent_flag is not None else defaults.agent
    model_name = model_flag if model_flag is not None else defaults.model
    max_turns = (
        max_turns_flag
        if max_turns_flag is not None
        else (defaults.max_turns if defaults.max_turns is not None else DEFAULT_MAX_TURNS)
    )
    auth_name = auth_flag if auth_flag is not None else defaults.auth
    # `session_store` has no CLI flag counterpart (2N design §1) — its only
    # source besides the agent's own per-auth default is `.sextant.yml
    # enrich: session_store:`.
    session_store = Path(defaults.session_store) if defaults.session_store is not None else None

    instructions = instructions_path().read_text(encoding="utf-8")
    instructions_hash = "sha256:" + hashlib.sha256(instructions.encode("utf-8")).hexdigest()

    # Checked here, in the composition root — `application` reads no files
    # (`tests/architecture/test_source_rules.py`), so the stage decides
    # whether a missing rendered document is refused; this is only the check.
    # The file is a GATE, never the brief's source (see below).
    architecture_md_path = resolved_workspace_dir / "render" / "architecture.md"
    if not architecture_md_path.is_file():
        raise EnrichmentError(
            f"{path} has no rendered document at {architecture_md_path} — run "
            f"`sextant module render {path}` first"
        )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    # Built only now that a rendered document is confirmed on disk (2K Task 7
    # fix round 1, CRITICAL C1b): `ToolExecutor` refuses a jailed root that
    # does not exist, and `workspace_dir/"render"` genuinely does not exist
    # for an analysed-but-unrendered workspace — the exact case just refused
    # above, with this composition's own message. Building the jail any
    # earlier would trade that honest message for `ToolExecutor`'s generic
    # missing-root one, which was the live failure the fix round 1 review
    # actually reproduced.
    executor = _tool_executor_for(path, resolved_workspace_dir, redactor)
    roots = _jailed_roots_of(path, resolved_workspace_dir)

    workspace = DuckDbWorkspace(db_path)
    try:
        # The brief's document is assembled IN MEMORY, machine-only — never
        # the bytes already on disk (2K final review, F1): after one
        # `enrich`, the on-disk file is the ENRICHED one, and reading it
        # would feed a second run its own prior claims as if they were
        # findings.
        sections, _ = _assembled_sections(
            path, workspace, metadata, redactor, overlay=None, stale=frozenset()
        )
        architecture_md = markdown_document(sections)
        try:
            brief = enrich_stage.compose(
                workspace,
                path,
                instructions,
                architecture_md,
                metadata,
                redactor,
                tuple(executor.definitions()),
                roots,
            )
        except enrich_stage.NotRenderedError as refused:
            raise EnrichmentError(str(refused)) from refused

        if dry_run:
            brief_path = resolved_workspace_dir / "enrich-brief.json"
            brief_path.write_text(
                json.dumps(
                    {
                        "prompt": brief.prompt,
                        "tool_definitions": [
                            _tool_definition_json(d) for d in brief.tool_definitions
                        ],
                        "jailed_roots": [str(r) for r in brief.jailed_roots],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            instructions_copy = resolved_workspace_dir / "enrich-instructions.md"
            instructions_copy.write_text(instructions, encoding="utf-8")
            return _EnrichOutcome(
                overlay_path=None,
                brief_path=brief_path,
                instructions_copy_path=instructions_copy,
                markdown=None,
                html=None,
                accepted=0,
                refused=0,
                partial_reason=None,
            )

        # `metadata.json`'s own bytes stand in for "the graph" the run went
        # against (D06 §3's "one run of one model against one graph"),
        # deterministic and already on disk — cheaper than a bespoke
        # whole-workspace hash. Honestly imprecise both ways, stated rather
        # than implied: OVER-sensitive, because the dump embeds
        # `provenance.commit`, so the fingerprint moves on every commit even
        # when nothing the overlay actually references changed — it is
        # informational, read by a person, never compared bit-for-bit by any
        # code in this repository; UNDER-sensitive, because it is a set of
        # COUNTS (endpoint totals per protocol, gap lists), not identities —
        # two graphs with the same shape but different symbols underneath
        # (an endpoint swapped for another of the same protocol) hash
        # identically. Detecting that would need a fingerprint over the
        # actual rows, which is D06's own manifest-hash story (Task 8), not
        # this field's job.
        workspace_fingerprint = "sha256:" + hashlib.sha256(metadata_path.read_bytes()).hexdigest()

        if ingest_path is not None:
            if agent_name is None or model_name is None:
                raise EnrichmentError(
                    "--ingest needs --agent and --model to label the overlay's provenance "
                    "(no adapter runs, so nothing else can say who produced the answer)"
                )
            answers_text = ingest_path.read_text(encoding="utf-8")
            transcript: tuple[dict[str, object], ...] = ()
            partial, partial_reason = False, None
        else:
            # Defaults only apply to a LIVE run — never to `ingest_path`'s
            # own `agent_name is None` check just above, which stays a hard
            # requirement.
            if agent_name is None:
                agent_name = "tradewind"
            if auth_name is None:
                auth_name = "subscription"
            known = ", ".join(sorted(AGENT_REGISTRY))
            if agent_name not in AGENT_REGISTRY:
                raise EnrichmentError(f"unknown --agent {agent_name!r} — known agents: {known}")
            if model_name is None:
                raise EnrichmentError("--model is required")
            try:
                agent = AGENT_REGISTRY[agent_name](
                    auth=auth_name,
                    model=model_name,
                    max_turns=max_turns,
                    session_store=session_store,
                )
            except ValueError as refused:
                # `TradewindAgent.__init__`'s own validation (the api-key
                # ceiling above all): a bad flag value is the user's own
                # input written wrong, not a crash.
                raise EnrichmentError(str(refused)) from refused
            try:
                answers = agent.run(brief, executor)
            except EnrichmentAgentError as refused:
                raise EnrichmentError(str(refused)) from refused
            answers_text = answers.text
            transcript = tuple(answers.transcript)
            partial, partial_reason = answers.partial, answers.partial_reason

        try:
            result = enrich_stage.validate_and_finish(
                answers_text,
                workspace,
                path,
                redactor,
                agent_name,
                model_name,
                instructions_hash,
                workspace_fingerprint,
                partial=partial,
                partial_reason=partial_reason,
                transcript=transcript,
            )
        except (
            enrich_stage.MalformedAnswersError,
            enrich_stage.EmptyPartialAnswerError,
        ) as refused:
            raise EnrichmentError(str(refused)) from refused

        # Written BEFORE assembly, deliberately (2K Task 7 fix round 1): the
        # overlay IS the run's record — a later assembly failure must not
        # lose it.
        overlay_path = enrichment_file(path, _results_name_of(path, workspace_dir))
        overlay_path.write_text(
            result.overlay.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8"
        )

        # The workspace record (2K Task 7 ruling 4): every tool call, and
        # one final line naming exactly how the run ended.
        transcript_path = resolved_workspace_dir / "enrich-transcript.jsonl"
        with transcript_path.open("w", encoding="utf-8") as handle:
            for entry in result.transcript:
                handle.write(json.dumps(entry, sort_keys=True, default=repr) + "\n")
            handle.write(
                json.dumps(
                    {
                        "event": "run_summary",
                        "partial": result.partial,
                        "partial_reason": result.partial_reason,
                        "refusals": [
                            {"index": r.index, "reason": r.reason} for r in result.refusals
                        ],
                    },
                    sort_keys=True,
                )
                + "\n"
            )

        # The user-visible report (2K design §6/Task 7 ruling 4): a refused
        # claim named by position and reason, and an honest word about a run
        # that did not end cleanly — before either is buried in a file, and
        # (fix round 1, MAJOR-1) before the assembly below, which can still
        # raise: a report already printed is a report a `ClaimRedactionError`
        # two lines later cannot take back.
        if on_report is not None:
            for refusal in result.refusals:
                on_report(f"refused claim {refusal.index}: {refusal.reason}")
            if result.partial:
                on_report(
                    f"partial answer ({result.partial_reason}) — overlay reflects what exists"
                )

        try:
            stale = _stale_of(result.overlay, workspace, path, redactor)
            sections, module_id = _assembled_sections(
                path, workspace, metadata, redactor, result.overlay, stale
            )
        except ClaimRedactionError as refused:
            raise EnrichmentError(str(refused)) from refused
        markdown_target, html_target = _write_rendered_outputs(
            resolved_workspace_dir, sections, module_id
        )
    finally:
        workspace.close()

    return _EnrichOutcome(
        overlay_path=overlay_path,
        brief_path=None,
        instructions_copy_path=None,
        markdown=markdown_target,
        html=html_target,
        accepted=len(result.overlay.claims),
        refused=len(result.refusals),
        partial_reason=result.partial_reason,
    )


def enrich(
    path: Path,
    *,
    agent: str = "tradewind",
    auth: str = "api-key",
    max_turns: int | None = None,
    dry_run: bool = False,
    ingest: Path | None = None,
) -> EnrichResult:
    """Runs one enrichment over the workspace `analyze`/`render` left at
    `path` — the library equivalent of `sextant module enrich`. `auth`
    defaults to `"api-key"`, the opposite of the CLI's own `"subscription"`
    default (module docstring: a library host is a service with no login).
    `model` has no facade parameter — it comes from `path`'s own
    `.sextant.yml enrich: model:`, the same source the CLI falls back to
    when `--model` is absent; a module with neither is refused exactly as
    the CLI refuses a bare `--agent`/no `--model` invocation. `agent`/`auth`
    are the ASYMMETRIC case (fix round 1, MINOR-11): both are real Python
    defaults here, never `None`, so — unlike `model`/`max_turns`, which fall
    back to `.sextant.yml enrich:` whenever this call's own value is left at
    its default — a module's own `enrich: agent:`/`auth:` config keys are
    never consulted through this facade at all; pass them explicitly to
    override this call's own default instead of relying on the file.

    Blocks until the run is done — including any network call the agent
    makes. Calling this from inside an already-running event loop reaches
    `TradewindAgent`'s own `asyncio.run` nested, which fails; use
    `enrich_async` there instead (module docstring)."""
    outcome = _enrich(
        path,
        workspace_dir=None,
        agent_flag=agent,
        model_flag=None,
        max_turns_flag=max_turns,
        auth_flag=auth,
        dry_run=dry_run,
        ingest_path=ingest,
    )
    return EnrichResult(
        overlay=outcome.brief_path if dry_run else outcome.overlay_path,
        accepted=outcome.accepted,
        refused=outcome.refused,
        partial_reason=outcome.partial_reason,
    )


async def enrich_async(
    path: Path,
    *,
    agent: str = "tradewind",
    auth: str = "api-key",
    max_turns: int | None = None,
    dry_run: bool = False,
    ingest: Path | None = None,
) -> EnrichResult:
    """`enrich`, awaited — the same composition, run on a worker thread
    (module docstring's own "`enrich_async`" section states why): safe to
    call from inside an async service's own running event loop, unlike the
    plain synchronous `enrich`. Two costs that section also states: one
    blocked executor thread for the full run per concurrent call, and no
    real cancellation — a cancelled `await` leaves the worker finishing
    (and still writing the overlay/documents) regardless."""
    return await asyncio.to_thread(
        enrich,
        path,
        agent=agent,
        auth=auth,
        max_turns=max_turns,
        dry_run=dry_run,
        ingest=ingest,
    )


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------


def _export(path: Path, *, workspace_dir: Path | None, out_dir: Path | None = None) -> ExportResult:
    """`export`'s own composition, shared by the public `export()` and
    `cli/app.py`'s `module_export`. Reads what `analyze` left — it never
    re-analyzes (M08)."""
    resolved_workspace_dir = _workspace_dir_of(path, workspace_dir)
    _refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    commit = str(metadata["provenance"]["commit"])
    bundle_name = re.sub(r"[^A-Za-z0-9._-]", "-", str(metadata["module"]["id"])) + "@" + commit
    bundle = (out_dir or resolved_workspace_dir / "bundles") / bundle_name

    redactor = _redactor_for(path)
    workspace = DuckDbWorkspace(db_path)
    try:
        tables = workspace.export_tables(bundle, redactor)
        facts_files = workspace.export_facts(bundle, redactor)
        # F8 §9.3 (W35). A third projection beside `graph/` and `render/`: the same rows,
        # joined to a file and a line, in the shape a machine reader greps. Derived from
        # the tables inside the same open workspace, so the index and the dataset it
        # indexes can never be two different runs.
        index_files = write_index(
            bundle,
            symbols=workspace.query("located_symbols"),
            documents=workspace.query("located_documents"),
            call_edges=workspace.query("call_edges"),
            implementations=workspace.query("implementations"),
            annotations=workspace.query("located_annotations"),
            endpoints=workspace.query("endpoints"),
            roots=workspace.query("roots"),
            shapes=workspace.query("shapes"),
            shape_fields=workspace.query("shape_fields"),
            source_roots=[str(root) for root in metadata["module"].get("source_roots", [])],
            module_root=path,
            redactor=redactor,
        )
    finally:
        workspace.close()

    # Both rendered documents travel with the bundle when `render` has
    # already produced them (2K design §6b) — copied verbatim, already
    # masked at the render exit.
    render_dir = resolved_workspace_dir / "render"
    shipped_render: list[str] = []
    for rendered in ("architecture.md", "architecture.html"):
        source = render_dir / rendered
        if source.is_file():
            (bundle / "render").mkdir(parents=True, exist_ok=True)
            (bundle / "render" / rendered).write_bytes(source.read_bytes())
            shipped_render.append(rendered)

    write_manifest(
        bundle / "manifest.json",
        metadata,
        source={"repo": _remote_of(path), "commit": commit},
        # Copied from what `analyze` recorded. Recomputed ONLY for a workspace analysed before
        # `analyze` recorded it, whose metadata has no such key.
        catalog_hash=metadata.get("catalog_hash") or _catalog_hash(catalogs_dir()),
        redaction_set_hash=redactor.rule_set_hash,
        module_commit=_module_commit_of(path),
        tables=tables,
        facts_files=facts_files,
        render=shipped_render,
        index=index_files,
    )
    return ExportResult(bundle=bundle)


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


# The questions `query` answers, in their order — re-exported so a caller reads the set
# from the facade it calls rather than from the application layer behind it.
QUESTIONS = _QUESTIONS


def query(
    path: Path, question: str, *, symbol: str, workspace: Path | None = None
) -> list[dict[str, object]] | dict[str, list[dict[str, object]]]:
    """One of the six module-scope questions (`QUESTIONS`: source, callers, callees,
    implementations, uses, impact) about `symbol`, answered from the workspace `analyze`
    left at `path` — in process, with no CLI equivalent (spec 2026-10-22 §5).

    A list of `{"symbol", "file", "line_start", "line_end"}` sorted by symbol, or for
    `impact` the three partitions `{"definite", "possible", "unknown_regions"}`. Each
    `unknown_regions` entry is `{"symbol", "reason"}`, whose `symbol` is a caller's full
    symbol for a call whose callee body was not read, and an ancestor's bare descriptor for
    an ancestor this workspace never scanned. Reads the workspace and never re-analyzes. Raises `NotAnalyzedError` where `render` would, and
    `ConfigurationError` for a question that is not one of the six or a symbol the
    workspace does not hold.

    `workspace` names the results folder to read, as `render`'s `--workspace` does: a
    folder that holds several modules (Android design M6) needs it, and the refusal there
    names each module's `workspace=<path>`."""
    workspace_dir = _workspace_dir_of(path, workspace)
    _refuse_if_unanalyzed(path, workspace_dir, lambda results: f"workspace={results}")
    graph = DuckDbWorkspace(workspace_dir / "workspace.duckdb")
    try:
        return answer(graph, question, symbol=symbol)
    except QuestionRefused as refused:
        raise ConfigurationError(str(refused)) from refused
    finally:
        graph.close()


def export(path: Path) -> ExportResult:
    """Exports the workspace `analyze` left at `path` as a D06 bundle
    (Parquet plus a manifest) — the library equivalent of `sextant module
    export`. Raises `NotAnalyzedError` where the CLI would refuse for the
    same reason."""
    return _export(path, workspace_dir=None)


_DEFAULT_DIFF_OPTIONS = DiffOptions()


def _side_redactor(path: Path, side: BoundarySource) -> Redactor:
    """The exit one diff side is masked through: the built-ins for a bundle (masked at
    export; its recorded hash is what it is compared on), its module's own for a workspace.

    A workspace is its module's only where it IS that module's `.sextant` — the layout
    `analyze` writes by default. One placed by `--workspace DIR` has `DIR.parent` above it,
    which is not known to be the module, and reading that directory's `.sextant.yml` (or
    none) would mask the side by rules nobody declared for it: refused, by name."""
    if side.is_bundle:
        return Redactor.from_rules()
    root = side.module_root
    # A results sub-folder (`<module>/.sextant/<name>`, Android design M6) is one level
    # deeper: its module is the folder that holds that `.sextant`.
    if root is not None and root.name == ".sextant":
        root = root.parent
    if root is None or path.resolve() not in (
        root.resolve(),
        _workspace_dir_of(root, None).resolve(),
        _workspace_dir_of(root, None, path.name).resolve(),
    ):
        raise DiffRefusedError(
            f"cannot diff {path}: it is a workspace outside its module's `.sextant` "
            "directory, so which `.sextant.yml` names its redaction rules is unknown — "
            "diff `<module>`, `<module>/.sextant` or `<module>/.sextant/<name>`"
        )
    return _redactor_for(root)


def diff(
    a: Path,
    b: Path,
    *,
    options: DiffOptions = _DEFAULT_DIFF_OPTIONS,
    out: Path | None = None,
) -> DiffResult:
    """What changed at the boundary from `a` to `b`, two analyses of one module
    — the library equivalent of `sextant module diff`. Each side is a module,
    its `.sextant` workspace, or an exported bundle directory.

    Each side is masked under its OWN rules (spec §3d): a workspace side's module's
    `.sextant.yml` (`_redactor_for` at its module root, exactly as `export` would mask it),
    a bundle side's the rules its exporter recorded, the bundle being masked already. Two
    sides whose rule sets differ are refused like the other producer stamps; allowed, both
    are masked by the union of the two — except that a BUNDLE side's own extra `redact:`
    rules cannot be applied to the other side, because only their hash travels in its
    manifest. When `out` is given the diff's JSON is written there, parents created.

    Raises `NotAnalyzedError` where a side is neither a workspace nor a bundle (naming what
    was looked for — a bundle exported by an older Sextant lacks a table), and
    `DiffRefusedError` where the two cannot be compared or a workspace side sits outside
    its module's `.sextant` directory, so no `.sextant.yml` is known to mask it. Both sides
    are opened read-only and closed before returning."""
    sources: list[BoundarySource] = []
    try:
        for path in (a, b):
            try:
                sources.append(BoundarySource.open(path, open_read_only))
            except NotABoundarySource as refused:
                # `diff` takes a results folder, not `--workspace`, so a folder of several
                # modules names each results folder to give it (Android design M6).
                _refuse_if_shared_folder(path)
                raise NotAnalyzedError(
                    f"cannot diff {path}: {refused.looked_for} — analyze the module "
                    f"(`sextant module analyze`), or export the bundle again with this Sextant."
                ) from refused
        redactors = [_side_redactor(path, side) for path, side in zip((a, b), sources)]
        try:
            found = diff_sources(
                sources[0],
                sources[1],
                redactors[0],
                redactors[1],
                allow_producer_change=options.allow_producer_change,
            )
        except DiffRefused as refused:
            raise DiffRefusedError(str(refused)) from refused
    finally:
        for source in sources:
            source.close()

    if out is None:
        return DiffResult(diff=found, written=None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(found.to_json(), sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return DiffResult(diff=found, written=out)


def observability(path: Path) -> ObservabilityMap:
    """Which boundary kinds this analysis could see, per kind and with the reasons — the
    library equivalent of reading `observability` out of `metadata.json` (FR-23). `path` is
    a module, its `.sextant` workspace, or an exported bundle directory.

    The map is the one the analysis RECORDED (a workspace's `metadata.json`, or a bundle's
    `manifest.json`, which copied it), returned as written and never re-derived. Only a file
    written before the map existed has none, and then it is computed from the measurements
    that file carries — the labelled degraded map, never an error.

    Raises `NotAnalyzedError` where `path` holds neither a bundle nor a workspace."""
    if (path / "manifest.json").is_file():
        document = path / "manifest.json"
    else:
        found = [one / "metadata.json" for one in (path, _workspace_dir_of(path, None))]
        document = next((one for one in found if one.is_file()), found[0])
    try:
        recorded = json.loads(document.read_text(encoding="utf-8"))
    except (OSError, ValueError) as refused:
        # Like `diff`, this takes a results folder: a folder of several modules names
        # each one (Android design M6).
        _refuse_if_shared_folder(path)
        raise NotAnalyzedError(
            f"no analysis found at {path} — run `sextant module analyze {path}` first."
        ) from refused
    if not isinstance(recorded, dict):
        raise NotAnalyzedError(
            f"{document} is not a JSON object — run `sextant module analyze {path}` again."
        )
    if isinstance(recorded.get("observability"), dict):
        return ObservabilityMap.from_json(recorded["observability"])
    return observability_of(recorded)
