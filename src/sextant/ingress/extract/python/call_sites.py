"""Writes the call site of one call expression.

Each call is a `call_site` with the same meaning the JVM extractor gives it (D00 §5):
- `receiver` and `result` are value ids, one counter per method, and an argument a call
  produced carries that call's `result` as its `source`.

Arguments are written as the call writes them (ruling R27): the positional ones in order, an
unpacked sequence among them marked `keyword: "*"`, then each keyword one with its name in
`keyword` (`**` for an unpacked mapping). The resolver binds them to parameters.
"""

import ast
import string

from sextant.domain.facts import CallArgument, CallSiteFact, TypeRef
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import (
    CALL,
    FORMAT,
    HOLE,
    INIT,
    STRING,
    UNPACKED_POSITIONAL,
    Callee,
    target,
)
from sextant.ingress.extract.python.class_objects import class_object_form
from sextant.ingress.extract.python.frames import UNKNOWN, Scope, callable_type, known_type
from sextant.ingress.extract.python.name_sources import CallableType
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.place_types import PlaceTypes, expect, takes_a_type
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_refs import constant_type
from sextant.ingress.extract.python.typing_rules import type_ref
from sextant.ingress.extract.python.written_returns import WrittenReturns

# The calls that store the attribute their second argument names.
_SETATTR = frozenset({"builtins#setattr", "builtins/object#__setattr__"})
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

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        returns: WrittenReturns,
        names: Names,
        callees: Callees,
        protocols: Protocols,
        stores: Stores,
        places: PlaceTypes,
    ) -> None:
        self._state = state
        self._reading = reading
        self._returns = returns
        self._names = names
        self._callees = callees
        self._protocols = protocols
        self._stores = stores
        self._places = places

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
            typed = known_type(current, scope) or callable_type(current, scope)
        return current

    def _decorator(self, decorator: ast.expr, scope: Scope) -> Callee:
        if isinstance(decorator, ast.Name | ast.Attribute):
            return self._callees.callee(decorator, scope)
        return self._callees.on_value(self._reading.value(decorator, scope), CALL, scope)

    def call(self, node: ast.Call, scope: Scope) -> CallArgument:
        """A call expression: its target, then its arguments as written, then its value."""
        if self._stores.added(node, scope):
            return CallArgument(kind="null")
        formatted = self.format(node, scope)
        if formatted is not None:
            return formatted
        if self._names_a_new_type(node.func, scope) and len(node.args) == 1 and not node.keywords:
            # Calling a `NewType` hands its argument back (the typing specification): no call
            # runs that the facts could name, and the value is the argument.
            return self._reading.value(node.args[0], scope)
        on_self = self._callees.of_named_parent(node, scope)
        callee = on_self or self._callees.callee(node.func, scope)
        written = node.args if on_self is None else node.args[1:]
        given = [*written, *(keyword.value for keyword in node.keywords)]
        names = [*(None for _ in written), *(k.arg or _UNPACKED for k in node.keywords)]
        # A `lambda` is read after the other arguments: what they are fills the type variables
        # its place is written with (`map(lambda user: ..., users)`).
        late = [isinstance(one, ast.Lambda) and takes_a_type(one) for one in given]
        arguments = [
            CallArgument(kind="lambda" if after else "unresolved", keyword=name)
            for after, name in zip(late, names, strict=True)
        ]
        types: list[TypeRef | None] = [None] * len(given)
        type_at = _TYPE_ARGUMENTS.get((str(callee.target.owner), str(callee.target.name)))
        for position in sorted(range(len(given)), key=lambda at: late[at]):
            argument = given[position]
            if takes_a_type(argument):
                places = self._places.of_arguments(node, callee, arguments, types, scope)
                expect(argument, places.get(position), self._state.expected)
            if position == type_at and position < len(written):
                value = self._protocols.type_form(argument, scope)
                typed = class_object_form(argument, scope)
            elif isinstance(argument, ast.Starred):
                # Unpacked into the positional arguments (D00 §5 `keyword: "*"`): how many it
                # fills, and so where every later one lands, is not known. A name keeps its
                # `field` or its `parameter` (which value is unpacked, ruling R9); anything
                # else is `unresolved`.
                unpacked = self._reading.value(argument.value, scope)
                value = unpacked if unpacked.kind in ("field", "parameter") else UNKNOWN
                value, typed = value.model_copy(update={"keyword": UNPACKED_POSITIONAL}), None
            else:
                value = self._reading.value(argument, scope)
                typed = self._argument_type(argument, value, scope)
            # Written as ruling R27 states: the positional ones in order, then each keyword one
            # with its name in `keyword` (`**` for a mapping unpacked into them). The resolver
            # binds them to the callee's parameters, by one calling rule for every call
            # (`argument_slots.parameter_slots`).
            name = names[position]
            arguments[position] = (
                value if name is None else value.model_copy(update={"keyword": name})
            )
            types[position] = typed
        result = self.invoke(
            callee,
            arguments,
            scope,
            unpacked=any(isinstance(a, ast.Starred) for a in node.args),
            types=types,
        )
        self._made_with_type_arguments(node.func, result, scope)
        self._named_store(node, callee, arguments, scope)
        return result

    def _named_store(
        self, node: ast.Call, callee: Callee, arguments: list[CallArgument], scope: Scope
    ) -> None:
        """`setattr(x, "a", v)` and `object.__setattr__(x, "a", v)` store as `x.a = v` does."""
        named = f"{callee.target.owner}{callee.target.name}"
        if named not in _SETATTR or len(node.args) != 3 or node.keywords:
            return
        *given, name, value = arguments
        if name.kind != "string":
            return
        on = node.args[0]
        # The object was read as the call's argument; the method's own is not one of them.
        for read in given:
            self._state.read_once[id(on)] = read
        self._stores.store(ast.Attribute(on, str(name.value), ast.Store()), value, scope)
        self._state.read_once.pop(id(on), None)

    def _made_with_type_arguments(self, func: ast.expr, result: CallArgument, scope: Scope) -> None:
        """`Box[One](...)` gives a `Box[One]`, whatever its constructor's arguments are."""
        if not isinstance(func, ast.Subscript) or result.source is None:
            return
        owner = self._names.generic_class(func.value, scope)
        written = None if owner is None else type_ref(func, scope.types)
        if written is not None and written.symbol == owner:
            scope.body.returned[result.source] = written

    def _argument_type(self, node: ast.expr, value: CallArgument, scope: Scope) -> TypeRef | None:
        """The type of an argument: a literal's own class (`None` in `next(xs, None)`), else
        what the scanner knows of the value."""
        if isinstance(node, ast.Constant):
            return constant_type(node)
        return self._names.typed(node, value, scope)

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
                read=callee.read or None,
                receiver_value=callee.receiver_value,
                narrowed_exact=list(callee.narrowed_exact) or None,
            )
        )
        scope.body.ordinal += 1
        if result is not None:
            returned = self._returns.library_returns(
                callee, arguments, scope, unpacked=unpacked, types=types or []
            )
            if isinstance(returned, CallableType):
                scope.body.callables[result] = returned
            elif returned is not None:
                scope.body.returned[result] = returned
                if self._returns.coroutine(callee):
                    scope.body.coroutines.add(result)
            else:
                hinted = self._returns.declared_result(callee)
                if hinted is not None:
                    scope.body.declared[result] = hinted
            return CallArgument(kind="unresolved", source=result)
        libraries = self._state.context.index.libraries
        if callee.receiver is not None and libraries is not None and not unpacked:
            made = libraries.construct(str(callee.target.owner), arguments, types or [])
            if made is not None:
                scope.body.returned[callee.receiver] = made
                if made.symbol != str(callee.target.owner):
                    # `__new__` is written to give another class: this makes no such instance.
                    return CallArgument(kind="unresolved", source=callee.receiver)
        if callee.receiver is not None:
            return CallArgument(kind="instance", symbol=callee.target.owner, source=callee.receiver)
        return UNKNOWN

    def _names_a_new_type(self, func: ast.expr, scope: Scope) -> bool:
        """Whether `func` names a `NewType` (`imports.py`), on every binding it has."""
        if not isinstance(func, ast.Name | ast.Attribute):
            return False
        targets = self._names.targets(func, scope)
        return bool(targets) and all(target.kind == "new_type" for target in targets or ())

    def format(self, node: ast.Call, scope: Scope) -> CallArgument | None:
        """`"...".format(...)` on a string literal: the template its text makes, each
        replacement field a `{}` filled by its argument, by position, by number or by name
        (D00 §5 `concat`, as `_concat` writes it). None, the call unread as before, where a
        field has a conversion, a format spec, an attribute or an index, where automatic and
        numbered fields are mixed, where an argument is unpacked, or where a field has no
        argument: Python raises for the last two of those, and the others make text this
        reader does not model. So is a text that holds `{}` (`{{}}`) beside a field: the
        template cannot tell it from a hole (OI-519)."""
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == FORMAT
            and isinstance(func.value, ast.Constant)
            and isinstance(func.value.value, str)
            and not any(isinstance(a, ast.Starred) for a in node.args)
            and all(k.arg is not None for k in node.keywords)
        ):
            return None
        named = {str(k.arg): k.value for k in node.keywords}
        try:
            fields = list(string.Formatter().parse(func.value.value))
        except ValueError:
            return None
        template: list[str] = []
        holes: list[ast.expr] = []
        automatic, numbered = 0, False
        filled: ast.expr | None
        for literal, name, spec, conversion in fields:
            template.append(literal)
            if name is None:
                continue
            if spec or conversion is not None:
                return None
            if name == "":
                filled = node.args[automatic] if automatic < len(node.args) else None
                automatic += 1
            elif name.isdigit():
                numbered = True
                filled = node.args[int(name)] if int(name) < len(node.args) else None
            elif name.isidentifier():
                filled = named.get(name)
            else:
                return None
            if filled is None or (automatic > 0 and numbered):
                return None
            holes.append(filled)
            template.append(HOLE)
        if "".join(template).count(HOLE) != len(holes):
            # The text holds a `{}` (`{{}}`), which the template cannot tell from a hole.
            return None
        # Python evaluates every argument, in the order written, before it formats.
        values = {id(a): self._reading.value(a, scope) for a in [*node.args, *named.values()]}
        text = "".join(template)
        if not holes:
            return CallArgument(kind="string", value=text)
        site = Callee(target(STRING, FORMAT), "dynamic")
        produced = self.invoke(site, [values[id(h)] for h in holes], scope)
        return CallArgument(kind="concat", value=text, source=produced.source)
