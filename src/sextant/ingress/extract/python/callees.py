"""Names the target a call calls.

What a call names (D00 §5):
- `invoke_kind` is `static` for a function, `virtual` for a call on an object and `special`
  for a constructor (`<init>`) and for `super().m()`;
- a call on a value whose type this file does not write names its receiver's value id and
  leaves the owner to the resolver.

A call's owner is the type the code writes for its receiver (design
2026-11-06-reading-decorators §3b), with `declared` evidence as every written type.
"""

import ast
from dataclasses import replace

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import PY_SIGNATURE, member_name, method_descriptor
from sextant.ingress.extract.python.calls import CALL, INIT, STRING, Callee, target
from sextant.ingress.extract.python.class_objects import TYPE_OF, class_object_held, class_of
from sextant.ingress.extract.python.frames import UNKNOWN, Part, Scope, hinted, known_type
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.name_sources import CallableType, Target
from sextant.ingress.extract.python.names import Names, is_builtin_class, is_dotted, split
from sextant.ingress.extract.python.narrowing import (
    Narrowed,
    classes_of_union,
    one_of,
    ruled_out_exactly,
    unnarrow,
)
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.type_refs import BUILTINS, UNION
from sextant.ingress.extract.python.typing_rules import type_symbol
from sextant.ingress.extract.python.written_attributes import WrittenAttributes
from sextant.ingress.extract.python.written_returns import WrittenReturns, members


class Callees:
    """Names the target of each call of one file's reading."""

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        module_types: ModuleTypes,
        returns: WrittenReturns,
        attributes: WrittenAttributes,
        names: Names,
    ) -> None:
        self._state = state
        self._reading = reading
        self._module_types = module_types
        self._returns = returns
        self._attributes = attributes
        self._names = names

    def callee(self, func: ast.expr, scope: Scope) -> Callee:
        """What `func(...)` calls. A name this file binds to a class is that class's
        `<init>`; to a function, or to a member of another module, a static call on its
        module type — whether that member is a class is in a file this scanner does not
        read, so the resolver decides. A call on a value names its receiver."""
        names, methods = self._names, self._state.methods
        if isinstance(func, ast.Attribute):
            if _is_super(func.value, scope):
                unnarrow(scope)
                return self._super(func.attr, scope)
            # `Base.__init__(self, …)` calls the method this scanner names `<init>`.
            attr = INIT if func.attr == "__init__" else func.attr
            if names.is_self(func.value, scope):
                unnarrow(scope)
                return Callee(target(scope.owner, attr), "virtual")
            if isinstance(func.value, ast.Attribute):
                read = self.attribute_read(func.value, scope)
                if read is not None:
                    return self.on_value(read, attr, scope)
            owners = names.targets(func.value, scope) if is_dotted(func.value) else None
            if owners is not None and len(owners) == 1:
                owner = owners[0]
                defined = names.library_member(owner, attr)
                if defined is not None:
                    return Callee(target(*split(defined)), "static")
                held = (
                    names.held_class(Target(owner.module, attr)) if owner.member is None else None
                )
                if held is not None:
                    # `routing.APIRouter(...)`, the name holding the class `X`: its construction.
                    return Callee(
                        target(held, INIT),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(Target(owner.module, attr)),
                    )
                if owner.member is None or owner.kind == "class" or is_builtin_class(owner):
                    return Callee(target(type_symbol(owner), attr), "static")
                if owner.kind in (None, "variable"):
                    return Callee(
                        target(names.module_class(owner), attr),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(owner),
                    )
            if owners is not None and len(owners) > 1:
                return Callee(
                    target(None, attr),
                    "virtual",
                    scope.body.value_id(),
                    receiver_field=self._closed_list_field(func.value, scope),
                )
            value = self._reading.value(func.value, scope)
            on_self = isinstance(func.value, ast.Attribute) and names.is_self(
                func.value.value, scope
            )
            declared = names.declared(func.value, scope)
            tested = (
                declared
                if on_self
                and isinstance(func.value, ast.Attribute)
                and scope.frame is not None
                and scope.frame.fields.get(func.value.attr) is declared
                else None
            )
            return self.on_value(
                value, attr, scope, declared=declared, on_self=on_self, tested=tested
            )
        if isinstance(func, ast.Name):
            if names.is_self(func, scope):
                unnarrow(scope)
                if names.class_receiver(func, scope):
                    # `cls()` constructs the class the method was called through: this
                    # class or a subclass, the closed list a virtual `<init>` reads (R37).
                    return Callee(target(scope.owner, INIT), "virtual")
                return Callee(target(scope.owner, CALL), "virtual")
            targets = names.targets(func, scope)
            if targets is None:
                local = names.local(func.id, scope.frame)
                if local is not None and local.kind == "lambda" and local.symbol in methods:
                    method_owner, method_name = methods[str(local.symbol)]
                    return Callee(target(method_owner, method_name), "static")
                if local is not None and local.kind == "class" and local.symbol is not None:
                    return Callee(target(local.symbol, INIT), "special", scope.body.value_id())
                return self.on_value(
                    local or UNKNOWN, CALL, scope, declared=names.declared(func, scope)
                )
            if len(targets) == 1:
                named = targets[0]
                if named.kind == "class" or is_builtin_class(named):
                    return Callee(
                        target(type_symbol(named), INIT), "special", scope.body.value_id()
                    )
                if named.kind == "variable":
                    typed = self._module_types.module_type(named)
                    receiver = scope.body.value_id()
                    if isinstance(typed, TypeRef) and typed.symbol != TYPE_OF:
                        # The name holds an instance of a generic class: its `__call__`,
                        # with the instance's type arguments.
                        return Callee(
                            target(typed.symbol, CALL),
                            "virtual",
                            receiver,
                            receiver_field=_field_of(named),
                            typed=typed,
                        )
                    if isinstance(typed, TypeRef):
                        # The name holds the class `X` (a written `type[X]`): calling it
                        # constructs `X` or a subclass, as `cls()` does (R37).
                        return Callee(
                            target(class_of(typed), INIT),
                            "virtual",
                            receiver,
                            receiver_field=_field_of(named),
                        )
                    if isinstance(typed, CallableType):
                        # The name holds a callable: what calling it gives is read with
                        # its arguments, as for a call's own result.
                        scope.body.callables[receiver] = typed
                    return Callee(
                        target(typed if isinstance(typed, str) else None, CALL),
                        "virtual",
                        receiver,
                        receiver_field=_field_of(named),
                    )
                held = names.held_class(named)
                if held is not None:
                    # Another file's name that holds the class `X`: the same construction.
                    return Callee(
                        target(held, INIT),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(named),
                    )
                if named.member is not None and named.kind in (None, "function"):
                    method_owner, method_name = split(named)
                    return Callee(target(method_owner, method_name), "static")
            if len(targets) > 1:
                return Callee(
                    target(None, CALL),
                    "virtual",
                    scope.body.value_id(),
                    receiver_field=self._closed_list_field(func, scope),
                )
        return self.on_value(self._reading.value(func, scope), CALL, scope)

    def _super(self, name: str, scope: Scope) -> Callee:
        """`super().m()` from a method: `special` on the class's first written parent, as
        the JVM's `super.m()` names the direct superclass. The `super()` call itself is
        the receiver, as `aload_0` is, and is not written."""
        if scope.super_owner is not None:
            return self._parents(scope.super_owner, name, scope)
        method = INIT if name == "__init__" else name
        return Callee(target(None, method), "virtual", scope.body.value_id())

    def of_named_parent(self, node: ast.Call, scope: Scope) -> Callee | None:
        """`Base.m(self, …)` in a method of a class below `Base`: the call `super().m(…)` is,
        naming its class, with the method's own object as the receiver and no argument. It runs
        `Base`'s method on every object, which `implementation` says; `super()` runs the next
        class's (`Dispatch.next_owners`)."""
        func, given = node.func, node.args[0] if node.args else None
        if (
            not isinstance(func, ast.Attribute)
            or not isinstance(given, ast.Name)
            or not is_dotted(func.value)
            or not self._names.is_self(given, scope)
            or self._names.class_receiver(given, scope)
        ):
            return None
        parent = self._names.class_named(func.value, scope)
        if parent is None or parent not in self._parents_of(scope.owner):
            return None
        unnarrow(scope)
        callee = self._parents(parent, func.attr, scope)
        runs = method_descriptor(parent, str(callee.target.name), PY_SIGNATURE)
        return replace(callee, implementation=runs)

    def _parents_of(self, owner: str) -> frozenset[str]:
        """The classes above `owner`; its written parents where one of them is not read."""
        order = self._state.hierarchy.order(owner)
        if order is None:
            shape = self._state.hierarchy.shape_of(owner)
            order = [] if shape is None else [*(shape.bases or ())]
        return frozenset(entry.symbol for entry in order) - {owner}

    def _parents(self, parent: str, name: str, scope: Scope) -> Callee:
        """A call of `parent`'s method on the method's own object."""
        method = INIT if name == "__init__" else name
        itself = None if scope.owner is None else TypeRef(symbol=scope.owner)
        return Callee(target(parent, method), "special", typed=itself)

    def on_value(
        self,
        value: CallArgument,
        name: str,
        scope: Scope,
        *,
        declared: TypeRef | None = None,
        on_self: bool = False,
        protocol: bool = False,
        tested: TypeRef | None = None,
    ) -> Callee:
        """A call named `name` on `value`. The owner is the type written for it where
        there is one; else it is left to the resolver, and the receiver is named. A
        `protocol` call (one syntax makes, `xs[i]`, `for x in xs`) on a value of type
        `type[X]` runs on the class object, never on an `X`: no owner, and the resolver
        reads the class (ruling R37). `tested` is the type an `isinstance` test gives an
        attribute of the receiver (`self.s`); where a test narrows to several classes, the
        call names them (`receiver_value`, U6)."""
        if value.kind == "class" and value.symbol is not None:
            return Callee(target(value.symbol, name), "static")
        if value.kind == "instance" and value.symbol is not None:
            made = None if value.source is None else scope.body.returned.get(value.source)
            return Callee(
                target(value.symbol, name),
                "virtual",
                value.source,
                typed=made or TypeRef(symbol=value.symbol),
            )
        if value.kind in ("string", "concat"):
            declared = TypeRef(symbol=STRING)
        if isinstance(value, Narrowed):
            # The `isinstance` test chose this branch: the value is that class here, whatever
            # its annotation says it may be.
            declared = value._typed
            tested = declared
        if declared is None:
            declared = known_type(value, scope)
        # What a function of this file declares the value is: it names no owner (the body's
        # returns run, and the resolver follows them), and types only what is read off it.
        by_hint = False
        if declared is None:
            declared = hinted(value, scope)
            if declared is None and value.kind == "field" and on_self and value.symbol:
                # `self.client`: what the class declares the attribute holds. Its writes, which
                # the resolver follows (ruling R33), are what the object holds.
                declared = self._attributes.declared_field_on(
                    TypeRef(symbol=scope.owner), member_name(str(value.symbol))
                )
            by_hint = declared is not None
        held = class_object_held(declared)
        if protocol and held is not None:
            declared = None
        elif name == CALL and held is not None:
            # Calling a class object constructs it (R37): `X` or a subclass, as `cls()` is.
            name = INIT
            declared = held
            by_hint = False
        owner = None if by_hint else class_of(declared)
        several = value if value.kind == "merge" else None
        exact = ruled_out_exactly(tested) if tested is declared and not by_hint else ()
        left = classes_of_union(tested)
        if exact and owner is not None:
            # The resolver says whether the class an exact-type test ruled out comes back (a
            # subclass of it fails the test), so one class left is no owner here (U7).
            left, owner = (owner,), None
        if owner is None and tested is declared:
            # A type test leaves several classes: the object is of one of those.
            several = one_of(left) or several
        if value.kind == "parameter" and isinstance(value.value, int):
            return Callee(
                target(owner, name),
                "virtual",
                None if owner is not None else scope.body.value_id(),
                receiver_parameter=value.value,
                typed=declared,
                receiver_value=several,
                narrowed_exact=exact,
            )
        receiver = value.source if value.source is not None else scope.body.value_id()
        if value.kind == "field":
            return Callee(
                target(owner, name),
                "virtual",
                receiver,
                receiver_field=value.symbol,
                receiver_field_kind="instance" if on_self else None,
                typed=declared,
                hinted=by_hint,
                receiver_value=several,
                narrowed_exact=exact,
            )
        return Callee(
            target(owner, name),
            "virtual",
            receiver,
            typed=declared,
            hinted=by_hint,
            receiver_value=several,
            narrowed_exact=exact,
        )

    def _closed_list_field(self, node: ast.expr, scope: Scope) -> str | None:
        """The static field a module-level name bound to a closed list is read as."""
        if (
            isinstance(node, ast.Name)
            and scope.types.names.get(node.id) is not None
            and (scope.frame is None or self._names.local(node.id, scope.frame) is None)
        ):
            return f"{self._state.context.here}#{node.id}."
        return None

    def attribute_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`request.args`: the attribute `args` of a value whose library class is known. A
        class's file writes its type (`Libraries.attribute_type`); the read is a call on the
        class that DEFINES the attribute, named as the attribute, which gives that type — as
        a getter call is on the JVM, so a call made on the result has a receiver to follow.
        None where the value's class or the attribute's type is not known."""
        libraries = self._state.context.index.libraries
        if libraries is None or not isinstance(node.value, ast.Name | ast.Attribute):
            return None
        on_class = self._class_attribute_read(node, node.value, scope)
        if on_class is not None:
            return on_class
        held = self._names.declared(node.value, scope)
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
            targets = self._names.targets(node.value, scope)
            if targets is not None and len(targets) == 1 and targets[0].kind in (None, "variable"):
                # A library's variable, or a name another file of the module writes from one
                # construction (`router = DefaultRouter()`, R23).
                held = self._names.library_variable(targets[0]) or self._names.project_variable(
                    targets[0]
                )
        if held is None or class_of(held) is None or held.symbol == UNION:
            return None
        found = libraries.attribute_type(held, node.attr)
        if found is None and self._returns.project_shape(held.symbol) is not None:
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
                and self._returns.project_shape(defining_entry.symbol) is None
            ):
                found = libraries.attribute_type(defining_entry, node.attr)
        if found is None:
            return None
        defining, typed = found
        if typed is not None:
            typed = self._attributes.library_read(defining, node.attr, typed, held)
        return self._getter(node, scope, defining, typed, declared=held)

    def _class_attribute_read(
        self, node: ast.Attribute, owner: ast.Name | ast.Attribute, scope: Scope
    ) -> CallArgument | None:
        """`Order.objects`: an attribute of a class itself, or of `cls`, that a descriptor of the
        class or its metaclass gives (`WrittenAttributes`); None for any other read."""
        names, named = self._names, None
        if isinstance(owner, ast.Name) and names.is_self(owner, scope):
            named = scope.owner if names.class_receiver(owner, scope) else None
        elif is_dotted(owner):
            named = names.class_named(owner, scope)
        if named is None:
            return None
        written = self._attributes.class_attribute(named, node.attr)
        if written is not None:
            field, typed = written
            if typed is None:
                # What the descriptor gives for no object is not written: never what a read of
                # the field gives, which is an object's.
                return UNKNOWN
            read = Part(kind="field", symbol=field)
            read._typed = typed
            return read
        found = self._attributes.metaclass_attribute(named, node.attr)
        if found is None:
            return None
        metaclass, typed = found
        if metaclass is not None:
            return self._getter(node, scope, metaclass, typed)
        # No method the class has: what its type file says every attribute it lacks holds.
        read = Part(kind="field", symbol=f"{named}{node.attr}.")
        read._typed = typed
        return read

    def _getter(
        self,
        node: ast.Attribute,
        scope: Scope,
        defining: str,
        typed: TypeRef | None,
        declared: TypeRef | None = None,
    ) -> CallArgument:
        """The call an attribute read is: named as the attribute, on the class that defines
        it, giving the type that class writes for it."""
        if self._state.rereading:
            # A test read again for its guard (`Guards._fields`) wrote its calls the first time.
            return UNKNOWN
        callee = self.on_value(
            self._reading.value(node.value, scope), node.attr, scope, declared=declared
        )
        read = replace(callee, target=target(defining, node.attr), read=True)
        made = self._reading.invoke(read, [], scope)
        if made.source is not None and typed is not None:
            scope.body.returned[made.source] = typed
        return made

    def value_read(
        self,
        node: ast.Attribute,
        base: CallArgument,
        scope: Scope,
        declared: TypeRef | None = None,
    ) -> CallArgument | None:
        """`request.method`, `hub.reg.name`: an attribute read on the value `base`, whose class or
        whose attribute's type this file does not know (approved 2026-11-23, spec
        2026-11-23-python-django-redesign §2 item 13, for a parameter; 2026-12-23 for every value):
        the read `attribute_read` writes for a known class, a site named as the attribute, marked
        `read`, with no arguments; the resolver names the owner where the facts leave it out. The
        value read is the site's result, so a call made on it has that read as its receiver. None
        where the facts do not name `base`, or it is a class, whose attribute is a name."""
        if self._state.rereading or (
            base.source is None and base.kind not in ("parameter", "field", "instance")
        ):
            return None
        if self._names.names_a_namespace(self._names.targets(node.value, scope)):
            return None
        on_self = isinstance(node.value, ast.Attribute) and self._names.is_self(
            node.value.value, scope
        )
        callee = self.on_value(base, node.attr, scope, declared=declared, on_self=on_self)
        return self._reading.invoke(replace(callee, read=True), [], scope)

    def super_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`super().prop`: the read `own_property` writes, on the class `super().m()` names.
        None for a read of any other value, and where that class is not known."""
        if self._state.rereading or scope.super_owner is None or not _is_super(node.value, scope):
            return None
        return self._reading.invoke(replace(self._super(node.attr, scope), read=True), [], scope)

    def own_property(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`self.prop`, `prop` a property of the class or of a parent: the read runs its getter,
        a site of the class's own method, as a call `self.prop()` would be. None for any other
        attribute, and for a read on `cls`, which runs no getter."""
        if (
            self._state.rereading
            or scope.owner is None
            or not isinstance(node.value, ast.Name)
            or self._names.class_receiver(node.value, scope)
            or not self._attributes.is_property(scope.owner, node.attr)
        ):
            return None
        getter = Callee(target(scope.owner, node.attr), "virtual", read=True)
        return self._reading.invoke(getter, [], scope)


def _field_of(target: Target) -> str | None:
    if target.member is None:
        return None
    owner, name = split(target)
    return f"{owner}{name}."


def _is_super(node: ast.expr, scope: Scope) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
        and scope.types.lookup(node.func) == (Target(BUILTINS, "super"),)
    )
