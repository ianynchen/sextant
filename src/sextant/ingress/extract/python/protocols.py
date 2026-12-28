"""Writes the protocol call a `for`, a subscript or a type form makes.

`for x in xs` is `xs.__iter__()`, then `__next__()` on the iterator before each pass, each a
call site, as javac writes `iterator()` and `next()` for a for-each loop (`__aiter__` and
`__anext__` for `async for`, whose step is awaited); a comprehension's `for` is the same.
`xs[i]` is `xs.__getitem__(i)`. Subscripting a class or a typing form makes a type, not an item
read: it is the static call `<form>#__class_getitem__`.
"""

import ast

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import SETTER_SUFFIX
from sextant.ingress.extract.python.awaits import Awaits
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import Callee, target
from sextant.ingress.extract.python.frames import UNKNOWN, Scope
from sextant.ingress.extract.python.names import Names, is_builtin_class
from sextant.ingress.extract.python.reading import Reading
from sextant.ingress.extract.python.type_refs import TUPLE
from sextant.ingress.extract.python.typing_rules import type_symbol

# What `for` calls: `type(xs).__iter__(xs)`, then `__next__` on the iterator per pass; and
# what a subscript calls, `type(xs).__getitem__(xs, i)`.
_ITER = "__iter__"
_NEXT = "__next__"
_ASYNC_ITER = "__aiter__"
_ASYNC_NEXT = "__anext__"
_GETITEM = "__getitem__"
# What subscripting a type form calls (ruling R37; plan 2026-11-08 N2): the form's own
# `__class_getitem__`, a static call whose result is the type it makes.
_CLASS_GETITEM = "__class_getitem__"
_SLICE = TypeRef(symbol="builtins/slice#")
_TYPING_MODULES = frozenset({"typing", "typing_extensions"})


class Protocols:
    """Writes the calls the language's own syntax makes, in one file's reading."""

    def __init__(self, reading: Reading, names: Names, callees: Callees, awaits: Awaits) -> None:
        self._reading = reading
        self._names = names
        self._callees = callees
        self._awaits = awaits

    def iterate(self, iterable: ast.expr, scope: Scope, *, asynchronous: bool) -> CallArgument:
        """`iter(xs)`: the value, then `type(xs).__iter__(xs)`; the iterator it gives."""
        value = self._reading.value(iterable, scope)
        name = _ASYNC_ITER if asynchronous else _ITER
        return self._reading.invoke(self._protocol(value, name, iterable, scope), [], scope)

    def step(self, iterator: CallArgument, scope: Scope, asynchronous: bool) -> CallArgument:
        """`next(it)`, at the head of each pass: the element. `async for` awaits what
        `__anext__` returns, so the element has the awaited type."""
        name = _ASYNC_NEXT if asynchronous else _NEXT
        element = self._reading.invoke(self._callees.on_value(iterator, name, scope), [], scope)
        if asynchronous and element.source is not None:
            self._awaits.await_type(element.source, scope, step=True)
        return element

    def _protocol(
        self,
        value: CallArgument,
        name: str,
        node: ast.expr,
        scope: Scope,
        held: TypeRef | None = None,
    ) -> Callee:
        """A protocol method Python looks up on the value's type. A class's own type is its
        metaclass, which this scanner does not read, so on a class the owner is left to
        the resolver."""
        if value.kind == "class":
            return Callee(target(None, name), "virtual", scope.body.value_id())
        on_self = isinstance(node, ast.Attribute) and self._names.is_self(node.value, scope)
        return self._callees.on_value(
            value,
            name,
            scope,
            declared=held or self._names.declared(node, scope),
            on_self=on_self,
            protocol=True,
        )

    def set_attribute(
        self,
        node: ast.Attribute,
        on: CallArgument,
        held: TypeRef | None,
        stored: CallArgument,
        scope: Scope,
    ) -> None:
        """`x.a = v`, `on` the value `x` and `held` its written type: the call of the setter of
        `a`, as `x.setA(v)`."""
        callee = self._protocol(on, node.attr + SETTER_SUFFIX, node.value, scope, held)
        self._reading.invoke(callee, [stored], scope)

    def subscript(
        self,
        node: ast.Subscript,
        scope: Scope,
        name: str = _GETITEM,
        stored: CallArgument | None = None,
    ) -> CallArgument:
        """`xs[i]` is `type(xs).__getitem__(xs, i)`; a store `xs[i] = v` is `__setitem__(i, v)`
        and `del xs[i]` is `__delitem__(i)` (`name`, `stored`). A slice is a `slice` object, which the
        argument grammar does not hold: it is `unresolved`, with the type `slice` for the
        overload it chooses. `pair[1]` on a `tuple[A, B]` is that position's type, the
        typing specification's rule for a tuple. Subscripting a class or a typing form
        (`list[int]`, `Optional[X]`) makes a type: the static call `<form>#__class_getitem__`
        (`_class_getitem`)."""
        if name == _GETITEM and self._names_a_type_form(node.value, scope):
            form = self._form(node.value, scope)
            if form is not None:
                return self._class_getitem(form, node, scope)
            self._reading.value(node.value, scope)
            self._reading.value(node.slice, scope)
            return UNKNOWN
        container = self._reading.value(node.value, scope)
        if name == _GETITEM and container.kind == "class" and container.symbol is not None:
            return self._class_getitem(container.symbol, node, scope)
        if isinstance(node.slice, ast.Slice):
            for bound in (node.slice.lower, node.slice.upper, node.slice.step):
                if bound is not None:
                    self._reading.value(bound, scope)
            index: CallArgument = UNKNOWN
            index_type: TypeRef | None = _SLICE
        else:
            index = self._reading.value(node.slice, scope)
            index_type = self._names.typed(node.slice, index, scope)
        callee = self._protocol(container, name, node.value, scope)
        arguments = [index] if stored is None else [index, stored]
        result = self._reading.invoke(callee, arguments, scope, types=[index_type])
        held = callee.typed
        if (
            held is not None
            and held.symbol == TUPLE
            and len(held.arguments) > 1
            and index.kind == "number"
            and isinstance(index.value, int)
            and -len(held.arguments) <= index.value < len(held.arguments)
            and result.source is not None
        ):
            scope.body.returned[result.source] = held.arguments[index.value]
        return result

    def type_form(self, node: ast.expr, scope: Scope) -> CallArgument:
        """A type expression (ruling R37): a class base, `cast`'s type, `isinstance`'s
        class. A subscript in it makes a type (`__class_getitem__`), whatever its name
        binds to, so it is no `__getitem__` call: it is the form's `__class_getitem__` where the
        form is named (`_form`), and its parts read as before where it is not. Any other part
        is read as a value."""
        if isinstance(node, ast.Subscript):
            form = self._form(node.value, scope)
            if form is not None:
                return self._class_getitem(form, node, scope)
            self.type_form(node.value, scope)
            self.type_form(node.slice, scope)
            return UNKNOWN
        if isinstance(node, ast.Tuple) or (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)
        ):
            for part in node.elts if isinstance(node, ast.Tuple) else [node.left, node.right]:
                self.type_form(part, scope)
            return UNKNOWN
        return self._reading.value(node, scope)

    def _class_getitem(self, form: str, node: ast.Subscript, scope: Scope) -> CallArgument:
        """`form[a, b]` evaluated: the static call `<form>#__class_getitem__` (plan 2026-11-08
        N2), one argument per index element in written order, each read as a type expression
        is (`Annotated[int, Depends(f)]` writes `Depends(f)` and hands its result on). Its
        result is the type form."""
        written = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        arguments = [self.type_form(element, scope) for element in written]
        return self._reading.invoke(
            Callee(target(form, _CLASS_GETITEM), "static"), arguments, scope
        )

    def _form(self, node: ast.expr, scope: Scope) -> str | None:
        """The one type form `node` names, as `_names_a_type_form` reads it: a class of this
        file, a builtin class, a typing form, a library class or a class with type parameters.
        None where it names none of them, or several: the form is not known, and no call is
        written for it."""
        generic = self._names.generic_class(node, scope)
        if generic is not None:
            return generic
        if not self._names_a_type_form(node, scope):
            return None
        targets = self._names.targets(node, scope)
        return type_symbol(targets[0]) if targets is not None and len(targets) == 1 else None

    def _names_a_type_form(self, node: ast.expr, scope: Scope) -> bool:
        """Whether `node` names a class or one of typing's forms, whose subscript is a
        type: a class of this file, a builtin, a typing form, a class a library defines, or a
        class of another file that has type parameters. Any other name imported from a file of
        the module may be a class too; the resolver tells (ruling R37)."""
        if not isinstance(node, ast.Name | ast.Attribute):
            return False
        if self._names.generic_class(node, scope) is not None:
            return True
        targets = self._names.targets(node, scope)
        return bool(targets) and all(
            t.kind == "class"
            or is_builtin_class(t)
            or t.module in _TYPING_MODULES
            or self._names.library_class(t)
            for t in targets or ()
        )
