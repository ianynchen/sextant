"""Reads the writes of one binding."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.argument_slots import (
    UNPACKED_MAPPING,
    UNPACKED_SEQUENCE,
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
from sextant.application.resolve.values.asker_frames import frame_of
from sextant.application.resolve.values.changes import (
    changed_inside,
    changed_lists,
    lists_compared,
)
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
    RUNS_ON,
    WRITTEN_UNDER,
    Frames,
    Position,
)
from sextant.application.resolve.values.type_tests import TypeTests
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import bare_descriptor, method_name, owner_of

# What the type reader reads in the frame of the method that writes it.
_HELD = ("merge", "class")


class BindingWrites:
    """Reads the writes of one binding.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Decided` and `CallIdentity`."""

    def __init__(
        self, walk: Walking, decided: Decided, identity: CallIdentity, type_tests: TypeTests
    ) -> None:
        self._walk = walk
        self._decided = decided
        self._identity = identity
        self._type_tests = type_tests
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._changed_lists = walk.index.fold(changed_lists, compared=lists_compared)
        if walk.reader.entries:
            inside = walk.index.fold(changed_inside, compared=lists_compared)
            self._changed_lists |= inside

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
            classes = self._classes.runs_on(writer, own_classes, symbol)
            if classes is None:
                return list(found)
            own_paths = [one for one in found if self._classes.built_as(one[0], writer, classes)]
            # Every call the walk read builds another object: this one was built by a call it
            # did not read (a class held in a value and called), so the value is from outside
            # (OI-222's answer), never nothing.
            return own_paths if own_paths or not found else [(trail, unresolved(EXTERNAL))]

        def held_by(entry: Mapping[str, Any], writer: str, here: Trail) -> "list[Reached]":
            """What the write `entry` gives, `writer` run on an object of `own_classes`."""
            origin = (BINDING, symbol, writer)
            classes = self._classes.runs_on(writer, own_classes, symbol)
            if classes is None:
                return on_own(self._walk.entry(entry, writer, origin, here, frames), writer)
            step = Step((RUNS_ON, writer, frame_of(frames, writer), classes), RUNS_ON)
            found = self._walk.entry(entry, writer, origin, (*here, step), frames)
            return on_own(
                [(tuple(one for one in path if one != step), answer) for path, answer in found],
                writer,
            )

        def handed(writer: str, index: int) -> Position:
            """Parameter `index` of `writer`, run on an object of `own_classes`."""
            classes = self._classes.runs_on(writer, own_classes, symbol)
            position = (PARAMETER, writer, index)
            return position if classes is None else (*position, classes)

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

        # The writes that can replace a plain write of the name (`_replaced`): each write under
        # a test of its own body. Chosen once: one attribute has 888 writes, 18 under a test.
        replacing = (
            *(one for one in (*constants, *produced) if one[1].get(GUARDS) is not None),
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
            if len(reached) - members > terms.PATH_CAP:
                return only(trail, unresolved(NON_ENUMERABLE))
            mark = len(reached)
            # The write under its tests, where it runs under any (`trail_under`).
            here = trail_under(ran, symbol, writer, entry)
            replaced, flipped = self._replaced(here, symbol, writer, entry, replacing, frames)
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
            if (
                reader.entries
                and entry.get("kind") in ("map", "field")
                and _written_anew(constants, symbol) > 1
            ):
                # The facts give the writes no order, and the keys of two dicts do not tell
                # that one replaced the other, as two values of one name do.
                reached.append((here, unresolved(NOT_READABLE)))
            elif literal_kind is not None and entry.get("value") is not None:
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
                    held_by(entry, writer, here),
                    entry.get(GUARDS),
                    entry,
                    here,
                )
                # Only the members of a list it names are exempt from the path cap: the
                # other name's alternative writes are alternatives here too (OI-517).
                members += sum(1 for path, _ in held if through_element(path, here))
                reached.extend(held)
            elif entry.get("kind") in _HELD and writer is not None and reader.declared_types:
                # The type reader reads a merge written to the binding, and a class
                # (`form_class = OrderForm`), as it reads one passed on (`_typed_candidates`,
                # ruled 2026-12-02).
                reached.extend(held_by(entry, writer, here))
            elif writer is not None and (
                entry.get("kind") == "array" or (entry.get("kind") == "map" and reader.entries)
            ):
                # A dict as a list: `S["k"] = v` is a write of its own, `{**S, "k": v}`.
                if self._list_changed(symbol):
                    reached.append((here, unresolved(ESCAPES)))
                    continue
                own = _added(entry, symbol)
                held = held_by(own, writer, here)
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
                        here, symbol, method, parameter, replacing, frames
                    )
                    if replaced is None:
                        continue
                    here = replaced
                read = self._walk.resolve(handed(method, index), here, frames)
                found_here = one_of_two(
                    taken(
                        on_own(self._type_tests.on_argument(read, under, parameter), method),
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
            if len(reached) - members > terms.PATH_CAP:
                return only(trail, unresolved(NON_ENUMERABLE))
            # The origin names the write and has no ordinal, so `through`'s `escapes` window
            # is the whole of the writing method after the call: a call made on the stored
            # object anywhere there changes what every later reader of the field sees.
            for ran, undecided in self._decided.ran_kept(entry, method, trail, frames):
                kept, flipped = self._replaced(
                    trail_under(ran, symbol, method, entry),
                    symbol,
                    method,
                    entry,
                    replacing,
                    frames,
                )
                if kept is None:
                    continue  # replaced in both arms of one test: read on no path
                found = held_by(entry, method, kept)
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
        (`changes.py`), the read recorded: a binding round can change the answer."""
        self._walk.depends((READ_LISTS, symbol))
        return symbol in self._changed_lists

    def _replaced(
        self,
        trail: Trail,
        symbol: str,
        writer: str | None,
        entry: Mapping[str, Any],
        replacing: "tuple[tuple[str | None, Mapping[str, Any]], ...]",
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
            tuple[str, bool],
            tuple[str | None, Mapping[str, Any], list[tuple[tuple[str, bool], ...]]],
        ] = {}
        for by, held in replacing:
            # A class attribute is replaced by its class's constructor writing the name on
            # the object (Python's lookup: the object's own name first, ruling R18 (c)).
            constructor = (
                writer is not None
                and by is not None
                and CLASS_BODY in writer
                and method_name(bare_descriptor(by)) == INIT
                and owner_of(bare_descriptor(by)) == owner_of(bare_descriptor(writer))
            )
            if (by != writer and not constructor) or symbol in json.dumps(held, default=str):
                continue
            tests = guards_of(str(held[GUARDS]))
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
                key = (str(first.get("test")), bool(first["holds"]))
                outer.setdefault(key, (by, first, []))[2].append(inner)
        for key, (by, first, inside) in outer.items():
            if not covers(inside):
                continue
            other = {**first, "holds": not first["holds"]}
            if key not in undecided:
                other_way = self._decided.ran_kept({GUARDS: json.dumps([other])}, by, trail, frames)
                # A caller of the method makes the test go the other way (`Reg()` beside
                # `Reg(Low)`, `if kind: self.kind = kind`): the plain write is read there, a class
                # attribute only where the object made is of a class that finds it (`finding`).
                if by == writer or by is None:
                    read_there = bool(other_way)
                else:
                    finding = self._classes.finding(symbol)
                    read_there = any(
                        self._classes.built_as(path, by, finding) for path, _ in other_way
                    )
                if read_there:
                    opened = True
                    continue
                return None, False  # replaced on every path: the plain write is read on none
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
        "elements": [e for e in entry.get("elements") or [] if not _unpacks(e, symbol)],
    }


def _unpacks(element: Mapping[str, Any], symbol: str) -> bool:
    return (
        element.get("keyword") in (UNPACKED_SEQUENCE, UNPACKED_MAPPING)
        and element.get("kind") == "field"
        and element.get("symbol") == symbol
    )


def _written_anew(writes: Sequence[tuple[str | None, Mapping[str, Any]]], symbol: str) -> int:
    """How many of the writes of `symbol` give it a new value under no test, and do not add to
    the one it holds."""
    return sum(
        entry.get(GUARDS) is None
        and entry.get("kind") != "null"
        and not any(_unpacks(e, symbol) for e in entry.get("elements") or [])
        for _, entry in writes
    )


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
