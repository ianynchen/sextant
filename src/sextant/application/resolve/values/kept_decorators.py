"""Tells whether the decorators above a function keep it (`def keep[F](f: F) -> F`, as
`typing.override` is written): the name is then still that function."""

from collections.abc import Mapping
from typing import Any

from sextant.application.resolve.base.type_arguments import substituted
from sextant.application.resolve.base.value_index import UNRESOLVED, Kept
from sextant.application.resolve.base.written_types import TypeReads, same_type
from sextant.application.resolve.values.terms import READ_CALLEES
from sextant.application.resolve.values.walking import Walking
from sextant.domain.facts import TypeRef
from sextant.domain.symbols import ANY_TYPE, bare_descriptor, with_descriptor
from sextant.domain.type_solving import (
    ASYNC_ITERATORS,
    AWAITABLES,
    CALLABLE_TYPE,
    CALLABLE_TYPES,
    COROUTINE,
)


class KeptDecorators:
    """One per walk: it reads the call edges a binding round changes."""

    def __init__(self, walk: Walking) -> None:
        self._walk = walk
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._keeps: Kept[str, bool] = Kept()

    def keeps_type(self, decorated: str) -> bool:
        """Whether every write of the decorated name `decorated` is a decorator call whose
        decorator's written signature, its type variables filled by what it takes (ruled
        2026-12-02; `type_solving`), gives a callable whose call gives what the function
        declares (`def d[F](f: F) -> F`, `def d[**P, T](f: Callable[P, T]) -> Callable[P,
        T]`, a factory's `singleton(key)(f)` returning such a `d`), applied to the function or
        to another such call: the function's own declaration still describes the name's
        call."""
        return self._keeps.get(
            decorated, self._walk.deps, lambda: (self._every_write_keeps(decorated), True)
        )

    def _every_write_keeps(self, decorated: str) -> bool:
        if self._index.edges.writers.get(decorated) or self._index.writes.constants.get(decorated):
            return False
        produced = self._index.writes.produced.get(decorated, ())
        return bool(produced) and all(
            self._kept_return(writer, entry) is not None for writer, entry in produced
        )

    def keeps(self, decorated: str, function: str) -> bool:
        """Whether the decorated name `decorated` is still its `function` (bare): by
        `keeps_type`, or, for a decorator of a library, by the type its written signature gives
        the name, a callable that gives what the function is written to give (of an `async def`
        too, as the scanner writes it)."""
        held = self._index.declared.declared_fields.get(decorated) or {}
        gives = held.get("arguments") or []
        written = self._index.declared.declared_returns.get(function)
        return self.keeps_type(decorated) or (
            held.get("symbol") in CALLABLE_TYPES
            and bool(gives)
            and written is not None
            and same_type(gives[-1], written)
        )

    def _kept_return(self, method: str, entry: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """What a call of the value `entry` gives where every decorator call that made it
        keeps it: a function's written return, or what a decorator call on a value that
        keeps one gives, where its written signature gives the same. None for anything
        else."""
        if entry.get("kind") == "lambda":
            function = bare_descriptor(str(entry.get("symbol")))
            written = self._index.declared.declared_returns.get(function)
            if (
                written is None
                or with_descriptor(method, function) not in self._index.declared.coroutines
                or written.get("symbol") in ASYNC_ITERATORS
            ):
                return written
            # A call of an `async def` gives a coroutine of what it writes.
            unknown = {"symbol": ANY_TYPE}
            return {"symbol": COROUTINE, "arguments": [unknown, unknown, written]}
        if entry.get("kind") != UNRESOLVED:
            return None
        source = entry.get("source")
        ordinals = (
            () if source is None else self._index.edges.producers.get((method, int(source)), ())
        )
        site = None if not ordinals else self._index.calls.sites.get((method, min(ordinals)))
        if site is not None:
            self._walk.depends((READ_CALLEES, (method, min(ordinals))))
        callees = (
            () if site is None else self._index.call_edges.callees.get((method, min(ordinals)), ())
        )
        arguments = [] if site is None else site.get("arguments") or []
        if not callees or len(arguments) != 1:
            return None
        (argument,) = arguments
        given = self._kept_return(method, argument)
        if given is None:
            return None
        taken = TypeRef(symbol=CALLABLE_TYPE, arguments=[TypeRef.model_validate(given)])
        for callee in callees:
            written = self._index.declared.declared_returns.get(bare_descriptor(callee))
            parameter = self._index.declared.declared_parameters.get((callee, 0))
            if written is None or parameter is None:
                return None
            solved = {
                name: typed.model_dump(exclude_none=True)
                for name, typed in self._types.type_variables(
                    [TypeRef.model_validate(parameter)], [taken]
                ).items()
            }
            # The decorator's result, and what calling it gives: a callable's last argument.
            made = substituted(written, solved)
            held = made.get("arguments") or []
            gives = (
                substituted(held[-1], solved)
                if made.get("symbol") in CALLABLE_TYPES and held
                else None
            )
            if gives is None or not same_type(_awaited(gives), _awaited(given)):
                return None
        return given


def _awaited(written: Mapping[str, Any]) -> Mapping[str, Any]:
    """`written`, each awaitable of a type as one: a decorator that takes `Awaitable[R]` and
    gives `Coroutine[Any, Any, R]` keeps what awaiting the function's call gives."""
    held = written.get("arguments") or []
    if written.get("symbol") not in AWAITABLES or not held:
        return written
    return {"symbol": COROUTINE, "arguments": [held[-1]]}
