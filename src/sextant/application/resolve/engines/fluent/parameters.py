"""Reads what a handler's parameters demand of a request."""

import json
from collections.abc import Mapping
from typing import Any

from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.engines.fluent.responses import subtype_of
from sextant.application.resolve.rules.parameter_rules import (
    ParameterReading,
    ParameterRules,
    read_dependant,
    read_parameters,
)
from sextant.application.resolve.rules.request_param_calls import body_field_requirement
from sextant.application.resolve.shapes.arguments import CAPTURED_AT, arg_at
from sextant.application.resolve.shapes.call_facts import declared_parameters_of
from sextant.application.resolve.shapes.mount_places import ROOT, Prefix, weaker
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor
from sextant.application.resolve.shapes.request_body import (
    _body_type,
    _path_variables,
    body_calls_of,
    is_scalar,
)
from sextant.application.resolve.shapes.rooting import _catalog_symbol
from sextant.application.resolve.values import Path, recipe_bodies
from sextant.application.resolve.values.parameter_markers import (
    parameter_markers,
    producing_calls,
    recipe_sites,
)
from sextant.domain.closed_sets import Evidence, Resolution


def row_parameters(
    handler: str,
    verb: str | None,
    path: str | None,
    address: str,
    rules: ParameterRules,
    context: "DeriveContext",
    dependencies: Any = None,
    prefix: Prefix = ROOT,
) -> tuple[str | None, str | None, list[dict[str, Any]], tuple[str, ...]]:
    """What the handler's parameters demand of a request on one row (plan
    2026-11-08-python-fastapi-inbound N3, N4): the reason the framework refuses the registration
    (None where it does not), the request body's descriptor, and one `endpoint_metadata` entry
    per request parameter (`parameter_rules.read_parameters`), `caller` the handler as on
    every inbound entry. The body is the parameter the catalog's `request_body` rule picks with
    each parameter's marker call and kind beside its signature (`request_body._body_parameter`).
    A handler whose parameters were not read demands nothing that can be said.

    **The recipes the framework runs first** (N5, N6), last: each a handler parameter's marker
    names, and each the row's `dependencies=` name (the route's own, `dependencies`, and every
    router's and include's it is served through, `MountReader.dependencies_of` on `prefix`).
    Their own parameters join the row's, recursively (`parameter_rules.read_dependant`),
    and the bodies that run are returned for the row's `roots` (N11)."""
    workspace, index = context.workspace, context.values
    if workspace is None or index is None:
        return None, None, [], ()
    declared = workspace.once(declared_parameters_of)
    parameters = declared.get(handler)
    if parameters is None:
        return None, None, [], ()
    markers = parameter_markers(index)
    carrier = context.carrier_rules
    dispatch = workspace.once(dispatch_of)

    def kind_of(reference: Mapping[str, Any]) -> bool | None:
        return is_scalar(
            reference,
            carrier.rules.known_types,
            carrier.enums,
            lambda symbol: symbol in dispatch.scanned or symbol in dispatch.headers,
        )

    variables = _path_variables(frozenset() if path is None else frozenset({path}))
    models = None if context.model_fields is None else context.model_fields.of
    reading = read_parameters(
        rules,
        parameters,
        lambda position: markers.get((handler, position), ()),
        variables,
        kind_of,
        weaker(str(Resolution.RESOLVED), address),
        models,
    )
    if reading.refused is not None:
        return reading.refused, None, [], ()
    recipe_calls = index.recipes.calls
    rows = list(reading.rows)
    recipes: tuple[str, ...] = ()
    if recipe_calls:
        calls: list[tuple[Mapping[str, Any], tuple[str, int] | None]] = [
            (site, (handler, position))
            for position in range(len(parameters))
            for site in recipe_sites(markers.get((handler, position), ()), recipe_calls)
        ]
        calls.extend((site, None) for site in _dependency_calls(dependencies, prefix, context))
        dependant = read_dependant(
            rules,
            calls,
            lambda call, parameter: recipe_bodies(index, call, parameter),
            declared.get,
            lambda method, position: markers.get((method, position), ()),
            lambda found: recipe_sites(found, recipe_calls),
            variables,
            kind_of,
            weaker(str(Resolution.RESOLVED), address),
            models,
        )
        rows.extend(row for row in dependant.rows if row not in reading.rows)
        recipes = dependant.recipes
    every: list[tuple[int, dict[str, Any]]] = []
    body = _body_type(
        {"parameters": list(parameters)},
        context.catalog,
        owner=handler,
        paths=frozenset() if path is None else frozenset({path}),
        index={},
        members={},
        calls=reading.calls,
        scalars={
            position: kind_of(parameter["type"]) for position, parameter in enumerate(parameters)
        },
        every=every,
    )
    declared_body = context.catalog.matches.get("request_body") or {}
    shape: str | None
    if len(every) > 1 or (
        len(every) == 1 and _embeds_one(every[0][0], every[0][1], reading, declared_body, context)
    ):
        shape = _embedded_body(every, reading, declared_body, context)
    else:
        shape = payload_descriptor(
            body, carrier.rules, carrier.enums, context.facts.referenced, carrier.rules.wrappers
        )
    entries = [
        {
            "protocol": context.catalog.protocol,
            "direction": "inbound",
            "method": verb,
            "path": path,
            "caller": handler,
            "kind": kind,
            "name": name,
            "value": None,
            "resolution": resolution,
            "evidence": str(Evidence.DECLARED),
            "requirement": requirement,
        }
        for kind, name, requirement, resolution in rows
    ]
    return None, shape, entries, recipes


def _dependency_calls(
    dependencies: Any, prefix: Prefix, context: "DeriveContext"
) -> tuple[Mapping[str, Any], ...]:
    """The recipe calls the `dependencies=` a row runs name (N6): the route's own captured
    argument, read on the row's path, then every router's and include's it is served through
    (`MountReader.dependencies_of`), each element of a list its own call, each position read
    once per path (`DeriveContext.dependency_calls`)."""
    index = context.values
    if index is None:
        return ()
    positions: list[tuple[Mapping[str, Any], int, Path | None]] = []
    at = dependencies.get(CAPTURED_AT) if isinstance(dependencies, dict) else None
    site = None if at is None else index.sites.get((str(at[0]), int(str(at[1]))))
    if site is not None and at is not None:
        positions.append((site, int(at[2]), context.path))
    reader = context.mounts or context.routers
    if reader is not None:
        positions.extend(reader.dependencies_of(prefix))
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    cache = context.dependency_calls if context.dependency_calls is not None else {}
    for written, slot, path in positions:
        key = (str(written["caller"]), int(str(written["ordinal"])), slot, path)
        if key not in cache:
            cache[key] = tuple(
                call
                for call in producing_calls(index, written, slot, within=path)
                if (str(call.get("owner")), str(call["name"])) in index.recipes.calls
            )
        for call in cache[key]:
            found.setdefault((str(call["caller"]), int(str(call["ordinal"]))), call)
    return tuple(found.values())


def _embeds_one(
    position: int,
    parameter: Mapping[str, Any],
    reading: ParameterReading,
    declared: Mapping[str, Any],
    context: "DeriveContext",
) -> bool:
    """Whether the framework embeds its ONE body parameter in an object (FastAPI's
    `_should_embed_body_fields`): its marker writes `request_body.embed_arg` as the literal
    `True` (`Body(embed=True)`), or its marker is one of `embed_markers.calls` (`Form`, `File`)
    and its type is no subtype of an `embed_markers.unless_subtype_of` type (a model is read
    whole; a form field is a key of the form) by the module's type hierarchy."""
    marker = reading.marked.get(position)
    if marker is None:
        return False
    arguments = list(marker.site.get("arguments") or [])
    reference = declared.get("embed_arg")
    written = None if reference is None else arg_at(arguments, reference)
    if written is not None and written.get("kind") == "boolean" and written.get("value") is True:
        return True
    markers = declared.get("embed_markers")
    if markers is None or (str(marker.site.get("owner")), str(marker.site["name"])) not in (
        body_calls_of(markers["calls"])
    ):
        return False
    if context.workspace is None:
        return False
    ancestors = context.workspace.once(dispatch_of).ancestors
    models = frozenset(_catalog_symbol(name) for name in markers["unless_subtype_of"])
    return not subtype_of(str(parameter["type"].get("symbol")), models, ancestors)


def _embedded_body(
    every: list[tuple[int, dict[str, Any]]],
    reading: ParameterReading,
    declared: Mapping[str, Any],
    context: "DeriveContext",
) -> str:
    """The body a framework assembles from its body parameters (FastAPI's
    `_should_embed_body_fields`: several, or one it embeds, `_embeds_one`): an object with one
    field per parameter, in declared order, named by the string its marker writes at
    `request_body.name_arg` (the alias; NULL where written as anything but a string) else by the
    parameter's own name, typed by the descriptor its type roots at (NULL for none), and
    required as `body_field_requirement` reads it."""
    carrier = context.carrier_rules
    fields: list[dict[str, Any]] = []
    for position, parameter in every:
        marker = reading.marked.get(position)
        written = (
            None
            if marker is None or declared.get("name_arg") is None
            else arg_at(list(marker.site.get("arguments") or []), declared["name_arg"])
        )
        name = (
            str(parameter["name"])
            if written is None
            else (written.get("value") if written.get("kind") == "string" else None)
        )
        described = payload_descriptor(
            parameter["type"],
            carrier.rules,
            carrier.enums,
            context.facts.referenced,
            carrier.rules.wrappers,
        )
        fields.append(
            {
                "name": name,
                "required": body_field_requirement(declared, marker, parameter),
                "type": None if described is None else json.loads(described),
            }
        )
    return json.dumps(
        {"wire_type": "object", "wire_format": None, "nullable": False, "fields": fields},
        sort_keys=True,
        separators=(",", ":"),
    )
