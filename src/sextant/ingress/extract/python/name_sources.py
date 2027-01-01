"""What a name of a Python file refers to, and the questions the reader asks of the code that
defines it: a library (`LibraryNames`) or another file of the module (`ProjectNames`).
"""

import ast
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from sextant.domain.facts import CallArgument, Parameter, TypeRef
from sextant.ingress.extract.python.class_hierarchy import Alias, ClassShape, Hierarchy

# What a name of THIS file is, where the file can tell. An imported name has no kind:
# whether `fastapi.FastAPI` is a class or a function is in a file this scanner does not
# read.
# `new_class` is a name bound to a class the code makes by a call (the typing
# specification's functional `NamedTuple` and `TypedDict`): a new class with no class
# symbol, so the name names no type and a call of it is no construction of a known class.
Kind = Literal[
    "class", "function", "variable", "type_variable", "type_alias", "new_type", "new_class"
]


@dataclass(frozen=True)
class Target:
    """One thing a name refers to: the module `module` itself when `member` is None,
    else the name `member` inside it (`Outer.Inner` for a nested class)."""

    module: str
    member: str | None = None
    # Set only for a name this file defines.
    kind: Kind | None = None
    # A `type X = ...` statement or a `TypeAlias` assignment: the written type. Of a type
    # variable, its written default (PEP 696). Of a variable, its value where that has the form
    # of a written type (`imports.writes_a_type`).
    alias_of: ast.expr | None = None
    # The type parameters a `type X[K, V] = ...` statement declares.
    type_parameters: tuple[ast.type_param, ...] = ()
    # Of a type variable, its written limit (`bound=Item`).
    limit: ast.expr | None = None


@dataclass(frozen=True)
class Binding:
    """The closed list of targets a name has: one for nearly every name, several where
    branches bind it differently."""

    targets: tuple[Target, ...]


@dataclass(frozen=True)
class CallableType:
    """`Callable[[P, ...], R]`, as the typing specification defines it: calling the value
    gives `returns`. `parameters` are the written parameter types, None for `...`. A type
    variable in `returns` takes the type of the argument that fills it (design
    2026-11-06-reading-decorators §3b)."""

    parameters: tuple[TypeRef, ...] | None
    returns: TypeRef


@dataclass(frozen=True)
class Returned:
    """What a library call returns, by its written signatures: one type where the
    argument types choose one overload (`resolved`), else the closed list of what the
    overloads they leave return (`narrowed`). A type is a class, or a callable that
    gives one (a decorator factory's result)."""

    types: tuple[TypeRef | CallableType, ...]
    resolution: Literal["resolved", "narrowed"]


class LibraryNames(Protocol):
    """What the scanned environment's libraries and typeshed say (`libraries.py`)."""

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None:
        """`target.name` as the library defines it, or None where no library read says:
        one target, or the closed list where the library's branches bind it differently."""
        ...

    def alias(self, target: Target) -> Alias | None:
        """The type a library name assigned once is a second name for (`Ones = dict[str,
        One]`), its type variables left open, or the type variable it is; None for a class and
        any other name."""
        ...

    def variable_type(self, target: Target) -> TypeRef | None:
        """The class a library module's variable `target` is written to hold (`environ:
        _Environ[str]`), or None where the library writes no one class for it."""
        ...

    def attribute_type(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        """The class that defines the attribute `name` of a library class, and the type its
        file writes for it (a property's return, an annotation, an `__init__` parameter);
        None where that is not one class."""
        ...

    def call_returns(
        self,
        owner: str,
        name: str,
        arguments: Sequence[CallArgument],
        *,
        unpacked: bool = False,
        receiver: TypeRef | None = None,
        argument_types: Sequence[TypeRef | None] = (),
        self_type: TypeRef | None = None,
    ) -> Returned | None:
        """What the call `owner.name(arguments)` returns, or None where nothing says.
        `unpacked`: the call unpacks `*args`, so how many arguments it has is not known.
        `receiver`: the type written for the receiver, whose type arguments fill the
        class's type variables; `argument_types`: each argument's type where it is known;
        `self_type`: what `Self` is, where the receiver is a subclass's."""
        ...

    def defines_coroutine(self, owner: str, name: str) -> bool:
        """Whether `owner.name` is written `async def` in every definition (U9)."""
        ...

    def place_types(
        self,
        owner: str,
        name: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
        *,
        receiver: TypeRef,
        self_type: TypeRef,
    ) -> list[dict[int, TypeRef]]:
        """The type written for the parameter each argument of the call fills, by position, for
        each definition the arguments choose."""
        ...

    def construct(
        self,
        owner: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
    ) -> TypeRef | None:
        """The type the constructor call `owner(arguments)` makes, with its type arguments
        filled by the arguments, or None."""
        ...

    def metaclass_call(
        self,
        metaclass: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | bool:
        """What calling a class of the metaclass `metaclass` gives: True for an instance of
        the class called, the one other class it names, or False where it makes a new class
        or cannot be told."""
        ...

    @property
    def hierarchy(self) -> Hierarchy:
        """The lookup orders of the libraries' classes, worked out once per scan."""
        ...

    def shape_of(self, symbol: str) -> ClassShape | None:
        """A library class's type parameters, written bases and members, or None."""
        ...


class ProjectNames(Protocol):
    """What the headers of the module's other files say (`project.py`)."""

    def member(self, module: str, name: str) -> tuple[Target, ...] | None:
        """Where `module.name` is defined, through the module files' re-exports."""
        ...

    def digest(self, module: str) -> str | None:
        """The digest of `module`'s header, for the reuse key."""
        ...

    def replaceable_field(self, owner: str, name: str) -> bool:
        """Whether `owner` is a file of the module (by its type symbol) and a star import can
        give its name `name` another value than a write states."""
        ...

    def replaced_star(self, module: str, name: str, defined: tuple[Target, ...]) -> bool:
        """Whether `module.name`, defined at `defined`, is a variable `module` takes by a star
        import alone and another star import can replace."""
        ...

    def starred_names(self, module: str) -> tuple[str, ...]:
        """The names `module` binds by a star import alone, sorted."""
        ...

    def star_giver(self, module: str, name: str) -> str | None:
        """The module whose own statements bind the `name` that `module` takes by a star."""
        ...

    def plain_starred(self, module: str, name: str) -> tuple[Target, ...] | None:
        """Where the `name` is defined that `module` takes by a star no test is over."""
        ...

    def star_binds(self, module: str, name: str) -> Target | None:
        """The name a star no test is over binds `name` to, where a star under a test gives
        the source the name."""
        ...

    def star_arms(self, module: str) -> tuple[tuple[str, ...], ...]:
        """The modules the stars in each arm of a top-level `if` of `module` read."""
        ...

    def arm_gives(self, module: str, arm: int) -> dict[str, Target]:
        """What the stars of one arm bind in `module`: each variable name to what it reads."""
        ...

    def shape_of(self, symbol: str) -> ClassShape | None:
        """A class another file of the module defines, by its header."""
        ...

    def names_a_variable(self, module: str, name: str) -> bool:
        """Whether `module.name`, where it is defined, is bound to a variable alone."""
        ...

    def names_a_value(self, module: str, name: str) -> bool:
        """Whether `module.name` is bound, where it is defined, to a value, not a class."""
        ...

    def returns(self, descriptor: str) -> TypeRef | None:
        """The return a `def` of another file of the module declares."""
        ...

    def parameters(self, descriptor: str) -> list[list[Parameter]]:
        """The parameters of each `def` of another file that `descriptor` names."""
        ...

    def field(self, field: str) -> TypeRef | None:
        """The type a class body of another file of the module declares for an attribute."""
        ...

    def class_field(self, field: str) -> TypeRef | None:
        """The type of the object that file's class body constructs for an attribute, as a
        read on the class itself finds it (`objects = OrderManager()`)."""
        ...

    def names_an_alias(self, module: str, name: str) -> bool:
        """Whether that file binds `module.name` to a module-level type alias, whether or not
        the type it is can be named."""
        ...

    def alias(self, module: str, name: str) -> Alias | None:
        """The type `module.name` is, where that file binds it to a module-level type alias
        (`DbSession = Annotated[Session, ...]` is `Session`). None for any other name."""
        ...

    def binds_class(self, module: str, name: str) -> bool:
        """Whether that file binds `module.name` to its own class `name` alone, and to no other
        value on any statement: a call of it constructs that class."""
        ...

    def class_object(self, module: str, name: str) -> str | None:
        """The class `X` that `module.name` holds, where every write to it in that file gives
        a written `type[X]` (ruling R17). None for any other name."""
        ...

    def variable_class(self, module: str, name: str) -> str | None:
        """The class whose instance `module.name` holds, where that file writes it from one
        construction of one class (`settings = Settings()`, ruling R23). None for any other
        name, and where its writes construct two classes."""
        ...
