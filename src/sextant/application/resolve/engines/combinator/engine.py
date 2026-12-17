"""Turns every rooted tree's routes into rows."""

from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.open_questions import record_open_questions
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.combinator.catalog_words import validate_matches
from sextant.application.resolve.engines.combinator.context import (
    context_of,
    is_root_candidate,
    scope_of,
)
from sextant.application.resolve.engines.combinator.model import (
    ANY_PATH,
    METHOD,
    PATH,
    Requirement,
    Route,
    TreeContext,
)
from sextant.application.resolve.engines.combinator.routes import routes_of, routing_depth_rows
from sextant.application.resolve.engines.engine import Engine, whole
from sextant.application.resolve.shapes.inbound_routes import (
    MEDIA_FIELDS,
    media_json,
)
from sextant.domain.paths import canonical_http_path, serves_urls
from sextant.domain.symbols import (
    bare_descriptor,
)

# The row key a route's requirements ride under between `_row_of` and `run`, where they
# are stripped before the insert and stashed beside it. Underscored so it can never be
# mistaken for an `endpoints` column.
_REQUIREMENTS = "_requirements"

# Every row column except the two media lists — the grouping key for the
# within-batch union below (spec §4, mirroring `derive_endpoints.sql`'s own
# `GROUP BY ALL`): rows differing ONLY in declared media are one endpoint.
_GROUPED_FIELDS = (
    "protocol",
    "direction",
    "method",
    "path",
    "handler",
    "caller",
    "peer",
    "handler_signature",
    "resolution",
    "evidence",
    "catalog_id",
    "request_shape",
    "response_shape",
)


def run(resolve: Resolve, catalog: Catalog, words: Catalog) -> None:
    """Derives one endpoint row per leaf route of every rooted tree, via the
    same `call_endpoints` insert-if-absent every style uses (D02 §5).
    `protocol`/`direction` are the catalog's own declared fields, `evidence` is
    `compiler`, `peer`/`handler_signature`/`request_shape`/`response_shape` are
    always NULL (an inbound route names no peer, and spec §1c leaves the
    payloads honestly unread), and `handler` is a symbol resolved against the
    facts or NULL — never fabricated."""
    workspace = resolve.workspace
    validate_matches(catalog)
    context = context_of(workspace, catalog)
    rows: list[dict[str, Any]] = []
    for caller, sites in context.by_caller.items():
        # A linked body is folded by the root that reaches its linking call,
        # and never scanned for roots of its own (`linked_bodies`).
        if bare_descriptor(caller) in context.linked_bodies:
            continue
        scope = replace(scope_of(sites, context), caller=caller)
        # Sites arrive ordinal-ordered (the `call_sites` query), so the trees
        # of one method are rooted in source order and their rows accumulate
        # in that order too (NFR-1).
        for site in sites:
            if not is_root_candidate(site, scope):
                continue
            result = site["result"]
            if result is not None and result in scope.consumed:
                continue
            for route in routes_of(site, scope):
                for fanned in _fanned(route, context):
                    rows.append(_row_of(fanned, caller, catalog))
    emitted = _emitted(rows, catalog)
    workspace.derive(
        "call_endpoints",
        rows=[
            {key: value for key, value in row.items() if key != _REQUIREMENTS} for row in emitted
        ],
    )
    # The requirements each emitted row carries (spec 2026-09-19 §4d), stashed under the
    # SAME `method`/`path` strings the row was just inserted with — after `_path_of`, after
    # the fan-out, after the union — because the stash binds each to its row's `row_id` by
    # exactly those columns as it is written (`insert_route_requirements.sql`), before any
    # pass has moved the row. Written after the rows, for that reason and the questions'.
    stash = _stash_rows(emitted, catalog)
    if stash:
        workspace.derive("route_requirements_insert", rows=stash)
    # Filed after the rows, as `interface_implementation` files its own: a tree that both
    # derives and asks cannot have its question written and its rows lost to a later
    # failure. The candidates are the run's, accumulated by every tree (`_helper_routes`).
    record_open_questions(workspace, routing_depth_rows(context, catalog))


def _shared(
    kept: tuple[Requirement, ...], other: tuple[Requirement, ...]
) -> tuple[Requirement, ...]:
    """The requirements two COLLAPSING alternatives have in common, in the kept row's
    order (spec 2026-09-19 §4d, fix round 1). Two routes that collapse to one row are two
    ways the framework may dispatch one address — two `header` selectors over one `get`,
    two gateway `route()`s on one path — and a request satisfying EITHER is served, so
    only a demand every alternative makes is one the tree enforces at that address; a
    union would publish `X-Version=1` AND `X-Version=2` as both required where the
    idiom serves each alone. Whatever one alternative demands and another does not is
    dropped: a miss, stated, never a demand the framework does not make. A route
    FANNED out over `all_methods` is one route seven times, not seven alternatives, and
    copies its whole set (`_fanned`)."""
    return tuple(requirement for requirement in kept if requirement in other)


def _row_of(route: Route, caller: str, catalog: Catalog) -> dict[str, Any]:
    """One folded route as an endpoint row, media still held as lists — the
    union below needs them comparable before they become JSON text."""
    return {
        "protocol": route.protocol or catalog.protocol,
        "direction": catalog.direction,
        "method": None if METHOD in route.poisons else route.verb,
        "path": _path_of(route, catalog),
        "handler": route.handler,
        "caller": caller,
        "peer": None,
        "handler_signature": None,
        "resolution": "unresolved" if route.poisons else "resolved",
        "evidence": "compiler",
        "catalog_id": catalog.id,
        "request_shape": None,
        "response_shape": None,
        "consumes": list(route.consumes),
        "produces": list(route.produces),
        # Carried beside the row to `run`, never inserted with it (`_REQUIREMENTS`).
        _REQUIREMENTS: route.requirements,
    }


def _fanned(route: Route, context: TreeContext) -> list[Route]:
    """Spec 2026-09-19 §4c: a RESOLVED route that read no verb at all — a verb-less
    terminal under no verb-setting scope — is one row per member of the catalog's
    `all_methods`, the framework's own default-methods list, each carrying the route's
    requirements. On a catalog declaring no `all_methods` the route is itself, `method`
    NULL and resolved, exactly as the builder's `route(predicate, handler)` has always
    read; a poisoned route is itself too — its verb was written and could not be read,
    and fanning it out would present the poison as seven facts. A VERBLESS route
    (`verb: none`) is itself too: it read no verb because its rows carry none, which is
    not a route that serves every verb (spec 2026-10-26 §3b)."""
    if route.verb is not None or route.verbless or route.poisons or not context.all_methods:
        return [route]
    return [replace(route, verb=verb) for verb in context.all_methods]


def _stash_rows(emitted: list[dict[str, Any]], catalog: Catalog) -> list[dict[str, Any]]:
    """One `route_requirements` row per (emitted row × requirement it carries), keyed by
    the columns the row was minted with — `caller`, `handler`, `method`, `path`,
    `catalog_id` — which is the join the stash's insert makes to bind the row's `row_id`."""
    return [
        {
            "caller": row["caller"],
            "handler": row["handler"],
            "method": row["method"],
            "path": row["path"],
            "catalog_id": catalog.id,
            "kind": requirement.kind,
            "name": requirement.name,
            "value": requirement.value,
            "requirement": requirement.requirement,
            "resolution": requirement.resolution,
            "evidence": requirement.evidence,
        }
        for row in emitted
        for requirement in row[_REQUIREMENTS]
    ]


def _path_of(route: Route, catalog: Catalog) -> str | None:
    """The folded route's own address, as the URL the framework serves it at.

    The canonicalization is `domain/paths.py`'s, called HERE — before
    `_emitted` dedups on `path` — because it is identity: two spellings of one
    URL must be one row, and a seam applied after the dedup key was built
    would leave both. It is INBOUND-HTTP-only for that module's stated reasons
    (ruling R8: a client's slashless mapping is resolved against its base
    address's path, so prefixing one rewrites an address rather than
    normalizing a spelling), and the gate is the CATALOG's protocol and
    direction rather than the row's (`protocol_hint` reclassifies later, which
    is how an SSE row inherits this without naming `sse` here, and D02 §3's
    merge mints `both` later still). A verb rule's own `protocol` (spec
    2026-10-26 §3b) does not move the gate either: a Ktor WebSocket or SSE
    route is registered through the same routing tree as the catalog's HTTP
    routes, at a URL the same server serves, so it is spelled as they are.

    A route that folded NO path part and was not poisoned is a catch-all — a
    verb with only a handler, or a media-only predicate — and it serves EVERY
    path, so its address is the framework's own any-path pattern, `/**`
    (spec §7 case 3 as ruled). Not NULL: on this side a resolved NULL path is
    what `derive_call_endpoints.sql`'s addresses-nothing gate drops by
    doctrine — "the address was read, and there is none" — which is the
    opposite of what a catch-all declares, so this engine never emits a
    resolved row with a NULL path. A poisoned path stays NULL: that row is
    unresolved, and the gate lets it through as the "something unreadable is
    declared here" fact it is.
    """
    if PATH in route.poisons:
        return None
    path = "".join(route.path_parts) if route.path_parts else ANY_PATH
    return canonical_http_path(path) if serves_urls(catalog.protocol, catalog.direction) else path


def _emitted(rows: list[dict[str, Any]], catalog: Catalog) -> list[dict[str, Any]]:
    """The batch as it reaches the insert: media unioned within the batch, then
    deduplicated on wire identity, then serialized.

    The union comes first because it is what decides which rows are duplicates
    at all — two `or` branches differing only in the media they declare are one
    endpoint (spec §4, the same rule `derive_endpoints.sql` applies to
    annotation rows), and comparing them before folding would keep both.

    Only an identity-KNOWN row takes part in EITHER step, exactly as every
    other style: two routes whose paths nobody could read carry nothing to
    compare, so each stays its own row through the union and never enters the
    dedup key. That is `derive_call_endpoints.sql`'s own written contract —
    SQL's `NULL = NULL` is unknown rather than true, so two unresolved rows are
    two distinct "this method declares something" facts, and collapsing them
    here would hide one of them before the insert ever saw it.

    `handler` is part of the key rather than decoration — two handlers bound to
    one wire identity are two facts (the `interface_implementation` parity
    rule), and a key without it would silently discard the second.

    A duplicate's requirements are not discarded with it, nor added to the kept
    row's: two routes that collapse to one row are two alternatives for one address,
    and the kept row keeps only the requirements EVERY alternative makes (`_shared`,
    spec 2026-09-19 §4d) — unlike the media union, where a second alternative's
    media widens what the address serves rather than narrowing who it serves.
    """
    seen: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    emitted: list[dict[str, Any]] = []
    for row in _media_unioned(rows):
        if row["path"] is not None:
            key = (
                row["protocol"],
                catalog.direction,
                row["method"] or "",
                row["path"],
                row["handler"] or "",
            )
            kept = seen.get(key)
            if kept is not None:
                kept[_REQUIREMENTS] = _shared(kept[_REQUIREMENTS], row[_REQUIREMENTS])
                continue
        serialized = {
            **row,
            "consumes": media_json(row["consumes"]),
            "produces": media_json(row["produces"]),
            "path_kind": None,
            "method_kind": None,
        }
        if row["path"] is not None:
            seen[key] = serialized
        emitted.append(serialized)
    return emitted


def _media_unioned(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows differing ONLY in their declared media folded into one, in
    first-seen order (NFR-1).

    A row with no readable path is passed through untouched and never grouped.
    Grouping compares columns for equality, and two rows whose identity columns
    are all NULL compare equal to each other while standing for two genuinely
    different unread declarations — `derive_call_endpoints.sql` keeps both for
    exactly that reason, and a union that collapsed them would contradict the
    contract this batch is written against.
    """
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    unioned: list[dict[str, Any]] = []
    for row in rows:
        if row["path"] is None:
            unioned.append(dict(row))
            continue
        key = tuple(row[field] for field in _GROUPED_FIELDS)
        existing = grouped.get(key)
        if existing is None:
            fresh = dict(row)
            grouped[key] = fresh
            unioned.append(fresh)
            continue
        for field in MEDIA_FIELDS:
            existing[field] = sorted(set(existing[field]) | set(row[field]))
        # Media widen, requirements narrow: the alternatives' shared demands only (`_shared`).
        existing[_REQUIREMENTS] = _shared(existing[_REQUIREMENTS], row[_REQUIREMENTS])
    return unioned


ENGINE = Engine(style="combinator", read=whole, derive=run)
