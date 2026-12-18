"""Picks the candidates of a merge or a branch that hold on a path."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.value_index import (
    ABSENT,
    EXPRESSION,
    GUARDS,
    LITERAL,
    Answer,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.guards import decided_on_itself, tests_on_itself
from sextant.application.resolve.values.paths import combine, only, unresolved
from sextant.application.resolve.values.producers import Producers
from sextant.application.resolve.values.terms import (
    ANSWER_KIND_OF,
    BRANCH_OF,
    CALLER_OF,
    DECLARATION_KINDS,
    NON_ENUMERABLE,
    PARAMETER,
    WRITTEN_UNDER,
    Frames,
    Position,
)
from sextant.application.resolve.values.walking import Walking


class Merges:
    """Picks the candidates of a merge or a branch that hold on a path.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Producers` and `Decided`."""

    def __init__(self, walk: Walking, producers: Producers, decided: Decided) -> None:
        self._walk = walk
        self._producers = producers
        self._decided = decided
        self._index = walk.index

    def merged(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """Capability 9.19's `merge`: a value with several producers, each a candidate in
        the argument grammar (spec 2026-10-21 merged values, §3b).

        **A merge whose candidates share a ROOT resolves to the root, inexactly.** Look at
        what the facts say about the candidates without knowing what any call does: in
        `if (path.startsWith("/")) path = path.substring(1);` the candidates are parameter 2
        and the result of call site 41, and call site 41's own fact says its RECEIVER is
        parameter 2. So the merge is `x` or `f(x)` for the same `x` and an unknown `f` —
        both branches are the same value, possibly re-rendered. That is read off two
        existing facts, never off the method's semantics (ruling 3, dropped: no `substring`
        entry anywhere, nor one per string manipulation). The root is answered through every
        edge the walk already has — a parameter root crosses `bound_to_parameter` to every
        caller, ruling 1's multiplicity — and every answer is marked `inexact`, which
        `url_of_answer` publishes at `partial` and `channel_of_answer` refuses.

        **A merge with no root whose candidates are ALL literals is `narrowed`** (ruling 7,
        2026-10-29, amending the 2026-10-21 design): `c ? A.class : B.class`, `c ? "x" :
        "y"`. One answer per candidate, each the literal the code states, marked `narrowed`,
        on this path plus the choice it made — the candidates are the complete set and no
        one of them is THE value, which is D00's `narrowed`. Picking one would still be a fact about code that
        may never run (the Phase 2G ruling holds); listing them all is not a pick.

        **Any other merge with no root is `non_enumerable`**: a literal beside a call, two
        unrelated calls. A literal here means a candidate whose grammar kind is a literal or
        a declaration reference AND which answers a `literal` on the spot; a candidate that
        answers anything else — an `instance` whose identified construction is not a
        literal, a `class` with no symbol, a value reached by crossing out of this method —
        leaves the merge `non_enumerable` as it was.
        """
        candidates = argument.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return only(trail, unresolved(NON_ENUMERABLE))
        if any(candidate.get(GUARDS) is not None for candidate in candidates):
            return self._chosen_under_tests(candidates, method, origin, trail, frames)
        root = _root_of(self._index, candidates, method)
        if root is None and self._walk.reader.declared_types:
            return self._typed_candidates(candidates, method, origin, trail, frames)
        if root is None:
            passed = self._producers.passed_through(candidates, method, trail, frames)
            if passed is not None:
                return passed
            return self._branched(candidates, method, origin, trail, frames)
        return tuple(
            (
                crossed,
                replace(answer, inexact=True) if answer.kind in (LITERAL, EXPRESSION) else answer,
            )
            for crossed, answer in self._walk.entry(root, method, origin, trail, frames)
        )

    def _chosen_under_tests(
        self,
        candidates: "list[Mapping[str, Any]]",
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """A merge a Python test chose between (D00 §5 `candidates[].guards`; `a or b`,
        `a and b`, `x if c else y`, a name set in both arms of an `if`): each candidate on
        its own path, read where its tests hold (ruling R2 per caller path, `tested`). A
        test on the candidate's own value (`a` of `a or b`) is decided on the answer the walk
        gives that value on the path (`truth_of`: `None`, `False`, `0`, `""`, an empty written
        list are false). A test not decided is named on the path, as a write under a test is
        (`Path.written_under`), and the candidate stays: never dropped, never plain.

        For the value readers each candidate is a choice on the path (`BRANCH_OF`, as
        `_branched`), so two reads of one merge take one candidate. The type reader makes no
        such choice: two owners of one path stay one path (ruling R16)."""
        branch = (BRANCH_OF, method, json.dumps(list(candidates), sort_keys=True, default=str))
        found: list[tuple[Trail, Answer, bool]] = []
        for index, candidate in enumerate(candidates):
            guards = list(candidate.get(GUARDS) or ())
            arm = {key: value for key, value in candidate.items() if key != GUARDS}
            on_itself = tests_on_itself(guards, arm)
            own = [guard for guard, on in zip(guards, on_itself) if on]
            others = [guard for guard, on in zip(guards, on_itself) if not on]
            # One arm of a test per path (rule 1): two values one test chooses in one method
            # (`method = 'GET'` / `url = A` in one arm, `'HEAD'` / `B` in the other) are read
            # on one arm, never paired across the two. A test is named by its text, so two
            # tests of one text in one method are held to one arm: that can drop a pairing,
            # never invent one (the direction `_branched` errs in).
            start = (
                trail
                if self._walk.reader.declared_types
                else combine(
                    trail,
                    (
                        Step(branch, f"branch {index}"),
                        *(
                            Step(
                                (BRANCH_OF, method, str(guard.get("test"))),
                                f"{guard.get('test')} is {bool(guard.get('holds'))}",
                            )
                            for guard in guards
                        ),
                    ),
                )
            )
            if start is None:
                continue
            for path, kept in (
                self._decided.tested(json.dumps(others, sort_keys=True), method, start, frames)
                if others
                else [(start, ())]
            ):
                for crossed, answer in self._walk.entry(arm, method, origin, path, frames):
                    decided = decided_on_itself(own, arm, crossed, path, answer)
                    if decided is False:
                        continue
                    still = [others[position] for position in kept]
                    if decided is None:
                        still.extend(own)
                    if still:
                        step = Step(
                            (WRITTEN_UNDER, method, json.dumps(still, sort_keys=True)),
                            f"{method} chose a value under a test",
                        )
                        if step not in crossed:
                            crossed = (*crossed, step)
                    found.append((crossed, answer, bool(still)))
        # **A value read through a test not decided is one of several, `narrowed`** (ruling
        # R17, the role of ruling 7's two literals on two branches): where a reader records
        # the test as a condition (an inbound row, `fluent`), it clears the mark there. The
        # type reader's owners are told apart by their paths (ruling R16), and candidates
        # answering ONE value on one caller's path are that value, exactly (`_branched`).
        if self._walk.reader.declared_types:
            return tuple(dict.fromkeys((crossed, answer) for crossed, answer, _ in found))
        known = set(trail)

        def callers(crossed: Trail) -> Trail:
            return tuple(
                step for step in crossed if step.context[0] == CALLER_OF and step not in known
            )

        def several(crossed: Trail) -> bool:
            # The values the candidates give on a path one caller's path can be: a path that
            # crossed to no caller is any caller's.
            mine = callers(crossed)
            return (
                len(
                    {
                        answer
                        for other, answer, _ in found
                        if combine(mine, callers(other)) is not None
                    }
                )
                > 1
            )

        return tuple(
            dict.fromkeys(
                (
                    crossed,
                    replace(answer, narrowed=True)
                    if still and answer.kind in (LITERAL, EXPRESSION) and several(crossed)
                    else answer,
                )
                for crossed, answer, still in found
            )
        )

    def _typed_candidates(
        self,
        candidates: "list[Mapping[str, Any]]",
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """For the type reader, a merge with no root and no test (a `try`/`except` or loop
        join; one a test chose between is `_chosen_under_tests`') holds what each candidate
        holds, each on its own path (ruled 2026-12-02). A candidate that is `None` is not the
        value where another candidate gives one."""
        reached = [
            one
            for candidate in candidates
            for one in self._walk.entry(candidate, method, origin, trail, frames)
        ]
        valued = [one for one in reached if not (one[1].kind == ABSENT and one[1].null)]
        return tuple(dict.fromkeys(valued or reached))

    def _branched(
        self,
        candidates: "list[Mapping[str, Any]]",
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """A merge with no root: every candidate `narrowed` where all are literals, else ONE
        `non_enumerable` (ruling 7; `merged` states the rule).

        **Each candidate is a CHOICE on the path, recorded as a crossing** (fix round 1, M-1).
        Without it two reads of one branch combine in every pairing: `p = c ? "/a" : "/b";
        … p + "/x/" + p` minted `/a/x/b`, which no execution builds. The step's context is
        the branch — the method and its candidate list, since a `merge` carries no value id —
        so `combine` keeps one choice per branch on a path: the same branch read twice gives
        `(/a, /a)` and `(/b, /b)`. Two branches with the SAME candidates in one method share a
        context and are held to one choice too; that can drop a real pairing and never
        invents one, which is the direction the walk is allowed to err in. Branches with
        different candidates are independent, as nothing in the facts says otherwise.

        **Candidates answering ONE value are that value, exactly** — `c ? 1 : 1L` is `1` on
        every branch, so there is no choice to record and nothing to narrow.
        """
        if not self._walk.reader.branches:
            return only(trail, unresolved(NON_ENUMERABLE))
        if not all(
            str(candidate.get("kind")) in ANSWER_KIND_OF
            or str(candidate.get("kind")) in DECLARATION_KINDS
            for candidate in candidates
        ):
            return only(trail, unresolved(NON_ENUMERABLE))
        reached = [
            (index, crossed, answer)
            for index, candidate in enumerate(candidates)
            for crossed, answer in self._walk.entry(candidate, method, origin, trail, frames)
        ]
        if any(answer.kind != LITERAL or crossed != trail for _, crossed, answer in reached):
            return only(trail, unresolved(NON_ENUMERABLE))
        distinct = list(dict.fromkeys(answer for _, _, answer in reached))
        if len(distinct) == 1:
            return only(trail, distinct[0])
        branch = (BRANCH_OF, method, json.dumps(list(candidates), sort_keys=True, default=str))
        chosen: list[Reached] = []
        for index, _, answer in reached:
            merged = combine(trail, (Step(branch, f"branch {index}"),))
            if merged is not None:
                chosen.append((merged, replace(answer, narrowed=True)))
        return tuple(dict.fromkeys(chosen))


def _root_of(
    index: ValueIndex, candidates: "list[Mapping[str, Any]]", method: str
) -> "Mapping[str, Any] | None":
    """The candidate every other candidate is a call ON — or None.

    `x` is a root when each other candidate `c` is either `x` spelled again or a value
    some call in this method produced (`c.source`) whose receiver, or one of whose
    arguments, is `x`. A root is a PARAMETER (matched by the site's `receiver_parameter`
    or an argument naming the same index) or a value with its own id (matched by the
    site's `receiver` or an argument carrying the same `source`); a bare literal has no
    id to be matched on, and two different literals are no root at all — the extractor
    already folds two identical ones.
    """
    for root in candidates:
        if all(other == root or _is_a_call_on(index, other, root, method) for other in candidates):
            return root
    return None


def _is_a_call_on(
    index: ValueIndex, candidate: Mapping[str, Any], root: Mapping[str, Any], method: str
) -> bool:
    source = candidate.get("source")
    if source is None:
        return False
    producers = index.edges.producers.get((method, int(str(source))), ())
    if not producers:
        return False
    site = index.calls.sites.get((method, min(producers)))
    if site is None:
        return False
    if root.get("kind") == PARAMETER and root.get("value") is not None:
        parameter = int(str(root["value"]))
        if (
            site.get("receiver_parameter") is not None
            and int(str(site["receiver_parameter"])) == parameter
        ):
            return True
        return any(
            argument.get("kind") == PARAMETER
            and argument.get("value") is not None
            and int(str(argument["value"])) == parameter
            for argument in site.get("arguments") or []
        )
    if root.get("source") is not None:
        root_id = int(str(root["source"]))
        if site.get("receiver") is not None and int(str(site["receiver"])) == root_id:
            return True
        return any(
            argument.get("source") is not None and int(str(argument["source"])) == root_id
            for argument in site.get("arguments") or []
        )
    return False
