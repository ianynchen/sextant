"""Defines the typed values each API call exchanges with its caller."""

from dataclasses import dataclass
from pathlib import Path

from sextant.application.boundary.diff import Diff

# Frozen, no methods, nothing printed by any of them.


@dataclass(frozen=True)
class AnalyzeOptions:
    """How `analyze` runs — the knobs the CLI has (spec 2026-10-22 §5), and a fourth,
    `memory_limit_mb`, ordered by the user 2026-11-21 (spec
    `docs/superpowers/specs/2026-11-21-memory-limit-flag-design.md`). `allow_resolve` lets
    detection ask the build tool online once (`--allow-resolve`); `shadow` records the candidate value conversions (`--shadow`);
    `workspace_dir` puts a single module's workspace there instead of `<path>/.sextant`
    (`--workspace`), and is refused for a multi-module root as the CLI refuses it.
    `memory_limit_mb` keeps the whole run inside that many MiB, 2048 at least
    (`--memory-limit`); one that needs more finishes, and `AnalyzeResult.memory_warning` says so."""

    allow_resolve: bool = False
    shadow: bool = False
    workspace_dir: Path | None = None
    memory_limit_mb: int | None = None


@dataclass(frozen=True)
class EnrichOptions:
    """How `enrich_outcome_of` runs — the flags of `sextant module enrich`. None is a flag not
    given: the module's own `.sextant.yml enrich:` answers, then the default. `dry_run` writes
    the brief and runs no agent; `ingest` reads the answers from a file, and `agent` and
    `model` then only label them."""

    agent: str | None = None
    model: str | None = None
    max_turns: int | None = None
    auth: str | None = None
    dry_run: bool = False
    ingest: Path | None = None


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
    exactly what shadow mode must not move.

    `memory_warning` is what a run that needed more than `memory_limit_mb` says: the measured
    peak, and the module and step that first went over. The result is complete all the same."""

    modules: tuple[ModuleOutcome, ...]
    value_resolutions: int | None = None
    memory_warning: str | None = None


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
