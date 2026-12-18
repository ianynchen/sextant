"""Roots one call argument at its payload descriptor."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from sextant.application.resolve.base.value_index import LITERAL, SYMBOL, Answer, ValueIndex
from sextant.application.resolve.shapes.call_facts import (
    PARAMETER_KIND,
    CallFacts,
    CarrierRules,
    linked_constructor,
    parameter_index,
    parameters_of,
)
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor_under
from sextant.application.resolve.shapes.shape_rules import Rules
from sextant.application.resolve.values import (
    PRODUCER,
    RECEIVER,
    Path,
    producer_paths,
)
from sextant.application.resolve.values.parameter_markers import call_ended_at
from sextant.domain.symbols import names_a_type


def argument_descriptor(
    argument: dict[str, Any] | None,
    workspace_types: CallFacts,
    catalog_rules: CarrierRules,
) -> str | None:
    """The wire descriptor a D00 §5 call argument names, or None when the
    argument carries no resolvable payload — an `unresolved` slot, a `null`,
    a `lambda`, or an `instance`/`class` this catalog's rules say nothing
    special about beyond its own type. Shared with Task 11's `fluent`
    engine, which resolves the very same argument grammar off a captured
    step argument rather than a `methods` row's positional slot.

    - a `class` argument roots at the object (or known-type) descriptor for
      its symbol — a class literal such as `OrderView.class`;
    - a literal argument (`string`, `int`, `long`, `boolean`) roots at the
      scalar its own kind names: a bare `String` body is a real contract,
      and NULL keeps exactly one meaning (D01 §3, amended);
    - an `instance` argument whose type's own declared supertype names a
      `type_carriers` entry roots at that supertype's own payload argument
      (D02 §2h's PTR follow) — a full D00 §5a type reference, fed to
      `wire_descriptor_of` exactly as a field reference would be, so a PTR payload
      that is itself a collection or an envelope resolves exactly like one;
    - an `instance` of a declared `call_wrappers` type follows exactly one
      hop, to the linked constructor call site's `payload_ctor_arg` — never
      further, and never where no `call_wrappers` entry matches;
    - a bare `instance` roots at the object (or known-type) descriptor for
      its own concrete type;
    - a `parameter` roots at the type the CALLER's own signature declares for it
      (`OI-77`): a payload handed straight through names no type of its own, and the
      signature is where the type is stated. A DESTINATION read from a parameter is
      still unread — that asks for the value, and the value lives in whatever called
      this method;
    - anything else resolves to no payload — the row still derives (D02 §2's
      `single_call` rule), only the descriptor is absent.
    """
    reference = _reference_of(argument, workspace_types, catalog_rules)
    return payload_descriptor_under(
        reference,
        catalog_rules.rules,
        catalog_rules.enums,
        workspace_types.referenced,
        catalog_rules.rules.wrappers,
    )


def _reference_of(
    argument: dict[str, Any] | None,
    workspace_types: CallFacts,
    catalog_rules: CarrierRules,
) -> dict[str, Any] | None:
    """The D00 §5a type reference one call argument names, before wrapper
    unwrapping — `argument_descriptor`'s own rules, split out so
    `argument_descriptor` itself stays a one-line call into the shared
    `payload_descriptor_under` projection."""
    if argument is None:
        return None
    kind = argument.get("kind")
    if kind == "class":
        symbol = argument.get("symbol")
        return None if symbol is None else bare_reference(str(symbol))
    if kind == TYPE_FORM:
        # A type form read as the type it names (`type_form_reference`, R24).
        reference = argument.get("reference")
        return reference if isinstance(reference, dict) else None
    if kind in _LITERAL_WIRE_TYPES:
        return _literal_reference(str(kind))
    if kind == PARAMETER_KIND:
        # **The payload was handed straight through from the caller's own signature**
        # (`OI-77`). The VALUE of a parameter lives in whatever called this method, which
        # is why `parameter` belongs in `_UNREAD_KINDS` and why a `channel_arg` reading one
        # stays `unresolved` — a destination IS its value. A payload is the other question:
        # what a contract needs is the TYPE, and the caller states it.
        #
        # Measured before it was written: 22 of the fixture's 25 outbound `single_call` rows
        # carried no contract at all, across six catalogs, and the three that did all passed
        # a `new` expression. **That is the measurement AT THE TIME this rung landed, not a
        # standing count** — the fixture keeps gaining rows (28 by W47), and a bare number in
        # a comment goes stale with nothing to notice. The declared type is the same claim
        # every shape derived from a signature already makes.
        index = parameter_index(argument)
        declared_parameters = parameters_of(argument, workspace_types)
        if index is None or index >= len(declared_parameters):
            return None
        # The `type` member, not the entry. A declared parameter is `{name, annotations,
        # erased_symbol, type, type_annotations}`; the D00 §5a reference every other rung
        # here roots is the `type`, and handing the whole entry to `root_type` raises on
        # the `symbol` it does not carry.
        declared = declared_parameters[index].get("type")
        return declared if isinstance(declared, dict) else None
    if kind == "unresolved" and catalog_rules.rules.serializers:
        serialized = _serialized_model(argument, workspace_types, catalog_rules.rules)
        if serialized is not None:
            return serialized
    if kind != "instance":
        # `null`, `lambda`, `unresolved`, `field`, `concat`: none of these names a payload
        # type at all. A `field`'s type is knowable in the same way a parameter's is and is
        # NOT read here — the ladder that answers a field is `field_facts`', and reaching
        # into it from this projection would be a second opinion about the same fact.
        return None
    symbol = argument.get("symbol")
    if symbol is None:
        return None
    symbol = str(symbol)
    supertype = workspace_types.supertypes.get(symbol)
    if supertype is not None and str(supertype.get("symbol")) in catalog_rules.type_carriers:
        carried = supertype.get("arguments") or []
        # A carrier declared with nothing at its own payload position — the
        # same "declared envelope, nothing visible inside it" case §2a's
        # `root_type` already names — is no payload, not a crash.
        return carried[0] if carried else None
    payload_ctor_arg = catalog_rules.call_wrappers.get(symbol)
    if payload_ctor_arg is not None:
        constructor = linked_constructor(
            symbol, argument.get("source"), workspace_types, argument=argument
        )
        if constructor is None:
            return None
        ctor_arguments = constructor.get("arguments") or []
        if payload_ctor_arg >= len(ctor_arguments):
            return None
        # Exactly one hop (D02 §2h: "the engine follows exactly that one hop
        # and stops"): the ctor's own payload argument is read as a terminal
        # reference — never through `_reference_of` again, which would let a
        # ctor argument that happens to itself be a `type_carriers` or
        # `call_wrappers` instance chain into a second hop the catalog never
        # asked for.
        return _terminal_reference(ctor_arguments[payload_ctor_arg])
    return bare_reference(symbol)


def _serialized_model(
    argument: dict[str, Any], workspace_types: CallFacts, rules: Rules
) -> dict[str, Any] | None:
    """The model an argument serialises where it is the result of one of the shape model's
    `serializers` called in this method (`json=order.model_dump(by_alias=True)`, plan 3 N4):
    the call's own owner, the type the scanner read its receiver as. Only where the call
    writes `serializer_names_when` (pydantic's `by_alias=True`): without it the call writes the
    fields' own names, which are not the shape's wire names where a field is renamed, so the
    body is not described."""
    source = argument.get("source")
    if source is None:
        return None
    made = next(
        (
            site
            for site in workspace_types.caller_call_sites
            if site.get("result") == source and site.get("name") in rules.serializers
        ),
        None,
    )
    if made is None or made.get("owner") is None:
        return None
    if rules.serializer_names_when is not None:
        keyword, value = rules.serializer_names_when
        written = next(
            (one for one in made.get("arguments") or [] if one.get("keyword") == keyword), None
        )
        # A literal equal to the value, of the value's own kind (`1` is not `True`).
        if (
            written is None
            or written.get("value") != value
            or (written.get("kind") == "boolean") != isinstance(value, bool)
        ):
            return None
    # What a serialiser writes is never None, and a Python reference states no format (D00
    # §5b), as the parameter a model is handed by does.
    return {**bare_reference(str(made["owner"])), "nullable": False, "wire_format": None}


# The argument kind a reader gives a value it read as a type form (`type_form_reference`): never
# written by a scanner, only by the reader that read the form, with the `reference` it names.
TYPE_FORM = "type_form"
# A subscript of a class, as a call (N2): `<form>#__class_getitem__(arguments)`; and a subscript
# the scanner could not tell was of a class (a class imported from another file), the protocol
# call `__getitem__` on it, which subscripting a CLASS runs as `__class_getitem__`.
_CLASS_GETITEM = "__class_getitem__"
_GETITEM = "__getitem__"


def type_form_reference(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    is_class: Callable[[str], bool],
    within: Path | None = None,
) -> dict[str, Any] | None:
    """The type a value in a type slot names where it is a type form (plan
    2026-11-08-python-fastapi-inbound R24): `ListResource[Order]` and `list[Order]` are the
    static call `<form>#__class_getitem__` (N2), read as a D00 §5a reference to the form's class
    holding each argument, a class or a form in turn (a name holding a class is that class). A
    subscript written `__getitem__` on a value the walk reads as a CLASS (a class imported from
    another file) is the same form: Python runs `__class_getitem__` for it. Every path of the
    value is read (`values.producer_paths`; `within`, a path the reader already took, keeps only
    the paths agreeing with it), and only one type every path names is the answer: None where a
    path ends at anything else, or two paths name two types. **A form is a type only where its
    owner is a class** (`is_class`: a class the module declares, or one the shape model gives a
    wire type, such as `list`): `Optional[X]` and `Union[...]` are the language's special
    forms, no class, so a value naming one, or holding one anywhere, is None."""
    found: dict[str, dict[str, Any]] = {}
    for made, answer in _type_ends(index, site, slot, within):
        reference: dict[str, Any] | None
        if made is not None and made.get("name") in (_CLASS_GETITEM, _GETITEM):
            reference = _form_reference(index, made, is_class)
        elif (
            made is None
            and answer is not None
            and answer.kind == LITERAL
            and answer.literal_kind == SYMBOL
            and names_a_type(str(answer.value))
        ):
            # A name holding a class, as an argument of a form (`list[Alias]`).
            reference = bare_reference(str(answer.value))
        else:
            return None
        if reference is None:
            return None
        found[json.dumps(reference, sort_keys=True)] = reference
    return next(iter(found.values())) if len(found) == 1 else None


def _type_ends(
    index: ValueIndex, site: Mapping[str, Any], slot: int, within: Path | None
) -> list[tuple[Mapping[str, Any] | None, Answer | None]]:
    """Where each path of `site`'s argument at `slot` ends: the call that made it, else the
    value. A value a subscript made in the same frame is that subscript, which the walk ends at
    with no call named where the subscript is a protocol call (`__getitem__`)."""
    arguments = site.get("arguments") or []
    written = arguments[slot] if 0 <= slot < len(arguments) else None
    source = written.get("source") if isinstance(written, dict) else None
    if source is not None:
        caller = str(site["caller"])
        made = [
            index.calls.sites.get((caller, ordinal))
            for ordinal in index.edges.producers.get((caller, int(source)), ())
        ]
        if made and all(one is not None and one.get("name") == _GETITEM for one in made):
            return [(one, None) for one in made]
    ends: list[tuple[Mapping[str, Any] | None, Answer | None]] = []
    for producer, path in producer_paths(index, site, slot, PRODUCER):
        if within is not None and path.joined(within) is None:
            continue
        ends.append((call_ended_at(index, producer), producer.ended_at))
    return ends


def _form_reference(
    index: ValueIndex, form: Mapping[str, Any], is_class: Callable[[str], bool]
) -> dict[str, Any] | None:
    """One subscript of a class as the reference it names: the subscripted class (the static
    call's owner, or the class a `__getitem__` call's receiver holds on every path), with each
    written argument, a class or a type form, as its type argument."""
    owner: str | None = str(form.get("owner")) if form.get("name") == _CLASS_GETITEM else None
    if owner is None:
        held = {
            str(producer.ended_at.value)
            for producer, _ in producer_paths(index, form, RECEIVER, PRODUCER)
            if producer.ended_at is not None
            and producer.ended_at.kind == LITERAL
            and producer.ended_at.class_object
        }
        if len(held) != 1:
            return None
        (owner,) = held
    if not is_class(owner):
        return None
    arguments: list[dict[str, Any]] = []
    for slot, argument in enumerate(form.get("arguments") or []):
        if argument.get("keyword") is not None:
            return None
        if argument.get("kind") == "class" and argument.get("symbol") is not None:
            arguments.append(bare_reference(str(argument["symbol"])))
            continue
        nested = type_form_reference(index, form, slot, is_class)
        if nested is None:
            return None
        arguments.append(nested)
    return {**bare_reference(owner), "arguments": arguments}


def _terminal_reference(argument: dict[str, Any] | None) -> dict[str, Any] | None:
    """The bare reference a `call_wrappers` one-hop stops on: the ctor
    argument's own type, read verbatim from a `class` or `instance` kind,
    with no further D02 §2h resolution — the one hop is the whole rule."""
    if argument is None or argument.get("kind") not in ("class", "instance"):
        return None
    symbol = argument.get("symbol")
    return None if symbol is None else bare_reference(str(symbol))


# D00 §5's literal argument kinds, each projected into the one D00 §5b wire
# type it can be. The kind *is* the answer: a literal carries its own type,
# so this is the one payload projection needing neither a symbol nor a
# catalog's knowledge of one — `int` and `long` are the fact grammar's own
# names for the two integer widths, and `wire_format` is what keeps them
# apart on the wire.
_LITERAL_WIRE_TYPES: dict[str, tuple[str, str]] = {
    "string": ("string", ""),
    "int": ("integer", "int32"),
    "long": ("integer", "int64"),
    "boolean": ("boolean", ""),
}

# Descriptor grammar, not language knowledge (D00 §5a): an array symbol is
# its element's symbol with this suffix. Parsed here — and only here —
# because a `class`/`instance` argument carries a bare symbol and nothing
# else, so the element reference a scanned field already arrives with has to
# be rebuilt from the one thing the argument does carry.
_ARRAY_SUFFIX = "[]"


def _literal_reference(kind: str) -> dict[str, Any]:
    """A D00 §5a type reference synthesised from a literal argument's own
    kind. `symbol` is empty because a literal names no type — nothing keys a
    `known_types` entry or an enum on it, and nothing may root a shape at
    it. `nullable: False` for the same reason a primitive's own reference is
    not nullable: a literal is a value, and an absent one is D00 §5's `null`
    kind instead."""
    wire_type, wire_format = _LITERAL_WIRE_TYPES[kind]
    return {
        "symbol": "",
        "arguments": [],
        "wire_type": wire_type,
        "wire_format": wire_format,
        "nullable": False,
    }


def bare_reference(symbol: str) -> dict[str, Any]:
    """A D00 §5a type reference synthesised from a bare symbol — a `class`
    literal or a constructed `instance` carries only its type, never the
    `wire_type`/`nullable` projection a typed signature reference does.
    `wire_type: object` is not a guess: both argument kinds name a concrete
    reference type. `nullable: True` is the same default a language whose
    every reference type permits null gives a `resolved` field absent any
    narrower answer (D00 §5a) — `wire_descriptor_of` still overrides both from
    `known_types` or the enum set where the catalog names one, which is how
    a scalar type the serialiser flattens (and the `Void` that reaches no
    wire at all) stops being described as an object here.

    An array symbol keeps its element as its single type argument, exactly
    as a scanned `String[]` field's own reference does (D00 §5a): without
    it, `OrderView[].class` and `String[].class` are the same `array`
    holding nothing, which is the one thing `item` exists to prevent."""
    if symbol.endswith(_ARRAY_SUFFIX):
        return {
            "symbol": symbol,
            "arguments": [bare_reference(symbol[: -len(_ARRAY_SUFFIX)])],
            "wire_type": "array",
            "wire_format": "",
            "nullable": True,
        }
    return {
        "symbol": symbol,
        "arguments": [],
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
    }
