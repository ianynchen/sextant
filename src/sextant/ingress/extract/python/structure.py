"""The structure of one Python file as D00 facts (spec 2026-11-06 §3a, ruling R4).

- A module (file) is a NAMESPACE for its classes and a TYPE for its own members:
  `app/api/items#create_item(<dis>).` is a module-level function, `app/api/items#app.` a
  module-level name, `app/api/items/OrderService#` a class and
  `app/api/items/Outer$Inner#` a nested class. A package `__init__.py` is the module of
  its package path (`app/api#`).
- A module body is the module type's `<clinit>`; a class body is the class's `<clinit>`.
  `__init__` is `<init>`.
- A name assigned in a module or class body is a static field, written there by
  `field_write`. It is not a `constant`: a Python global can be rebound.
- A property's getter and setter are two members, `x` and `x=`. An `@overload` stub is
  type information with no body (`abstract`). Two real definitions of one name are two
  facts with one symbol, one row each.
- A decorator is written as the calls it is, never as an `annotation` fact:
  `@router.get("/x")` on `def f` is the call `router.get("/x")`, then the call of its
  result with `f` as a function reference (`lambda`) argument.

The calls, values, returns and field writes of every body are read by `calls.py`; the
control-flow fields are read by a later part of this scanner.
"""

import ast
import copy
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    CallArgument,
    Fact,
    FieldWriteFact,
    Parameter,
    ParameterKind,
    ParentsUnread,
    Signature,
    SymbolFact,
    TypeParameter,
    TypeRef,
)
from sextant.domain.symbols import PY_SIGNATURE, TYPE_OF_TYPE, method_descriptor, names_a_type
from sextant.ingress.extract.python.calls import (
    CLINIT,
    INIT,
    BodyReader,
    FileContext,
    ParameterValues,
    dict_construction,
    own_return_type,
)
from sextant.ingress.extract.python.class_objects import function_type
from sextant.ingress.extract.python.frames import ModuleType, Scope, known_type
from sextant.ingress.extract.python.imports import (
    Binding,
    ModuleIndex,
    ProjectNames,
    Target,
    bind_names,
    binds_as,
    calls_through,
    every_statement,
    holds_decorated_value,
    is_typing,
    live_arm,
    live_statements,
)
from sextant.ingress.extract.python.merging import arms
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.reachability import is_stub_body
from sextant.ingress.extract.python.typing_rules import (
    ANY,
    BUILTINS,
    SELF,
    UNANNOTATED,
    ClassShape,
    Hierarchy,
    TypeScope,
    class_shape,
    is_class_variable,
    is_not_required,
    type_parameter_name,
    type_ref,
    type_symbol,
    wire_projected,
    written_type,
)

_SETTER_SUFFIX = "="

# Two words of the general reason list (`application/resolve/values/terms.py` `REASONS`).
# An ingress module cannot import that layer, so they are spelled here; a test holds
# them to the list.
_NOT_READABLE = "not_readable"
_EXTERNAL = "external"

_ENUM_BASES = frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"})


@dataclass(frozen=True)
class FileFacts:
    """One file's facts, and what in it was not read: one line per class whose parents
    stop early, for the document's `partial_reason` (D00 §2)."""

    facts: list[Fact]
    not_read: list[str]
    # What the reading could not settle about the file as a whole, for the uncovered list.
    notes: list[str] = field(default_factory=list)


def file_facts(tree: ast.Module, context: FileContext, last_line: int) -> FileFacts:
    """Every structural fact of one parsed file, in source order.

    A module-level name's type is that of every value written to it in the file (design
    2026-11-06-reading-decorators §3b), and a value's type can rest on another name's
    (`module` is made by `cli.group()`). The first reading answers from the writes read
    so far, and is kept where every answer is the one all the writes give: a name
    written before it is read, the usual order. Else the file is read again from no
    types, each time with the types the reading before found, until a reading finds no
    new type for a name it asked about. A type is only ever added there (a write whose
    type is known stays known), so those readings end, at most one per name."""
    rebound = _rebound_names(tree, context.index, context.here)
    writer = _Writer(context, rebound, None)
    writer.module(tree, last_line)
    if writer.agrees(writer.module_types()):
        return FileFacts(writer.facts, writer.not_read)
    known: dict[str, ModuleType] = {}
    # Each reading that does not end adds a type to at least one name.
    limit = len(writer.written_names()) + 1
    for _ in range(limit):
        writer = _Writer(context, rebound, known)
        writer.module(tree, last_line)
        found = writer.module_types()
        if writer.agrees(found):
            return FileFacts(writer.facts, writer.not_read)
        known = found
    # A defect in the rule (it only ever adds a type): the file keeps a reading with no
    # module-level types at all, which claims nothing, and a note names it.
    writer = _Writer(context, rebound, {})
    writer.module(tree, last_line)
    note = (
        f"the types of its module-level names did not settle in {limit} readings, "
        "so none is written"
    )
    return FileFacts(writer.facts, writer.not_read, [note])


def class_shapes(
    body: list[ast.stmt], here: str, names: dict[str, Binding], types: TypeScope
) -> dict[str, ClassShape]:
    """The type parameters, written bases and members of each class the module body and
    its class bodies define, read before any body so a use above the class sees it. A name
    bound more than once (a class defined on two branches) is not one class: none. A
    library file's version tests are decided (`imports.live_statements`)."""
    found: dict[str, ClassShape] = {}
    seen: set[str] = set()
    pending: list[tuple[str | None, ast.ClassDef]] = [
        (None, node)
        for node in live_statements(body, types.index, here)
        if isinstance(node, ast.ClassDef)
    ]
    while pending:
        outer, node = pending.pop(0)
        path = f"{outer}.{node.name}" if outer else node.name
        symbol = type_symbol(Target(here, path))
        single = outer is not None or len(names.get(node.name, Binding(())).targets) == 1
        if symbol in seen or not single:
            found.pop(symbol, None)
            seen.add(symbol)
            continue
        seen.add(symbol)
        members = live_statements(node.body, types.index, here)
        found[symbol] = class_shape(node, types, members)
        pending += [(path, inner) for inner in members if isinstance(inner, ast.ClassDef)]
    return found


def _rebound_names(tree: ast.Module, index: ModuleIndex, here: str) -> set[str]:
    """The module-level names some statement binds to a value this scanner does not read
    as a write: a loop or `with` target, an import, `del`, `:=`, an `except ... as`, a
    `match` capture, `+=`, or a `global` in a function. Such a name's
    writes are not all known, so it has no class. A library file's version tests are
    decided: the arm its Python does not run binds nothing."""
    rebound: set[str] = set()
    for node in every_statement(tree.body, index, here):
        if isinstance(node, ast.Global):
            rebound.update(node.names)
    for node in _module_level(tree.body, index, here):
        if isinstance(node, ast.Import | ast.ImportFrom):
            rebound.update(
                (alias.asname or alias.name).partition(".")[0]
                for alias in node.names
                if alias.name != "*"
            )
        elif isinstance(node, ast.For | ast.AsyncFor):
            rebound.update(_names(node.target))
        elif isinstance(node, ast.With | ast.AsyncWith):
            for item in node.items:
                if item.optional_vars is not None:
                    rebound.update(_names(item.optional_vars))
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                rebound.update(_names(target))
        elif isinstance(node, ast.AugAssign | ast.NamedExpr):
            rebound.update(_names(node.target))
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            rebound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest is not None:
            rebound.add(node.rest)
    return rebound


def _module_level(body: list[ast.stmt], index: ModuleIndex, here: str) -> list[ast.AST]:
    """Every node of the module's own scope: its statements and expressions, not the
    bodies of the functions and classes it defines (a comprehension's `:=` binds here),
    nor the arm of a version test a library file's Python does not run."""
    found: list[ast.AST] = []
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        found.append(node)
        live = live_arm(node, index, here) if isinstance(node, ast.If) else None
        if isinstance(node, ast.If) and live is not None:
            pending.extend([node.test, *live])
            continue
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            # Its decorators and defaults run here; its body does not.
            pending.extend(getattr(node, "decorator_list", []))
            pending.extend(d for d in [*node.args.defaults, *node.args.kw_defaults] if d)
            continue
        if isinstance(node, ast.ClassDef):
            pending.extend([*node.decorator_list, *node.bases, *node.keywords])
            continue
        pending.extend(ast.iter_child_nodes(node))
    return found


class _Writer(BodyReader):
    def __init__(
        self,
        context: FileContext,
        rebound: set[str],
        module_types: dict[str, ModuleType] | None,
    ) -> None:
        self._context = context
        self.facts: list[Fact] = []
        self.not_read: list[str] = []
        self._methods = {}
        self._bodies = {}
        self._closures = {}
        self._lists = {}
        self._read_once = {}
        self._stars_written = False
        self._arms_written = set()
        self._rebound = rebound
        self._module_types = module_types
        self._module_writes = {}
        self.consulted = {}
        self._local_classes = {}
        self._hierarchy = Hierarchy(self._shape_or_none)
        self._narrowing = Narrowing(
            self._targets, self._is_self, lambda symbol: self._hierarchy.order(symbol)
        )
        # The statements of a class body's arm that never runs (`if TYPE_CHECKING:`), by id,
        # and the fields only such a statement declared, to the index of their fact.
        self._never_runs: set[int] = set()
        self._tests = {}
        self._compared = {}
        self._dead_fields: dict[str, int] = {}
        self._own_returns = {}
        self._own_fields = {}
        # The attributes a method declares (`self.client: HttpClient = ...`) whose field
        # symbol is written.
        self._method_fields: set[str] = set()

    def _full(self, descriptor: str) -> str:
        return self._context.prefix + descriptor

    # -- types -------------------------------------------------------------------------

    def module(self, tree: ast.Module, last_line: int) -> None:
        here = self._context.here
        owner = f"{here}#"
        names = bind_names(
            tree.body, here, is_package=self._context.is_package, index=self._context.index
        )
        types = TypeScope(names=names, here=here, index=self._context.index)
        self._local_classes = class_shapes(tree.body, here, names, types)
        self._own_returns, self._own_fields = declared_types(
            tree.body, here, types, is_package=self._context.is_package, index=self._context.index
        )
        libraries = self._context.index.libraries
        self._hierarchy = Hierarchy(
            self._shape_or_none,
            None if libraries is None else libraries.hierarchy,
            _ModuleClasses(self._local_classes, self._context.index.headers),
        )
        self._symbol(owner, ConstructKind.MODULE, None, 1, last_line)
        clinit = self._clinit(owner, 1, last_line)
        scope = Scope(owner, types, self._body(clinit))
        self._statements(tree.body, scope)
        self._positions(scope)

    def _generic_parameters(self, owner: str) -> list[TypeParameter]:
        """A class's type parameters where it declares them without PEP 695's list: its
        `Generic[...]` or `Protocol[...]` list, else the type variables of its written bases
        in order, by the typing specification (`class_shape`). Each by name: a variable
        declared by `TypeVar(...)` elsewhere has a bound this file does not read."""
        shape = self._local_classes.get(owner)
        return [] if shape is None else [TypeParameter(name=name) for name in shape.parameters]

    def _shape_or_none(self, symbol: str) -> ClassShape | None:
        found = self._local_classes.get(symbol)
        headers = self._context.index.headers
        if found is None and headers is not None:
            found = headers.shape_of(symbol)
        libraries = self._context.index.libraries
        if found is None and libraries is not None:
            found = libraries.shape_of(symbol)
        return found

    def _clinit(self, owner: str, start: int, end: int) -> str:
        descriptor = method_descriptor(owner, CLINIT, PY_SIGNATURE)
        self._symbol(
            descriptor,
            ConstructKind.METHOD,
            owner,
            start,
            end,
            modifiers={"abstract": False, "static": True, "varargs": False},
        )
        return self._full(descriptor)

    def _class(self, node: ast.ClassDef, scope: Scope) -> None:
        """A class. One defined inside a function is named after the function that holds
        it (`outer$Local`), as kotlinc names a local class."""
        base = scope.class_path
        if scope.frame is not None:
            base = f"{base}.{scope.frame.prefix}" if base else scope.frame.prefix
        path = f"{base}.{node.name}" if base else node.name
        owner = type_symbol(Target(self._context.here, path))
        generic = scope.types.with_type_parameters(node.type_params)
        unread = len(self.not_read)
        written, parents_unread, line = _parents(node, generic)
        if line is not None:
            self.not_read.append(line)
        kind = _class_kind(node, scope.types)
        # Each written parent with its type arguments, where it has any (`RepositoryBase
        # [Product]`), as the JVM's generic supertype and interfaces (D00 §5a): what a class
        # of another file's type parameters are, read through this one.
        # Each parent is paired with the base that names it: `object`, `Generic[...]` and
        # `Protocol[...]` are written in the class statement but are no parent.
        subscripted = [
            typed
            for written_base in node.bases
            if isinstance(written_base, ast.Subscript)
            and (typed := type_ref(written_base, generic)) is not None
            and typed.arguments
        ]
        generic_bases: list[TypeRef | None] = [
            next((typed for typed in subscripted if typed.symbol == parent), None)
            for parent in written
        ]
        callees = self._decorators(node, scope)
        # The bases and the class keywords are read where the class is defined.
        for written_base in node.bases:
            self._type_form(written_base, scope)
        keywords: list[CallArgument] = []
        for keyword in node.keywords:
            value = self._value(keyword.value, scope)
            if keyword.arg != "metaclass":
                keywords.append(value.model_copy(update={"keyword": keyword.arg or "**"}))
        self.facts.append(
            SymbolFact(
                document_id=self._context.document_id,
                symbol=self._full(owner),
                construct_kind=kind,
                enclosing=self._full(scope.owner),
                line_start=node.lineno,
                line_end=node.end_lineno or node.lineno,
                superclass=self._full(written[0]) if written else None,
                interfaces=[self._full(parent) for parent in written[1:]],
                parents_unread=parents_unread,
                type_parameters=_type_parameters(node.type_params, generic)
                or self._generic_parameters(owner),
                supertype=wire_projected(generic_bases[0], generic)
                if generic_bases and generic_bases[0] is not None
                else None,
                generic_interfaces=[
                    wire_projected(base, generic) for base in generic_bases[1:] if base is not None
                ],
                # What the metaclass is handed beside the namespace (task 9c review C1).
                keywords=keywords or None,
            )
        )
        class_names = bind_names(
            node.body,
            self._context.here,
            is_package=self._context.is_package,
            index=self._context.index,
            owner=path,
        )
        types = replace(generic, class_names=class_names, self_type=owner)
        clinit = self._clinit(owner, node.lineno, node.end_lineno or node.lineno)
        body = Scope(
            owner,
            types,
            self._body(clinit),
            path,
            protocol=kind == ConstructKind.PROTOCOL,
            # `class C(TypedDict, total=False)`: the keys it declares may be left out.
            total=not any(
                keyword.arg == "total"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is False
                for keyword in node.keywords
            ),
            # `super()` starts at the first written parent; with none written it is
            # `object`, and where the parents were not read it is not known.
            super_owner=written[0]
            if written
            else (None if len(self.not_read) > unread else type_symbol(Target(BUILTINS, "object"))),
        )
        self._statements(node.body, body)
        self._positions(body)
        applied = self._apply(callees, CallArgument(kind="class", symbol=owner), scope)
        self._bind_nested(node.name, applied, scope)
        if scope.frame is None and scope.class_path is None:
            self._module_write(node.name, applied, scope)

    # -- module and class names ----------------------------------------------------------

    def _assignment(self, node: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        held = node.value
        if scope.class_path is not None and scope.frame is None:
            # A class body's dict display with text keys is the `dict(key=...)` it builds
            # (task 9c): written so, a reader of a class's configuration reads it as a call.
            held = dict_construction(held)
        value = None if held is None else self._value(held, scope)
        written = None
        instance = False
        annotated = None
        optional_key = False
        if isinstance(node, ast.AnnAssign):
            written = written_type(node.annotation, scope.types)
            instance = not is_class_variable(node.annotation, scope.types)
            if scope.class_path is not None and scope.frame is None and instance:
                # A class body evaluates a field's annotation after its value (PEP 526), so
                # an `Annotated[T, Field(...)]`'s calls are the class body's; the field keeps
                # the annotation's value where it is not a plain type, as a parameter does.
                annotated = self._annotation_value(node.annotation, scope)
                optional_key = is_not_required(node.annotation, scope.types, total=scope.total)
        for target in targets:
            if value is not None and isinstance(target, ast.Attribute | ast.Subscript):
                self._store(target, value, scope)
                continue
            named = target if isinstance(target, ast.Name) else None
            if value is not None:
                # An element or an attribute inside an unpacking takes a part of the value
                # this scanner does not split, stored as a target of its own is (OI-515).
                for part in _parts_stored(target):
                    self._store(part, CallArgument(kind="unresolved"), scope)
            for name in _names(target):
                descriptor = f"{scope.owner}{name}."
                dead = id(node) in self._never_runs
                if descriptor in self._dead_fields and not dead:
                    # Declared again where the code runs: a field after all.
                    at = self._dead_fields.pop(descriptor)
                    declared = self.facts[at]
                    assert isinstance(declared, SymbolFact)
                    kept = dict(declared.modifiers or {})
                    kept.pop("never_runs", None)
                    self.facts[at] = declared.model_copy(update={"modifiers": kept})
                if descriptor not in scope.fields:
                    scope.fields.add(descriptor)
                    if dead:
                        self._dead_fields[descriptor] = len(self.facts)
                    self._symbol(
                        descriptor,
                        ConstructKind.FIELD,
                        scope.owner,
                        node.lineno,
                        node.end_lineno or node.lineno,
                        signature=Signature(
                            returns=wire_projected(written, scope.types),
                            annotation_value=annotated,
                        )
                        if written is not None
                        else None,
                        # A module-level name belongs to the module. In a class body an
                        # annotated name not written `ClassVar` declares an instance
                        # variable, whatever its value (PEP 526); a name assigned with no
                        # annotation, or a `ClassVar`, belongs to the class.
                        modifiers={"static": scope.class_path is None or not instance}
                        # A `TypedDict` key the typing specification lets be left out.
                        | ({"not_required": True} if optional_key else {})
                        # Declared only where the class body never runs (`if TYPE_CHECKING:`).
                        | ({"never_runs": True} if dead else {}),
                    )
                if value is None:
                    continue
                if scope.class_path is None:
                    self._module_write(
                        name, value if named is not None else CallArgument(kind="unresolved"), scope
                    )
                for arm, guards in arms(
                    value if named is not None else CallArgument(kind="unresolved"), scope.guards
                ):
                    self.facts.append(
                        FieldWriteFact(
                            document_id=self._context.document_id,
                            field=descriptor,
                            # One name takes the value; a name inside an unpacking takes a
                            # part of it this scanner does not split.
                            value=self._in_order(descriptor, arm, scope),
                            written_by=scope.body.caller,
                            guards=list(guards) or None,
                            replaceable=self._replaceable(descriptor),
                        )
                    )

    def _method_field(self, node: ast.AnnAssign, scope: Scope) -> None:
        """`self.client: HttpClient = ...` in a method: the field symbol a class-body
        `client: HttpClient` writes (PEP 526 puts both on one footing), once, where the class
        body declares no such name and the class's declarations agree (`declared_types`)."""
        frame = scope.frame
        target = node.target
        if (
            frame is None
            or frame.class_receiver
            or not isinstance(target, ast.Attribute)
            or not isinstance(target.value, ast.Name)
            or target.value.id != frame.self_name
        ):
            return
        written = written_type(node.annotation, scope.types)
        name = target.attr
        descriptor = f"{scope.owner}{name}."
        shape = self._local_classes.get(scope.owner)
        if (
            written is None
            or descriptor in self._method_fields
            or self._own_fields.get(descriptor) is None
            or (shape is not None and name in shape.members)
        ):
            return
        self._method_fields.add(descriptor)
        self._symbol(
            descriptor,
            ConstructKind.FIELD,
            # Declared in the method, not in the type's body (ruling R27): no wire field.
            scope.body.caller.removeprefix(self._context.prefix),
            node.lineno,
            node.end_lineno or node.lineno,
            signature=Signature(returns=wire_projected(written, scope.types)),
            modifiers={"static": False},
        )

    # -- functions -----------------------------------------------------------------------

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> None:
        nested = scope.frame is not None
        in_class = scope.class_path is not None and not nested
        decorators = [
            binds_as(target, self._context.index)
            for decorator in node.decorator_list
            for target in scope.types.lookup(decorator)
        ]
        is_static = any(t == Target(BUILTINS, "staticmethod") for t in decorators)
        # A classmethod is bound to the class, not to an instance (D00 §5a `static`): `cls`
        # is taken by the receiver as `self` is, and a call through the class fills no `cls`.
        is_class_method = any(t == Target(BUILTINS, "classmethod") for t in decorators)
        stub = any(is_typing(t, "overload") for t in decorators)
        abstract = stub or any(t == Target("abc", "abstractmethod") for t in decorators)
        name = node.name
        kind = ConstructKind.METHOD
        if nested:
            name = self._nested_name(node, scope)
        elif in_class and name == "__init__":
            name, kind = INIT, ConstructKind.CONSTRUCTOR
        elif in_class and _is_setter(node):
            name = name + _SETTER_SUFFIX
        descriptor = method_descriptor(scope.owner, name, PY_SIGNATURE)
        callees = self._decorators(node, scope)
        # The defaults, then the annotations that are not a plain type, are read where the
        # function is defined, before it is decorated.
        values = self._parameter_values(node.args, scope)
        if nested:
            self._method_known(descriptor, scope.owner, name)
        made_function = self._closure(node, descriptor, scope)
        generic = scope.types.with_type_parameters(node.type_params)
        written = None if node.returns is None else own_return_type(node.returns, generic)
        applied = self._apply(callees, made_function, scope, function_type(written))
        self._bind_nested(node.name, applied, scope)
        if not nested and holds_decorated_value(node, scope.types.lookup, self._context.index):
            # `f = dec(f)` (design 2026-11-06-reading-decorators §3e): the name is a field of
            # the module or the class, written from the outermost decorator's result.
            self._decorated_name(node, applied, scope)
        if not nested and not in_class:
            self._module_write(node.name, applied, scope)
        receiver_taken = in_class and not is_static
        self._symbol(
            descriptor,
            kind,
            scope.owner,
            node.lineno,
            node.end_lineno or node.lineno,
            signature=_wire_signature(
                self._signature(node, generic, skip_first=receiver_taken, values=values), generic
            ),
            type_parameters=_type_parameters(node.type_params, generic),
            modifiers={
                "abstract": abstract,
                "static": not receiver_taken or is_class_method,
                "varargs": node.args.vararg is not None,
                # An `async def` (U9): its call gives a coroutine whose awaited value is the
                # written return.
                **({"async": True} if isinstance(node, ast.AsyncFunctionDef) else {}),
            },
        )
        # A method's body reads the module's names, not its class body's.
        self._read_function(
            node,
            descriptor,
            scope,
            name=name,
            receiver_taken=receiver_taken,
            class_receiver=is_class_method,
            has_body=not stub and not ((abstract or scope.protocol) and is_stub_body(node.body)),
            types=replace(generic, class_names={}),
        )

    def _decorated_name(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, applied: CallArgument, scope: Scope
    ) -> None:
        descriptor = f"{scope.owner}{node.name}."
        if descriptor not in scope.fields:
            scope.fields.add(descriptor)
            # The type the decorators' written signatures give what the name holds
            # (`functools/_lru_cache_wrapper[Session]`, U4): another file's call of the name
            # reads its `__call__`.
            held = known_type(applied, scope)
            self._symbol(
                descriptor,
                ConstructKind.FIELD,
                scope.owner,
                node.lineno,
                node.end_lineno or node.lineno,
                signature=None
                if held is None
                else Signature(returns=wire_projected(held, scope.types)),
                modifiers={"static": True},
            )
        self.facts.append(
            FieldWriteFact(
                document_id=self._context.document_id,
                field=descriptor,
                value=applied,
                written_by=scope.body.caller,
                guards=list(scope.guards) or None,
                replaceable=self._replaceable(descriptor),
            )
        )

    def _signature(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        types: TypeScope,
        *,
        skip_first: bool,
        values: ParameterValues | None = None,
    ) -> Signature:
        written = node.args
        # Each parameter with how a call fills it (D00 §5a `kind`), in the order Python lists
        # them: `self` (or `cls`) taken by the receiver is not one.
        ordered: list[tuple[ast.arg, ParameterKind]] = [
            *((a, "positional_only") for a in written.posonlyargs),
            *((a, "positional") for a in written.args),
        ]
        if skip_first and ordered:
            ordered = ordered[1:]
        ordered += [(a, "var_positional") for a in (written.vararg,) if a is not None]
        ordered += [(a, "keyword_only") for a in written.kwonlyargs]
        ordered += [(a, "var_keyword") for a in (written.kwarg,) if a is not None]
        parameters = []
        defaults = {} if values is None else values.defaults
        annotated = {} if values is None else values.annotated
        for argument, kind in ordered:
            found = (
                UNANNOTATED
                if argument.annotation is None
                else written_type(argument.annotation, types)
            )
            # A type variable erases to `Any`, as a JVM one erases to its bound. A type the
            # file does not name keeps its written text: it is not `Any`.
            unnamed = (
                argument.annotation is not None and type_ref(argument.annotation, types) is None
            )
            # A class object erases to the class it holds, as it did before the fact kept `type[X]`.
            erased = (
                found.arguments[0].symbol
                if found.symbol == TYPE_OF_TYPE and len(found.arguments) == 1
                else found.symbol
            )
            parameters.append(
                Parameter(
                    name=argument.arg,
                    type=found,
                    erased_symbol=erased if names_a_type(erased) or unnamed else ANY,
                    kind=kind,
                    declares_default=argument.arg in defaults,
                    default=defaults.get(argument.arg),
                    annotation_value=annotated.get(argument.arg),
                )
            )
        returned = (
            node.returns if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else None
        )
        # `Self` in a method's return is kept as written (D00 §5a): it is the class the call
        # was made through, which the resolver reads per path, never the defining class.
        read_as = replace(types, self_type=SELF) if types.self_type is not None else types
        returns = written_type(returned, read_as) if returned is not None else None
        return Signature(parameters=parameters, returns=returns)

    def _symbol(
        self,
        descriptor: str,
        kind: ConstructKind,
        enclosing: str | None,
        start: int,
        end: int,
        *,
        signature: Signature | None = None,
        modifiers: dict[str, bool] | None = None,
        type_parameters: list[TypeParameter] | None = None,
    ) -> None:
        self.facts.append(
            SymbolFact(
                document_id=self._context.document_id,
                symbol=self._full(descriptor),
                construct_kind=kind,
                enclosing=None if enclosing is None else self._full(enclosing),
                signature=signature,
                line_start=start,
                line_end=end,
                modifiers=modifiers or {},
                type_parameters=type_parameters or [],
            )
        )


def header_types(
    tree: ast.Module, module: str, types: TypeScope, is_package: bool
) -> tuple[
    dict[str, ClassShape],
    dict[str, TypeRef],
    dict[str, TypeRef],
    dict[str, TypeRef],
    dict[str, tuple[Target, ...]],
]:
    """What another file's header says (`project.ProjectHeaders`): its class shapes, the
    returns its `def`s declare, the attributes its class bodies declare, the type each
    module-level type alias is and the function each module-level name is written from
    (`factory_calls`), read as this file's own are. An alias bound two ways, or whose
    type the file does not name, has none."""
    classes = class_shapes(tree.body, module, types.names, types)
    returns, fields = declared_types(
        tree.body, module, types, is_package=is_package, index=types.index
    )
    factories = factory_calls(tree, types)
    aliases: dict[str, TypeRef] = {}
    for name, binding in types.names.items():
        if len(binding.targets) != 1:
            continue
        (target,) = binding.targets
        if target.kind != "type_alias" or target.module != module or target.member != name:
            continue
        # By its name, so an alias that names itself is read through once (`typing_rules`).
        typed = type_ref(ast.Name(id=name), types) if target.alias_of is not None else None
        if typed is not None:
            aliases[name] = typed
    return classes, returns, fields, aliases, factories


def single_classes(
    tree: ast.Module, here: str, index: ModuleIndex
) -> tuple[dict[str, list[ast.ClassDef]], frozenset[str]]:
    """Each class the file's facts name by its statement alone (ruling R20), by its path
    (`Outer.Inner`), with the class statements from the outermost to it: one at module or
    class-body level, through `if`, `try`, `with`, loops and `match` as `file_facts` reads
    them, whose name no other class statement of the file holds. A class defined twice, or
    beside one of its name inside a function, is not here: which statement the facts keep
    is the whole file's question. Beside them, the name of every class statement: a name
    none holds is no class of the file's facts. An arm of a version test the read does not
    run (`imports.live_arm`) holds no class statement."""
    counts: dict[str, int] = {}
    for every in every_statement(tree.body, index, here):
        if isinstance(every, ast.ClassDef):
            counts[every.name] = counts.get(every.name, 0) + 1
    found: dict[str, list[ast.ClassDef]] = {}
    pending: list[tuple[list[ast.ClassDef], list[ast.stmt]]] = [([], tree.body)]
    while pending:
        outer, body = pending.pop()
        for statement in _scope_statements(body, index, here):
            if isinstance(statement, ast.ClassDef):
                chain = [*outer, statement]
                if counts[statement.name] == 1:
                    found[".".join(part.name for part in chain)] = chain
                pending.append((chain, statement.body))
    return found, frozenset(counts)


def _scope_statements(body: list[ast.stmt], index: ModuleIndex, here: str) -> Iterator[ast.stmt]:
    """Every statement of one scope that the read runs: `body`'s, and those of the blocks
    its compound statements hold (one arm of a decided version test), not a function's or a
    class's own body."""
    for node in body:
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        live = live_arm(node, index, here) if isinstance(node, ast.If) else None
        if live is not None:
            yield from _scope_statements(live, index, here)
            continue
        for _, value in ast.iter_fields(node):
            if not isinstance(value, list):
                continue
            for item in value:
                if isinstance(item, ast.stmt):
                    yield from _scope_statements([item], index, here)
                elif isinstance(item, ast.ExceptHandler | ast.match_case):
                    yield from _scope_statements(item.body, index, here)


def class_header(
    chain: list[ast.ClassDef], here: str, types: TypeScope, *, is_package: bool
) -> tuple[ConstructKind, list[str], ParentsUnread | None]:
    """What a type header says of the last class of `chain` (`single_classes`): its
    construct kind, its written parents and whether they stop early, read against the
    names `file_facts` reads its bases against (`types`, the module's, then each outer
    class body's), so the two agree."""
    path: str | None = None
    for outer in chain[:-1]:
        path = f"{path}.{outer.name}" if path else outer.name
        generic = types.with_type_parameters(outer.type_params)
        class_names = bind_names(
            outer.body, here, is_package=is_package, index=types.index, owner=path
        )
        types = replace(generic, class_names=class_names, self_type=type_symbol(Target(here, path)))
    node = chain[-1]
    written, parents_unread, _ = _parents(node, types.with_type_parameters(node.type_params))
    return _class_kind(node, types), written, parents_unread


def header_body_tree(
    tree: ast.Module,
    paths: list[str],
    index: ModuleIndex,
    here: str,
    whole: frozenset[str] = frozenset(),
) -> tuple[ast.Module, frozenset[str]]:
    """The library module `tree` as a type header reads its classes at `paths` (task 9c
    review C2): with `file_facts`, the reader of a module's own classes, over a copy that
    keeps what binds a name (imports, every class and function statement, each function's
    body left out and a module-level function's decorators and defaults with it), the
    classes' bodies, and of the module's other statements only the assignments to the names
    those classes use, followed through the names those assignments use in turn. Also those
    module-level names. A version test's arm the read does not run is left out, as
    `file_facts` leaves it. The top-level classes named in `whole` (a module class's lookup
    order holds them), and the classes nested in them it names (`Outer.Inner`), keep their
    functions' bodies, and the names those bodies use count as used. Nothing of `tree` itself
    is changed."""
    tops = {path.partition(".")[0] for path in paths}
    used: set[str] = set()
    for node in _scope_statements(tree.body, index, here):
        if isinstance(node, ast.ClassDef) and node.name in tops:
            used |= _class_names_used(node, node.name, whole)
    assignments = [
        node
        for node in _scope_statements(tree.body, index, here)
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.TypeAlias)
    ]
    while True:
        grown = set(used)
        for node in assignments:
            if _assigned(node) & used:
                grown |= _names_used(node)
        if grown == used:
            break
        used = grown
    body = _kept_statements(tree.body, used, index, here, tops, whole)
    return ast.Module(body=body or [ast.Pass()], type_ignores=[]), frozenset(used)


def _class_names_used(node: ast.ClassDef, path: str, whole: frozenset[str]) -> set[str]:
    """Every name the class `node` at `path` reads: its functions' bodies too where `whole`
    names it, and so for a class nested in it that `whole` names (OI-545)."""
    if path in whole:
        return {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}
    if not any(one.startswith(path + ".") for one in whole):
        return _names_used(node)
    found: set[str] = set()
    for part in (*node.bases, *node.keywords, *node.decorator_list):
        found |= _names_used(part)
    for item in node.body:
        found |= (
            _class_names_used(item, f"{path}.{item.name}", whole)
            if isinstance(item, ast.ClassDef)
            else _names_used(item)
        )
    return found


def _class_kept(node: ast.ClassDef, path: str, whole: frozenset[str]) -> ast.ClassDef:
    """The class `node` at `path` as a header reads it: whole where `whole` names it, its
    functions' bodies left out otherwise, except a class nested in it that `whole` names, kept
    by this same rule (OI-545)."""
    if path in whole:
        return node
    if not any(one.startswith(path + ".") for one in whole):
        return _without_function_bodies(node)
    copied = copy.copy(node)
    copied.body = [
        _class_kept(item, f"{path}.{item.name}", whole)
        if isinstance(item, ast.ClassDef)
        else _without_function_bodies(item)
        for item in node.body
    ]
    return copied


def _names_used(node: ast.AST) -> set[str]:
    """Every name `node` reads, a function's own body left out."""
    found: set[str] = set()
    pending: list[ast.AST] = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, ast.Name):
            found.add(current.id)
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
            pending.extend([*current.decorator_list, current.args])
            if current.returns is not None:
                pending.append(current.returns)
            continue
        pending.extend(ast.iter_child_nodes(current))
    return found


def _assigned(node: ast.Assign | ast.AnnAssign | ast.TypeAlias) -> set[str]:
    targets = (
        node.targets
        if isinstance(node, ast.Assign)
        else [node.name if isinstance(node, ast.TypeAlias) else node.target]
    )
    return {name for target in targets for name in _names(target)}


def _kept_statements(
    body: list[ast.stmt],
    used: set[str],
    index: ModuleIndex,
    here: str,
    tops: set[str],
    whole: frozenset[str],
) -> list[ast.stmt]:
    kept: list[ast.stmt] = []
    for node in body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            kept.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in tops:
            kept.append(_class_kept(node, node.name, whole))
        elif isinstance(node, ast.ClassDef):
            # Another class binds its name and nothing a header class's body reads.
            kept.append(
                ast.copy_location(
                    ast.ClassDef(
                        name=node.name,
                        bases=[],
                        keywords=[],
                        body=[ast.Pass()],
                        decorator_list=[],
                        type_params=[],
                    ),
                    node,
                )
            )
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            stub = _without_function_bodies(node)
            stub.decorator_list = []
            stub.args = copy.copy(node.args)
            stub.args.defaults = []
            stub.args.kw_defaults = [None] * len(node.args.kwonlyargs)
            kept.append(stub)
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.TypeAlias):
            if _assigned(node) & used:
                kept.append(node)
        elif isinstance(node, ast.If):
            live = live_arm(node, index, here)
            if live is not None:
                kept.extend(_kept_statements(live, used, index, here, tops, whole))
                continue
            inner = _kept_statements(node.body, used, index, here, tops, whole)
            other = _kept_statements(node.orelse, used, index, here, tops, whole)
            if inner or other:
                kept.append(
                    ast.copy_location(
                        ast.If(test=node.test, body=inner or [ast.Pass()], orelse=other), node
                    )
                )
        elif isinstance(node, ast.Try | ast.TryStar):
            inner = _kept_statements(node.body, used, index, here, tops, whole)
            handlers = [
                ast.copy_location(
                    ast.ExceptHandler(
                        type=handler.type,
                        name=handler.name,
                        body=_kept_statements(handler.body, used, index, here, tops, whole)
                        or [ast.Pass()],
                    ),
                    handler,
                )
                for handler in node.handlers
            ]
            if inner or any(not isinstance(h.body[0], ast.Pass) for h in handlers):
                kept.append(
                    ast.copy_location(
                        type(node)(
                            body=inner or [ast.Pass()],
                            handlers=handlers,
                            orelse=_kept_statements(node.orelse, used, index, here, tops, whole),
                            finalbody=_kept_statements(
                                node.finalbody, used, index, here, tops, whole
                            ),
                        ),
                        node,
                    )
                )
    return kept


def _without_function_bodies[N: ast.stmt](node: N) -> N:
    """A shallow copy of `node` with every function's body, at any depth, written `...`. The
    statements it keeps are `node`'s own, unchanged."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        stub = copy.copy(node)
        stub.body = [ast.copy_location(ast.Expr(value=ast.Constant(value=...)), node)]
        return stub
    copied = None
    for name, value in ast.iter_fields(node):
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            copied = copied or copy.copy(node)
            setattr(copied, name, [_without_function_bodies(item) for item in value])
        elif (
            isinstance(value, list)
            and value
            and isinstance(value[0], ast.ExceptHandler | ast.match_case)
        ):
            copied = copied or copy.copy(node)
            parts = []
            for part in value:
                held = copy.copy(part)
                held.body = [_without_function_bodies(item) for item in part.body]
                parts.append(held)
            setattr(copied, name, parts)
    return copied or node


def factory_calls(tree: ast.Module, types: TypeScope) -> dict[str, tuple[Target, ...]]:
    """The function each module-level name is written from, where every write to it in the
    file is a call of a named function or class (`APIRouter = get_api_router_class(APIRoute)`,
    `settings = Settings()`), by name: the callee's target, as the file binds it. What the
    call returns is read by `project.ProjectHeaders.class_object` and `variable_class`, which
    may read another file's header (rulings R17, R23). A name some statement binds in a way not read as a write (`_rebound_names`), that
    the file also binds as a function, a class or an import, or that a write gives any other
    value, has none: the resolver follows its writes."""
    rebound = _rebound_names(tree, types.index, types.here)
    through = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and calls_through(node, types.lookup)
    }
    written: dict[str, list[Target | None]] = {}
    for node in _module_level(tree.body, types.index, types.here):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        called = _called_function(value, types, through)
        for target in targets:
            for name in _names(target):
                written.setdefault(name, []).append(
                    called if isinstance(target, ast.Name) else None
                )
    found: dict[str, tuple[Target, ...]] = {}
    for name, writes in written.items():
        binding = types.names.get(name)
        if (
            name in rebound
            or binding is None
            or any(target.kind != "variable" for target in binding.targets)
            or any(write is None for write in writes)
        ):
            continue
        found[name] = tuple(dict.fromkeys(write for write in writes if write is not None))
    return found


def _called_function(value: ast.expr, types: TypeScope, through: set[str]) -> Target | None:
    """The one function or class a call written `f(...)` names, as the file binds `f`, a
    `def` of `through` (decorated by a call-through wrapper) included; None for any other
    value."""
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and isinstance(value.func.value, ast.Name)
    ):
        # `routers.DefaultRouter()`: a member of a module the file binds by that name.
        held = types.names.get(value.func.value.id)
        if held is None or len(held.targets) != 1 or held.targets[0].member is not None:
            return None
        return Target(held.targets[0].module, value.func.attr)
    if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name):
        return None
    binding = types.names.get(value.func.id)
    if binding is None or len(binding.targets) != 1:
        return None
    (target,) = binding.targets
    if (
        target.kind not in (None, "function", "class")
        and not (target.kind == "variable" and target.member in through)
        or target.member is None
        or "." in target.member
    ):
        return None
    return target


def declared_types(
    body: list[ast.stmt], here: str, types: TypeScope, *, is_package: bool, index: ModuleIndex
) -> tuple[dict[str, TypeRef], dict[str, TypeRef]]:
    """The return type each module-level function and each method of a class of this
    file declares, read where its annotation is read (`_function`), by bare descriptor:
    what a call of it declares it gives (`calls.own_return_type`). A name defined twice
    keeps one only where every definition declares the same; a decorated one has none.
    Beside them, the type each class body declares for an attribute (`client:
    HttpClient`, PEP 526), by field symbol, read the same way. In a library file, a
    statement of the live arm of a version test is read as one of the body it is in, and
    the other arm is not read (`imports.live_statements`)."""
    found: dict[str, TypeRef | None] = {}
    fields: dict[str, TypeRef | None] = {}
    pending: list[tuple[str | None, list[ast.stmt], TypeScope]] = [(None, body, types)]
    while pending:
        path, statements, scope = pending.pop(0)
        owner = type_symbol(Target(here, path))
        for node in live_statements(statements, index, here):
            if isinstance(node, ast.ClassDef):
                inner = f"{path}.{node.name}" if path else node.name
                generic = scope.with_type_parameters(node.type_params)
                class_names = bind_names(
                    node.body,
                    here,
                    is_package=is_package,
                    index=index,
                    owner=inner,
                )
                nested = replace(
                    generic,
                    class_names=class_names,
                    self_type=type_symbol(Target(here, inner)),
                )
                pending.append((inner, node.body, nested))
                continue
            if (
                path is not None
                and isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
            ):
                field = f"{owner}{node.target.id}."
                typed = own_return_type(node.annotation, scope)
                fields[field] = None if field in fields and fields[field] != typed else typed
                continue
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            receiver = _receiver_name(node, scope) if path is not None else None
            for statement in ast.walk(node) if receiver is not None else ():
                # `self.client: HttpClient = ...` in a method declares the attribute as a
                # class-body `client: HttpClient` does (PEP 526), under the same rule.
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Attribute)
                    and isinstance(statement.target.value, ast.Name)
                    and statement.target.value.id == receiver
                ):
                    field = f"{owner}{statement.target.attr}."
                    typed = own_return_type(
                        statement.annotation, scope.with_type_parameters(node.type_params)
                    )
                    fields[field] = None if field in fields and fields[field] != typed else typed
            # A decorated name holds what its decorators made (`f = dec(f)`), whose call
            # the function's own declaration does not describe.
            # A module-level call-through wrapper gives what the `def` declares (OI-444).
            decorated = holds_decorated_value(node, scope.lookup, index) and not (
                path is None and calls_through(node, scope.lookup)
            )
            name = node.name
            if path is not None and name == "__init__":
                name = INIT
            elif path is not None and _is_setter(node):
                name = name + _SETTER_SUFFIX
            descriptor = method_descriptor(owner, name, PY_SIGNATURE)
            written = (
                None
                if node.returns is None or decorated
                else own_return_type(
                    node.returns,
                    replace(
                        scope, self_type=SELF if scope.self_type else None
                    ).with_type_parameters(node.type_params),
                )
            )
            if descriptor in found and found[descriptor] != written:
                written = None
            found[descriptor] = written
    return (
        {key: value for key, value in found.items() if value is not None},
        {key: value for key, value in fields.items() if value is not None},
    )


def _receiver_name(node: ast.FunctionDef | ast.AsyncFunctionDef, scope: TypeScope) -> str | None:
    """The name a method's instance receiver takes: its first parameter, None for a
    `staticmethod` or a `classmethod` (whose first parameter is the class)."""
    written = [*node.args.posonlyargs, *node.args.args]
    bound = {
        target
        for decorator in node.decorator_list
        for target in scope.lookup(decorator)
        if target in (Target(BUILTINS, "staticmethod"), Target(BUILTINS, "classmethod"))
    }
    return written[0].arg if written and not bound else None


class _ModuleClasses:
    """The classes of the module, which a file's lookup orders are worked out for itself:
    this file's, and another file's by its header. Every other class is a library's."""

    def __init__(self, local: dict[str, ClassShape], headers: ProjectNames | None) -> None:
        self._local = local
        self._headers = headers

    def __contains__(self, symbol: object) -> bool:
        return isinstance(symbol, str) and (
            symbol in self._local
            or (self._headers is not None and self._headers.shape_of(symbol) is not None)
        )


def _type_parameters(written: list[ast.type_param], scope: TypeScope) -> list[TypeParameter]:
    """PEP 695 type parameters as the JVM's `type_parameters` (D00 §5a): the name, and
    the written bound where there is one. A constraint list is not a bound."""
    found = []
    for parameter in written:
        bound = getattr(parameter, "bound", None)
        bounds = (
            [wire_projected(written_type(bound, scope), scope)]
            if bound is not None and not isinstance(bound, ast.Tuple)
            else []
        )
        found.append(TypeParameter(name=type_parameter_name(parameter), bounds=bounds))
    return found


def _wire_signature(signature: Signature, types: TypeScope) -> Signature:
    """A signature as it is written to the facts: every type with its wire type (D00 §5b),
    read in the scope the signature was read in."""
    return signature.model_copy(
        update={
            "parameters": [
                p.model_copy(update={"type": wire_projected(p.type, types)})
                for p in signature.parameters
            ],
            "returns": None
            if signature.returns is None
            else wire_projected(signature.returns, types),
        }
    )


def _parents(
    node: ast.ClassDef, types: TypeScope
) -> tuple[list[str], ParentsUnread | None, str | None]:
    """The written parents' symbols, in written order, up to the first one this file
    cannot name as a class: a value (`Base = declarative_base()`), a call, or a name
    it does not bind. Nothing after that one is written, so no later parent moves
    into its place. The class then carries `parents_unread` (`not_readable` for a
    value, a call or two different bindings; `external` for a name no statement of
    the file binds, as a star import leaves it), and the document says the class's
    parents were not all read: the third value is its line. `object` is the root every
    class has, and is not written, as the JVM's root is not (D00 §5 `superclass`).
    `Generic[...]` and `Protocol[...]` add no methods (the typing rule `class_shape` reads them
    for type parameters alone) and are not written either."""
    written: list[str] = []
    for position, base in enumerate(node.bases, 1):
        targets = types.lookup(_unsubscripted(base))
        if len(targets) == 1 and any(
            is_typing(targets[0], form) for form in ("Generic", "Protocol")
        ):
            # In `typing` itself the two are written as values (`Protocol: _SpecialForm`); they
            # are no parent wherever they are named (U1: typeshed's `Iterator` has a header).
            continue
        if len(targets) != 1 or targets[0].kind in ("variable", "function", "new_class"):
            text = ast.unparse(base)
            if not targets and isinstance(_unsubscripted(base), ast.Name | ast.Attribute):
                reason = _EXTERNAL
                detail = f"base {position} '{text}' is a name this file does not bind"
            elif len(targets) > 1:
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is bound two ways, so it names no one class"
            elif isinstance(_unsubscripted(base), ast.Call):
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is a call result, not a class name"
            else:
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is a value, not a class name"
            line = (
                f"{node.name}: base {position} '{text}' is not a class name "
                "this file can read; parents from here on are not read"
            )
            return (
                written,
                ParentsUnread(reason=reason, detail=f"{detail}; parents from here on are not read"),
                line,
            )
        if targets[0] != Target(BUILTINS, "object") and not any(
            is_typing(targets[0], form) for form in ("Generic", "Protocol")
        ):
            written.append(type_symbol(targets[0]))
    return written, None, None


def _class_kind(node: ast.ClassDef, types: TypeScope) -> ConstructKind:
    """A protocol where a written base is `Protocol`, an enum where one is an `enum` base,
    else a class; the bases read where the class statement is."""
    if any(
        is_typing(target, "Protocol")
        for base_node in node.bases
        for target in types.lookup(_unsubscripted(base_node))
    ):
        return ConstructKind.PROTOCOL
    if any(
        target.module == "enum" and target.member in _ENUM_BASES
        for base_node in node.bases
        for target in types.lookup(_unsubscripted(base_node))
    ):
        return ConstructKind.ENUM
    return ConstructKind.CLASS


def _unsubscripted(node: ast.expr) -> ast.expr:
    return node.value if isinstance(node, ast.Subscript) else node


def _is_setter(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`@x.setter` on `def x`: the setter of the property `x`, a member of its own."""
    return any(
        isinstance(decorator, ast.Attribute)
        and decorator.attr == "setter"
        and isinstance(decorator.value, ast.Name)
        and decorator.value.id == node.name
        for decorator in node.decorator_list
    )


def _parts_stored(target: ast.expr) -> list[ast.expr]:
    """The elements and attributes inside an unpacking target, in order."""
    if isinstance(target, ast.Tuple | ast.List):
        return [part for element in target.elts for part in _parts_stored(element)]
    if isinstance(target, ast.Starred):
        return _parts_stored(target.value)
    if isinstance(target, ast.Subscript | ast.Attribute):
        return [target]
    return []


def _names(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Tuple | ast.List):
        return [name for element in target.elts for name in _names(element)]
    if isinstance(target, ast.Starred):
        return _names(target.value)
    return []
