"""Enriches a module's document with model claims."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sextant.agents import AGENT_REGISTRY
from sextant.agents.defaults import DEFAULT_MAX_TURNS
from sextant.api.errors import EnrichmentError
from sextant.api.layout import refuse_if_unanalyzed, results_name_of, workspace_dir_of
from sextant.api.module_settings import enrich_defaults_for, redactor_for
from sextant.api.rendering import assembled_sections, stale_of, write_rendered_outputs
from sextant.api.results import EnrichResult
from sextant.application.enrich.tools import ToolDefinition, ToolExecutor
from sextant.application.ports.enrichment import EnrichmentAgentError
from sextant.application.stages import enrich as enrich_stage
from sextant.domain.enrichment import enrichment_file
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.redaction import Redactor
from sextant.egress.render.claim_interleave import ClaimRedactionError
from sextant.egress.render.markdown_lines import markdown_document
from sextant.resources import instructions_path
from sextant.storage.duckdb.workspace import DuckDbWorkspace


@dataclass(frozen=True)
class _EnrichOutcome:
    """The internal composition's own result — a superset of the public
    `EnrichResult`, carrying what only `cli/app.py`'s thin wrapper needs to
    print: both dry-run paths (the public result folds down to one), and the
    other two written documents. The per-claim refusal report itself is NOT
    a field here (fix round 1, MAJOR-1) — it is handed to `on_report` at the
    one moment BASE printed it, inside `enrich_outcome_of` itself, before this object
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
    # same reason every other refusal of the API is: an environment the
    # caller wiring this jail up needs to fix, not a crash in the tool.
    except (ValueError, RuntimeError) as refused:
        raise EnrichmentError(str(refused)) from refused


def _tool_definition_json(definition: ToolDefinition) -> dict[str, object]:
    return {
        "name": definition.name,
        "description": definition.description,
        "schema": definition.schema,
    }


def enrich_outcome_of(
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
    pass moved that report to `cli/app.py`, printed only after `enrich_outcome_of`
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
    resolved_workspace_dir = workspace_dir_of(path, workspace_dir)
    refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"

    redactor = redactor_for(path)
    defaults = enrich_defaults_for(path)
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
        sections, _ = assembled_sections(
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
        overlay_path = enrichment_file(path, results_name_of(path, workspace_dir))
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
            stale = stale_of(result.overlay, workspace, path, redactor)
            sections, module_id = assembled_sections(
                path, workspace, metadata, redactor, result.overlay, stale
            )
        except ClaimRedactionError as refused:
            raise EnrichmentError(str(refused)) from refused
        markdown_target, html_target = write_rendered_outputs(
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
    default (the docstring of `sextant.api`: a library host is a service with no
    login).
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
    `enrich_async` there instead (the docstring of `sextant.api`)."""
    outcome = enrich_outcome_of(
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
    (the "`enrich_async`" section of `sextant.api`'s docstring states why): safe to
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
