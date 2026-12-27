"""Models the path a read carries."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from sextant.application.resolve.base.argument_slots import UNFILLED
from sextant.application.resolve.base.value_index import (
    GUARDS,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values.control_flow import dominators, on_every_exit
from sextant.application.resolve.values.terms import (
    A_WRITE,
    CALLER_OF,
    ELEMENT_OF,
    ENTRY,
    FILLED_BY,
    FRAMEWORK_CALL,
    GATHERED,
    NOT_AGAIN,
    PASSED,
    PRODUCED,
    RETURN_OF,
    RUNS_THROUGH,
    SPLIT,
    STATED,
    STATED_KINDS,
    WRITTEN_UNDER,
    Producer,
)


@dataclass(frozen=True)
class Path:
    """One path a read took, as the coherence rule compares paths (`combine`) — opaque to
    a caller, which only joins two (`joined`) or reads further within one
    (`resolve_positions(..., within=...)`)."""

    trail: "Trail" = ()
    # The steps written for a call the path ENTERED a helper through (`entered_trail`), as
    # against a caller it crossed out to. Empty for every path but `producer_paths`'.
    entered: "frozenset[Step]" = frozenset()

    def joined(self, other: "Path") -> "Path | None":
        """Both paths as one, or None where they made different choices somewhere."""
        merged = combine(self.trail, other.trail)
        return None if merged is None else Path(merged, self.entered | other.entered)

    def entering(self, callee: str, caller: str, ordinal: int) -> "Path | None":
        """This path with one more choice made: that `callee` was run by the call at
        `(caller, ordinal)` — the step a descent into that call's return writes (`entered_trail`).
        None where the path already chose another call of `callee`."""
        step = Step((CALLER_OF, callee), f"{caller}@{ordinal}")
        merged = combine(self.trail, (step,))
        return None if merged is None else Path(merged, self.entered | {step})

    def ran_through(self) -> tuple[str, ...]:
        """The bodies this path ran through to the function it reached, where a function value
        stood for the function its body hands the request on to (`Elements.runs_captured`)."""
        return tuple(step.label for step in self.trail if step.context[0] == RUNS_THROUGH)

    def passed(self) -> tuple[tuple[str, int], ...]:
        """The calls a value model states hand their argument on that this path passed through
        to the value, `(method, ordinal)`, in the order passed (`PASSED`): for a decorator a
        `result_returns` call made, the call that made it."""
        return tuple(
            (str(step.context[1]), int(step.context[2]))
            for step in self.trail
            if step.context[0] == PASSED
        )

    def members(self) -> tuple[int | None, ...] | None:
        """The member of a written list this path read, as its index at each depth, outermost
        first (`K[0][1]` is `(0, 1)`), None in the place of a member that was not read; `()`
        for a value that is no member. None where the path read members of two lists (a list
        held by name inside another). A member that is a dict was not read (`place`)."""
        read = [step for step in self.trail if step.context[0] == ELEMENT_OF]
        steps = sorted(
            (step for step in read if not step.label.startswith(ENTRY)),
            key=lambda step: len(step.context),
        )
        if any(b.context[: len(a.context)] != a.context for a, b in pairwise(steps)):
            return None
        return tuple(
            int(index) if (index := step.label.split()[-1]).isdigit() else None for step in steps
        ) + (None,) * (len(steps) < len(read))

    def place(self) -> tuple[int | str | None, ...]:
        """Where in a written dict this path read its value: the key or the index at each
        depth, outermost first (`K["a"][0]` is `("a", 0)`), None in the place of a list member
        not read. A step is added once what is inside it was read, so the last is outermost."""
        labels = [step.label for step in reversed(self.trail) if step.context[0] == ELEMENT_OF]
        return tuple(
            label.removeprefix(ENTRY)
            if label.startswith(ENTRY)
            else int(index)
            if (index := label.split()[-1]).isdigit()
            else None
            for label in labels
        )

    def written_under(self) -> tuple[tuple[str, str], ...]:
        """The writes under a test this path read a value through (`WRITTEN_UNDER`), each as
        `(writing method, its tests)`, the tests as `field_writes.guards` spells them; and the
        returns under tests not decided it read one through, each as `(returning method, the
        tests still open)`."""
        return tuple(
            (str(step.context[1]), str(step.context[2]))
            for step in self.trail
            if step.context[0] == WRITTEN_UNDER
        )

    def writes_under(self) -> tuple[tuple[str, str], ...]:
        """`written_under`, the writes alone: a `return` under a test inside a helper changes
        the value a name is written with, never whether the name is written (the reader of a
        configuration row's existence, ruled 2026-11-27)."""
        return tuple(
            (str(step.context[1]), str(step.context[2]))
            for step in self.trail
            if step.context[0] == WRITTEN_UNDER and step.label.endswith(A_WRITE)
        )

    def entered_twice(self) -> frozenset[str]:
        """The callees this path descended into the return of on two calls (`log(log(v))`).
        `entered_trail` holds the first call of each (OI-537), so a value read through one of them
        on this path is not read (`resolve_positions_on_paths`)."""
        seen: dict[str, set[Any]] = {}
        for step in self.trail:
            if step.context[0] == RETURN_OF:
                seen.setdefault(step.label.rsplit(" returns ", 1)[0], set()).add(step.context)
        return frozenset(callee for callee, contexts in seen.items() if len(contexts) > 1)

    def calls_into(self) -> dict[str, tuple[str, int]]:
        """The call this path chose for each method it crossed into or out of, `{method:
        (caller, ordinal)}`: the calling context it was read in (task 10b review, Major 1). A
        method it chose no call of is absent, as is a call the framework makes. Where the path
        reached a method both through a call and through the place that made it (a captured
        value, `CAPTURED`), the call is the one."""
        chosen: dict[str, tuple[str, int]] = {}
        for step in self.trail:
            if step.context[0] != CALLER_OF or "@" not in step.label:
                continue
            caller, _, ordinal = step.label.rpartition("@")
            if ordinal.isdigit() and (len(step.context) == 2 or step.context[1] not in chosen):
                chosen[str(step.context[1])] = (caller, int(ordinal))
        return chosen

    def stated_by_frame(
        self,
    ) -> tuple[tuple[tuple[str, int, int, tuple[tuple[str, int], ...]], ...], ...]:
        """The hand-offs this path passed whose effect a catalog states (spec 2026-11-02
        rule 7, `hand_offs.stated_hand_offs`), as `(caller, ordinal, slot, entered)`, grouped
        by the FRAME whose window met them, frames in the order the walk met them (review 2, N1).

        The walk runs backward: from the use it reads the use's own frame first, then the
        frame it crosses out to (a caller, through a parameter) or descends into (a call that
        returned the value), each of which RAN before the frame met just before it. Within a
        frame the window's calls are in their run order, a body a hand-off entered included.
        Which call ran first is the reader's to decide from this; the walk names no order.
        `entered` is the calls that entered the body the stated call is in, innermost first
        (review 2, C1): the frame its arguments are read in."""
        frames: list[list[tuple[str, int, int, tuple[tuple[str, int], ...]]]] = [[]]
        for step in self.trail:
            # A recipe's return the container hands a parameter (`FILLED_BY`) is a frame of
            # its own, as a caller's or a callee's is.
            if step.context[0] in (CALLER_OF, RETURN_OF, FILLED_BY):
                if frames[-1]:
                    frames.append([])
                continue
            if step.context[0] == STATED:
                frames[-1].append(
                    (
                        str(step.context[1]),
                        int(step.context[2]),
                        int(step.context[3]),
                        tuple(step.context[4:]),
                    )
                )
        return tuple(tuple(frame) for frame in frames if frame)

    def entered_into(self, caller: str, ordinal: int) -> tuple[tuple[tuple[str, int], ...], ...]:
        """For a configuring call at `(caller, ordinal)` that this path gathered inside a body a
        hand-off entered, the calls that entered that body, innermost first — one tuple per
        time the path gathered it (a helper handed the value twice gathers its call twice).
        Empty where the path gathered it in no entered body. `entered_position` reads the
        call's argument through them (item 1's review, concern 6)."""
        return tuple(
            dict.fromkeys(
                tuple(step.context[3:])
                for step in self.trail
                if step.context[0] == GATHERED and step.context[1:3] == (caller, ordinal)
            )
        )

    def ran_before(
        self,
        index: "ValueIndex",
        stated: tuple[str, int, int, tuple[tuple[str, int], ...]],
        use: tuple[str, int],
    ) -> bool:
        """Whether the stated call `stated` (`stated_by_frame`'s form) ran before the call at
        `use` on every path that reaches both, by the control-flow fact (spec 2026-11-02 rule
        9). False is undecided, never "after".

        - **In one method**, exactly when the call is on `use`'s `dominator` chain.
        - **Inside a body a hand-off entered** (`entered`), where it is `on_every_exit` there,
          and so on out to the hand-off in the frame this path read it in.
        - **In a caller this path crossed out to**, where it is on the `dominator` chain of
          the call that entered the method the use is in, or one enclosing it: everything that
          call ran comes after.
        - **Inside a callee whose return this path read**, where it is `on_every_exit` there
          and that callee's call ran before the use by these same rules.

        Anything else is undecided."""
        caller, ordinal, _, entered = stated
        point = (caller, ordinal)
        for outer in entered:
            if not on_every_exit(index, *point):
                return False
            point = outer
        entering: dict[str, tuple[str, int]] = {}
        returned: dict[str, list[tuple[str, int]]] = {}
        for step in self.trail:
            if step.context[0] == CALLER_OF and (
                len(step.context) == 2 or step.context[1] not in entering
            ):
                by, at = step.label.rsplit("@", 1)
                entering[str(step.context[1])] = (by, int(at))
            elif step.context[0] == RETURN_OF:
                method, value = str(step.context[1]), int(step.context[2])
                callee = step.label.rsplit(" returns ", 1)[0]
                returned.setdefault(callee, []).extend(
                    (method, at)
                    for at, by in index.edges.returns.get((method, value), ())
                    if by == callee
                )
        return _ran_before_use(index, point, use, entering, returned, set())

    def calls_out_of(self, method: str) -> tuple[int, ...]:
        """The ordinals of the calls in `method` that this path crossed into a callee through:
        where `method` hands the value on toward the end of the path. Empty where the path
        leaves `method` by no call (it reached the value through a return, or not at all)."""
        found: list[int] = []
        for step in self.trail:
            if step.context[0] != CALLER_OF:
                continue
            by, at = step.label.rsplit("@", 1)
            if by == method and int(at) not in found:
                found.append(int(at))
        return tuple(found)

    def labels(self) -> tuple[str, ...]:
        """The path as `Binding.path` carries one: each crossing's label, outermost first."""
        return path(self.trail)

    def crossed_out_of(self) -> tuple[str, ...]:
        """The methods this path crossed out of to one of their callers (`Parameters.parameter`),
        nearest first — never a helper it descended into, whose call is written as one
        (`entered`), and never the place that made a function, for what it captured: only that
        place fills it, whoever calls the function. A reader asking whether a calling context
        the module does not show could have run a method reads them
        (`resolve/passes/receiver_binding.py`)."""
        return tuple(
            dict.fromkeys(
                str(step.context[1])
                for step in self.trail
                if step.context[0] == CALLER_OF
                and len(step.context) == 2
                and step not in self.entered
                and step.label != FRAMEWORK_CALL
            )
        )

    def two_calls_of_one_helper(self, other: "Path") -> bool:
        """Whether the two paths disagree ONLY on which call entered a helper — each value
        handed back by its own call of one helper (`id(job)` beside `id(trigger)`), which one
        binding cannot hold (the M-1 bound) — rather than on a caller either crossed out
        to, which says they come from two different executions. False where they agree
        everywhere (`joined` answers then)."""
        chosen = {step.context: step for step in self.trail}
        clashes = [
            (chosen[step.context], step)
            for step in other.trail
            if step.context in chosen and chosen[step.context].label != step.label
        ]
        return bool(clashes) and all(
            mine in self.entered and theirs in other.entered for mine, theirs in clashes
        )


def _ran_before_use(
    index: "ValueIndex",
    point: tuple[str, int],
    use: tuple[str, int],
    entering: Mapping[str, tuple[str, int]],
    returned: Mapping[str, list[tuple[str, int]]],
    seen: set[tuple[str, int]],
) -> bool:
    """`Path.ran_before`'s rules for a call at `point`, given the calls that entered each
    method the path crossed out of (`entering`) and the calls whose return it read
    (`returned`, by callee)."""
    if point in seen:
        return False
    seen.add(point)
    method, ordinal = point
    if method == use[0]:
        chain = dominators(index, *use)
        return chain is not None and ordinal in chain
    inner, crossed = use[0], {use[0]}
    while inner in entering:
        by, at = entering[inner]
        if by == method:
            chain = dominators(index, by, at)
            return chain is not None and ordinal in chain
        if by in crossed:
            break
        inner = by
        crossed.add(by)
    calls = returned.get(method, [])
    return (
        len(set(calls)) == 1
        and on_every_exit(index, *point)
        and _ran_before_use(index, calls[0], use, entering, returned, seen)
    )


def entered_trail(trail: "Trail", index: ValueIndex) -> "Trail":
    """`trail` with each descent into a callee's return also written as the caller crossing
    that call is (`producer_paths`). A callee entered on two calls keeps the first crossing;
    the second is on the path as its own return step (OI-537)."""
    entered: Trail = trail
    for step in trail:
        if step.context[0] != RETURN_OF:
            continue
        method, value = step.context[1], step.context[2]
        callee = step.label.rsplit(" returns ", 1)[0]
        for ordinal, returned_by in index.edges.returns.get((method, value), ()):
            if returned_by != callee:
                continue
            merged = combine(entered, (Step((CALLER_OF, callee), f"{method}@{ordinal}"),))
            if merged is None:
                # Entered again through another call (`log(log(view))`, OI-537): its own return
                # step names that call; the crossing the path holds stays the first.
                continue
            entered = merged
    return entered


def ends_with_paths(
    walked: tuple[Reached, ...], index: ValueIndex
) -> tuple[tuple[Producer, Path], ...]:
    """What the producer reader's walk of one slot reached (`walked`), as `producer_paths`
    answers it: each end with the PATH it was reached by, one pair per distinct path, a descent
    into a callee written as the call that entered it too (`entered_trail`)."""
    found: list[tuple[Producer, Path]] = []
    for trail, answer in walked:
        if answer.kind == PRODUCED:
            producer = replace(answer.value, inexact=True) if answer.inexact else answer.value
        elif answer.kind == UNRESOLVED:
            producer = Producer(
                reason=answer.reason, parameter=answer.parameter, made_by=answer.made_by
            )
        else:
            producer = Producer(ended_at=answer)
        entered = entered_trail(trail, index)
        found.append((producer, Path(entered, frozenset(entered) - frozenset(trail))))
    # Keyed with `made_by`, which is outside `Producer`'s equality: two paths ending at two
    # library calls are two ends to this reader (`CallIdentity.distinct`).
    return tuple({(pair, pair[0].made_by): pair for pair in found}.values())


def entered_through(steps: Trail, method: str, ordinal: int) -> Trail:
    """`steps`, read in a body a hand-off at `(method, ordinal)` entered, with that call
    added to each stated step's frame (`Path.stated`'s `entered`), outermost last — and to
    each split's (rule 9), so two calls of one helper choose apart whether its call ran, and to
    each gathered call's (`GATHERED`), so its arguments are read through this call."""
    return tuple(
        Step((*step.context, (method, ordinal)), step.label)
        if step.context[0] in (STATED, SPLIT, GATHERED)
        else step
        for step in steps
    )


def gathered_steps(body: str, outcome: tuple[tuple[str, int], ...] | str) -> Trail:
    """A `GATHERED` step for each call `body` itself gathered on one path through it, for
    `entered_through` to name the call that entered `body`. A call gathered deeper already has
    its step, written where the hand-off into that deeper body was read."""
    if isinstance(outcome, str):
        return ()
    return tuple(
        Step((GATHERED, made_in, at), GATHERED) for made_in, at in outcome if made_in == body
    )


def entered_position(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    entered: tuple[tuple[str, int], ...],
) -> tuple[Mapping[str, Any], int]:
    """Where a call's argument at `slot` is read when the call is inside a body a hand-off
    entered: at the call itself, or — while that argument is a parameter of the body the call
    is in, and the path records which call entered that body (`entered`, innermost first) — at
    that entering call's own argument, in ITS frame (review 2, C1; item 1's review, concern 6).
    So a helper called twice reads each call's own value. A stated call's `entered` comes from
    `Path.stated_by_frame`, a gathered call's from `Path.entered_into`."""
    for outer in entered:
        arguments = site["arguments"] or []
        argument = arguments[slot] if slot < len(arguments) else None
        if not isinstance(argument, Mapping) or argument.get("kind") != "parameter":
            break
        entering = index.calls.sites.get(outer)
        if entering is None:
            break
        # The body's parameter, as the slot of the entering call that fills it (R2).
        filled = index.code.argument_slot(
            outer[0], outer[1], str(site["caller"]), int(argument["value"])
        )
        if filled == UNFILLED:
            break
        site, slot = entering, filled
    return site, slot


def read_through_hand_off(
    index: ValueIndex, path: "Path", site: Mapping[str, Any], slot: int
) -> tuple[Mapping[str, Any], int] | None:
    """Where argument `slot` of a call `path` gathered is read (item 1's review, concern 6; the
    one rule both the options reader and the forward chain walk read, item 2 re-review): at the
    call itself where the path gathered it in no entered body; else at the argument the call
    that entered the body handed in (`entered_position`). Where the path entered the body more
    than once and the entries hand the call different arguments, which one this call ran with is
    not known: None, the argument unread. Entries handing it one stated value alike are one."""
    caller, ordinal = str(site["caller"]), int(str(site["ordinal"]))
    found: dict[tuple[str, str | None], tuple[Mapping[str, Any], int]] = {}
    for entered in path.entered_into(caller, ordinal) or ((),):
        at, at_slot = entered_position(index, site, slot, entered)
        arguments = at["arguments"] or []
        argument = arguments[at_slot] if at_slot < len(arguments) else None
        stated = (
            isinstance(argument, Mapping)
            and argument.get("kind") in STATED_KINDS
            and argument.get("source") is None
        )
        key = (
            json.dumps(argument, sort_keys=True, default=str),
            None if stated else f"{at['caller']}@{at['ordinal']}",
        )
        found.setdefault(key, (at, at_slot))
    return next(iter(found.values())) if len(found) == 1 else None


def combine(left: Trail, right: Trail) -> Trail | None:
    """The two paths as one, or None where they disagree — the coherence rule.

    Disagreement is per CONTEXT: two slots that both crossed out of `register` must have
    crossed through the same call. A context only one of them visited constrains nothing.
    """
    if not right:
        return left
    chosen = {step.context: step.label for step in left}
    visited = set(chosen)
    for step in right:
        if chosen.setdefault(step.context, step.label) != step.label:
            return None
    if not left:
        return right
    return left + tuple(step for step in right if step.context not in visited)


def passing(trail: Trail, site: tuple[str, int]) -> Trail:
    """`trail` with the stated call at `site` passed (`Path.passed`): one context per call,
    so two paths through one call agree and two calls never conflict."""
    step = Step((PASSED, *site), PASSED)
    return trail if step in trail else (*trail, step)


def trail_under(trail: Trail, symbol: str, writer: str | None, entry: Mapping[str, Any]) -> Trail:
    """`trail` with the write `entry` of `symbol` read through, where that write runs under
    tests of its own body (`Path.written_under`); `trail` itself where it runs under none."""
    guards = entry.get(GUARDS)
    if guards is None or writer is None:
        return trail
    step = Step((WRITTEN_UNDER, writer, str(guards)), f"{symbol}{A_WRITE}")
    return trail if step in trail else (*trail, step)


def an_arm_of_a_write(trail: Trail, callee: str) -> bool:
    """Whether `trail`, inside the last return of `callee` it read, read its value through a
    write of a name under a test (`trail_under`) or a plain write such a write replaces
    (`BindingWrites._replaced`): the arm of a field ruling R21 names, not a value a caller chose."""
    for step in reversed(trail):
        if step.context[0] == RETURN_OF and step.label.startswith(f"{callee} returns "):
            return False
        if step.context[0] == WRITTEN_UNDER and step.label.endswith((A_WRITE, NOT_AGAIN)):
            return True
    return False


def write_path(
    symbol: str, writer: str | None, entry: Mapping[str, Any], stated: str | None = None
) -> "Path | None":
    """The path of a reader that takes the write `entry` of `symbol` straight off
    `FieldWrites.constants`: the write under its tests (`Path.written_under`), None where it
    runs under none. `stated` is one more record of tests, in the facts' own spelling, that
    the reader states the value is taken under (a root setting's value is the root where the
    setting has that value); it is named first, as the outermost."""
    trail: Trail = ()
    if stated is not None and writer is not None:
        trail = (Step((WRITTEN_UNDER, writer, stated), f"{symbol} read as a condition"),)
    trail = trail_under(trail, symbol, writer, entry)
    return Path(trail) if trail else None


def path(trail: Trail) -> tuple[str, ...]:
    """The path a binding carries: the crossings, OUTERMOST FIRST. The walk discovers the
    nearest crossing first and the furthest last, so the record reads the way a reader
    follows it — from the call that started the chain down to the site in hand."""
    return tuple(step.label for step in reversed(trail))


def through_element(path: Trail, trail: Trail) -> bool:
    """Whether `path`, read on from `trail`, chose an element of a list or a tuple."""
    known = set(trail)
    return any(step.context[0] == ELEMENT_OF and step not in known for step in path)


def only(trail: Trail, answer: Answer) -> tuple[Reached, ...]:
    return ((trail, answer),)


def declared_as(type_: str, class_object: bool, arguments: tuple[str, ...]) -> Answer:
    """The answer a written type gives: an object of `type_`, or that class itself."""
    return Answer(
        kind=LITERAL,
        value=type_,
        literal_kind=SYMBOL,
        declared=True,
        class_object=class_object,
        arguments=arguments,
    )


def unresolved(reason: str) -> Answer:
    return Answer(kind=UNRESOLVED, reason=reason)
