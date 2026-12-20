"""Gives the type an `await` reads off a value."""

import ast

from sextant.domain.facts import CallArgument, CallSiteFact, TypeRef
from sextant.domain.type_solving import AWAIT, AWAITABLES, GENERATOR
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.frames import Scope
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.written_returns import WrittenReturns, members


class Awaits:
    """Reads each `await` of one file's reading."""

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        returns: WrittenReturns,
        names: Names,
        callees: Callees,
    ) -> None:
        self._state = state
        self._reading = reading
        self._returns = returns
        self._names = names
        self._callees = callees

    def awaited_call(self, result: int, written: int, scope: Scope) -> None:
        """`await f()` (U8): the call that gave `result` is marked `awaited` (D00 §5), and the
        value has the awaited type (`await_type`)."""
        for at in range(len(self._state.facts) - 1, written - 1, -1):
            site = self._state.facts[at]
            if isinstance(site, CallSiteFact) and site.result == result:
                self._state.facts[at] = site.model_copy(update={"awaited": True})
                self.await_type(result, scope)
                return

    def await_value(self, node: ast.expr, value: CallArgument, scope: Scope) -> CallArgument:
        """`await <name>` (`t = f(); await t`, inside U8): Python calls the value's
        `__await__`, written as that protocol call (as `async for` writes `__anext__`), marked
        `awaited`; its result is the value read through `await`, typed by `await_type`. The
        name itself keeps its value (`t.cancel()`)."""
        typed = self._names.typed(node, value, scope)
        written = len(self._state.facts)
        result = self._reading.invoke(
            self._callees.on_value(value, AWAIT, scope, declared=typed), [], scope
        )
        if result.source is None:
            return result
        for at in range(len(self._state.facts) - 1, written - 1, -1):
            site = self._state.facts[at]
            if isinstance(site, CallSiteFact) and site.result == result.source:
                self._state.facts[at] = site.model_copy(update={"awaited": True})
                break
        scope.body.returned.pop(result.source, None)
        if typed is not None:
            scope.body.returned[result.source] = typed
        if value.kind == "unresolved" and value.source in scope.body.coroutines:
            scope.body.coroutines.add(result.source)
        self.await_type(result.source, scope)
        return result

    def await_type(self, result: int, scope: Scope, *, step: bool = False) -> None:
        """The type awaiting the value `result` gives, from written signatures only (U8, and
        `async for`'s step): a written `Awaitable[X]` or `Coroutine[..., X]`'s last argument,
        else what the class's `__await__`, found through its lookup order, writes its
        `Generator` to return. Never the awaitable class itself: where no such type is
        written, the value has none. A call of a library `async def` is not read again: its
        written return is the awaited value (U9). A class that defines no `__await__` keeps its type: it is
        what the `async def` that gave it writes it returns, the facts' reading of `async
        def`; so does a class whose order is not read, as before, except for `async for`'s
        `step`, which drops it, as before (review 1, minor 6)."""
        typed = scope.body.returned.get(result)
        if typed is None or result in scope.body.coroutines:
            # An `async def`'s call is already its written return, the awaited value (U9).
            return
        awaited: TypeRef | None = typed
        if typed.symbol in AWAITABLES:
            awaited = typed.arguments[-1] if typed.arguments else None
        else:
            order = self._state.hierarchy.order(typed.symbol)
            shapes = (
                None if order is None else [self._state.hierarchy.shape_of(e.symbol) for e in order]
            )
            if step and (shapes is None or not all(shapes)):
                awaited = None
            elif shapes is not None and all(shapes) and any(AWAIT in members(s) for s in shapes):
                found = self._returns.returns_on(typed, AWAIT, [], [], unpacked=False)
                awaited = (
                    found.arguments[-1]
                    if isinstance(found, TypeRef)
                    and found.symbol == GENERATOR
                    and len(found.arguments) == 3
                    else None
                )
        if awaited is None:
            scope.body.returned.pop(result, None)
        else:
            scope.body.returned[result] = awaited
