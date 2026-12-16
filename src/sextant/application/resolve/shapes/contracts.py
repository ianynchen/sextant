"""Points each endpoint at the shapes its payloads expand to."""

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.capabilities import missing_capabilities
from sextant.application.resolve.base.conditions import (
    annotation_index,
    holds,
    member_annotations_by_type,
)
from sextant.application.resolve.shapes.expansion import ExpandedShapes, derive_shapes
from sextant.application.resolve.shapes.rooting import _catalog_symbol, _matching_wrapper, root_type
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rows import wire_descriptor_of
from sextant.application.resolve.shapes.shape_rules import Rules, rules_of
from sextant.domain.symbols import ANY_TYPE, LITERAL_TYPES, UNION_TYPE, names_a_type


def derive_endpoint_shapes(
    workspace: Workspace, catalogs: list[Catalog], capabilities: set[str]
) -> ExpandedShapes:
    """Expands the payloads every derived endpoint declares, and points each
    endpoint at the shapes it got (D01 §3 Contracts).

    Runs over the rows `derive_endpoints` wrote, because that is where the
    handler's signature is: which parameter carries the request payload and
    what the return type unwraps to are read from it here, in the pass, rather
    than re-derived in SQL — the same reason expansion itself is computed
    here.
    """
    # Emptied once, here, for the reason derive_endpoints empties its own
    # table: both halves of the shape derivation are insert-if-absent, so that
    # a type two catalogs reach is one shape rather than two, which makes the
    # whole-table rebuild a once-per-resolve act. Unconditional, so a resolve
    # in which every catalog is skipped leaves empty tables rather than the
    # previous run's answers.
    workspace.derive("shapes_reset")
    _check_conditional_wrappers(catalogs)
    endpoints = workspace.query("endpoints")
    settled: dict[str, dict[str, str]] = {}
    unexpanded: list[str] = []
    # Correctness comes from `_owns` below, not from this order: a catalog
    # only ever describes the rows its own direction produced (a `both` row
    # reads as inbound, since the signature surviving on it is the handler's
    # — there is no merge here, `merge_endpoints.sql` already ran, over in
    # `derive_endpoints`, before this pass starts). What this order still
    # decides is which *same-direction* catalog wins when two of them reach
    # the same owner — inbound before outbound only for a stable, named tie-
    # break (filename), same as `derive_endpoints` uses for its own ordering.
    ordered = sorted(
        catalogs, key=lambda catalog: (catalog.direction != "inbound", str(catalog.source))
    )
    parsed = _parse_request_roots(workspace, catalogs)
    for catalog in ordered:
        # Gated exactly as derive_endpoints gates it: a catalog skipped there
        # produced no endpoints and must contribute no shapes either. The skip
        # is already reported once, as a SkippedCatalog; a second channel here
        # would be the same gap said twice.
        if missing_capabilities(catalog, capabilities):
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
        unexpanded.extend(derive_shapes(workspace, catalog, roots, directions).unexpanded_types)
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


def _check_conditional_wrappers(catalogs: list[Catalog]) -> None:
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
                unconditional_types.setdefault(_catalog_symbol(wrapper["type"]), catalog)
    for catalog in catalogs:
        for wrapper in catalog.wrappers:
            if "when" not in wrapper:
                continue
            other = unconditional_types.get(_catalog_symbol(wrapper["type"]))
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
    to the rows this catalog actually owns (`_owns`), so a catalog is never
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
    # The per-type member fold is built only for a catalog whose body rule
    # reads it (`container`); every other catalog is handed an empty map and
    # never pays for a fold over `located_symbols` it would not consult.
    members = member_annotations_by_type(workspace) if declares_container(catalog) else {}
    paths = _paths_by_owner(endpoints, catalog)
    found: dict[str, dict[str, str]] = {}
    for endpoint in endpoints:
        # `catalog_id` ownership (2E-prep design §1a): a catalog's
        # wrapper/serialization rules describe only the rows its own
        # `catalog_id` names. A `both` row carries the inbound side's id
        # (`merge_endpoints.sql` keeps the handler's own `handler_signature`
        # on it too), so it is inbound-owned without any direction reasoning
        # here.
        if not _owns(catalog, endpoint):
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
                referenced.extend(_shape_roots_of(endpoint.get(column)))
                if directions is not None:
                    _directed(directions, endpoint, column, endpoint.get(column))
            continue
        if not owner or owner in found:
            continue
        already = settled.get(owner, {})
        body = _body_type(
            signature,
            catalog,
            owner=owner,
            paths=paths.get(owner, frozenset()),
            index=index,
            members=members,
        )
        # Once per owner, for both columns (spec §5a): the request and the
        # response of one handler share the same conditional evaluation, so
        # `holds` is asked once here rather than once per column.
        wrappers = _wrappers_for(rules, owner, index)
        columns = {
            _REQUEST: _payload_descriptor(body, rules, enums, referenced, wrappers),
            _RESPONSE: _payload_descriptor(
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
    roots = _shape_roots_of(descriptor)
    direction = endpoint.get("direction")
    if direction == "both":
        directions[0].update(roots)
        directions[1].update(roots)
        return
    written = (column == _RESPONSE) == (direction != "outbound")
    directions[written].update(roots)


def _parse_request_roots(workspace: Workspace, catalogs: list[Catalog]) -> set[str]:
    """`parse_binding.parse_request_roots`, read only where a catalog's shape model drops a
    field from output alone (`excluded_when`): no other rule reads a shape's direction. Imported
    here, as parse binding reads this module."""
    if not any(
        (naming := rules_of(catalog).naming) is not None and naming.excluded_when is not None
        for catalog in catalogs
    ):
        return set()
    from sextant.application.resolve.shapes.parse_binding import parse_request_roots

    return parse_request_roots(workspace, catalogs)


def _shape_roots_of(descriptor_json: object) -> list[str]:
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
    """`_shape_roots_of` over a parsed descriptor: its `shape_id`, its `item` chain, and each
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


def _owns(catalog: Catalog, endpoint: dict[str, object]) -> bool:
    """Whether `catalog`'s rules are the ones that produced `endpoint` — read
    straight off the row's own `catalog_id` (2E-prep design §1a), the
    producing catalog's identity stamped at derivation time, rather than
    reasoned about from direction, protocol or row-level overrides. A row
    with no `catalog_id` is owned by nobody, which cannot happen once every
    derivation stamps it."""
    return endpoint.get("catalog_id") == catalog.id


def _paths_by_owner(
    endpoints: list[dict[str, object]], catalog: Catalog
) -> dict[str, frozenset[str]]:
    """owner → every composed path the rows this catalog owns give it — what
    the `path_variable` implicit binding reads a parameter's name against
    (spec 2026-09-18 §4 predicate 2). One handler mapped to several paths is
    several rows sharing one signature, so the names are read over all of
    them; a row with no path contributes none."""
    found: dict[str, set[str]] = {}
    for endpoint in endpoints:
        if _owns(catalog, endpoint) and endpoint.get("path") is not None:
            owner = str(endpoint["handler"] or endpoint["caller"] or "")
            found.setdefault(owner, set()).add(str(endpoint["path"]))
    return {owner: frozenset(paths) for owner, paths in found.items()}


def _body_type(
    signature: dict[str, Any], catalog: Catalog, **context: Any
) -> dict[str, Any] | None:
    """The type of the parameter the catalog's body rule marks (D02 §2 as
    amended).

    This one reads `type`, NOT `erased_symbol` like the comparisons elsewhere in
    this module — the declared type is the point of it, and reading the signature
    is exactly what lets `List<OrderEvent>` keep its element here.

    **But a type VARIABLE is not a type, and a shape is rooted by its symbol.**
    `@RequestBody T body` on a generic base controller would root a shape whose id
    is `T`, and every unrelated `T` anywhere in the module collides onto that one
    id — one shape claiming to describe several unrelated payloads. A type
    variable's name means something only inside the declaration that introduced
    it, and a shape id is read from outside one.

    So the answer is no shape, not a wrong one (§8.1 rule 2). The erasure is not
    substituted in its place: `erased_symbol` is a symbol, while this returns a
    full type REFERENCE carrying `wire_type` and `wire_format`, and those are the
    variable's, not its erasure's. Deriving the erasure's would mean computing a
    language's wire mapping in the application layer, which is the extractor's job
    (NFR-2). Before W5 a parameter's `type` WAS the erasure, so this rooted at the
    bound — a root that expands to nothing wherever the bound is the universal one.
    """
    found = _body_parameter(signature, catalog, **context)
    if found is None:
        return None
    reference = dict(found[1]["type"])
    return None if not names_a_type(str(reference.get("symbol", ""))) else reference


def _body_parameter(
    signature: dict[str, Any],
    catalog: Catalog,
    *,
    owner: str,
    paths: frozenset[str],
    index: dict[str, list[tuple[str, dict[str, Any]]]],
    members: dict[str, set[str]],
    calls: Mapping[int, tuple[str, str]] | None = None,
    scalars: Mapping[int, bool | None] | None = None,
    every: list[tuple[int, dict[str, Any]]] | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """The payload parameter the catalog's body rule marks, as its DECLARED
    index and the parameter itself (D02 §2 as amended). The marker wins, where
    the catalog declares one; two fallback words follow. `sole_unannotated`
    exists because one contract (Feign's) marks the body by being the only
    bare parameter. `sole_unbound` (spec 2026-09-18 §4) is the framework's own
    rule where it has no marker at all: JAX-RS §3.3.2.1's entity parameter is
    the one carrying none of the SPECIFICATION's parameter annotations, and an
    annotation the framework does not know — `@Valid`, kotlinc's `@NotNull` —
    is invisible to it, so it is invisible here. A catalog declaring none of
    the three contributes no request shapes.

    `owner`, `paths`, `index` and `members` are what the rule reads beside the
    signature — the row's composed paths for the `path_variable` implicit
    binding, the per-type member annotations for `container` — handed in
    rather than looked up so the caller builds them once (GUIDELINES §8.7).

    **A framework that marks with a call** (`marker_calls`, `bound_by_calls`, plan
    2026-11-08-python-fastapi-inbound N4) is read off `calls`: each parameter's marker call, by
    declared index, as `(owner, method)` — the one its framework reads, chosen by the caller
    (`parameter_rules.read_parameters`), `BOUND` where the parameter is bound for a reason
    of its own (a receiver, markers read differently on two paths), and absent where it carries
    none. A parameter marked with a `marker_calls` call is the body whatever its type; one
    marked with a `bound_by_calls` call is bound; and the `scalar` implicit binding binds an
    unmarked parameter `scalars` does not call non-scalar (`False`): a scalar is a query
    parameter, and one whose kind is not read is never claimed as the body. Among the marked
    and the unbound together, the body is the sole one; `every`, where handed a list, receives
    all of them, for a framework that embeds several in one object (`embed_arg`).

    The index is carried, not only the type, because 2G's parse binding
    (`shapes/parse_binding.py`) joins a call argument that NAMES a parameter
    (`{kind: parameter, value: N}`, D00 §5) back to the payload — and N is
    the declared index. One rule, read two ways, rather than a second copy of
    the marker/fallback logic in the pass that needs the other half.
    """
    declared = catalog.matches.get("request_body")
    if declared is None:
        return None
    if not isinstance(declared, dict) or not set(declared) <= _REQUEST_BODY_KEYS:
        # A closed vocabulary: a misspelt key read as absent turns the body
        # rule the author wrote into a different one, silently — `excluded`
        # missing makes a context type the body, `bound_by` missing is a
        # refusal below only because that word is required.
        raise CatalogError(
            f"loading catalog {catalog.source}: `request_body` must be a mapping of "
            f"{'/'.join(sorted(_REQUEST_BODY_KEYS))}, got {declared!r}"
        )
    marker = declared.get("annotation")
    parameters = signature.get("parameters", [])
    if marker is not None:
        body_annotation = _catalog_symbol(marker)
        for i, parameter in enumerate(parameters):
            if any(
                use["annotation"] == body_annotation for use in parameter.get("annotations", [])
            ):
                return i, parameter
    fallback = declared.get("fallback")
    # Compared against CATALOG-declared type names, so the descriptor's answer:
    # a type variable's name matches nothing a catalog can write, and an
    # excluded parameter would slip back in and be picked as the body.
    excluded = {_catalog_symbol(t) for t in declared.get("excludes", [])}
    if fallback == "sole_unannotated":
        if "bound_by" in declared or "implicit_bindings" in declared:
            raise CatalogError(
                f"loading catalog {catalog.source}: `request_body.bound_by`/"
                "`implicit_bindings` belong to `fallback: sole_unbound`, not `sole_unannotated`"
            )
        bare = [
            (i, p)
            for i, p in enumerate(parameters)
            if not p.get("annotations")
            and (p.get("erased_symbol") or p["type"].get("symbol")) not in excluded
        ]
        return bare[0] if len(bare) == 1 else None
    if fallback == "sole_unbound":
        bound_by = declared.get("bound_by", [])
        bound_calls = body_calls(catalog, "bound_by_calls")
        if not isinstance(bound_by, list) or not (bound_by or bound_calls):
            raise CatalogError(
                f"loading catalog {catalog.source}: `fallback: sole_unbound` requires a "
                "non-empty `request_body.bound_by` or `bound_by_calls` list — the word means "
                "'unbound by THESE'"
            )
        implicit = declared.get("implicit_bindings") or []
        if not isinstance(implicit, list) or not set(implicit) <= _IMPLICIT_BINDINGS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `request_body.implicit_bindings` must be "
                f"a subset of {sorted(_IMPLICIT_BINDINGS)}, got {implicit!r}"
            )
        binders = {_catalog_symbol(a) for a in bound_by}
        variables = _path_variables(paths) if "path_variable" in implicit else frozenset()
        marker_calls = body_calls(catalog, "marker_calls")
        marked = calls or {}
        unbound = [
            (i, p)
            for i, p in enumerate(parameters)
            if marked.get(i) in marker_calls
            or (
                i not in marked
                and not _is_bound(p, binders, excluded, variables, "container" in implicit, members)
                and not ("scalar" in implicit and (scalars or {}).get(i, False) is not False)
            )
        ]
        if every is not None:
            every.extend(unbound)
        return unbound[0] if len(unbound) == 1 else None
    return None


def body_calls(catalog: Catalog, key: str) -> frozenset[tuple[str, str]]:
    """`request_body.marker_calls` or `.bound_by_calls` (plan 2026-11-08-python-fastapi-inbound
    N4), each a dotted `<owner>.<method>` read as the `(owner, method)` a call site writes:
    the calls that make a parameter the body, and the calls that bind it to something else.
    Empty where the catalog declares none. A list of anything but dotted names is refused."""
    declared = (catalog.matches.get("request_body") or {}).get(key, [])
    if not isinstance(declared, list) or not all(
        isinstance(name, str) and "." in name for name in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `request_body.{key}` is a list of dotted "
            f"`<owner>.<method>` names, got {declared!r}"
        )
    return body_calls_of(declared)


def body_calls_of(declared: list[str]) -> frozenset[tuple[str, str]]:
    """Dotted `<owner>.<method>` names, checked by the caller, as `(owner, method)` pairs."""
    return frozenset(
        (_catalog_symbol(owner), method)
        for owner, _, method in (name.rpartition(".") for name in declared)
    )


# Every key a `request_body` block may carry (D02 §2's `request_body` paragraphs,
# spec 2026-09-18 §4). Closed for the reason `protocol_hint`'s block is: a key
# this rule does not read is refused rather than ignored.
_REQUEST_BODY_KEYS = frozenset(
    {
        "annotation",
        "fallback",
        "bound_by",
        "excludes",
        "implicit_bindings",
        "marker_calls",
        "bound_by_calls",
        "embed_arg",
        "name_arg",
        "embed_markers",
        "required_when",
        "default_arg",
        "annotated_default",
    }
)


def declares_container(catalog: Catalog) -> bool:
    """Whether this catalog's body rule reads the per-type member fold — the
    `container` implicit binding (`_is_bound`'s third predicate). The two
    callers that build the fold (`_contracts_of`, `parse_binding`) ask this
    first, so a run with no such catalog never builds it."""
    declared = catalog.matches.get("request_body") or {}
    return "container" in (declared.get("implicit_bindings") or [])


# The closed vocabulary of `request_body.implicit_bindings` (spec 2026-09-18 §4):
# the two bindings Quarkus REST reads off no annotation at all (its
# `EndpointIndexer`, CP-19 row 4). Declared by `quarkus-rest.yml` alone;
# `jakarta-jaxrs.yml` declares none, because under Jersey `byId(String id)`
# beneath `@Path("/{id}")` IS an entity body. `scalar` (plan 2026-11-08-python-fastapi-inbound
# N4) is FastAPI's: an unmarked parameter of a scalar type is a query parameter
# (`analyze_param`'s `field_annotation_is_scalar`), so only another type can be the body.
_IMPLICIT_BINDINGS = frozenset({"path_variable", "container", "scalar"})
# A path template's variable: `{name}` or `{name: regex}` — the name is the
# token before the `:`, and the regex may hold anything but a closing brace.
_PATH_VARIABLE = re.compile(r"\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^}]*)?\}")


def is_scalar(
    reference: Mapping[str, Any],
    known_types: Mapping[str, Mapping[str, Any]],
    enums: set[str],
    is_class: Callable[[str], bool],
) -> bool | None:
    """Whether a parameter's type is a scalar on the wire (plan 2026-11-08-python-fastapi-inbound
    N4, the `scalar` implicit binding and `request_params`' `scalar_only`): its wire projection
    is a scalar, it is a shape-model `known_types` entry whose wire is one, or it is an
    enumeration (written as its value), or a `Literal` form. An object, an array or a map is
    not. A union is a
    scalar where every member is and not where any member is not; the unknown type is one,
    since nothing makes it compound (FastAPI's `field_annotation_is_scalar`: complex only for a
    model, a mapping, a sequence, a dataclass or an upload). None where the kind is not read:
    a type with no wire projection that no shape model knows, and an `object` that `is_class`
    does not know as a class (an alias read as a type, such as pydantic's `UUID4 =
    Annotated[UUID, ...]`, is no class, and its wire is not the alias's)."""
    symbol = str(reference.get("symbol"))
    if symbol == UNION_TYPE:
        members = [
            is_scalar(member, known_types, enums, is_class) for member in reference["arguments"]
        ]
        if False in members:
            return False
        return True if members and all(members) else None
    if symbol == ANY_TYPE or symbol in LITERAL_TYPES:
        return True
    known = known_types.get(symbol)
    if known is not None:
        return known.get("wire") in _SCALAR_WIRES
    if symbol in enums:
        return True
    wire = reference.get("wire_type")
    if wire in _SCALAR_WIRES:
        return True
    if wire == "object" and not is_class(symbol):
        return None
    return False if wire in _COMPOUND_WIRES else None


# D00 §5b's wire types a single value is written as, and the ones that hold others.
_SCALAR_WIRES = frozenset({"string", "integer", "number", "boolean"})
_COMPOUND_WIRES = frozenset({"object", "array", "map"})


def _path_variables(paths: frozenset[str]) -> frozenset[str]:
    return frozenset(name for path in paths for name in _PATH_VARIABLE.findall(path))


def _is_bound(
    parameter: dict[str, Any],
    binders: set[str],
    excluded: set[str],
    variables: frozenset[str],
    container: bool,
    members: dict[str, set[str]],
) -> bool:
    """Whether the framework claims this parameter for something other than
    the body — spec §4's three predicates: an excluded (context) type or an
    explicit binding annotation, a name matching a path variable, a
    parameter-container class. Any one of them binds, so the order they are
    asked in changes nothing; the two implicit ones are asked only where the
    catalog declared the word (`variables` is empty, `container` is False)."""
    symbol = parameter.get("erased_symbol") or parameter["type"].get("symbol")
    if symbol in excluded:
        return True
    if any(use["annotation"] in binders for use in parameter.get("annotations", [])):
        return True
    if parameter.get("name") in variables:
        return True
    return container and bool(members.get(symbol, set()) & binders)


def payload_descriptor(
    reference: dict[str, Any] | None,
    rules: "Rules",
    enums: set[str],
    referenced: list[str],
    wrappers: list[dict[str, Any]],
) -> str | None:
    """`_payload_descriptor`, for an engine outside this module: the wire descriptor a
    signature-level type reference roots at, or None for no payload."""
    return _payload_descriptor(reference, rules, enums, referenced, wrappers)


def _payload_descriptor(
    reference: dict[str, Any] | None,
    rules: "Rules",
    enums: set[str],
    referenced: list[str],
    wrappers: list[dict[str, Any]],
) -> str | None:
    """The wire descriptor a signature-level reference roots at, or None for
    *no payload* — a `void` return, an absent body. Scalars are recorded: a
    String response is a real contract, and NULL must keep exactly one
    meaning.

    Rooting can stop *on* a declared envelope when the reference carries
    nothing at the payload position (a raw `ResponseEntity`, every erased
    parameter). That is no payload either: describing the envelope would
    report a type the catalog already declares as one nobody could expand — a
    gap pointing at an entry that is already there. An envelope *nobody*
    declared still becomes a shape and is still reported.

    `wrappers` is the caller's own list, not `rules.wrappers` — every caller
    but `_contracts_of` has no owner to test a conditional entry against and
    passes `rules.wrappers` straight through; `_contracts_of` passes
    `_wrappers_for`'s per-owner answer instead (spec 2026-09-18 §5a).
    """
    if reference is None:
        return None
    rooted = root_type(reference, wrappers)
    if _matching_wrapper(rooted.symbol, wrappers) is not None:
        return None
    if rooted.reference.get("wire_type") in (None, ""):
        return None
    described = wire_descriptor_of(rules, rooted.reference, enums, referenced)
    # The same answer once more, now that the catalog has had its say: a
    # `known_types` entry declaring no wire type at all (D02 §2g, the empty
    # `wire_type` a `void` return already carries) is the type that reaches
    # no wire — a `Void` response argument. Describing it would claim a
    # payload for a call that returns nothing.
    if described["wire_type"] in (None, ""):
        return None
    return json.dumps(described, sort_keys=True, separators=(",", ":"))
