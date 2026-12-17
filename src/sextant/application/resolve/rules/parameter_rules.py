"""Reads a function's parameters by the catalog's parameter rules."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import partial
from itertools import product
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.request_param_calls import (
    OPTIONAL_VALUE_KINDS,
    PARAMETER_DEFAULT,
    check_marker_keys,
    literal,
    references_of,
    request_param_calls,
    requirement_of_call,
    unmarked_request_param,
)
from sextant.application.resolve.shapes.arguments import arg_at
from sextant.application.resolve.shapes.inbound_routes import (
    MARKED_TWICE,
    PATH_VARIABLE_DEFAULT,
    PATH_VARIABLE_MARKED,
)
from sextant.application.resolve.shapes.model_naming import FieldName
from sextant.application.resolve.shapes.request_body import body_calls
from sextant.application.resolve.values import argument_reference
from sextant.application.resolve.values.parameter_markers import Marker
from sextant.domain.symbols import names_a_type

# A parameter the body rule must take as bound for a reason of its own (`read_parameters`): a
# receiver, or one whose markers read differently on two paths.
BOUND = ("", "")


@dataclass(frozen=True)
class ParameterRules:
    """What an inbound `fluent` catalog reads off its handlers' parameters (N3, N4): its entries
    matched on a marker call, by `(owner, method)`; its `unmarked` entry; every call it names as
    a marker (`markers`: the entries', `request_body.marker_calls` and `.bound_by_calls`); and
    the markers that claim a parameter for something other than the path (`claims`: the
    entries' and `marker_calls`), which a path variable cannot carry."""

    entries: Mapping[tuple[str, str], Mapping[str, Any]]
    unmarked: Mapping[str, Any] | None
    markers: frozenset[tuple[str, str]]
    claims: frozenset[tuple[str, str]]


def parameter_rules(catalog: Catalog) -> ParameterRules | None:
    """The catalog's `ParameterRules`, checked at the run's start; None where it declares no
    `request_params`."""
    if catalog.matches.get("request_params") is None:
        return None
    entries = request_param_calls(catalog)
    body = body_calls(catalog, "marker_calls")
    _check_body_embedding(catalog)
    return ParameterRules(
        entries=entries,
        unmarked=unmarked_request_param(catalog),
        markers=frozenset(entries) | body | body_calls(catalog, "bound_by_calls"),
        claims=frozenset(entries) | body,
    )


def _check_body_embedding(catalog: Catalog) -> None:
    """`request_body`'s embedding keys on a catalog of routes, checked at the run's start:
    `embed_markers: {calls: [<owner>.<method>, ...], unless_subtype_of: [<type>, ...]}`, and
    the requirement keys a field reads, in a request-parameter entry's forms (`check_marker_keys`)."""
    declared = catalog.matches.get("request_body") or {}
    where = f"loading catalog {catalog.source}: `request_body`"
    markers = declared.get("embed_markers")
    if markers is not None and not (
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
    check_marker_keys(declared, where)
    if "default_arg" in declared and any(
        argument_reference(each, spelled=False) is None
        for each in references_of(declared["default_arg"])
    ):
        raise CatalogError(f"{where} `default_arg` is a reference or a list of them")


@dataclass(frozen=True)
class ParameterReading:
    """What one handler's parameters demand of a request on one row (`read_parameters`): the
    rows `(kind, name, requirement, resolution)`, each parameter's marker call by declared
    index as the body rule reads it (`request_body.body_parameter`'s `calls`), the marker itself
    where one reading names it (`marked`: an embedded body field reads its arguments), and the
    reason the framework refuses the registration, or None."""

    rows: tuple[tuple[str, str | None, str | None, str], ...]
    calls: Mapping[int, tuple[str, str]]
    refused: str | None
    marked: Mapping[int, Marker] = dataclass_field(default_factory=dict)


@dataclass(frozen=True)
class RouteReads:
    """What every parameter of one row is read with: the row's path variables, whether a type
    is a scalar, how sure the row's address is, and the fields of a class whose fields are
    parameters (None where the shape model reads none)."""

    variables: frozenset[str]
    scalar: Callable[[Mapping[str, Any]], bool | None]
    address: str = "resolved"
    models: Callable[[str], Sequence[tuple[str, FieldName]] | None] | None = None


@dataclass(frozen=True)
class RecipeReads:
    """How a recipe is followed: the bodies a recipe call runs, a body's declared parameters,
    the markers of one of them, and the recipe calls among some markers."""

    bodies: Callable[[Mapping[str, Any], tuple[str, int] | None], Sequence[str]]
    parameters: Callable[[str], Sequence[Mapping[str, Any]] | None]
    markers: Callable[[str, int], Sequence[Marker]]
    recipe_calls: Callable[[Sequence[Marker]], Sequence[Mapping[str, Any]]]


def read_parameters(
    rules: ParameterRules,
    parameters: Sequence[Mapping[str, Any]],
    markers: Callable[[int], Sequence[Marker]],
    route: RouteReads,
) -> ParameterReading:
    """Each handler parameter as the framework reads it on one row (N3, N4; FastAPI's
    `analyze_param`, quoted in `scripts/probes/fastapi_rules.md` §4):

    - **its marker** is the call the catalog names that made its default, and the LAST one in
      its `Annotated` metadata (`fastapi_specific_annotations[-1]`), a non-marker element
      changing nothing. `markers(i)` gives each path's markers (`parameter_markers`); two
      paths are two readings, each read on its own, a row any gives written once;
    - **refused** (the route has no row): a marker in `Annotated` beside a marker default
      (`marked_twice`), one on a path variable that also has a default (`path_variable_default`)
      and a marker on a path variable that claims it for something else (`path_variable_marked`),
      in the order FastAPI asserts them. A parameter refused on one path and not another is
      read on the paths that are not;
    - **marked** with an entry's call: one row, `parameter_request_row`; where its type is a
      class (an `object`), the class's fields are the parameters (FastAPI's query, header and
      cookie models, R25): one row each, `model_parameter_row`, where `route.models` reads the class's
      fields, else one row of the entry's kind naming nothing at `unresolved`; with another
      marker, none (the path's `Path`, the body's, a dependency);
    - **unmarked**: a path variable is the address's; else the `unmarked` entry where its type
      is a scalar (`scalar_only`), optional where it declares a default, at the row's `address`
      resolution: on a path not read whole, the parameter may name one of its variables, so the
      row is no surer than the path; else nothing here (the body rule reads it).

    A receiver is no request parameter."""
    rows: dict[tuple[str, str | None, str | None, str], None] = {}
    calls: dict[int, tuple[str, str]] = {}
    marked: dict[int, Marker] = {}
    for index, parameter in enumerate(parameters):
        if parameter.get("receiver") is True:
            calls[index] = BOUND
            continue
        found = markers(index)
        defaults = {
            marker.path: marker
            for marker in found
            if marker.where == "default" and _call_of(marker) in rules.markers
        }
        annotated: dict[int, Marker] = {}
        for marker in found:
            if marker.where == "annotation" and _call_of(marker) in rules.markers:
                held = annotated.get(marker.path)
                if held is None or marker.order > held.order:
                    annotated[marker.path] = marker
        default_paths: list[Marker | None] = [*defaults.values()] or [None]
        annotation_paths: list[Marker | None] = [*annotated.values()] or [None]
        pairs = list(product(default_paths, annotation_paths))
        readings = [
            _reading(rules, parameter, default, annotation, route) for default, annotation in pairs
        ]
        kept = [reading for reading in readings if reading[0] is None]
        winning = [
            annotation or default
            for (default, annotation), reading in zip(pairs, readings, strict=True)
            if reading[0] is None
        ]
        if len(winning) == 1 and winning[0] is not None:
            marked[index] = winning[0]
        if not kept:
            return ParameterReading(rows=(), calls={}, refused=readings[0][0])
        winners = {winner for _, winner, _ in kept}
        if winners != {None}:
            winner = winners.pop() if len(winners) == 1 else None
            calls[index] = winner if winner is not None else BOUND
        for _, _, found_rows in kept:
            rows.update(dict.fromkeys(found_rows))
    return ParameterReading(rows=tuple(rows), calls=calls, refused=None, marked=marked)


@dataclass(frozen=True)
class Dependant:
    """What the recipes a route's framework runs before its handler demand of a request (plan
    2026-11-08 N5, N6, N11): their own parameters' rows, in `read_parameters`' form, and the
    recipe bodies that run, each once, in the order they were met."""

    rows: tuple[tuple[str, str | None, str | None, str], ...]
    recipes: tuple[str, ...]


def read_dependant(
    rules: ParameterRules,
    calls: Sequence[tuple[Mapping[str, Any], tuple[str, int] | None]],
    recipes: RecipeReads,
    route: RouteReads,
) -> Dependant:
    """The route's dependant flattened, as FastAPI flattens it (`get_flat_dependant`): each
    recipe call in `calls` (a handler parameter's marker, with that parameter, or a
    `dependencies=` entry, with none) names the bodies that run (`recipes.bodies`); each body's own
    parameters (the receiver aside) are read as a handler's are
    (`read_parameters`, on the same row's path variables and address), and each of those
    parameters' own recipe calls is read in turn. A body met
    twice is read once, so a recipe that depends on itself ends. What a refused reading of a
    recipe's parameter would say is not read: the route's own reading decides refusal."""
    rows: dict[tuple[str, str | None, str | None, str], None] = {}
    ran: dict[str, None] = {}
    pending = list(calls)
    while pending:
        call, parameter = pending.pop(0)
        for body in recipes.bodies(call, parameter):
            if body in ran:
                continue
            ran[body] = None
            declared = recipes.parameters(body) or ()
            reading = read_parameters(rules, declared, partial(recipes.markers, body), route)
            rows.update(dict.fromkeys(reading.rows))
            for position in range(len(declared)):
                pending.extend(
                    (site, (body, position))
                    for site in recipes.recipe_calls(recipes.markers(body, position))
                )
    return Dependant(rows=tuple(rows), recipes=tuple(ran))


def _call_of(marker: Marker) -> tuple[str, str]:
    """A marker's call, as `(owner, method)`."""
    return (str(marker.site.get("owner")), str(marker.site["name"]))


def _reading(
    rules: ParameterRules,
    parameter: Mapping[str, Any],
    default: Marker | None,
    annotation: Marker | None,
    route: RouteReads,
) -> tuple[str | None, tuple[str, str] | None, list[tuple[str, str | None, str | None, str]]]:
    """One reading of one parameter (`read_parameters`): the refusal, else None; its marker
    call, None where it has none; its rows."""
    variable = parameter.get("name") in route.variables
    if annotation is not None and variable and parameter.get("declares_default") is True:
        return PATH_VARIABLE_DEFAULT, None, []
    if annotation is not None and default is not None:
        return MARKED_TWICE, None, []
    marker = annotation or default
    if marker is None:
        unmarked = rules.unmarked
        if (
            variable
            or unmarked is None
            or (unmarked.get("scalar_only") is True and route.scalar(parameter["type"]) is not True)
        ):
            return None, None, []
        requirement = (
            "optional"
            if parameter.get("declares_default") is True
            else str(unmarked["requirement"])
        )
        return (
            None,
            None,
            [(str(unmarked["kind"]), str(parameter["name"]), requirement, route.address)],
        )
    call = _call_of(marker)
    if variable and call in rules.claims:
        return PATH_VARIABLE_MARKED, None, []
    entry = rules.entries.get(call)
    if entry is None:
        return None, call, []
    # A parameter of a class's type names no one value: the framework reads the class's fields
    # as the parameters (FastAPI's query, header and cookie models, `_get_flat_fields_from_
    # params`, R25), one row each, where the shape model reads them (`route.models`). Where it does
    # not, one row of the entry's kind, its name and requirement not read, so the row never
    # names a parameter the request does not carry. So too for a type written as text naming
    # no type (a class defined in a function, polar's `SortingGetter`): it may be such a class.
    kind = route.scalar(parameter["type"])
    if (kind is False and parameter["type"].get("wire_type") == "object") or (
        kind is None and not names_a_type(str(parameter["type"].get("symbol")))
    ):
        fields = (
            route.models(str(parameter["type"].get("symbol")))
            if route.models is not None and kind is False
            else None
        )
        if fields:
            return None, call, [model_parameter_row(entry, marker, *one) for one in fields]
        return None, call, [(str(entry["kind"]), None, None, "unresolved")]
    return None, call, [parameter_request_row(entry, marker, parameter)]


def parameter_request_row(
    entry: Mapping[str, Any], marker: Marker, parameter: Mapping[str, Any]
) -> tuple[str, str | None, str | None, str]:
    """`(kind, name, requirement, resolution)` of one parameter an entry's marker call marks (N3):

    - **the name**: the string literal at `name_arg` where it is written (NULL at `unresolved`
      where it is written as anything else), else the parameter's own name, respelled by
      `spelling` (`replace` each `from` with its `to`) unless its `unless` argument is written
      with its value — written with no literal value, the name is not read;
    - **the requirement**: a marker in `Annotated` of an `annotated_default: parameter` entry
      takes the parameter's own default, `optional` where it declares one; otherwise, and for
      a marker that is the default, `request_param_rows`' order with `required_when` before
      `default_arg`: `required` where that argument is written as the named static field."""
    arguments = list(marker.site.get("arguments") or [])
    written = arg_at(arguments, entry.get("name_arg"))
    name: str | None
    if written is not None:
        name = literal(written, "string")
    else:
        name = _spelled(str(parameter["name"]), entry.get("spelling"), arguments)
    if (
        marker.where == "annotation"
        and entry.get("annotated_default") == PARAMETER_DEFAULT
        and parameter.get("declares_default") is True
    ):
        requirement: str | None = "optional"
    else:
        requirement = requirement_of_call(entry, arguments)
    return (str(entry["kind"]), name, requirement, "resolved" if name is not None else "unresolved")


def model_parameter_row(
    entry: Mapping[str, Any], marker: Marker, declared: str, named: FieldName
) -> tuple[str, str | None, str | None, str]:
    """`(kind, name, requirement, resolution)` of one field of a model an entry's marker call
    marks (R25; FastAPI 0.162.0 `_get_param_aliases`, `scripts/probes/fastapi_param_models.md`):

    - **the name** is the field's input name (`FieldName.input`); where that is the field's own
      name, the entry's `spelling` respells it, as for a parameter's own name (a `Header`
      model's `x_trace_id` is `x-trace-id`), and an alias or a generated name is kept as it is;
    - **the requirement** is the field's own: `required` where it writes no default;
    - **the resolution** is the input name's (`FieldName.input_resolution`)."""
    name = named.input
    if name is not None and name == declared:
        name = _spelled(declared, entry.get("spelling"), list(marker.site.get("arguments") or []))
    requirement = None if named.required is None else ("required" if named.required else "optional")
    resolution = named.input_resolution if name is not None else "unresolved"
    return (str(entry["kind"]), name, requirement, resolution)


def _spelled(
    name: str, spelling: Mapping[str, Any] | None, arguments: list[dict[str, Any]]
) -> str | None:
    """A parameter's own name as an entry's `spelling` writes it on the wire (N3)."""
    if spelling is None:
        return name
    unless = spelling.get("unless")
    if unless is not None:
        written = arg_at(arguments, unless["arg"])
        if written is not None:
            value = written.get("value") if written.get("kind") in OPTIONAL_VALUE_KINDS else None
            if value is None:
                return None
            if type(value) is type(unless["equals"]) and value == unless["equals"]:
                return name
    for old, new in spelling["replace"].items():
        name = name.replace(old, new)
    return name
