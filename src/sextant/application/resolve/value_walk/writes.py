"""Reads the writes of one binding."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sextant.application.resolve.value_index import (
    _GUARDS,
    _INIT,
    _UNPACKED_SEQUENCE,
    ABSENT,
    LITERAL,
    SYMBOL,
    Answer,
    ValueIndex,
    _Reached,
    _Step,
    _Trail,
)
from sextant.application.resolve.value_walk import terms
from sextant.application.resolve.value_walk.class_reads import _built_as, _named_type, _writes_on
from sextant.application.resolve.value_walk.guards import (
    _covers,
    _guards,
    _narrowed,
    _others,
    _taken,
)
from sextant.application.resolve.value_walk.paths import (
    _only,
    _through_element,
    _under,
    _unresolved,
)
from sextant.application.resolve.value_walk.terms import (
    _BINDING,
    _LITERAL_KINDS,
    _NOT_AGAIN,
    _PARAMETER,
    _WRITTEN_UNDER,
    CLASS_BODY,
    ESCAPES,
    EXTERNAL,
    NO_WRITER,
    NON_ENUMERABLE,
    NOT_READABLE,
    _Frames,
)
from sextant.domain.symbols import bare_descriptor, method_name, owner_of

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


class BindingWrites:
    """Reads the writes of one binding.

    One per walk: it reaches every other position through the `_Walk` it holds."""

    def __init__(self, walk: "_Walk") -> None:
        self._walk = walk
        self._index = walk._index

    def _binding_writes(
        self,
        written: "tuple[tuple[str, int], ...]",
        constants: "tuple[tuple[str | None, Mapping[str, Any]], ...]",
        produced: "tuple[tuple[str, Mapping[str, Any]], ...]",
        symbol: str,
        trail: _Trail,
        frames: "_Frames",
        own_classes: frozenset[str] | None = None,
    ) -> tuple[_Reached, ...]:
        """The answers `_binding`'s writes give: each constant as its literal, each parameter
        write through the writer's callers, each call-result write in the writer's frame. With
        `own_classes` (`_own_writes`), every write whose value crosses out of the writer (a
        parameter, or a value built from one: a template, a concat, a list) keeps only the
        paths whose object can be of one of those classes (`_built_as`)."""
        reached: list[_Reached] = []
        members = 0

        def on_own(found: "Sequence[_Reached]", writer: str) -> "list[_Reached]":
            classes = None if own_classes is None else _writes_on(self._index, writer, own_classes)
            if classes is None:
                return list(found)
            own_paths = [one for one in found if _built_as(self._index, one[0], writer, classes)]
            # Every call the walk read builds another object: this one was built by a call it
            # did not read (a class held in a value and called), so the value is from outside
            # (OI-222's answer), never nothing.
            return own_paths if own_paths or not found else [(trail, _unresolved(EXTERNAL))]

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
                    *((by, held.get(_GUARDS)) for by, held in (*constants, *produced)),
                    *(
                        (method, self._index.writers_under.get((symbol, method, index)))
                        for method, index in written
                    ),
                ]
                arms = {
                    (by, str(guard.get("test")), bool(guard.get("holds")))
                    for by, guards in under
                    if guards is not None
                    for guard in _guards(str(guards))
                }
                plain = {
                    by
                    for by, held in (*constants, *produced)
                    if by is not None
                    and held.get(_GUARDS) is None
                    and symbol not in json.dumps(held, default=str)
                } | {
                    method
                    for method, index in written
                    if self._index.writers_under.get((symbol, method, index)) is None
                }
                sets.append((arms, plain))
            return sets[0]

        def replaces(by: str | None) -> bool:
            return by is not None and any(
                each == by
                or (
                    CLASS_BODY in each
                    and method_name(bare_descriptor(by)) == _INIT
                    and owner_of(bare_descriptor(by)) == owner_of(bare_descriptor(each))
                )
                for each in written_sets()[1]
            )

        # The writes that can replace a plain write of the name (`_replaced`): the writes of
        # a value or a call, and each parameter write under a test of its own body.
        replacing = (
            *produced,
            *(
                (method, {"kind": "parameter", "value": index, _GUARDS: under})
                for method, index in written
                if (under := self._index.writers_under.get((symbol, method, index))) is not None
            ),
        )

        def one_of_two(
            found: "Sequence[_Reached]",
            by: str | None,
            guards: object,
            kept: tuple[int, ...],
            value: Mapping[str, Any] | None = None,
        ) -> "list[_Reached]":
            if guards is None or not kept:
                return list(found)
            tests = _guards(str(guards))
            arms = written_sets()[0]
            if any(
                (by, str(tests[at].get("test")), not bool(tests[at].get("holds"))) in arms
                for at in kept
            ) or (replaces(by) and (value is None or symbol not in json.dumps(value, default=str))):
                return _narrowed(found)
            return list(found)

        for writer, entry, ran, undecided in (
            (by, held, ran, undecided)
            for by, held in constants
            # A write under a test decided false on a path gives nothing on it (`_ran`).
            for ran, undecided in self._walk.decided._ran_kept(held, by, trail, frames)
        ):
            mark = len(reached)
            # The write under its tests, where it runs under any (`_under`).
            here = _under(ran, symbol, writer, entry)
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
            literal_kind = _LITERAL_KINDS.get(str(entry.get("kind")))
            # A write of a name that is a type (`_named_type`: an import a file binds on a
            # branch, `try: from a import Session as S`) is that type, the answer its read
            # would give.
            named = (
                _named_type(self._index, str(entry["symbol"]))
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
                if symbol in self._index.changed_lists and _names_a_list(
                    self._index, str(entry["symbol"]), {symbol}
                ):
                    reached.append((here, _unresolved(ESCAPES)))
                    continue
                held = _taken(
                    on_own(
                        self._walk._entry(entry, writer, (_BINDING, symbol, writer), here, frames),
                        writer,
                    ),
                    entry.get(_GUARDS),
                    entry,
                    here,
                )
                # Only the members of a list it names are exempt from the path cap: the
                # other name's alternative writes are alternatives here too (OI-517).
                members += sum(1 for path, _ in held if _through_element(path, here))
                reached.extend(held)
            elif entry.get("kind") == "merge" and writer is not None and self._walk._declared_types:
                # The type reader reads a merge written to the binding as it reads one passed
                # on (`_typed_candidates`, ruled 2026-12-02).
                reached.extend(
                    on_own(
                        self._walk._entry(entry, writer, (_BINDING, symbol, writer), here, frames),
                        writer,
                    )
                )
            elif entry.get("kind") == "array" and writer is not None:
                if symbol in self._index.changed_lists:
                    reached.append((here, _unresolved(ESCAPES)))
                    continue
                own = {
                    **entry,
                    "elements": [
                        e
                        for e in entry.get("elements") or []
                        if not (
                            e.get("keyword") == _UNPACKED_SEQUENCE
                            and e.get("kind") == "field"
                            and e.get("symbol") == symbol
                        )
                    ],
                }
                held = on_own(
                    self._walk._entry(own, writer, (_BINDING, symbol, writer), here, frames), writer
                )
                # The members of one written list are one value, not alternatives: they do
                # not count against the path cap (ruled 2026-11-23).
                members += len(held)
                reached.extend(held)
            elif (
                entry.get("kind") == "null"
                and self._walk._declared_types
                and (entry.get(_GUARDS) is not None or flipped)
            ):
                # For the type reader a `None` written is `None` on this path, the value a
                # receiver path ends at (ruling R18 (c): a known value, not an open path).
                reached.append((here, Answer(kind=ABSENT, null=True)))
            else:
                reached.append((here, _unresolved(NOT_READABLE)))
            reached[mark:] = (
                _narrowed(reached[mark:])
                if flipped
                else one_of_two(
                    reached[mark:],
                    writer,
                    entry.get(_GUARDS),
                    _others(entry.get(_GUARDS), entry, undecided),
                    entry,
                )
            )
        for method, index in written:
            if len(reached) - members > terms.PATH_CAP:
                return _only(trail, _unresolved(NON_ENUMERABLE))
            # A parameter written under a test of its own body is read where the test goes
            # that way: a test decided the other way gives nothing on its path, one not
            # decided is named on it, as a write of a value is (`_ran`, `_under`).
            under = self._index.writers_under.get((symbol, method, index))
            parameter = {"kind": "parameter", "value": index}
            for ran, undecided in (
                [(trail, ())]
                if under is None
                else self._walk.decided._ran_kept({_GUARDS: under}, method, trail, frames)
            ):
                here = ran if under is None else _under(ran, symbol, method, {_GUARDS: under})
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
                    _taken(
                        on_own(
                            self._walk._resolve((_PARAMETER, method, index), here, frames), method
                        ),
                        under,
                        parameter,
                        here,
                    ),
                    method,
                    under,
                    _others(under, parameter, undecided),
                )
                reached.extend(_narrowed(found_here) if flipped else found_here)
        for method, entry in produced:
            # The origin names the write and has no ordinal, so `_through`'s `escapes` window
            # is the whole of the writing method after the call: a call made on the stored
            # object anywhere there changes what every later reader of the field sees.
            for ran, undecided in self._walk.decided._ran_kept(entry, method, trail, frames):
                kept, flipped = self._replaced(
                    _under(ran, symbol, method, entry),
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
                    self._walk._entry(entry, method, (_BINDING, symbol, method), kept, frames),
                    method,
                )
                reached.extend(
                    _narrowed(found)
                    if flipped
                    else one_of_two(found, method, entry.get(_GUARDS), undecided, entry)
                )
        if len(reached) - members > terms.PATH_CAP:
            return _only(trail, _unresolved(NON_ENUMERABLE))
        if not reached and (constants or produced):
            # Every write is under a test decided false: nothing writes the name here.
            return _only(trail, _unresolved(NO_WRITER))
        if symbol in self._index.replaceable:
            # A star import can replace the name: the mark the decide step reads (`_truth`).
            reached = [(path, replace(answer, replaceable=True)) for path, answer in reached]
        return self._walk.identity._distinct(reached)

    def _replaced(
        self,
        trail: _Trail,
        symbol: str,
        writer: str | None,
        entry: Mapping[str, Any],
        constants: "tuple[tuple[str | None, Mapping[str, Any]], ...]",
        produced: "tuple[tuple[str, Mapping[str, Any]], ...]",
        frames: "_Frames",
    ) -> tuple[_Trail | None, bool]:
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
        nothing (`_ran`), and the writes under one outer test replace the plain write only
        where the tests inside it cover both arms of one (`x = a or b`); a write under two
        tests not so covered gives no condition (not "A and B" is no list of tests)."""
        if writer is None or entry.get(_GUARDS) is not None:
            return trail, False
        flipped: dict[str, set[bool]] = {}
        found = trail
        opened = False
        # The outer tests and arms some path does not decide (the rest run on every path).
        undecided: set[tuple[str, bool]] = set()
        # The writes of one outer test and arm, with the tests inside it (`a or b` is two
        # writes, each under the outer test and one test of its own): the arm writes the name
        # where those inner tests cover both of theirs (`_covers`).
        outer: dict[
            tuple[str, bool], tuple[Mapping[str, Any], list[tuple[tuple[str, bool], ...]]]
        ] = {}
        for by, held in (*constants, *produced):
            guards = held.get(_GUARDS)
            # A class attribute is replaced by its class's constructor writing the name on
            # the object (Python's lookup: the object's own name first, ruling R18 (c)).
            constructor = (
                writer is not None
                and by is not None
                and CLASS_BODY in writer
                and method_name(bare_descriptor(by)) == _INIT
                and owner_of(bare_descriptor(by)) == owner_of(bare_descriptor(writer))
            )
            if (
                (by != writer and not constructor)
                or guards is None
                or symbol in json.dumps(held, default=str)
            ):
                continue
            tests = _guards(str(guards))
            first = tests[0]
            # The tests inside the outer one that this path does not decide: one decided true
            # drops out (the arm always runs), one decided false is a write that does not run.
            for _, kept in self._walk.decided._ran_kept(held, by, trail, frames):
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
            if not _covers(inside):
                continue
            if key not in undecided:
                return None, False  # replaced on every path: the plain write is read on none
            other = {**first, "holds": not first["holds"]}
            flipped.setdefault(str(other.get("test")), set()).add(bool(other["holds"]))
            step = _Step(
                (_WRITTEN_UNDER, writer, json.dumps([other], sort_keys=True)),
                # Not `_A_WRITE`: the name is written either way (`Path.writes_under`).
                f"{symbol}{_NOT_AGAIN}",
            )
            if step not in found:
                found = (*found, step)
        if any(len(arms) == 2 for arms in flipped.values()):
            return None, False
        return found, opened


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
        for _, entry in index.constants.get(symbol, ())
    )
