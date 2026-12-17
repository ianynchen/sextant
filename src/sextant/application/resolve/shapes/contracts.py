"""Points each endpoint at the shapes its payloads expand to."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.capabilities import missing_capabilities
from sextant.application.resolve.base.conditions import (
    annotation_index,
    holds,
    member_annotations_by_type,
)
from sextant.application.resolve.base.run import After, Outcome, Pass, Resolve
from sextant.application.resolve.shapes.expansion import ExpandedShapes, derive_shapes
from sextant.application.resolve.shapes.parse_binding import parse_request_roots
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor_under
from sextant.application.resolve.shapes.request_body import (
    body_type,
    declares_container,
    owns,
    paths_by_owner,
    request_body_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rules import Rules, rules_of


def derive_endpoint_shapes(resolve: Resolve) -> ExpandedShapes:
    """Expands the payloads every derived endpoint declares, and points each
    endpoint at the shapes it got (D01 §3 Contracts).

    Runs over the rows `derive_endpoints` wrote, because that is where the
    handler's signature is: which parameter carries the request payload and
    what the return type unwraps to are read from it here, in the pass, rather
    than re-derived in SQL — the same reason expansion itself is computed
    here.
    """
    workspace = resolve.workspace
    # Emptied once, here, for the reason derive_endpoints empties its own
    # table: both halves of the shape derivation are insert-if-absent, so that
    # a type two catalogs reach is one shape rather than two, which makes the
    # whole-table rebuild a once-per-resolve act. Unconditional, so a resolve
    # in which every catalog is skipped leaves empty tables rather than the
    # previous run's answers.
    workspace.derive("shapes_reset")
    _check_conditional_wrappers(resolve.catalogs)
    endpoints = workspace.query("endpoints")
    settled: dict[str, dict[str, str]] = {}
    unexpanded: list[str] = []
    # Correctness comes from `owns` below, not from this order: a catalog
    # only ever describes the rows its own direction produced (a `both` row
    # reads as inbound, since the signature surviving on it is the handler's
    # — there is no merge here, `merge_endpoints.sql` already ran, over in
    # `derive_endpoints`, before this pass starts). What this order still
    # decides is which *same-direction* catalog wins when two of them reach
    # the same owner — inbound before outbound only for a stable, named tie-
    # break (filename), same as `derive_endpoints` uses for its own ordering.
    ordered = sorted(
        resolve.catalogs, key=lambda catalog: (catalog.direction != "inbound", str(catalog.source))
    )
    parsed = _parse_request_roots(workspace, resolve.catalogs)
    for catalog in ordered:
        # Gated exactly as derive_endpoints gates it: a catalog skipped there
        # produced no endpoints and must contribute no shapes either. The skip
        # is already reported once, as a SkippedCatalog; a second channel here
        # would be the same gap said twice.
        if missing_capabilities(catalog, resolve.capabilities):
            continue
        rules = rules_of(catalog)
        enums = enum_symbols(workspace)
        # `wire_descriptor_of` appends every object it meets — including a
        # collection's element — while it builds each column's descriptor, so
        # the roots this catalog expands are read back from there rather than
        # picked out of the two columns by hand: strictly more complete than
        # the 2A roots, which only a bare `object` payload ever reached.
        referenced: list[str] = []
        # The roots read on input and the roots written on output, for a shape model that
        # drops a field from output alone (`excluded_when`, task 9 review M4): every endpoint
        # column, by the row's direction, and every payload a parse binds (re-review R2-5).
        directions: tuple[set[str], set[str]] = (set(parsed), set())
        found = _contracts_of(
            workspace, endpoints, catalog, settled, rules, enums, referenced, directions
        )
        # Deduped in the order the endpoints reached them, which is the order
        # the shape rows are written and the report names gaps (NFR-1).
        roots = list(dict.fromkeys(referenced))
        unexpanded.extend(derive_shapes(resolve, catalog, roots, directions).unexpanded_types)
        for owner, columns in found.items():
            settled.setdefault(owner, {}).update(columns)

    workspace.derive(
        "endpoint_contracts",
        contracts=[
            {
                # Still the SQL column's name: the owner is the handler for an
                # inbound row and the caller for an outbound one, and the
                # derivation script coalesces both to match it (D01 §3,
                # amended).
                "handler": owner,
                "request_shape": columns.get(_REQUEST),
                "response_shape": columns.get(_RESPONSE),
            }
            for owner, columns in settled.items()
        ],
    )
    # Two catalogs reaching one type report it once: the gap is in the type,
    # not in how many catalogs walked into it.
    return ExpandedShapes(unexpanded_types=tuple(dict.fromkeys(unexpanded)))


def _check_conditional_wrappers(catalogs: Sequence[Catalog]) -> None:
    """Refuses a `wrappers[].when` entry whose `type` some OTHER catalog's
    UNCONDITIONAL `wrappers` also names (spec 2026-09-18 §5a) — the sort-order
    hazard `spring-kafka.yml`'s own `wrappers` comment already describes for
    an unconditional copy: shape expansion is global and insert-if-absent, so
    whichever catalog's rules reach a shared type first is the one everyone
    else's payload gets described by. A conditional entry sits beside that
    same hazard from the other direction — it would make the FIRST catalog's
    unconditional answer depend on which one happened to load first, silently,
    since neither file's own text says the type is shared. Checked once,
    ahead of the loop, so a catalog whose `when` can never even be reached
    (no handler owns a row) is still refused rather than let through by luck.
    """
    unconditional_types: dict[str, Catalog] = {}
    for catalog in catalogs:
        for wrapper in catalog.wrappers:
            if "when" not in wrapper:
                unconditional_types.setdefault(catalog_symbol(wrapper["type"]), catalog)
    for catalog in catalogs:
        for wrapper in catalog.wrappers:
            if "when" not in wrapper:
                continue
            other = unconditional_types.get(catalog_symbol(wrapper["type"]))
            if other is not None and other is not catalog:
                raise CatalogError(
                    f"{catalog.source}: wrappers[type={wrapper['type']}] declares `when`, but "
                    f"{other.source} names the same type unconditionally — the type would be "
                    "an envelope everywhere that catalog's rules apply and an envelope only "
                    "conditionally here, so which answer wins would depend on catalog sort "
                    "order rather than on either file's own text"
                )


def _wrappers_for(
    rules: "Rules", owner: str, index: dict[str, list[tuple[str, dict[str, Any]]]]
) -> list[dict[str, Any]]:
    """The envelopes that apply to THIS owner: every unconditional wrapper, plus each
    conditional one whose `when` holds on the owner or its type (spec 2026-09-18 §5a)."""
    return [
        *rules.wrappers,
        *(
            wrapper
            for condition, wrapper in rules.conditional_wrappers
            if holds(condition, owner, index)
        ),
    ]


# The two endpoint columns this pass fills. Named rather than spelled out at
# each use, because the same two strings key the per-handler answer, the bound
# rows, and the column they land in.
_REQUEST = "request_shape"
_RESPONSE = "response_shape"


def _contracts_of(
    workspace: Workspace,
    endpoints: list[dict[str, object]],
    catalog: Catalog,
    settled: dict[str, dict[str, str]],
    rules: "Rules",
    enums: set[str],
    referenced: list[str],
    directions: tuple[set[str], set[str]] | None = None,
) -> dict[str, dict[str, str]]:
    """The descriptors one catalog can name for each endpoint's owner, leaving
    out every column an earlier catalog already answered — restricted, first,
    to the rows this catalog actually owns (`owns`), so a catalog is never
    asked to interpret a signature its own rules never governed.

    Keyed on the owner rather than on the endpoint's wire identity because the
    signature is what the shapes come from: one handler mapped to every
    method (an annotation that names none) is several rows sharing one
    signature, and they all carry the same contract. A `both` row keeps both
    `handler` and `caller` (D01 §3, amended), but `handler_signature` on that
    row is always the handler's own signature — the richer side a merge
    keeps rather than the caller's (merge_endpoints.sql) — so `handler` must
    win the or-chain whenever it is present; `caller` only becomes the owner
    on a genuinely outbound row, the one case `handler` is SQL NULL. The SQL
    join coalesces the same two columns in the same order to match.
    """
    # What the body rule reads beside the signature, built once per call and
    # never per row (GUIDELINES §8.7): the two annotation folds are once per
    # LOAD (`Workspace.once`), and an owner's composed paths are one pass over
    # the rows this catalog owns.
    index = annotation_index(workspace)
    request_body = request_body_of(catalog)
    # The per-type member fold is built only for a catalog whose body rule
    # reads it (`container`); every other catalog is handed an empty map and
    # never pays for a fold over `located_symbols` it would not consult.
    members = member_annotations_by_type(workspace) if declares_container(request_body) else {}
    paths = paths_by_owner(endpoints, catalog)
    found: dict[str, dict[str, str]] = {}
    for endpoint in endpoints:
        # `catalog_id` ownership (2E-prep design §1a): a catalog's
        # wrapper/serialization rules describe only the rows its own
        # `catalog_id` names. A `both` row carries the inbound side's id
        # (`merge_endpoints.sql` keeps the handler's own `handler_signature`
        # on it too), so it is inbound-owned without any direction reasoning
        # here.
        if not owns(catalog, endpoint):
            continue
        owner = str(endpoint["handler"] or endpoint["caller"] or "")
        # A handler with no recorded signature declares no payload. `signature`
        # is optional in D00 §5, so the column is SQL NULL — read back as
        # `None` — whenever nothing typed it, and JSON `null` when a fact
        # recorded the absence itself; both arrive here, and neither is a
        # defect. A scanner too weak to type its signatures degrades to "no
        # shapes", never to a crash, exactly as capability gating does one
        # level up.
        declared = endpoint.get("handler_signature")
        signature = None if declared is None else json.loads(str(declared))
        if not isinstance(signature, dict):
            # No declared signature to derive columns from at all — but a
            # style with no handler (`single_call`, D02 §2h) may already have
            # set `request_shape`/`response_shape` directly on this very row,
            # off the call site's own arguments rather than off a signature.
            # Those payload types still have to reach shape expansion (Task 9
            # review, Finding C1: a dangling `shape_id` with no `shapes`/
            # `shape_fields` behind it is a broken contract, not a degraded
            # one) — harvested here rather than recomputed, since the engine
            # that wrote the column already ran `wire_descriptor_of` once and this
            # only reads the roots back out of what it already decided.
            # Every owned row is read, not only the first per owner: unlike
            # one handler's one shared signature, two call sites sharing a
            # single caller can each carry a genuinely different payload.
            for column in (_REQUEST, _RESPONSE):
                referenced.extend(shape_roots_of(endpoint.get(column)))
                if directions is not None:
                    _directed(directions, endpoint, column, endpoint.get(column))
            continue
        if not owner or owner in found:
            continue
        already = settled.get(owner, {})
        body = body_type(
            signature,
            request_body,
            paths=paths.get(owner, frozenset()),
            members=members,
        )
        # Once per owner, for both columns (spec §5a): the request and the
        # response of one handler share the same conditional evaluation, so
        # `holds` is asked once here rather than once per column.
        wrappers = _wrappers_for(rules, owner, index)
        columns = {
            _REQUEST: payload_descriptor_under(body, rules, enums, referenced, wrappers),
            _RESPONSE: payload_descriptor_under(
                signature.get("returns"), rules, enums, referenced, wrappers
            ),
        }
        if directions is not None:
            for column, descriptor in columns.items():
                _directed(directions, endpoint, column, descriptor)
        kept = {
            column: descriptor
            for column, descriptor in columns.items()
            if descriptor is not None and column not in already
        }
        if kept:
            found[owner] = kept
    return found


def _directed(
    directions: tuple[set[str], set[str]],
    endpoint: Mapping[str, object],
    column: str,
    descriptor: object,
) -> None:
    """Adds one column's roots to the shapes read on input (`directions[0]`) or written on
    output (`directions[1]`): an inbound row reads its request and writes its response, an
    outbound one the reverse, a `both` row each column both ways."""
    roots = shape_roots_of(descriptor)
    direction = endpoint.get("direction")
    if direction == "both":
        directions[0].update(roots)
        directions[1].update(roots)
        return
    written = (column == _RESPONSE) == (direction != "outbound")
    directions[written].update(roots)


def _parse_request_roots(workspace: Workspace, catalogs: Sequence[Catalog]) -> set[str]:
    """`parse_binding.parse_request_roots`, read only where a catalog's shape model drops a
    field from output alone (`excluded_when`): no other rule reads a shape's direction."""
    if not any(
        (naming := rules_of(catalog).naming) is not None and naming.excluded_when is not None
        for catalog in catalogs
    ):
        return set()
    return parse_request_roots(workspace, catalogs)


def shape_roots_of(descriptor_json: object) -> list[str]:
    """The shape ids one already-computed `request_shape`/`response_shape`
    column names, walking an `item` chain the same way `wire_descriptor_of` builds
    one — recovered from the finished JSON rather than re-derived, for a row
    whose payload came from a call site's own arguments (D02 §2h) rather
    than a declared signature. The engine that wrote the column already ran
    `wire_descriptor_of` once; this reads back the other half of what that call
    already decided, so a shape reached only through a call site still gets
    expanded and reported like every other root (Task 9 review, Finding
    C1)."""
    if descriptor_json is None:
        return []
    return _roots_in(json.loads(str(descriptor_json)))


def _roots_in(node: object) -> list[str]:
    """`shape_roots_of` over a parsed descriptor: its `shape_id`, its `item` chain, and each
    field type of a body assembled from several parameters (`fields`, D01 §3; task 9
    re-review R2-1), in written order."""
    roots: list[str] = []
    while isinstance(node, dict):
        shape_id = node.get("shape_id")
        if shape_id is not None:
            roots.append(str(shape_id))
        for field in node.get("fields") or []:
            if isinstance(field, dict):
                roots.extend(_roots_in(field.get("type")))
        node = node.get("item")
    return roots


PASS = Pass(
    "derive_endpoint_shapes",
    lambda run: Outcome(unexpanded_types=derive_endpoint_shapes(run).unexpanded_types),
    after=(
        After(
            "derive_endpoints",
            "the payload types are read from the signature of the handler on each row",
        ),
    ),
)
