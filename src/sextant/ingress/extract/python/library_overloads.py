"""`LibraryOverloads` chooses the written overloads a call's arguments fit.

- **Overloads:** a call's return type is the one overload the argument types choose, as a
  type checker chooses: the first that matches. An argument whose type is not known, where
  the overloads that match give it different parameter types, leaves the closed list of what
  those overloads return (`narrowed`). A literal is not callable, so it never fits a
  `Callable` parameter. An argument whose type the scanner knows (a parameter written `int`,
  a slice) is checked against the overloads' parameters by class, as a literal is by value.
"""

import ast
from collections.abc import Sequence

from sextant.domain.facts import CallArgument, ParameterKind, TypeRef
from sextant.domain.symbols import names_a_type
from sextant.domain.type_solving import CALLABLE_TYPES, bind_arguments
from sextant.domain.type_solving import CLASS_VALUE as _CLASS_VALUE
from sextant.domain.type_solving import FUNCTION_VALUE as _FUNCTION_VALUE
from sextant.domain.type_solving import SOME_TEXT as _SOME_TEXT
from sextant.domain.type_solving import UNKNOWN_VALUE as _UNKNOWN_VALUE
from sextant.domain.type_solving import argument_value as _value
from sextant.domain.type_solving import fits_builtin as _fits_builtin
from sextant.ingress.extract.python.class_objects import TYPE_OF
from sextant.ingress.extract.python.library_core import LibraryCore
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.type_refs import ANY, BUILTINS, NONE
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    alternatives,
    type_ref,
    type_symbol,
)

# The classes a value of a builtin class is accepted as beyond its own lookup order (the
# typing specification's promotions: `int` where `float` is written).
_PROMOTIONS = {
    "builtins/int#": ("builtins/float#", "builtins/complex#"),
    "builtins/bool#": ("builtins/float#", "builtins/complex#"),
    "builtins/float#": ("builtins/complex#",),
}


class LibraryOverloads:
    """The written overloads a call's arguments fit, read through the one `Libraries`
    object of the scan."""

    def __init__(self, core: LibraryCore) -> None:
        self._core = core

    def choose(
        self,
        defined: list[ast.FunctionDef | ast.AsyncFunctionDef],
        arguments: list[CallArgument],
        argument_types: list[TypeRef | None],
        scope: TypeScope,
        *,
        method: bool,
        unpacked: bool,
    ) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, dict[int, ast.expr | None]]] | None:
        """The one overload the arguments choose, else the closed list of those they leave,
        each with its parameters' annotations by argument position. A function with no
        `@overload` that branches define differently is several definitions: each is one
        of the closed list."""
        overloads = [node for node in defined if _is_overload(node)]
        no_overloads = not overloads
        candidates = overloads or defined
        if unpacked:
            # `*args` or `**options`: how many arguments, and which names, is not known.
            return [(node, {}) for node in candidates]
        matches: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, dict[int, ast.expr | None]]]
        matches = []
        values = [
            # A type expression written as a text (`cast("One", v)`) is the class it names.
            _UNKNOWN_VALUE
            if argument.kind == "string"
            and (typed := type_at(argument_types, p)) is not None
            and typed.symbol == TYPE_OF
            else _value(argument)
            for p, argument in enumerate(arguments)
        ]
        # The positions whose fit this rule cannot decide for the first match: one it fits is
        # its own, whatever a later overload writes there.
        undecided: set[int] = set()
        for node in candidates:
            bound = _bind_arguments(node, arguments, method=method)
            if bound is None:
                continue
            fits = {
                position: self._fits(values[position], annotation, scope, _DEPTH)
                for position, annotation in bound.items()
                if position != RECEIVER and values[position] is not _UNKNOWN_VALUE
            }
            fits |= {
                position: self._fits_type(typed, annotation, scope, _DEPTH)
                for position, annotation in bound.items()
                if position != RECEIVER
                and fits.get(position) is None
                and (typed := type_at(argument_types, position)) is not None
            }
            if any(fit is False for fit in fits.values()):
                continue
            if not matches:
                undecided = {position for position, fit in fits.items() if fit is None}
            matches.append((node, bound))
        if not matches:
            return None
        if no_overloads:
            return matches
        # An argument of unknown type, or one whose fit is not decided here (an alias or a
        # protocol this rule does not read), decides nothing where every match gives its
        # parameter the same written type; then the first match is the one a type checker
        # takes. The receiver is one such argument: an overload that writes a type for
        # `self` (`def lower(self: LiteralString)`) is chosen by it, and a first match that
        # writes none takes every receiver.
        unknown = [
            p
            for p, value in enumerate(values)
            if value is _UNKNOWN_VALUE and type_at(argument_types, p) is None
        ]
        # A constructor's `self` states what it makes, and no argument is checked against it.
        open_receiver = matches[0][1].get(RECEIVER) is None
        typed_receiver = [] if defined[0].name == "__init__" or open_receiver else [RECEIVER]
        deciding = any(
            len({_text(bound.get(position)) for _, bound in matches}) > 1
            for position in [*typed_receiver, *unknown, *sorted(undecided)]
        )
        return matches if deciding else matches[:1]

    def _fits_type(
        self, typed: TypeRef, annotation: ast.expr | None, scope: TypeScope, depth: int
    ) -> bool | None:
        """Whether a value of the class `typed` fits the written type, by class: True where
        the class is it or has it in its lookup order, False where its lookup order is read
        and lacks it and it is not a protocol the class may satisfy (one of its members is
        missing), else None."""
        if annotation is None:
            return True
        if depth == 0:
            return None
        if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
            return _any_fits(
                [
                    self._fits_type(typed, part, scope, depth - 1)
                    for part in alternatives(annotation)
                ]
            )
        if isinstance(annotation, ast.Constant):
            if annotation.value is None:
                return typed.symbol == NONE
            if isinstance(annotation.value, str):
                try:
                    written = ast.parse(annotation.value.strip(), mode="eval").body
                except SyntaxError:
                    return None
                return self._fits_type(typed, written, scope, depth - 1)
            return None
        if isinstance(annotation, ast.Subscript):
            targets = scope.lookup(annotation.value) if is_name(annotation.value) else ()
            if len(targets) != 1:
                return None
            target = targets[0]
            parts = (
                list(annotation.slice.elts)
                if isinstance(annotation.slice, ast.Tuple)
                else [annotation.slice]
            )
            if target.module in _TYPING and target.member in ("Optional", "Union"):
                held = [*parts, ast.Constant(None)] if target.member == "Optional" else parts
                return _any_fits([self._fits_type(typed, p, scope, depth - 1) for p in held])
            if target.module in _TYPING and target.member == "Annotated":
                return self._fits_type(typed, parts[0], scope, depth - 1)
            if target == Target(BUILTINS, "type") and typed.symbol == TYPE_OF and len(parts) == 1:
                # A class object `type[C]` fits `type[_T]`, as `_solve` fills `_T` with `C`
                # (bounds are not read there either), and `type[X]` where a `C` fits `X`.
                if is_type_variable(parts[0], scope):
                    return True
                if len(typed.arguments) == 1:
                    return self._fits_type(typed.arguments[0], parts[0], scope, depth - 1)
            if is_callable_form(target) and typed.symbol in CALLABLE_TYPES and typed.arguments:
                # A function written `-> R` against `Callable[P, W]`: whether `R` fits `W`; its
                # parameters are not read (`CALLABLE_TYPE`), so a fit stays undecided.
                refused = self._fits_type(typed.arguments[-1], parts[-1], scope, depth - 1) is False
                return False if refused else None
            if target == Target(BUILTINS, "type") or self._is_special_form(target):
                return None
            # A generic class (`slice[int]`): the value fits its class or does not. A protocol
            # written with type variables alone (`SupportsIter[_T]`) asks for its methods, not
            # for what they give.
            fits = self._fits_type(typed, annotation.value, scope, depth - 1)
            if fits is None and all(is_type_variable(part, scope) for part in parts):
                shape = self._core.shape_of(type_symbol(target))
                known = self._core.hierarchy.order(typed.symbol) is not None
                return True if known and shape is not None and shape.protocol else None
            return fits
        if not is_name(annotation):
            return None
        targets = scope.lookup(annotation)
        if len(targets) != 1:
            return None
        target = targets[0]
        if target.kind == "type_variable" or is_callable_form(target):
            return None
        if target.module in _TYPING and target.member in ("Any", "LiteralString"):
            # A `str` may or may not be a literal one.
            return True if target.member == "Any" else None
        named = type_ref(annotation, scope)
        if named is None or not names_a_type(named.symbol) or named.symbol == ANY:
            alias = self._core.assigned(target)
            if alias is None:
                return None
            return self._fits_type(typed, alias[0], alias[1], depth - 1)
        wanted = named.symbol
        if wanted == typed.symbol or wanted == "builtins/object#":
            return True
        if wanted in _PROMOTIONS.get(typed.symbol, ()):
            return True
        order = self._core.hierarchy.order(typed.symbol)
        if order is None:
            return None
        if any(entry.symbol == wanted for entry in order):
            return True
        shape = self._core.shape_of(wanted)
        if shape is None:
            return None
        defined: set[str] = set().union(*(self._members(entry.symbol) for entry in order))
        return None if shape.methods <= defined else False

    def _is_special_form(self, target: Target) -> bool:
        """A name of `typing` that is no class (`Literal`, `Callable`), where `Iterator` is."""
        return is_callable_form(target) or (
            target.module in _TYPING and self._core.shape_of(type_symbol(target)) is None
        )

    def _members(self, symbol: str) -> frozenset[str]:
        shape = self._core.shape_of(symbol)
        return frozenset() if shape is None else shape.members

    def _fits(
        self, value: object, annotation: ast.expr | None, scope: TypeScope, depth: int
    ) -> bool | None:
        """Whether a literal argument fits the written type: True, False, or None where
        this rule cannot say (a protocol, a type variable, a class it does not read). An
        alias is read through to what it names, in its own module."""
        if annotation is None:
            return True
        if depth == 0:
            return None
        if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
            return _any_fits(
                [self._fits(value, part, scope, depth - 1) for part in alternatives(annotation)]
            )
        if isinstance(annotation, ast.Constant):
            if annotation.value is None:
                return value is None
            if isinstance(annotation.value, str):
                try:
                    written = ast.parse(annotation.value.strip(), mode="eval").body
                except SyntaxError:
                    return None
                return self._fits(value, written, scope, depth - 1)
            return None
        if isinstance(annotation, ast.Subscript):
            return self._fits_form(value, annotation, scope, depth)
        if not is_name(annotation):
            return None
        targets = scope.lookup(annotation)
        if len(targets) != 1:
            return None
        target = targets[0]
        if is_callable_form(target):
            # A bare `Callable`: a function and a class are callable; no literal is.
            return value is _FUNCTION_VALUE or value is _CLASS_VALUE
        if target.module == BUILTINS:
            return _fits_builtin(value, target.member or "")
        if target.module in _TYPING and target.member in ("Any", "LiteralString"):
            return target.member == "Any" or isinstance(value, str) or value is _SOME_TEXT
        alias = self._core.assigned(target)
        if alias is None:
            return None
        written, alias_scope = alias
        return self._fits(value, written, alias_scope, depth - 1)

    def _fits_form(
        self, value: object, annotation: ast.Subscript, scope: TypeScope, depth: int
    ) -> bool | None:
        written = (
            list(annotation.slice.elts)
            if isinstance(annotation.slice, ast.Tuple)
            else [annotation.slice]
        )
        targets = scope.lookup(annotation.value) if is_name(annotation.value) else ()
        if len(targets) != 1:
            return None
        target = targets[0]
        callable_value = value is _FUNCTION_VALUE or value is _CLASS_VALUE
        if is_callable_form(target):
            if not callable_value:
                return False
            # `Callable[..., Any]` takes any callable. A listed signature or a written return
            # (`Callable[[int], str]`, `Callable[..., Awaitable[int]]`) asks what the
            # function's own signature is, which is not read here.
            return True if self._open_callable(written, scope) else None
        if target.module == BUILTINS and target.member == "type" and callable_value:
            if value is _FUNCTION_VALUE:
                return False
            # `type[Any]` takes any class; whether a class is a `type[X]` is not read here.
            return True if self._is_any(written[0], scope) else None
        if target.module in _TYPING:
            if target.member == "Literal":
                if value is _SOME_TEXT:
                    return None
                return any(
                    isinstance(part, ast.Constant)
                    and type(part.value) is type(value)
                    and part.value == value
                    for part in written
                )
            if target.member == "Optional":
                return _any_fits([value is None, self._fits(value, written[0], scope, depth - 1)])
            if target.member == "Union":
                return _any_fits([self._fits(value, part, scope, depth - 1) for part in written])
            if target.member == "Annotated":
                return self._fits(value, written[0], scope, depth - 1)
            return None
        # A generic class (`list[str]`): the literal fits its class or does not.
        return self._fits(value, annotation.value, scope, depth - 1)

    def _open_callable(self, written: list[ast.expr], scope: TypeScope) -> bool:
        """Whether `Callable[...]`'s arguments are `..., Any`: any callable fits."""
        return (
            len(written) == 2
            and isinstance(written[0], ast.Constant)
            and written[0].value is Ellipsis
            and self._is_any(written[1], scope)
        )

    @staticmethod
    def _is_any(node: ast.expr, scope: TypeScope) -> bool:
        if not is_name(node):
            return False
        targets = scope.lookup(node)
        return len(targets) == 1 and targets[0].module in _TYPING and targets[0].member == "Any"


def _is_overload(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        (isinstance(d, ast.Name) and d.id == "overload")
        or (isinstance(d, ast.Attribute) and d.attr == "overload")
        for d in node.decorator_list
    )


def _bind_arguments(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    arguments: list[CallArgument],
    *,
    method: bool,
) -> dict[int, ast.expr | None] | None:
    """Each argument's parameter annotation (None where none is written), and for a
    method the receiver's at `RECEIVER`; or None where the arguments do not fit the
    parameters: too many, a name it does not take, or a parameter with no default left
    out (`type_solving.bind_arguments`, the resolver's rule for a header method too)."""
    written = node.args
    static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in node.decorator_list)
    by_place = [*written.posonlyargs, *written.args]
    defaults = len(written.defaults)
    optional = {a.arg for a in by_place[-defaults:]} if defaults else set()
    optional |= {
        a.arg for a, default in zip(written.kwonlyargs, written.kw_defaults) if default is not None
    }
    ordered: list[tuple[ast.arg, ParameterKind]] = [
        *((a, "positional_only") for a in written.posonlyargs),
        *((a, "positional") for a in written.args),
    ]
    bound: dict[int, ast.expr | None] = {}
    if method and not static and ordered:
        bound[RECEIVER] = ordered[0][0].annotation
        ordered = ordered[1:]
    ordered += [(a, "var_positional") for a in (written.vararg,) if a is not None]
    ordered += [(a, "keyword_only") for a in written.kwonlyargs]
    ordered += [(a, "var_keyword") for a in (written.kwarg,) if a is not None]
    places = bind_arguments([(a.arg, kind, a.arg in optional) for a, kind in ordered], arguments)
    if places is None:
        return None
    return bound | {position: ordered[index][0].annotation for position, index in places.items()}


_TYPING = frozenset({"typing", "typing_extensions"})
_CALLABLE_MODULES = frozenset({*_TYPING, "collections/abc", "_collections_abc"})
# A bound on how far a written type and its aliases are followed.
_DEPTH = 16
# Where `_bind_arguments` puts the receiver's written type (`self`), beside the arguments'
# positions.
RECEIVER = -1


def type_at(types: Sequence[TypeRef | None], position: int) -> TypeRef | None:
    return types[position] if 0 <= position < len(types) else None


def _any_fits(fits: list[bool | None]) -> bool | None:
    """One of several types: fits where one fits, refuses where every one refuses."""
    if any(fit is True for fit in fits):
        return True
    return False if all(fit is False for fit in fits) else None


def is_callable_form(target: Target) -> bool:
    """`typing.Callable` or `collections.abc.Callable`."""
    return target.member == "Callable" and target.module in _CALLABLE_MODULES


def is_type_variable(node: ast.expr, scope: TypeScope) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value.strip(), mode="eval").body
        except SyntaxError:
            return False
    if not is_name(node):
        return False
    targets = scope.lookup(node)
    return len(targets) == 1 and targets[0].kind == "type_variable"


def is_name(node: ast.expr) -> bool:
    return isinstance(node, ast.Name | ast.Attribute)


def _text(annotation: ast.expr | None) -> str:
    return "" if annotation is None else ast.unparse(annotation)
