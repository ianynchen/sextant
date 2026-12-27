"""Says which classes a value can be of under the `isinstance` tests it is read under."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.value_index import (
    ABSENT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Trail,
)
from sextant.application.resolve.base.written_types import bound_owner
from sextant.application.resolve.values.guards import guards_of, reads
from sextant.application.resolve.values.walking import Walking

_NONE = "builtins/None#"


class TypeTests:
    """Keeps the objects a type test (D00 §5 `guards[].classes`) says a value can be.

    One per walk: it reads the walk's reader. Only the type reader asks which class an object is
    of; every other reader keeps the test as one not decided."""

    def __init__(self, walk: Walking) -> None:
        self._on = walk.reader.declared_types
        self._overloads = walk.index.code.fold(Overloads)
        self._dispatch = walk.index.dispatch

    def on_argument(
        self, found: tuple[Reached, ...], guards: object, value: Mapping[str, Any]
    ) -> tuple[Reached, ...]:
        """`found`, what `value` (an entry of the argument grammar) can be, as the tests among
        `guards` on that same value leave it. A field may have been written again since the test,
        so a test of one says nothing here."""
        if not self._on or not guards or value.get("kind") == "field":
            return found
        return self._left(found, [one for one in _typed(guards) if reads(one, value)])

    def on_receiver(
        self, found: tuple[Reached, ...], site: Mapping[str, Any]
    ) -> tuple[Reached, ...]:
        """`found`, what the receiver of `site` can be, as the site's own tests leave it: a
        receiver is written as a parameter or as a result id (D00 §5), or as a field, for
        which a test says nothing (`on_argument`)."""
        if not self._on or not site.get("guards") or site.get("receiver_field") is not None:
            return found
        parameter, result = site.get("receiver_parameter"), site.get("receiver")

        def is_receiver(value: Mapping[str, Any]) -> bool:
            if parameter is not None:
                return value.get("kind") == "parameter" and value.get("value") == parameter
            return result is not None and value.get("source") == result

        return self._left(
            found, [one for one in _typed(site["guards"]) if is_receiver(one.get("value") or {})]
        )

    def with_subclassed(
        self, several: Mapping[str, Any], ruled_out: Sequence[str] | None
    ) -> Mapping[str, Any]:
        """`several`, the values a receiver is one of, with each class an exact-type test
        (`type(x) is C`) ruled out that has a subclass: an object of that subclass fails the test
        (D00 §5 `narrowed_exact`, U7)."""
        below = {} if self._dispatch is None else self._dispatch.subtypes
        back = [{"kind": "instance", "symbol": one} for one in ruled_out or () if below.get(one)]
        return {**several, "candidates": [*several["candidates"], *back]} if back else several

    def _left(
        self, found: tuple[Reached, ...], tests: Sequence[Mapping[str, Any]]
    ) -> tuple[Reached, ...]:
        for test in tests:
            found = (
                self._of_one(found, test["classes"])
                if bool(test.get("holds")) == (test.get("when") == "one_of")
                else tuple(one for one in found if True not in self._is_a(one[1], test["classes"]))
            )
        return found

    def _is_a(self, answer: Answer, classes: Sequence[str]) -> list[bool | None]:
        """Whether an object `answer` names is one of each of `classes`; empty where `answer`
        names no object's class."""
        held = _NONE if answer.kind == ABSENT and answer.null else bound_owner(answer)
        if held is None or answer.class_object:
            return []
        return [self._overloads.is_a(held, str(one)) for one in classes]

    def _of_one(self, found: tuple[Reached, ...], classes: Sequence[str]) -> tuple[Reached, ...]:
        """`found` in the arm where the value is an object of one of `classes`: each object
        known to be of one, and else `classes` themselves, the type the test writes,
        for a value whose class is not read, or is written as
        a wider one. An object made of a class that is none of them is not the value here."""
        kept: list[Reached] = []
        open_: list[Trail] = []
        for path, answer in found:
            of_one = self._is_a(answer, classes)
            if True in of_one or (not of_one and answer.kind != UNRESOLVED):
                kept.append((path, answer))
            elif not of_one or answer.declared or None in of_one:
                open_.append(path)
        if not kept and not open_:
            open_ = [path for path, _ in found]
        for path in open_:
            kept.extend((path, _written(one)) for one in classes)
        return tuple(dict.fromkeys(kept))


def _written(named: str) -> Answer:
    return Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, declared=True)


def _typed(guards: object) -> list[Mapping[str, Any]]:
    held = guards_of(guards) if isinstance(guards, str) else guards
    assert isinstance(held, Sequence)
    return [one for one in held if one.get("classes")]
