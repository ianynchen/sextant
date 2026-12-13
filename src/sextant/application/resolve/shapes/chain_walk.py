"""Walks a chain forward from one site to its ends.

`terminal` marks *executability*, not the walk's end: captures keep folding
past it, exactly as a real WebClient chain's `bodyToMono` follows `retrieve`.
The walk only stops, and derives one endpoint per path that ever reached a
terminal, once no further row's `receiver` matches the current row's own
chain key — a constructor row's key is its `receiver` (its `result` is void,
checkpoint ruling CP-3), every other row's key is its own `result`. A chain
that never reaches a terminal derives nothing (D02 §4's "the true answer").
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.beans import UNREAD, BeanRef, Unresolved, injected_bean
from sextant.application.resolve.shapes.arguments import (
    _address_read,
    _string_value,
    _walked_channels,
    channels_of,
)
from sextant.application.resolve.shapes.chain_captures import (
    _fold,
    _fold_lambda_captures,
    _prefix_captures,
    _resolve_captures,
    _step_captures,
    _step_collects,
)
from sextant.application.resolve.shapes.chain_context import ChainEnd, _ChainContext
from sextant.application.resolve.shapes.chain_forks import (
    _configures,
    _gathered_site,
    _handed,
    _in_order,
    _Outcomes,
    _read_through,
    _unread,
    _unsure,
    _without_rule_9,
)
from sextant.application.resolve.shapes.chain_joins import (
    _continuations,
    _end_consumers,
    _executed_unread,
    _hold_executing_call,
    _reaches_terminal,
)
from sextant.application.resolve.shapes.chain_match import (
    _chain_key,
    _matching_root,
    _matching_step,
    _site_key,
)
from sextant.application.resolve.shapes.chain_words import (
    _BEAN_VIA,
    _CHANNEL_NAME_FIELDS,
    _COLLECTED,
    _CONTINUE,
    _FOLDS,
    _LINK_SENDER,
    _POISONED,
    _READS_LINK,
    _TRAIL,
    _UNPROVEN,
    _WIDTH,
)
from sextant.application.resolve.values import (
    EXTERNAL,
    NON_ENUMERABLE,
    NOT_READABLE,
    Path,
    split_sites,
)
from sextant.domain.symbols import bare_descriptor, method_descriptor


def _mark_reached(site: dict[str, Any], context: _ChainContext) -> None:
    """Records a terminal a deriving walk reached, so the walk back from a rootless terminal
    never starts there (`_walk_back`). A collecting walk derives nothing, so it records
    nothing."""
    if context.reached is not None and context.collect is None:
        context.reached.add(_site_key(site))


def _walk(
    site: dict[str, Any],
    captures: dict[str, Any],
    terminal: dict[str, Any] | None,
    context: _ChainContext,
) -> None:
    """Follows one row forward through its own chain key (CP-3), folding
    every branch's captures independently — "two rows may share a receiver"
    is exactly a fork, and each continuation derives on its own. Derivation
    happens only at a walk's true end (no row's `receiver` matches this row's
    own chain key), never merely on reaching a terminal, because captures
    still fold past it.

    **A void call on the value is a configuration of it, not a fork** (spec
    2026-09-21 §4, the bean-wired registration). `new Adapter(ops, "q");
    adapter.setOutputChannelName("c"); adapter.setTopic("t")` is three rows
    sharing one receiver, and the two setters return nothing (D00 §5:
    `result` null) — there is no value for a chain of their own to continue
    from, and reading them as two forks derived two rows each seeing one
    setter, so no chain could ever hold both halves of an address (§4's
    `compose:`) or a link beside a destination. So a row whose own chain key
    is None folds its captures into THIS chain, in ordinal order, and the walk
    goes on to the next sibling; only a row whose result is a value forks. A
    void row that is itself a terminal marks the chain executable as it did
    when it was walked as a branch of its own, and a chain whose siblings
    were all void derives once, at the end, with everything they folded —
    which for a chain that had one void sibling is exactly the row it always
    derived. `captures` is this branch's own dict (copied per fork by the
    caller), so folding into it in place is folding into the branch.

    `terminal` is the last site on this path that made the chain executable, None until
    one has; "derives" here means the end is recorded for `chain_ends` to yield."""
    if _reaches_terminal(site, context):
        terminal = site
        _mark_reached(site, context)
        _hold_executing_call(site, captures, context)
    # Spec 2026-09-21 §5: a value this row produced that a declared consumer
    # takes as an argument hands the chain on — the walk continues from the
    # consumer with these captures, and derivation belongs to the continued
    # chain's end, never to this one's. Tested at every row the walk reaches,
    # because the value handed on is whichever the consumer's argument names:
    # the root's own (`from(Kafka.messageDrivenChannelAdapter(cf, "t"))`), a
    # configuring call's result on it, or a `build()`.
    consumers = _continuations(site, captures, context)
    for consumer in consumers:
        for handed in _configured_for(site, consumer, captures, context):
            _continue(consumer, handed, context)
    chain_key = _chain_key(site)
    # A void ordinary call (`result` null, D00 §5) has nothing a following
    # row's `receiver` could ever really match — `None` is not a value id,
    # and treating it as one would pull in every static call in this caller
    # (their own `receiver` is `None` too) as spurious continuations. The
    # chain honestly ends here instead, exactly as it does when nothing
    # matches a real id.
    if chain_key is None:
        nexts: list[dict[str, Any]] = []
    else:
        # A constructor's own chain key IS its own `receiver` (CP-3), so
        # `by_receiver` — grouped by that same field — trivially contains the
        # constructor row itself wherever its key is looked up; excluded
        # here so a `<init>` root never chains into itself.
        nexts = [s for s in context.by_receiver.get(chain_key, []) if s is not site]
    forked, terminal = _fold_or_fork(nexts, captures, terminal, context, None, site)
    if forked or consumers:
        return
    # A collecting walk (spec 2026-09-21 §4's container hop) records every
    # chain end, terminal or not: a referenced bean's chain is that bean's
    # configuration, not a registration, and nothing marks it executable.
    if context.collect is not None:
        for variant in _forked(None, captures, (), context):
            context.collect.append(_without_rule_9(variant))
        return
    if terminal is None:
        return
    executing = _end_consumers(terminal, context)
    for send in _sends(terminal, executing, context):
        for variant in _forked(send, captures, (), context):
            context.ends.append(
                ChainEnd(
                    context.caller,
                    context.root,
                    terminal,
                    _without_rule_9(variant),
                    executing,
                    context.path,
                    context.inexact
                    or _unsure(variant, context)
                    or _executed_unread(terminal, context),
                    send,
                )
            )


def _sends(
    terminal: dict[str, Any], executing: Sequence[dict[str, Any]], context: _ChainContext
) -> list[dict[str, Any] | None]:
    """Where the chain's request is sent, of the calls that execute its built value
    (`executing`): the reference points the chain's end decides its folded calls against
    (`_forked`'s use), one end each.

    **A step always happens when it runs on every path to the call that SENDS the request**
    (ruled by the user 2026-11-05), not on every path to the method's exit. The request leaves
    at its executing call (Ktor's `HttpStatement(builder, client)`, Apache's `execute(p)`), so
    a call after it cannot change it, and an exit that does not reach the send (a coroutine's
    resume branch, an early `return`) holds no request. **One send, one window**
    (M9, ruled by the user 2026-11-05, option A): where one built value is sent from more than
    one place in this method, each send is measured on its own and is an end of its own, never
    merged at a common earlier point.

    **A send in another method is reached through this method's hand-off** (controller ruling
    I-1 of the fix review, applying the same ruling): `send(p)`, the call here that hands the
    value on toward the executing call (`_ChainContext.handed_toward`), is this method's
    reference, one end per such call.

    The method's exit stays the reference (`None`) only where there is no send and no hand-off
    in this method: a terminal reached by name (it executes itself, and steps fold past it, D02
    §4), a value that leaves this method by a return toward its send (the return is the use),
    and a send paired only by identity whose path names no call out of this method. It is also the
    reference for a reader that reads every executing call of one end itself
    (`pairs_every_send`, Quartz's `scheduleJob` pairings) where the value is sent from more than
    one place: that reader takes one end, as before."""
    found: list[dict[str, Any] | None] = []
    by_ordinal: dict[int, dict[str, Any]] | None = None
    for call in executing:
        if call["caller"] == context.caller:
            references: list[dict[str, Any] | None] = [call]
        else:
            if by_ordinal is None:
                by_ordinal = {int(site["ordinal"]): site for site in context.sites}
            toward = context.handed_toward.get((_site_key(terminal), _site_key(call)), (None,))
            references = [
                None if at is None or terminal["caller"] != context.caller else by_ordinal.get(at)
                for at in toward
            ]
        for reference in references:
            if not any(seen is reference for seen in found):
                found.append(reference)
    if len(found) > 1 and context.pairs_every_send:
        return [None]
    return found or [None]


def _fold_or_fork(
    nexts: list[dict[str, Any]],
    captures: dict[str, Any],
    terminal: dict[str, Any] | None,
    context: _ChainContext,
    parent: tuple[str, int] | None = None,
    producer: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    """`_walk`'s step over the rows called on one value, in ordinal order: each row that
    configures the value folds into `captures` in place, and each other row forks a walk of
    its own with a copy of `captures` as they stand when it is reached. Returns whether any
    row forked, and the chain's terminal after the in-place folds.

    A row configures the value when it is void (it has no result to continue from) or when
    it returns the object it was called on (`_configures`, ruling 4, spec 2026-10-30). The
    second kind has a result, and that result IS the value, so what is called on it folds
    here too, in place, before the next row on the value: `b.url(u).post(x);` configures
    `b` with both. A fork copies the captures where it is reached, so `b.url(a); r1 =
    b.build(); b.url(c); r2 = b.build()` gives r1 the address `a` and r2 the address `c`:
    configuration after a build never reaches the request already built.

    **A call folded in place is one the chain may not have run** (spec 2026-11-02 rule 9, the
    value walk's rule, `splits.Flow`): `if (x) b.setUri(u)` is folded here in ordinal order and
    LOGGED (`_FOLDS`); the next fork, or the chain's end, decides it (`_forked`), forking the
    chain where it is not on every path to that point.

    **A hand-off of the value** (`producer`'s, before the chain reaches its terminal) is read as
    the value walk reads it (rules 1 and 2, review 3 re-review 2, C-2; `_handed`): into a body
    we have, the calls it makes on its parameter fold here, at the hand-off's place, each path
    through the body its own; into code we do not have, every part a step sets is unknown on
    that path. Logged like a fold, so the next fork decides it by the same rule."""
    forked = False
    handed = _handed(producer, nexts, captures, context)
    for next_site, outcomes in _in_order(nexts, handed):
        if outcomes is not None:
            if terminal is not None:
                continue
            captures[_FOLDS] = (
                *captures.get(_FOLDS, ()),
                (next_site, parent, dict(captures), outcomes),
            )
            _apply(outcomes[0][1], captures, context, outcomes[0][0])
            continue
        if _chain_key(next_site) is None or _configures(next_site, context):
            captures[_FOLDS] = (
                *captures.get(_FOLDS, ()),
                (next_site, parent, dict(captures), None),
            )
            _fold_site(next_site, captures, context)
            if _reaches_terminal(next_site, context):
                terminal = next_site
                _mark_reached(next_site, context)
                _hold_executing_call(next_site, captures, context)
            same_object = _chain_key(next_site)
            if same_object is not None:
                # The value a configuring call returns may be handed on as it is (spec
                # 2026-09-21 §5): `handle(spec.topic("t"))`. Folded in place, the call is no
                # site `_walk` visits, so it is asked here, and a chain handed on ends here
                # as `_walk`'s does.
                handed_on = _continuations(next_site, captures, context)
                for consumer in handed_on:
                    for handed_captures in _configured_for(next_site, consumer, captures, context):
                        _continue(consumer, handed_captures, context)
                on_it = [s for s in context.by_receiver.get(same_object, []) if s is not next_site]
                forked_on_it, terminal = _fold_or_fork(
                    on_it, captures, terminal, context, _site_key(next_site), next_site
                )
                forked = forked or forked_on_it or bool(handed_on)
            continue
        forked = True
        for next_captures in _forked(next_site, captures, nexts, context, handed):
            _fold_site(next_site, next_captures, context)
            _walk(next_site, next_captures, terminal, context)
    return forked, terminal


def _apply(
    gathered: tuple[tuple[str, int], ...] | str,
    captures: dict[str, Any],
    context: _ChainContext,
    trail: Sequence[Any] = (),
) -> None:
    """One path's calls folded into `captures`, in place, each in its own frame — or, where the
    path ended at a reason (a hand-off into code we do not have, a `cycle`), every part a step
    of the catalog sets made unknown (rule 2: never "nothing happened").

    **A call gathered inside a body a hand-off entered reads its arguments through that
    hand-off** (item 2 review, C2; concern 6): `trail` is the path's, and where it names the
    call that entered the body (`paths.Path.entered_into`), a parameter argument of the call is
    read at the entering call's own argument, in its frame (`paths.entered_position`) — the one
    rule the options reader and the Quartz binder read. So `setU(b, "/one")` and `setU(b,
    "/two")` from two callers each set their own uri, never both each. A body entered twice on
    one path whose entries hand the call different arguments, so that which one this call ran
    with is not known, leaves what the call sets unread."""
    if isinstance(gathered, str):
        _fold(captures, dict.fromkeys(context.step_parts, _unread(gathered)))
        return
    path = Path(tuple(trail)) if trail else None
    for call in gathered:
        site, at = _gathered_site(*call, context)
        if path is not None:
            bound = _read_through(site, path, context)
            if bound is None:
                scratch: dict[str, Any] = {}
                _fold_site(site, scratch, at)
                _fold(
                    captures,
                    {
                        field: _unread(NON_ENUMERABLE)
                        for field in scratch
                        if not field.startswith("\x00")
                    },
                )
                continue
            site = bound
        _fold_site(site, captures, at)
        if _reaches_terminal(site, at):
            _hold_executing_call(site, captures, at)


def _forked(
    use: dict[str, Any] | None,
    captures: dict[str, Any],
    siblings: Sequence[dict[str, Any]],
    context: _ChainContext,
    handed: Sequence[tuple[dict[str, Any], _Outcomes]] = (),
) -> list[dict[str, Any]]:
    """The captures a chain carries on to `use` (a fork, a consumer it is handed to, the call
    that sends the chain's request at its end (`_sends`), or None: the chain's end with no such
    call, whose use is the method's exit), one per path: rule 9 (spec 2026-11-02),
    by the value walk's own enumeration (`splits.Flow.paths`), never a copy of it.

    Each call folded in place since the last fork (`_FOLDS`), and each hand-off of the value with
    the paths its body takes, is one event; a configuring call AFTER the use by ordinal that
    shares its `loop_group` (`siblings`), or a hand-off of the value there (`handed`), can run
    before a later run of the use, so it is one too. `Flow.paths` splits each event not on every path to the use, proves each side, makes a
    call on a configuring call's result run where that call did, collapses two or more counted
    splits, and caps the paths the chain holds (`_WIDTH`, with a walk back's). Each path's
    captures are rebuilt from those before the first event, folding what it gathered in order;
    a path that ended at a reason has every part its events set unknown (rule 2), its row
    `partial`. A fold that changed nothing is no split. Never a row dropped. The decisions are
    made once: each path carries on with no folds left to decide, and its choices on its trail
    (`_TRAIL`), counted by the value walk's rule (`_unsure`)."""
    folds = captures.get(_FOLDS, ())
    assert context.flow is not None
    flow = context.flow
    method = context.caller if use is None else str(use["caller"])
    used_at = None if use is None else int(use["ordinal"])
    inside = flow.inside(method, -1, used_at)
    base = {key: value for key, value in captures.items() if key != _FOLDS}
    # A fold that changed nothing (a void call no step names, which captures nothing) is no
    # split, as an event that changes nothing on any path is none in the value walk.
    after = [*(snapshot for _, _, snapshot, _ in folds[1:]), captures]
    events: list[tuple[int, _Outcomes, int | None]] = []
    # The use's window, as the value walk reads it (`Flow.inside`): a call folded in place after
    # the use by ordinal, outside its loop, runs only after it — `r = b.setUri("/b");
    # execute(b.build()); r.setUri("/c")` sends no request to `/c` (fix round 5, concern 1).
    outside = False
    for index, (site, parent, snapshot, outcomes) in enumerate(folds):
        if not inside(int(site["ordinal"])):
            outside = True
            continue
        if outcomes is None:
            changed = _without_rule_9(snapshot) != _without_rule_9(after[index])
            outcomes = (((), (_site_key(site),)),) if changed else (((), ()),)
        events.append((int(site["ordinal"]), outcomes, None if parent is None else parent[1]))
    events += [
        (int(site["ordinal"]), (((), (_site_key(site),)),), None)
        for site in siblings
        if used_at is not None
        and int(site["ordinal"]) > used_at
        and (_chain_key(site) is None or _configures(site, context))
        and inside(int(site["ordinal"]))
    ]
    # A hand-off of the value after the use in its loop is one more such call (review 3
    # re-review 3, N-2), read by the same `HandOffs` paths and the same `Flow.inside` test.
    events += [
        (int(site["ordinal"]), outcomes, None)
        for site, outcomes in handed
        if used_at is not None and int(site["ordinal"]) > used_at and inside(int(site["ordinal"]))
    ]
    if not events and not outside:
        return [base]
    held = captures.get(_WIDTH, 1)
    # The cap counts the WHOLE path, as the value walk's does (`_windowed`): every path this
    # chain split into at an earlier fork or across a continuation, and those of a walk back to
    # its root, whatever they set — the paths multiply whether or not a split counts.
    width = held * (1 if context.path is None else 2 ** split_sites(context.path))
    windows = flow.paths(method, None, events, used_at, use is None, context.counting, width)
    # Every event ran its first path, in place, and nothing was decided: the captures as folded.
    first = [outcomes[0] for _, outcomes, _ in events]
    if (
        not outside
        and all(not steps and not isinstance(gathered, str) for steps, gathered in first)
        and windows == (((), tuple(call for _, gathered in first for call in gathered)),)
    ):
        return [base]
    start = {key: value for key, value in folds[0][2].items() if key != _FOLDS} if folds else base
    variants: list[dict[str, Any]] = []
    for trail, gathered in windows:
        if isinstance(gathered, str):
            variant = dict(base)
            _fold(variant, dict.fromkeys(_parts_of(events, context), _unread(gathered)))
            variant[_UNPROVEN] = True
        else:
            variant = dict(start)
            _apply(gathered, variant, context, trail)
            if captures.get(_UNPROVEN):
                variant[_UNPROVEN] = True
        variant[_TRAIL] = (*captures.get(_TRAIL, ()), *trail)
        variant[_WIDTH] = held * len(windows)
        variants.append(variant)
    return variants


def _parts_of(
    events: Sequence[tuple[int, _Outcomes, int | None]], context: _ChainContext
) -> set[str]:
    """Every part the events' paths could set: what each gathered call folds, and every part a
    step sets for a path that ends at a reason — what a path past the cap leaves unread."""
    parts: set[str] = set()
    for _, outcomes, _ in events:
        for _, gathered in outcomes:
            if isinstance(gathered, str):
                parts.update(context.step_parts)
                continue
            scratch: dict[str, Any] = {}
            _apply(gathered, scratch, context)
            parts.update(field for field in scratch if not field.startswith("\x00"))
    return parts


def _configured_for(
    site: dict[str, Any],
    consumer: dict[str, Any],
    captures: dict[str, Any],
    context: _ChainContext,
) -> list[dict[str, Any]]:
    """What `site`'s value carries when `consumer` takes it (ruling 4, spec 2026-10-30): a
    copy of `captures` with each call on that value made before `consumer` that configures
    it folded in, in ordinal order, with what is called on a configuring call's own result,
    which is the value again. A call configures the value as `_fold_or_fork` says: it is void,
    or it returns the object it was called on. So `spec = sink(t); spec.topic("x");
    handle(spec)` hands `handle` the topic; a call made after `consumer` never reaches it.

    One set of captures per path, as `_forked` decides them with `consumer` as the use (rule
    9): a configuring call on one branch is handed on with it and without it. A hand-off of the
    value before `consumer` folds what its body does, as `_fold_or_fork` reads it (C-2)."""
    handed = dict(captures)
    visited: set[Any] = set()

    def fold(producer: dict[str, Any], parent: tuple[str, int] | None) -> None:
        value = _chain_key(producer)
        if value is None or value in visited:
            return
        visited.add(value)
        calls = context.by_receiver.get(value, [])
        for call, outcomes in _in_order(calls, _handed(producer, calls, handed, context)):
            if call is site or call is consumer:
                continue
            if int(call["ordinal"]) >= int(consumer["ordinal"]):
                continue
            if outcomes is not None:
                handed[_FOLDS] = (*handed.get(_FOLDS, ()), (call, parent, dict(handed), outcomes))
                _apply(outcomes[0][1], handed, context, outcomes[0][0])
            elif _chain_key(call) is None or _configures(call, context):
                handed[_FOLDS] = (*handed.get(_FOLDS, ()), (call, parent, dict(handed), None))
                _fold_site(call, handed, context)
                fold(call, _site_key(call))

    fold(site, None)
    return _forked(consumer, handed, (), context)


def _continue(consumer: dict[str, Any], captures: dict[str, Any], context: _ChainContext) -> None:
    """Continues the walk from `consumer` (spec 2026-09-21 §5): its own
    receiver ancestry first — `from("ch")` before `handle(sinkSpec)`, roots
    included — then the handed-on chain's captures on top (a poison the
    prefix set stays, `_fold`'s rule), then the consumer's own step, and on
    along its result chain, executable from here: the consumer IS the
    terminal, so a flow needs no `get()` declared to derive. The handed-on
    chain's `_CONTINUE` does not travel — the continued chain ends where it
    ends, unless the consumer's own step hands it on again."""
    continued = _prefix_captures(consumer, context, context.roots)
    _fold(continued, {field: value for field, value in captures.items() if field != _CONTINUE})
    _fold_bean_captures(continued, context)
    _fold_site(consumer, continued, context)
    _walk(consumer, continued, terminal=consumer, context=context)


def _fold_site(site: dict[str, Any], captures: dict[str, Any], context: _ChainContext) -> None:
    """Folds what one row the walk reached contributes into `captures`, in
    place: the captures and collected entries of the step it matches, or —
    where it matches none and its owner is one `undeclared_steps` names —
    the catalog's poisons for an unknown member (spec 2026-09-21 §5: an
    undeclared member of a flow definition is a `divert`). A terminal is a
    declared word too, so a terminal-named row on a listed owner poisons
    nothing. Every other unmatched row passes through uncaptured (D02
    §4)."""
    step = _matching_step(site, context.steps)
    if step is None:
        if site["owner"] in context.undeclared_owners and not _reaches_terminal(site, context):
            _fold(captures, dict.fromkeys(context.undeclared_poisons, _POISONED))
        return
    # Last wins (D02 §4): a repeated step overwrites its own earlier
    # capture here, in visitation order, with no extra bookkeeping.
    # `site`'s own arguments are what a `when` guard (D02 §2's
    # `fluent` style) reads, so the guard is evaluated here, in
    # `_resolve_captures`'s caller, rather than inside it.
    folded = _step_captures(step, site)
    # Spec 2026-09-21 §5 and fix round 1 (finding 3): a link's meaning depends
    # on where it sits. A handler captured AFTER a link the chain holds READS
    # the linked channel (the DSL subscribes the next endpoint to it —
    # `_READS_LINK` keeps the link's value, readable or not, because an
    # unreadable link before the handler still means the handler reads
    # SOMETHING other than the wire or the source); a link captured AFTER a
    # handler is that handler's OUTPUT channel (`_LINK_SENDER` holds it) and
    # leaves what the handler read untouched.
    if "channel_link" in folded:
        if "handler" in captures:
            captures[_LINK_SENDER] = captures["handler"]
        else:
            captures.pop(_LINK_SENDER, None)
    elif "handler" in folded and "channel_link" in captures:
        captures[_READS_LINK] = captures["channel_link"]
    _fold(captures, folded, step["repeats"])
    if step["continue_via"] is not None:
        captures[_CONTINUE] = step["continue_via"]
    # F5 §6.2 (W29): a `collects` step ACCUMULATES instead, because the thing it
    # reads is repeatable — a request may carry any number of headers, and
    # last-wins would keep only the final one and silently claim it was the only
    # one. Appended to a tuple rather than a list so each branch of a fork gets
    # its own value by copy, exactly as `dict(captures)` in `_walk` gives each
    # branch its own captures.
    collected = _step_collects(step, site)
    if collected:
        previous = captures.get(_COLLECTED) or ()
        captures[_COLLECTED] = (*previous, *collected)
    # `OI-73`: a step whose captured argument IS a lambda takes its captures from
    # the lambda's own body. `uri(b -> b.path("/x").queryParam("q", term).build())`
    # is the idiomatic way to build a URL with query parameters, and the address
    # is the row's identity — without this the row derives with `path` NULL and a
    # real outbound call has no address at all.
    _fold_lambda_captures(captures, context)
    # Spec 2026-09-21 §4: a step whose captured argument is a BEAN reference
    # takes its value from the bean — its name, or the captures of its own
    # chain — resolved here, where the step folded, so a later setter's
    # literal overrides it exactly as it overrides any earlier capture.
    _fold_bean_captures(captures, context)


def _fold_bean_captures(captures: dict[str, Any], context: _ChainContext) -> None:
    """Replaces every captured value that is a bean REFERENCE (`_resolve_captures`'
    `bean_via` marker) with what the bean answers, in place (spec 2026-09-21
    §3a, §4): on `channel_link`, the bean's NAME as a string argument — the
    channel it is registered under, which is what a `read_by` edge names too;
    on any other field, the value the bean's own chain captured under that
    field (`_bean_chain_capture` — the container hop). A reference nothing
    resolves reads as the compiler's own `unresolved` kind, with the reason,
    which every downstream reader already answers as a read failure — and NOT
    as `_POISONED`: a bean the fold could not name is this setter's own
    failure, and a later `setOutputChannelName("x")` is the setter the
    framework honours, so it must be free to override it.

    One hop only: in the collecting context (`beans` None) a reference is not
    followed — the field is `_POISONED` there — and a container built in a
    third bean is unresolved (§4)."""
    for field, value in list(captures.items()):
        if not isinstance(value, dict) or value.get("kind") != _BEAN_VIA:
            continue
        if context.beans is None:
            # The second hop (§4): a statement about the chain, not a read
            # failure a later setter lifts — the container's own destination
            # lives in a third bean this walk does not reach.
            captures[field] = _POISONED
            continue
        if value.get("caller") != context.caller:
            # A parameter index inside a lambda body is into the LAMBDA's signature.
            captures[field] = _unresolved_bean(NOT_READABLE)
            continue
        bean = _bean_reference(value.get("argument"), context)
        if bean is None:
            captures[field] = _unresolved_bean(NOT_READABLE)
        elif isinstance(bean, Unresolved):
            captures[field] = _unresolved_bean(_BEAN_REASONS[bean.reason])
        elif field in _CHANNEL_NAME_FIELDS:
            captures[field] = {"kind": "string", "value": bean.name}
        else:
            captures[field] = _bean_chain_capture(bean, field, context)


# Why the bean table did not name one bean, as the value walk's reason (ruling 2026-11-05: one
# reason list, `terms.REASONS`). `none`: no recipe of the module answers, so the container
# makes the value — what the walk answers for a container-filled parameter with no recipe.
# `UNREAD`: the one candidate's hierarchy goes into code that is not scanned.
_BEAN_REASONS = {"none": EXTERNAL, "ambiguous": NON_ENUMERABLE, UNREAD: EXTERNAL}


def _unresolved_bean(reason: str) -> dict[str, Any]:
    """The compiler's own `unresolved` shape (`_UNRESOLVED_ARGUMENT`), with one of
    the value walk's reasons — a fresh mapping, so `_fold` overwrites it as it does
    any read failure that is not a catalog poison."""
    return {"kind": "unresolved", "reason": reason}


def _bean_reference(
    argument: dict[str, Any] | None, context: _ChainContext
) -> BeanRef | Unresolved | None:
    """The bean one argument names (spec 2026-09-21 §3a), by the two shapes a
    reference takes in a factory method: the caller's own injected parameter —
    `{kind: parameter, value: i}`, read off the declared signature for its
    erased type, name and qualifier — or the RESULT of a direct call, in this
    same caller, to a declaring method (`bean_called`; the call's target joined
    to its symbol through `method_descriptor`, the same arithmetic every
    caller-to-callee join uses). Anything else — a field, a literal, a call to
    a method that declares no bean — is None: the code is there and this fold
    does not follow it. Only ever called with a bean table in hand
    (`_fold_bean_captures` answers the collecting context's case before
    reaching here); a context without one resolves nothing."""
    if context.beans is None or argument is None:
        return None
    if argument.get("kind") == "parameter" and isinstance(argument.get("value"), int):
        return injected_bean(
            context.beans,
            context.caller,
            context.facts.caller_parameters,
            int(argument["value"]),
            context.catalog.bean_model,
        )
    source = argument.get("source")
    if source is None:
        return None
    producer = next((site for site in context.sites if _chain_key(site) == source), None)
    if producer is None or producer.get("owner") is None or producer.get("descriptor") is None:
        return None
    bare = method_descriptor(
        str(producer["owner"]), str(producer["name"]), str(producer["descriptor"])
    )
    full = context.method_symbols.get(bare)
    return context.beans.bean_called(full) if full is not None else None


def _bean_chain_capture(bean: BeanRef, field: str, context: _ChainContext) -> Any:
    """What a referenced bean's own chain captured under `field` (spec
    2026-09-21 §4's container hop): the bean's declaring method's sites,
    walked from each `beans:` root they hold with a fresh capture dict and a
    COLLECTING context — the same walk, the same steps and poisons, recording
    each chain end's captures instead of deriving — and the value under
    `field` where every end that captured one agrees. No declaring method, no
    root in it, no end capturing the field, or two ends disagreeing, is the
    `unresolved` kind with the reason: the adapter's destination is then unread
    (`path` NULL), never guessed from one of several containers' queues."""
    if bean.method is None:
        # A channel the container makes under its name: no code of the module builds it.
        return _unresolved_bean(EXTERNAL)
    sites = context.by_caller.get(bare_descriptor(bean.method), [])
    by_receiver: dict[Any, list[dict[str, Any]]] = {}
    for site in sites:
        by_receiver.setdefault(site["receiver"], []).append(site)
    collected: list[dict[str, Any]] = []
    collecting = replace(
        context,
        caller=bean.method,
        sites=sites,
        by_receiver=by_receiver,
        facts=replace(
            context.facts,
            caller_call_sites=sites,
            caller_parameters=context.all_parameters.get(bean.method, ()),
        ),
        beans=None,
        collect=collected,
    )
    for site in sites:
        root = _matching_root(site, context.bean_roots)
        if root is None:
            continue
        captures = {
            **_prefix_captures(site, collecting),
            **_resolve_captures(root["captures"], site),
        }
        _fold_bean_captures(captures, collecting)
        _walk(site, captures, terminal=None, context=collecting)
    values = [_literal_of(field, end, collecting) for end in collected if field in end]
    if not values:
        # No chain, or no end captured the field: the code is there, and the setters that set
        # a field are an open set, so "nothing sets it" is not proven.
        return _unresolved_bean(NOT_READABLE)
    if any(value != values[0] for value in values[1:]):
        return _unresolved_bean(NON_ENUMERABLE)
    return values[0]


def _literal_of(field: str, end: dict[str, Any], context: _ChainContext) -> Any:
    """What one chain end of a referenced bean captured under `field`, READ IN
    THAT BEAN'S OWN METHOD (fix round 1, finding 1) and handed back as a
    literal-shaped argument carrying no value id: value ids are per method
    (D00 §5), so a `source` the container's chain captured must never reach
    the adapter's `derive`, where the field ladder's getter join and the
    `channel_via` ladder would search the ADAPTER method's sites for it — a
    same-numbered value there is unrelated, and reading it fabricates.

    So the read `derive` would do runs here, against the collecting
    context's own facts: the field ladder (`_address_read`), then for a
    destination the array read and the end's own `channel_via` ladder,
    exactly as `derive` orders them. The answer is a `string`, an `array`
    whose elements are strings (an unreadable element stays an `unresolved`
    element, so the adapter's read degrades as `channels_of` always has), a
    catalog poison as itself, or `unresolved`."""
    value = end[field]
    if value is _POISONED:
        return _POISONED
    argument = _address_read(value, context)
    if field != "channel":
        text = _string_value(argument)
        return (
            {"kind": "string", "value": text}
            if text is not None
            else _unresolved_bean(NOT_READABLE)
        )
    found: Sequence[tuple[str | None, str | None, str]] = channels_of(argument)
    forms = end.get("channel_via") or []
    if found[0][2] != "resolved" and forms:
        # **The backward walk, in the COLLECTING context** (spec §2b, Task 9) — and the
        # context is the whole point of this function. `_captured_at` stamped the capture
        # with the site it was read at, which is a site of the method that COLLECTED it, so
        # the position resolved here is that method's and never the adapter's. Resolving it
        # in the adapter's context would read a same-numbered value of an unrelated method
        # and publish it as a destination; `test_a_same_numbered_value_in_the_ADAPTERS_
        # method_is_not_the_containers_queue` is the guard, and it was written before this
        # line changed for exactly that reason.
        found = _walked_channels(argument, context, forms) or found
    elements = [
        {"kind": "string", "value": path}
        if resolution == "resolved" and path is not None
        else _unresolved_bean(NOT_READABLE)
        for _, path, resolution in found
    ]
    return elements[0] if len(elements) == 1 else {"kind": "array", "elements": elements}
