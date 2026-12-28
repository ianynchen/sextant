"""Gives the type a read of an attribute has, by what the classes write.

- An attribute of an object is what the first class of the lookup order that has it declares,
  read through `__get__` where that is a descriptor (`owner = Link(C)`, whose `__get__` states
  a `C` for a read on an object).
- An attribute of a class itself is read through the `__get__` stated for no object, and one
  no class writes is its metaclass's (`Order.objects`).
"""

from sextant.domain.facts import CallArgument, TypeRef
from sextant.ingress.extract.python.class_hierarchy import (
    PYTHON_OBJECT,
    parameter_mapping,
    substitute,
)
from sextant.ingress.extract.python.class_objects import TYPE_OF, a_class, class_of
from sextant.ingress.extract.python.constructed_attributes import instance_made
from sextant.ingress.extract.python.frames import UNKNOWN
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.type_refs import NONE, UNION, known
from sextant.ingress.extract.python.typing_rules import SELF
from sextant.ingress.extract.python.written_returns import WrittenReturns, members

# A descriptor's method: reading an attribute declared with its class runs it.
_GET = "__get__"
# What reading an attribute no class writes runs.
_GETATTR = "__getattr__"


class WrittenAttributes:
    """Reads the types of attributes off what one file can see written."""

    def __init__(self, state: FileState, returns: WrittenReturns) -> None:
        self._state = state
        self._returns = returns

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
        found = self.written_on(receiver, name)
        return None if found is None else (found[0], self._read_through(found[1], receiver))

    def class_attribute(self, owner: str, name: str) -> tuple[str, TypeRef | None] | None:
        """The field a class has as the attribute `name` of the class `owner` itself, where it
        is a descriptor, with what its `__get__` is written to return for no object
        (`Order.owner`, where `owner = Link(C)`): never the type a read on an object has. A
        property is one whose own object the class gives, which no type is read for. None for
        any other attribute."""
        if self.is_property(owner, name) and self._returns.project_shape(owner) is not None:
            return f"{owner}{name}.", None
        found = self.written_on(TypeRef(symbol=owner), name) or self._library_field(owner, name)
        if found is not None and found[1] is None:
            made = self._constructed_on(owner, name)
            typed = None if made is None else self._got(made, [known(NONE, nullable=True)], owner)
            return None if typed is None else (found[0], typed)
        declared = None if found is None else found[1]
        if found is not None and declared is not None and declared.symbol == UNION:
            # One of several classes, of which a descriptor gives an object something else.
            several = any(self._is_descriptor(one) for one in declared.arguments)
            return (found[0], None) if several else None
        held = class_of(declared)
        if (
            found is None
            or declared is None
            or held is None
            or self._state.hierarchy.order(held) is None
            or not self._is_descriptor(declared)
        ):
            return None
        return found[0], self._got(declared, [known(NONE, nullable=True)], owner)

    def is_property(self, owner: str, name: str) -> bool:
        """Whether `name` on an object of `owner` is a property: the first class of the lookup
        order that has the name writes it as one."""
        order = self._state.hierarchy.order(owner) or [TypeRef(symbol=owner)]
        shapes = (self._state.hierarchy.shape_of(entry.symbol) for entry in order)
        writes = next((one for one in shapes if one is not None and name in one.members), None)
        return writes is not None and name in writes.properties

    def is_method(self, owner: str, name: str) -> bool:
        """Whether `name` on an object of `owner` is a method: the first class of the lookup
        order that has the name writes it as one. A property is none: its read is a value."""
        order = self._state.hierarchy.order(owner) or [TypeRef(symbol=owner)]
        shapes = (self._state.hierarchy.shape_of(entry.symbol) for entry in order)
        writes = next((one for one in shapes if one is not None and name in one.members), None)
        return writes is not None and name in writes.methods and name not in writes.properties

    def _library_field(self, owner: str, name: str) -> tuple[str, TypeRef | None] | None:
        """The field the library class `owner` has for `name`, with the type its class body
        writes; None for a property, which a read on the class does not run."""
        libraries = self._state.context.index.libraries
        order = None if libraries is None else libraries.hierarchy.order(owner)
        if libraries is None or order is None or self._returns.project_shape(owner) is not None:
            return None
        shapes = (libraries.shape_of(entry.symbol) for entry in order)
        writes = next((one for one in shapes if one is not None and name in one.members), None)
        if writes is None or name in writes.properties:
            return None
        found = libraries.attribute_type(TypeRef(symbol=owner), name)
        return None if found is None or found[1] is None else (f"{owner}{name}.", found[1])

    def _constructed_on(self, owner: str, name: str) -> TypeRef | None:
        """The descriptor the first class of `owner`'s lookup order that writes `name`
        constructs for it (`objects = OrderManager()`); None for any other value."""
        for entry in self._state.hierarchy.order(owner) or ():
            if name not in members(self._state.hierarchy.shape_of(entry.symbol)):
                continue
            field, headers = f"{entry.symbol}{name}.", self._state.context.index.headers
            own = self._state.own_constructions.get(field)
            made = None if own is None else instance_made(own, headers)
            if made is None and headers is not None:
                made = headers.class_field(field)
            return made if made is not None and self._is_descriptor(made) else None
        return None

    def written_on(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        """The field `member_field` names, with the type written for it, before any read."""
        owner = receiver.symbol
        shape = self._returns.project_shape(owner)
        if shape is None:
            return None
        order = self._state.hierarchy.order(owner)
        entries = [TypeRef(symbol=owner)] if order is None else order
        defining = next(
            (e for e in entries if name in members(self._state.hierarchy.shape_of(e.symbol))), None
        )
        defining_shape = None if defining is None else self._returns.project_shape(defining.symbol)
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
        return field, a_class(substitute(written, {**mapping, SELF: receiver}))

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
        order = self._state.hierarchy.order(receiver.symbol) or [receiver]
        # A library's `__get__` names library classes: which of them the object is.
        held = [one for one in order if self._returns.project_shape(one.symbol) is None]
        return self._got(declared, held or [receiver], receiver.symbol)

    def library_read(
        self, owner: str, name: str, typed: TypeRef, receiver: TypeRef
    ) -> TypeRef | None:
        """What a read of the attribute `name` of the library class `owner`, written as `typed`,
        gives on a `receiver`: `typed`, or what the `__get__` it is known to have gives. A
        property is what its getter gives."""
        held = class_of(typed)
        if held is None or self._state.hierarchy.order(held) is None:
            return typed
        if self.is_property(owner, name) or not self._is_descriptor(typed):
            return typed
        return self._read_through(typed, receiver)

    def _got(self, declared: TypeRef, held: list[TypeRef], owner: str) -> TypeRef | None:
        """What `declared`'s `__get__` is written to return for an object of the class `owner`
        that is each of the classes `held` (`None` for a read on the class). An overload one of
        them fits comes before the one that takes any `object`; two overloads that two of them
        fit give none."""
        cls = TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=owner)])
        gives: list[TypeRef | None] = []
        fallback: TypeRef | None = None
        for one in held:
            got = self._returns.returns_on(
                declared, _GET, [UNKNOWN, UNKNOWN], [one, cls], unpacked=False
            )
            typed = a_class(got) if isinstance(got, TypeRef) else None
            if one.symbol == PYTHON_OBJECT:
                fallback = typed
            elif typed not in gives:
                gives.append(typed)
        named = [typed for typed in gives if typed != fallback]
        if len(named) > 1:
            return None
        return named[0] if named else fallback or next(iter(gives), None)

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

    def metaclass_attribute(self, owner: str, name: str) -> tuple[str | None, TypeRef] | None:
        """The attribute `name` read on the class `owner` itself, where no class of its lookup
        order writes it: what a library metaclass's property of that name, with the metaclass,
        else its `__getattr__`, with none, is written to give for that class (Python's data
        model). None where neither takes the name or its type names no class."""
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
        if not isinstance(typed, TypeRef) or class_of(typed) is None:
            return None
        return (None if writes is None else metaclass), typed

    def _project_field(self, field: str) -> TypeRef | None:
        """The type a class body of the module declares for an attribute."""
        found = self._state.own_fields.get(field)
        headers = self._state.context.index.headers
        if found is None and headers is not None:
            found = headers.field(field)
        return found
