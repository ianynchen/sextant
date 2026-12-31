"""Writes the symbol facts of a module's classes and names: the structure of one Python file
as D00 facts (spec 2026-11-06 §3a, ruling R4).

- A module (file) is a NAMESPACE for its classes and a TYPE for its own members:
  `app/api/items#create_item(<dis>).` is a module-level function, `app/api/items#app.` a
  module-level name, `app/api/items/OrderService#` a class and
  `app/api/items/Outer$Inner#` a nested class. A package `__init__.py` is the module of
  its package path (`app/api#`).
- A module body is the module type's `<clinit>`; a class body is the class's `<clinit>`.
  `__init__` is `<init>`.
- A name assigned in a module or class body is a static field, written there by
  `field_write`. It is not a `constant`: a Python global can be rebound.

What a `def` defines is written by `function_declarations.py`. The calls, values, returns and
field writes of every body are read by `statements.py` and the jobs it dispatches to; the
control-flow fields are read by a later part of this scanner.
"""

import ast
from dataclasses import replace
from functools import cache

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    AnnotationFact,
    CallArgument,
    FieldWriteFact,
    Signature,
    SymbolFact,
    TypeParameter,
    TypeRef,
)
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.calls import CLINIT
from sextant.ingress.extract.python.class_heads import (
    class_kind,
    class_shapes,
    formal_parameters,
    parents,
    type_parameters,
)
from sextant.ingress.extract.python.class_hierarchy import ClassShape, Hierarchy, completed
from sextant.ingress.extract.python.constructed_attributes import constructed, constructions
from sextant.ingress.extract.python.declared_types import declared_parameters, declared_types
from sextant.ingress.extract.python.frames import Scope
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.imports import bind_names
from sextant.ingress.extract.python.merging import arms
from sextant.ingress.extract.python.module_names import names
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.name_sources import ProjectNames, Target
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_overlay import checker_only
from sextant.ingress.extract.python.type_refs import BUILTINS
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    attribute_scope,
    is_class_variable,
    is_not_required,
    type_ref,
    type_symbol,
    wire_projected,
    written_type,
)


class Declarations:
    """Writes the symbol facts of the module, the classes and the names of one file's
    reading."""

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        module_types: ModuleTypes,
        protocols: Protocols,
        stores: Stores,
        calls: CallSites,
        bodies: FunctionBodies,
    ) -> None:
        self._state = state
        self._reading = reading
        self._module_types = module_types
        self._protocols = protocols
        self._stores = stores
        self._calls = calls
        self._bodies = bodies
        # One line per class whose parents stop early (`FileFacts.not_read`).
        self.not_read: list[str] = []
        # The fields only a statement that never runs declared (`FileState.never_runs`), to
        # the index of their fact.
        self._dead_fields: dict[str, int] = {}
        # The attributes a method declares (`self.client: HttpClient = ...`) whose field
        # symbol is written.
        self._method_fields: set[str] = set()

    # -- types -------------------------------------------------------------------------

    def module(self, tree: ast.Module, last_line: int) -> None:
        """The module's own symbol, then everything its body declares."""
        here = self._state.context.here
        owner = f"{here}#"
        names = bind_names(
            tree.body,
            here,
            is_package=self._state.context.is_package,
            index=self._state.context.index,
        )
        types = TypeScope(names=names, here=here, index=self._state.context.index)
        self._state.local_classes = class_shapes(tree.body, here, names, types)
        self._state.own_returns, self._state.own_fields = declared_types(
            tree.body,
            here,
            types,
            is_package=self._state.context.is_package,
            index=self._state.context.index,
        )
        self._state.own_parameters = cache(
            lambda: declared_parameters(tree.body, types, is_package=self._state.context.is_package)
        )
        libraries = self._state.context.index.libraries
        self._state.hierarchy = Hierarchy(
            self.shape_or_none,
            None if libraries is None else libraries.hierarchy,
            _ModuleClasses(self._state.local_classes, self._state.context.index.headers),
        )
        self._state.own_constructions = constructions(
            tree.body,
            here,
            types,
            is_package=self._state.context.is_package,
            index=self._state.context.index,
        )
        for field, made in self._state.own_constructions.items():
            typed = constructed(made, self._state.context.index.headers)
            if typed is not None:
                self._state.own_fields.setdefault(field, typed)
        self._state.symbol(owner, ConstructKind.MODULE, None, 1, last_line)
        clinit = self._clinit(owner, 1, last_line)
        scope = Scope(owner, types, self._state.body(clinit))
        self._reading.read(tree.body, scope)
        self._bodies.positions(scope)

    def _generic_parameters(self, owner: str, scope: TypeScope) -> list[TypeParameter]:
        """A class's type parameters where it declares them without PEP 695's list: its
        `Generic[...]` or `Protocol[...]` list, else the type variables of its written bases
        in order, by the typing specification (`class_shape`). Each by name, with the limit this
        file writes for it (`T = TypeVar("T", bound=Item)`)."""
        shape = self._state.local_classes.get(owner)
        return [] if shape is None else formal_parameters(shape, scope)

    def shape_or_none(self, symbol: str) -> ClassShape | None:
        found = self._state.local_classes.get(symbol)
        headers = self._state.context.index.headers
        if found is None and headers is not None:
            found = headers.shape_of(symbol)
        libraries = self._state.context.index.libraries
        if found is None and libraries is not None:
            found = libraries.shape_of(symbol)
        return found

    def _clinit(self, owner: str, start: int, end: int) -> str:
        descriptor = method_descriptor(owner, CLINIT, PY_SIGNATURE)
        self._state.symbol(
            descriptor,
            ConstructKind.METHOD,
            owner,
            start,
            end,
            modifiers={"abstract": False, "static": True, "varargs": False},
        )
        return self._state.full(descriptor)

    def class_(self, node: ast.ClassDef, scope: Scope) -> None:
        """A class. One defined inside a function is named after the function that holds
        it (`outer$Local`), as kotlinc names a local class."""
        base = scope.class_path
        if scope.frame is not None:
            base = f"{base}.{scope.frame.prefix}" if base else scope.frame.prefix
        path = f"{base}.{node.name}" if base else node.name
        owner = type_symbol(Target(self._state.context.here, path))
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
        shape_of = self._state.hierarchy.shape_of
        generic_bases: list[TypeRef | None] = [
            next(
                (completed(typed, shape_of) for typed in subscripted if typed.symbol == parent),
                None,
            )
            for parent in written
        ]
        # A class only a type checker sees (a type file's) runs no decorator.
        marks = checker_only(node)
        callees = [] if marks else self._calls.decorators(node, scope)
        # The bases and the class keywords are read where the class is defined.
        for written_base in node.bases:
            self._protocols.type_form(written_base, scope)
        keywords: list[CallArgument] = []
        for keyword in node.keywords:
            value = self._reading.value(keyword.value, scope)
            if keyword.arg != "metaclass":
                keywords.append(value.model_copy(update={"keyword": keyword.arg or "**"}))
        self._state.facts.append(
            SymbolFact(
                document_id=self._state.context.document_id,
                symbol=self._state.full(owner),
                construct_kind=kind,
                enclosing=self._state.full(scope.owner),
                line_start=node.lineno,
                line_end=node.end_lineno or node.lineno,
                superclass=self._state.full(written[0]) if written else None,
                interfaces=[self._state.full(parent) for parent in written[1:]],
                parents_unread=parents_unread,
                type_parameters=type_parameters(node.type_params, generic)
                or self._generic_parameters(owner, generic),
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
        self._state.facts.extend(
            AnnotationFact(
                document_id=self._state.context.document_id,
                target=self._state.full(owner),
                use=mark,
                retention="source",
            )
            for mark in marks
        )
        class_names = bind_names(
            node.body,
            self._state.context.here,
            is_package=self._state.context.is_package,
            index=self._state.context.index,
            owner=path,
        )
        types = replace(generic, class_names=class_names, self_type=owner)
        clinit = self._clinit(owner, node.lineno, node.end_lineno or node.lineno)
        body = Scope(
            owner,
            types,
            self._state.body(clinit),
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
        self._reading.read(node.body, body)
        self._bodies.positions(body)
        applied = self._calls.apply(callees, CallArgument(kind="class", symbol=owner), scope)
        self._bodies.bind_nested(node.name, applied, scope)
        if scope.frame is None and scope.class_path is None:
            self._module_types.module_write(node.name, applied, scope)

    # -- module and class names ----------------------------------------------------------

    def assignment(self, node: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        """The field of each name a module or a class body assigns or annotates."""
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        held = node.value
        if scope.class_path is not None and scope.frame is None:
            # A class body's dict display with text keys is the `dict(key=...)` it builds
            # (task 9c): written so, a reader of a class's configuration reads it as a call.
            held = _dict_construction(held)
        value = None if held is None else self._reading.value(held, scope)
        written = None
        instance = False
        annotated = None
        optional_key = False
        if isinstance(node, ast.AnnAssign):
            written = written_type(node.annotation, attribute_scope(node.annotation, scope.types))
            instance = not is_class_variable(node.annotation, scope.types)
            if scope.class_path is not None and scope.frame is None and instance:
                # A class body evaluates a field's annotation after its value (PEP 526), so
                # an `Annotated[T, Field(...)]`'s calls are the class body's; the field keeps
                # the annotation's value where it is not a plain type, as a parameter does.
                annotated = self._bodies.annotation_value(node.annotation, scope)
                optional_key = is_not_required(node.annotation, scope.types, total=scope.total)
        for target in targets:
            if value is not None and isinstance(target, ast.Attribute | ast.Subscript):
                self._stores.store(target, value, scope)
                continue
            named = target if isinstance(target, ast.Name) else None
            if value is not None:
                # An element or an attribute inside an unpacking takes a part of the value
                # this scanner does not split, stored as a target of its own is (OI-515).
                for part in _parts_stored(target):
                    self._stores.store(part, CallArgument(kind="unresolved"), scope)
            for name in names(target):
                descriptor = f"{scope.owner}{name}."
                dead = id(node) in self._state.never_runs
                if descriptor in self._dead_fields and not dead:
                    # Declared again where the code runs: a field after all.
                    at = self._dead_fields.pop(descriptor)
                    declared = self._state.facts[at]
                    assert isinstance(declared, SymbolFact)
                    kept = dict(declared.modifiers or {})
                    kept.pop("never_runs", None)
                    self._state.facts[at] = declared.model_copy(update={"modifiers": kept})
                if written is None and scope.class_path is not None:
                    # What the attribute's one construction states it is (`owner = Link(C)`).
                    written = self._state.own_fields.get(descriptor)
                if descriptor not in scope.fields:
                    scope.fields.add(descriptor)
                    if dead:
                        self._dead_fields[descriptor] = len(self._state.facts)
                    self._state.symbol(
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
                    self._module_types.module_write(
                        name, value if named is not None else CallArgument(kind="unresolved"), scope
                    )
                for arm, guards in arms(
                    value if named is not None else CallArgument(kind="unresolved"), scope.guards
                ):
                    self._state.facts.append(
                        FieldWriteFact(
                            document_id=self._state.context.document_id,
                            field=descriptor,
                            # One name takes the value; a name inside an unpacking takes a
                            # part of it this scanner does not split.
                            value=self._stores.in_order(descriptor, arm, scope),
                            written_by=scope.body.caller,
                            guards=list(guards) or None,
                            replaceable=self._stores.replaceable(descriptor),
                        )
                    )

    def method_field(self, node: ast.AnnAssign, scope: Scope) -> None:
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
        shape = self._state.local_classes.get(scope.owner)
        if (
            written is None
            or descriptor in self._method_fields
            or self._state.own_fields.get(descriptor) is None
            or (shape is not None and name in shape.members)
        ):
            return
        self._method_fields.add(descriptor)
        self._state.symbol(
            descriptor,
            ConstructKind.FIELD,
            # Declared in the method, not in the type's body (ruling R27): no wire field.
            scope.body.caller.removeprefix(self._state.context.prefix),
            node.lineno,
            node.end_lineno or node.lineno,
            signature=Signature(returns=wire_projected(written, scope.types)),
            modifiers={"static": False},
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


def _dict_construction(node: ast.expr | None) -> ast.expr | None:
    """A dict display whose every key is text, `{"a": x}`, as the `dict(a=x)` it builds (task
    9c): the same object, written as a call a reader of call arguments reads. Any other value
    as it is."""
    if not isinstance(node, ast.Dict) or not node.keys:
        return node
    if not all(isinstance(key, ast.Constant) and isinstance(key.value, str) for key in node.keys):
        return node
    call = ast.Call(
        func=ast.Name(id="dict", ctx=ast.Load()),
        args=[],
        keywords=[
            ast.keyword(arg=key.value, value=value)  # type: ignore[union-attr]
            for key, value in zip(node.keys, node.values, strict=True)
        ],
    )
    return ast.fix_missing_locations(ast.copy_location(call, node))
