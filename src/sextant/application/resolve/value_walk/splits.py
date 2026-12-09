"""Decides rule 9's split and proof on a path."""

from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from sextant.application.resolve.value_index import ValueIndex, _Step, _Trail
from sextant.application.resolve.value_walk.control_flow import (
    _dominators,
    _never_returns,
    _on_every_exit,
    _post_dominators,
    _reaches_return,
)
from sextant.application.resolve.value_walk.paths import Path, _combine
from sextant.application.resolve.value_walk.terms import (
    _END_OF_BODY,
    _RAN,
    _SEVERAL,
    _SKIPPED,
    _SPLIT,
    _UNPROVEN,
    _VALUE,
    NON_ENUMERABLE,
    PATH_CAP,
    Counting,
    _Event,
    _Window,
)


def several_or_unproven(splits: int, unproven: bool) -> bool:
    """Rule 9's "not claimed" (ruled by the user 2026-11-03, "A: every row partial"): a path
    with two or more calls on branches, or a side of a split no fact proves, is inexact
    (`partial`). The one statement of the rule, for the value walk (`_unsure`) and the forward
    chain walk (`shapes.chains`) alike."""
    return splits > 1 or unproven


def counts_split(parts: AbstractSet[str] | None, published: AbstractSet[str] | None) -> bool:
    """Whether a split whose call sets `parts` counts for a row publishing `published` (the
    user's ruling of 2026-11-03, option A): it does where it sets a part the row shows. Where
    either is not known — a reader that states no published parts, a call whose parts are not
    read — it counts, the conservative default."""
    return published is None or parts is None or bool(set(parts) & set(published))


def path_splits(path: "Path") -> int:
    """How many calls on branches a value walk's `path` split at that count for the reader it
    was walked for (`_counted`, decided at each split), a window that held two or more such
    (`_SEVERAL`) counting as two — for a reader adding its own splits to the path's.
    `split_sites` lists them all."""
    return _split_count(path.trail, counted_only=True)


def split_sites(path: "Path") -> int:
    """How many calls on branches a value walk's `path` split at, whatever they set — the
    count the path cap bounds."""
    return _split_count(path.trail, counted_only=False)


def inexact(path: "Path") -> bool:
    """Whether an answer on `path` is inexact by rule 9 (`_unsure`) — for a reader holding a
    path of its own, such as the forward chain walk's (`shapes.chains`)."""
    return _unsure(path.trail)


def _split_count(trail: _Trail, counted_only: bool) -> int:
    splits = len(
        {
            step.context
            for step in trail
            if step.context[0] == _SPLIT and (not counted_only or step.context[3])
        }
    )
    return splits + (2 if any(step.context[0] == _SEVERAL for step in trail) else 0)


def _counted(method: str, outcomes: "tuple[_Window, ...]", counting: Counting) -> bool:
    """Whether a split in `method` whose sides are `outcomes` counts for the reader's row (the
    user's ruling of 2026-11-03, option A; review 3 re-review 2, C-1): where the reader states
    no parts (`counting` None), always; else where some outcome gathers a call that sets a part
    the row shows, or ends in a reason (`escapes`, `cycle`, the cap), whose parts are not known.
    A hand-off into a body the walk read is so judged by the calls the body makes on the value,
    in whichever `method` they are, and one into code we do not have by its `escapes`."""
    if counting is None:
        return True
    return any(
        isinstance(gathered, str)
        or any(counting(made_in, ordinal) for made_in, ordinal in gathered)
        for _, gathered in outcomes
    )


def _unsure(path: _Trail) -> bool:
    """Whether an answer on `path` is inexact by rule 9 (`_Walk._window`).

    - **Two or more calls on branches anywhere on the PATH** (ruled by the user 2026-11-03,
      "A: every row partial", per path from the producer to the use — review 3, C1): the
      facts say whether a call is on every path, never which branch it is on, so the splits
      give every combination, including ones no run makes, whichever PUBLISHED parts the calls
      set (narrowed by the user's ruling of 2026-11-03, option A: a split that sets no part the
      reader's row publishes does not count, `_counted`) and whichever frames they are in. A
      window that held two or more counted splits itself is marked once (`_SEVERAL`).
    - **A side of a split the facts do not prove a run takes to the use** (`_UNPROVEN`)."""
    # One pass over the path: `_split_count(path, counted_only=True)` and the unproven test.
    splits: set[Any] = set()
    several = unproven = False
    for step in path:
        kind = step.context[0]
        if kind == _SPLIT:
            if step.context[3]:
                splits.add(step.context)
        elif kind == _SEVERAL:
            several = True
        elif kind == _UNPROVEN:
            unproven = True
    return several_or_unproven(len(splits) + (2 if several else 0), unproven)


class Flow:
    """Rule 9's split and proof (spec 2026-11-02 rule 9, the user's rulings of 2026-11-02 and
    2026-11-03): the ONE place a reader asks whether a call on a value runs on every path to
    its use, whether it is in the use's window at all, and whether the facts prove a run takes
    each side of a split to the use. The value walk (`_Walk._window`) and the forward chain
    walk (`shapes.chains`) both call it; neither carries a copy (review 3, the forward walk's
    branch blindness).

    Built once per walk or per chain run over one `ValueIndex`; it keeps each use's
    `dominator` chain it has read."""

    def __init__(self, index: "ValueIndex") -> None:
        self._index = index
        self._chains: dict[tuple[str, int], frozenset[int] | None] = {}

    def reaches_use(
        self,
        method: str,
        held: tuple[str, int] | None,
        ordinal: int,
        used_at: int | None,
        in_body: bool,
    ) -> tuple[bool, bool]:
        """Whether the facts prove a run takes each side of a split at `ordinal` to the use:
        `(with the call, without it)` (rule 9, ruled by the user 2026-11-03, "A: add
        post_dominator"). The call is not on every path to the use, so a run reaches the use
        without it wherever the use is one place — a call (`used_at`) or the end of a body a
        hand-off entered, whose every normal return is the caller's next step. A run reaches it
        WITH the call only where every path from the call to a normal return passes the use:

        - **a call in this frame** (`used_at`): the use is on the call's `post_dominator` chain.
          `if (tls) { o.setPort(443); return; } use(o)` fails it, so that path is `partial`;
        - **the end of an entered body** (`in_body`): a normal return follows the call — proven
          by a `post_dominator` (a return is reachable and every such path passes it) or by
          `reaches_return` (every path ends at one; ruled by the user 2026-11-03, option A),
          which is what a setter with no call after it has;
        - **a call that never returns** (a body this workspace read with no normal return) on
          the way, before the use or anywhere on the chain, fails either: the method's own facts
          read it as a call that returns (review 3, m2);
        - **a RETURN of the value** (`used_at` None otherwise): that, and every normal return of
          the method returns the held value, so whichever return a run reaches is its use; the
          path without the call needs the second half too.

        - **a call AFTER the use by ordinal** (in the window only by the loop it shares with the
          use, `inside`) is never proven WITH: the ordinal order the window gathers in is not
          the run order across the back edge, so no proof read off it holds (review 3
          re-review, C-A).

        Where the facts do not compute the call's position, neither side is proven. `held` is
        what a RETURN use hands back; a reader whose use is always a call passes None."""
        if used_at is not None and ordinal > used_at:
            return False, True
        chain = _post_dominators(self._index, method, ordinal)
        # A call on the way that never returns (its body has no normal return) is a throw the
        # method's own facts cannot see (review 3, m2): no run gets past it.
        if used_at is not None:
            if chain is None or used_at not in chain:
                return False, True
            passed = chain[: chain.index(used_at)]
            return not any(_never_returns(self._index, method, at) for at in passed), True
        returns = (bool(chain) or _reaches_return(self._index, method, ordinal)) and not any(
            _never_returns(self._index, method, at) for at in chain or ()
        )
        if in_body or held is None:
            return returns, True
        every = self.returned_everywhere(method, held)
        return returns and every, every

    def returned_everywhere(self, method: str, held: tuple[str, int]) -> bool:
        """Whether every return of `method` hands back `held` — a value id, or a parameter."""
        kind, key = held
        entries = self._index.returned_values.get(method, ())
        return bool(entries) and all(
            (entry.get("source") == key and entry.get("kind") != "parameter")
            if kind == _VALUE
            else (entry.get("kind") == "parameter" and entry.get("value") == key)
            for _, entry in entries
        )

    def always(self, method: str, used_at: int | None) -> Callable[[int], bool]:
        """Whether a call at an ordinal of `method` runs on every path to the use (spec
        2026-11-02 rule 9): on the use's `dominator` chain, or, where the window runs to the
        end of the body (`used_at` None), `on_every_exit`. Undecided where the facts do not
        compute the position, which is "not on every path"."""
        if used_at is None:
            return lambda ordinal: _on_every_exit(self._index, method, ordinal)
        key = (method, used_at)
        if key not in self._chains:
            self._chains[key] = _dominators(self._index, method, used_at)
        chain = self._chains[key]
        return lambda ordinal: chain is not None and ordinal in chain

    def inside(self, method: str, after: int, used_at: int | None) -> Callable[[int], bool]:
        """Whether a call at an ordinal of `method` is in the window from after `after` to the
        use at `used_at` (None: the end of the body).

        **Ordinal order, and the loop** (rule 9, ruled by the user 2026-11-03, option A for
        review 3's M1). Between the producer and the use by ordinal is in the window. A call
        AFTER the use by ordinal is too where it shares the use's `loop_group`: it can run before
        a later run of the use — `for (…) { use(o); o.setPort(443); }` — so it is one more call
        on a branch for that use (it is never on the use's `dominator` chain, so it splits), and
        a path that ran it is never exact (`reaches_use`). **Also where the value is produced in
        that loop group** (review 3 re-review, M-A): nested loops are ONE group, so a producer in
        the outer loop shares the group with an inner loop whose later call reaches the next use
        on the same object, and the five facts cannot tell that from a value built again each
        time round — so the call stays in, its path `partial`, and nothing is dropped."""
        group = None if used_at is None else self.loop_group(method, used_at)

        def inside(ordinal: int) -> bool:
            if ordinal <= after:
                return False
            if used_at is None or ordinal < used_at:
                return True
            return (
                ordinal != used_at
                and group is not None
                and self.loop_group(method, ordinal) == group
            )

        return inside

    def loop_group(self, method: str, ordinal: int) -> int | None:
        """The `loop_group` of the call at `(method, ordinal)`, None where it is in no loop."""
        row = self._index.sites.get((method, ordinal))
        group = None if row is None else row.get("loop_group")
        return None if group is None else int(str(group))

    def paths(
        self,
        method: str,
        held: tuple[str, int] | None,
        events: "Sequence[_Event]",
        used_at: int | None,
        in_body: bool,
        counting: Counting = None,
        width: int = 1,
    ) -> "tuple[_Window, ...]":
        """Every path through `events` — what happens to one value in `method` between its
        producer and its use at `used_at` (None: the end of the body), in run order, each event
        `(ordinal, outcomes, parent)` — as `(choices, gathered calls or the reason it ended)`.
        The one enumeration of rule 9 (spec 2026-11-02), for the value walk's window
        (`_Walk._window`) and the forward chain walk's forks (`shapes.chains`) alike (review 3
        re-review 2, check 4):

        - **A call not on every path to the use** (`always`) SPLITS the path: one where it ran,
          one where it did not, the choice recorded (`_SPLIT`, with whether it counts for the
          reader, `_counted`), each side proven or marked `_UNPROVEN` (`reaches_use`). An event
          that changes nothing on any path (`(((), ()),)`) is no split.
        - **A call made on a configuring call's result** (`parent`) runs only where that call
          did, and where it is on that call's `post_dominator` chain BEFORE the use it runs
          wherever that call does: it is no split of its own (review 3 re-review 2, m-1,
          accepted by the user 2026-11-03). `if (x) b.setUri("/b").setUri("/c")` is ONE split.
          A child after the use in its loop keeps its own split (re-review 3, N-1).
        - **Two or more counted splits** make every path inexact whatever each call did
          (`_unsure`), so the choices are not recorded one by one: one `_SEVERAL` mark, and
          paths that gather the same calls are one (review 3, M2).
        - **The path cap** (`PATH_CAP`) counts the paths the reader already holds beside this
          window's (`width`, 1 for a window read on its own): past it, one path ending
          `non_enumerable`, the parts unknown, stated, never dropped."""
        always = self.always(method, used_at)

        def follows(parent: int | None, ordinal: int) -> bool:
            # Only BEFORE the use (review 3 re-review 3, N-1): a child after the use by ordinal
            # reaches it only on a later pass of a loop, so it keeps its own split, never
            # proven (`reaches_use`, C-A), however surely it follows its parent.
            if parent is None or (used_at is not None and ordinal > used_at):
                return False
            chain = _post_dominators(self._index, method, parent)
            return chain is not None and ordinal in chain

        splitting = {
            ordinal
            for ordinal, outcomes, parent in events
            if ordinal != _END_OF_BODY
            and outcomes != (((), ()),)
            and not always(ordinal)
            and not follows(parent, ordinal)
        }
        counted = {
            ordinal
            for ordinal, outcomes, _ in events
            if ordinal in splitting and _counted(method, outcomes, counting)
        }
        several = len(counted) > 1
        # Which ordinals a later event is made on the result of: only those need remembering
        # as skipped, so two paths differing only in a skip nothing reads are one.
        parents = {parent for _, _, parent in events if parent is not None}
        # Each path, with the events it did NOT run.
        start: _Trail = (_Step((_SEVERAL,), _SEVERAL),) if several else ()
        paths: list[tuple[_Trail, tuple[tuple[str, int], ...] | str, frozenset[int]]] = [
            (start, (), frozenset())
        ]
        for ordinal, outcomes, parent in events:
            skip: _Trail | None = None
            if ordinal in splitting:
                skip = ()
                if not several:
                    ran_proven, skip_proven = self.reaches_use(
                        method, held, ordinal, used_at, in_body
                    )
                    split = (_SPLIT, method, ordinal, ordinal in counted)
                    ran: _Trail = (_Step(split, _RAN),)
                    if not ran_proven:
                        ran += (_Step((_UNPROVEN, method, ordinal, used_at, _RAN), _UNPROVEN),)
                    outcomes = tuple(((*ran, *more_steps), more) for more_steps, more in outcomes)
                    skip = (_Step(split, _SKIPPED),)
                    if not skip_proven:
                        skip += (_Step((_UNPROVEN, method, ordinal, used_at, _SKIPPED), _UNPROVEN),)
            remembered = frozenset({ordinal}) if ordinal in parents else frozenset()
            following: list[tuple[_Trail, tuple[tuple[str, int], ...] | str, frozenset[int]]] = []
            for steps, gathered, skipped in paths:
                if isinstance(gathered, str):
                    following.append((steps, gathered, skipped))
                    continue
                if parent in skipped:
                    following.append((steps, gathered, skipped | remembered))
                    continue
                for more_steps, more in outcomes:
                    merged = _combine(steps, more_steps)
                    if merged is not None:
                        following.append(
                            (merged, more if isinstance(more, str) else (*gathered, *more), skipped)
                        )
                if skip is not None and (merged := _combine(steps, skip)) is not None:
                    following.append((merged, gathered, skipped | remembered))
            paths = list(dict.fromkeys(following))
            if len(paths) * width > PATH_CAP:
                # Past the bound: one path, the parts this window sets unknown, the reason
                # stated (review 3, M2). Never dropped.
                return (((), NON_ENUMERABLE),)
        return tuple(dict.fromkeys((steps, gathered) for steps, gathered, _ in paths))
