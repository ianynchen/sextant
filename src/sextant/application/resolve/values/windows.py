"""Follows a value through the bodies it is handed to."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import cached_property
from typing import Any

from sextant.application.resolve.base.value_index import (
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Kept,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values import terms
from sextant.application.resolve.values.hand_offs import (
    HandOffs,
    hand_offs,
    stated_hand_offs,
    stated_hands,
)
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.paths import (
    combine,
    entered_through,
    gathered_steps,
    unresolved,
)
from sextant.application.resolve.values.rows import overload_of
from sextant.application.resolve.values.splits import Flow, unsure
from sextant.application.resolve.values.terms import (
    CYCLE,
    END_OF_BODY,
    ESCAPES,
    HANDED_TO,
    NON_ENUMERABLE,
    PARAMETER,
    PRODUCED,
    READ_CALLEES,
    STATED,
    UNCHANGEABLE,
    VALUE,
    Event,
    Frames,
    Position,
    Window,
)
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import returned_type, slot_of_type


class Windows:
    """Follows a value through the bodies it is handed to.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `CallIdentity`."""

    def __init__(self, walk: Walking, identity: CallIdentity) -> None:
        self._walk = walk
        self._identity = identity
        self._index = walk.index
        self._deps = walk.deps
        # `_touched_in`'s memo: the bodies read for what they do to a parameter.
        self._touched: Kept[tuple[str, int], str | None] = Kept()
        # Rule 9's split and proof, shared with the forward chain walk (`Flow`).
        self._flow = Flow(self._index)
        self._stated = stated_hand_offs(self._index.code)

    @cached_property
    def _hand_offs(self) -> HandOffs:
        """Asked at the first value whose window is read: most walks end at a literal before."""
        return hand_offs(self._index.code)

    @cached_property
    def _stated_hands(
        self,
    ) -> Mapping[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None]:
        """Asked at the first stated hand-off a value meets: it reads the hand-offs."""
        return stated_hands(self._index.code)

    def through(
        self, method: str, value: int, used_at: int | None, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """A value id, followed back — unless something got at it first.

        §1d's `escapes`: between the call that produced the value and the call that uses
        it, a call was made ON the value, and nothing in the facts says what it wrote.
        That is the shape `return_flow.py` records as "responses built by mutation" —
        `result.setFilename(x); return result;` — seen from the consuming end.

        **`used_at` may be unknown, and then the whole tail of the method counts** (fix
        round, 2026-09-23). A value reached through a callee's RETURN has no comparable use
        point — `method_returns.ordinal` numbers return instructions, not call sites — so
        nothing says which calls ran before the `return`. Skipping the check there answered
        the pre-mutation literal for exactly the shape the paragraph above names, one
        method along: `result.setFilename(x); return result;` read from the caller. So the
        class is refused instead — ANY call on the value after its producer — because
        answering a value that may have been mutated after the point it was read is the
        same defect as reading the wrong slot, and a miss is the acceptable half.

        **A value HANDED to another method is followed into it** (spec 2026-11-02 rules 1-3,
        replacing the narrowing that counted only calls ON the value). A call in the window
        that passes the value as an argument may change it as surely as a call on it, so a
        body this module has — or a library named in `extract_libraries` — is walked into
        and what it does to its parameter is judged by this same rule; code we do not have
        ends the path at `escapes`. `window` has the rules, and a `String`, a primitive or
        a boxed primitive parameter is not a hand-off at all, so a value logged and then used
        still resolves.

        **A CONSTRUCTOR is a producer, not a mutation** (review round 1). `produced_by` is
        read off `call_sites.result` and an `<init>` has none — D00 §5's "result is null
        for a void one" — so a constructed value has no producer ordinal at all here, and
        the window used to open before its own construction. Every `new Thing(x)` whose
        value is then used therefore answered `escapes` on the constructor itself. The
        construction is where the window opens, and `construction` is what finds it.

        **For a producer-identity reader, an ACCESSOR is not in the window** (Quartz fix
        rounds 2-3, 2026-10-29): a `producers_of` reader that sets `past_accessors` only.
        `_accessor` has the rule and why it is a reader's switch rather than the default.

        **Nor is a call that CONFIGURES the value** (ruling 4, spec 2026-10-30), for a reader
        that declares which calls do (`configuring`): `window` has the rule. A chain
        answered for the value gains those calls after its own — those a body it was handed
        to makes on it at the hand-off's place — so reading `tb.build()`'s receiver gives the
        chain `_along` puts `build` after.

        **Each path through the window is its own answer.** A hand-off whose call reaches
        two bodies is two paths, one per body, each recorded on the trail; they are never
        folded into one.
        """
        produced = self._index.edges.producers.get((method, value), ())
        constructed = construction(self._index, method, value)
        produced_at = min(produced) if produced else (-1 if constructed is None else constructed)
        return self._windowed(
            method, (VALUE, value), produced_at, used_at, (VALUE, method, value), trail, frames
        )

    def through_parameter(
        self,
        method: str,
        index: int,
        used_at: int | None,
        trail: Trail,
        frames: "Frames",
        on: frozenset[str] | None = None,
    ) -> tuple[Reached, ...]:
        """A parameter of `method`, read at `used_at` (None: a return, so the whole body) —
        followed out through `parameter`, unless something got at it first INSIDE `method`
        (fix round 1, C1). A parameter is produced when the method is entered, so its window
        runs from the entry to the use: in `send(o) { configure(o); create(vertx, o); }` the
        hand-off to `configure` is in it, as it would be had the caller made it. `on`: the
        classes of the object `method` runs on, where the path says them."""
        position = (PARAMETER, method, index, *(() if on is None else (on,)))
        return self._windowed(method, (PARAMETER, index), -1, used_at, position, trail, frames)

    def _windowed(
        self,
        method: str,
        held: tuple[str, int],
        after: int,
        used_at: int | None,
        position: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """`position` resolved once per path through `held`'s window, with that path's
        gathered calls appended to a chain answer, or the reason the path ended."""
        reached: list[Reached] = []
        windows = self.window(method, held, after, used_at)
        for steps, gathered in windows:
            if len(reached) > terms.PATH_CAP and not self._folds(reached, trail):
                # The cap counts the WHOLE path (review 3 re-review, m-B): each window keeps
                # under it, but the windows of the frames a path crosses multiply. Past it, one
                # answer, the parts unknown, the reason stated — and no more enumerated.
                return ((trail, unresolved(NON_ENUMERABLE)),)
            crossed = combine(trail, steps)
            if crossed is None:
                # This path already chose another body at one of these hand-offs.
                continue
            if isinstance(gathered, str):
                reached.extend(self._identities_past(gathered, position, crossed, frames))
                continue
            reached.extend(
                (path, replace(answer, inexact=True) if unsure(path) else answer)
                for path, answer in (
                    (
                        path,
                        replace(
                            answer,
                            value=replace(answer.value, chain=(*answer.value.chain, *gathered)),
                        ),
                    )
                    if gathered and answer.kind == PRODUCED and answer.value.chain
                    else (path, answer)
                    for path, answer in self._walk.resolve(position, crossed, frames)
                )
            )
        if len(reached) > terms.PATH_CAP and not self._folds(reached, trail):
            return ((trail, unresolved(NON_ENUMERABLE)),)
        return tuple(reached)

    def _folds(self, reached: list[Reached], trail: Trail) -> bool:
        """Makes `reached`, more paths than are kept, one for each different answer, and says
        whether that is what the value may be: few enough are left and each is known. For the
        reader that asks which classes a value can be, as a parameter's many callers are
        (`Parameters._folds`); no path says any more which call it came through."""
        if not self._walk.reader.declared_types:
            return False
        reached[:] = [(trail, answer) for answer in dict.fromkeys(one for _, one in reached)]
        return len(reached) <= terms.PATH_CAP and all(a.kind != UNRESOLVED for _, a in reached)

    def _identities_past(
        self, reason: str, position: Position, trail: Trail, frames: "Frames"
    ) -> list[Reached]:
        """A window path that ended at `reason` (`escapes`, `cycle`): the reason, except where
        the value IS a declaration the code names (rule 8, ruled by the user 2026-11-02:
        "identity is not content").

        **Which declaration a value is cannot be changed by anything done to it.** The JVM hands
        a callee a copy of the reference, so no hand-off and no call on the value can make the
        caller's variable another object; rules 1-3 are about an object's CONTENTS. A `symbol`
        answer is the walk saying the value IS a declaration (`DECLARATION_KINDS`: an enum
        constant, a class, the type a value was built from), never what an object holds, so
        each path's symbol answer stands and every other answer on the path is `reason`.
        apollo-portal's `doExecute(HttpMethod method, …)` runs `HttpMethod.GET.equals(method)`
        before `exchange(…, method, …)`: the verb is the constant each caller hands in.

        **Only `symbol`, not every literal.** A string or number answer may be an object's
        contents read through an identity arm — `new Name("x")` IS `"x"` until something
        changes it (`test_a_value_written_to_between_its_construction_and_its_use_escapes`)
        — and a `String` value no call can change already has an empty window (rule 3). One
        rule on the answer's kind, so no reader and no type is named."""
        found: list[Reached] = []
        other = False
        for path, answer in self._walk.resolve(position, trail, frames):
            if answer.kind == LITERAL and answer.literal_kind == SYMBOL:
                found.append((path, answer))
            else:
                other = True
        if other or not found:
            found.append((trail, unresolved(reason)))
        return found

    def window(
        self,
        method: str,
        held: tuple[str, int],
        after: int,
        used_at: int | None,
        in_body: bool = False,
    ) -> tuple[Window, ...]:
        """Every path through the window over `held` — a value id `(VALUE, id)` or a parameter
        `(PARAMETER, index)` of `method` — from after `after` to before `used_at` (None: to
        the end of the body). Each is the configuring calls it gathered, in the order they run,
        or the reason it ended.

        **A value nothing can change has an empty window** (rule 3, fix round 1 M1): a value
        whose own type is a primitive, `String` or a boxed primitive (`_type_of`) — no call on
        it and no hand-off of it can change it, whatever the parameter it is handed to is typed.

        **A call made ON the value** configures it, is an accessor, or ends the path at
        `escapes` (`_events`). So a body that only READS its parameter — `validate(o)` calling
        `o.getHost()` — is `escapes` for a reader that does not let accessors past, exactly as
        the same call written in the caller is.

        **A call the walk cannot follow ends the path at `escapes`** (rule 2, fix round 1): one
        reaching the value below the top level of an argument (an array element, a merge
        candidate — M3), and an instance call on the value's own type whose receiver the facts
        cannot name (M4: a parameter reassigned on a branch loses its id as a receiver; a call
        on `this` of the same type is read the same way, which can only err towards a miss).

        **A call that CONFIGURES the value returns the object it was called on** (ruling 4,
        spec 2026-10-30): the reader declared it so (`configuring`), and its result is the
        same object, so what is called on that result in the window is gathered too, under the
        same rule. The chain reader appends these to the chain of the call that produced the
        value (`through`); for every other reader they only stay out of `escapes`, since which
        call built the value is unchanged.

        **A call that HANDS the value on** (spec 2026-11-02 rule 1) is walked into
        (`_handed_to`): the calls the body makes on its parameter are judged by this rule, in
        their order, at the hand-off's place in this one; its own hand-offs are followed the
        same way. Several bodies at one call are several paths. A body that cannot be read
        (rule 2) ends the path at `escapes`.

        **A field write of the value ends the path at `escapes`** (rule 2) inside a body the
        value was handed to (`in_body`), whose window is the whole body — the fact carries no
        ordinal, so only there is a write known to be inside the window. In the method the
        walk started from it is not read: where the window ends at a use, a write may come
        after it, and where it runs to the end the value may be reached THROUGH that very
        write (`binding_writes`), which is its use, not a change. **Only as wide as D00 §5's
        `field_write`**: `this.f = p` and a static store. `holder.f = o`, `arr[0] = o` and a
        store from a parked local emit no fact, so such a body reads as storing nothing.

        **A recursion is `cycle`, even one that does nothing** (`entered_window`):
        `walk(Node n, Opts o) { for (c : n.kids) walk(c, o); }` answers `cycle`, not "nothing".

        **A call not on every path to the use SPLITS the path** (spec 2026-11-02 rule 9, the
        fact approved by the user that day): one path where it ran, one where it did not, the
        choice recorded on the trail (`SPLIT`) so two reads of one path agree on it. "Every
        path" is the use's `dominator` chain, or, where the window runs to the end of a body,
        `on_every_exit` — so a call inside a body the value was handed to splits the caller's
        path where it is not on every exit there (`_always`). A call made on a configuring
        call's result runs only where that call did. An event that changes nothing on any
        path (a capture the lambda does nothing with) is no split, and a field write in an
        entered body, which carries no ordinal, never splits. A side of the split the facts
        do not prove a run takes to the use (`_reaches_use`, ruled 2026-11-03) carries an
        `UNPROVEN` step, and `_windowed` makes its answers inexact.

        **Cost.** Each event multiplies the paths by the distinct outcomes it has, so *n*
        sequential hand-offs each reaching bodies that disagree give up to 2^*n* paths, each
        resolved on its own trail; bodies that agree are one path. A split is one more
        outcome, so *n* split calls give up to 2^*n* paths too; measured on the six pinned
        corpora and the five unpinned ones (rule 9), the worst window holds 4 split calls and
        5 paths (`yudao-module-infra`), and no published row moved. Entered windows are kept
        per walk (`_windows`). No bound is set, for the reason the module docstring gives for
        having none.

        The object reader (`which_object`) reads no window: no call changes which construction
        an object IS."""
        if self._walk.reader.which_object or self._type_of(method, held) in UNCHANGEABLE:
            return (((), ()),)
        return self._flow.paths(
            method,
            held,
            self._events(method, held, after, used_at, in_body),
            used_at,
            in_body,
            self._walk.reader.counting,
        )

    def _events(
        self,
        method: str,
        held: tuple[str, int],
        after: int,
        used_at: int | None,
        in_body: bool,
    ) -> list[tuple[int, tuple[Window, ...], int | None]]:
        """What happens to `held` in the window `window` reads, as `(ordinal, outcomes,
        parent)` in the order it happens: each outcome is one path's step — a gathered call, a
        reason, or one body's whole window — and `parent` the configuring call whose result a
        call is made on, None for a call on `held` itself."""
        inside = self._flow.inside(method, after, used_at)
        kind, key = held
        if kind == VALUE:
            on = self._index.calls.receivers.get((method, key), ())
            stored = (method, key) in self._index.writes.stored
        else:
            on = self._index.calls.parameter_receivers.get((method, key), ())
            stored = (method, key) in self._index.writes.stored_parameters
        events = self.handed_events(method, held, inside)
        for ordinal in on:
            if not inside(ordinal):
                continue
            if self._accessor((method, ordinal)):
                continue
            if (method, ordinal) in self._walk.reader.read_sites:
                continue
            row = self._index.calls.sites.get((method, ordinal))
            if row is None or overload_of(row) not in self._walk.reader.configuring:
                events.append((ordinal, (((), ESCAPES),), None))
                continue
            events.append((ordinal, (((), ((method, ordinal),)),), None))
            result = row.get("result")
            if result is not None:
                events.extend(
                    (later, outcomes, ordinal if parent is None else parent)
                    for later, outcomes, parent in self._events(
                        method, (VALUE, int(str(result))), ordinal, used_at, in_body
                    )
                )
        if stored and in_body:
            events.append((END_OF_BODY, (((), ESCAPES),), None))
        return sorted(events, key=lambda event: event[0])

    def handed_events(
        self, method: str, held: tuple[str, int], inside: Callable[[int], bool]
    ) -> list[Event]:
        """What `_events` reads other than the calls made ON `held`, at the ordinals `inside`
        keeps: a call that may change it and cannot be followed (`escapes`), and each hand-off
        of it, as the paths it takes (`_handed_to`)."""
        kind, key = held
        if kind == VALUE:
            handed = self._hand_offs.handed.get((method, key), ())
            nested = self._hand_offs.nested.get((method, key), ())
        else:
            handed = self._hand_offs.handed_parameters.get((method, key), ())
            nested = self._hand_offs.nested_parameters.get((method, key), ())
        held_type = self._type_of(method, held)
        unread = (
            ()
            if held_type is None
            else self._hand_offs.unread_receivers.get((method, held_type), ())
        )
        events: list[Event] = []
        # A call reaching the value below the top level of an argument (M3), and a call on a
        # receiver the facts cannot name, of the value's own type (M4): either may be what
        # changes it, and neither can be followed.
        for ordinal in (*nested, *unread):
            if not inside(ordinal):
                continue
            events.append((ordinal, (((), ESCAPES),), None))
        for ordinal, slot in handed:
            if not inside(ordinal) or (method, ordinal) in self._walk.reader.read_sites:
                continue
            events.append((ordinal, self._handed_to(method, ordinal, slot), None))
        return events

    def _handed_to(self, method: str, ordinal: int, slot: int) -> tuple[Window, ...]:
        """The paths a hand-off at `(method, ordinal)`, argument `slot`, takes: one step where
        a catalog states the call's effect at that argument (rule 7); else one body's
        window per callee `call_edges` resolves (rule 1), or `escapes` where there is none —
        code this module does not have — or where the call is through a type a lambda in this
        module implements, whose bodies `dispatch` does not list (fix round 1, M5). A `dynamic`
        site is a lambda's capture, read by `_captured`.

        Bodies that all do the same thing are one path; otherwise each path records which
        body it took (`HANDED_TO`), so two reads of one hand-off agree on the body."""
        row = self._index.calls.sites.get((method, ordinal))
        self._walk.depends((READ_CALLEES, (method, ordinal)))
        callees = self._index.call_edges.callees.get((method, ordinal), ())
        # Rule 7 (ruled by the user 2026-11-02): a call a catalog states the effect of is not
        # code we do not have, whatever its body. The statement says the parts it does not
        # bind stay as they were, so the path goes on, with the call written on it for the
        # reader of the part it binds (`Path.stated`).
        if row is not None and (*overload_of(row), slot) in self._stated:
            # Where the statement says the call hands the value on to a method the module
            # may implement (a listener), each such body is read as a lambda's capture is
            # (`_captured`): one that does anything to its parameter, or bodies that cannot
            # be listed, make the hand-off `escapes` (rule 2).
            stated = (*overload_of(row), slot)
            if stated in self._stated_hands:
                bodies = self._stated_hands[stated]
                if bodies is None:
                    return (((), ESCAPES),)
                for body, parameter in bodies:
                    touched = self._touched_in(body, parameter)
                    if touched is not None:
                        return (((), touched),)
            return (((Step((STATED, method, ordinal, slot), STATED),), ()),)
        if row is not None and row.get("invoke_kind") == "dynamic":
            return self._captured(method, ordinal, slot)
        if row is None or not callees:
            return (((), ESCAPES),)
        if str(row.get("owner")) in self._hand_offs.lambda_types:
            return (((), ESCAPES),)
        # A stated call inside the entered body records the call that ENTERED it (review 2,
        # C1): each call of one helper is its own execution, so a reader of what that stated
        # call was handed reads it through this hand-off, never through another call of the
        # helper (`Path.stated`).
        # So does each call the body itself gathered (concern 6): its arguments are read through
        # this hand-off.
        found = [
            (
                callee,
                entered_through((*steps, *gathered_steps(callee, outcome)), method, ordinal),
                outcome,
            )
            for callee in callees
            for steps, outcome in self._window_at(method, ordinal, callee, slot)
        ]
        alike = tuple(dict.fromkeys((steps, outcome) for _, steps, outcome in found))
        if len(alike) == 1:
            return alike
        context = (HANDED_TO, method, ordinal)
        return tuple(
            dict.fromkeys(
                (merged, outcome)
                for callee, steps, outcome in found
                if (merged := combine((Step(context, callee),), steps)) is not None
            )
        )

    def _window_at(self, method: str, ordinal: int, callee: str, slot: int) -> tuple[Window, ...]:
        """`entered_window` for the parameter of `callee` the argument at `slot` fills (R2:
        by name where the module's calls name arguments); `escapes` where it fills none that
        can be named, since then what the callee does with it is not read."""
        parameter = self._index.code.parameter_of(method, ordinal, callee, slot)
        if parameter is None:
            return (((), ESCAPES),)
        return self._walk.entered_window(callee, parameter)

    def _captured(self, method: str, ordinal: int, slot: int) -> tuple[Window, ...]:
        """A value handed to a `dynamic` site (spec 2026-11-02 rule 2 as amended in fix round
        1, M6): a lambda's capture. The capture fold (`value_index`, OI-150/OI-266) says which
        parameter of which body it lands on. A body that does NOTHING to that parameter — no
        call on it, no hand-off of it, no field write — cannot change the value, so the capture
        is no hand-off. A body that does anything is `escapes`, gathered or not: when the body
        runs is not known, so what it does cannot be placed in the window. A capture the fold
        does not map (a receiver `this`, a site with no body) is `escapes`."""
        mapped = self._index.edges.captured_as.get((method, ordinal, slot))
        if mapped is None:
            return (((), ESCAPES),)
        touched = self._touched_in(*mapped)
        if touched is not None:
            return (((), touched),)
        return (((), ()),)

    def _touched_in(self, body: str, parameter: int) -> str | None:
        """Whether a body that runs at a time the window cannot place — a lambda's, a
        listener's — does anything to its `parameter`: None where it does nothing, `escapes`
        where it does, and `cycle` where the walk is already reading that body for that
        parameter (review 2, M2: a listener that schedules the job it is handed is handed it
        again). Read once per walk, as `entered_window` is, and guarded the same way."""
        return self._touched.get(
            (body, parameter), self._deps, self._touching, body, parameter, cycle=(CYCLE,)
        )

    def _touching(self, body: str, parameter: int) -> tuple[str | None, bool]:
        """`_touched_in`'s reading of `body`."""
        events = self._events(body, (PARAMETER, parameter), -1, None, True)
        return (ESCAPES if events else None), True

    def _accessor(self, site_key: tuple[str, int]) -> bool:
        """Whether a call made ON a value is an accessor: it takes no argument and hands back
        an object of a type that is neither its owner nor one of the owner's supertypes.

        **What an accessor does NOT do is change which call produced the value — and that
        is all it is safe to say.** It does not follow that it writes nothing into the
        value: `getJobDataMap()` hands back a LIVE view, and `.put(k, v)` on it writes into
        the `JobDetail`; `list.listIterator().set(x)`, `map.keySet().remove(k)` and MyBatis
        `createCriteria()` write the same way. So whether a write through a returned view
        matters depends on the QUESTION, and this is a reader's switch like `branches` and
        `along_receivers`, never the default:

        * **which call built the value** (a `producers_of` reader that sets `past_accessors`: the
          Quartz job and trigger pairing, the `fluent` execute-join) — no write after the
          fact changes it, so the accessor is let past. RuoYi-Vue, NBlog and aurora all
          write `jobDetail.getJobDataMap().put(KEY, job)` between building the job and
          scheduling it, and each lost its job to the window before this.
        * **what the value holds** (`resolve_site`, its `identified_by` producers, and every
          `producers_of` reader that reads the producer's arguments as the value's content)
          — a write through a view can change it: `topics = Arrays.asList("a", "b");
          topics.listIterator().set("c"); subscribe(topics)` would publish `a`, `b` as
          exact. The window keeps refusing it.

        **Why each half of the rule is there**, for the reader that turns it on:

        * **No argument.** A call taking anything (`setFilename(x)`, `map.put(k, v)`) can
          write what its caller hands it, and stays in the window. A void call stays too
          (`touch()`, `clear()`): with no result it has nothing to be FOR but its effect.
        * **A result of another reference type.** A result of the owner's own type, or of
          one of its supertypes (an inherited fluent step, an erased self-type bound), may
          be the receiver itself — the fluent `builder.repeatForever()` — so the call may
          have REPLACED what the reader would pair. The supertypes are read off `ancestors`,
          which holds the types this workspace read; a jar owner's supertypes are not known
          and only the owner itself is excluded for one. A primitive result
          (`incrementAndGet()`) and an array are left in the window: `returned_type` names
          no type for either.
        """
        ancestors = self._walk.reader.past_accessors
        site = self._index.calls.sites.get(site_key)
        if ancestors is None or site is None or site.get("result") is None or site["arguments"]:
            return False
        descriptor = site.get("descriptor")
        returned = returned_type(str(descriptor)) if descriptor else None
        if returned is None or site.get("owner") is None:
            return False
        owner = str(site.get("owner"))
        seen = {owner}
        frontier = [owner]
        while frontier:
            for parent, _, _ in ancestors.get(frontier.pop(), ()):
                if parent not in seen:
                    seen.add(parent)
                    frontier.append(parent)
        return returned not in seen

    def identified_construction(self, argument: Mapping[str, Any], method: str) -> int | None:
        """The VALUE ID where this argument is one built here by a producer the identity
        table names, and None otherwise.

        The value id and not the construction's ordinal, because that is all the caller
        needs: it hands the id to `through`, which finds the construction again for the
        `escapes` window it has to compute anyway. None is the common answer and the one
        that keeps `entry`'s declaration branch exactly as it was: no `source`, no
        construction, or no entry claiming it. A constructor the producer reader declared
        claims it too, so that reader reaches the construction through `value` as well."""
        source = argument.get("source")
        if source is None:
            return None
        value = int(str(source))
        constructed = construction(self._index, method, value)
        if constructed is None:
            return None
        site = (method, constructed)
        if (
            self._identity.identified(site) is None
            and self._identity.declared_producer(site) is None
        ):
            return None
        return value

    def _type_of(self, method: str, held: tuple[str, int]) -> str | None:
        """`held`'s own type, in a descriptor's spelling, where the facts state it: what its
        producer is declared to return or the type a construction built, or a parameter's
        declared type."""
        kind, key = held
        if kind == VALUE:
            return self._hand_offs.value_types.get((method, key))
        declared = self._index.declared.parameter_types.get(method, ())
        erased = declared[key] if key < len(declared) else None
        return None if erased is None else slot_of_type(erased)


def construction(index: ValueIndex, method: str, value: int) -> int | None:
    """The ordinal of the call that CONSTRUCTED `value` in `method`, or None where
    nothing in this method did.

    The facts say it without this module naming a language's constructor spelling, and
    **it is an APPROXIMATION of one — stated as such, because it over-accepts and the
    size of that is measured** (review round 2). Three conjuncts:

    * **no `produced_by` edge.** A value a call handed back is that edge's business, and
      its earliest receiver-site is an ordinary call ON it (`x = foo(); x.bar()`).
      MEASURED: dropping this conjunct changes **0 of 98,454** ceiling positions across
      all 27 corpora, so it is a boundary against `produced_by` rather than something
      this estate exercises.
    * **the site is the EARLIEST the value is the receiver of.** Nothing can be invoked
      on a value before it exists, so if it was constructed here that call is first. A
      later one is a call on an already-built value and says nothing about what it is.
    * **that site produced no value of its own** — D00 §5's "result is null for a void
      one", which is why `produced_by` carries no edge for a construction and why
      `linked_constructor` has always joined an initialiser on `receiver` instead.

    **What the third conjunct excludes is a call that HANDS SOMETHING BACK, and that is
    narrower than "is an initialiser".** It is what stops a fabrication, found by
    measuring rather than by reading: without it,
    `session.createProducer(session.createQueue("raw-audit"))` — where `session` is a
    FIELD, so it has no producer edge either — made `createQueue` the "construction" of
    the SESSION, and the identity entry for `Session.createQueue` answered `raw-audit`
    as what the session is. A queue name published as the identity of a connection: a
    wrong answer at `resolved`, which is §7's one failure. `createQueue` hands back a
    `Queue`, so it is excluded.

    **A VOID ORDINARY METHOD is not excluded, and that is an open gap** (`OI-133`). A
    field- or parameter-held value whose first call happens to return nothing —
    a logger call, a cache clear, a repository delete, a void setter — is read here as a
    construction. MEASURED over all 27 corpora: of **3,283** values this rule names,
    **395 are not initialisers** (`clear` 159, `debug` 65, `info` 22, `remove`, `error`,
    `warn`, `delete`, `persist`, `save`, `convertAndSend`...). Nothing acts on them TODAY
    and the whole of why is the catalog side: every shipped non-initialiser identity
    entry has a non-null result at every site it matches in every corpus, and the one
    entry naming a setter matches no site at all. MEASURED both ways — answering only an
    initialiser here changes **0 of 98,454** ceiling positions, so neither an identity
    answer nor the `escapes` window below moves for any of the 395. The day a
    `channel_via` is hoisted onto a void sender or setter, it does: `OI-133` carries the
    demonstration and the measurement that closes it.
    """
    if index.edges.producers.get((method, value)):
        return None
    ordinals = index.calls.receivers.get((method, value), ())
    if not ordinals:
        return None
    site = index.calls.sites.get((method, min(ordinals)))
    return None if site is None or site.get("result") is not None else min(ordinals)
