"""Answers what a written name or dotted name holds."""

import ast
import builtins
from dataclasses import replace
from typing import TYPE_CHECKING

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor
from sextant.ingress.extract.python.calls import target
from sextant.ingress.extract.python.class_objects import class_of, function_type
from sextant.ingress.extract.python.frames import (
    RECEIVER,
    UNKNOWN,
    Frame,
    Part,
    Scope,
    known_type,
    part,
)
from sextant.ingress.extract.python.imports import Binding, Target, resolve
from sextant.ingress.extract.python.type_refs import BUILTINS, UNION
from sextant.ingress.extract.python.typing_rules import type_symbol
from sextant.ingress.extract.python.written_returns import members

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader


class Names:
    """Answers for each written name of one file's reading."""

    def __init__(self, reader: "BodyReader") -> None:
        self._reader = reader
        self._state = reader.state

    def attribute_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`request.args`: the attribute `args` of a value whose library class is known. A
        class's file writes its type (`Libraries.attribute_type`); the read is a call on the
        class that DEFINES the attribute, named as the attribute, which gives that type — as
        a getter call is on the JVM, so a call made on the result has a receiver to follow.
        None where the value's class or the attribute's type is not known."""
        libraries = self._state.context.index.libraries
        if libraries is None or not isinstance(node.value, ast.Name | ast.Attribute):
            return None
        held = self.declared(node.value, scope)
        if (
            held is None
            and isinstance(node.value, ast.Name)
            and scope.frame is not None
            and node.value.id in scope.frame.local_names
        ):
            # A local name with no written type holds the class of what this body made for it
            # (`sub = web.Application()`), as a call made on the name has that owner.
            made = scope.frame.values.get(node.value.id)
            held = None if made is None else known_type(made, scope)
        if held is None and is_dotted(node.value):
            targets = self.targets(node.value, scope)
            if targets is not None and len(targets) == 1 and targets[0].kind in (None, "variable"):
                # A library's variable, or a name another file of the module writes from one
                # construction (`router = DefaultRouter()`, R23).
                held = self._library_variable(targets[0]) or self._project_variable(targets[0])
        if held is None or class_of(held) is None or held.symbol == UNION:
            return None
        found = libraries.attribute_type(held, node.attr)
        if found is None and self._reader.returns.project_shape(held.symbol) is not None:
            # A class of the module that takes the attribute from a library base
            # (`class R(DefaultRouter)`, `R().urls`): the first class of its lookup order that
            # declares the name answers, where that is a library class.
            defining_entry = next(
                (
                    entry
                    for entry in self._state.hierarchy.order(held.symbol) or ()
                    if node.attr in members(self._state.hierarchy.shape_of(entry.symbol))
                ),
                None,
            )
            if (
                defining_entry is not None
                and self._reader.returns.project_shape(defining_entry.symbol) is None
            ):
                found = libraries.attribute_type(defining_entry, node.attr)
        if found is None:
            return None
        defining, typed = found
        if self._state.rereading:
            # A test read again for its guard (`Guards._fields`) wrote its calls the first time.
            return UNKNOWN
        callee = self._reader.callees.on_value(
            self._reader.expressions.value(node.value, scope), node.attr, scope, declared=held
        )
        made = self._reader.calls.invoke(
            replace(callee, target=target(defining, node.attr)), [], scope
        )
        if made.source is not None and typed is not None:
            scope.body.returned[made.source] = typed
        return made

    def parameter_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`request.method` where `request` is a parameter whose class is not known (approved
        2026-11-23, spec 2026-11-23-python-django-redesign §2 item 13): the read
        `attribute_read` writes for a known class, a call named as the attribute on the value,
        with no owner and no arguments; the resolver names the owner where it can, as it does
        for a method call on such a value. A parameter whose written class neither declares the
        attribute (R23's field) nor has its type written (`attribute_read`) gets the same
        call, which the resolver binds to that class. The value read is the call's result,
        of no known type, so a call made on it has that read as its receiver
        (`request.GET.get('q')`). None where no call is written."""
        if self._state.rereading or not isinstance(node.value, ast.Name) or scope.frame is None:
            return None
        if self.targets(node.value, scope) is not None:
            return None
        held = self.local(node.value.id, scope.frame)
        if held is not None and held.kind == "parameter":
            return self._reader.calls.invoke(
                self._reader.callees.on_value(held, node.attr, scope), [], scope
            )
        return None

    def library_member(self, owner: Target, name: str) -> Target | None:
        """`module.name` for a library module, as the library defines it: a re-export is
        its defining module's (`requests.get` is `requests.api.get`)."""
        index = self._state.context.index
        if owner.member is not None or index.libraries is None or index.owns(owner.module):
            return None
        found = index.libraries.member(owner, name)
        # A closed list (the library's branches bind the name differently) names no one
        # module: the call keeps the owner its own line writes.
        if found is None or len(found) != 1:
            return None
        (defined,) = found
        if defined.member is None or "." in defined.member:
            return None
        return defined

    def is_self(self, node: ast.expr, scope: Scope) -> bool:
        """Whether `node` is the method's receiver. A nested function or a `lambda` sees
        the receiver of the method that holds it, as a JVM lambda body sees `this`."""
        if not isinstance(node, ast.Name):
            return False
        current = scope.frame
        while current is not None:
            if node.id in current.global_names:
                return False
            if node.id in current.local_names:
                return node.id == current.self_name and current.values.get(node.id) is RECEIVER
            current = current.enclosing
        return False

    def class_receiver(self, node: ast.Name, scope: Scope) -> bool:
        """Whether the receiver `node` names is a class (`cls` of a `@classmethod`)."""
        current = scope.frame
        while current is not None:
            if node.id in current.local_names:
                return current.class_receiver
            current = current.enclosing
        return False

    def local(self, name: str, frame: Frame | None) -> CallArgument | None:
        """The value of a function's own name, or None where `name` is not one. A name
        of an enclosing function is the parameter that holds it (`FunctionBodies.closure`), except a
        function with no capture or a class it defines, which is named directly."""
        current, nested = frame, False
        while current is not None:
            if name in current.global_names:
                return None
            if name in current.local_names:
                value = current.values.get(name, UNKNOWN)
                if value is RECEIVER:
                    return UNKNOWN
                if nested and frame is not None and name in frame.captured:
                    return CallArgument(kind="parameter", value=frame.captured[name])
                if nested and value.kind not in ("lambda", "class"):
                    return UNKNOWN
                if nested and value.kind == "lambda" and value.source is not None:
                    # A function of the enclosing body is named by its body alone: where it
                    # was made, with what it captured, is that body's own value id.
                    return CallArgument(kind="lambda", symbol=value.symbol, captures=0)
                if name in current.mutable:
                    # A list can change once it is handed out, as a JVM array that
                    # reaches another call does: the first read gets the literal, a
                    # later read gets `unresolved`.
                    current.mutable.discard(name)
                    # Its class does not change; what it holds may have (OI-324 part 2).
                    typed = value._typed if isinstance(value, Part) else None
                    current.values[name] = (
                        UNKNOWN if typed is None else part(TypeRef(symbol=typed.symbol))
                    )
                return value
            current, nested = current.enclosing, True
        return None

    def targets(self, node: ast.expr, scope: Scope) -> tuple[Target, ...] | None:
        """The symbols a written name or dotted name refers to, through the function's
        own imports and then the module's names. None where its first name is a local
        value: it is followed as a value, not as a symbol."""
        head = node
        while isinstance(head, ast.Attribute):
            head = head.value
        if not isinstance(head, ast.Name):
            return None
        if isinstance(node, ast.Attribute):
            prefix = self.targets(node.value, scope)
            if prefix is None or not prefix or not all(map(self._names_a_namespace, prefix)):
                # An attribute of a value: no symbol names it.
                return None
        current = scope.frame
        while current is not None:
            if head.id in current.global_names:
                break
            if head.id in current.imported:
                local = {head.id: Binding(current.imported[head.id])}
                return resolve(node, local, self._state.context.index)
            if head.id in current.local_names:
                return None
            current = current.enclosing
        return scope.types.lookup(node)

    def _names_a_namespace(self, target: Target) -> bool:
        """Whether an attribute of `target` is a member a symbol names: `target` is a
        module, a class, or a member of a library module, which the import rule reads as
        a module (`imports.member_of`). A variable's attribute is a value's."""
        return (
            target.member is None
            or target.kind == "class"
            or is_builtin_class(target)
            or (target.kind is None and not self._state.context.index.owns(target.module))
        )

    def declared(self, node: ast.expr, scope: Scope) -> TypeRef | None:
        """The type written for a local name, where one is written; for a module-level
        name, the class its file writes to it."""
        if (
            isinstance(node, ast.Name)
            and scope.frame is not None
            and node.id in scope.frame.local_names
        ):
            return scope.frame.declared.get(node.id)
        if (
            isinstance(node, ast.Attribute)
            and scope.frame is not None
            and node.attr in scope.frame.fields
            and self.is_self(node.value, scope)
        ):
            # An `isinstance` test chose this path: the attribute is that class here.
            return scope.frame.fields[node.attr]
        if isinstance(node, ast.Name):
            targets = self.targets(node, scope)
            if targets is not None and len(targets) == 1:
                typed = self._reader.module_types.module_type(targets[0])
                if isinstance(typed, TypeRef):
                    return typed
                if isinstance(typed, str):
                    return TypeRef(symbol=typed)
                return self._project_variable(targets[0])
        if isinstance(node, ast.Attribute) and is_dotted(node):
            # `os.environ[...]`: a variable of a library module, typed by its own file.
            targets = self.targets(node, scope)
            if targets is not None and len(targets) == 1 and targets[0].kind in (None, "variable"):
                return self._library_variable(targets[0])
        return None

    def typed(self, node: ast.expr, value: CallArgument, scope: Scope) -> TypeRef | None:
        """The type of a value the code passes on, where the scanner knows it: the type
        written for the name, else the type of what produced the value."""
        declared = self.declared(node, scope) if isinstance(node, ast.Name) else None
        found = declared or known_type(value, scope)
        if found is None and value.kind == "lambda" and value.symbol is not None:
            # A function of the module, as the callable it is (`type_solving`).
            return function_type(self._reader.returns.project_return(str(value.symbol)))
        return found

    def library_class(self, target: Target) -> bool:
        """Whether `target` is a class a library defines."""
        index = self._state.context.index
        return (
            target.kind is None
            and target.member is not None
            and index.libraries is not None
            and not index.owns(target.module)
            and index.libraries.shape_of(type_symbol(target)) is not None
        )

    def module_class(self, target: Target) -> str | None:
        """The class whose instance (or, for a class object, whose class) a module-level
        name of this file holds: the owner of a call made on the name."""
        typed = self._reader.module_types.module_type(target)
        if typed is None:
            typed = self._library_variable(target)
        if isinstance(typed, TypeRef):
            return class_of(typed)
        return typed if isinstance(typed, str) else None

    def held_class(self, target: Target) -> str | None:
        """The class `X` a module-level name of another file of the module holds, where every
        write in that file gives it a written `type[X]` (`project.ProjectHeaders`). A write
        in a third file is not seen (design 2026-11-06-reading-decorators §3b): the resolver
        follows the name's writes."""
        headers = self._state.context.index.headers
        if (
            headers is None
            or target.member is None
            or "." in target.member
            or target.module == self._state.context.here
        ):
            return None
        return headers.class_object(target.module, target.member)

    def _library_variable(self, target: Target) -> TypeRef | None:
        """The class a variable of a LIBRARY module is written to hold, as its own file writes
        it (R16): the question `ModuleTypes.module_type` answers for this file's names, answered
        for another module's from that module's text."""
        libraries = self._state.context.index.libraries
        if libraries is None or self._state.context.index.owns(target.module):
            return None
        return libraries.variable_type(target)

    def _project_variable(self, target: Target) -> TypeRef | None:
        """The class a module-level name of ANOTHER file of the module holds, where that file
        writes it from one construction of one class (`settings = Settings()`, ruling R23):
        the question `_library_variable` answers for a library's names."""
        headers = self._state.context.index.headers
        if (
            headers is None
            or target.member is None
            or "." in target.member
            or target.module == self._state.context.here
            or target.kind not in (None, "variable")
        ):
            return None
        held = headers.variable_class(target.module, target.member)
        return None if held is None else TypeRef(symbol=held)


def split(target: Target) -> tuple[str, str]:
    """A member target as its owning type and its own name: `app/m#` and `x` for the
    module-level `x`, `app/m/C#` and `x` for the class attribute `C.x`."""
    assert target.member is not None
    path, _, name = target.member.rpartition(".")
    return type_symbol(Target(target.module, path or None)), name


def reference(target: Target) -> CallArgument:
    """A name used as a value: a module or class is a `class` reference, a function a
    function reference (`lambda`), anything else a static `field`."""
    if target.member is None or target.kind == "class" or is_builtin_class(target):
        return CallArgument(kind="class", symbol=type_symbol(target))
    owner, name = split(target)
    if target.kind == "function" or (target.module == BUILTINS and callable(_builtin(name))):
        return CallArgument(
            kind="lambda", symbol=method_descriptor(owner, name, PY_SIGNATURE), captures=0
        )
    return CallArgument(kind="field", symbol=f"{owner}{name}.")


def _builtin(name: str) -> object:
    return getattr(builtins, name, None)


def is_builtin_class(target: Target) -> bool:
    return (
        target.module == BUILTINS
        and target.member is not None
        and isinstance(_builtin(target.member), type)
    )


def is_dotted(node: ast.expr) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)
