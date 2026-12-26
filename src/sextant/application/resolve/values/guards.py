"""Says what the guards of a call or a write make of a value."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from typing import Any

from sextant.application.resolve.base.value_index import (
    ABSENT,
    EXPRESSION,
    GUARDS,
    LITERAL,
    SYMBOL,
    Answer,
    Reached,
    Trail,
)
from sextant.application.resolve.values.paths import through_element
from sextant.application.resolve.values.rows import callable
from sextant.application.resolve.values.terms import WHEN


def covers(rows: "list[tuple[tuple[str, bool], ...]]") -> bool:
    """Whether writes under these tests (each the tests outermost first) run on every path:
    one under none, or the rows under the first test of some pair split by it hold, per arm,
    writes that cover (`_replaced` states the same rule for one method's writes)."""
    if any(not row for row in rows):
        return True
    for test in dict.fromkeys(row[0][0] for row in rows):
        arms = [[row[1:] for row in rows if row[0] == (test, holds)] for holds in (True, False)]
        if all(arm and covers(arm) for arm in arms):
            return True
    return False


@lru_cache(maxsize=4096)
def guards_of(written: str) -> tuple[Mapping[str, Any], ...]:
    """The tests of one record (`call_site.guards`, D00 §5), as the facts write them."""
    return tuple(json.loads(written))


def truth_of(answer: Answer) -> tuple[bool, bool] | None:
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
        return (True, False) if callable(answer) else None
    return bool(answer.value), False


def reads(guard: Mapping[str, Any], value: Mapping[str, Any]) -> bool:
    """Whether the test `guard` reads `value` itself (D00 §5 `guards[].value`), the facts' None
    keys aside."""

    def written(entry: Mapping[str, Any]) -> dict[str, Any]:
        return {key: held for key, held in entry.items() if held is not None and key != GUARDS}

    return isinstance(guard.get("value"), dict) and written(guard["value"]) == written(value)


def tests_on_itself(guards: "Sequence[Mapping[str, Any]]", value: Mapping[str, Any]) -> list[bool]:
    """For each test of `guards`, whether it tests the truth of `value` itself (`a` of `a or b`,
    `a and b`). A type test is not decided on a value: `TypeTests` drops what it rules out."""
    return [guard.get("classes") is None and reads(guard, value) for guard in guards]


def decided_on_itself(
    guards: "Sequence[Mapping[str, Any]]",
    value: Mapping[str, Any],
    path: Trail,
    trail: Trail,
    answer: Answer,
) -> bool | None:
    """Whether the tests among `guards` on `value` itself hold where the walk gave `value`
    the one answer `answer` on `path` (read on from `trail`), by the rule of every decided
    test (`truth_of`, ruling R2): False where one is decided against, True where every one is
    decided for, None where one is not decided. A member of a list is not the list, and an
    empty list a parameter holds can be filled (`Decided.decided` states both)."""
    tests = [guard for guard, on in zip(guards, tests_on_itself(guards, value)) if on]
    truth = (
        None
        if through_element(path, trail)
        or (value.get("kind") == "parameter" and answer.kind == ABSENT and not answer.null)
        else truth_of(answer)
    )
    found: bool | None = True
    for guard in tests:
        when = WHEN.get(str(guard.get("when")))
        if truth is None or when is None:
            found = None
        elif when(*truth) != bool(guard.get("holds")):
            return False
    return found


def taken(
    found: "Sequence[Reached]", guards: str | None, value: Mapping[str, Any], at: Trail
) -> "list[Reached]":
    # A test on the written value itself (`self.url = u or D`, the write of `u`) is
    # decided on the answer the walk gives that value on each path (design 2026-12-03
    # §4c.1, ruling R2): no second walk, so on any path. Decided false, the write
    # gives nothing there.
    if guards is None:
        return list(found)
    tests = guards_of(guards)
    kept: list[Reached] = []
    for path, answer in found:
        decided = decided_on_itself(tests, value, path, at, answer)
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


def others(guards: object, value: Mapping[str, Any], kept: tuple[int, ...]) -> tuple[int, ...]:
    # The tests not decided on a path but those on the written value itself, which
    # `taken` decides (or marks) on each answer.
    if guards is None or not kept:
        return kept
    on = tests_on_itself(guards_of(str(guards)), value)
    return tuple(at for at in kept if not on[at])


def narrowed(found: "Sequence[Reached]") -> "list[Reached]":
    return [
        (path, replace(answer, narrowed=True))
        if answer.kind in (LITERAL, EXPRESSION)
        else (path, answer)
        for path, answer in found
    ]
