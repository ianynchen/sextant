"""How the values of several paths meet (D00 §5 `merge`): a value under the tests that chose it
(`expressions.py`), the arms a write (`stores.py`, `declarations.py`) or a return
(`function_bodies.py`) is, and the names where branches join (`branches.py`, `statements.py`)."""

from sextant.domain.facts import CallArgument, CallGuard
from sextant.ingress.extract.python.frames import UNKNOWN, Part, is_part, part
from sextant.ingress.extract.python.narrowing import common_base, unnarrowed
from sextant.ingress.extract.python.type_refs import one_class


def _unguarded(value: CallArgument) -> CallArgument:
    return value.model_copy(update={"guards": None}) if value.guards else value


def under(value: CallArgument, *guards: CallGuard | None) -> CallArgument:
    """`value` as a candidate of a `merge` it is the value under `guards`, outermost first
    (D00 §5 `merge`); a test the language decides (None) adds none."""
    held = [guard for guard in guards if guard is not None]
    if not held:
        return value
    return value.model_copy(update={"guards": [*held, *(value.guards or [])]})


def arms(
    value: CallArgument, outside: tuple[CallGuard, ...]
) -> list[tuple[CallArgument, tuple[CallGuard, ...]]]:
    """What a write or a return of `value` is: one entry per candidate of a merge a test
    chose between, under `outside` and the candidate's own tests, and the value itself
    where no test chose."""
    if value.kind != "merge" or not any(c.guards for c in value.candidates or []):
        return [(value, outside)]
    return [
        arm
        for candidate in value.candidates or []
        for arm in arms(_unguarded(candidate), (*outside, *(candidate.guards or [])))
    ]


def _opposed(one: CallArgument, other: CallArgument) -> list[CallGuard] | None:
    """The tests two candidates of one value share where they differ only by the opposite
    `holds` of one test (`x if c else x`), else None: no test chose between them."""
    first, second = one.guards or [], other.guards or []
    if not first or len(first) != len(second):
        return None
    apart = [at for at, (a, b) in enumerate(zip(first, second, strict=True)) if a != b]
    if (
        len(apart) != 1
        or first[apart[0]].model_copy(update={"holds": not first[apart[0]].holds})
        != second[apart[0]]
    ):
        return None
    return [guard for at, guard in enumerate(first) if at != apart[0]]


def merge(candidates: list[CallArgument]) -> CallArgument:
    """One of several values, identical ones folded (D00 §5 `merge`). A tuple part is an
    `unresolved` value in the facts, and folds as one where the parts differ. One value under
    both arms of one test folds to one under the tests the arms share; one value under any
    other tests stays a candidate under each."""
    if any(_unguarded(candidate) != _unguarded(candidates[0]) for candidate in candidates):
        candidates = [UNKNOWN if is_part(c) else c for c in candidates]
    folded: list[CallArgument] = []
    for candidate in candidates:
        for at, held in enumerate(folded):
            if held == candidate:
                break
            shared = (
                _opposed(held, candidate) if _unguarded(held) == _unguarded(candidate) else None
            )
            if shared is not None:
                folded[at] = (
                    _unguarded(held) if not shared else held.model_copy(update={"guards": shared})
                )
                break
        else:
            folded.append(candidate)
    return folded[0] if len(folded) == 1 else CallArgument(kind="merge", candidates=folded)


def join(
    ends: list[dict[str, CallArgument]], guards: list[CallGuard | None] | None = None
) -> dict[str, CallArgument]:
    """The names after several paths meet: a value where every path gives the same one,
    else a `merge` of each path's value, as a JVM frame slot two branches wrote (D00 §5).
    A name some path does not set is `unresolved`. `guards` is the test each path ran under."""
    joined: dict[str, CallArgument] = {}
    for name in dict.fromkeys(key for end in ends for key in end):
        joined[name] = one_of([end.get(name, UNKNOWN) for end in ends], guards)
    return joined


def _one_typed(values: list[CallArgument]) -> CallArgument:
    """The part of a known type that every one of `values` is, where they are of one class;
    `unresolved` for any others."""
    types = [value._typed for value in values if isinstance(value, Part) and is_part(value)]
    known = one_class([typed for typed in types if typed is not None])
    if len(types) < len(values) or None in types or len(known) != 1:
        return UNKNOWN
    return part(known[0])


def one_of(
    values: list[CallArgument], guards: list[CallGuard | None] | None = None
) -> CallArgument:
    """One of `values`: itself where they are all one, `unresolved` where one of them is a
    value this scanner did not follow, else their `merge`, each value under its `guards`."""
    if all(value is values[0] for value in values):
        return values[0]
    # A narrowing ends where the arms join (R33): the name holds the nearest value every arm
    # narrowed from (a narrowing made before the arms holds past them).
    common = common_base(values)
    if common is not None:
        return common
    values = [unnarrowed(value) for value in values]
    if all(value == values[0] for value in values):
        return values[0]
    if any(value == UNKNOWN or is_part(value) for value in values):
        return _one_typed(values)
    return merge(
        [
            under(c, guard)
            for value, guard in zip(values, guards or [None] * len(values), strict=True)
            for c in (value.candidates or [value])
        ]
    )
