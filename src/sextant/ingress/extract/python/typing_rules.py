"""Rule 1 (spec 2026-11-06 §3a): a type WRITTEN in the code, as a `TypeRef`.

The written name is bound through the file's own names (`imports.py`) and read as the
typing specification defines it:
- `Optional[X]` and `X | None` are `X` with `nullable`;
- a union is the type arguments of `typing/Union#`;
- `type[X]` is `X` itself, so a factory that returns a class reads as that class;
- `Annotated[X, ...]`, `ClassVar[X]`, `Final[X]`, `Required[X]`, `NotRequired[X]` and
  `ReadOnly[X]` are `X`, and each of those qualifiers written bare (`x: Final = 3`) is no
  type;
- a type variable is its bare name, as a JVM type variable is (D00 §5a);
- `Self` is the enclosing class;
- `List`, `Dict` and typing's other aliases of a builtin or `collections` class are that
  class (PEP 585), and `LiteralString` is `str`, whose methods it has.

A module-level type alias (`X = Annotated[T, ...]`, `X: TypeAlias = ...`, `type X = ...`) is
the type it is written to be, in this file and, through its header, in every file that
imports it (`project.py`).

A name the file does not bind gives no type: it is never guessed. A name bound to a closed
list (`imports.py`) is the union of what each binding names. A name of a library is its
defining symbol where the scan's libraries say (`libraries.py`); elsewhere an imported name
keeps the symbol its import line gives.
"""

import ast
import builtins
from dataclasses import dataclass, field, replace

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.domain.type_solving import CALLABLE_TYPES
from sextant.ingress.extract.python.class_hierarchy import Alias, is_variable
from sextant.ingress.extract.python.imports import ModuleIndex, is_typing, resolve
from sextant.ingress.extract.python.name_sources import Binding, Target
from sextant.ingress.extract.python.type_refs import (
    ANY,
    BUILTINS,
    NONE,
    NULLABILITY_RESOLVED,
    as_argument,
    known,
    union_of,
)

_BUILTIN_NAMES = frozenset(dir(builtins))
# Forms whose meaning is their one type argument.
_WRAPPERS = frozenset({"ClassVar", "Final", "Required", "NotRequired", "ReadOnly", "Type"})
# The qualifiers among them: written bare (`x: Final = 3`), each says how a name is bound,
# never what type it holds, so a bare one gives no type.
_QUALIFIERS = _WRAPPERS - {"Type"}
# A bound on how deep a written type is followed, so an alias that names itself ends.
_DEPTH = 32
# typing's names for builtin and `collections` classes (PEP 585), and `LiteralString`,
# which has `str`'s methods: each is the class it names.
_ALIASES = {
    "List": "builtins/list#",
    "Dict": "builtins/dict#",
    "Set": "builtins/set#",
    "FrozenSet": "builtins/frozenset#",
    "Tuple": "builtins/tuple#",
    "DefaultDict": "collections/defaultdict#",
    "OrderedDict": "collections/OrderedDict#",
    "Counter": "collections/Counter#",
    "ChainMap": "collections/ChainMap#",
    "Deque": "collections/deque#",
    "LiteralString": "builtins/str#",
}
_TYPING_NAMES = frozenset({"typing", "typing_extensions"})
# D00 §5b: the wire type of each class whose wire form the language itself fixes, in the
# vocabulary's own words. A map's keys are arbitrary, which `object` cannot say.
_WIRE_TYPES = {
    "builtins/str#": "string",
    "builtins/int#": "integer",
    "builtins/float#": "number",
    "builtins/bool#": "boolean",
    "builtins/list#": "array",
    "builtins/set#": "array",
    "builtins/frozenset#": "array",
    "builtins/tuple#": "array",
    "typing/Sequence#": "array",
    "collections/abc/Sequence#": "array",
    "typing/MutableSequence#": "array",
    "collections/abc/MutableSequence#": "array",
    "typing/Collection#": "array",
    "collections/abc/Collection#": "array",
    "typing/Iterable#": "array",
    "collections/abc/Iterable#": "array",
    "typing/MutableSet#": "array",
    "collections/abc/MutableSet#": "array",
    "collections/deque#": "array",
    "builtins/dict#": "map",
    "typing/Mapping#": "map",
    "collections/abc/Mapping#": "map",
    "typing/MutableMapping#": "map",
    "collections/abc/MutableMapping#": "map",
    "collections/defaultdict#": "map",
    "collections/OrderedDict#": "map",
    "collections/Counter#": "map",
}
# Classes a serializer writes as a scalar of its own choosing (N12 `known_types`): the
# language fixes none of them, so they carry no wire type here.
_SERIALIZERS = frozenset({"builtins/bytes#", "builtins/bytearray#"})
_SERIALIZER_MODULES = frozenset({"datetime", "uuid", "decimal"})
# The type variable `Self` is read as in a library's signature: the receiver's type fills it.
SELF = "Self"


@dataclass(frozen=True)
class TypeScope:
    """What a written type is read against: the module's names, the enclosing class
    body's names (a method's annotations are read in its class body), the PEP 695 type
    parameters of the enclosing class and function, and the class `Self` stands for."""

    names: dict[str, Binding]
    here: str
    index: ModuleIndex = field(default_factory=lambda: ModuleIndex(frozenset()))
    class_names: dict[str, Binding] = field(default_factory=dict)
    self_type: str | None = None
    type_parameters: dict[str, Binding] = field(default_factory=dict)

    def with_type_parameters(self, written: list[ast.type_param]) -> "TypeScope":
        """This scope with `written` (`def f[S]`, `class C[T]`) bound as type
        variables, which hide every other binding of their names."""
        if not written:
            return self
        own = {
            type_parameter_name(one): Binding(
                (
                    Target(
                        self.here,
                        type_parameter_name(one),
                        "type_variable",
                        # `default_value` is of Python 3.13's grammar.
                        getattr(one, "default_value", None),
                        limit=getattr(one, "bound", None),
                    ),
                )
            )
            for one in written
        }
        return replace(self, type_parameters={**self.type_parameters, **own})

    def lookup(self, node: ast.expr) -> tuple[Target, ...]:
        """The targets a written name or dotted name refers to: the type parameters
        first, then the class body, then the module, then the builtins."""
        for names in (self.type_parameters, self.class_names, self.names):
            found = resolve(node, names, self.index)
            if found:
                return found
        head = node
        while isinstance(head, ast.Attribute):
            head = head.value
        if isinstance(head, ast.Name) and head.id in _BUILTIN_NAMES:
            return resolve(node, {head.id: Binding((Target(BUILTINS, head.id),))}, self.index)
        return ()


def type_parameter_name(parameter: ast.type_param) -> str:
    """A PEP 695 type parameter's name; each of its three kinds has one."""
    assert isinstance(parameter, ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple)
    return parameter.name


def type_ref(node: ast.expr, scope: TypeScope) -> TypeRef | None:
    """The written type `node` names, or None where the file does not say."""
    return _read(node, scope, _DEPTH)


def written_type(node: ast.expr, scope: TypeScope) -> TypeRef:
    """The type of a WRITTEN annotation. Where the file does not name it, the
    annotation's own text, bare: it names no type (`symbols.names_a_type`), and it is
    kept apart from `UNANNOTATED`, which is what a parameter with no annotation has."""
    found = type_ref(node, scope)
    if found is not None:
        return found
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return TypeRef(symbol=node.value.strip())
    return TypeRef(symbol=ast.unparse(node))


def attribute_scope(annotation: ast.expr, scope: TypeScope) -> TypeScope:
    """What the annotation of a class-body attribute is read with: `Self` in a `ClassVar` is kept
    as written, as in a method's return (`signatures`), since it is the class the attribute is
    read on. An object's attribute is also a field on the wire, whose class is the one that
    declares it."""
    if scope.self_type is None or not is_class_variable(annotation, scope):
        return scope
    return replace(scope, self_type=SELF)


def own_return_type(annotation: ast.expr, types: TypeScope) -> TypeRef | None:
    """The type a function of this file declares it returns, as the scanner reads it off a
    call's result: the written type, type variables kept for the receiver's type arguments to
    fill, and `type[X]` the class object. None where the file does not name it, or it is
    `Any`."""
    found = type_ref(annotation, types)
    if found is None or found.symbol == ANY:
        return None
    return found


def wire_projected(written: TypeRef, scope: TypeScope) -> TypeRef:
    """`written` with D00 §5b's wire type at every level, where the language fixes it:
    `str` is a string, `list` an array, `dict` a map, any other class an object. A type
    parameter of the enclosing class or function (`T`, `Self`) is an object, as the JVM's
    `T` is: what fills it is a type, never a scalar the language fixes. `None`, a special
    form (`Any`, a union, `Literal`), a written text that names no type, and a class a
    serializer writes as a scalar of its own choosing carry none."""
    arguments = [wire_projected(argument, scope) for argument in written.arguments]
    symbol = written.symbol
    module = symbol.partition("/")[0]
    wire: str | None
    if symbol in _WIRE_TYPES:
        wire = _WIRE_TYPES[symbol]
    elif _is_type_parameter(symbol, scope):
        wire = "object"
    elif (
        symbol == NONE
        or not names_a_type(symbol)
        or module in _TYPING_NAMES
        or module in _SERIALIZER_MODULES
        or symbol in _SERIALIZERS
    ):
        wire = None
    else:
        wire = "object"
    return written.model_copy(update={"arguments": arguments, "wire_type": wire})


def _is_type_parameter(symbol: str, scope: TypeScope) -> bool:
    """Whether a bare symbol is a type variable the scope binds (`class C[T]`, `def f[S]`,
    `T = TypeVar("T")`), or `Self` inside a class: the one way a type reference is a bare
    name that names a type to come, rather than text the file does not name."""
    if symbol == SELF:
        return scope.self_type is not None
    if names_a_type(symbol) or not symbol.isidentifier():
        return False
    targets = scope.lookup(ast.Name(id=symbol))
    return len(targets) == 1 and targets[0].kind == "type_variable"


def is_class_variable(annotation: ast.expr, scope: TypeScope, depth: int = _DEPTH) -> bool:
    """Whether a class-body annotation is `ClassVar`, bare or with its type argument, in a
    string, or as the first argument of `Annotated`: the one form that makes an annotated
    class-body name the class's own rather than an instance variable (PEP 526)."""
    if depth == 0:
        return False
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value.strip(), mode="eval").body
        except SyntaxError:
            return False
    head = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    if not isinstance(head, ast.Name | ast.Attribute):
        return False
    targets = scope.lookup(head)
    if len(targets) != 1:
        return False
    if is_typing(targets[0], "ClassVar"):
        return True
    if is_typing(targets[0], "Annotated") and isinstance(annotation, ast.Subscript):
        written = annotation.slice
        first = written.elts[0] if isinstance(written, ast.Tuple) else written
        return is_class_variable(first, scope, depth - 1)
    return False


def is_not_required(
    annotation: ast.expr, scope: TypeScope, *, total: bool, depth: int = _DEPTH
) -> bool:
    """Whether a class-body annotation lets its key be left out (the typing specification's
    `TypedDict` rule): `NotRequired[...]`, or any key of a class written `total=False` not
    written `Required[...]`; either may sit as `Annotated`'s first argument or in a string."""
    if depth == 0:
        return not total
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value.strip(), mode="eval").body
        except SyntaxError:
            return not total
    head = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    targets = scope.lookup(head) if isinstance(head, ast.Name | ast.Attribute) else []
    if len(targets) == 1 and isinstance(annotation, ast.Subscript):
        if is_typing(targets[0], "NotRequired"):
            return True
        if is_typing(targets[0], "Required"):
            return False
        if is_typing(targets[0], "Annotated"):
            written = annotation.slice
            first = written.elts[0] if isinstance(written, ast.Tuple) else written
            return is_not_required(first, scope, total=total, depth=depth - 1)
    return not total


def type_symbol(target: Target) -> str:
    """The SCIP type descriptor of a target: `app/m#` for a module, `app/m/C#` for a
    class, `app/m/Outer$Inner#` for a nested class (D00 §1)."""
    if target.member is None:
        return f"{target.module}#"
    nested = target.member.replace(".", "$")
    return f"{target.module}/{nested}#" if target.module else f"{nested}#"


def _class_object_of(held: TypeRef) -> TypeRef:
    return TypeRef(
        symbol=f"{BUILTINS}/type#",
        arguments=[as_argument(held)],
        nullable=held.nullable,
        nullable_resolution=NULLABILITY_RESOLVED,
    )


def _read(
    node: ast.expr, scope: TypeScope, depth: int, reading: frozenset[Target] = frozenset()
) -> TypeRef | None:
    if depth == 0:
        return None
    if isinstance(node, ast.Constant):
        if node.value is None:
            return known(NONE, nullable=True)
        if isinstance(node.value, str):
            try:
                written = ast.parse(node.value.strip(), mode="eval").body
            except SyntaxError:
                return None
            return _read(written, scope, depth - 1, reading)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return union_of([_read(part, scope, depth - 1, reading) for part in alternatives(node)])
    if isinstance(node, ast.Subscript):
        return _subscript(node, scope, depth, reading)
    if isinstance(node, ast.Name | ast.Attribute):
        targets = scope.lookup(node)
        found = [_bare(_named(target, scope, depth, reading)) for target in targets]
        return found[0] if len(found) == 1 else union_of(found) if found else None
    return None


def _bare(named: Alias | None) -> TypeRef | None:
    """The type a name written with no arguments is: a type variable is written as one, and one
    left open in an alias is `Any` (`Alias.given`)."""
    if named is None or is_variable(named.typed):
        return None if named is None else named.typed
    return named.given([])


def is_annotated(written: ast.expr | None, scope: TypeScope) -> bool:
    """Whether `written` is `Annotated[X, ...]`."""
    return isinstance(written, ast.Subscript) and any(
        is_typing(target, "Annotated") for target in scope.lookup(written.value)
    )


def alias_type(target: Target, scope: TypeScope) -> Alias | None:
    """The type the alias or type variable `target` of this scope's file is, its own type
    variables left open for the arguments a use of it writes."""
    return _named(target, scope, _DEPTH, frozenset())


def _named(
    target: Target, scope: TypeScope, depth: int, reading: frozenset[Target]
) -> Alias | None:
    found = _written_as(target, scope, depth, reading)
    return Alias(found) if isinstance(found, TypeRef) else found


def _written_as(
    target: Target, scope: TypeScope, depth: int, reading: frozenset[Target]
) -> TypeRef | Alias | None:
    if target.kind == "type_variable" and target.member is not None:
        return TypeRef(symbol=target.member.rpartition(".")[2])
    if target.kind in ("type_alias", "variable") and target.alias_of is not None:
        if target in reading:
            if target.kind == "variable":
                return None
            # An alias that names itself on the path (`X = list[X]`) is written as the code
            # writes it, its name: reading it again repeats it without end.
            return known(type_symbol(target))
        inside = scope.with_type_parameters(list(target.type_parameters))
        typed = _read(target.alias_of, inside, depth - 1, reading | {target})
        return None if typed is None else Alias(typed, _declared(target.type_parameters))
    if target.kind in ("variable", "function", "new_class"):
        return None
    headers = scope.index.headers
    if (
        target.kind is None
        and target.member is not None
        and headers is not None
        and scope.index.owns(target.module)
    ):
        # Another file of the module binds the name to a module-level type alias
        # (`DbSession = Annotated[Session, ...]`): as a type here it is what the alias is.
        aliased = headers.alias(target.module, target.member)
        if aliased is not None:
            return aliased
    if (
        target.kind is None
        and target.member is not None
        and headers is not None
        and scope.index.owns(target.module)
        and headers.names_a_value(target.module, target.member)
    ):
        # Another file of the module binds the name to a value or an alias of a type its own
        # scope reads (`SaveFixture = Callable[...]`): as a type here it names no class.
        return None
    if is_typing(target, "Any"):
        return TypeRef(symbol=ANY)
    if any(is_typing(target, qualifier) for qualifier in _QUALIFIERS):
        return None
    if target.module in _TYPING_NAMES and target.member in _ALIASES:
        return known(_ALIASES[target.member])
    if is_typing(target, "Self"):
        return known(scope.self_type) if scope.self_type is not None else None
    if target.module == BUILTINS and target.member == "None":
        return known(NONE, nullable=True)
    libraries = scope.index.libraries
    if target.kind is None and libraries is not None and not scope.index.owns(target.module):
        second = libraries.alias(target)
        if second is not None:
            return second
    return known(type_symbol(target))


def _subscript(
    node: ast.Subscript, scope: TypeScope, depth: int, reading: frozenset[Target]
) -> TypeRef | None:
    targets = scope.lookup(node.value) if isinstance(node.value, ast.Name | ast.Attribute) else ()
    written = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
    if not targets:
        return None
    # A name two branches bind differently (`if A: X = Mapped` / `else: X = Column`): each
    # binding takes the arguments.
    return union_of([_subscripted(target, written, scope, depth, reading) for target in targets])


def _literals(written: list[ast.expr]) -> list[str | int | bool | None] | None:
    """The values `Literal[...]` lists; None where one is no plain value (an enum member)."""
    found: list[str | int | bool | None] = []
    for part in written:
        if not isinstance(part, ast.Constant) or not isinstance(part.value, str | int | None):
            return None
        found.append(part.value)
    return found


def _subscripted(
    target: Target,
    written: list[ast.expr],
    scope: TypeScope,
    depth: int,
    reading: frozenset[Target],
) -> TypeRef | None:
    """What `target[written]` is as a type."""
    if is_typing(target, "Optional"):
        return union_of([_read(written[0], scope, depth - 1, reading), known(NONE, nullable=True)])
    if is_typing(target, "Union"):
        return union_of([_read(part, scope, depth - 1, reading) for part in written])
    if is_typing(target, "Annotated") or any(is_typing(target, w) for w in _QUALIFIERS):
        return _read(written[0], scope, depth - 1, reading)
    if (target.module == BUILTINS and target.member == "type") or is_typing(target, "Type"):
        # The class object stays `type[X]` (A11), the form the scanner holds elsewhere.
        held = _read(written[0], scope, depth - 1, reading)
        return None if held is None else _class_object_of(held)
    if is_typing(target, "Literal"):
        return known(type_symbol(target)).model_copy(update={"literals": _literals(written)})
    base = _named(target, scope, depth, reading)
    if base is None:
        return None
    if base.typed.symbol in CALLABLE_TYPES and not base.typed.arguments:
        # `Callable[[P], R]`: its parameters, then what calling it gives; `R` alone where the
        # parameters are not listed (`...`, a `ParamSpec`).
        listed = written[0].elts if len(written) == 2 and isinstance(written[0], ast.List) else []
        taken = [
            as_argument(_read(p, scope, depth - 1, reading) or TypeRef(symbol=ANY)) for p in listed
        ]
        gives = _read(written[-1], scope, depth - 1, reading)
        if gives is None:
            return base.given([*taken, TypeRef(symbol=ANY)] if taken else [])
        return base.given([*taken, as_argument(gives)])
    if base.parameters is not None:
        # Each argument has its own parameter, a list of types or `...` one too (`X[A, ..., B]`).
        return base.given(
            [
                as_argument(_read(p, scope, depth - 1, reading) or TypeRef(symbol=ANY))
                for p in written
            ]
        )
    arguments = [
        _read(part, scope, depth - 1, reading)
        for part in written
        if not (isinstance(part, ast.Constant) and part.value is Ellipsis)
    ]
    # An argument the file does not name drops every argument, as an erased type does:
    # a partial list would put a known type at the wrong position.
    if any(argument is None for argument in arguments):
        return base.given([])
    return base.given([as_argument(one) for one in arguments if one is not None])


def _declared(written: tuple[ast.type_param, ...]) -> tuple[str, ...] | None:
    """The type parameters a type statement declares, in order: None where it declares none, and
    empty where one takes any number of types (`type X[*Ts] = ...`), so no argument has a known
    place."""
    if not written:
        return None
    if any(isinstance(one, ast.TypeVarTuple) for one in written):
        return ()
    return tuple(type_parameter_name(one) for one in written)


def alternatives(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return [*alternatives(node.left), *alternatives(node.right)]
    return [node]


def is_class_object(annotation: ast.expr, types: TypeScope, depth: int = 8) -> bool:
    """Whether a written type is `type[X]` or `Type[X]` (or one of them or `None`): the
    value is a class object."""
    if depth == 0:
        return False
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value.strip(), mode="eval").body
        except SyntaxError:
            return False
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        parts = [annotation.left, annotation.right]
        held = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is None)]
        return bool(held) and all(is_class_object(p, types, depth - 1) for p in held)
    if not isinstance(annotation, ast.Subscript) or not isinstance(
        annotation.value, ast.Name | ast.Attribute
    ):
        return False
    targets = types.lookup(annotation.value)
    if len(targets) != 1:
        return False
    (target,) = targets
    if target == Target(BUILTINS, "type") or is_typing(target, "Type"):
        return True
    return is_typing(target, "Optional") and is_class_object(annotation.slice, types, depth - 1)
