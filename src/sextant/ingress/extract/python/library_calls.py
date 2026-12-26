"""`LibraryCalls` gives the type a library call, construction or metaclass call returns.

- **Type variables (OI-324):** a return written with a type variable takes the type the
  receiver's type arguments give it (`list[User].pop()` is a `User`), through the class's
  written bases to the one that defines the method (`dict_items[K, V].__iter__` is
  `ItemsView`'s), with `Self` the receiver's own type; and a function's own type variable
  takes the type of the argument that fills it (`sorted(users)` is a `list[User]`). The
  overload is chosen first; a type variable nothing fills leaves the call untyped.
- **Callables (design 2026-11-06-reading-decorators §3b):** a return written
  `Callable[[P, ...], R]` is a callable whose call gives `R` (a decorator factory's
  result: `click.group()` returns `Callable[[F], Group]`). `R` is a class, or a type
  variable the call's arguments fill; the scanner reads the call (`written_returns.py`).
"""

import ast
from collections.abc import Sequence
from dataclasses import replace
from itertools import zip_longest

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import names_a_type
from sextant.domain.type_solving import CALLABLE_TYPES, solve_type_variables
from sextant.domain.type_solving import argument_value as _value
from sextant.ingress.extract.python.class_hierarchy import (
    ClassShape,
    completed,
    fill_known,
    parameter_mapping,
    substitute,
)
from sextant.ingress.extract.python.class_objects import TYPE_OF
from sextant.ingress.extract.python.library_core import LibraryCore
from sextant.ingress.extract.python.library_files import LibraryFiles
from sextant.ingress.extract.python.library_overloads import (
    RECEIVER,
    LibraryOverloads,
    is_callable_form,
    is_name,
    is_type_variable,
    type_at,
)
from sextant.ingress.extract.python.library_tables import Table, class_body, statements_of
from sextant.ingress.extract.python.name_sources import CallableType, Returned, Target
from sextant.ingress.extract.python.type_refs import UNION
from sextant.ingress.extract.python.typing_rules import (
    SELF,
    TypeScope,
    is_class_object,
    type_ref,
    written_type,
)

type _Function = tuple[Table, Target, list[ast.FunctionDef | ast.AsyncFunctionDef]]


class LibraryCalls:
    """What the library calls of one scan return, each call shape answered once, read
    through the one `Libraries` object of the scan."""

    def __init__(self, core: LibraryCore, files: LibraryFiles, overloads: LibraryOverloads) -> None:
        self._core = core
        self._files = files
        self._overloads = overloads
        # A call's callee, read once however many calls name it (GUIDELINES §8.7).
        self._functions: dict[tuple[str, str], _Function | None] = {}
        # Each call shape's answer (`call_returns`) and each construction's (`construct`).
        self._answers: dict[tuple[object, ...], Returned | None] = {}
        self._made: dict[tuple[object, ...], TypeRef | None] = {}
        # The protocols `_as_protocol` is reading now.
        self._fitting: set[str] = set()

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
        # One answer per call shape, read once however many calls ask it (GUIDELINES §8.7):
        # what the answer depends on is exactly what the key holds.
        key = (
            owner,
            name,
            tuple(_argument_key(argument) for argument in arguments),
            unpacked,
            _type_key(receiver),
            tuple(_type_key(typed) for typed in argument_types),
            _type_key(self_type),
        )
        if key not in self._answers:
            self._answers[key] = self._call_returns(
                owner, name, arguments, unpacked, receiver, argument_types, self_type
            )
        return self._answers[key]

    def _call_returns(
        self,
        owner: str,
        name: str,
        arguments: Sequence[CallArgument],
        unpacked: bool,
        receiver: TypeRef | None,
        argument_types: Sequence[TypeRef | None],
        self_type: TypeRef | None,
    ) -> Returned | None:
        defining = self._defining_class(owner, name, receiver, self_type)
        if defining is None:
            return None
        found_in, mapping = defining
        key = (found_in, name)
        if key not in self._functions:
            self._functions[key] = self._function(found_in, name)
        known = self._functions[key]
        if known is None:
            return None
        table, target, defined = known
        recording, self._core.recording = self._core.recording, False
        inside, self._core.inside = self._core.inside, True
        try:
            scope = replace(self._core.scope(table), self_type=SELF)
            chosen = self._overloads.choose(
                defined,
                list(arguments),
                list(argument_types),
                scope,
                method=target.member is not None,
                unpacked=unpacked or any(a.keyword == _UNPACKED for a in arguments),
            )
            found = None if chosen is None else self._filled(chosen, argument_types, mapping, scope)
        finally:
            self._core.recording = recording
            self._core.inside = inside
        if found is None:
            # A type variable (`-> _T`) nothing fills, a special form or a name no library
            # read defines: what the call returns depends on more than the signature says.
            return None
        return found

    def defines_coroutine(self, owner: str, name: str) -> bool:
        """Whether `name` called on `owner` (the class of its lookup order that defines it,
        or the module) is written `async def` in every definition (U9): its call gives a
        coroutine, whose awaited value is the written return."""
        defining = self._defining_class(owner, name, None, None)
        if defining is None:
            return False
        key = (defining[0], name)
        if key not in self._functions:
            self._functions[key] = self._function(defining[0], name)
        known = self._functions[key]
        return known is not None and all(
            isinstance(node, ast.AsyncFunctionDef) for node in known[2]
        )

    def metaclass_call(
        self,
        metaclass: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | bool:
        """What calling a class whose metaclass is `metaclass` gives, by the typing
        specification: the `__call__` the metaclass's lookup order defines decides it. True
        where that is `type.__call__`, or where every overload the arguments choose returns a
        type variable or `Self` (the class called: `EnumMeta.__call__`'s member lookup); the
        one class every chosen overload names otherwise. False where an overload returns a
        class object (`-> type[Enum]`: a new class), where the overloads disagree, or where
        none is chosen: what the call makes is not one class this rule can name."""
        defining = self._defining_class(metaclass, _CALL, None, None)
        if defining is None:
            return False
        found_in, _ = defining
        if found_in == TYPE_OF:
            return True
        known = self._function(found_in, _CALL)
        if known is None:
            return False
        table, _, defined = known
        recording, self._core.recording = self._core.recording, False
        inside, self._core.inside = self._core.inside, True
        try:
            scope = replace(self._core.scope(table), self_type=SELF)
            chosen = self._overloads.choose(
                defined,
                list(arguments),
                list(argument_types),
                scope,
                method=True,
                unpacked=unpacked or any(a.keyword == _UNPACKED for a in arguments),
            )
            answers: set[str] = set()
            for node, _ in chosen or []:
                if node.returns is None or is_class_object(node.returns, scope):
                    return False
                written = written_type(node.returns, scope)
                answers.add(
                    _INSTANCE
                    if written.symbol == SELF or not names_a_type(written.symbol)
                    else written.symbol
                )
        finally:
            self._core.recording = recording
            self._core.inside = inside
        if len(answers) != 1:
            return False
        (answer,) = answers
        return True if answer == _INSTANCE else TypeRef(symbol=answer)

    def construct(
        self,
        owner: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
    ) -> TypeRef | None:
        """The type a library class's constructor call makes, its type parameters filled
        by the arguments its own `__new__` or `__init__` takes (`enumerate(users)` is an
        `enumerate[User]`); None where the class has none or one is not filled."""
        key = (
            owner,
            tuple(_argument_key(argument) for argument in arguments),
            tuple(_type_key(typed) for typed in argument_types),
        )
        if key not in self._made:
            self._made[key] = self._construct(owner, arguments, argument_types)
        return self._made[key]

    def _construct(
        self,
        owner: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
    ) -> TypeRef | None:
        shape = self._core.shape_of(owner)
        if shape is None or not shape.parameters:
            return None
        own = TypeRef(symbol=owner, arguments=[TypeRef(symbol=p) for p in shape.parameters])
        for method in ("__new__", "__init__"):
            if method not in shape.members:
                continue
            known = self._function(owner, method)
            if known is None:
                return None
            table, _, defined = known
            recording, self._core.recording = self._core.recording, False
            inside, self._core.inside = self._core.inside, True
            try:
                scope = replace(self._core.scope(table), self_type=SELF)
                chosen = self._overloads.choose(
                    defined,
                    list(arguments),
                    list(argument_types),
                    scope,
                    method=True,
                    unpacked=any(a.keyword in (_UNPACKED, "*") for a in arguments),
                )
                if chosen is None or len(chosen) != 1:
                    return None
                ((node, bound),) = chosen
                solved = self._solve(bound, argument_types, scope)
                # What the constructor states it makes: `__new__`'s return, or the type
                # `__init__` writes for `self` (`self: Link[M, M]`, the typing specification).
                written = node.returns if method == "__new__" else bound.get(RECEIVER)
                made = TypeRef(symbol=SELF) if written is None else written_type(written, scope)
                solved = self._completed_by_default(solved, shape, bound, scope)
            finally:
                self._core.recording = recording
                self._core.inside = inside
            if made.symbol == _ANY and method == "__new__":
                # `-> Any` names no other class: `__init__` states what is made.
                continue
            if made.symbol == SELF:
                made = own
            if made.symbol != owner:
                # `reversed(xs)` is written to give what `xs.__reversed__()` gives.
                other = substitute(made, solved)
                if other is None or method != "__new__":
                    return None
                return other if self._gives_a_class(other, frozenset()) else None
            filled = substitute(made, solved)
            if filled is None or len(filled.arguments) != len(shape.parameters):
                return None
            return filled
        return None

    def _completed_by_default(
        self,
        solved: dict[str, TypeRef],
        shape: ClassShape,
        bound: dict[int, ast.expr | None],
        scope: TypeScope,
    ) -> dict[str, TypeRef]:
        """`solved` with what a type parameter of the class that it leaves open is: its written
        default (PEP 696) where no argument given is written with it, else any type
        (`Many[C, Any]`; the typing specification). One an argument's parameter names is that
        argument's to fill, so its default is not what it is."""
        asked = {
            name.id
            for position, annotation in bound.items()
            if position != RECEIVER and annotation is not None
            for name in ast.walk(annotation)
            if isinstance(name, ast.Name)
        }
        found = dict(solved)
        for parameter, default in zip_longest(shape.parameters, shape.defaults):
            if parameter not in found:
                filled = None
                if default is not None and parameter not in asked:
                    filled = substitute(default, found)
                found[parameter] = filled or TypeRef(symbol=_ANY)
        return found

    def _defining_class(
        self, owner: str, name: str, receiver: TypeRef | None, self_type: TypeRef | None
    ) -> tuple[str, dict[str, TypeRef]] | None:
        """The class whose definition of `name` a call on `owner` runs, by its lookup order,
        with what the receiver's type gives that class's type parameters (and `Self`). A
        module, or a class whose order is not read, is looked in only itself."""
        shape = self._core.shape_of(owner)
        if shape is None:
            return owner, {}
        instance = receiver if receiver is not None and receiver.symbol == owner else None
        instance = instance or TypeRef(symbol=owner)
        itself = (self_type or instance).model_copy(
            update={"nullable": None, "nullable_resolution": None}
        )
        given = parameter_mapping(instance, shape)
        if name in shape.members:
            return owner, {**given, SELF: itself}
        order = self._core.hierarchy.order(owner)
        for entry in order or []:
            entry_shape = self._core.shape_of(entry.symbol)
            if entry_shape is None or name not in entry_shape.members:
                continue
            filled = substitute(entry, given) or TypeRef(symbol=entry.symbol)
            return entry.symbol, {**parameter_mapping(filled, entry_shape), SELF: itself}
        return None if order is not None else (owner, {})

    def _gives_a_class(self, returned: TypeRef | CallableType, given: frozenset[str]) -> bool:
        """A class; or a callable whose call gives a class, or a type variable that one of
        its own parameters fills, so the call's argument decides it. A type the scanned
        code wrote and a type variable took (`given`) is one too; so is a union of them."""
        if isinstance(returned, TypeRef):
            if returned.symbol == UNION:
                return all(self._gives_a_class(member, given) for member in returned.arguments)
            return returned.symbol in given or self._core.names_a_class(returned.symbol)
        result = returned.returns.symbol
        if names_a_type(result):
            return self._core.names_a_class(result)
        return any(parameter.symbol == result for parameter in returned.parameters or ())

    def _function(self, owner: str, name: str) -> _Function | None:
        """Each written definition of the function `owner.name` (its `@overload` stubs
        among them), with the module it is in."""
        target = self._files.target_of(owner)
        if target is None:
            return None
        table = self._core.table(target.module)
        if table is None:
            return None
        body = table.tree.body if target.member is None else class_body(table, target)
        if body is None:
            return None
        defined = [
            node
            for node in statements_of(body, table.versions)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name
        ]
        return (table, target, defined) if defined else None

    def _filled(
        self,
        chosen: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, dict[int, ast.expr | None]]],
        argument_types: Sequence[TypeRef | None],
        mapping: dict[str, TypeRef],
        scope: TypeScope,
    ) -> Returned | None:
        """What the chosen definitions return, each type variable filled by the receiver's
        type (`mapping`) or by the argument that fills a function's own one; None where one
        is left, or a return is not a class."""
        types: list[TypeRef | CallableType] = []
        for node, bound in chosen:
            # A function that states no return type and hands back an object it builds
            # (`ns = Namespace(...)`, `return ns`) returns that class (`_built_class`).
            stated = node.returns if node.returns is not None else _built_class(node)
            if stated is None:
                return None
            returned = _callable(stated, scope) or written_type(stated, scope)
            given = {**self._solve(bound, argument_types, scope, mapping.get(SELF)), **mapping}
            if isinstance(returned, TypeRef):
                filled = substitute(returned, given)
                if filled is None or not self._gives_a_class(filled, _symbols_of(given)):
                    return None
                # What the receiver holds (`dict[str, Callable[..., R]]`) keeps its written type;
                # `atomic(using: _C) -> _C` given a function hands back what is called.
                held = returned.symbol in mapping
                returned = filled
                if not held and filled.symbol in CALLABLE_TYPES and filled.arguments:
                    returned = CallableType(None, filled.arguments[-1])
            elif not self._gives_a_class(returned, frozenset()):
                return None
            else:
                # `contextmanager(func: Callable[P, Generator[T]]) -> Callable[P, Manager[T]]`:
                # what the call fills is known; the rest waits for the callable's own call.
                returned = replace(returned, returns=fill_known(returned.returns, given))
            if returned not in types:
                types.append(returned)
        return Returned(tuple(types), "narrowed" if len(types) > 1 else "resolved")

    def _solve(
        self,
        bound: dict[int, ast.expr | None],
        argument_types: Sequence[TypeRef | None],
        scope: TypeScope,
        receiver: TypeRef | None = None,
    ) -> dict[str, TypeRef]:
        """A function's own type variables, each the type of the argument whose parameter
        writes it (`type_solving.solve_type_variables`, the one rule the resolver applies
        too); the `receiver` is the argument of a method's first parameter (`cls: type[S]`)."""
        parameters: list[TypeRef] = []
        arguments: list[TypeRef] = []
        for position, annotation in bound.items():
            typed = receiver if position == RECEIVER else type_at(argument_types, position)
            if typed is None or annotation is None:
                continue
            written = type_ref(annotation, scope)
            if written is not None:
                parameters.append(completed(written, self._core.shape_of))
                arguments.append(typed)
        return dict(solve_type_variables(parameters, arguments, as_base=self._as_base))

    def _as_base(self, actual: TypeRef, base: str) -> TypeRef | None:
        """`actual` as the class `base` of its lookup order, its type parameters filled by
        `actual`'s type arguments, or as the protocol `base` it satisfies (`_as_protocol`);
        None where the order is not read or it is neither."""
        order = self._core.hierarchy.order(actual.symbol)
        shape = self._core.shape_of(actual.symbol)
        if order is None or shape is None:
            return None
        given = parameter_mapping(actual, shape)
        for entry in order:
            if entry.symbol == base:
                return substitute(entry, given)
        return self._as_protocol(actual, base)

    def _as_protocol(self, actual: TypeRef, base: str) -> TypeRef | None:
        """`actual` as the protocol `base` that no class of its order names (the typing
        specification's structural fit): each type parameter of `base` is what `actual`'s own
        methods give where `base` writes them to give it (`SupportsNext[_T]`,
        `def __next__(self) -> _T`, given an `Iterator[One]`). Read from methods called with no
        argument; None where `base` has another member, `actual` lacks one or a parameter
        stays open."""
        shape = self._core.shape_of(base)
        if shape is None or not shape.protocol or not shape.parameters or base in self._fitting:
            # An `Iterator`'s own `__iter__` gives an `Iterator`: `__next__` says of what.
            return None
        open_ = TypeRef(symbol=base, arguments=[TypeRef(symbol=p) for p in shape.parameters])
        written: list[TypeRef] = []
        gives: list[TypeRef] = []
        for name in sorted(shape.members):
            wanted = self._one_type(self.call_returns(base, name, [], receiver=open_))
            given = self._one_type(self.call_returns(actual.symbol, name, [], receiver=actual))
            if wanted is None or given is None:
                return None
            written.append(wanted)
            gives.append(given)
        self._fitting.add(base)
        try:
            solved = solve_type_variables(written, gives, as_base=self._as_base)
        finally:
            self._fitting.discard(base)
        return substitute(open_, dict(solved)) if solved.keys() >= set(shape.parameters) else None

    @staticmethod
    def _one_type(returned: Returned | None) -> TypeRef | None:
        if returned is None or len(returned.types) != 1:
            return None
        (typed,) = returned.types
        return typed if isinstance(typed, TypeRef) else None


_ANY = "typing/Any#"
# A keyword argument unpacked from a mapping (`f(**options)`), as `call_sites.py` writes it.
_UNPACKED = "**"
# A metaclass `__call__` answer: an instance of the class called (`metaclass_call`).
_INSTANCE = "instance"
# What calling a value runs: `type(value).__call__`.
_CALL = "__call__"


def _argument_key(argument: CallArgument) -> tuple[object, ...]:
    """What the overload choice reads of an argument: its keyword and its Python value, with
    the value's class (`True` and `1` are equal, and are not one argument)."""
    value = _value(argument)
    return (argument.keyword, type(value).__name__, value)


def _type_key(typed: TypeRef | None) -> object:
    """A type as a hashable key: its symbol, whether it may be None, and its arguments'."""
    if typed is None:
        return None
    return (typed.symbol, typed.nullable, tuple(_type_key(a) for a in typed.arguments))


def _symbols_of(mapping: dict[str, TypeRef]) -> frozenset[str]:
    """The classes the types in `mapping` name, a union's members among them."""
    found: set[str] = set()
    for typed in mapping.values():
        found.add(typed.symbol)
        if typed.symbol == UNION:
            found.update(member.symbol for member in typed.arguments)
    return frozenset(found)


def _built_class(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.expr | None:
    """The name a function with no return annotation calls to build what it returns: every
    `return` of its own body (not a nested function's) gives one call of the same name
    (`return Namespace(...)`), or a local name the body writes once, with such a call
    (`ns = Namespace(...)`, `return ns`). None for a generator, for a body that returns
    anything else on some path, and where the returns name two things. A name the body binds
    itself is no module name: a parameter, an import, a nested `def` or class, and a returned
    name that is a parameter too (the caller may hand in another object) give None. Whether
    the name is a class is the caller's check (`_gives_a_class`): a call of a function says
    nothing."""
    returns: list[ast.Return] = []
    stores: dict[str, list[ast.expr | None]] = {}
    arguments = node.args
    for parameter in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *filter(None, (arguments.vararg, arguments.kwarg)),
    ):
        stores.setdefault(parameter.arg, []).append(None)
    pending: list[ast.AST] = list(node.body)
    while pending:
        each = pending.pop()
        if isinstance(each, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            stores.setdefault(each.name, []).append(None)
            continue
        if isinstance(each, ast.Lambda):
            continue
        if isinstance(each, ast.Import | ast.ImportFrom):
            for alias in each.names:
                stores.setdefault((alias.asname or alias.name).split(".")[0], []).append(None)
        if isinstance(each, ast.MatchAs | ast.MatchStar) and each.name is not None:
            stores.setdefault(each.name, []).append(None)
        if isinstance(each, ast.Yield | ast.YieldFrom):
            return None
        if isinstance(each, ast.Return):
            returns.append(each)
        if isinstance(each, ast.Name) and isinstance(each.ctx, ast.Store):
            stores.setdefault(each.id, []).append(None)
        if (
            isinstance(each, ast.Assign)
            and len(each.targets) == 1
            and isinstance(each.targets[0], ast.Name)
        ):
            # Counted once here, with its value; the target is not visited again.
            stores.setdefault(each.targets[0].id, []).append(each.value)
            pending.append(each.value)
            continue
        pending.extend(ast.iter_child_nodes(each))
    built: dict[str, ast.expr] = {}
    for returned in returns:
        value = returned.value
        if isinstance(value, ast.Name):
            written = stores.get(value.id, [])
            value = written[0] if len(written) == 1 else None
        if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name | ast.Attribute):
            return None
        named: ast.expr = value.func
        while isinstance(named, ast.Attribute):
            named = named.value
        if not isinstance(named, ast.Name) or named.id in stores:
            return None
        built[ast.dump(value.func)] = value.func
    return next(iter(built.values())) if len(built) == 1 else None


def _callable(annotation: ast.expr, scope: TypeScope) -> CallableType | None:
    """A return written `Callable[[P, ...], R]` (or `Callable[..., R]`), as the callable
    it is; None for any other return. `R` is kept only where it is a class name or a type
    variable: anything else (an alias, a special form) says nothing of what the call
    gives."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value.strip(), mode="eval").body
        except SyntaxError:
            return None
    if not isinstance(annotation, ast.Subscript) or not is_name(annotation.value):
        return None
    targets = scope.lookup(annotation.value)
    if len(targets) != 1 or not is_callable_form(targets[0]):
        return None
    written = annotation.slice
    if not isinstance(written, ast.Tuple) or len(written.elts) != 2:
        return None
    parameters, result = written.elts
    returns = written_type(result, scope)
    if not names_a_type(returns.symbol) and not is_type_variable(result, scope):
        return None
    # `...`, a `ParamSpec` or `Concatenate[...]`: the parameters are not listed.
    listed = (
        tuple(written_type(parameter, scope) for parameter in parameters.elts)
        if isinstance(parameters, ast.List)
        else None
    )
    return CallableType(listed, returns)
