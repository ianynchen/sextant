"""Reads a catalog's `request_body`, and finds the parameter of a handler that carries the body."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.marker_keys import (
    RequiredWhen,
    check_requirement_keys,
    references_of,
    required_when_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.values import argument_reference
from sextant.domain.symbols import ANY_TYPE, LITERAL_TYPES, UNION_TYPE, names_a_type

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

_PATH_VARIABLE_NAME = "path_variable"
_CONTAINER = "container"
_SCALAR = "scalar"
# The closed vocabulary of `request_body.implicit_bindings` (spec 2026-09-18 §4):
# the two bindings Quarkus REST reads off no annotation at all (its
# `EndpointIndexer`, CP-19 row 4). Declared by `quarkus-rest.yml` alone;
# `jakarta-jaxrs.yml` declares none, because under Jersey `byId(String id)`
# beneath `@Path("/{id}")` IS an entity body. `scalar` (plan 2026-11-08-python-fastapi-inbound
# N4) is FastAPI's: an unmarked parameter of a scalar type is a query parameter
# (`analyze_param`'s `field_annotation_is_scalar`), so only another type can be the body.
_IMPLICIT_BINDINGS = frozenset({_PATH_VARIABLE_NAME, _CONTAINER, _SCALAR})


@dataclass(frozen=True)
class EmbedMarkers:
    """The marker calls that embed their one parameter in an object (FastAPI's `Form`, `File`)."""

    calls: frozenset[tuple[str, str]]
    # A parameter of a subtype of one of these is read whole.
    unless_subtype_of: frozenset[str]


@dataclass(frozen=True)
class RequestBody:
    """`matches.request_body`, checked: which parameter of a handler carries the body, and how
    a framework embeds it. Every name is a symbol and every call `(owner, method)`, as a call
    site writes it."""

    # The marker annotation. None: the framework has none.
    annotation: str | None
    fallback: str | None
    excludes: frozenset[str]
    # These two are read under `fallback: sole_unbound` alone, and empty under any other.
    bound_by: frozenset[str]
    implicit_bindings: frozenset[str]
    marker_calls: frozenset[tuple[str, str]]
    bound_by_calls: frozenset[tuple[str, str]]
    # Argument references of a marker call (`argument_slots.argument_slot`), or None.
    embed_arg: Any
    name_arg: Any
    embed_markers: EmbedMarkers | None
    required_when: RequiredWhen | None
    default_arg: tuple[Any, ...]
    # A marker written in `Annotated` takes the parameter's own default.
    annotated_default: bool


def request_body_of(catalog: Catalog) -> RequestBody | None:
    """A catalog's `matches.request_body`, checked, or None where it declares none (D02 §2)."""
    declared = catalog.matches.get("request_body")
    if declared is None:
        return None
    where = f"loading catalog {catalog.source}: `request_body`"
    if not isinstance(declared, dict) or not set(declared) <= _REQUEST_BODY_KEYS:
        # A closed vocabulary: a misspelt key read as absent turns the body
        # rule the author wrote into a different one, silently — `excluded`
        # missing makes a context type the body, `bound_by` missing is a
        # refusal below only because that word is required.
        raise CatalogError(
            f"{where} must be a mapping of {'/'.join(sorted(_REQUEST_BODY_KEYS))}, got {declared!r}"
        )
    fallback = declared.get("fallback")
    if fallback == "sole_unannotated" and (
        "bound_by" in declared or "implicit_bindings" in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `request_body.bound_by`/"
            "`implicit_bindings` belong to `fallback: sole_unbound`, not `sole_unannotated`"
        )
    marker_calls = _calls(declared, "marker_calls", catalog)
    bound_by_calls = _calls(declared, "bound_by_calls", catalog)
    bound_by: list[str] = []
    implicit: list[str] = []
    if fallback == "sole_unbound":
        bound_by = declared.get("bound_by", [])
        if not isinstance(bound_by, list) or not (bound_by or bound_by_calls):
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
    embed_markers = _embed_markers(declared, where)
    check_requirement_keys(declared, where)
    default_arg = references_of(declared["default_arg"]) if "default_arg" in declared else []
    if any(argument_reference(each, spelled=False) is None for each in default_arg):
        raise CatalogError(f"{where} `default_arg` is a reference or a list of them")
    marker = declared.get("annotation")
    return RequestBody(
        annotation=None if marker is None else catalog_symbol(marker),
        fallback=fallback,
        excludes=frozenset(map(catalog_symbol, declared.get("excludes", []))),
        bound_by=frozenset(map(catalog_symbol, bound_by)),
        implicit_bindings=frozenset(implicit),
        marker_calls=marker_calls,
        bound_by_calls=bound_by_calls,
        embed_arg=declared.get("embed_arg"),
        name_arg=declared.get("name_arg"),
        embed_markers=embed_markers,
        required_when=required_when_of(declared),
        default_arg=tuple(default_arg),
        annotated_default="annotated_default" in declared,
    )


def _calls(declared: dict[str, Any], key: str, catalog: Catalog) -> frozenset[tuple[str, str]]:
    """`request_body.marker_calls` or `.bound_by_calls` (plan 2026-11-08-python-fastapi-inbound
    N4), each a dotted `<owner>.<method>`: the calls that make a parameter the body, and the
    calls that bind it to something else. Empty where the catalog declares none."""
    names = declared.get(key, [])
    if not isinstance(names, list) or not all(
        isinstance(name, str) and "." in name for name in names
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `request_body.{key}` is a list of dotted "
            f"`<owner>.<method>` names, got {names!r}"
        )
    return _owner_and_method(names)


def _owner_and_method(names: list[str]) -> frozenset[tuple[str, str]]:
    return frozenset(
        (catalog_symbol(owner), method)
        for owner, _, method in (name.rpartition(".") for name in names)
    )


def _embed_markers(declared: dict[str, Any], where: str) -> EmbedMarkers | None:
    """`embed_markers: {calls: [<owner>.<method>, ...], unless_subtype_of: [<type>, ...]}`."""
    markers = declared.get("embed_markers")
    if markers is None:
        return None
    if not (
        isinstance(markers, dict)
        and set(markers) == {"calls", "unless_subtype_of"}
        and all(
            isinstance(markers[key], list)
            and markers[key]
            and all(isinstance(name, str) and "." in name for name in markers[key])
            for key in ("calls", "unless_subtype_of")
        )
    ):
        raise CatalogError(
            f"{where} `embed_markers` is `{{calls: [<owner>.<method>, ...], unless_subtype_of: "
            f"[<type>, ...]}}`, got {markers!r}"
        )
    return EmbedMarkers(
        calls=_owner_and_method(markers["calls"]),
        unless_subtype_of=frozenset(map(catalog_symbol, markers["unless_subtype_of"])),
    )


def owns(catalog: Catalog, endpoint: dict[str, object]) -> bool:
    """Whether `catalog`'s rules are the ones that produced `endpoint` — read
    straight off the row's own `catalog_id` (2E-prep design §1a), the
    producing catalog's identity stamped at derivation time, rather than
    reasoned about from direction, protocol or row-level overrides. A row
    with no `catalog_id` is owned by nobody, which cannot happen once every
    derivation stamps it."""
    return endpoint.get("catalog_id") == catalog.id


def paths_by_owner(
    endpoints: list[dict[str, object]], catalog: Catalog
) -> dict[str, frozenset[str]]:
    """owner → every composed path the rows this catalog owns give it — what
    the `path_variable` implicit binding reads a parameter's name against
    (spec 2026-09-18 §4 predicate 2). One handler mapped to several paths is
    several rows sharing one signature, so the names are read over all of
    them; a row with no path contributes none."""
    found: dict[str, set[str]] = {}
    for endpoint in endpoints:
        if owns(catalog, endpoint) and endpoint.get("path") is not None:
            owner = str(endpoint["handler"] or endpoint["caller"] or "")
            found.setdefault(owner, set()).add(str(endpoint["path"]))
    return {owner: frozenset(paths) for owner, paths in found.items()}


def body_type(
    signature: dict[str, Any], body: RequestBody | None, **context: Any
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
    found = body_parameter(signature, body, **context)
    if found is None:
        return None
    reference = dict(found[1]["type"])
    return None if not names_a_type(str(reference.get("symbol", ""))) else reference


def body_parameter(
    signature: dict[str, Any],
    body: RequestBody | None,
    *,
    paths: frozenset[str],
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

    `paths` and `members` are what the rule reads beside the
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
    if body is None:
        return None
    parameters = signature.get("parameters", [])
    if body.annotation is not None:
        for i, parameter in enumerate(parameters):
            if any(
                use["annotation"] == body.annotation for use in parameter.get("annotations", [])
            ):
                return i, parameter
    if body.fallback == "sole_unannotated":
        bare = [
            (i, p)
            for i, p in enumerate(parameters)
            # Compared against CATALOG-declared type names, so the descriptor's answer: a type
            # variable's name matches nothing a catalog can write, and an excluded parameter
            # would slip back in and be picked as the body.
            if not p.get("annotations")
            and (p.get("erased_symbol") or p["type"].get("symbol")) not in body.excludes
        ]
        return bare[0] if len(bare) == 1 else None
    if body.fallback == "sole_unbound":
        implicit = body.implicit_bindings
        variables = path_variables(paths) if _PATH_VARIABLE_NAME in implicit else frozenset()
        marked = calls or {}
        unbound = [
            (i, p)
            for i, p in enumerate(parameters)
            if marked.get(i) in body.marker_calls
            or (
                i not in marked
                and not _is_bound(p, body, variables, members)
                and not (_SCALAR in implicit and (scalars or {}).get(i, False) is not False)
            )
        ]
        if every is not None:
            every.extend(unbound)
        return unbound[0] if len(unbound) == 1 else None
    return None


def declares_container(body: RequestBody | None) -> bool:
    """Whether this catalog's body rule reads the per-type member fold — the
    `container` implicit binding (`_is_bound`'s third predicate). The two
    callers that build the fold (`_contracts_of`, `parse_binding`) ask this
    first, so a run with no such catalog never builds it."""
    return body is not None and _CONTAINER in body.implicit_bindings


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


def path_variables(paths: frozenset[str]) -> frozenset[str]:
    return frozenset(name for path in paths for name in _PATH_VARIABLE.findall(path))


def _is_bound(
    parameter: dict[str, Any],
    body: RequestBody,
    variables: frozenset[str],
    members: dict[str, set[str]],
) -> bool:
    """Whether the framework claims this parameter for something other than
    the body — spec §4's three predicates: an excluded (context) type or an
    explicit binding annotation, a name matching a path variable, a
    parameter-container class. Any one of them binds, so the order they are
    asked in changes nothing; the two implicit ones are asked only where the
    catalog declared the word (`variables` is empty without `path_variable`)."""
    symbol = parameter.get("erased_symbol") or parameter["type"].get("symbol")
    if symbol in body.excludes:
        return True
    if any(use["annotation"] in body.bound_by for use in parameter.get("annotations", [])):
        return True
    if parameter.get("name") in variables:
        return True
    return _CONTAINER in body.implicit_bindings and bool(members.get(symbol, set()) & body.bound_by)
