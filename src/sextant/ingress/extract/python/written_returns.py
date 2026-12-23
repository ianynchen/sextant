"""Gives the type a written signature or declaration gives a call or a read.

- a library call's result has the class its written signature returns (`library_calls.py`), and
  calling a result written `Callable[[P, ...], R]` gives `R`, where a type variable in `R`
  takes the type of the argument that fills it (`click.group()` applied to `cli` is a
  `Group`). Where `R` is still not a class, the result has no type;
- a library method whose written return holds a type variable gives the type the receiver's
  type arguments, the class's own written bases (a class of this file among them) or the
  arguments fill it with (OI-324, `library_calls.py`); a method a class of this file defines
  has a body, which the resolver follows, so its own signature is not read here.
"""

from collections.abc import Sequence

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import (
    PY_SIGNATURE,
    member_type,
    method_descriptor,
    names_a_type,
    without_type_marker,
)
from sextant.domain.type_solving import solve_type_variables
from sextant.ingress.extract.python.calls import CALL, INIT, UNPACKED_POSITIONAL, Callee
from sextant.ingress.extract.python.class_hierarchy import (
    ClassShape,
    fill_known,
    parameter_mapping,
    substitute,
)
from sextant.ingress.extract.python.class_objects import TYPE_OF, a_class, class_of, type_of
from sextant.ingress.extract.python.frames import UNKNOWN, ModuleType, Scope
from sextant.ingress.extract.python.imports import CallableType, Target, makes_a_class
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.type_refs import ANY, UNION
from sextant.ingress.extract.python.typing_rules import SELF

# A descriptor's method: reading an attribute declared with its class runs it.
_GET = "__get__"
# What reading an attribute no class writes runs.
_GETATTR = "__getattr__"


class WrittenReturns:
    """Reads the types of calls and attributes off what one file can see written."""

    def __init__(self, state: FileState) -> None:
        self._state = state

    def coroutine(self, callee: Callee) -> bool:
        """Whether the library function `callee` runs is written `async def` (U9): on its
        owner, or on the class its receiver is typed with."""
        libraries = self._state.context.index.libraries
        owner = callee.target.owner or (None if callee.typed is None else callee.typed.symbol)
        name = callee.target.name
        return (
            libraries is not None
            and owner is not None
            and name is not None
            and libraries.defines_coroutine(str(owner), str(name))
        )

    def library_returns(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool,
        types: list[TypeRef | None],
    ) -> TypeRef | CallableType | None:
        """The type a library call returns, where its written signature chooses one, or
        the callable it returns; and the type a call of such a callable gives. On a union
        receiver, the one type every member gives, else none: several types are never
        one."""
        libraries = self._state.context.index.libraries
        owner = callee.target.owner
        if callee.target.name == INIT and callee.invoke_kind == "virtual" and owner is not None:
            # A class object called: an instance of its class (a subclass's, maybe).
            return TypeRef(symbol=owner)
        if owner is None and callee.target.name == CALL and callee.receiver is not None:
            called = scope.body.callables.get(callee.receiver)
            given = None if called is None else _call_gives(called, arguments, scope, types)
            return TypeRef(symbol=given) if isinstance(given, str) else given
        constructed = self._constructed(callee, arguments, types, unpacked=unpacked)
        if constructed is not None:
            return constructed
        if libraries is None or callee.target.name is None:
            return None
        name = str(callee.target.name)
        typed = callee.typed
        if owner is None and callee.hinted and typed is not None and typed.symbol != UNION:
            return self.returns_on(typed, name, arguments, types, unpacked=unpacked)
        if owner is None:
            if typed is None or typed.symbol != UNION:
                return None
            each = [
                self.returns_on(member, name, arguments, types, unpacked=unpacked)
                for member in typed.arguments
            ]
            first = each[0] if each else None
            return first if first is not None and all(t == first for t in each) else None
        receiver = typed if typed is not None and typed.symbol == owner else TypeRef(symbol=owner)
        return self.returns_on(receiver, name, arguments, types, unpacked=unpacked)

    def _constructed(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | None:
        """The instance a static call naming a class makes (ruling R17): the file writes
        `module#Name`, since it cannot see that another file's name is a class, and calling a
        class gives an instance of it. A class of the module is known by its header, a
        library's by the library's own file, whose constructor fills the class's type
        parameters where it can. None for a call naming no class."""
        owner, name = callee.target.owner, callee.target.name
        if callee.invoke_kind != "static" or owner is None or name is None:
            return None
        named = member_type(owner, name)
        module = without_type_marker(owner)
        if named is None or makes_a_class(Target(module, name)):
            # A functional `NamedTuple` or `TypedDict` makes a new class, which has no class
            # symbol: the result has no type.
            return None
        if self.project_shape(named) is not None:
            # The call names the module that defines the class (`ProjectHeaders.member`), and
            # is a construction only where that module binds the name to the class alone, as
            # the resolver reads it (`effective_calls._class_calls`).
            headers = self._state.context.index.headers
            if module != self._state.context.here and (
                headers is None or not headers.binds_class(module, name)
            ):
                return None
            return TypeRef(symbol=named)
        libraries = self._state.context.index.libraries
        if libraries is None or libraries.shape_of(named) is None:
            return None
        return self._metaclass_made(named, arguments, types, unpacked=unpacked)

    def _metaclass_made(
        self,
        named: str,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | None:
        """What calling the library class `named` makes, by the typing specification: an
        instance of it, unless a metaclass (its own, or a base's) defines a `__call__` that
        gives something else (`Libraries.metaclass_call`): another class, or a new class
        with no class symbol (`Enum("Color", "RED GREEN")`), which has no type."""
        libraries = self._state.context.index.libraries
        assert libraries is not None
        metaclass = libraries.hierarchy.metaclass(named)
        made = (
            True
            if metaclass is None
            else libraries.metaclass_call(metaclass, arguments, types, unpacked=unpacked)
        )
        if made is True:
            return libraries.construct(named, arguments, types) or TypeRef(symbol=named)
        return made if isinstance(made, TypeRef) else None

    def metaclass_attribute(self, owner: str, name: str) -> tuple[str, TypeRef] | None:
        """The attribute `name` read on the class `owner` itself, where no class of its lookup
        order writes it: what a library metaclass's property of that name, else its
        `__getattr__`, is written to give for that class (Python's data model), with the
        metaclass. None where neither takes the name or its type names no class."""
        libraries = self._state.context.index.libraries
        hierarchy = self._state.hierarchy
        order = hierarchy.order(owner)
        if libraries is None or order is None:
            return None
        if any(name in members(hierarchy.shape_of(entry.symbol)) for entry in order):
            return None
        metaclass = hierarchy.metaclass(owner)
        shapes = [
            shape
            for entry in (metaclass and libraries.hierarchy.order(metaclass)) or ()
            if (shape := libraries.shape_of(entry.symbol)) is not None
        ]
        writes = next((shape for shape in shapes if name in shape.members), None)
        if metaclass is None or (writes is not None and name not in writes.properties):
            return None
        found = libraries.call_returns(
            metaclass,
            _GETATTR if writes is None else name,
            [CallArgument(kind="string", value=name)] if writes is None else [],
            self_type=TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=owner)]),
        )
        if found is None or found.resolution != "resolved" or len(found.types) != 1:
            return None
        (typed,) = found.types
        return (metaclass, typed) if isinstance(typed, TypeRef) and class_of(typed) else None

    def returns_on(
        self,
        receiver: TypeRef,
        name: str,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | CallableType | None:
        """What `name` called on a value of type `receiver` returns. A class of this file is
        looked up through its written bases (C3): a method it or a base of this file defines
        is a body, which the resolver follows; one a library class defines is read there,
        with what the receiver's type arguments give that class's type parameters."""
        libraries = self._state.context.index.libraries
        assert libraries is not None
        owner = receiver.symbol
        shape = self.project_shape(owner)
        if shape is not None:
            order = self._state.hierarchy.order(owner)
            entries = [] if order is None else order
            defining = next(
                (e for e in entries if name in members(self._state.hierarchy.shape_of(e.symbol))),
                None,
            )
            if defining is None or self.project_shape(defining.symbol) is not None:
                return None
            given = parameter_mapping(receiver, shape)
            instance = substitute(defining, given) or TypeRef(symbol=defining.symbol)
            found = libraries.call_returns(
                defining.symbol,
                name,
                arguments,
                unpacked=unpacked,
                receiver=instance,
                argument_types=types,
                self_type=receiver,
            )
        else:
            found = libraries.call_returns(
                owner, name, arguments, unpacked=unpacked, receiver=receiver, argument_types=types
            )
        if found is None or found.resolution != "resolved" or len(found.types) != 1:
            return None
        (returned,) = found.types
        if isinstance(returned, CallableType):
            return returned
        if returned.symbol == UNION or class_of(returned) is not None:
            return returned
        return None

    def declared_result(self, callee: Callee) -> TypeRef | None:
        """The type a call of a function or method of this file declares it returns: a
        module-level function's, or the method a class of this file defines for the
        receiver (C3, through bases of this file), its type variables filled by the
        receiver's type arguments. None where the callee is another file's or a library's,
        or declares nothing that names a class."""
        owner, name = callee.target.owner, callee.target.name
        if name is None or name == INIT:
            return None
        if owner is None:
            typed = callee.typed if callee.hinted else None
            return None if typed is None else self._declared_on(typed, name)
        if self.project_shape(owner) is None and callee.invoke_kind == "static":
            # A module-level function, of this file or (by its header) another of the module.
            return a_class(self.project_return(method_descriptor(owner, name, PY_SIGNATURE)))
        if self.project_shape(owner) is not None:
            typed = callee.typed
            receiver = (
                typed if typed is not None and typed.symbol == owner else TypeRef(symbol=owner)
            )
            return self._declared_on(receiver, name)
        return None

    def _declared_on(self, receiver: TypeRef, name: str) -> TypeRef | None:
        """What `name` called on a `receiver` of a class of this file declares it returns."""
        owner = receiver.symbol
        shape = self.project_shape(owner)
        if shape is None:
            return None
        order = self._state.hierarchy.order(owner)
        entries = [TypeRef(symbol=owner)] if order is None else order
        defining = next(
            (e for e in entries if name in members(self._state.hierarchy.shape_of(e.symbol))), None
        )
        defining_shape = None if defining is None else self.project_shape(defining.symbol)
        if defining is None or defining_shape is None:
            return None
        written = self.project_return(method_descriptor(defining.symbol, name, PY_SIGNATURE))
        if written is None:
            return None
        instance = substitute(defining, parameter_mapping(receiver, shape)) or defining
        mapping = parameter_mapping(instance, defining_shape)
        # `Self` is the receiver's own class (the class the call was made through).
        return a_class(substitute(written, {**mapping, SELF: receiver}))

    def declared_field_on(self, receiver: TypeRef, name: str) -> TypeRef | None:
        """The type a class of this file (or a base of this file, by C3) declares for the
        attribute `name` of a `receiver`, its type variables filled by the receiver's type
        arguments; None where no class of this file declares it, or it names no class."""
        found = self.member_field(receiver, name)
        return None if found is None else found[1]

    def member_field(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        """The field a class of the module has as a member (a PEP 526 declaration, a `def` or a
        class-body write) for the attribute `name` of a `receiver`, the first class of its
        lookup order that does, with what `declared_field_on` answers for its type (None where
        none is declared); None where no class of the module has it (R23: such a read is a
        read of that field)."""
        owner = receiver.symbol
        shape = self.project_shape(owner)
        if shape is None:
            return None
        order = self._state.hierarchy.order(owner)
        entries = [TypeRef(symbol=owner)] if order is None else order
        defining = next(
            (e for e in entries if name in members(self._state.hierarchy.shape_of(e.symbol))), None
        )
        defining_shape = None if defining is None else self.project_shape(defining.symbol)
        if defining is None or defining_shape is None:
            return None
        field = f"{defining.symbol}{name}."
        written = self._project_field(field)
        if written is None:
            # A `def` or a class-body write is a member with no declared type: still a read of
            # that member (D2), its type unknown, named by the receiver's own class (the
            # qualifying type of a JVM member read; the resolver finds it in that class's lookup
            # order, so a sibling's override is never reached). A property is read by running
            # its getter: the read keeps the fact it had.
            return None if name in defining_shape.properties else (f"{owner}{name}.", None)
        instance = substitute(defining, parameter_mapping(receiver, shape)) or defining
        mapping = parameter_mapping(instance, defining_shape)
        return field, self._read_through(a_class(substitute(written, mapping)), receiver)

    def _read_through(self, declared: TypeRef | None, receiver: TypeRef) -> TypeRef | None:
        """What reading an attribute declared `declared` on a `receiver` gives: the declared
        type itself, unless its class is a descriptor (it has `__get__`, as SQLAlchemy's
        `Mapped[T]` has), whose `__get__` runs and gives what it is written to return for an
        instance (`T`); None where that is not known, or a union holds a descriptor."""
        if declared is None:
            return None
        alternatives = list(declared.arguments) if declared.symbol == UNION else [declared]
        if not any(self._is_descriptor(one) for one in alternatives):
            return declared
        if declared.symbol == UNION or self._state.context.index.libraries is None:
            return None
        got = self.returns_on(
            declared, "__get__", [UNKNOWN, UNKNOWN], [receiver, None], unpacked=False
        )
        return got if isinstance(got, TypeRef) and a_class(got) is not None else None

    def _is_descriptor(self, typed: TypeRef) -> bool:
        """Whether `typed`'s class defines `__get__`, by its lookup order; a class whose
        order is not read counts as one, since it may."""
        owner = class_of(typed)
        if owner is None:
            return False
        order = self._state.hierarchy.order(owner)
        if order is None:
            return self._state.hierarchy.shape_of(owner) is None or _GET in members(
                self._state.hierarchy.shape_of(owner)
            )
        return any(_GET in members(self._state.hierarchy.shape_of(entry.symbol)) for entry in order)

    def project_shape(self, symbol: str) -> ClassShape | None:
        """A class of the module: this file's, else another file's by its header."""
        found = self._state.local_classes.get(symbol)
        headers = self._state.context.index.headers
        if found is None and headers is not None:
            found = headers.shape_of(symbol)
        return found

    def project_return(self, descriptor: str) -> TypeRef | None:
        """The return a `def` of the module declares: this file's, else by its header."""
        found = self._state.own_returns.get(descriptor)
        headers = self._state.context.index.headers
        if found is None and headers is not None:
            found = headers.returns(descriptor)
        return found

    def _project_field(self, field: str) -> TypeRef | None:
        """The type a class body of the module declares for an attribute."""
        found = self._state.own_fields.get(field)
        headers = self._state.context.index.headers
        if found is None and headers is not None:
            found = headers.field(field)
        return found


def members(shape: ClassShape | None) -> frozenset[str]:
    return frozenset() if shape is None else shape.members


def _call_gives(
    called: CallableType,
    arguments: list[CallArgument],
    scope: Scope,
    types: Sequence[TypeRef | None] = (),
) -> "ModuleType | None":
    """What a call of `Callable[[P, ...], R]` gives: `R` where it is a class, its type
    variables filled by the positional arguments' types where each is (a decorator factory's
    `_lru_cache_wrapper[_T]` from the function's written return, `type_solving`, one left
    open where nothing fills it); where `R` is a type variable, the type of the positional argument whose parameter is that
    variable. None where neither is known (`Callable[[FC], FC]` applied to a function)."""
    result = called.returns.symbol
    unknown = any(argument.keyword == UNPACKED_POSITIONAL for argument in arguments)
    positional = [argument for argument in arguments if argument.keyword is None]
    if names_a_type(result):
        if result in (ANY, UNION):
            return None
        solved = (
            {}
            if unknown or not called.returns.arguments
            else solve_type_variables(called.parameters or (), list(types)[: len(positional)])
        )
        # A type argument nothing fills stays the open variable it is written as (the
        # `ParamSpec` of `_RetryDecorated[P, R]`), as a header's written return keeps it.
        filled = fill_known(called.returns, solved)
        return filled if any(names_a_type(a.symbol) for a in filled.arguments) else result
    if unknown:
        # Where each later argument lands is not known.
        return None
    for parameter, argument in zip(called.parameters or (), positional, strict=False):
        if parameter.symbol == result:
            return type_of(argument, scope)
    return None
