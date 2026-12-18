"""Follows a handler argument back to the function it names."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import Answer, ValueIndex
from sextant.application.resolve.base.written_types import bound_owner
from sextant.application.resolve.engines.fluent.context import DeriveContext, Judged
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.pass_through import ANSWERS, UNREADABLE
from sextant.application.resolve.values import (
    EXTERNAL,
    NOT_READABLE,
    Path,
    Producer,
    called_function,
    producer_paths,
    undecorated_maker,
)
from sextant.application.resolve.values.statements import StatedReturns
from sextant.domain.symbols import (
    PY_SIGNATURE,
    member_name,
    method_descriptor,
    method_name,
    owner_of,
)


def handler_paths_of(handler: Any, context: "DeriveContext") -> tuple[tuple[Producer, Path], ...]:
    """Every path of a handler argument, read as a call of it is (`producer_paths(...,
    functions=True)`); none where the argument names no site the walk can be asked about."""
    argument = handler[0] if isinstance(handler, tuple) and handler else handler
    at = argument.get(CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    site = (
        None
        if at is None or index is None
        else index.calls.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or index is None:
        return ()
    return producer_paths(index, site, int(at[2]), frozenset(), functions=True)


def entry_handlers(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    method_symbols: Mapping[str, str],
    within: Path | None = None,
    unread: list[str] | None = None,
    through: list[str] | None = None,
) -> tuple[str, ...]:
    """The function each path of the handler argument at `site`'s `slot` reaches, as a call of
    it would (`producer_paths(..., functions=True)`), joined to its full method symbol; in
    path order, each once. Only the paths agreeing with `within`, where one is given: the
    handler one call hands a factory, read on that call (M-1). The reason of each path that
    reached no function is added to `unread`, and the module wrappers it ran through
    (`Path.ran_through`) to `through`, where one is given."""
    found: list[str] = []
    for producer, path in producer_paths(index, site, slot, frozenset(), functions=True):
        if within is not None and path.joined(within) is None:
            continue
        body = (
            None
            if producer.ended_at is None
            else called_function(producer.ended_at) or _called_object(index, producer.ended_at)
        )
        symbol = None if body is None else method_symbols.get(body)
        if symbol is not None and symbol not in found:
            found.append(symbol)
        elif symbol is None and unread is not None:
            unread.append(str(producer.reason or NOT_READABLE))
            if through is not None:
                through.extend(path.ran_through())
    return tuple(found)


def _called_object(index: ValueIndex, answer: Answer) -> str | None:
    """The body a call of an OBJECT runs (design 2026-11-23 §4d, OI-539): its class's
    `__call__`, the first in the class's lookup order (`Dispatch.order_through_headers`), a
    library base's whose body was read too, bare. None for anything else, a class among them,
    and where the order meets a type whose methods were not read before it finds one."""
    dispatch = index.dispatch
    owner = bound_owner(answer)
    if owner is None or answer.class_object or dispatch is None:
        return None
    for type_ in dispatch.order_through_headers(owner)[0]:
        body = method_descriptor(type_, "__call__", PY_SIGNATURE)
        if body in dispatch.declared:
            return body
        if type_ not in dispatch.scanned and not dispatch.declared_names.get(type_):
            return None
    return None


def handler_symbol(argument: Any, method_symbols: dict[str, str]) -> str | None:
    """The full method symbol a captured `handler` names (spec 2026-09-21
    §3c), or None. Only a `lambda` argument is read here — a bound method
    reference names the real method, an inline block the synthetic body the
    compiler emitted for it (D00 §5a), and a class-compiled lambda already
    arrives as one through `effective_call_sites` — and only where its bare
    name joins to a symbol fact: a handler nothing else in the graph could
    follow is no handler. `shapes.arguments.handler_of`, restated for a capture
    rather than a position. Everything else reads None and moves nothing (the
    `derive` docstring)."""
    if not isinstance(argument, dict) or argument.get("kind") != "lambda":
        return None
    symbol = argument.get("symbol")
    return method_symbols.get(str(symbol)) if symbol is not None else None


def walked_handler(argument: Any, context: "DeriveContext") -> "Judged | None":
    """The function a handler argument that is not itself a function names (design
    2026-11-06-reading-decorators §3d): followed back as a call of it would be, through each
    decorator a value model states hands the function back and into module code, to each
    function a path reaches — one answering handler, or one alternative each. Where no path
    reaches a function because a library call no value model states made the value, the
    handler is not read here (`external`, the call named). The same where the argument is
    made through calls (`decorator_stack`, a name a decorated `def` binds entered once) of
    which one no value model states, down to a function the module defines, whether that call
    is a decorator on the def or a wrapper the registration writes (ruling R13): `blocked_handler`,
    `external` or `not_readable`. None otherwise, and for an argument the walk cannot be asked
    about, which reads as it always has."""
    if not isinstance(argument, dict) or argument.get("kind") == "lambda" or context.values is None:
        return None
    at = argument.get(CAPTURED_AT)
    site = context.values.calls.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return None
    slot = int(at[2])
    unread: list[str] = []
    through: list[str] = []
    handlers = entry_handlers(
        context.values, site, slot, context.method_symbols, context.path, unread, through
    )
    if not handlers and through:
        # A module wrapper hands the request on, and what it hands it to is not read: never the
        # wrapper (design 2026-11-23 §9a).
        return Judged(
            None,
            UNREADABLE,
            (
                (
                    unread[0],
                    (
                        f"the handler is what the module wrapper {through[0]} hands the "
                        "request on to, which is not read"
                    ),
                ),
            ),
        )
    if handlers and unread:
        # One path names a function and another was not read: the handler is one of those
        # read, or one that was not. No function is named as the one that answers.
        return Judged(
            None,
            UNREADABLE,
            (
                (
                    unread[0],
                    "the handler is read on one path ("
                    + ", ".join(handlers)
                    + ") and not on another",
                ),
            ),
        )
    handlers = handlers or (_bound_methods(argument, context))
    if handlers:
        alternatives = tuple(Judged(symbol, ANSWERS) for symbol in handlers)
        return Judged(handlers[0], ANSWERS, (), alternatives if len(handlers) > 1 else ())
    stack = decorator_stack(context.values, str(at[0]), argument, context.method_symbols)
    # Only a value a library call made OF a function the module defines (a decorator applied to
    # it, a wrapper handed it): any other object a library builds is no function at all, and
    # its handler reads as it always has.
    if argument.get("kind") == "unresolved" and argument.get("source") is None:
        # A value the facts state nothing about (an attribute of a local object, `s.h`):
        # which function it is, is not read here.
        return Judged(
            None,
            UNREADABLE,
            ((NOT_READABLE, "the handler is a value whose source the scanned facts do not state"),),
        )
    if argument.get("kind") == "field" and not _written(argument, context.values):
        return Judged(
            None,
            UNREADABLE,
            (
                (
                    NOT_READABLE,
                    (
                        f"the handler is {argument.get('symbol')}, which nothing writes and no "
                        "class of its namespace defines as a method"
                    ),
                ),
            ),
        )
    made = undecorated_maker(context.values, site, slot)
    if made is None:
        return blocked_handler(stack, context)
    made_with, maker = made
    if maker.get("owner") is None or not any(
        argument.get("kind") == "lambda" for argument in made_with["arguments"] or ()
    ):
        return blocked_handler(stack, context)
    ended = {
        producer.reason
        for producer, _ in producer_paths(context.values, site, slot, frozenset(), functions=True)
    }
    if ended != {EXTERNAL}:
        return None
    return Judged(
        None,
        UNREADABLE,
        (
            (
                EXTERNAL,
                (
                    f"the function is what the library call {maker['owner']}{maker['name']} "
                    "returns, which no value model states"
                ),
            ),
        ),
    )


@dataclass(frozen=True)
class _Stack:
    """The calls a handler argument was made through, outermost first (`decorator_stack`),
    each with the method it is in; the first of them no value model states, None where every
    one is stated; and whether the walk ended at a function the module defines."""

    calls: tuple[tuple[str, Mapping[str, Any]], ...] = ()
    blocked: tuple[str, Mapping[str, Any]] | None = None
    reaches_function: bool = False


def _names_function(name: str, symbol: str) -> bool:
    """Whether the method `symbol` is the function a module name `name` (`pkg/m#f.`) names:
    the same owner and name, any signature."""
    return symbol.startswith(name.removesuffix(".") + "(")


def decorator_stack(
    index: "ValueIndex", method: str, held: Mapping[str, Any], functions: Iterable[str]
) -> _Stack:
    """The calls between a handler argument and the function it names, read as decorators
    are applied: each call's first positional argument is what it wraps, stated or not. A name
    read on the way is entered once, where one written value binds it (a decorated `def`'s name
    holds what its decorators made), down to the def itself, which is the function only where
    it has the name's own owner and name. A name no value binds is the function `functions`
    (the module's methods) names, if any."""
    calls: list[tuple[str, Mapping[str, Any]]] = []
    blocked: tuple[str, Mapping[str, Any]] | None = None
    bound: str | None = None
    while True:
        kind = held.get("kind")
        symbol = held.get("symbol")
        if kind == "lambda":
            reaches = symbol is not None and (bound is None or _names_function(bound, str(symbol)))
            return _Stack(tuple(calls), blocked, reaches)
        if kind == "field" and bound is None and symbol is not None:
            writes = index.writes.produced.get(str(symbol), ())
            if len(writes) != 1:
                reaches = not writes and any(_names_function(str(symbol), f) for f in functions)
                return _Stack(tuple(calls), blocked, reaches)
            bound = str(symbol)
            method, held = writes[0]
            continue
        source = held.get("source")
        made = index.edges.producers.get((method, int(str(source)))) if source is not None else None
        row = index.calls.sites.get((method, min(made))) if made else None
        if row is None:
            return _Stack(tuple(calls), blocked)
        position = handed_back(index, method, row)
        if blocked is None and position is None:
            blocked = (method, row)
        calls.append((method, row))
        arguments = row["arguments"] or []
        slot = argument_slot(arguments, 0 if position is None else position)
        if slot is None or slot == UNPACKED_SLOT:
            return _Stack(tuple(calls), blocked)
        held = arguments[slot]


def handed_back(index: "ValueIndex", method: str, row: Mapping[str, Any]) -> int | None:
    """The position of the argument a value model states `row` hands on (`returns_argument`),
    in the spelling the call is written in: a `__call__` whose receiver a `result_returns`
    call made, or a call stated `returns` or `result_calls` itself. None for any other call,
    a stated one written in the other spelling among them (`lru_cache(maxsize=8)`, stated for
    `lru_cache(f)`, makes a decorator nothing states). An entry of two uses is read by the
    spelling the call is written in (`StatedReturns.of`)."""
    statements = index.code.fold(StatedReturns)
    if row["name"] == "__call__":
        maker = making_call(index, method, row)
        stated = None if maker is None else statements.of(maker)
        return stated[1] if stated is not None and stated[0] == "result_returns" else None
    stated = statements.of(row)
    return stated[1] if stated is not None and stated[0] in ("returns", "result_calls") else None


def making_call(
    index: "ValueIndex", method: str, row: Mapping[str, Any]
) -> Mapping[str, Any] | None:
    """The call in `method` that made what `row` is called on; None where none did."""
    receiver = row.get("receiver")
    made = index.edges.producers.get((method, int(str(receiver)))) if receiver is not None else None
    return index.calls.sites.get((method, min(made))) if made else None


def blocked_handler(stack: _Stack, context: "DeriveContext") -> "Judged | None":
    """The handler of a function the module defines, reached through a call no value model
    states (`_Stack.blocked`): which function runs is not read here, `external` where the
    call's body is not in the scanned code and `not_readable` where it is. None where nothing
    blocked the walk, or it reached no function the module defines (a spec object, a value of
    its own): that argument reads as it always has."""
    index = context.values
    if stack.blocked is None or not stack.reaches_function or index is None:
        return None
    method, row = stack.blocked
    call = row if row["name"] != "__call__" else (making_call(index, method, row) or row)
    outside = (method, int(str(row["ordinal"]))) not in index.call_edges.reached
    return Judged(
        None,
        UNREADABLE,
        (
            (
                EXTERNAL if outside else NOT_READABLE,
                (
                    f"the function is what the call {call.get('owner') or ''}{call['name']} "
                    "returns, which no value model states"
                ),
            ),
        ),
    )


def _written(argument: Mapping[str, Any], index: "ValueIndex") -> bool:
    """Whether anything in the module writes the binding a `field` argument reads."""
    symbol = str(argument.get("symbol"))
    return bool(
        index.edges.writers.get(symbol)
        or index.writes.constants.get(symbol)
        or index.writes.produced.get(symbol)
    )


def _bound_methods(argument: Mapping[str, Any], context: "DeriveContext") -> tuple[str, ...]:
    """The methods a `field` argument nothing writes names on its class (`self.endpoint`, a
    method read through its receiver's type, rulings R29 and R33): for the class and each of
    its subtypes, the first type of its lookup order defining a method of that name, each
    once. Empty for any other argument, and where no class of the namespace defines one."""
    if (
        argument.get("kind") != "field"
        or context.values is None
        or _written(argument, context.values)
    ):
        return ()
    symbol = str(argument.get("symbol"))
    owner, name = owner_of(symbol), member_name(symbol)
    if owner is None:
        return ()
    dispatch = context.resolve.workspace.once(dispatch_of)
    by_type: dict[str, list[str]] = {}
    for bare, full in context.method_symbols.items():
        if method_name(bare) == name and (declaring := owner_of(bare)) is not None:
            by_type.setdefault(declaring, []).append(full)
    found: list[str] = []
    for type_ in (owner, *dispatch.subtypes.get(owner, ())):
        for candidate in dispatch.lookup_order(type_):
            if candidate in by_type:
                found.extend(full for full in by_type[candidate] if full not in found)
                break
    return tuple(found)
