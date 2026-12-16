"""Reads the response shape of a row."""

import json
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import LITERAL, SYMBOL, ValueIndex
from sextant.application.resolve.engines.fluent.context import (
    REFUSED_RESPONSE,
    DeriveContext,
    Judged,
    Response,
    ResponseFallback,
)
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.call_facts import CallFacts, CarrierRules
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor
from sextant.application.resolve.shapes.payload_rooting import (
    TYPE_FORM,
    argument_descriptor,
    type_form_reference,
)
from sextant.application.resolve.values import resolve_positions
from sextant.domain.symbols import ANY_TYPE, UNION_TYPE, names_a_type


def subtype_of(
    symbol: str, types: frozenset[str], ancestors: Mapping[str, Sequence[tuple[str, str, bool]]]
) -> bool:
    """Whether `symbol` is one of `types` or a subtype of one, by the module's type hierarchy
    (a type whose supertypes were not read is neither)."""
    seen: set[str] = set()
    pending = [symbol]
    while pending:
        current = pending.pop()
        if current in types:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(ancestor for ancestor, _, _ in ancestors.get(current, ()))
    return False


def response_descriptor(
    argument: dict[str, Any] | None,
    response_is: str | None,
    facts: CallFacts,
    carrier_rules: CarrierRules,
) -> str | None:
    """`response_is: array` (a `bodyToFlux`-shaped step) wraps the argument's
    own descriptor in a collection envelope — the same `{wire_type: array,
    item: …}` grammar `wire_descriptor_of` builds for a declared `List<T>` field —
    rather than describing `argument_descriptor`'s own (scalar) answer for
    the element type alone."""
    descriptor_json = argument_descriptor(argument, facts, carrier_rules)
    if descriptor_json is None or response_is != "array":
        return descriptor_json
    wrapped = {
        "wire_type": "array",
        "wire_format": "",
        "nullable": True,
        "item": json.loads(descriptor_json),
    }
    return json.dumps(wrapped, sort_keys=True, separators=(",", ":"))


# A construction's name at a call site (D00 §5).
_INIT = "<init>"


def declared_returns(workspace: Workspace) -> dict[str, Any]:
    """Each declared method's written return type (D00 §5a), by full symbol; None where the
    method writes none. The `Workspace.once` builder `handler_response` reads."""
    return {
        str(row["symbol"]): cast(dict[str, Any], row["signature"] or {}).get("returns")
        for row in workspace.query("method_declarations")
    }


def handler_response(
    answering: Judged | None, fallback: ResponseFallback, context: "DeriveContext"
) -> Response:
    """The response of a route whose response capture writes nothing (N9), from the handler:
    - its written return type: none for a `none_types` type or a subtype of one, refused for a
      union naming one beside other types, unread for a union or the unknown type (several
      types, or any), and otherwise the descriptor the type roots at (none for a type that
      reaches no wire: `None`, a generator's iterator);
    - with none written, the one type every value it returns is (`return_flow`'s values):
      unread where they are several types or one is not read.
    A handler that is not read reads no response."""
    handler = None if answering is None else answering.symbol
    if handler is None:
        return Response(None, True, whole=False)
    written = fallback.returns.get(handler)
    if isinstance(written, dict):
        symbol = str(written.get("symbol"))
        if symbol == UNION_TYPE:
            members = [str(member.get("symbol")) for member in written.get("arguments") or ()]
            if any(_is_none_type(member, fallback) for member in members):
                return REFUSED_RESPONSE
            return Response(None, True, whole=False)
        if symbol == ANY_TYPE:
            return Response(None, True, whole=False)
        if _is_none_type(symbol, fallback):
            return Response(None, True)
        rules = context.carrier_rules
        return Response(
            payload_descriptor(
                written, rules.rules, rules.enums, context.facts.referenced, rules.rules.wrappers
            ),
            True,
        )
    returned = () if context.values is None else context.values.returned_values.get(handler, ())
    typed = [_constructed(handler, entry, context.values) for _, entry in returned]
    # A returned value of a `none_types` class (a `RedirectResponse`) is no response model, as
    # the annotation of one is: every value one gives no response; some one and some another
    # name no one type.
    none = [
        entry.get("kind") == "instance" and _is_none_type(str(entry.get("symbol")), fallback)
        for entry in typed
    ]
    if none and all(none):
        return Response(None, True)
    if any(none):
        return Response(None, True, whole=False)
    shapes = {argument_descriptor(entry, context.facts, context.carrier_rules) for entry in typed}
    if len(shapes) != 1 or None in shapes:
        return Response(None, True, whole=False)
    return Response(shapes.pop(), True)


def _constructed(
    method: str, entry: Mapping[str, Any], index: "ValueIndex | None"
) -> dict[str, Any]:
    """A value `method` returns, as an `instance` of its class where a construction in the
    method made it (`<init>`, D00 §5), which is the value's type; the value as written
    otherwise."""
    source = entry.get("source")
    if index is None or entry.get("kind") != "unresolved" or source is None:
        return dict(entry)
    made = index.producers.get((method, int(str(source))))
    site = index.sites.get((method, min(made))) if made else None
    if site is None or site["name"] != _INIT or site.get("owner") is None:
        return dict(entry)
    return {**entry, "kind": "instance", "symbol": str(site["owner"])}


def _is_none_type(symbol: str, fallback: ResponseFallback) -> bool:
    """Whether `symbol` is one of the `none_types` or a subtype of one, by the module's type
    hierarchy (a type whose supertypes were not read is neither)."""
    return subtype_of(symbol, fallback.none_types, fallback.ancestors)


def class_named(argument: Any, context: "DeriveContext") -> Any:
    """A captured argument that is a module name (`field`) holding a class, as that class
    (`class`): the value walk reads the name on the chain's own path, and only where every
    path answers the same type is it that type. A value a call made, where it is a type form
    (`ListResource[Order]`, `list[Order]`), is the type it names, with its arguments (R24,
    `type_form_reference`). Every other argument is returned as it is."""
    if (
        isinstance(argument, dict)
        and argument.get("kind") == "unresolved"
        and argument.get("source") is not None
        and context.values is not None
    ):
        at = argument.get(CAPTURED_AT)
        site = context.values.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        if site is None or at is None:
            return argument
        dispatch = context.workspace.once(dispatch_of) if context.workspace is not None else None
        known = context.carrier_rules.rules.known_types

        def is_class(symbol: str) -> bool:
            return (dispatch is not None and symbol in dispatch.scanned) or symbol in known

        reference = type_form_reference(
            context.values, site, int(at[2]), is_class, within=context.path
        )
        return (
            argument
            if reference is None
            else {**argument, "kind": TYPE_FORM, "reference": reference}
        )
    if (
        not isinstance(argument, dict)
        or argument.get("kind") != "field"
        or context.workspace is None
        or context.values is None
    ):
        return argument
    at = argument.get(CAPTURED_AT)
    site = context.values.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return argument
    named = {
        answers["type"].value
        if answers["type"].kind == LITERAL and answers["type"].literal_kind == SYMBOL
        else None
        for answers in resolve_positions(
            context.workspace, {"type": (site, int(at[2]))}, context.values, within=context.path
        )
    }
    if len(named) != 1:
        return argument
    (symbol,) = named
    if symbol is None or not names_a_type(str(symbol)):
        return argument
    return {**argument, "kind": "class", "symbol": str(symbol)}
