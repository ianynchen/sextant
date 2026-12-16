"""Decides which handler of one chain answers (Vert.x spec §3b)."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.engines.fluent.context import DeriveContext, Judged
from sextant.application.resolve.engines.fluent.handlers import handler_symbol, walked_handler
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.call_facts import declared_parameters_of
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.pass_through import (
    ANSWERS,
    PASSES_ON,
    UNREADABLE,
    Handler,
    HandlerReader,
    PassThroughRule,
    exact_methods,
    handler_outcomes,
)
from sextant.domain.symbols import bare_descriptor


def judge(
    ends: Sequence[ChainEnd],
    rule: PassThroughRule,
    index: ValueIndex,
    method_symbols: dict[str, str],
    workspace: Workspace,
) -> dict[Any, Judged]:
    """Every handler argument the chains name, judged once (Vert.x spec §3b): what it runs
    (`HandlerReader`, one producer read per argument that is not a lambda, and its declared
    static type where that read reaches no construction) and then whether that passes the
    request on (`handler_outcomes`, one backward walk per `passes_on` call)."""
    arguments: dict[Any, dict[str, Any]] = {}
    for end in ends:
        captured = end.captures.get("handler")
        for argument in captured if isinstance(captured, tuple) else (captured,):
            if isinstance(argument, dict):
                arguments.setdefault(_handler_key(argument), argument)
    # A module with the framework on its classpath and no route reads nothing more.
    if not arguments:
        return {}
    reader = HandlerReader(
        index,
        rule,
        method_symbols,
        workspace.once(declared_parameters_of),
        lambda: workspace.once(_field_types),
        workspace.once(dispatch_of),
        workspace.once(exact_methods),
    )
    read = {
        key: reader.of(argument, argument.get(CAPTURED_AT)) for key, argument in arguments.items()
    }
    contexts = {symbol: handler.context for handler in read.values() for symbol in handler.symbols}
    outcomes, unread = handler_outcomes(index, rule.calls, contexts)
    return {key: _judged_of(handler, outcomes, unread) for key, handler in read.items()}


def _judged_of(
    handler: Handler,
    outcomes: Mapping[str, str],
    unread: Mapping[str, tuple[tuple[str, str], ...]],
) -> Judged:
    """One handler argument's outcome from its methods' (`handler_outcomes`): it passes on if
    any of them does, is not readable here if any is (a method with no body among them
    included), and answers otherwise. Where dispatch can run several bodies, each is judged
    on its own as an alternative, with its own reasons alone."""
    if handler.outcome is not None:
        return Judged(None, handler.outcome, (handler.unread,) if handler.unread else ())
    found = {outcomes[symbol] for symbol in handler.symbols}
    names = {entry for symbol in handler.symbols for entry in unread.get(symbol, ())}
    # A handler method with no body among them (`HandlerReader._runs`) is not readable here
    # unless another of them passes on.
    if handler.unread is not None:
        found.add(UNREADABLE)
        names.add(handler.unread)
    alternatives: tuple[Judged, ...] = ()
    if len(handler.alternatives) > 1:
        # The no-body reason belongs to the method that has no body, never to an alternative
        # whose own body was read.
        bodiless = handler.bodiless
        alternatives = tuple(
            Judged(
                symbol,
                UNREADABLE if symbol == bodiless else outcomes[symbol],
                tuple(
                    sorted(
                        {
                            *unread.get(symbol, ()),
                            *((handler.unread,) if symbol == bodiless and handler.unread else ()),
                        }
                    )
                ),
            )
            for symbol in handler.alternatives
        )
    return Judged(
        handler.symbols[0],
        next(o for o in (PASSES_ON, UNREADABLE, ANSWERS) if o in found),
        tuple(sorted(names)),
        alternatives,
    )


def _field_types(workspace: Workspace) -> dict[str, str]:
    """Each field's declared type, by bare field descriptor — the `Workspace.once` builder the
    pass-through reader asks only where a handler comes from a field."""
    found: dict[str, str] = {}
    for row in workspace.query("fields"):
        returns = row.get("returns")
        declared = json.loads(returns) if isinstance(returns, str) else returns
        if isinstance(declared, dict) and declared.get("symbol"):
            found[bare_descriptor(str(row["symbol"]))] = str(declared["symbol"])
    return found


def _handler_key(argument: dict[str, Any]) -> tuple[Any, ...]:
    """A handler argument's identity: what it names and the site and slot it was read at."""
    return (argument.get("kind"), str(argument.get("symbol")), argument.get(CAPTURED_AT))


def answering_of(captured: Any, context: "DeriveContext") -> Judged | None:
    """The handler a chain's row names (Vert.x spec §3b): the first of its handlers, in call
    order, that does not pass the request on, or None where every one does. A catalog
    declaring no `passes_on` has none that passes on, so its first handler answers."""
    arguments = captured if isinstance(captured, tuple) else (captured,)
    if context.judged is None:
        first = arguments[0] if arguments else None
        walked = walked_handler(first, context)
        if walked is not None:
            return walked
        return Judged(handler_symbol(first, context.method_symbols), ANSWERS)
    for argument in arguments:
        judged = context.judged.get(_handler_key(argument)) if isinstance(argument, dict) else None
        if judged is None:
            return Judged(handler_symbol(argument, context.method_symbols), ANSWERS)
        if judged.outcome != PASSES_ON:
            return judged
    return None


def answering_symbol(captured: Any, context: "DeriveContext") -> str | None:
    answering = answering_of(captured, context)
    return answering.symbol if answering is not None else None
