"""Reads where the code a request runs through tests its method (design 2026-11-23 §4d)."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import LITERAL, STRING, ValueIndex
from sextant.application.resolve.engines.fluent.class_views import is_below
from sextant.application.resolve.engines.fluent.context import DeriveContext, Judged, RequestFlow
from sextant.application.resolve.engines.fluent.handlers import handler_paths_of
from sextant.application.resolve.values import (
    EXTERNAL,
    NOT_READABLE,
    Path,
    Producer,
    held_at_end,
    resolve_positions_on_paths,
)
from sextant.domain.symbols import bare_descriptor


def request_flow_of(
    index: ValueIndex, named: frozenset[tuple[str, str]], workspace: Workspace
) -> "RequestFlow | None":
    """`RequestFlow` for one run; None where the catalog declares no `kind: method` read. A
    read of the method is a call the catalog's `request_reads` names so (`named`), made
    on a parameter with no argument: on the type the entry names or a type below it, or on a
    value whose class the facts do not name. A parameter is handed on along the index's own
    binding of arguments to parameters (`CallEdges.callers`), turned round; a call OF a value
    the method was given (`f(request)` in a wrapper) is not followed: what it runs is the
    path's own."""
    if not named:
        return None
    dispatch = workspace.once(dispatch_of)
    names = {name for _, name in named}
    reads: dict[tuple[str, int], int] = {}
    # A read whose value is only compared with written texts (`request.method == "POST"`,
    # `call_site.compared_to`), and the parameters a body hands to a value it calls.
    compared: dict[tuple[str, int], int] = {}
    handed: set[tuple[str, int]] = set()
    texts: dict[tuple[str, int], tuple[int, tuple[str, ...]]] = {}
    valued: dict[tuple[str, int], tuple[int, Mapping[str, Any]]] = {}
    plain: set[tuple[str, int]] = set()
    calls: dict[tuple[str, int], int] = {}
    hands: dict[tuple[str, int], list[tuple[str, int]]] = {}
    for (method, ordinal), site in sorted(index.calls.sites.items()):
        on = site.get("receiver_parameter")
        owner = site.get("owner")
        if (
            on is not None
            and site["name"] in names
            and not site["arguments"]
            and (
                owner is None
                or is_below(
                    str(owner), [type_ for type_, name in named if name == site["name"]], dispatch
                )
            )
        ):
            held = site.get("compared_to")
            other = json.loads(held) if isinstance(held, str) else held
            written = _texts_of(other)
            (compared if written else reads).setdefault((method, int(str(on))), ordinal)
            # A test names the read by its result (`guards[].value`).
            read = (method, _value_id(site.get("result")))
            if written:
                texts[read] = (int(str(on)), written)
            elif other:
                valued[read] = (int(str(on)), other)
            else:
                plain.add((method, int(str(on))))
        if site["name"] == "__call__":
            handed.update(
                (method, int(str(argument["value"])))
                for argument in site["arguments"] or ()
                if argument.get("kind") == "parameter" and argument.get("value") is not None
            )
        given = (site["arguments"] or [None])[0]
        if (
            site["name"] == "__call__"
            and on is None
            and given is not None
            and given.get("kind") == "parameter"
            and given.get("value") is not None
        ):
            calls.setdefault((method, int(str(given["value"]))), ordinal)
    for (callee, position), callers in index.call_edges.callers.items():
        for caller, ordinal, slot in callers:
            made = index.calls.sites.get((caller, ordinal)) or {}
            if made.get("name") == "__call__" and made.get("receiver_parameter") is not None:
                continue
            arguments = made.get("arguments") or []
            entry = arguments[slot] if 0 <= slot < len(arguments) else None
            if (
                entry is not None
                and entry.get("kind") == "parameter"
                and entry.get("value") is not None
            ):
                hands.setdefault((caller, int(str(entry["value"]))), []).append((callee, position))
    # A comparison of the method with written texts only picks what the body does: the body
    # runs for every method, so it is no doubt (approved 2026-12-01, option A). In a body
    # that hands the request to a value it calls (a wrapper: `if request.method != "POST":
    # return ...; return f(request)`), the test may decide whether the handler runs at all:
    # there the read is a doubt, as before.
    for key in sorted(handed & set(compared)):
        reads.setdefault(key, compared.pop(key))
    return RequestFlow(
        reads,
        {key: tuple(value) for key, value in hands.items()},
        calls,
        compared,
        texts,
        valued,
        frozenset(plain),
    )


# The number of a read with no result, and of a test that names no value: neither is one of the
# other's, nor the number 0, which the first value of a body has.
_NO_RESULT, _NO_VALUE = -1, -2


def _value_id(held: object, absent: int = _NO_RESULT) -> int:
    return absent if held is None else int(str(held))


def _texts_of(value: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The written texts `value` (`call_site.compared_to`) is: one, or an array of them; none
    for any other value."""
    if value is None:
        return ()
    held = value.get("elements") or () if value.get("kind") == "array" else (value,)
    texts = tuple(str(one.get("value")) for one in held if one.get("kind") == "string")
    return texts if len(texts) == len(held) else ()


def wrapper_methods(
    captures: Mapping[str, Any], context: "DeriveContext"
) -> tuple[str, tuple[str, ...]] | None:
    """The module wrapper a request to this route runs through that hands it to the handler
    for some methods only, and those methods (approved 2026-12-01, decisions 2 and 3 of the
    method test, option A): every call in the wrapper's body that hands its request on (a call
    of a value with the request as an argument) runs under a test of the request's method
    against written texts (`guards[].value`, `compared_to`), `if request.method !=
    "POST": return ...; return f(request)`, or against a value the walk reads as written texts
    on the handler's path (`compared_to`: `request.method in methods`, each decorator call's
    own list). A test that holds where the method is one of its texts allows those; one that
    holds where it is not removes them. None where no wrapper on the path has such a test,
    where two have, where another wrapper on the path may refuse a method in a way not read
    (`_let_through`), where the handler value's paths differ, or where the tests allow no
    method that is written (a test that only removes one: `if request.method == "OPTIONS":
    return ...`)."""
    flow, index = context.request_flow, context.values
    if flow is None or index is None or not (flow.texts or flow.named):
        return None
    found: set[tuple[str, tuple[str, ...]] | None] = set()
    for _, path in handler_paths_of(captures.get("handler"), context):
        if context.path is not None and path.joined(context.path) is None:
            continue
        let = {
            body: _let_through(body, flow, context, path)
            for body in dict.fromkeys(path.ran_through())
        }
        narrowing = [(body, allowed) for body, allowed in let.items() if isinstance(allowed, tuple)]
        found.add(narrowing[0] if len(narrowing) == 1 and None not in let.values() else None)
    return next(iter(found)) if len(found) == 1 else None


# `_let_through`: the body hands its request on for every method.
_EVERY_METHOD = "every method"


def _reads_below(body: str, flow: RequestFlow) -> bool:
    """Whether module code `body` hands its request (parameter 0) to reads the method."""
    pending = list(flow.hands.get((body, 0), ()))
    seen: set[tuple[str, int]] = set()
    while pending:
        at = pending.pop()
        if at in seen:
            continue
        seen.add(at)
        if (
            at in flow.reads
            or at in flow.calls
            or at in flow.compared
            or any(method == at[0] and read[0] == at[1] for (method, _), read in flow.texts.items())
        ):
            return True
        pending.extend(flow.hands.get(at, ()))
    return False


def _let_through(
    body: str, flow: RequestFlow, context: "DeriveContext", path: Path
) -> tuple[str, ...] | str | None:
    """`wrapper_methods` for one wrapper body: the methods under which it hands its request
    (parameter 0) on, the same for every call that does; `_EVERY_METHOD` where no test of the
    method is on any of them (the wrapper refuses none); None where that is not read: no such
    call is seen, a test of two parts reads the method, a compared value is not read as
    written texts, a test only removes methods, or no test names a method and the body reads
    the method in another way (stored, passed, in a helper)."""
    index = context.values
    assert index is not None
    # A read of the method that no test on a hand-over names (stored, passed, made in a
    # helper) may decide a refusal not read here: the wrapper then refuses "no method" for
    # certain no more. Beside a test that names the methods let through, it is what the
    # refusing arm does with the method (zulip's `err_method = request.method`).
    unsure = (body, 0) in flow.plain or (body, 0) in flow.calls or _reads_below(body, flow)
    tested = any(
        method == body and read[0] == 0
        for held in (flow.texts, flow.named)
        for (method, _), read in held.items()
    )
    allowed: set[tuple[str, ...] | str] = set()
    for (method, _), site in index.calls.sites.items():
        if method != body or site["name"] != "__call__":
            continue
        if not any(
            argument.get("kind") == "parameter" and argument.get("value") == 0
            for argument in site["arguments"] or ()
        ):
            continue
        written = site.get("guards")
        guards = json.loads(written) if isinstance(written, str) else written or ()
        positive: list[str] | None = None
        removed: set[str] = set()
        for guard in guards:
            key = (body, _value_id((guard.get("value") or {}).get("source"), _NO_VALUE))
            read, value = flow.texts.get(key), flow.named.get(key)
            when = guard.get("when")
            if guard.get("value") and when is None and tested:
                # A test of several parts on this hand-over, in a body that compares the
                # method: the scanner names one of the parts, so the method may be another.
                return None
            if (read or value or (1,))[0] != 0:
                continue
            texts = read[1] if read is not None else _compared_texts(body, value, context, path)
            if texts is None:
                return None
            if guard["holds"] == (when == "one_of"):
                positive = [
                    text for text in (texts if positive is None else positive) if text in texts
                ]
            else:
                removed.update(texts)
        if positive is None:
            if removed or unsure:
                return None
            allowed.add(_EVERY_METHOD)
        else:
            allowed.add(tuple(text for text in positive if text not in removed))
    return next(iter(allowed)) if len(allowed) == 1 and () not in allowed else None


def _compared_texts(
    body: str, value: tuple[int, Mapping[str, Any]] | None, context: "DeriveContext", path: Path
) -> tuple[str, ...] | None:
    """The written texts the value a read in `body` is compared with holds
    (`call_site.compared_to`), read by the value walk on `path`, the path the walk took to the
    handler: each decorator call's own list. None where any of it is not read as a text."""
    if value is None or context.values is None:
        return None
    texts: list[str] = []
    for _, answers in resolve_positions_on_paths(
        context.values,
        {"value": (held_at_end(body, value[1]), 0)},
        within=path,
    ):
        answer = answers["value"]
        if answer.kind != LITERAL or answer.literal_kind != STRING or answer.inexact:
            return None
        texts.append(str(answer.value))
    return tuple(dict.fromkeys(texts)) or None


def any_method_doubted(
    handler: Any,
    judged: "Judged | None",
    context: "DeriveContext",
    paths: Sequence[tuple[Producer, Path]],
    registered: tuple[str, int],
) -> tuple[str, str, int | None] | None:
    """The reason the code a request to this any-method row runs through gives to doubt that
    every method is answered, with the code that gives it (`not_read`'s `reason`, `at` and
    `ordinal`: the registration at `registered`, a body, or the call in a body that reads the
    method), or None where it gives none (design 2026-11-23 §4d): the row names no handler; the
    handler's body was not read (a library's); or the handler, or a module wrapper the walk ran
    through to reach it, reads the method off the request it received, in its own body or in
    module code it hands that request to, as far as the module's code goes, or hands the
    request to another handler. A request handed to a library function is no reason. `paths`
    are the handler value's (`handler_paths_of`)."""
    flow, index = context.request_flow, context.values
    if flow is None or index is None:
        return None
    if judged is None or judged.symbol is None:
        return NOT_READABLE, registered[0], registered[1]
    if context.method_symbols.get(bare_descriptor(judged.symbol)) != judged.symbol:
        return EXTERNAL, judged.symbol, None
    through = list(dict.fromkeys(body for _, path in paths for body in path.ran_through()))
    # The request is each body's parameter 0. A wrapper's test of the method may decide
    # whether the handler runs at all, in its own body or in a helper it hands the request
    # to (`if not is_post(request): return ...`), so there a read that is only compared is a
    # doubt too; in the handler's own code it only picks what the handler does.
    for roots, kinds in (
        (through, (flow.reads, flow.calls, flow.compared)),
        ([judged.symbol], (flow.reads, flow.calls)),
    ):
        pending = [(body, 0) for body in roots]
        seen: set[tuple[str, int]] = set()
        while pending:
            at_body = pending.pop()
            if at_body in seen:
                continue
            seen.add(at_body)
            for kind in kinds:
                if at_body in kind:
                    return NOT_READABLE, at_body[0], kind[at_body]
            pending.extend(flow.hands.get(at_body, ()))
    return None
