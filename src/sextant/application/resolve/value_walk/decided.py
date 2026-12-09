"""Decides whether a test or a run order holds on a path."""

import json
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from sextant.application.resolve.value_index import _GUARDS, ABSENT, UNFILLED, Answer, _Step, _Trail
from sextant.application.resolve.value_walk.guards import _guards, _truth
from sextant.application.resolve.value_walk.paths import _combine
from sextant.application.resolve.value_walk.terms import (
    _CALLER_OF,
    _ELEMENT_OF,
    _FILLED_BY,
    _LITERAL_KINDS,
    _PARAMETER,
    _RETURN_OF,
    _TEST_OF,
    _WHEN,
    _WRITTEN_UNDER,
    READ_CALLERS,
    _Frames,
)

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


class Decided:
    """Decides whether a test or a run order holds on a path.

    One per walk: it reaches every other position through the `_Walk` it holds."""

    def __init__(self, walk: "_Walk") -> None:
        self._walk = walk
        self._index = walk._index

    def _tested(
        self, guards: str, method: str, trail: _Trail, frames: "_Frames"
    ) -> list[tuple[_Trail, tuple[int, ...]]]:
        """The paths on which what runs under `guards` in `method` runs (ruling R2 of
        2026-11-25, `Tests.ran`): `trail`, and where a guard is decided per caller of
        `method`, `trail` through each caller. A path a guard is decided against is left out.
        With each, the positions of the guards not decided on it."""
        written = _guards(guards)
        paths: list[tuple[_Trail, tuple[int, ...]]] = [(trail, ())]
        for position, guard in enumerate(written):
            value, when = guard.get("value"), _WHEN.get(str(guard.get("when")))
            if not isinstance(value, dict) or when is None:
                paths = [(path, (*kept, position)) for path, kept in paths]
                continue
            onward: list[tuple[_Trail, tuple[int, ...]]] = []
            for path, kept in paths:
                for through, true in self._decided(value, when, method, path, frames):
                    if true is None:
                        onward.append((through, (*kept, position)))
                    elif true == bool(guard.get("holds")):
                        onward.append((through, kept))
            paths = onward
        return paths

    def _decided(
        self,
        value: Mapping[str, Any],
        when: Callable[[bool, bool], bool],
        method: str,
        trail: _Trail,
        frames: "_Frames",
    ) -> list[tuple[_Trail, bool | None]]:
        """Whether a test of `method` that reads `value` is true, per path (rule 1): decided
        where the walk gives the value exactly ONE written literal on the path (`_truth`),
        and never where anything a deployment sets is in its chain. Callers of `method` are
        paths of their own, each decided by its own value; every other choice (a branch, two
        writes, two returns) is several values on one path, which decides nothing. A value
        read as a member of a list, or through a write under a test, decides nothing."""
        # A parameter is read as the method was entered with it: the window of calls made on
        # it in this body has no end at the test (the facts give a test no place), and what
        # it would refuse is a change to the value, which a function, `None` and a written
        # text or number do not have. An empty list can be filled, so there it decides nothing.
        entered = value.get("kind") == "parameter" and value.get("value") is not None
        # The value is read on the calls of `trail` alone. A choice `trail` made among the
        # values of a name (an element of one write of a list, a write under a test) is a
        # choice of what the row reads, not of what the test sees: joined to it, the other
        # writes of the tested name are refused and one of several values is counted as ONE
        # (`api = []`, `api.append(v)`, `if api: ... include(api)` was decided false).
        calls = tuple(
            step for step in trail if step.context[0] in (_CALLER_OF, _RETURN_OF, _FILLED_BY)
        )
        reached = (
            self._walk._resolve((_PARAMETER, method, int(str(value["value"]))), calls, frames)
            if entered
            else self._walk._entry(value, method, (_TEST_OF, method), calls, frames)
        )
        by_caller: dict[_Trail, list[tuple[_Trail, Answer]]] = {}
        for path, answer in reached:
            crossed = tuple(step for step in path if step not in calls)
            callers = tuple(step for step in crossed if step.context[0] == _CALLER_OF)
            by_caller.setdefault(callers, []).append((crossed, answer))
        found: list[tuple[_Trail, bool | None]] = []
        for callers, answers in by_caller.items():
            through = _combine(trail, callers)
            if through is None:
                continue
            truth = None
            if len(answers) == 1 and not any(
                step.context[0] in (_ELEMENT_OF, _WRITTEN_UNDER) for step in answers[0][0]
            ):
                answer = answers[0][1]
                truth = (
                    None
                    if entered and answer.kind == ABSENT and not answer.null
                    else _truth(answer)
                )
            found.append((through, None if truth is None else when(*truth)))
        if all(true is None for _, true in found):
            return [(trail, None)]
        return found

    def _may_decide(self, guards: str, method: str) -> bool:
        """Whether a test of `guards` reads a value that something writes as a literal one
        step away: a parameter one caller passes a written value for (or leaves to a written
        default), a name one write gives a written value. Read off the index, no walk: the
        cost bound of a write's tests (`_ran`). A value that reaches its literal through two
        steps is not decided for a write (OI-563)."""

        def written(entry: Mapping[str, Any] | None) -> bool:
            kind = None if entry is None else str(entry.get("kind"))
            return kind in _LITERAL_KINDS or kind in ("null", "lambda", "class")

        for guard in _guards(guards):
            value = guard.get("value")
            if not isinstance(value, dict):
                continue
            if written(value):
                return True
            if value.get("kind") == "field" and value.get("symbol") is not None:
                writes = self._index.constants.get(str(value["symbol"]), ())
                if any(written(entry) for _, entry in writes):
                    return True
            if value.get("kind") == "parameter" and value.get("value") is not None:
                index = int(str(value["value"]))
                self._walk._depends((READ_CALLERS, method))
                held = self._index.parameter_values.get((method, index))
                for caller, ordinal, slot in self._index.callers.get((method, index), ()):
                    site = self._index.sites.get((caller, ordinal))
                    arguments = [] if site is None else site["arguments"] or []
                    passed = (
                        (None if held is None else held.default)
                        if slot == UNFILLED
                        else arguments[slot]
                        if 0 <= slot < len(arguments)
                        else None
                    )
                    if written(passed):
                        return True
        return False

    def _ran(
        self,
        entry: Mapping[str, Any],
        method: str | None,
        trail: _Trail,
        frames: "_Frames",
        returned: bool = False,
    ) -> list[_Trail]:
        """The paths on which the write or the return `entry` of `method` runs (`_tested`):
        `trail` alone where it is under no test."""
        guards = entry.get(_GUARDS)
        if guards is None or method is None:
            return [trail]
        if not returned:
            return [path for path, _ in self._ran_kept(entry, method, trail, frames)]
        ran = self._tested(str(guards), method, trail, frames)
        # A value read through a `return` under tests not decided is read only where they
        # hold: the path names the return's method and those tests, as a write under a test
        # is named (`Path.written_under`), for the reader to give its row the condition.
        written = _guards(str(guards))
        found: list[_Trail] = []
        for path, kept in ran:
            still = (
                str(guards)
                if len(kept) == len(written)
                else json.dumps([written[position] for position in kept], sort_keys=True)
            )
            step = _Step((_WRITTEN_UNDER, method, still), f"{method} returned under a test")
            found.append(path if not kept or step in path else (*path, step))
        return found

    def _ran_kept(
        self, entry: Mapping[str, Any], method: str | None, trail: _Trail, frames: "_Frames"
    ) -> list[tuple[_Trail, tuple[int, ...]]]:
        """`_ran` of a write, each path with the positions of the write's tests not decided on
        it (`_tested`): every position where nothing is decided."""
        guards = entry.get(_GUARDS)
        if guards is None or method is None:
            return [(trail, ())]
        every = tuple(range(len(_guards(str(guards)))))
        # Cost (GUIDELINES §8.7, measured on weblate: resolve 21 s to 35 s without this): a
        # WRITE is decided only where its name is read on the shared upward path (the empty
        # path, `_joined_upward`: a module name, a static field). A field read on an object
        # is read per path, and its test would be joined onto each: there the test stays not
        # decided, as before (OI-563). The test of a write is read in no frame unless the
        # walk descended into the writing method itself: a name is read under many frame
        # stacks, and the callers' paths are worked out once (`_suffixes`) and joined to the
        # reader's by the coherence rule.
        if trail:
            return [(trail, every)]
        if self._walk.objects._frame_in(frames, method) is None:
            if not self._may_decide(str(guards), method):
                return [(trail, every)]
            frames = ()
        return self._tested(str(guards), method, trail, frames)
