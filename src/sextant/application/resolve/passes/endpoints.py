"""Runs each catalog's engine in its turn, behind the gates that skip one (D02 §2, §3).

Which engines there are, and what is true of each, is `resolve/engines`'; this names no style.
`_engine_for` refuses a catalog of a style no engine has."""

from collections import Counter

from sextant.application.boundary.observability import (
    SKIP_MISSING_CAPABILITY,
    SKIP_SUPERSEDED,
)
from sextant.application.boundary.vocabulary import kinds_fed_by
from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve import engines
from sextant.application.resolve.base.capabilities import missing_capabilities
from sextant.application.resolve.base.dependencies import declared_coordinates, dependency_gate
from sextant.application.resolve.base.run import After, Outcome, Pass, Resolve, SkippedCatalog
from sextant.application.resolve.engines.engine import Engine
from sextant.application.resolve.passes.channel_bindings import mint_channel_rows
from sextant.application.resolve.shapes.rooting import catalog_symbols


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
    # Every style is resolved before anything is written. A catalog naming an
    # engine that does not exist is a broken file, and a broken file must not
    # leave a half-emptied endpoints table behind it.
    declared = [
        _checked(catalog)
        for catalog in resolve.catalogs
        # A declaration-only catalog (no `style`, D02 §1) declares a model: no engine runs it.
        if catalog.style and not _reads_by_a_later_pass(catalog)
    ]
    # Emptied once, here, rather than once per catalog: D02 §5 has two
    # catalogs both matching and both producing endpoints, so a per-catalog
    # rebuild would leave only whichever ran last. Unconditional, so a resolve
    # in which every catalog is skipped still leaves an empty table rather
    # than the previous run's rows.
    workspace.derive("endpoints_reset")
    # The combinator's `route_requirements` stash (spec 2026-09-19 §4d), re-created here
    # for the same reason and at the same level: more than one catalog writes it during
    # this call, so a reset owned by an engine would erase whichever ran first, and a
    # resolve in which no route states a requirement leaves an empty table rather than
    # the previous run's rows. A TEMP table of this connection, so it lives exactly as
    # long as the resolve that reads it (`record_request_requirements`).
    workspace.derive("route_requirements_reset")
    # The channel edge (spec 2026-09-21 §3b), re-created here for the same reason again:
    # `config_join` writes its `read_by` end, and an engine that reads a channel's
    # destination (the fluent engine, from the spec's §4) writes its `fed_by` end, so
    # neither may own the reset, and a module naming no channel leaves an empty table.
    # Read by `mint_channel_rows` below and by `config_join.gaps` from the
    # `service_identity` seam, both on this connection.
    workspace.derive("channel_bindings_reset")
    # The order decides which row stands where two catalogs mint one wire identity: the first
    # (`insert_endpoints.sql`). `Turn` says what each turn is for; the rest is for determinism
    # only (NFR-1), inbound before outbound and then the loader's own file order.
    ordered = sorted(
        declared,
        key=lambda pair: (
            pair[1].turn(pair[0]),
            pair[0].direction != "inbound",
            str(pair[0].source),
        ),
    )
    skipped = []
    running = []
    for catalog, engine in ordered:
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
        unmet = dependency_gate(workspace, catalog, engine.dependency_gated)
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
        running.append((catalog, engine))
    # Every gate is asked before any engine runs, so that `prepare` has its whole batch. That
    # moves no answer: a gate reads the catalog and the facts, and no engine writes those.
    for engine in engines.ENGINES:
        if engine.prepare is not None:
            engine.prepare(resolve, [catalog for catalog, ran in running if ran is engine])
    for catalog, engine in running:
        engine.derive(resolve, catalog)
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
    ran = Counter(kind for catalog, _ in running for kind in _feeds(catalog))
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


def _reads_by_a_later_pass(catalog: Catalog) -> bool:
    """Whether no engine here runs `catalog`: a catalog declaring in-process `dispatch` (spec
    2026-11-05 §1-§2) describes registrations, sends and receives, never endpoint rows — a
    dispatch is a hop. A `fluent` chain catalog carrying `dispatch_registrations` is one
    whose chain ends are registrations; an `annotation_driven` catalog is one whose mapping
    reads each annotated method as a registration (`annotation_driven.registrations`). It
    mints no row, stamps none and feeds no boundary kind, so it is left out of the engine
    loop whole — no endpoint validation, and no skip or run reported for it — and read by
    its own passes, `resolve/passes/dispatch_registrations.py` and `dispatch_hops.py`, after every
    engine. Decided by the setting rather than by a style of its own, so each style keeps
    its one vocabulary. A catalog of KEY rows declares `dispatch: {mechanism}` alone (no
    `key`): its rows are endpoint rows, and it runs as any catalog of its style."""
    return catalog.dispatch is not None and "key" in catalog.dispatch


# Every key §3.1 widened, as the path to it inside `matches`. A tuple element is
# a nested mapping; a `[]` element is a LIST of mappings, each of which carries
# the key. Written down here rather than derived, because the engines read them
# through their own local names and there is nowhere else all twenty meet.
_WIDENED_KEYS: tuple[tuple[str, ...], ...] = (
    ("owner",),
    ("interface",),
    ("supertype",),
    ("type_annotation",),
    ("field_annotation",),
    ("annotation",),
    ("container",),
    ("handler_annotation",),
    ("status_annotation",),
    ("no_repository_bean",),
    ("resource_annotation",),
    ("member_annotation",),
    ("registration", "owner"),
    ("mapping", "prefix_annotation"),
    ("reply", "annotation"),
    ("media_values", "owner"),
    ("roots", "[]", "owner"),
    ("steps", "[]", "owner"),
    ("address_from_config", "binding", "suffix", "[]", "when", "implements"),
    ("address_from_config", "binding", "channels", "[]", "annotation"),
    # W12's twenty-first. Added a wave after the other twenty and MISSED here,
    # which cost exactly what this list exists to prevent: a malformed value at
    # this key raised from inside the engine, after `endpoints_reset`, and took
    # the previous run's rows with it. It also kept the key out of
    # `test_every_widened_key_a_shipped_catalog_declares_honours_a_second_spelling`,
    # which iterates this tuple — so the SOAP half of W12 had no coverage in the
    # suite at all, only in a probe, and `scripts/check.sh` runs no probes.
    ("methods", "[]", "path_from_argument_type", "annotation"),
)


def _at(holder: object, path: tuple[str, ...]) -> list[tuple[str, object]]:
    """Every `(label, value)` a widened key's path reaches, or nothing where the
    catalog does not declare it. A `[]` step fans out over a list of mappings, so
    `roots[].owner` yields one pair per root."""
    if not path:
        return []
    key, rest = path[0], path[1:]
    if key == "[]":
        if not isinstance(holder, list):
            return []
        found = []
        for index, element in enumerate(holder):
            found += [(f"[{index}].{label}", value) for label, value in _at(element, rest)]
        return found
    if not isinstance(holder, dict) or key not in holder:
        return []
    if not rest:
        return [(key, holder[key])]
    return [(f"{key}.{label}", value) for label, value in _at(holder[key], rest)]


def _shape_checked(catalog: Catalog) -> None:
    """Refuses a catalog whose declared shape the derivation cannot honour. Two rules today: the widened type-name keys, and §3.5's
    `class_level` vocabulary.

    Both are here for the same reason, and it is the reason this function was
    renamed from `_owner_form_checked`. A check that lives inside an ENGINE runs
    after `endpoints_reset` — and worse, runs only when the catalog's
    capabilities are met, so a typo in a skipped catalog is not caught at all
    until the day the capability arrives. Shape is knowable without running
    anything, so it is checked before anything is written.

    Here, in the pre-flight, for the reason stated above `endpoints_reset`: each
    conversion otherwise happens inside an engine, which runs once the table has
    already been emptied — so a malformed key raised there left every previous
    run's endpoint gone and no new rows written. A broken file half-emptying the
    table is exactly what resolving every style up front exists to prevent.

    ALL of §3.1's widened keys, not `matches.owner` alone. The first version
    checked that one key and its docstring said the failure class was closed;
    it was reachable at all nineteen others, and reproducing it took setting
    `registration.owner` to `7` in `google-pubsub-subscriber.yml` — the refusal
    fired from inside `interface_implementation` with the previous run's rows
    already gone.

    Keys NOT listed are the ones §3.1 did not widen: their refusal still comes
    from `type_descriptor` at the read site, and a pre-flight for a form nothing
    may write is a check with no consumer (OI-53).
    """
    matches = getattr(catalog, "matches", None)
    mapping = matches.get("mapping") if isinstance(matches, dict) else None
    if isinstance(mapping, dict) and "class_level" in mapping:
        declared = mapping["class_level"]
        if declared not in ("prefix", "sibling"):
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.class_level: {declared!r}` is not "
                f"one of ['prefix', 'sibling'] (F2 §3.5). `prefix` composes a class-level "
                f"address with each method's; `sibling` lets a method that names its own "
                f"destination stand alone. A typo falls through to the default and composes "
                f"silently, which is the failure the conjunct exists to stop."
            )
    for path in _WIDENED_KEYS:
        for label, declared in _at(matches, path):
            # An explicit `None` is "this catalog declares no such gate", which
            # several optional keys spell by writing the key with no value —
            # `jakarta-jws-client.yml` writes `prefix_annotation:` bare. The
            # engines already read that as absence; refusing it here would
            # refuse shipped catalogs for saying nothing.
            if declared is None:
                continue
            catalog_symbols(declared, f"{catalog.source}: matches.{label}")


def _wire_identity_checked(catalog: Catalog, engine: Engine) -> None:
    """Refuses a catalog whose declared wire identity does not match what it derives.

    Here rather than in the loader, because which catalogs mint endpoint rows is the engine's to
    say (`Engine.mints_endpoints`), and `ingress` may not import it. Both directions are refused:

    * a catalog that mints rows and declares no protocol would bind SQL NULL into
      `endpoints.protocol`, a boundary nobody can address: D01's wire identity is
      protocol-scoped, so the row would never merge or link;
    * a catalog that mints none and declares one states a wire that no derivation honours. Its
      protocol reaches one place, the open questions the catalog files, where it is a guess a
      reader believes: `spring-integration.yml` declared `amqp` once, and put it on the
      question of a Kafka channel (OI-1)."""
    declared = catalog.protocol or catalog.direction
    mints = engine.mints_endpoints(catalog)
    if not mints and declared:
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog derives no endpoint rows, "
            f"so it must declare neither `protocol` nor `direction` — got "
            f"protocol={catalog.protocol!r}, direction={catalog.direction!r} (2O design §4)"
        )
    if mints and not (catalog.protocol and catalog.direction):
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog derives endpoint rows, "
            f"so it must declare both `protocol` and `direction` — got "
            f"protocol={catalog.protocol!r}, direction={catalog.direction!r} (D02 §1)"
        )


def _checked(catalog: Catalog) -> tuple[Catalog, Engine]:
    """The catalog with its engine, or a refusal of what no engine can honour."""
    _shape_checked(catalog)
    engine = _engine_for(catalog)
    _wire_identity_checked(catalog, engine)
    return catalog, engine


def _engine_for(catalog: Catalog) -> Engine:
    """Resolves the engine for a catalog's declared style, or refuses it.

    A style with no engine is a broken catalog, not a degraded run. Capability
    gating reports what it skips; an unmatched style would produce no endpoints
    and no skip, which reads as "this framework exposes nothing" — the failure
    the reporting exists to prevent.
    """
    engine = engines.engine_of(catalog.style)
    if engine is None:
        styles = ", ".join(sorted(engine.style for engine in engines.ENGINES))
        raise CatalogError(
            f"loading catalog {catalog.source}: `style: {catalog.style}` has no engine "
            f"— one of {styles} (D02 §2)"
        )
    return engine


PASS = Pass(
    "derive_endpoints",
    derive_endpoints,
    # What the engines write beside `endpoints`, each from more than one catalog.
    empties=(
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
