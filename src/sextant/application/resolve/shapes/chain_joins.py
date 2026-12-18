"""Finds the calls that execute or continue a chain's built value."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.chain_context import ChainContext
from sextant.application.resolve.shapes.chain_entries import ChainWords, JoinFilter
from sextant.application.resolve.shapes.chain_match import (
    chain_key_of,
    matching_root,
    matching_step,
    site_key,
)
from sextant.application.resolve.shapes.chain_words import CONTINUE, EXECUTED_BY
from sextant.application.resolve.values import (
    CYCLE,
    ESCAPES,
    PRODUCER,
    PRODUCER_OBJECT,
    Path,
    Producer,
    producer_paths,
    producers_of,
)


def declared_use(site: dict[str, Any], captures: dict[str, Any], context: ChainContext) -> bool:
    """Whether a call the chain's value is handed to is one the catalog itself reads — a root, a
    step, a terminal, or a consumer one of its joins declares — so the walk reads it by the
    catalog's words, never as a hand-off."""
    if matching_step(site, context.words.steps) is not None:
        return True
    if matching_root(site, context.words.roots) is not None:
        return True
    terminals = context.words.terminals
    name = str(site["name"])
    if name in terminals.names or name in terminals.via_argument:
        return True
    filters = [join for join in terminals.via_argument.values() if join is not None]
    declared = captures.get(CONTINUE)
    if isinstance(declared, JoinFilter):
        filters.append(declared)
    return any(_joins(site, join) for join in filters)


def hold_executing_call(
    site: dict[str, Any], captures: dict[str, Any], context: ChainContext
) -> None:
    """The call that executes `site`'s built value, held in `captures` under
    `EXECUTED_BY` for the chain's consumer — Ktor's `HttpStatement(builder, client)`,
    whose `client` argument `fluent` reads (`_client_of`). Only where exactly one call
    executes the value: a request handed to two would have two clients, and which one a
    row means is not known. That holds across methods too — a helper's request sent from
    two methods is two clients — and one executing call in another method is read in its
    own frame, since `_client_of` stamps the argument with that call's own site."""
    name = str(site["name"])
    if name not in context.words.terminals.via_argument:
        return
    executing = _executing_calls(site, context)
    if len(executing) != 1:
        return
    captures[EXECUTED_BY] = executing[0]


def continuations(
    site: dict[str, Any], captures: dict[str, Any], context: ChainContext
) -> list[dict[str, Any]]:
    """The consumers that continue the chain from `site` (spec 2026-09-21 §5):
    every row in this caller taking `site`'s own chain key as an argument
    that matches a continuing join — the one the chain's root or a step
    declared (`via_argument_of … continue: true`, riding in `captures`), or
    the one a `terminal` entry of `site`'s own name declared (`build`'s
    `terminal_via_argument … continue: true`). Empty for every chain of
    every catalog that spells neither."""
    filters: list[JoinFilter] = []
    declared = captures.get(CONTINUE)
    if isinstance(declared, JoinFilter):
        filters.append(declared)
    terminal = context.words.terminals.via_argument.get(str(site["name"]))
    if terminal is not None and terminal.continues:
        filters.append(terminal)
    found: list[dict[str, Any]] = []
    for join_filter in filters:
        for consumer in _consumers(site, context.sites, join_filter):
            if all(consumer is not seen for seen in found):
                found.append(consumer)
    return found


def reaches_terminal(site: dict[str, Any], context: ChainContext) -> bool:
    """Whether `site` makes its chain executable: a plain terminal by name, or
    a `terminal_via_argument` one whose built value some executing call
    actually consumes — in this caller, or across returns and parameters
    (`_executing_calls`)."""
    name = str(site["name"])
    terminals = context.words.terminals
    return name in terminals.names or (
        name in terminals.via_argument and _has_execute_join(site, context)
    )


def _has_execute_join(site: dict[str, Any], context: ChainContext) -> bool:
    """Whether some executing call consumes `site`'s built value (`_executing_calls`).

    Within the method, that is a row carrying an argument whose
    `source` names `site`'s own `result` — the OkHttp `build()` → `newCall()`
    split, joined through D00 §5's `arguments[].source` rather than through
    `receiver`/`result` chaining, because `newCall`'s own receiver is the
    client, not the request builder. The join filter, when the catalog
    declared one, additionally requires the joining row itself to be that
    exact owner+method — otherwise any consumer of the built value (a log
    statement, an equality check) would count as executing it.

    The value joined on is the row's CHAIN KEY (CP-3), not its `result`: a
    constructor's `result` is void and the constructed value's id is its
    `receiver`, which is what `execute`'s argument `source` names when the
    request is `new HttpPost("…")` handed straight over with no `build()`
    between — the Apache constructor form, a `<init>` root that is itself the
    terminal (A2 Task 8 fix round 1; reading `result` here made every such
    chain derive nothing). `walk` and `linked_constructor` already key a
    constructor the same way."""
    return bool(_executing_calls(site, context))


def end_consumers(
    terminal: dict[str, Any] | None, context: ChainContext
) -> tuple[dict[str, Any], ...]:
    """`ChainEnd.consumers`: the executing calls of the terminal a chain reached, or none
    where it reached none or reached it by name alone (a plain terminal executes itself)."""
    if terminal is None or str(terminal["name"]) not in context.words.terminals.via_argument:
        return ()
    return tuple(_executing_calls(terminal, context))


def _executing_calls(site: dict[str, Any], context: ChainContext) -> list[dict[str, Any]]:
    """Every call that executes `site`'s built value (Quartz spec 2026-10-28 §3c): the
    same-method consumers `_consumers` finds through an argument's own `source`, then those
    the value walk pairs with `site` across returns and parameters (`context.joined`) — a
    request built in a helper and returned to the method that sends it. One record per
    call, by `(caller, ordinal)`; same-method calls first, in ordinal order (NFR-1).

    Where neither finds one, those the value walk pairs only by identity (`context.identified`,
    spec 2026-11-02 rules 4 and 8): the value is executed, though what was done to it before is
    not read — the row is kept, `executed_unread` capping it at `partial`."""
    found = _consumers(site, context.sites, context.words.terminals.via_argument[str(site["name"])])
    seen = {site_key(consumer) for consumer in found}
    for consumer in context.joined.get(site_key(site), ()):
        if site_key(consumer) not in seen:
            seen.add(site_key(consumer))
            found.append(consumer)
    if not found:
        found = list(context.identified.get(site_key(site), ()))
    return found


def executed_unread(terminal: dict[str, Any], context: ChainContext) -> bool:
    """Whether `terminal` is executed only by calls the value walk paired with it by identity,
    its window not read (`_executing_calls`): what was done to the built value before it was
    executed is not known, so the row is no surer than `partial` (rule 2)."""
    if str(terminal["name"]) not in context.words.terminals.via_argument:
        return False
    here = _consumers(
        terminal, context.sites, context.words.terminals.via_argument[str(terminal["name"])]
    )
    if here and _handed_before_use(terminal, here, context):
        return True
    key = site_key(terminal)
    if key not in context.identified:
        return False
    return not here and not context.joined.get(key)


def _handed_before_use(
    terminal: dict[str, Any], consumers: Sequence[dict[str, Any]], context: ChainContext
) -> bool:
    """Whether the value `terminal` built is handed on, between the terminal and EVERY consumer
    in its own method, in a way the walk cannot read as nothing (item 2 review, C3; rule 2): a
    hand-off into code we do not have (`escapes`, `cycle`), or into a body that does anything to
    it. Read per consumer (re-review, minor): a hand-off after the first execute leaves that
    execute's request as built, and the one row of one identity keeps the most exact reading
    (`fluent.context.Kept`), so only a hand-off before the first consumer makes the row `partial`.
    A call the catalog itself reads (`declared_use`: a step, a consumer) is read by its words,
    not here."""
    if context.hand_offs is None:
        return False
    value = chain_key_of(terminal) if str(terminal["name"]) == "<init>" else terminal.get("result")
    if value is None:
        return False
    first = min(int(consumer["ordinal"]) for consumer in consumers)
    by_ordinal = {int(site["ordinal"]): site for site in context.sites}
    for ordinal, outcomes in context.hand_offs.of(
        str(terminal["caller"]), int(str(value)), int(terminal["ordinal"])
    ):
        site = by_ordinal.get(ordinal)
        if ordinal >= first or site is None or declared_use(site, {}, context):
            continue
        if any(isinstance(gathered, str) or gathered for _, gathered in outcomes):
            return True
    return False


def joined_through_values(
    workspace: Workspace,
    values: ValueIndex,
    words: ChainWords,
) -> tuple[
    dict[tuple[str, int], tuple[dict[str, Any], ...]],
    dict[tuple[str, int], tuple[dict[str, Any], ...]],
    dict[tuple[tuple[str, int], tuple[str, int]], tuple[int | None, ...]],
]:
    """The execute-join, found through the value walk: each terminal site, by `(caller,
    ordinal)`, mapped to the declared executing calls whose arguments `values.producers_of`
    traces back to it — in the same method or across returns and parameters.

    Built from the executing call's side because the walk runs backward: one producer walk
    per argument of each declared call, where the other direction would walk every argument
    of the module once per terminal. The walk stops at a call named like a joined terminal
    on whatever owner the module calls it, so a path ends at the `build()` that made the
    value and never reads past it.

    **Only a call whose body is NOT in the module stops it** (`values.reached`). A catalog's
    terminal is a library call, so the module's own `build()` — a helper, or a class whose
    `build()` wraps the real chain (dolphinscheduler's `QuartzJobDetailBuilder`, Quartz spec
    §2c) — is never one, and stopping there would pair the executing call with a site no
    chain walk reaches as a terminal: the real chain inside would derive nothing, silently.
    Not stopping, the walk crosses that body's return as it crosses any other, to the
    library `build()` the chain does reach. A rule about where the body is, not a list of
    owners: the terminal's owner is often no root's or step's (`SendMessageRequest.builder()`
    roots the chain, `SendMessageRequest$Builder.build()` ends it, and steps are owner-free).

    Only an `{owner, method}` join takes part. A bare `true` names no executing call, so
    walking from "any row" would pair a built value with any use of it — the log statement
    the mapping form exists to exclude — and it stays the same-method `source` match. A
    continuing join (`continue: true`) stays there too: the walk continues from its consumer
    in THIS caller's sites, and a consumer in another method could be counted but never
    continued, which would derive the chain's pre-continuation captures as a row.

    **The walk lets an accessor on the built value past** (`past_accessors`): the join asks
    only WHICH `build()` made the argument, and `request.headers().put(k, v)` between the
    build and the send writes into the request without changing which call built it.

    **A path the window cannot read still pairs** (spec 2026-11-02 rules 4 and 8; item 2's B
    list): where the walk ends at `escapes` or `cycle` — the request handed to code we do not
    have between the build and the send — which `build()` made it is identity, which no
    hand-off changes, so the pair is read by the object reader (`which_object`) and returned in
    the second map. It is read only where nothing else executes the terminal
    (`_executing_calls`): what was done to the request is not known, so the row is no surer
    than `partial` (`executed_unread`). Before, the request derived no row at all.

    **The third map names the hand-off toward a send in another method**: for each pair whose
    executing call is not in the terminal's method, the calls in the terminal's method that
    hand the value on toward it (`send(p)`), read off the producer walk's own path, or None
    where the path leaves the method by a return. It is where that method's steps are
    decided (`_sends`).

    **A step the chain walk folds is read** (controller ruling I-1 of the 2026-11-05 fix
    review, and review round 2's N-1): a pairing whose window a step call opened
    (`p.setUri(u)`, Ktor's `url(b, u)`) is read again with the steps of the producer's own
    method as `read_sites` (`_read_in`), and joins where nothing else opens it. A step in any
    other method on the way is not folded by the forward walk, so it keeps the pairing by
    identity, its row `partial`."""
    declared = {
        name: join_filter
        for name, join_filter in words.terminals.via_argument.items()
        if join_filter is not None and not join_filter.continues
    }
    if not declared:
        return {}, {}, {}
    ancestors = workspace.once(dispatch_of).ancestors
    terminals: set[tuple[str, str]] = set()
    in_module: set[tuple[str, str]] = set()
    executing: list[Mapping[str, Any]] = []
    for site in values.calls.sites.values():
        name = str(site["name"])
        if name in declared:
            terminals.add((str(site["owner"]), name))
            # One call to it whose body was read puts the method in the module, at every
            # site that calls it.
            if site_key(site) in values.call_edges.reached:
                in_module.add((str(site["owner"]), name))
        if any(_joins(site, join_filter) for join_filter in declared.values()):
            executing.append(site)
    terminals -= in_module
    joined: dict[tuple[str, int], list[dict[str, Any]]] = {}
    identified: dict[tuple[str, int], list[dict[str, Any]]] = {}
    handed: dict[tuple[tuple[str, int], tuple[str, int]], list[int | None]] = {}
    # The module's step calls by method: a step the forward walk folds is one in the chain's
    # own method, before its reference, so only those are read (`_read_in`).
    read_by_method: dict[str, set[tuple[str, int]]] = {}
    for key, site in values.calls.sites.items():
        if matching_step(dict(site), words.steps) is not None:
            read_by_method.setdefault(key[0], set()).add(key)
    for consumer in executing:
        for slot in range(len(consumer["arguments"] or [])):
            producers = producers_of(
                values,
                consumer,
                slot,
                replace(PRODUCER, declared=frozenset(terminals), past_accessors=ancestors),
            )
            identity_paths: tuple[tuple[Producer, Path], ...] = ()
            if any(producer.reason in (ESCAPES, CYCLE) for producer in producers):
                identity_paths = producer_paths(
                    values, consumer, slot, replace(PRODUCER_OBJECT, declared=frozenset(terminals))
                )
            by_identity = tuple(dict.fromkeys(producer for producer, _ in identity_paths))
            read = tuple(
                producer
                for producer in by_identity
                if _read_in(values, consumer, slot, terminals, ancestors, producer, read_by_method)
            )
            for producer, into in (
                *((producer, joined) for producer in (*producers, *read)),
                *((producer, identified) for producer in by_identity if producer not in read),
            ):
                if producer.caller is None or producer.ordinal is None or producer.identity is None:
                    continue
                if not _joins(consumer, declared[producer.identity[1]]):
                    continue
                pairs = into.setdefault((producer.caller, producer.ordinal), [])
                if all(site_key(paired) != site_key(consumer) for paired in pairs):
                    pairs.append(dict(consumer))
            # Where a consumer in another method is reached from the producer's method: the
            # calls there that hand the value on toward it (`Path.calls_out_of`), or None for a
            # path that leaves the method by a return. Walked only for such a pair: most
            # executing calls are in the method that built the value (GUIDELINES §8.7).
            paths = identity_paths
            if any(
                producer.caller is not None and producer.caller != consumer["caller"]
                for producer in producers
            ):
                paths += producer_paths(
                    values,
                    consumer,
                    slot,
                    replace(PRODUCER, declared=frozenset(terminals), past_accessors=ancestors),
                )
            for producer, path in paths:
                if producer.caller is None or producer.ordinal is None:
                    continue
                if producer.caller == consumer["caller"]:
                    continue
                toward = handed.setdefault(
                    ((producer.caller, producer.ordinal), site_key(consumer)), []
                )
                for at in path.calls_out_of(producer.caller) or (None,):
                    if at not in toward:
                        toward.append(at)
    return (
        {key: tuple(pairs) for key, pairs in joined.items()},
        {key: tuple(pairs) for key, pairs in identified.items()},
        {key: tuple(toward) for key, toward in handed.items()},
    )


def _read_in(
    values: ValueIndex,
    consumer: Mapping[str, Any],
    slot: int,
    terminals: set[tuple[str, str]],
    ancestors: Any,
    producer: Producer,
    read_by_method: Mapping[str, set[tuple[str, int]]],
) -> bool:
    """Whether a pairing the producer walk read only by identity (`escapes` on the way) is
    read after all because every call that opened the window is a step the forward walk folds
    (controller ruling I-1 of the 2026-11-05 fix review): the walk again, with the steps of the
    producer's own method as `read_sites`, reaches `producer` and nothing it cannot read. The
    forward walk folds a step only in the chain's own method, before its reference (the send,
    or the hand-off toward it); a step in a method on the way (a send helper's `r.setUri(c)`)
    is not folded, so it still opens the window and the row stays `partial`."""
    if producer.caller is None or producer.caller not in read_by_method:
        return False
    again = producers_of(
        values,
        consumer,
        slot,
        replace(
            PRODUCER,
            declared=frozenset(terminals),
            past_accessors=ancestors,
            read_sites=frozenset(read_by_method[producer.caller]),
        ),
    )
    return any(
        found.caller == producer.caller and found.ordinal == producer.ordinal for found in again
    ) and not any(found.reason in (ESCAPES, CYCLE) for found in again)


def _joins(site: Mapping[str, Any], join_filter: JoinFilter) -> bool:
    """Whether `site` is a call the join filter declares as executing."""
    return site["owner"] in join_filter.owners and site["name"] in join_filter.methods


def _consumers(
    site: dict[str, Any], sites: list[dict[str, Any]], join_filter: JoinFilter | None
) -> list[dict[str, Any]]:
    """The rows `_has_execute_join` asks after, themselves: every row in
    this caller carrying `site`'s chain key as an argument `source`, narrowed
    to the filter's owner+method where one is declared — in ordinal order,
    which is the walk's (NFR-1)."""
    result = chain_key_of(site)
    if result is None:
        return []
    found: list[dict[str, Any]] = []
    for candidate in sites:
        if join_filter is not None and (
            candidate["owner"] not in join_filter.owners
            or candidate["name"] not in join_filter.methods
        ):
            continue
        if any(argument.get("source") == result for argument in candidate["arguments"]):
            found.append(candidate)
    return found
