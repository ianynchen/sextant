"""Reads where a value is handed to another method (spec 2026-11-02 rules 1-3)."""

from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import Code
from sextant.application.resolve.values.rows import nested_entries
from sextant.application.resolve.values.terms import PARAMETER, UNCHANGEABLE
from sextant.domain.symbols import (
    bare_descriptor,
    descriptor_slots,
    method_descriptor,
    returned_slot,
    returned_type,
    slot_of_type,
)


@dataclass(frozen=True, slots=True)
class HandOffs:
    """**Where a value is HANDED to another method** (spec 2026-11-02 rules 1-3, `Windows.window`),
    read off the projected rows, so a slot here is the callee's parameter (the package
    docstring's invariant)."""

    # (method, value id) -> `(ordinal, slot)` of every argument whose `source` is the value, and
    # (method, parameter index) -> the same for an argument of kind `parameter`. A slot the
    # site's own descriptor types as one a callee cannot change (`UNCHANGEABLE`) is left out: it
    # is not a hand-off.
    handed: Mapping[tuple[str, int], tuple[tuple[int, int], ...]]
    handed_parameters: Mapping[tuple[str, int], tuple[tuple[int, int], ...]]
    # (method, value id) and (method, parameter index) -> the ordinals of calls the value
    # reaches BELOW the top level of an argument — an array element, a merge candidate (fix
    # round 1, M3). Such a call cannot be followed per element, so it ends the path.
    nested: Mapping[tuple[str, int], tuple[int, ...]]
    nested_parameters: Mapping[tuple[str, int], tuple[int, ...]]
    # A value id's own type as the facts state it, in the JVM's spelling: what the call that
    # produced it is declared to return, or the type a construction built (M1).
    value_types: Mapping[tuple[str, int], str]
    # (method, owner type) -> the ordinals of instance calls whose receiver the facts cannot
    # name (no `receiver`, `receiver_parameter` or `receiver_field`): a value merged on a branch
    # — a parameter reassigned with a default — loses its id as a receiver (M4), so such a call
    # on the held value's own type may be a call on it.
    unread_receivers: Mapping[tuple[str, str], tuple[int, ...]]
    # The types a lambda or method reference in this module implements (the return type of a
    # `dynamic` site naming a body): `dispatch` lists no such body as a candidate, so a call
    # through one of these types reaches bodies `call_edges` does not name (M5).
    lambda_types: frozenset[str]


def hand_offs(code: Code) -> HandOffs:
    """`code`'s hand-offs, read off its call sites at the first ask. A reader asks at its first
    need and not when it is made: most values are handed nowhere, and this reads every site."""
    return code.fold(_read_hand_offs)


def _read_hand_offs(code: Code) -> HandOffs:
    """One pass over the projected rows, in the query's order."""
    shapes = _Shapes(not_hand_offs=code.stated.not_hand_offs)
    for row in code.calls.rows:
        _record_hand_offs(row, str(row["caller"]), int(str(row["ordinal"])), shapes)
    return HandOffs(
        handed={key: tuple(value) for key, value in shapes.handed.items()},
        handed_parameters={key: tuple(value) for key, value in shapes.handed_parameters.items()},
        nested={key: tuple(value) for key, value in shapes.nested.items()},
        nested_parameters={key: tuple(value) for key, value in shapes.nested_parameters.items()},
        value_types=shapes.value_types,
        unread_receivers={key: tuple(value) for key, value in shapes.unread_receivers.items()},
        lambda_types=frozenset(shapes.lambda_types),
    )


@dataclass
class _Shapes:
    """What `_record_hand_offs` gathers from the projected rows, one pass, for `HandOffs`."""

    handed: dict[tuple[str, int], list[tuple[int, int]]] = dataclass_field(default_factory=dict)
    handed_parameters: dict[tuple[str, int], list[tuple[int, int]]] = dataclass_field(
        default_factory=dict
    )
    nested: dict[tuple[str, int], list[int]] = dataclass_field(default_factory=dict)
    nested_parameters: dict[tuple[str, int], list[int]] = dataclass_field(default_factory=dict)
    value_types: dict[tuple[str, int], str] = dataclass_field(default_factory=dict)
    unread_receivers: dict[tuple[str, str], list[int]] = dataclass_field(default_factory=dict)
    lambda_types: set[str] = dataclass_field(default_factory=set)
    not_hand_offs: frozenset[str] = frozenset()


def _record_hand_offs(row: Mapping[str, Any], method: str, ordinal: int, shapes: _Shapes) -> None:
    """One projected site's contribution to the tables `HandOffs` describes.

    A top-level argument naming a value (`source`) or a parameter is a hand-off to the
    callee's parameter at that slot. The parameter's type is read off THIS row's descriptor,
    which the projection keeps in step with its argument list (a bridge row carries the
    sibling's descriptor beside the sibling's slots), so slot *i* is descriptor parameter *i*.
    A slot the descriptor does not reach is kept as a hand-off: nothing says it cannot be
    changed. A `lambda` argument's `source` is the lambda object, not a value a reader asks
    about, and is left out.

    A value or parameter BELOW the top level — an element of an `array`, a candidate of a
    `merge` — is a `nested` hand-off: whatever the callee does with it cannot be followed per
    element."""
    descriptor = row.get("descriptor")
    if row.get("result") is not None and descriptor:
        shapes.value_types[(method, int(str(row["result"])))] = returned_slot(str(descriptor))
    owner = str(row.get("owner"))
    if row["name"] == "<init>" and row.get("receiver") is not None:
        shapes.value_types.setdefault((method, int(str(row["receiver"]))), slot_of_type(owner))
    if row.get("invoke_kind") == "dynamic" and row.get("implementation") and descriptor:
        implemented = returned_type(str(descriptor))
        if implemented is not None:
            shapes.lambda_types.add(implemented)
    if (
        row.get("invoke_kind") not in ("static", "dynamic")
        and row["name"] != "<init>"
        and row.get("receiver") is None
        and row.get("receiver_parameter") is None
        and row.get("receiver_field") is None
    ):
        shapes.unread_receivers.setdefault((method, slot_of_type(owner)), []).append(ordinal)
    # The user's ruling of 2026-11-02: a call to an owner the catalogs declare in
    # `not_hand_offs` (a compiler's null checks) takes the value without handing it off.
    if owner in shapes.not_hand_offs or owner + str(row["name"]) in shapes.not_hand_offs:
        return
    arguments = row["arguments"] or []
    slots: tuple[str, ...] | None = None
    for slot, argument in enumerate(arguments):
        for inner in nested_entries(argument):
            if inner.get("source") is not None and inner.get("kind") != "lambda":
                shapes.nested.setdefault((method, int(str(inner["source"]))), []).append(ordinal)
            elif inner.get("kind") == PARAMETER and inner.get("value") is not None:
                shapes.nested_parameters.setdefault((method, int(str(inner["value"]))), []).append(
                    ordinal
                )
        if argument.get("kind") == "lambda":
            continue
        source = argument.get("source")
        parameter = argument.get("value") if argument.get("kind") == PARAMETER else None
        if source is None and parameter is None:
            continue
        if slots is None:
            slots = descriptor_slots(str(descriptor))[0] if descriptor else ()
        if slot < len(slots) and slots[slot] in UNCHANGEABLE:
            continue
        if source is not None:
            shapes.handed.setdefault((method, int(str(source))), []).append((ordinal, slot))
        else:
            shapes.handed_parameters.setdefault((method, int(str(parameter))), []).append(
                (ordinal, slot)
            )


def stated_hand_offs(code: Code) -> frozenset[tuple[str, str, str, int]]:
    """The hand-offs a catalog states the effect of (`Catalog.hand_off_effects`, spec
    2026-11-02 rule 7), as `(owner, name, descriptor, slot)` in the site's own spelling. A
    value handed to one is not `escapes`: the statement says which part of it the call binds,
    and that it changes nothing else, so the path goes on with the call recorded."""
    return code.fold(_stated_hand_offs)


def _stated_hand_offs(code: Code) -> frozenset[tuple[str, str, str, int]]:
    return frozenset(
        (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"]))
        for e in code.stated.hand_off_effects
    )


def stated_hands(
    code: Code,
) -> Mapping[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None]:
    """Where a stated call hands the value on to an interface method a module may implement
    (`hand_off_effects`' `hands_to`, spec 2026-11-02 rule 7 as ruled for a listener): per
    stated hand-off, the module's bodies of that method with the parameter the value lands
    on, or None where they cannot be listed. Read as a lambda's capture is
    (`Windows._captured`). Built at the first ask: it reads every call site
    (`hand_offs`)."""
    return code.fold(_stated_hands)


def _stated_hands(
    code: Code,
) -> dict[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None]:
    """For each stated hand-off whose entry says the call hands the value on (`hands_to`),
    every body this module has of each named interface method, with the parameter the value
    lands on — found as the JVM would dispatch it, per in-module subtype of the interface
    (`Dispatch.resolve`). None where one cannot be listed: a subtype whose method resolves to
    no body read here, or a type a lambda in the module implements (whose body `dispatch`
    does not list, fix round 1 M5). Built only where an entry names a `hands_to`, so a source
    stating none reads no dispatch here (§8.7)."""
    found: dict[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None] = {}
    named = [e for e in code.stated.hand_off_effects if e.get("hands_to")]
    if not named:
        return found
    dispatch = code.workspace.once(dispatch_of)
    lambda_types = hand_offs(code).lambda_types
    for effect in named:
        bodies: list[tuple[str, int]] = []
        listed = True
        for handed in effect["hands_to"]:
            owner, name, descriptor = (
                str(handed["owner"]),
                str(handed["method"]),
                str(handed["descriptor"]),
            )
            if owner in lambda_types:
                listed = False
            for subtype in dispatch.subtypes.get(bare_descriptor(owner), ()):
                declaring, _ = dispatch.resolve(subtype, name, descriptor)
                read = (
                    ()
                    if declaring is None
                    else dispatch.bodies.get(method_descriptor(declaring, name, descriptor), ())
                )
                if not read:
                    listed = False
                bodies.extend((body, int(handed["arg"])) for body in read)
        key = (str(effect["owner"]), str(effect["method"]), str(effect["descriptor"]))
        found[(*key, int(effect["arg"]))] = tuple(dict.fromkeys(bodies)) if listed else None
    return found
