"""Runs the resolve passes over a loaded workspace in their one order."""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from sextant.application.ports.catalogs import CatalogSource
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.run import Outcome, Pass, Resolve, SkippedCatalog
from sextant.application.resolve.passes import (
    bean_conditions,
    call_edges,
    dispatch_hops,
    dispatch_registrations,
    endpoint_attributes,
    endpoints,
    environment_divergence,
    format,
    path_prefix,
    protocol_hint,
    reachability,
    receiver_binding,
    request_requirements,
    resolved_schedules,
    return_flow,
    roots,
    routing_conflicts,
    rpc_hops,
    self_calls,
    self_exchange,
    service_identity,
    settings_modules,
    shadow,
)
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.application.resolve.rules import config
from sextant.application.resolve.rules.config import scope_config_models, with_config_model
from sextant.application.resolve.shapes import contracts, parse_binding

_log = logging.getLogger(__name__)

# Every pass of a resolve, in the order they run. What a pass must follow is its own to say
# (`Pass.after`); the rest of this order is free.
PASSES: tuple[Pass, ...] = (
    config.PASS,
    return_flow.PASS,
    call_edges.PASS,
    receiver_binding.PASS,
    settings_modules.PASS,
    endpoints.PASS,
    self_calls.PASS,
    rpc_hops.PASS,
    dispatch_registrations.PASS,
    dispatch_hops.DISPATCH_HOPS,
    dispatch_hops.KEY_HANDLERS,
    path_prefix.PASS,
    contracts.PASS,
    parse_binding.PASS,
    service_identity.PASS,
    environment_divergence.PASS,
    protocol_hint.PASS,
    request_requirements.PASS,
    bean_conditions.PASS,
    resolved_schedules.PASS,
    endpoint_attributes.PASS,
    self_exchange.PASS,
    routing_conflicts.PASS,
    roots.PASS,
    format.PASS,
    reachability.PASS,
    shadow.PASS,
)


@contextmanager
def _timed(pass_name: str) -> Iterator[None]:
    """Seconds one resolve pass took, logged at INFO once it returns (`OI-68`).

    The per-pass table that entry carries was produced by a throwaway script every
    time it was needed; this makes the instrument standing. It changes nothing the
    pass does — the log line is the whole effect — and the line has the shape of
    `RichProgress`'s plain fallback (label, then seconds to one decimal), so the two
    read alike on a terminal that shows both. `logging` rather than the `Progress`
    port because a pass is not a stage: the port renders five rows a user watches,
    and fifteen more would be noise there and are a profile here, off by default
    until a caller raises the level."""
    started = time.perf_counter()
    try:
        yield
    finally:
        _log.info("%s  %.1fs", pass_name, time.perf_counter() - started)


@dataclass(frozen=True)
class ResolveReport:
    facts_loaded: int
    endpoints: list[dict[str, object]] = field(default_factory=list)
    skipped_catalogs: list[SkippedCatalog] = field(default_factory=list)
    # How many catalogs that RAN feed each boundary kind (spec 2026-10-22 §4b); kinds with
    # none are absent. Written to `metadata.json` because a bundle's reader has no catalogs.
    catalogs_run: dict[str, int] = field(default_factory=dict)
    coverage: dict[str, object] = field(default_factory=dict)
    shapes: list[dict[str, object]] = field(default_factory=list)
    # The two NON-WIRE families (2O design §4): work the framework starts on a
    # clock, and which exceptions the module answers. Carried on the report
    # beside `endpoints` and `shapes` — never inside them — because the
    # endpoint table is wire-true and neither of these has a wire identity at
    # all. Empty lists for a module that schedules nothing and handles nothing,
    # which is the same answer their pre-declared tables give.
    scheduled_work: list[dict[str, object]] = field(default_factory=list)
    # What the REPOSITORY configures for a placeholder schedule, per environment (spec
    # 2026-10-23-configured-schedules §3b), beside `scheduled_work` and never inside it: the
    # job keeps one row and stays `unresolved`, and the document states these values under it.
    resolved_schedules: list[dict[str, object]] = field(default_factory=list)
    error_handlers: list[dict[str, object]] = field(default_factory=list)
    # The conditions every BEAN carries, one row per (bean, route, condition, environment)
    # (spec 2026-10-22-conditional-beans §2): what every derived row finds through its own
    # code's owner class, and the document's detail lines are derived from these rows and
    # `bean_presence` below, and from nothing else (spec 2026-10-21-conditional-controllers).
    bean_conditions: list[dict[str, object]] = field(default_factory=list)
    # Where each conditional bean EXISTS, per environment — the one answer to "does this exist
    # here" (OR across a bean's routes, AND within one), which "holds in N of M" is read from.
    bean_presence: list[dict[str, object]] = field(default_factory=list)
    # The bean each code symbol belongs to (own symbol, then owner class), from the workspace's
    # one rule — the documents read it rather than re-deriving it (Task 5, ruling 1).
    symbol_beans: list[dict[str, object]] = field(default_factory=list)
    # Which candidates of each narrowed call site exist in each environment (spec §3), which a
    # trace block states under the site.
    candidate_presence: list[dict[str, object]] = field(default_factory=list)
    # Where each registered row exists when the calls registering it run only under tests the
    # analysis does not decide (OI-368), keyed by the row's `row_id`.
    endpoint_existence: list[dict[str, object]] = field(default_factory=list)
    # Where a config row exists when the write its value was read through runs under a test
    # not decided (ruled 2026-11-27), by `(environment, key)`.
    config_existence: list[dict[str, object]] = field(default_factory=list)
    # The types the expansion reached and could not open: no field facts and
    # no catalog entry describing them. Carried rather than counted, because a
    # count cannot be acted on and a catalog only grows from observation
    # (FR-17).
    unexpanded_types: tuple[str, ...] = ()
    # Spec 2026-09-22 §7a: how many rows shadow mode recorded, and 0 on every ordinary
    # analysis. Carried so a `--shadow` run can SAY what it recorded — the failure mode
    # this number exists to expose is a flag that silently did not arrive, which leaves an
    # empty table and reads to a reviewer as "nothing would resolve".
    value_resolutions: int = 0


def coverage_of(workspace: Workspace) -> dict[str, object]:
    """`coverage`, plus FR-17 clause 3's distributions (F8 §9.5, W38).

    **How many files we OPENED and how much we UNDERSTOOD are different numbers**, and
    until this the report carried only the first: `{documents, partial_documents}`. Every
    resolution figure quoted about this project came from a throwaway script written once
    and discarded; these make them standing.

    Three buckets rather than the one the design names, and the reason is the design's own
    warning about the one. `resolution` reads **100% `resolved` on two of the four measured
    corpora** — mall-admin 24,591 of 24,591, jhipster 1,686 of 1,686 — which looks perfect
    and says almost nothing: naming the target a compiler wrote is easy, and reading its
    BODY is the work. `reach` is the number that answers the question the row was added
    for (`mall-admin` 78%, the other three 32%), and `method_resolution` says WHY a body
    was missed — `external` (a type in an unscanned jar) is a scanning decision, while
    `not_readable` would be a defect, and a found body counts as `resolved`.

    Shipping the distribution alone would satisfy the row's letter and leave the standing
    instrument reading 100% forever.
    """
    coverage = dict(workspace.query("coverage")[0])
    for key, named, unit in (
        ("resolution", "resolution_distribution", "edges"),
        ("reach", "reach_distribution", "edges"),
        ("method_resolution", "method_resolution_distribution", "methods"),
    ):
        # Sorted by the query, and a dict of counts rather than a list of rows: a reader
        # asks "how many `external`", never "what was the third bucket". The
        # bucket names differ per distribution and each is the column's own vocabulary —
        # `resolution` holds `resolved` or `narrowed` (`call_edges` writes `NARROWED if
        # len(callees) > 1 else RESOLVED`), and on a call whose owner was left to the
        # resolver also `partial` (a binding some path did not reach) or `unresolved`
        # (nothing bound it, spec 2026-11-06 §3b).
        coverage[key] = {str(row["bucket"]): int(str(row[unit])) for row in workspace.query(named)}
    return coverage


def resolve(
    workspace: Workspace,
    fact_root: Path,
    catalogs: CatalogSource,
    capabilities: set[str],
    # Spec 2026-09-22 §7a. Defaulted OFF, so every existing caller — every test
    # that builds this pipeline by hand, and every ordinary `analyze` — resolves
    # exactly what it resolved before this parameter existed. On, one extra pass
    # runs at the very bottom and writes one table nothing reads; it publishes
    # nothing and moves no row anywhere else.
    shadow: bool = False,
) -> ResolveReport:
    """Facts in, graph out. Language-blind: it branches on capabilities, never
    on names (M04)."""
    with _timed("load_facts"):
        loaded = workspace.load_facts(fact_root)
    declared = with_config_model(scope_config_models(workspace, catalogs.load()))
    # `resolved_config` is the first PIPELINE-declared capability (D02 §1): every other one is
    # the scanner's that produced the facts, and this one is earned by the first pass, which
    # every engine follows.
    run = Resolve(workspace, declared, capabilities | {"resolved_config"}, shadow=shadow)
    # Before any table is emptied, so that a broken catalog leaves the last resolve's rows.
    run.kept(declared_catalogs)
    outcome = Outcome()
    for one in PASSES:
        for table in one.empties:
            workspace.derive(f"{table}_reset")
        with _timed(one.name):
            outcome = outcome.joined(one.run(run))
    return report_of(
        workspace,
        facts_loaded=loaded,
        skipped_catalogs=list(outcome.skipped),
        catalogs_run=dict(outcome.catalogs_run),
        unexpanded_types=outcome.unexpanded_types,
        value_resolutions=outcome.value_resolutions,
    )


def report_of(
    workspace: Workspace,
    *,
    facts_loaded: int,
    skipped_catalogs: list[SkippedCatalog],
    catalogs_run: dict[str, int],
    unexpanded_types: tuple[str, ...],
    value_resolutions: int,
) -> ResolveReport:
    """A resolve's report: its rows read off the workspace's tables, and the rest as the
    resolve that wrote those tables counted it. One function, so a re-run that keeps the
    previous resolve (OI-325, `stages/analyze.py`) reports what that resolve reported."""
    return ResolveReport(
        facts_loaded=facts_loaded,
        value_resolutions=value_resolutions,
        endpoints=workspace.query("endpoints"),
        skipped_catalogs=skipped_catalogs,
        catalogs_run=catalogs_run,
        coverage=coverage_of(workspace),
        shapes=workspace.query("shapes"),
        scheduled_work=workspace.query("scheduled_work"),
        resolved_schedules=workspace.query("resolved_schedules"),
        error_handlers=workspace.query("error_handlers"),
        bean_conditions=workspace.query("bean_conditions"),
        bean_presence=workspace.query("bean_presence"),
        symbol_beans=workspace.query("symbol_beans"),
        candidate_presence=workspace.query("candidate_presence"),
        endpoint_existence=workspace.query("endpoint_existence"),
        config_existence=workspace.query("config_existence"),
        unexpanded_types=unexpanded_types,
    )
