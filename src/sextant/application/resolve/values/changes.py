"""Which fields hold a list or a dict that a call changes in a way the facts do not state."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.argument_slots import (
    UNFILLED,
    UNPACKED_SEQUENCE,
    call_slots,
)
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.values.terms import READ_LISTS


def changed_lists(index: ValueIndex) -> frozenset[str]:
    """The fields whose list is not exactly known from its writes, because a call is made ON
    the field (`x.remove(v)`, `x.sort()`) that the facts do not state as a write: a written
    method, or a store or a delete of an element (`__setitem__` / `__delitem__`). A read the
    language makes (`for v in x`, `x[0]`, `v in x`) is none. A list handed to a call is still
    read (ruled 2026-11-23): the walk reads a field's writes and tracks no hand-over of a
    field. Where the body the call enters is read and makes such a call on the parameter the
    field fills, there or in a body it hands that parameter on to, the field is changed too
    (`keep(VERBS)`, `def keep(v): v.append(x)`, OI-510). A field written as another name's
    list (`VERBS = BASE`) is that list, so a call that changes it through the second name
    changes the first too (`VERBS.remove(v)`: `BASE` is changed, OI-516). Empty where the
    module's lists do not change in place (`CallRules.lists_change_in_place`). A fold of the
    index: a binding round changes the bodies a call enters, so a walk records its read of a
    field's answer (`READ_LISTS`), and the round puts each field whose answer it changed into
    what it changed (`lists_compared`)."""
    if not index.rules.lists_change_in_place:
        return frozenset()
    sites, constants = index.calls.sites, index.writes.constants
    changed = {
        str(site["receiver_field"])
        for site in sites.values()
        if site.get("receiver_field") is not None and _changes(site)
    }
    parameters = {
        (method, int(str(site["receiver_parameter"])))
        for (method, _), site in sites.items()
        if site.get("receiver_parameter") is not None and _changes(site)
    }
    changed |= _handed_on(index, index.call_edges.callees, parameters)
    return _with_other_names(changed, constants)


# A field, or a parameter of a method (`_whole_of`).
_Holder = str | tuple[str, int]


def _handed_on(
    index: ValueIndex,
    callees: Mapping[tuple[str, int], tuple[str, ...]],
    parameters: set[tuple[str, int]],
    *,
    inside: bool = False,
) -> set[str]:
    """The fields a call hands to a body that changes the parameter they fill, one of
    `parameters`, there or in a body it hands that parameter on to. `inside`: also where the
    call hands on an element of the field (`f(S["a"])`). `callees` is the index's, read by the
    fold that asks."""
    sites = index.calls.sites
    call_parameters = index.declared.call_parameters

    def holder(caller: str, entry: Mapping[str, Any]) -> _Holder | None:
        if entry.get("kind") == "field":
            return None if entry.get("symbol") is None else str(entry["symbol"])
        if entry.get("kind") == "parameter":
            return None if entry.get("value") is None else (caller, int(str(entry["value"])))
        return _whole_of(index, caller, entry.get("source")) if inside else None

    # The calls that hand a field or a parameter to a body, with the parameter it fills.
    handed: list[tuple[str, int, _Holder]] = []
    if parameters:
        for key, site in sites.items():
            arguments = site.get("arguments") or []
            held = [
                None if a.get("keyword") == UNPACKED_SEQUENCE else holder(key[0], a)
                for a in arguments
            ]
            if not any(held):
                continue
            for callee in callees.get(key, ()):
                declared = call_parameters.get(callee)
                if declared is None:
                    continue
                through = (
                    key in index.calls.class_receivers and callee in index.declared.instance_methods
                )
                for position, slot in enumerate(call_slots(arguments, declared, through)):
                    if slot != UNFILLED and (given := held[slot]) is not None:
                        handed.append((callee, position, given))
    changed: set[str] = set()
    grown = True
    while grown:
        grown = False
        for callee, position, given in handed:
            if (callee, position) not in parameters:
                continue
            if isinstance(given, str):
                changed.add(given)
            elif given not in parameters:
                parameters.add(given)
                grown = True
    return changed


def _whole_of(index: ValueIndex, caller: str, value: object) -> _Holder | None:
    """The field or the parameter whose element, at any depth, the value id `value` of
    `caller` is (`S["a"]["b"]` is of `S`); None for any other value."""
    while value is not None:
        made = index.edges.producers.get((caller, int(str(value))))
        read = index.calls.sites.get((caller, min(made))) if made else None
        if read is None or read["name"] != "__getitem__":
            return None
        if read.get("receiver_field") is not None:
            return str(read["receiver_field"])
        if read.get("receiver_parameter") is not None:
            return caller, int(str(read["receiver_parameter"]))
        value = read.get("receiver")
    return None


def _with_other_names(
    changed: set[str], constants: Mapping[str, Sequence[tuple[str | None, Mapping[str, Any]]]]
) -> frozenset[str]:
    """`changed` with each name whose value a changed name was written as (`T = S`)."""
    pending = list(changed)
    while pending:
        for _, entry in constants.get(pending.pop(), ()):
            other = entry.get("symbol")
            if entry.get("kind") == "field" and other is not None and str(other) not in changed:
                changed.add(str(other))
                pending.append(str(other))
    return frozenset(changed)


def _changes(site: Mapping[str, Any]) -> bool:
    """Whether a call made on a list or a dict may change it: a written method, or a store or
    a delete of an element. A read the language makes (`for v in x`, `x[0]`) is none."""
    name = str(site["name"])
    return not name.startswith("__") or name in ("__setitem__", "__delitem__")


def changed_inside(index: ValueIndex) -> frozenset[str]:
    """The fields holding a dict changed at a depth: a call that changes what an element read
    of the field gives (`S["a"]["b"] = v`, `S["a"].update(m)`), in any body, also through a
    name that element was written to (`d = S["a"]`, `d["b"] = v`) or a parameter it or the
    field fills. A fold of the index, compared as `changed_lists` is."""
    changed: set[str] = set()
    parameters: set[tuple[str, int]] = set()
    for (caller, _), site in index.calls.sites.items():
        if not _changes(site):
            continue
        held: _Holder | None
        if site.get("receiver_field") is not None:
            held = str(site["receiver_field"])
        elif site.get("receiver_parameter") is not None:
            held = (caller, int(str(site["receiver_parameter"])))
        else:
            held = _whole_of(index, caller, site.get("receiver"))
        if isinstance(held, str):
            changed.add(held)
        elif held is not None:
            parameters.add(held)
    changed |= _handed_on(index, index.call_edges.callees, parameters, inside=True)
    # The names an element of a dict was written to, each with that dict.
    pending = list(changed)
    while pending:
        for writer, entry in index.writes.produced.get(pending.pop(), ()):
            whole = _whole_of(index, writer, entry.get("source"))
            if isinstance(whole, str) and whole not in changed:
                changed.add(whole)
                pending.append(whole)
    return _with_other_names(changed, index.writes.constants)


def lists_compared(before: frozenset[str], after: frozenset[str]) -> frozenset[Any]:
    """The fields a binding round made changed or not changed (`changed_lists`), as a walk
    records reading them (`READ_LISTS`)."""
    return frozenset((READ_LISTS, field) for field in before ^ after)
