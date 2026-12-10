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

A function's symbol is written by `function_declarations.py`. The calls, values, returns and
field writes of every body are read by `body_reader.py`; the control-flow fields are read by a
later part of this scanner.
"""

import ast
from dataclasses import dataclass, field, replace

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    CallArgument,
    Fact,
    FieldWriteFact,
    Signature,
    SymbolFact,
    TypeParameter,
    TypeRef,
)
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor
from sextant.ingress.extract.python.body_reader import BodyReader, dict_construction
from sextant.ingress.extract.python.calls import CLINIT, FileContext
from sextant.ingress.extract.python.class_heads import (
    class_kind,
    class_shapes,
    parents,
    type_parameters,
)
from sextant.ingress.extract.python.declared_types import declared_types
from sextant.ingress.extract.python.frames import ModuleType, Scope
from sextant.ingress.extract.python.function_declarations import FunctionDeclarations
from sextant.ingress.extract.python.generic_classes import ClassShape, Hierarchy
from sextant.ingress.extract.python.imports import ProjectNames, Target, bind_names
from sextant.ingress.extract.python.merging import arms
from sextant.ingress.extract.python.module_names import names, rebound_names
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.typing_rules import (
    BUILTINS,
    TypeScope,
    is_class_variable,
    is_not_required,
    type_ref,
    type_symbol,
    wire_projected,
    written_type,
)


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
    rebound = rebound_names(tree, context.index, context.here)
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


class _Writer(BodyReader):
    def __init__(
        self,
        context: FileContext,
        rebound: set[str],
        module_types: dict[str, ModuleType] | None,
    ) -> None:
        self.context = context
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
        self.local_classes = {}
        self.hierarchy = Hierarchy(self._shape_or_none)
        self._narrowing = Narrowing(
            self._targets, self._is_self, lambda symbol: self.hierarchy.order(symbol)
        )
        # The statements of a class body's arm that never runs (`if TYPE_CHECKING:`), by id,
        # and the fields only such a statement declared, to the index of their fact.
        self.never_runs: set[int] = set()
        self._tests = {}
        self._compared = {}
        self._dead_fields: dict[str, int] = {}
        self.own_returns = {}
        self.own_fields = {}
        # The attributes a method declares (`self.client: HttpClient = ...`) whose field
        # symbol is written.
        self._method_fields: set[str] = set()
        self.functions = FunctionDeclarations(self)

    def full(self, descriptor: str) -> str:
        return self.context.prefix + descriptor

    # -- types -------------------------------------------------------------------------

    def module(self, tree: ast.Module, last_line: int) -> None:
        here = self.context.here
        owner = f"{here}#"
        names = bind_names(
            tree.body, here, is_package=self.context.is_package, index=self.context.index
        )
        types = TypeScope(names=names, here=here, index=self.context.index)
        self.local_classes = class_shapes(tree.body, here, names, types)
        self.own_returns, self.own_fields = declared_types(
            tree.body, here, types, is_package=self.context.is_package, index=self.context.index
        )
        libraries = self.context.index.libraries
        self.hierarchy = Hierarchy(
            self._shape_or_none,
            None if libraries is None else libraries.hierarchy,
            _ModuleClasses(self.local_classes, self.context.index.headers),
        )
        self.symbol(owner, ConstructKind.MODULE, None, 1, last_line)
        clinit = self._clinit(owner, 1, last_line)
        scope = Scope(owner, types, self.body(clinit))
        self.statements(tree.body, scope)
        self.positions(scope)

    def _generic_parameters(self, owner: str) -> list[TypeParameter]:
        """A class's type parameters where it declares them without PEP 695's list: its
        `Generic[...]` or `Protocol[...]` list, else the type variables of its written bases
        in order, by the typing specification (`class_shape`). Each by name: a variable
        declared by `TypeVar(...)` elsewhere has a bound this file does not read."""
        shape = self.local_classes.get(owner)
        return [] if shape is None else [TypeParameter(name=name) for name in shape.parameters]

    def _shape_or_none(self, symbol: str) -> ClassShape | None:
        found = self.local_classes.get(symbol)
        headers = self.context.index.headers
        if found is None and headers is not None:
            found = headers.shape_of(symbol)
        libraries = self.context.index.libraries
        if found is None and libraries is not None:
            found = libraries.shape_of(symbol)
        return found

    def _clinit(self, owner: str, start: int, end: int) -> str:
        descriptor = method_descriptor(owner, CLINIT, PY_SIGNATURE)
        self.symbol(
            descriptor,
            ConstructKind.METHOD,
            owner,
            start,
            end,
            modifiers={"abstract": False, "static": True, "varargs": False},
        )
        return self.full(descriptor)

    def _class(self, node: ast.ClassDef, scope: Scope) -> None:
        """A class. One defined inside a function is named after the function that holds
        it (`outer$Local`), as kotlinc names a local class."""
        base = scope.class_path
        if scope.frame is not None:
            base = f"{base}.{scope.frame.prefix}" if base else scope.frame.prefix
        path = f"{base}.{node.name}" if base else node.name
        owner = type_symbol(Target(self.context.here, path))
        generic = scope.types.with_type_parameters(node.type_params)
        unread = len(self.not_read)
        written, parents_unread, line = parents(node, generic)
        if line is not None:
            self.not_read.append(line)
        kind = class_kind(node, scope.types)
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
        callees = self.decorators(node, scope)
        # The bases and the class keywords are read where the class is defined.
        for written_base in node.bases:
            self.type_form(written_base, scope)
        keywords: list[CallArgument] = []
        for keyword in node.keywords:
            value = self.value(keyword.value, scope)
            if keyword.arg != "metaclass":
                keywords.append(value.model_copy(update={"keyword": keyword.arg or "**"}))
        self.facts.append(
            SymbolFact(
                document_id=self.context.document_id,
                symbol=self.full(owner),
                construct_kind=kind,
                enclosing=self.full(scope.owner),
                line_start=node.lineno,
                line_end=node.end_lineno or node.lineno,
                superclass=self.full(written[0]) if written else None,
                interfaces=[self.full(parent) for parent in written[1:]],
                parents_unread=parents_unread,
                type_parameters=type_parameters(node.type_params, generic)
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
            self.context.here,
            is_package=self.context.is_package,
            index=self.context.index,
            owner=path,
        )
        types = replace(generic, class_names=class_names, self_type=owner)
        clinit = self._clinit(owner, node.lineno, node.end_lineno or node.lineno)
        body = Scope(
            owner,
            types,
            self.body(clinit),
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
        self.statements(node.body, body)
        self.positions(body)
        applied = self.apply(callees, CallArgument(kind="class", symbol=owner), scope)
        self.bind_nested(node.name, applied, scope)
        if scope.frame is None and scope.class_path is None:
            self.module_write(node.name, applied, scope)

    # -- module and class names ----------------------------------------------------------

    def _assignment(self, node: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        held = node.value
        if scope.class_path is not None and scope.frame is None:
            # A class body's dict display with text keys is the `dict(key=...)` it builds
            # (task 9c): written so, a reader of a class's configuration reads it as a call.
            held = dict_construction(held)
        value = None if held is None else self.value(held, scope)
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
                annotated = self.annotation_value(node.annotation, scope)
                optional_key = is_not_required(node.annotation, scope.types, total=scope.total)
        for target in targets:
            if value is not None and isinstance(target, ast.Attribute | ast.Subscript):
                self.store(target, value, scope)
                continue
            named = target if isinstance(target, ast.Name) else None
            if value is not None:
                # An element or an attribute inside an unpacking takes a part of the value
                # this scanner does not split, stored as a target of its own is (OI-515).
                for part in _parts_stored(target):
                    self.store(part, CallArgument(kind="unresolved"), scope)
            for name in names(target):
                descriptor = f"{scope.owner}{name}."
                dead = id(node) in self.never_runs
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
                    self.symbol(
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
                    self.module_write(
                        name, value if named is not None else CallArgument(kind="unresolved"), scope
                    )
                for arm, guards in arms(
                    value if named is not None else CallArgument(kind="unresolved"), scope.guards
                ):
                    self.facts.append(
                        FieldWriteFact(
                            document_id=self.context.document_id,
                            field=descriptor,
                            # One name takes the value; a name inside an unpacking takes a
                            # part of it this scanner does not split.
                            value=self.in_order(descriptor, arm, scope),
                            written_by=scope.body.caller,
                            guards=list(guards) or None,
                            replaceable=self.replaceable(descriptor),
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
        shape = self.local_classes.get(scope.owner)
        if (
            written is None
            or descriptor in self._method_fields
            or self.own_fields.get(descriptor) is None
            or (shape is not None and name in shape.members)
        ):
            return
        self._method_fields.add(descriptor)
        self.symbol(
            descriptor,
            ConstructKind.FIELD,
            # Declared in the method, not in the type's body (ruling R27): no wire field.
            scope.body.caller.removeprefix(self.context.prefix),
            node.lineno,
            node.end_lineno or node.lineno,
            signature=Signature(returns=wire_projected(written, scope.types)),
            modifiers={"static": False},
        )

    def symbol(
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
                document_id=self.context.document_id,
                symbol=self.full(descriptor),
                construct_kind=kind,
                enclosing=None if enclosing is None else self.full(enclosing),
                signature=signature,
                line_start=start,
                line_end=end,
                modifiers=modifiers or {},
                type_parameters=type_parameters or [],
            )
        )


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


def _parts_stored(target: ast.expr) -> list[ast.expr]:
    """The elements and attributes inside an unpacking target, in order."""
    if isinstance(target, ast.Tuple | ast.List):
        return [part for element in target.elts for part in _parts_stored(element)]
    if isinstance(target, ast.Starred):
        return _parts_stored(target.value)
    if isinstance(target, ast.Subscript | ast.Attribute):
        return [target]
    return []
