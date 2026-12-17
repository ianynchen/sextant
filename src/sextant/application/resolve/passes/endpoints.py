"""Runs each catalog's engine in its turn, behind the gates that skip one (D02 §2, §3).

Which engines there are, and what is true of each, is `resolve/engines`'; this names no style.
What a catalog says is read, and a broken one refused, in `declared_catalogs`."""

from collections import Counter

from sextant.application.boundary.observability import (
    SKIP_MISSING_CAPABILITY,
    SKIP_SUPERSEDED,
)
from sextant.application.boundary.vocabulary import kinds_fed_by
from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve import engines
from sextant.application.resolve.base.capabilities import missing_capabilities
from sextant.application.resolve.base.dependencies import declared_coordinates, dependency_gate
from sextant.application.resolve.base.run import After, Outcome, Pass, Resolve, SkippedCatalog
from sextant.application.resolve.passes.channel_bindings import mint_channel_rows
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs


def _feeds(catalog: Catalog) -> tuple[str, ...]:
    """What `kinds_fed_by` says of this catalog. `Catalog` carries a `shape_model`'s three
    blocks resolved, not the model's name, so "names a shape model" is read as "has any of
    the three". A catalog could declare the blocks itself instead of naming a model, and
    would then feed `data-contract` all the same, since it expands shapes; none shipped
    does, so today the two readings select the same 70 catalogs."""
    return kinds_fed_by(
        catalog.style,
        catalog.direction,
        bool(catalog.serialization or catalog.nullability or catalog.known_types),
    )


def derive_endpoints(resolve: Resolve) -> Outcome:
    """Runs each catalog of the run whose required capabilities are met, and reports the
    rest, with how many catalogs that RAN feed each kind. A skipped catalog is never silent
    (M04, FR-17), and the run count is the other half of what the observability map needs
    (spec 2026-10-22 §4b): `not-observable` is "nothing that feeds this kind ran", which only
    the count can say. Only kinds with a count appear."""
    workspace = resolve.workspace
    # The order decides which row stands where two catalogs mint one wire identity: the first
    # (`insert_endpoints.sql`). `Turn` says what each turn is for; the rest is for determinism
    # only (NFR-1), inbound before outbound and then the loader's own file order.
    ordered = sorted(
        (one for one in resolve.kept(declared_catalogs) if one.runs),
        key=lambda one: (
            one.engine.turn(one.catalog, one.words),
            one.catalog.direction != "inbound",
            str(one.catalog.source),
        ),
    )
    skipped = []
    running = []
    for one in ordered:
        catalog = one.catalog
        missing = missing_capabilities(catalog, resolve.capabilities)
        if missing:
            skipped.append(
                SkippedCatalog(catalog.id, missing, _feeds(catalog), SKIP_MISSING_CAPABILITY)
            )
            continue
        # The second gate (2O design §2a, ruling R9), reported through the
        # same channel as the first: a style whose framework rule is
        # CONDITIONAL on a dependency must not derive for a module whose build
        # does not declare it, and must not degrade silently when the question
        # cannot be answered (`Engine.dependency_gated`).
        unmet = dependency_gate(workspace, catalog, one.engine.dependency_gated)
        if unmet is not None:
            cause, reason = unmet
            skipped.append(SkippedCatalog(catalog.id, (reason,), _feeds(catalog), cause))
            continue
        # The third gate (B/C Task 10 fix round 1): `detect.superseded_by`'s
        # negative twin of `detect.coordinates`. Two catalogs may read the
        # SAME evidence — JAX-RS's own annotations, which Quarkus REST
        # implements with — while their rules genuinely differ, and the
        # merge's insert-if-absent guard (`insert_endpoints.sql`) has no
        # notion of which catalog is more specific, only a filename
        # tie-break. Where the module's build records one of a catalog's
        # `detect_superseded_by` coordinates, the framework's own fact is
        # that the superseding artifact IS the implementation there, so this
        # catalog must not run at all rather than win — or lose — that race.
        superseded = _superseded_by(workspace, catalog)
        if superseded is not None:
            skipped.append(
                SkippedCatalog(
                    catalog.id, (f"superseded by {superseded}",), _feeds(catalog), SKIP_SUPERSEDED
                )
            )
            continue
        running.append(one)
    # Every gate is asked before any engine runs, so that `prepare` has its whole batch. That
    # moves no answer: a gate reads the catalog and the facts, and no engine writes those.
    for engine in engines.ENGINES:
        if engine.prepare is not None:
            engine.prepare(
                resolve, [(one.catalog, one.words) for one in running if one.engine is engine]
            )
    for one in running:
        one.engine.derive(resolve, one.catalog, one.words)
    # After every engine, because both ends of a channel edge must have been written
    # before the join can find a pair (spec 2026-09-21 §3b); before the drop below, so a
    # sibling module's channel rows are dropped like any other; and inside this call
    # rather than a pipeline step of its own, so the row set every later pass reads —
    # `apply_protocol_hints` first among them — is complete when `derive_endpoints`
    # returns, as it always was.
    mint_channel_rows(workspace, resolve.catalogs)
    # Once per resolve, after every catalog. F4 §5.2 (W24): a sibling module's own
    # rows are this module's to drop, never to publish.
    #
    # **A wire identity present in BOTH directions is no longer collapsed into one row**
    # (F5 §6.1, W27). It was, and the merged row asserted an identity nothing had
    # observed: measured on this repo's fixture, the `both` row for
    # `{http://orders.example.com/ws}placeOrderRequest` carried `peer:
    # ${soap.billing.uri}` — the module's own served operation and a call to the BILLING
    # service, published as one endpoint — and `POST /v1/orders` merged the module's own
    # handler with a call to `orders-loop`. The merge keyed on
    # `(protocol, method, path)` and `peer` is not part of endpoint identity (RC-5), so
    # a path this module serves collided with the same path anywhere else in the world.
    # The two rows now stand, and `record_self_exchange` asks the question instead.
    workspace.derive("borrowed_endpoints_drop")
    # The entries `fluent` and `single_call` bound to a dropped row go with it (ruling 7).
    # Last in this call and unconditional, so every row this call removes takes its entries
    # whichever catalogs the module loads — not only when a later pass that moves rows
    # happens to run.
    workspace.derive("endpoint_rows_follow")
    ran = Counter(kind for one in running for kind in _feeds(one.catalog))
    return Outcome(skipped=tuple(skipped), catalogs_run=dict(ran))


def _superseded_by(workspace: Workspace, catalog: Catalog) -> str | None:
    """The FIRST of `catalog.detect_superseded_by`'s coordinates the module's
    build recorded, in the catalog's own declared order, or `None` when none
    apply — no superseding coordinates declared at all, or the build recorded
    none of them.

    Reads the module fact the SAME way `unmet_dependency` does
    (`declared_coordinates`, `resolve/base/dependencies.py`), rather than a second
    query: a workspace recording no module fact at all answers "could not
    tell" there, and the honest answer here is the same — a catalog is never
    refused by a question nothing answered.
    """
    if not catalog.detect_superseded_by:
        return None
    declared = declared_coordinates(workspace)
    if declared is None:
        return None
    for coordinate in catalog.detect_superseded_by:
        if coordinate in declared:
            return coordinate
    return None


PASS = Pass(
    "derive_endpoints",
    derive_endpoints,
    # What the engines write, each from more than one catalog.
    empties=(
        # Once, rather than once per catalog: D02 §5 has two catalogs both matching and both
        # producing endpoints, so a per-catalog rebuild would leave only whichever ran last.
        "endpoints",
        # The combinator's stash (spec 2026-09-19 §4d): a TEMP table of this connection, which
        # its reset makes, so it lives exactly as long as the resolve that reads it
        # (`record_request_requirements`).
        "route_requirements",
        # The channel edge (spec 2026-09-21 §3b), a TEMP table too: `config_join` writes its
        # `read_by` end, and an engine that reads a channel's destination (the fluent engine,
        # from the spec's §4) writes its `fed_by` end. Read by `mint_channel_rows` and by
        # `config_join.gaps` from the `service_identity` seam, both on this connection.
        "channel_bindings",
        "scheduled_work",
        "error_handlers",
        # A `root_kind: entry_point` catalog writes its rows here, and `record_roots` keeps them
        # beside the two kinds it derives (design 2026-11-06-reading-decorators §5).
        "roots",
        "endpoint_metadata",
        "endpoint_existence",
        # Every question of the resolve (2G design §6): two engines file some as they derive
        # (spec 2026-09-19 §4a), and every other writer runs below.
        "open_questions",
    ),
    after=(
        After(
            "record_module_config",
            "the engines read the environments and their values from `resolved_config`",
        ),
    ),
)
