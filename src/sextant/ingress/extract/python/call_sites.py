"""Writes the call site of one call expression.

Each call is a `call_site` with the same meaning the JVM extractor gives it (D00 §5):
- `receiver` and `result` are value ids, one counter per method, and an argument a call
  produced carries that call's `result` as its `source`.

Arguments are written as the call writes them (ruling R27): the positional ones in order, an
unpacked sequence among them marked `keyword: "*"`, then each keyword one with its name in
`keyword` (`**` for an unpacked mapping). The resolver binds them to parameters.
"""

import ast
from typing import TYPE_CHECKING

from sextant.domain.facts import CallArgument, CallSiteFact, TypeRef
from sextant.ingress.extract.python.calls import CALL, INIT, UNPACKED_POSITIONAL, Callee
from sextant.ingress.extract.python.class_objects import class_object_form
from sextant.ingress.extract.python.frames import UNKNOWN, Scope, known_type
from sextant.ingress.extract.python.imports import CallableType

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader

# The arguments the language reads as a type expression (ruling R37): `cast`'s type and
# `isinstance`'s or `issubclass`'s class, by position.
_TYPE_ARGUMENTS = {
    ("typing#", "cast"): 0,
    ("typing_extensions#", "cast"): 0,
    ("builtins#", "isinstance"): 1,
    ("builtins#", "issubclass"): 1,
}
# A keyword argument unpacked from a mapping (`f(**options)`): its names are not written.
_UNPACKED = "**"


class CallSites:
    """Writes each call of one file's reading."""

    def __init__(self, reader: "BodyReader") -> None:
        self._reader = reader
        self._state = reader.state

    def decorators(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, scope: Scope
    ) -> list[Callee]:
        """Python reads every decorator expression top to bottom before the definition."""
        return [self._decorator(decorator, scope) for decorator in node.decorator_list]

    def apply(
        self,
        callees: list[Callee],
        decorated: CallArgument,
        scope: Scope,
        typed: TypeRef | None = None,
    ) -> CallArgument:
        """Then it applies them from the bottom up, each to the result of the one below
        it. The last result is what the name holds. `typed` is the type of what the first
        one takes, where it is known (a function's: `Callable[R]`, `R` its written return)."""
        current = decorated
        for callee in reversed(callees):
            current = self.invoke(callee, [current], scope, types=[typed])
            typed = known_type(current, scope)
        return current

    def _decorator(self, decorator: ast.expr, scope: Scope) -> Callee:
        if isinstance(decorator, ast.Name | ast.Attribute):
            return self._reader.callees.callee(decorator, scope)
        return self._reader.callees.on_value(
            self._reader.expressions.value(decorator, scope), CALL, scope
        )

    def call(self, node: ast.Call, scope: Scope) -> CallArgument:
        """A call expression: its target, then its arguments as written, then its value."""
        if self._reader.stores.added(node, scope):
            return CallArgument(kind="null")
        formatted = self._reader.expressions.format(node, scope)
        if formatted is not None:
            return formatted
        if self._names_a_new_type(node.func, scope) and len(node.args) == 1 and not node.keywords:
            # Calling a `NewType` hands its argument back (the typing specification): no call
            # runs that the facts could name, and the value is the argument.
            return self._reader.expressions.value(node.args[0], scope)
        callee = self._reader.callees.callee(node.func, scope)
        positional = []
        types: list[TypeRef | None] = []
        type_at = _TYPE_ARGUMENTS.get((str(callee.target.owner), str(callee.target.name)))
        for position, argument in enumerate(node.args):
            if position == type_at:
                positional.append(self._reader.protocols.type_form(argument, scope))
                types.append(class_object_form(argument, scope))
            elif isinstance(argument, ast.Starred):
                # Unpacked into the positional arguments (D00 §5 `keyword: "*"`): how many it
                # fills, and so where every later one lands, is not known. A name keeps its
                # `field` or its `parameter` (which value is unpacked, ruling R9); anything
                # else is `unresolved`.
                unpacked = self._reader.expressions.value(argument.value, scope)
                positional.append(
                    (unpacked if unpacked.kind in ("field", "parameter") else UNKNOWN).model_copy(
                        update={"keyword": UNPACKED_POSITIONAL}
                    )
                )
                types.append(None)
            else:
                positional.append(self._reader.expressions.value(argument, scope))
                types.append(self._reader.names.typed(argument, positional[-1], scope))
        keywords = []
        for keyword in node.keywords:
            keywords.append((keyword.arg, self._reader.expressions.value(keyword.value, scope)))
            types.append(self._reader.names.typed(keyword.value, keywords[-1][1], scope))
        return self.invoke(
            callee,
            self._arguments(positional, keywords),
            scope,
            unpacked=any(isinstance(a, ast.Starred) for a in node.args),
            types=types,
        )

    def _arguments(
        self,
        positional: list[CallArgument],
        keywords: list[tuple[str | None, CallArgument]],
    ) -> list[CallArgument]:
        """The arguments as written (ruling R27): the positional ones in order, then each
        keyword one with its name in `keyword` (`**` for a mapping unpacked into them). The
        resolver binds them to the callee's parameters, by one calling rule for every call
        (`argument_slots.parameter_slots`)."""
        return positional + [
            value.model_copy(update={"keyword": name or _UNPACKED}) for name, value in keywords
        ]

    def invoke(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool = False,
        types: list[TypeRef | None] | None = None,
    ) -> CallArgument:
        """Write the call; the value it gives. A constructor gives the `instance` whose
        `source` is its receiver, as `new` does on the JVM (D00 §5). `types` are the
        arguments' types where the scanner knows them, for the type the call gives."""
        constructs = callee.invoke_kind == "special" and callee.target.name == INIT
        result = None if constructs else scope.body.value_id()
        scope.flow.site(scope.body.ordinal, len(self._state.facts))
        self._state.facts.append(
            CallSiteFact(
                document_id=self._state.context.document_id,
                caller=scope.body.caller,
                target=callee.target,
                invoke_kind=callee.invoke_kind,
                ordinal=scope.body.ordinal,
                receiver=callee.receiver,
                receiver_parameter=callee.receiver_parameter,
                receiver_field=callee.receiver_field,
                receiver_field_kind=callee.receiver_field_kind,
                result=result,
                arguments=arguments,
                guards=list(scope.guards) or None,
                implementation=callee.implementation,
                narrowed=list(callee.narrowed) if callee.narrowed else None,
                narrowed_exact=list(callee.narrowed_exact) if callee.narrowed_exact else None,
            )
        )
        scope.body.ordinal += 1
        if result is not None:
            returned = self._reader.returns.library_returns(
                callee, arguments, scope, unpacked=unpacked, types=types or []
            )
            if isinstance(returned, CallableType):
                scope.body.callables[result] = returned
            elif returned is not None:
                scope.body.returned[result] = returned
                if self._reader.returns.coroutine(callee):
                    scope.body.coroutines.add(result)
            else:
                hinted = self._reader.returns.declared_result(callee)
                if hinted is not None:
                    scope.body.declared[result] = hinted
            return CallArgument(kind="unresolved", source=result)
        libraries = self._state.context.index.libraries
        if callee.receiver is not None and libraries is not None and not unpacked:
            made = libraries.construct(str(callee.target.owner), arguments, types or [])
            if made is not None:
                scope.body.returned[callee.receiver] = made
        if callee.receiver is not None:
            return CallArgument(kind="instance", symbol=callee.target.owner, source=callee.receiver)
        return UNKNOWN

    def _names_a_new_type(self, func: ast.expr, scope: Scope) -> bool:
        """Whether `func` names a `NewType` (`imports.py`), on every binding it has."""
        if not isinstance(func, ast.Name | ast.Attribute):
            return False
        targets = self._reader.names.targets(func, scope)
        return bool(targets) and all(target.kind == "new_type" for target in targets or ())
