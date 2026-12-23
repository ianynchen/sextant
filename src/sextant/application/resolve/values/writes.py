"""Reads the writes of one binding."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.argument_slots import (
    UNFILLED,
    UNPACKED_MAPPING,
    UNPACKED_SEQUENCE,
    call_slots,
)
from sextant.application.resolve.base.value_index import (
    ABSENT,
    GUARDS,
    INIT,
    LITERAL,
    SYMBOL,
    Answer,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values import terms
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.guards import (
    covers,
    guards_of,
    narrowed,
    others,
    taken,
)
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.paths import (
    only,
    through_element,
    trail_under,
    unresolved,
)
from sextant.application.resolve.values.terms import (
    ANSWER_KIND_OF,
    BINDING,
    CLASS_BODY,
    ESCAPES,
    EXTERNAL,
    NO_WRITER,
    NON_ENUMERABLE,
    NOT_AGAIN,
    NOT_READABLE,
    PARAMETER,
    READ_LISTS,
    WRITTEN_UNDER,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import bare_descriptor, method_name, owner_of


def _changed_lists(index: ValueIndex) -> frozenset[str]:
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
    what it changed (`_lists_compared`)."""
    if not index.rules.lists_change_in_place:
        return frozenset()
    sites, constants = index.calls.sites, index.writes.constants
    callees = index.call_edges.callees
    call_parameters = index.declared.call_parameters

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
    # The calls that hand a field or a parameter whole to a body, with the parameter it fills.
    handed: list[tuple[str, int, Mapping[str, Any], str]] = []
    if parameters:
        for key, site in sites.items():
            arguments = site.get("arguments") or []
            if not any(
                a.get("kind") in ("field", "parameter") and a.get("keyword") != UNPACKED_SEQUENCE
                for a in arguments
            ):
                continue
            for callee in callees.get(key, ()):
                declared = call_parameters.get(callee)
                if declared is None:
                    continue
                through = (
                    key in index.calls.class_receivers and callee in index.declared.instance_methods
                )
                for position, slot in enumerate(call_slots(arguments, declared, through)):
                    if slot != UNFILLED and arguments[slot].get("keyword") != UNPACKED_SEQUENCE:
                        handed.append((callee, position, arguments[slot], key[0]))
    grown = True
    while grown:
        grown = False
        for callee, position, entry, caller in handed:
            if (callee, position) not in parameters:
                continue
            if entry.get("kind") == "field" and entry.get("symbol") is not None:
                changed.add(str(entry["symbol"]))
            elif entry.get("kind") == "parameter" and entry.get("value") is not None:
                giver = (caller, int(str(entry["value"])))
                if giver not in parameters:
                    parameters.add(giver)
                    grown = True
    return _with_other_names(changed, constants)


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


def _changed_inside(index: ValueIndex) -> frozenset[str]:
    """The fields holding a dict changed at a depth: a call that changes what an element read
    of the field gives (`S["a"]["b"] = v`, `S["a"].update(m)`), in any body."""
    sites, producers = index.calls.sites, index.edges.producers
    changed: set[str] = set()
    for (caller, _), site in sites.items():
        if not _changes(site):
            continue
        read: Mapping[str, Any] | None = site
        while read is not None and read.get("receiver_field") is None:
            receiver = read.get("receiver")
            made = () if receiver is None else producers.get((caller, int(str(receiver))), ())
            read = sites.get((caller, min(made))) if made else None
            if read is not None and read["name"] != "__getitem__":
                read = None
        if read is not None and read is not site:
            changed.add(str(read["receiver_field"]))
    return _with_other_names(changed, index.writes.constants)


def _lists_compared(before: frozenset[str], after: frozenset[str]) -> frozenset[Any]:
    """The fields a binding round made changed or not changed (`_changed_lists`), as a walk
    records reading them (`READ_LISTS`)."""
    return frozenset((READ_LISTS, field) for field in before ^ after)


class BindingWrites:
    """Reads the writes of one binding.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Decided` and `CallIdentity`."""

    def __init__(self, walk: Walking, decided: Decided, identity: CallIdentity) -> None:
        self._walk = walk
        self._decided = decided
        self._identity = identity
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._changed_lists = walk.index.fold(_changed_lists, compared=_lists_compared)
        if walk.reader.entries:
            self._changed_lists |= walk.index.fold(_changed_inside)

    def binding_writes(
        self,
        written: "tuple[tuple[str, int], ...]",
        constants: "tuple[tuple[str | None, Mapping[str, Any]], ...]",
        produced: "tuple[tuple[str, Mapping[str, Any]], ...]",
        symbol: str,
        trail: Trail,
        frames: "Frames",
        own_classes: frozenset[str] | None = None,
    ) -> tuple[Reached, ...]:
        """The answers `binding`'s writes give: each constant as its literal, each parameter
        write through the writer's callers, each call-result write in the writer's frame. With
        `own_classes` (`_own_writes`), every write whose value crosses out of the writer (a
        parameter, or a value built from one: a template, a concat, a list) keeps only the
        paths whose object can be of one of those classes (`built_as`)."""
        reached: list[Reached] = []
        members = 0
        guarded, reader = self._index.writes.writers_under, self._walk.reader

        def on_own(found: "Sequence[Reached]", writer: str) -> "list[Reached]":
            classes = None if own_classes is None else self._classes.writes_on(writer, own_classes)
            if classes is None:
                return list(found)
            own_paths = [one for one in found if self._classes.built_as(one[0], writer, classes)]
            # Every call the walk read builds another object: this one was built by a call it
            # did not read (a class held in a value and called), so the value is from outside
            # (OI-222's answer), never nothing.
            return own_paths if own_paths or not found else [(trail, unresolved(EXTERNAL))]

        # Built when a write under a test not decided first needs them (cost, GUIDELINES §8.7:
        # most reads meet no such write): the arms the writes of this name are under,
        # `(writer, test, holds)`, and the methods that write the name under no test, its
        # value not read from the name itself. A write whose test is not decided on its path
        # is one of two values (ruling R17, `narrowed`) where the same method writes the name
        # under the other arm of that test, or writes it under no test (or, for a
        # constructor, the class body does): `_replaced` reads that plain write where the
        # test goes the other way.
        sets: list[tuple[set[tuple[str | None, str, bool]], set[str]]] = []

        def written_sets() -> tuple[set[tuple[str | None, str, bool]], set[str]]:
            if not sets:
                under = [
                    *((by, held.get(GUARDS)) for by, held in (*constants, *produced)),
                    *((method, guarded.get((symbol, method, index))) for method, index in written),
                ]
                arms = {
                    (by, str(guard.get("test")), bool(guard.get("holds")))
                    for by, guards in under
                    if guards is not None
                    for guard in guards_of(str(guards))
                }
                plain = {
                    by
                    for by, held in (*constants, *produced)
                    if by is not None
                    and held.get(GUARDS) is None
                    and symbol not in json.dumps(held, default=str)
                } | {
                    method
                    for method, index in written
                    if guarded.get((symbol, method, index)) is None
                }
                sets.append((arms, plain))
            return sets[0]

        def replaces(by: str | None) -> bool:
            return by is not None and any(
                each == by
                or (
                    CLASS_BODY in each
                    and method_name(bare_descriptor(by)) == INIT
                    and owner_of(bare_descriptor(by)) == owner_of(bare_descriptor(each))
                )
                for each in written_sets()[1]
            )

        # The writes that can replace a plain write of the name (`_replaced`): the writes of
        # a value or a call, and each parameter write under a test of its own body.
        replacing = (
            *produced,
            *(
                (method, {"kind": "parameter", "value": index, GUARDS: under})
                for method, index in written
                if (under := guarded.get((symbol, method, index))) is not None
            ),
        )

        def one_of_two(
            found: "Sequence[Reached]",
            by: str | None,
            guards: object,
            kept: tuple[int, ...],
            value: Mapping[str, Any] | None = None,
        ) -> "list[Reached]":
            if guards is None or not kept:
                return list(found)
            tests = guards_of(str(guards))
            arms = written_sets()[0]
            if any(
                (by, str(tests[at].get("test")), not bool(tests[at].get("holds"))) in arms
                for at in kept
            ) or (replaces(by) and (value is None or symbol not in json.dumps(value, default=str))):
                return narrowed(found)
            return list(found)

        for writer, entry, ran, undecided in (
            (by, held, ran, undecided)
            for by, held in constants
            # A write under a test decided false on a path gives nothing on it (`ran`).
            for ran, undecided in self._decided.ran_kept(held, by, trail, frames)
        ):
            mark = len(reached)
            # The write under its tests, where it runs under any (`trail_under`).
            here = trail_under(ran, symbol, writer, entry)
            replaced, flipped = self._replaced(
                here, symbol, writer, entry, constants, replacing, frames
            )
            if replaced is None:
                continue  # replaced in both arms of one test: read on no path
            # `flipped`: read where a write under a test not decided goes the other way.
            here = replaced
            # **A CONSTANT write needs no crossing** (`OI-138` cause 2): the value is in the
            # fact, so the answer is that literal on the path already travelled.
            #
            # **An entry this walk cannot read answers `not_readable`, and never nothing.**
            # The grammar carries kinds the walk has no literal for — `class` is one, and
            # `private Class<Order> t = Order.class` is ordinary code — and contributing no
            # answer there was a measured defect: with no answer and no other writer this
            # method returned an EMPTY tuple, which `resolve_site` reads as "no path answers
            # every slot" and drops every slot of the site. Found by review before this
            # shipped: a `getForObject(url, responseType)` whose `url` field resolved
            # through the sixth edge lost its ADDRESS because the response-type field beside
            # it held a class constant. One unreadable write is one unreadable answer, which
            # is also what the parameter arm does with a writer it cannot follow.
            literal_kind = ANSWER_KIND_OF.get(str(entry.get("kind")))
            # A write of a name that is a type (`named_type_in`: an import a file binds on a
            # branch, `try: from a import Session as S`) is that type, the answer its read
            # would give.
            named = (
                self._classes.named_type_in(str(entry["symbol"]))
                if entry.get("kind") == "field" and entry.get("symbol") is not None
                else None
            )
            if literal_kind is not None and entry.get("value") is not None:
                reached.append(
                    (here, Answer(kind=LITERAL, value=entry["value"], literal_kind=literal_kind))
                )
            elif named is not None:
                reached.append(
                    (
                        here,
                        Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, class_object=True),
                    )
                )
            # **A list a name holds is read when its exact values are known** (ruled
            # 2026-11-23): the members each write states. An alteration the facts show is a
            # write of its own (`x += [...]`, `x.append(v)`: `[*x, v]`), so `*x` of the name
            # itself adds nothing this loop does not read. A call made ON the list that the
            # facts do not state as a write (`x.remove(v)`, `x.sort()`) leaves its values not
            # known: `escapes`, as a call on any value before its use.
            elif (
                entry.get("kind") == "field"
                and writer is not None
                and entry.get("symbol") != symbol
            ):
                # `urlpatterns = real_patterns`: a name for another name's list. A call made
                # on THIS name changes that list too (`VERBS = BASE`, `VERBS.remove(v)`).
                if self._list_changed(symbol) and _names_a_list(
                    self._index, str(entry["symbol"]), {symbol}
                ):
                    reached.append((here, unresolved(ESCAPES)))
                    continue
                held = taken(
                    on_own(
                        self._walk.entry(entry, writer, (BINDING, symbol, writer), here, frames),
                        writer,
                    ),
                    entry.get(GUARDS),
                    entry,
                    here,
                )
                # Only the members of a list it names are exempt from the path cap: the
                # other name's alternative writes are alternatives here too (OI-517).
                members += sum(1 for path, _ in held if through_element(path, here))
                reached.extend(held)
            elif entry.get("kind") == "merge" and writer is not None and reader.declared_types:
                # The type reader reads a merge written to the binding as it reads one passed
                # on (`_typed_candidates`, ruled 2026-12-02).
                reached.extend(
                    on_own(
                        self._walk.entry(entry, writer, (BINDING, symbol, writer), here, frames),
                        writer,
                    )
                )
            elif writer is not None and (
                entry.get("kind") == "array" or (entry.get("kind") == "map" and reader.entries)
            ):
                # A dict as a list: `S["k"] = v` is a write of its own, `{**S, "k": v}`.
                if self._list_changed(symbol):
                    reached.append((here, unresolved(ESCAPES)))
                    continue
                own = _added(entry, symbol)
                held = on_own(
                    self._walk.entry(own, writer, (BINDING, symbol, writer), here, frames), writer
                )
                # The members of one written list or dict are one value, not alternatives: they do
                # not count against the path cap (ruled 2026-11-23).
                members += len(held)
                reached.extend(held)
            elif (
                entry.get("kind") == "null"
                and reader.declared_types
                and (entry.get(GUARDS) is not None or flipped)
            ):
                # For the type reader a `None` written is `None` on this path, the value a
                # receiver path ends at (ruling R18 (c): a known value, not an open path).
                reached.append((here, Answer(kind=ABSENT, null=True)))
            else:
                reached.append((here, unresolved(NOT_READABLE)))
            reached[mark:] = (
                narrowed(reached[mark:])
                if flipped
                else one_of_two(
                    reached[mark:],
                    writer,
                    entry.get(GUARDS),
                    others(entry.get(GUARDS), entry, undecided),
                    entry,
                )
            )
        for method, index in written:
            if len(reached) - members > terms.PATH_CAP:
                return only(trail, unresolved(NON_ENUMERABLE))
            # A parameter written under a test of its own body is read where the test goes
            # that way: a test decided the other way gives nothing on its path, one not
            # decided is named on it, as a write of a value is (`ran`, `trail_under`).
            under = guarded.get((symbol, method, index))
            parameter = {"kind": "parameter", "value": index}
            for ran, undecided in (
                [(trail, ())]
                if under is None
                else self._decided.ran_kept({GUARDS: under}, method, trail, frames)
            ):
                here = ran if under is None else trail_under(ran, symbol, method, {GUARDS: under})
                # A plain parameter write its method writes again under a test (`self.url =
                # base`, `if debug: self.url = LOCAL`) is read where that test goes the other
                # way (`_replaced`), one of two values where it is not decided.
                flipped = False
                if under is None:
                    replaced, flipped = self._replaced(
                        here, symbol, method, parameter, constants, replacing, frames
                    )
                    if replaced is None:
                        continue
                    here = replaced
                found_here = one_of_two(
                    taken(
                        on_own(
                            self._walk.resolve((PARAMETER, method, index), here, frames), method
                        ),
                        under,
                        parameter,
                        here,
                    ),
                    method,
                    under,
                    others(under, parameter, undecided),
                )
                reached.extend(narrowed(found_here) if flipped else found_here)
        for method, entry in produced:
            # The origin names the write and has no ordinal, so `through`'s `escapes` window
            # is the whole of the writing method after the call: a call made on the stored
            # object anywhere there changes what every later reader of the field sees.
            for ran, undecided in self._decided.ran_kept(entry, method, trail, frames):
                kept, flipped = self._replaced(
                    trail_under(ran, symbol, method, entry),
                    symbol,
                    method,
                    entry,
                    constants,
                    replacing,
                    frames,
                )
                if kept is None:
                    continue  # replaced in both arms of one test: read on no path
                found = on_own(
                    self._walk.entry(entry, method, (BINDING, symbol, method), kept, frames),
                    method,
                )
                reached.extend(
                    narrowed(found)
                    if flipped
                    else one_of_two(found, method, entry.get(GUARDS), undecided, entry)
                )
        if len(reached) - members > terms.PATH_CAP:
            return only(trail, unresolved(NON_ENUMERABLE))
        if not reached and (constants or produced):
            # Every write is under a test decided false: nothing writes the name here.
            return only(trail, unresolved(NO_WRITER))
        if symbol in self._index.writes.replaceable:
            # A star import can replace the name: the mark the decide step reads (`truth_of`).
            reached = [(path, replace(answer, replaceable=True)) for path, answer in reached]
        return self._identity.distinct(reached)

    def _list_changed(self, symbol: str) -> bool:
        """Whether a call the facts do not state as a write changes the list `symbol` holds
        (`_changed_lists`), the read recorded: a binding round can change the answer."""
        self._walk.depends((READ_LISTS, symbol))
        return symbol in self._changed_lists

    def _replaced(
        self,
        trail: Trail,
        symbol: str,
        writer: str | None,
        entry: Mapping[str, Any],
        constants: "tuple[tuple[str | None, Mapping[str, Any]], ...]",
        produced: "tuple[tuple[str, Mapping[str, Any]], ...]",
        frames: "Frames",
    ) -> tuple[Trail | None, bool]:
        """`trail` for a write of `symbol` under no test that its method writes again under
        one (`prefix = ""`, then `if T: prefix = p`; ruled 2026-11-27): the value is read
        where each such test goes the other way, named as a write under a test is
        (`Path.written_under`). None where both arms of one test write the name again, or
        where the write that replaces it runs under tests decided true (ruling R22). With it,
        whether such a write runs under a test not decided on the path: the plain write is
        then one of two values (ruling R17), also where no list of tests can name it (`if X:
        if Y:`).

        The facts give a method's writes no order: the plain write is taken to come first
        (the other order is a write that never has an effect). A write under a test that
        reads the name itself (`x += [...]`) replaces nothing, a test decided false replaces
        nothing (`ran`), and the writes under one outer test replace the plain write only
        where the tests inside it cover both arms of one (`x = a or b`); a write under two
        tests not so covered gives no condition (not "A and B" is no list of tests)."""
        if writer is None or entry.get(GUARDS) is not None:
            return trail, False
        flipped: dict[str, set[bool]] = {}
        found = trail
        opened = False
        # The outer tests and arms some path does not decide (the rest run on every path).
        undecided: set[tuple[str, bool]] = set()
        # The writes of one outer test and arm, with the tests inside it (`a or b` is two
        # writes, each under the outer test and one test of its own): the arm writes the name
        # where those inner tests cover both of theirs (`covers`).
        outer: dict[
            tuple[str, bool], tuple[Mapping[str, Any], list[tuple[tuple[str, bool], ...]]]
        ] = {}
        for by, held in (*constants, *produced):
            guards = held.get(GUARDS)
            # A class attribute is replaced by its class's constructor writing the name on
            # the object (Python's lookup: the object's own name first, ruling R18 (c)).
            constructor = (
                writer is not None
                and by is not None
                and CLASS_BODY in writer
                and method_name(bare_descriptor(by)) == INIT
                and owner_of(bare_descriptor(by)) == owner_of(bare_descriptor(writer))
            )
            if (
                (by != writer and not constructor)
                or guards is None
                or symbol in json.dumps(held, default=str)
            ):
                continue
            tests = guards_of(str(guards))
            first = tests[0]
            # The tests inside the outer one that this path does not decide: one decided true
            # drops out (the arm always runs), one decided false is a write that does not run.
            for _, kept in self._decided.ran_kept(held, by, trail, frames):
                opened = opened or bool(kept)
                if 0 in kept:
                    undecided.add((str(first.get("test")), bool(first["holds"])))
                inner = tuple(
                    (str(g["test"]), bool(g["holds"]))
                    for position, g in enumerate(tests)
                    if position > 0 and position in kept
                )
                outer.setdefault((str(first.get("test")), bool(first["holds"])), (first, []))[
                    1
                ].append(inner)
        for key, (first, inside) in outer.items():
            if not covers(inside):
                continue
            if key not in undecided:
                return None, False  # replaced on every path: the plain write is read on none
            other = {**first, "holds": not first["holds"]}
            flipped.setdefault(str(other.get("test")), set()).add(bool(other["holds"]))
            step = Step(
                (WRITTEN_UNDER, writer, json.dumps([other], sort_keys=True)),
                # Not `A_WRITE`: the name is written either way (`Path.writes_under`).
                f"{symbol}{NOT_AGAIN}",
            )
            if step not in found:
                found = (*found, step)
        if any(len(arms) == 2 for arms in flipped.values()):
            return None, False
        return found, opened


def _added(entry: Mapping[str, Any], symbol: str) -> dict[str, Any]:
    """The list or the dict `entry` without the unpacked `symbol` itself (`[*x, v]` written to
    `x`): what `x` held is read at its other writes."""
    return {
        **entry,
        "elements": [
            e
            for e in entry.get("elements") or []
            if not (
                e.get("keyword") in (UNPACKED_SEQUENCE, UNPACKED_MAPPING)
                and e.get("kind") == "field"
                and e.get("symbol") == symbol
            )
        ],
    }


def _names_a_list(index: ValueIndex, symbol: str, seen: set[str]) -> bool:
    """Whether a write of the binding `symbol` is a list, or a name for one."""
    if symbol in seen:
        return False
    seen.add(symbol)
    return any(
        entry.get("kind") == "array"
        or (
            entry.get("kind") == "field"
            and entry.get("symbol") is not None
            and _names_a_list(index, str(entry["symbol"]), seen)
        )
        for _, entry in index.writes.constants.get(symbol, ())
    )
