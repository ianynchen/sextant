"""`ProjectTypes` gives the type a project header writes for a name, return or field."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from sextant.domain.facts import Parameter, TypeRef
from sextant.domain.symbols import (
    PY_SIGNATURE,
    is_type_descriptor,
    method_descriptor,
    names_a_type,
    owner_of,
    without_type_marker,
)
from sextant.ingress.extract.python.class_hierarchy import (
    Alias,
    ClassShape,
    is_variable,
    variables,
)
from sextant.ingress.extract.python.class_objects import TYPE_OF
from sextant.ingress.extract.python.constructed_attributes import (
    Construction,
    constructed,
    instance_made,
)
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.module_header import ModuleHeader
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.named_classes import ClassHeaders
from sextant.ingress.extract.python.type_refs import UNION, as_argument, union_of
from sextant.ingress.extract.python.typing_rules import type_symbol

# A bound on how many aliases of other files one type is followed through, so an alias that
# names itself ends.
_ALIAS_DEPTH = 32


class ProjectTypes:
    """The types the headers of the module's files write, by defining symbol.

    It asks the headers through the functions it is given: `header` a module's header,
    `member` where a name of a module is defined, `canonical` the class a symbol is defined as.
    `parameters` what a module's `def`s are written to take. `files` are the module's files by module path and `plain` the index its headers are bound
    against."""

    def __init__(
        self,
        header: Callable[[str], ModuleHeader | None],
        member: Callable[[str, str], tuple[Target, ...] | None],
        canonical: Callable[[str], str],
        parameters: Callable[[str], Mapping[str, list[list[Parameter]]]],
        files: Mapping[str, tuple[Path, bool]],
        plain: ModuleIndex,
    ) -> None:
        self.header = header
        self.member = member
        self.canonical = canonical
        self._parameters = parameters
        self._files = files
        self._plain = plain

    def shape_of(self, symbol: str) -> ClassShape | None:
        """A class of another module file: its type parameters, written bases (each by its
        defining symbol) and members. None for anything else."""
        named = self.canonical(symbol)
        header = self.header(self._module_of(named))
        shape = None if header is None else header.classes.get(named)
        if shape is None or shape.bases is None:
            return shape
        bases = tuple(self._typed(base) for base in shape.bases)
        # The file's own header reads no other file, so a type variable it imports is known for
        # one here. `Generic[...]` lists every one, so one it lacks says the class writes none.
        free = variables(bases)
        listed = shape.parameters if set(free) <= set(shape.parameters) else tuple(free)
        defaults = tuple(d if d is None else self._typed(d) for d in shape.defaults)
        return replace(shape, bases=bases, parameters=listed, defaults=defaults)

    def returns(self, descriptor: str) -> TypeRef | None:
        """The return the `def` `descriptor` (a module function or a method, bare) of another
        module file declares, its types by their defining symbols."""
        return self._declared(descriptor, lambda header: header.returns)

    def parameters(self, descriptor: str) -> list[list[Parameter]]:
        """The parameters of each `def` of another module file that `descriptor` (bare) names,
        their types by their defining symbols."""
        owner = owner_of(descriptor)
        if owner is None:
            return []
        named = self.canonical(owner)
        written = self._parameters(self._module_of(named)).get(named + descriptor[len(owner) :])
        return [
            [one.model_copy(update={"type": self._typed(one.type)}) for one in parameters]
            for parameters in written or ()
        ]

    def field(self, field: str) -> TypeRef | None:
        """The type a class body of another module file declares for an attribute, or its one
        construction states for it (`constructed_attributes`)."""
        return self._declared(field, lambda header: header.fields) or self._constructed(
            field, constructed
        )

    def class_field(self, field: str) -> TypeRef | None:
        """The type of the object the class body of another module file constructs for an
        attribute, as a read on the class itself finds it."""
        return self._constructed(field, instance_made)

    def _constructed(
        self, field: str, read: Callable[[Construction, ClassHeaders], TypeRef | None]
    ) -> TypeRef | None:
        owner = owner_of(field)
        if owner is None:
            return None
        named = self.canonical(owner)
        header = self.header(self._module_of(named))
        made = None if header is None else header.constructed.get(named + field[len(owner) :])
        return None if made is None else read(made, self)

    def names_an_alias(self, module: str, name: str) -> bool:
        """Whether `module` binds `name`, on its one binding, to a module-level type alias of its
        own, whether or not the type the alias is can be named."""
        header = self.header(module)
        binding = None if header is None else header.names.get(name)
        return (
            binding is not None
            and len(binding.targets) == 1
            and binding.targets[0].kind == "type_alias"
            and binding.targets[0].module == module
        )

    def alias(self, module: str, name: str) -> Alias | None:
        """The type `module.name` is where that file binds it to a module-level type alias,
        its types by their defining symbols. None for any other name."""
        header = self.header(module)
        written = None if header is None else header.aliases.get(name)
        if written is None:
            return None
        # `written` is the alias already read through once in its own file.
        typed = self._typed(written.typed, reading=frozenset({f"{module}/{name}#"}))
        return replace(written, typed=typed)

    def binds_class(self, module: str, name: str) -> bool:
        """Whether `module` binds `name` to its own class `name` alone, its one binding the
        class statement: `Session = Client` after `class Session` binds the name to `Client`,
        and `Session = make()` makes it a variable, as `effective_calls._class_calls` reads
        both."""
        header = self.header(module)
        binding = None if header is None else header.names.get(name)
        return binding is not None and binding.targets == (Target(module, name, "class"),)

    def class_object(self, module: str, name: str) -> str | None:
        """The class `X` that `module.name` holds, where every write to it in that file is a
        call of a `def` of the module whose written return is `type[X]` (ruling R17; polar's
        `APIRouter = get_api_router_class(APIRoute)`), by its defining symbol. None for any
        other name, and where the writes give two classes: the closed list is never one."""
        header = self.header(module)
        called = None if header is None else header.factories.get(name)
        if not called:
            return None
        held = {self._factory_class(target) for target in called}
        if len(held) != 1:
            return None
        return held.pop()

    def variable_class(self, module: str, name: str) -> str | None:
        """The class whose instance `module.name` holds, where every write to it in that file
        constructs one and the same class (`settings = Settings()`, ruling R23), by its
        defining symbol: a class of the module or of a library. Likewise where the one write calls
        a scanned `def` that declares `-> X` (OI-444). None for any other name: two classes, a
        call of an unannotated function, any other value."""
        header = self.header(module)
        called = None if header is None else header.factories.get(name)
        if not called or len(called) != 1:
            return None
        (target,) = called
        if target.member is None:
            return None
        defined = self.member(target.module, target.member) or (target,)
        if len(defined) != 1 or defined[0].member is None:
            return None
        symbol = type_symbol(defined[0])
        if self._has_shape(symbol):
            return symbol
        returned = self._returned_class(defined[0])
        return returned if returned is not None and self._has_shape(returned) else None

    def _has_shape(self, symbol: str) -> bool:
        """Whether `symbol` is a class of the module or of a library with a known shape."""
        libraries = self._plain.libraries
        return self.shape_of(symbol) is not None or (
            libraries is not None and libraries.shape_of(symbol) is not None
        )

    def _returned_class(self, function: Target) -> str | None:
        """The class `X` a call of the function `function` gives, where the `def` of the module
        that defines it declares `-> X` (`settings = get_settings()`, OI-444); None for any
        other function, and for `type[X]`, which is the class, not an instance."""
        if function.module not in self._files:
            return None
        returned = self.returns(
            method_descriptor(
                type_symbol(Target(function.module)), str(function.member), PY_SIGNATURE
            )
        )
        if returned is None or returned.symbol == TYPE_OF or not names_a_type(returned.symbol):
            return None
        return returned.symbol

    def _factory_class(self, target: Target) -> str | None:
        """The class `X` a call of the function `target` gives, where the `def` of the module
        that defines it declares `type[X]`; None for any other function."""
        if target.member is None:
            return None
        defined = self.member(target.module, target.member) or (target,)
        if len(defined) != 1 or defined[0].member is None or defined[0].module not in self._files:
            return None
        (function,) = defined
        returned = self.returns(
            method_descriptor(
                type_symbol(Target(function.module)), str(function.member), PY_SIGNATURE
            )
        )
        if (
            returned is None
            or returned.symbol != TYPE_OF
            or len(returned.arguments) != 1
            or not names_a_type(returned.arguments[0].symbol)
        ):
            return None
        return returned.arguments[0].symbol

    def _declared(
        self, symbol: str, table: Callable[[ModuleHeader], dict[str, TypeRef]]
    ) -> TypeRef | None:
        owner = owner_of(symbol)
        if owner is None:
            return None
        named = self.canonical(owner)
        header = self.header(self._module_of(named))
        if header is None:
            return None
        written = table(header).get(named + symbol[len(owner) :])
        return None if written is None else self._typed(written)

    def _module_of(self, symbol: str) -> str:
        """The module file a type symbol is in: `a/b` for the module type `a/b#` and for the
        class `a/b/C#` (a nested class `a/b/Outer$Inner#` too)."""
        path = without_type_marker(symbol)
        return path if path in self._files else path.rpartition("/")[0]

    def _typed(
        self, written: TypeRef, depth: int = _ALIAS_DEPTH, reading: frozenset[str] = frozenset()
    ) -> TypeRef:
        """`written` with each type it names by its defining symbol. A name another module
        file binds to a type alias (read in that file's scope, which reads no other header,
        as a path) is the type the alias is: the path names no class. An alias that names
        itself on the path (`Tree = list[Tree]`) stays its name, as the code writes it."""
        symbol = self.canonical(written.symbol) if names_a_type(written.symbol) else written.symbol
        several = () if depth == 0 or symbol in reading else self._bindings(symbol)
        if several:
            found = union_of(
                [
                    self._typed(
                        written.model_copy(update={"symbol": one}), depth - 1, reading | {symbol}
                    )
                    for one in several
                ]
            )
            return found or written
        aliased = None if depth == 0 or symbol in reading else self._aliased(symbol)
        if aliased is not None:
            found = self._typed(aliased.typed, depth - 1, reading | {symbol})
            if not is_variable(found):
                given = [self._typed(argument, depth, reading) for argument in written.arguments]
                found = replace(aliased, typed=found).given(given)
            if written.nullable and not found.nullable:
                found = found.model_copy(
                    update={"nullable": True, "nullable_resolution": written.nullable_resolution}
                )
            return found
        arguments = [self._typed(argument, depth, reading) for argument in written.arguments]
        if symbol != UNION:
            arguments = [as_argument(argument) for argument in arguments]
        if symbol == written.symbol and all(
            new == old for new, old in zip(arguments, written.arguments, strict=True)
        ):
            return written
        return written.model_copy(update={"symbol": symbol, "arguments": arguments})

    def _aliased(self, symbol: str) -> Alias | None:
        """The type a top-level type symbol of a module file is, where that file binds its
        name to a type alias; None for a class and anything else."""
        named = self._top_level(symbol)
        if named is None:
            return None
        module, member = named
        header = self.header(module)
        return None if header is None else header.aliases.get(member)

    def _bindings(self, symbol: str) -> tuple[str, ...]:
        """The classes a top-level type symbol of a module file is, where that file's branches
        bind its name to several (`if A: Column = Link` / `else: Column = Other`); empty where
        they bind one."""
        named = self._top_level(symbol)
        found = None if named is None else self.member(*named)
        if found is None or len(found) < 2 or any(one.member is None for one in found):
            return ()
        return tuple(type_symbol(one) for one in found)

    def _top_level(self, symbol: str) -> tuple[str, str] | None:
        """The module file and the name in it a type symbol is written by, None for a nested
        class and for a symbol of no file of the module."""
        module, _, member = without_type_marker(symbol).rpartition("/")
        if not is_type_descriptor(symbol) or "$" in member or module not in self._files:
            return None
        return module, member
