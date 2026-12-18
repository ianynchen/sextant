"""Starts a value walk for a reader outside the walk."""

from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from functools import cached_property
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.value_index import (
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values.core import Walk
from sextant.application.resolve.values.guards import (
    truth_of,
)
from sextant.application.resolve.values.hand_offs import HandOffs, hand_offs
from sextant.application.resolve.values.paths import (
    Path,
    combine,
    entered_trail,
    path,
    unresolved,
)
from sextant.application.resolve.values.rows import (
    slots_of,
)
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    CALL as DUNDER_CALL,
)
from sextant.application.resolve.values.terms import (
    CALLER_OF,
    ELEMENT_OF,
    NOT_READABLE,
    PRODUCED,
    RESULT_RETURNS,
    TEST_OF,
    UNCHANGEABLE,
    WHEN,
    WRITTEN_UNDER,
    Binding,
    Counting,
    Identities,
    Producer,
    Window,
)
from sextant.application.resolve.values.terms import (
    VALUE as VALUE_POSITION,
)
from sextant.application.resolve.values.walking import VALUE, Reader
from sextant.domain.symbols import (
    bare_descriptor,
)

# One reader per kind, by the flags its callers pass (`Reader` says what each flag does). A set
# read from a catalog is filled in at the call: `replace(PRODUCER_OBJECT, declared=declared)`.
# `VALUE`, the value walk (`resolve_site`, `resolve_positions`, the hand-off reader), is
# `walking.VALUE`, `Walk`'s default.
# The call reader: what a CALL of the value runs (`Tests`, `recipes.recipe_values_for`).
CALL = Reader(functions=True)
# The object walk of `Objects._objects_walked`: which construction a receiver is.
OBJECT_WALK = Reader(which_object=True)
# The producer reader (`producers_of`, `producer_paths`), and its kinds below.
PRODUCER = Reader(parameters_apart=True)
PRODUCER_CALL = Reader(parameters_apart=True, functions=True)
PRODUCER_OBJECT = Reader(parameters_apart=True, which_object=True)
PRODUCER_CALLED_OBJECT = Reader(parameters_apart=True, functions=True, which_object=True)
# The type reader (`receiver_paths`): a receiver's TYPE, declared returns read.
TYPE = Reader(parameters_apart=True, functions=True, which_object=True, declared_types=True)
# The chain reader (`shapes.chains`, `scheduled_chain.schedules`): along receivers.
CHAIN = Reader(parameters_apart=True, along_receivers=True)


def resolve_site(
    index: ValueIndex,
    site: Mapping[str, Any],
    identities: "Identities" = (),
    branches: bool = True,
) -> list[Binding]:
    """Every slot of one call site, resolved per path (§1b).

    `site` NAMES the site — its `caller` and `ordinal` — and the walk resolves the
    PROJECTED row for that pair, whichever row was handed in. That is unconditional on
    purpose (fix round 2, 2026-09-23): this function is the front door, and requiring
    callers to project first would put the Critical back one level out, where a caller
    that hands a raw `call_sites` row for a compiler-emitted bridge call is answered with
    the bridge's receiver, its mask and its marker as though they were the callee's
    arguments. A rule every future caller has to remember is a cause left in place; this
    removes it. A row for a site the index does not hold — a caller's own synthesis —
    is resolved as handed in, since there is nothing to project it against.

    `identities` is §2's `identified_by` table — the MEANING half the walk cannot hold
    (`Identities` below says what it is and what the walk does with it). Empty is the
    walk as it was before Task 7: a producer nothing names answers with a reason.

    `branches` False answers a branch between literals `non_enumerable` rather than
    `narrowed` (`Reader.branches` says which reader needs that).

    Returns one `Binding` per coherent path, in a deterministic order (NFR-1): the first
    slot's paths drive the outer order, and each slot's answers arrive in the edge query's
    own ordering. An empty list means no path answers every slot at once, which is the
    M-1 ruling taken to its end — the combination a per-position walk would have invented
    is not a row here.
    """
    site = index.calls.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)

    def read(walk: Walk) -> list[tuple[Trail, dict[int | str, Answer]]]:
        combined: list[tuple[Trail, dict[int | str, Answer]]] = [((), {})]
        for slot in slots_of(site):
            reached = walk.at(site, slot)
            combined = [
                (merged, {**slots, slot: answer})
                for trail, slots in combined
                for path, answer in reached
                if (merged := combine(trail, path)) is not None
            ]
        return combined

    combined = _read_together(index, read, replace(VALUE, identities=identities, branches=branches))
    return [Binding(path=path(trail), slots=slots) for trail, slots in combined]


def _read_together[T](fold: ValueIndex, read: "Callable[[Walk], T]", reader: Reader) -> T:
    """`read` on a walk, and again on a walk that reads per class of the object the fields
    one execution of a method read two or more of on its own object, where the first walk
    found such (`Objects.own_read`)."""
    walk = Walk(fold, reader, deps=[])
    found = read(walk)
    together = walk.objects.read_together()
    if not together:
        return found
    return read(Walk(fold, reader, deps=[], together=together))


def resolve_positions(
    index: ValueIndex,
    positions: Mapping[str, tuple[Mapping[str, Any], int | str]],
    identities: "Identities" = (),
    within: "Path | None" = None,
    branches: bool = True,
) -> list[dict[str, Answer]]:
    """Slots of SEVERAL sites, resolved together on one coherent path.

    `resolve_site` is this function's one-site case: it combines the slots of a single call
    site and refuses any combination no single path reaches. The two values a caller needs
    are not always slots of one site, and when they are not, pairing them by anything other
    than the path is M-1's fabricated cross product under another name.

    **The case this exists for** (spec 2026-10-18 §4, measured on
    `yudao-spring-boot-starter-web`). A prefix declaration is a key and a predicate:

        pathPrefixes.put(api.getPrefix(),                       // the key, here
                clazz -> matcher.match(api.getController(),     // the pattern, THERE
                        clazz.getPackage().getName()));

    One `put` site is called twice with two different `api` objects, so the key resolves to
    `/admin-api` AND `/app-api`, and the pattern — a slot of a site inside the lambda body,
    a different method — to `**.controller.admin.**` AND `**.controller.app.**`. Four
    pairings exist and two of them are wrong. Both walks cross the same context on the way
    out (the two `new Api(…)` sites in `WebProperties#<init>`, reached through the sixth
    edge), so the coherence rule separates them exactly: the crossed pairs are refused and
    the two true ones survive. Measured, and the reason the per-site pairing the spec first
    wrote down is not enough — ruoyi has ONE `put` site, not one per prefix.

    `positions` is `{label: (site, slot)}` and the answers come back under those labels, one
    dict per coherent path, in a deterministic order (NFR-1): the first label's paths drive
    the outer order. A label whose position no path reaches at all yields no dict rather than
    an `unresolved` entry — the empty list is the M-1 ruling's own answer, as it is in
    `resolve_site`.

    `within` is a path another read took (`producer_paths`), and every answer here must
    agree with it: the positions are read as further steps of THAT path. A cron read where
    a trigger was built, within the path the trigger took to the call that scheduled it,
    is the cron of that one scheduling.

    `branches` is `resolve_site`'s.
    """
    return [
        answers
        for _, answers in resolve_positions_on_paths(index, positions, identities, within, branches)
    ]


def resolve_positions_on_paths(
    index: ValueIndex,
    positions: Mapping[str, tuple[Mapping[str, Any], int | str]],
    identities: "Identities" = (),
    within: "Path | None" = None,
    branches: bool = True,
) -> list[tuple["Path", dict[str, Answer]]]:
    """`resolve_positions`, each dict with the path it was read on, for a reader that reads
    another value later on that same path (`resolve_positions(..., within=)`): a router's
    held prefix and a route's verb list one factory call gives (plan 2026-11-08 Task 6).

    **A value read through a helper `within` entered on two calls is not read** (ruled
    2026-11-25, R6): the path holds the first call of that helper alone
    (`Path.entered_twice`), so a read that crosses out of it would be answered with the first
    call's value for both entries. It answers `not_readable`, for every reader (OI-558 is the
    exact answer, each entry with its own call)."""
    twice = within.entered_twice() if within is not None else frozenset()

    def read(walk: Walk) -> list[tuple[Trail, dict[str, Answer]]]:
        combined: list[tuple[Trail, dict[str, Answer]]] = [
            (within.trail if within is not None else (), {})
        ]
        for label, (named, slot) in positions.items():
            # Projected for the reason `resolve_site` states: a caller that hands in a raw
            # `call_sites` row for a bridge call is otherwise answered with the bridge's own
            # arguments.
            site = index.calls.sites.get((str(named["caller"]), int(str(named["ordinal"]))), named)
            reached = walk.at(site, slot)
            if twice:
                reached = tuple(
                    (path, unresolved(NOT_READABLE) if _crosses_out_of(path, twice) else answer)
                    for path, answer in reached
                )
            combined = [
                (merged, {**answers, label: answer})
                for trail, answers in combined
                for path, answer in reached
                if (merged := combine(trail, path)) is not None
            ]
        return combined

    combined = _read_together(index, read, replace(VALUE, identities=identities, branches=branches))
    entered = within.entered if within is not None else frozenset()
    return [(Path(trail, entered), answers) for trail, answers in combined]


def _crosses_out_of(trail: "Trail", callees: AbstractSet[str]) -> bool:
    """Whether a read's own path crossed out of one of `callees` to a caller of it."""
    return any(step.context[0] == CALLER_OF and step.context[1] in callees for step in trail)


def producers_of(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int | str,
    reader: Reader,
) -> tuple[Producer, ...]:
    """The calls that produced one slot of one site: one `Producer` per distinct end.

    `resolve_site` answers what a value IS. Some readers need the call that BUILT it
    instead, because what they read is that call's own arguments — a block argument, which
    is not a value (ruled 2026-09-22): this reader names the call, and the caller reads its
    block. So this is the same walk, with the same crossings and the same single distance
    rule (§0a) — locals, parameters, returns and bindings — and one more stop: a producing
    call whose `(owner, method)` is in `reader.declared`. Owners are spelled as the site's own
    `owner` column, as the identity table's are (`io/acme/Factory#`).

    **The stop comes before the call's body is read.** A declared call whose body is in this
    module is still where the path ends, since the caller asked for the call and not for
    what its body hands back. A construction is a call like any other: a declared `<init>`
    stops the path where the value walk would answer the constructed type.

    No identity table is applied: an `identified_by` entry says what a value MEANS, and a
    rendering of a client is not the client.

    **`reader.along_receivers` reads the whole CHAIN of declared calls instead** (Quartz spec
    2026-10-28 §3b). A builder is a chain — `cronSchedule(x).withMisfireHandling…()` — and
    its first call can be in another method than its last: a helper takes the builder as a
    parameter and calls one more step on it. So at a declared call the walk does not stop;
    it goes on through that call's RECEIVER, on the SAME path, and prepends the call to
    whatever the receiver reaches (`Producer.chain`). The path is what keeps the calling
    context: inside a helper the walk descended into, the helper's parameter is the argument
    at the call it came through, never every caller the helper has. And a branch whose every
    candidate is a declared call on one shared receiver passes through to that receiver
    (`Producers.passed_through`), marked `inexact`.

    **`reader.past_accessors` lets an ACCESSOR on the value past the `escapes` window** (Quartz fix
    rounds 2-3, 2026-10-29), for a reader whose whole question is WHICH CALL built the
    value: `jobDetail.getJobDataMap().put(k, v)` between `build()` and `scheduleJob` writes
    into the detail through the map it handed back, and that does not change which `build()`
    made it. `Windows._accessor` has the rule; the value is the type hierarchy it needs
    (`Dispatch.ancestors`). None, the default, keeps every call in the window — the right
    answer for a reader that reads the producer's ARGUMENTS as what the value holds, which a
    write through a returned view can change.

    **`reader.configuring` names the calls that return the object they were called on** (ruling 4,
    spec 2026-10-30), as `(owner, name, descriptor)` in the site's own spelling — the exact
    overload, since another overload of one name need not return its receiver. `tb = newTrigger();
    tb.withIdentity("x"); tb.build()` configures `tb` over three statements, and each such
    call is the same object handed back, so one made on the value between its producer and
    its use is not an `escapes`. The chain reader gathers each into `Producer.chain`, in
    ordinal order, after the chain of the call that produced the value, with what is called
    on its result in turn (`_Walk._configured_on`). A call after the use never joins: the
    window `Windows.through` reads is the same one.

    **A path that ends at a parameter names it** (Vert.x spec 2026-10-30 §3b):
    `Producer.parameter` is the `(method, index)` an `external` end reached where nothing in
    the module binds it. **`reader.stop_at_parameters_of` ends the walk at a parameter of a named
    method** instead of crossing to its callers, for a reader asking whether a value came
    from that parameter — a handler's context — rather than from where its callers got it.
    The stop is one set lookup per parameter crossing; empty, the default, stops nothing.

    **`reader.read_sites` names the calls the reader reads itself**, by `(method, ordinal)`: a call
    made on the value, or handed it, that the reader folds by its own words (the forward
    chain walk's declared steps) opens no `escapes` window. Empty, the default, keeps every
    call in the window.

    `reader` is a producer reader (`PRODUCER` and its kinds): `parameters_apart` is set, so two
    ends that differ only in the parameter an `external` answer ended at are two ends.

    `site` is projected first, for the reason `resolve_site` states. Identical ends are one
    record — two paths that reach the same call name the same call — and the record carries
    no path. The order is the walk's own (NFR-1).
    """
    assert reader.parameters_apart
    walk = Walk(index, reader, deps=[])
    site = index.calls.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)
    found: list[Producer] = []
    for _, answer in walk.at(site, slot):
        if answer.kind == PRODUCED:
            found.append(replace(answer.value, inexact=True) if answer.inexact else answer.value)
        elif answer.kind == UNRESOLVED:
            found.append(Producer(reason=answer.reason, parameter=answer.parameter))
        else:
            found.append(Producer(ended_at=answer))
    return tuple(dict.fromkeys(found))


def producer_paths(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int | str,
    reader: Reader,
    *,
    shared: Any = None,
    reads: set[Any] | None = None,
    deps: list[set[Any]] | None = None,
) -> tuple[tuple[Producer, Path], ...]:
    """`producers_of`, with the PATH each producer was reached by, one pair per distinct
    path — for a reader that goes on to read other positions on that same path.

    **A descent into a callee is written as the call that entered it.** The walk reaches
    a value a helper hands back by descending into the helper's return in the frame of the
    call it came through (`Producers.value`); a read that starts INSIDE that helper crosses out
    of it through its callers (`Parameters.parameter`). The two name one choice — which call
    ran the helper — so the path carries both spellings, and a later read within it
    (`resolve_positions(..., within=)`) reaching the helper's parameter agrees only with the
    call the descent came through. A path that descends into ONE helper on two different
    calls holds the first call's crossing alone (`entered_trail`, OI-537), so a read within it
    that crosses out of that helper is not read (`Path.entered_twice` names such helpers,
    `resolve_positions_on_paths` answers `not_readable`);
    the path records which steps were written for an entry (`Path.entered`), so a reader can
    tell two paths that differ only by the call of one helper from two paths through
    different callers (`Path.two_calls_of_one_helper`).

    **`reader.which_object` is for a reader asking "which object is this"** (Vert.x spec 2026-10-30
    §3c), the object reader's own switch (`Objects._objects`): a call made ON the value does not
    make it another object, so the `escapes` window does not apply — a router given its
    routes and then mounted is the router its producer made, routes and all. It ignores no
    call that hands back a DIFFERENT object: that object is the call's result, and a walk
    from it ends at that call, so the identity ends there. Off, the default, every reader
    keeps the window it had.

    `reader.functions` is for the reader asking what a CALL of the value runs (ruling R29, task 9a
    fix round 2): a function value (`lambda`) ends its path as a `symbol` literal naming the
    function's body, the way a JVM functional interface's method on a lambda reaches the
    lambda's body. Off, the default, a function value is a body and not a value (ruled
    2026-09-22), as every other reader has it.

    `reader.declared_sites` are stops by site, `(method, ordinal)`, beside `declared`'s by call: a
    call that makes an object its `(owner, name)` cannot name, as a `__call__` applying a
    group decorator makes a router (design 2026-11-06-reading-decorators §4).

    `reader.declared_types` is for the reader asking a receiver's TYPE (OI-324 part 2): a call's
    result is what its callee's body returns, path by path, and on a return path the body
    answers with no type, or for a callee with no body, the type the method declares it
    returns (`Answer.declared`). Off, the default, a declaration is never read as a value.

    `reads`, where handed a set, receives every part of the index the walk read that a binding
    round can change (`Walk.depends`), for a reader that keeps what it built on the answer.
    `deps` is the stack of a walk this one is started inside (`Walk._deps`): what this walk
    reads, that walk's position read."""
    assert reader.parameters_apart
    walk = Walk(
        index,
        reader,
        deps=deps if deps is not None else ([] if reads is None else [reads]),
        shared=shared,
    )
    site = index.calls.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)
    found: list[tuple[Producer, Path]] = []
    for trail, answer in walk.at(site, slot):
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


def decorators_passed(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[tuple[str, int], ...]:
    """The stated decorators a value at `site`'s argument `slot` passed through, nearest
    first, as `(method, ordinal)` of the call that made each (design
    2026-11-06-reading-decorators §3d): the calls `StatedValues.stated_value` goes through by
    `result_returns`, read by the same rule — an argument made by a `__call__` in this method
    whose receiver a `result_returns` call made, then that `__call__`'s own argument. Ends at
    the first value made any other way (the function itself, module code, a library call no
    value model states), which the value walk reads on its own."""
    return _stated_decorators(index, site, slot)[0]


def undecorated_maker(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[Mapping[str, Any], Mapping[str, Any]] | None:
    """The call that made the value the stated decorators at `site`'s argument `slot` were
    applied to (`decorators_passed`), where a call in this method made it, and the call that
    names it: the call itself, or, for a decorator applied with `__call__`, the call that made
    that decorator (`click/decorators#pass_context`). None where the value is the function
    itself or was not made by a call — for a reader naming in a detail what the walk ended at."""
    method = str(site["caller"])
    held = _stated_decorators(index, site, slot)[1]
    if held is None or held.get("source") is None or held.get("kind") == "lambda":
        return None
    made = index.edges.producers.get((method, int(str(held["source"]))))
    row = index.calls.sites.get((method, min(made))) if made else None
    if row is None:
        return None
    if row["name"] != DUNDER_CALL or row.get("owner") is not None:
        return row, row
    receiver = row.get("receiver")
    makers = (
        index.edges.producers.get((method, int(str(receiver)))) if receiver is not None else None
    )
    maker = index.calls.sites.get((method, min(makers))) if makers else None
    return None if maker is None else (row, maker)


def _stated_decorators(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[tuple[tuple[str, int], ...], Mapping[str, Any] | None]:
    """`decorators_passed`'s walk: the stated decorators, nearest first, and the argument it
    stopped at (None where there is none)."""
    method = str(site["caller"])
    statements = index.code.fold(StatedReturns)
    found: list[tuple[str, int]] = []
    arguments = site["arguments"] or []
    held = arguments[slot] if 0 <= slot < len(arguments) else None
    while held is not None and held.get("source") is not None and held.get("kind") != "lambda":
        made = index.edges.producers.get((method, int(str(held["source"]))))
        row = index.calls.sites.get((method, min(made))) if made else None
        if row is None or row["name"] != DUNDER_CALL or row.get("owner") is not None:
            break
        receiver = row.get("receiver")
        makers = (
            index.edges.producers.get((method, int(str(receiver))))
            if receiver is not None
            else None
        )
        maker = index.calls.sites.get((method, min(makers))) if makers else None
        applied = None if maker is None else statements.of(maker)
        if maker is None or applied is None or applied[0] != RESULT_RETURNS:
            break
        found.append((method, int(str(maker["ordinal"]))))
        at = argument_slot(row["arguments"] or [], applied[1])
        held = None if at is None or at == UNPACKED_SLOT else (row["arguments"] or [])[at]
    return tuple(found), held


class Tests:
    """Decides the tests a call or a write runs under, for a reader outside the walk
    (`registration_conditions`): one walk, kept for every test of one resolve pass."""

    def __init__(self, index: ValueIndex, identities: "Identities" = ()) -> None:
        self._walk = Walk(index, replace(CALL, identities=identities), deps=[])
        # Each written name by its bare symbol (`_symbol`), built when first asked.
        self._written: dict[str, str] | None = None

    def setting(self, name: str, when: str, method: str) -> bool | None:
        """Whether a test of `method` on the module name `name` (a bare field symbol: a
        setting, in the settings module of one environment) is true there, by the rule of
        every decided test (`Decided.decided`, rulings R2, R3 and R10 of 2026-11-25): where
        the walk gives the name exactly one written literal and nothing a deployment sets is
        in its chain (an environment read, a write a star import can replace). None where it
        is not decided, and for a name nothing writes."""
        symbol, judged = self._symbol(name), WHEN.get(when)
        if symbol is None or judged is None:
            return None
        self._walk.computes = 0
        found = self._walk.decided.decided(
            {"kind": "field", "symbol": symbol}, judged, method, (), ()
        )
        return found[0][1] if len(found) == 1 else None

    def setting_is(self, name: str, value: str, method: str) -> bool | None:
        """Whether the module name `name` is the written text `value` there (the root
        condition, ruled 2026-11-26), by the rule of `setting`: decided on exactly one written
        literal with nothing a deployment sets in its chain. None where it is not decided."""
        symbol = self._symbol(name)
        if symbol is None:
            return None
        self._walk.computes = 0
        reached = self._walk.entry(
            {"kind": "field", "symbol": symbol}, method, (TEST_OF, method), (), ()
        )
        if len(reached) != 1:
            return None
        path, answer = reached[0]
        if (
            any(step.context[0] in (ELEMENT_OF, WRITTEN_UNDER) for step in path)
            or truth_of(answer) is None
            or answer.kind != LITERAL
            or answer.literal_kind == SYMBOL
        ):
            return None
        return str(answer.value) == value

    def _symbol(self, name: str) -> str | None:
        """The written name whose bare symbol is `name`, built when first asked."""
        if self._written is None:
            index = self._walk._index
            self._written = {
                bare_descriptor(symbol): symbol
                for symbol in (*index.writes.constants, *index.writes.produced)
            }
        return self._written.get(name)

    def ran(
        self, method: str, guards: str, within: "Path | None"
    ) -> tuple[tuple["Path | None", tuple[int, ...]], ...]:
        """The paths on which what runs under `guards` (the tests of `method`'s body, as the
        facts write them) runs, read as further steps of `within`: each with the positions
        of the guards no rule decides on it. A path a guard is decided against is left out;
        `within` itself, with every position, where nothing is decided."""
        trail = within.trail if within is not None else ()
        entered = within.entered if within is not None else frozenset()
        self._walk.computes = 0
        return tuple(
            (within if path == trail else Path(path, entered), kept)
            for path, kept in self._walk.decided.tested(guards, method, trail, ())
        )


class HandOffReader:
    """What is done to a value OTHER than calls made on it (spec 2026-11-02 rules 1-3), as the
    value walk reads it (`Windows.handed_events`), for a reader that walks the calls made on it
    itself: the forward chain walk (`shapes.chain_walk`, review 3 re-review 2, C-2). One rule, not a
    second copy: a hand-off into a body this workspace read is that body's window over its
    parameter, by rule 9 there; one into code we do not have, or a call that reaches the value
    below an argument's top level or through a receiver the facts cannot name, is `escapes`.

    `configuring` gives the calls that configure the value, as the value walk takes them: inside
    an entered body, one of them is gathered and any other call on the parameter is `escapes`.
    It is asked, and the walk built, the first time a value has anything done to it, since
    most chains hand their value nowhere (GUIDELINES §8.7). One per chain run; it keeps each
    entered body's window it has read."""

    def __init__(
        self,
        index: ValueIndex,
        configuring: Callable[[], AbstractSet[tuple[str, str, str]]],
        counting: Counting = None,
    ) -> None:
        self._index = index
        self._configuring = configuring
        self._counting = counting
        self._walk: Walk | None = None

    @cached_property
    def _hand_offs(self) -> HandOffs:
        return hand_offs(self._index.code)

    def of(self, method: str, value: int, after: int) -> "list[tuple[int, tuple[Window, ...]]]":
        """Each thing done to `value` in `method` after the ordinal `after`, other than a call on
        it, in ordinal order: `(ordinal, outcomes)`, each outcome one path's choices and the
        configuring calls it gathered, `(method, ordinal)` in run order, or the reason it
        ended. Nothing for a value no hand-off can change (rule 3)."""
        key = (method, value)
        held_type = self._hand_offs.value_types.get(key)
        if (
            not self._hand_offs.handed.get(key)
            and not self._hand_offs.nested.get(key)
            and (held_type is None or not self._hand_offs.unread_receivers.get((method, held_type)))
        ) or held_type in UNCHANGEABLE:
            return []
        if self._walk is None:
            self._walk = Walk(
                self._index,
                replace(VALUE, configuring=frozenset(self._configuring()), counting=self._counting),
                deps=[],
            )
        events = self._walk.windows.handed_events(
            method, (VALUE_POSITION, value), lambda ordinal: ordinal > after
        )
        return [(ordinal, outcomes) for ordinal, outcomes, _ in sorted(events, key=lambda e: e[0])]
