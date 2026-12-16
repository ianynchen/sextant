"""Answers which handlers a dispatch reaches."""

from collections.abc import Mapping
from typing import Any

# The match rule under which an unpredicated match ends its group's search.
_FIRST = "first"


def reachable_handlers(
    rows: list[dict[str, Any]],
    key_type: str | None,
    key_value: str | None,
    supertypes: Mapping[str, set[str]],
    match: str,
) -> list[dict[str, Any]]:
    """The registrations a value reaches under the `match` rule (spec 2026-11-05 §1). `first`:
    per group in `rows`' order, the first unpredicated registration it matches, and every
    predicated one before it that matches (a predicate may decline, so it never shadows, spec
    2026-11-04 §3d item 2). `all` and `one`: every registration it matches, in every group —
    every listener of its class, or every receiver one of which takes it. A class registration
    matches when the value's class is that class or any of its supertypes; a value
    registration when `key_value` is its constant; a predicate-only registration (no class, no
    value, predicated) matches every value whose class was read. A registration whose class is
    unknown matches nothing. `rows` are `dispatch_registrations` rows.

    `supertypes` maps a type to its supertypes, classes and interfaces alike; the closure is
    computed HERE, transitively, so a map of direct supertypes (`type_hierarchy`'s rows, or
    `Dispatch.ancestors` read as names) is enough, and a transitive one gives the same answer.
    A constant value is passed with BOTH its class and its value: a class registration takes it
    by class, a value registration by identity."""
    reached: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(row["group"]), []).append(row)
    assignable = set[str]() if key_type is None else _ancestry(key_type, supertypes)
    for registrations in groups.values():
        for registration in sorted(registrations, key=lambda row: int(row["position"])):
            if not _matches(registration, assignable, key_value):
                continue
            reached.append(registration)
            if match == _FIRST and not registration["predicated"]:
                break
    return reached


def reached_by(
    rows: list[dict[str, Any]],
    key_type: str | None,
    key_value: str | None,
    supertypes: Mapping[str, set[str]],
) -> list[dict[str, Any]]:
    """`reachable_handlers` over rows of every match rule at once, each row under its own
    (`dispatch_registrations.match`): the registrations of each rule are asked by that rule,
    in the rules' first-seen order, so a hop pass reading one table never applies one
    catalog's rule to another's registrations."""
    by_match: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_match.setdefault(str(row["match"]), []).append(row)
    return [
        registration
        for match, matching in by_match.items()
        for registration in reachable_handlers(matching, key_type, key_value, supertypes, match)
    ]


def certain_cases(
    rows: list[dict[str, Any]],
    key_type: str,
    supertypes: Mapping[str, set[str]],
    constant_classes: Mapping[str, str | None],
    known_classes: frozenset[str],
    declared: bool = True,
    key_value: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """The registrations a value is asked of, and whether the send is also NOT READ.

    **A keyless registration** (key, value and object all NULL, not predicated: a generic
    listener parameter, ruling 16, or a case the walk did not read) may take ANY value, its
    key being unknown, so it makes every send of its mechanism also not read (under `first`,
    when it comes before the group's first certain case), never a stop naming the value's
    class as handled by nobody. That holds for a value read exactly (`declared` False, `new
    Command()`, a constant `key_value`) as for one read by its declared type.

    The registrations a value read only by its DECLARED type (a call's declared return, a
    parameter's or a field's type) is asked of, and whether the send is also NOT READ. Such a
    value is `key_type` or any subtype of it, so every registration of `key_type` or a
    supertype of it is certainly reached, and those hops are true under every `match`
    (ruling 14 as corrected by the re-review, 2026-11-05). What the declared type cannot say:

    A registration not certainly reached may still take some subtype of the value: a class
    registration naming a strict subtype, or a type unrelated to `key_type` (neither above nor
    below it) unless both are classes (`known_classes`: a subtype of a class extends no
    unrelated class, and an interface-typed value's subtype may implement any interface), and
    a value registration whose constant's class is not such an unrelated class.

    - **Under `all` and `one`**, any such registration keeps the certain hops and makes the
      send also not read, never a stop naming `key_type` as if nobody handled it.
    - **Under `first`**, such a case before the group's first certain unpredicated case leaves
      the group out (not read there); a case after the first certain one is never reached. Finality is not read, so a final declared type is
      treated as one a subclass may extend (not read where it could have been, never false).

    Returns the registrations to ask (every row but the left-out groups) and whether the send
    adds the not-read row."""
    above = _ancestry(key_type, supertypes)

    def below(type_: str) -> bool:
        return type_ != key_type and key_type in _ancestry(type_, supertypes)

    def unrelated_class(type_: str) -> bool:
        return (
            type_ not in above
            and not below(type_)
            and type_ in known_classes
            and key_type in known_classes
        )

    def keyless(row: Mapping[str, Any]) -> bool:
        return (
            row["key_type"] is None
            and row["key_value"] is None
            and row.get("key_object") is None
            and not row["predicated"]
        )

    def may_take(row: Mapping[str, Any]) -> bool:
        """Whether a registration not certainly reached may still take some subtype of the
        value: a class key not above `key_type` and not a class unrelated to it, or a value
        key whose constant's class is not such a class."""
        if keyless(row):
            return True
        if not declared:
            return False
        if row["key_type"] is not None:
            return str(row["key_type"]) not in above and not unrelated_class(str(row["key_type"]))
        if row["key_value"] is not None:
            constant_class = constant_classes.get(str(row["key_value"]))
            return constant_class is None or not unrelated_class(constant_class)
        return False

    narrower = False
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["match"] == _FIRST:
            groups.setdefault(str(row["group"]), []).append(row)
        elif may_take(row):
            narrower = True
    undecided: set[str] = set()
    for group, registrations in groups.items():
        for registration in sorted(registrations, key=lambda row: int(row["position"])):
            case_type = registration["key_type"]
            certain = (case_type is not None and str(case_type) in above) or (
                key_value is not None and registration["key_value"] == key_value
            )
            if certain:
                if not registration["predicated"]:
                    break
                continue
            if may_take(registration):
                undecided.add(group)
                break
    kept = [row for row in rows if row["match"] != _FIRST or str(row["group"]) not in undecided]
    return kept, narrower or bool(undecided)


def served_cases(
    rows: list[dict[str, Any]],
    key_class: str | None,
    supertypes: Mapping[str, set[str]],
    constant_classes: Mapping[str, str | None],
) -> list[dict[str, Any]]:
    """The registrations a value of `key_class` can reach, whichever subtype it is: an inbound
    key's handlers (spec 2026-11-04 §3d item 6), where the key names a class (`Command`) and a
    sender sends any instance of it.

    The hop rule, asked once per candidate class, so the two always agree: `reached_by` for
    `key_class` and for each type in `supertypes` that has it among its supertypes (a
    `Reserve`, a `Release`), and for each constant a value registration names whose class
    (`constant_classes`, the constant's declared type) is one of those types
    (`Tick.INSTANCE`). A registration shadowed for every one of them is not reached; a
    predicated one is, as for a hop. Reading "every registration under a subtype" instead
    would name one that a `Command` registration before it shadows, a handler no value can
    run, and would miss a `Command` registration taking a subtype it was not registered for.

    No class (`None`, not read) reaches nothing, never every registration. One entry per
    registration, in `(group, position)` order."""
    if key_class is None:
        return []
    classes = {key_class} | {
        candidate for candidate in supertypes if key_class in _ancestry(candidate, supertypes)
    }
    values: list[tuple[str, str | None]] = [(candidate, None) for candidate in sorted(classes)]
    for constant in sorted({str(row["key_value"]) for row in rows if row["key_value"]}):
        constant_class = constant_classes.get(constant)
        if constant_class in classes:
            values.append((str(constant_class), constant))
    reached: dict[tuple[str, int], dict[str, Any]] = {}
    for candidate, value in values:
        for registration in reached_by(rows, candidate, value, supertypes):
            reached.setdefault(
                (str(registration["group"]), int(registration["position"])), registration
            )
    return [reached[key] for key in sorted(reached)]


def _ancestry(start: str, supertypes: Mapping[str, set[str]]) -> set[str]:
    """`start` and every supertype of it, transitively: the classes a `start` is assignable
    to."""
    found = set[str]()
    pending = [start]
    while pending:
        current = pending.pop()
        if current not in found:
            found.add(current)
            pending.extend(supertypes.get(current, ()))
    return found


def _matches(registration: Mapping[str, Any], assignable: set[str], key_value: str | None) -> bool:
    if registration["key_type"] is not None:
        return registration["key_type"] in assignable
    if registration["key_value"] is not None:
        return key_value is not None and registration["key_value"] == key_value
    return bool(registration["predicated"])
