"""Says what the guards of a call or a write make of a value."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from typing import Any

from sextant.application.resolve.value_index import (
    _GUARDS,
    ABSENT,
    EXPRESSION,
    LITERAL,
    SYMBOL,
    Answer,
    _Reached,
    _Trail,
)
from sextant.application.resolve.value_walk.paths import _through_element
from sextant.application.resolve.value_walk.rows import _callable
from sextant.application.resolve.value_walk.terms import _WHEN


def _covers(rows: "list[tuple[tuple[str, bool], ...]]") -> bool:
    """Whether writes under these tests (each the tests outermost first) run on every path:
    one under none, or the rows under the first test of some pair split by it hold, per arm,
    writes that cover (`_replaced` states the same rule for one method's writes)."""
    if any(not row for row in rows):
        return True
    for test in dict.fromkeys(row[0][0] for row in rows):
        arms = [[row[1:] for row in rows if row[0] == (test, holds)] for holds in (True, False)]
        if all(arm and _covers(arm) for arm in arms):
            return True
    return False


@lru_cache(maxsize=4096)
def _guards(written: str) -> tuple[Mapping[str, Any], ...]:
    """The tests of one record (`call_site.guards`, D00 §5), as the facts write them."""
    return tuple(json.loads(written))


def _truth(answer: Answer) -> tuple[bool, bool] | None:
    """What a test of the value `answer` sees (ruling R2 of 2026-11-25): whether it is true
    and whether it is `None`, by the language's own truth of a written literal. `None`,
    `False`, `0`, `""` and an empty written list are false; a function or a class is true.
    None for a value that is not one written literal: an expression (a configuration key, an
    environment read), an object built from a class (its class decides its truth), one of
    several, a value not read."""
    if answer.inexact or answer.narrowed or answer.declared or answer.replaceable:
        return None
    if answer.kind == ABSENT:
        return False, answer.null
    if answer.kind != LITERAL:
        return None
    if answer.literal_kind == SYMBOL:
        return (True, False) if _callable(answer) else None
    return bool(answer.value), False


def _on_itself(guards: "Sequence[Mapping[str, Any]]", value: Mapping[str, Any]) -> list[bool]:
    """For each test of `guards`, whether it tests `value` itself (`a` of `a or b`, `a and
    b`: D00 §5 `guards[].value`), the facts' None keys aside."""

    def written(entry: Mapping[str, Any]) -> dict[str, Any]:
        return {key: held for key, held in entry.items() if held is not None and key != _GUARDS}

    return [
        isinstance(guard.get("value"), dict) and written(guard["value"]) == written(value)
        for guard in guards
    ]


def _decided_on_itself(
    guards: "Sequence[Mapping[str, Any]]",
    value: Mapping[str, Any],
    path: _Trail,
    trail: _Trail,
    answer: Answer,
) -> bool | None:
    """Whether the tests among `guards` on `value` itself hold where the walk gave `value`
    the one answer `answer` on `path` (read on from `trail`), by the rule of every decided
    test (`_truth`, ruling R2): False where one is decided against, True where every one is
    decided for, None where one is not decided. A member of a list is not the list, and an
    empty list a parameter holds can be filled (`_Walk._decided` states both)."""
    tests = [guard for guard, on in zip(guards, _on_itself(guards, value)) if on]
    truth = (
        None
        if _through_element(path, trail)
        or (value.get("kind") == "parameter" and answer.kind == ABSENT and not answer.null)
        else _truth(answer)
    )
    found: bool | None = True
    for guard in tests:
        when = _WHEN.get(str(guard.get("when")))
        if truth is None or when is None:
            found = None
        elif when(*truth) != bool(guard.get("holds")):
            return False
    return found


def _taken(
    found: "Sequence[_Reached]", guards: str | None, value: Mapping[str, Any], at: _Trail
) -> "list[_Reached]":
    # A test on the written value itself (`self.url = u or D`, the write of `u`) is
    # decided on the answer the walk gives that value on each path (design 2026-12-03
    # §4c.1, ruling R2): no second walk, so on any path. Decided false, the write
    # gives nothing there.
    if guards is None:
        return list(found)
    tests = _guards(guards)
    kept: list[_Reached] = []
    for path, answer in found:
        decided = _decided_on_itself(tests, value, path, at, answer)
        if decided is None:
            # Not decided: one of several values (ruling R17).
            kept.append(
                (
                    path,
                    replace(answer, narrowed=True)
                    if answer.kind in (LITERAL, EXPRESSION)
                    else answer,
                )
            )
        elif decided:
            kept.append((path, answer))
    return kept


def _others(guards: object, value: Mapping[str, Any], kept: tuple[int, ...]) -> tuple[int, ...]:
    # The tests not decided on a path but those on the written value itself, which
    # `_taken` decides (or marks) on each answer.
    if guards is None or not kept:
        return kept
    on = _on_itself(_guards(str(guards)), value)
    return tuple(at for at in kept if not on[at])


def _narrowed(found: "Sequence[_Reached]") -> "list[_Reached]":
    return [
        (path, replace(answer, narrowed=True))
        if answer.kind in (LITERAL, EXPRESSION)
        else (path, answer)
        for path, answer in found
    ]
