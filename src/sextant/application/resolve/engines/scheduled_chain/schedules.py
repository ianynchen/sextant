"""Reads the schedule handed to a trigger."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.engines.scheduled_chain.jobs import _position, _site_key
from sextant.application.resolve.engines.scheduled_chain.model import (
    _NARROWED,
    _PARTIAL,
    _RESOLVED,
    _SCHEDULE,
    _UNREAD_ENDS,
    _UNRESOLVED,
    _Context,
    _Schedule,
)
from sextant.application.resolve.shapes.arguments import (
    CallFacts,
    call_site_index,
    declared_parameters_of,
    field_expression,
    supertypes_of,
)
from sextant.application.resolve.shapes.chain_text import chain_text
from sextant.application.resolve.value_index import EXPRESSION, LITERAL, STRING, Answer, object_of
from sextant.application.resolve.values import RECEIVER, producer_paths, producers_of
from sextant.domain.symbols import method_descriptor, parameter_types, returned_type


def _schedules(captures: Mapping[str, Any], context: _Context) -> list[_Schedule]:
    """Each distinct schedule the walk finds handed to the trigger, in its order; the
    catalog's `default_schedule` where none is (Quartz's own `build()`, CP-55).

    The builder chain is read by the value walk ALONG RECEIVERS (`producer_paths`), each
    with the path it took: every call
    on a `kinds` type that built the value, root first, across returns and helpers and in
    the path's own calling contexts — a helper's parameter is the argument at the call the
    walk came through, never another caller's. A call the catalog declares
    `returns_receiver: true`, made on the builder in a statement of its own, is in the
    chain too (`configuring`, ruling 4)."""
    if _SCHEDULE not in captures:
        return [context.default_schedule]
    position = _position(captures.get(_SCHEDULE), context)
    if position is None:
        return []
    site, slot = position
    declared_kind = _declared_kind(site, slot, context)
    found: list[_Schedule] = []
    ends = producer_paths(
        context.index,
        site,
        slot,
        context.builder_calls,
        along_receivers=True,
        configuring=context.configuring,
    )
    chains = [(producer, path) for producer, path in ends if producer.chain]
    # A path the walk answers `escapes` is a schedule it cannot read: its own row, the kind
    # the producing call is declared to return and no expression (the user's ruling of
    # 2026-11-02), never dropped because another path read one.
    if chains:
        found.extend(
            _Schedule(declared_kind, path=path)
            for producer, path in ends
            if producer.reason in _UNREAD_ENDS
        )
    for producer, path in chains:
        sites = [context.index.sites[key] for key in producer.chain]
        if not producer.rooted:
            # A builder call was found and its root was not: the kind is the builder call's
            # own type, which is a `kinds` key by construction of the stop set.
            found.append(_Schedule(context.kinds.get(str(sites[0]["owner"])), path=path))
            continue
        kind = context.kinds[str(sites[0]["owner"])]
        if _is_literal_root(sites[0], context):
            found.append(replace(_literal(sites[0], kind, context), path=path))
            continue
        # A chain passed through a branch is not the chain as written: which step ran is not
        # known, so it has no text.
        text = None if producer.inexact else _text(sites, context)
        found.append(
            _Schedule(kind, text, _RESOLVED, path=path)
            if text is not None
            else _Schedule(kind, path=path)
        )
    if not chains:
        # The walk ends before any builder call (§3b): a factory in a jar, a helper whose body
        # it cannot read. The kind is still the type the producing call is declared to return.
        found.append(_Schedule(declared_kind))
    return list(dict.fromkeys(found))


def _text(sites: list[Mapping[str, Any]], context: _Context) -> str | None:
    """The chain as written: each method's run of calls by `chain_text`, whose nested
    arguments are value ids of that method alone, joined in chain order."""
    parts: list[str] = []
    run: list[Mapping[str, Any]] = []
    for site in sites:
        if run and run[-1]["caller"] != site["caller"]:
            part = chain_text(run, _effective(str(run[-1]["caller"]), context))
            if part is None:
                return None
            parts.append(part)
            run = []
        run.append(site)
    part = chain_text(run, _effective(str(run[-1]["caller"]), context))
    return None if part is None else ".".join([*parts, part])


def _declared_kind(site: Mapping[str, Any], slot: int, context: _Context) -> str | None:
    """The kind of the type the call producing `site`'s argument at `slot` is DECLARED to
    return, read off that call's descriptor — a fact the compiler wrote, not a model of the
    call's body (§3b, §3g). None where the argument is not a call's result in this method,
    or the type is not a kind the catalog names (the interface every builder implements)."""
    arguments = site["arguments"] or []
    source = arguments[slot].get("source") if slot < len(arguments) else None
    if source is None:
        return None
    ordinals = context.index.producers.get((str(site["caller"]), int(str(source))), ())
    if not ordinals:
        return None
    producer = context.index.sites.get((str(site["caller"]), min(ordinals)))
    if producer is None or not producer.get("descriptor"):
        return None
    return context.kinds.get(returned_type(str(producer["descriptor"])) or "")


def _is_literal_root(root: Mapping[str, Any], context: _Context) -> bool:
    literal = context.literal
    return (
        root["owner"] in literal["owners"]
        and root["name"] == literal["method"]
        and (
            literal["descriptor"] is None
            or parameter_types(str(literal["descriptor"]))
            == parameter_types(str(root.get("descriptor") or "()"))
        )
    )


def _literal(root: Mapping[str, Any], kind: str, context: _Context) -> _Schedule:
    """The `literal_expression` root's schedule: the field ladder's `${…}` for a configured
    field or parameter, which no path changes; else its argument, read on each path with
    the trigger's key and job (`_on_paths`, `_expression`). Steps after the root are not
    part of the expression, as they are not for `@Scheduled` (§3b)."""
    slot = int(context.literal["arg"])
    arguments = root["arguments"] or []
    argument = arguments[slot] if slot < len(arguments) else None
    caller = str(root["caller"])
    configured = field_expression(
        argument, context.field_sources, _call_facts(caller, context), caller
    )
    if configured is not None:
        return _Schedule(kind, configured, _resolution_of(configured, False, context))
    return _Schedule(kind, literal=_site_key(root))


def _expression(
    answer: Answer | None, root: Mapping[str, Any], slot: int, context: _Context
) -> tuple[str | None, str, str | None]:
    """`(expression, resolution, expression_source)` for one path's answer for the literal
    root's argument: a string verbatim, a `${…}` verbatim, else read at runtime (ruling 2) —
    the entry stays, naming where the walk stopped."""
    if (
        answer is not None
        and answer.kind == LITERAL
        and answer.literal_kind == STRING
        and not answer.inexact
    ):
        return str(answer.value), _resolution_of(str(answer.value), answer.narrowed, context), None
    if (
        answer is not None
        and answer.kind == EXPRESSION
        and context.opener in str(answer.value)
        and not answer.inexact
    ):
        return str(answer.value), _UNRESOLVED, None
    return None, _PARTIAL, _source(root, slot, context)


def _resolution_of(expression: str, narrowed: bool, context: _Context) -> str:
    if narrowed:
        return _NARROWED
    return _UNRESOLVED if context.opener in expression else _RESOLVED


def _source(root: Mapping[str, Any], slot: int, context: _Context) -> str | None:
    """The method whose result the argument is — the call the walk reached and could read
    no value from (`row.getCron()`), as its bare symbol; None where the walk ends anywhere
    else (a parameter nothing calls, a field), or at several such calls."""
    called = {
        method_descriptor(
            str(site["owner"]), str(site["name"]), str(site.get("descriptor") or "()")
        )
        for site in _reading_calls(root, slot, context, frozenset())
    }
    return called.pop() if len(called) == 1 else None


def _reading_calls(
    site: Mapping[str, Any],
    slot: int | str,
    context: _Context,
    seen: frozenset[tuple[str, int]],
) -> list[Mapping[str, Any]]:
    """The calls the walk from `site`'s `slot` stops at, each read back past a call made ON
    the value: one that takes nothing and hands back its own receiver's type
    (`getCron().trim()`) does not say where the value came from, so the call that produced
    its receiver is named instead."""
    found: list[Mapping[str, Any]] = []
    for producer in producers_of(context.index, site, slot, context.every_call):
        if producer.caller is None or producer.ordinal is None:
            continue
        key = (producer.caller, producer.ordinal)
        call = context.index.sites.get(key)
        if call is None or key in seen:
            continue
        if not (call["arguments"] or []) and returned_type(
            str(call.get("descriptor") or "()")
        ) == str(call["owner"]):
            found.extend(_reading_calls(call, RECEIVER, context, seen | {key}))
            continue
        found.append(call)
    return found


def _effective(caller: str, context: _Context) -> dict[Any, Mapping[str, Any]]:
    """`caller`'s call sites by the value id each one produces, for `chain_text`'s nested
    arguments: a constructor's value is its `receiver` (CP-3; its `result` for a virtual `<init>`), every
    other call's its `result` (`value_index.object_of`)."""
    sites = context.workspace.once(call_site_index).by_caller.get(caller, [])
    return {object_of(site): site for site in sites if object_of(site) is not None}


def _call_facts(caller: str, context: _Context) -> CallFacts:
    """The field ladder's per-caller facts — its getter rung reads the caller's own sites."""
    workspace = context.workspace
    return CallFacts(
        supertypes=workspace.once(supertypes_of),
        caller_call_sites=workspace.once(call_site_index).by_caller.get(caller, []),
        referenced=[],
        caller_parameters=workspace.once(declared_parameters_of).get(caller, ()),
    )
