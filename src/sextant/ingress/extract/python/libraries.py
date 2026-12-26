"""`Libraries` answers the scanner's library questions for one scan environment (spec
2026-11-06 §3e "Libraries").

Nothing is imported, run or downloaded: a library file is parsed with `ast`, as a module
file is.

- **Defining symbols:** a library name is always its defining symbol. A re-export is
  followed through the library's own imports (`from .routing import APIRouter`), into any
  distribution the environment holds, and through star imports (`__all__`, else every
  name not starting with `_`). A name the library binds differently in branches is the
  closed list of its bindings.
- **Lazily:** only the modules a name of the scanned module leads to are read, and each
  once. Their signatures are used inside the scanner only, to type the module's own call
  sites, values and returns.

A `sys.version_info` test in a type file is read against the environment's Python (its
`site-packages` path names it); a `sys.platform` test is not decided, so both branches
are read.

The rest of the library read is in the collaborators each `Libraries` builds once:
`library_files.py`, `type_overlay.py`, `library_tables.py`, `library_overloads.py`, `library_calls.py`,
`library_attributes.py`, `library_headers.py`.
"""

import ast
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.domain.facts import CallArgument, Fact, TypeRef
from sextant.ingress.extract.python.class_hierarchy import (
    PYTHON_OBJECT,
    Alias,
    ClassShape,
    Hierarchy,
)
from sextant.ingress.extract.python.generic_classes import class_shape
from sextant.ingress.extract.python.imports import ModuleIndex, bind_names
from sextant.ingress.extract.python.library_attributes import LibraryAttributes
from sextant.ingress.extract.python.library_calls import LibraryCalls
from sextant.ingress.extract.python.library_files import LibraryFiles, Source
from sextant.ingress.extract.python.library_headers import LibraryHeaders
from sextant.ingress.extract.python.library_overloads import LibraryOverloads
from sextant.ingress.extract.python.library_tables import (
    Table,
    TableEntry,
    bind,
    class_body,
    class_node,
    statements_of,
)
from sextant.ingress.extract.python.name_sources import Binding, Returned, Target
from sextant.ingress.extract.python.type_overlay import with_types
from sextant.ingress.extract.python.type_refs import UNION
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    alias_type,
    is_annotated,
    type_symbol,
)
from sextant.ingress.extract.python.version_tests import VersionTests, version_tests


class Libraries:
    """Answers the scanner's library questions for one scan environment."""

    def __init__(
        self,
        archives: Sequence[LibraryRoot],
        typeshed: Path,
        environment: Path | None = None,
        table_cap: int | None = None,
        source_only: bool = False,
        stubs: Path | None = None,
    ) -> None:
        self._files = LibraryFiles(archives, typeshed, environment, stubs)
        # The same libraries with no type file written into a source tree: what a class
        # inherits when it runs (`_inherits`). Read on first need.
        self._source_only = source_only
        self._sources: Libraries | None = None
        self._given = (archives, typeshed, environment, table_cap)
        # Where a name the scan follows is defined in a distribution that is not installed.
        self.notes: list[str] = []
        # Set while a library's own file is read: its names may lead into any installed
        # distribution, where a name of the scanned module starts only from a declared one.
        self.inside = False
        # Past `table_cap` entries the least recently asked module is dropped and re-parsed
        # on its next ask; the other caches are not bounded.
        self._table_cap = table_cap
        # The modules whose names are being bound: not in `_tables` yet, and not read again.
        self._binding: set[str] = set()
        self._tables: OrderedDict[str, Table | None] = OrderedDict()
        # A library's own files are read for the environment's Python (ruling R22).
        self.index = ModuleIndex(frozenset(), self, versions=self._version_tests)
        self.recording = True
        # Each library class's type parameters, bases and members, read once, and the
        # lookup orders they give.
        self._shapes: dict[str, ClassShape | None] = {}
        self.hierarchy = Hierarchy(self.shape_of)
        # The type each library name assigned once is a second name for (`alias`).
        self._aliases: dict[Target, Alias | None] = {}
        self._overloads = LibraryOverloads(self)
        self._calls = LibraryCalls(self, self._files, self._overloads)
        self._attributes = LibraryAttributes(self, self._files)
        self._headers = LibraryHeaders(self, self._files)

    @property
    def identity(self) -> str:
        return self._files.identity

    @property
    def fingerprint(self) -> str:
        return self._files.fingerprint

    def _version_tests(self, module: str) -> VersionTests | None:
        """How the library module `module`'s version tests are decided: read with its tree
        (`table`), which every read of the module starts from."""
        table = self._tables.get(module)
        if table is None and module not in self._tables and module not in self._binding:
            # Evicted since its read (`table_cap`): read again, so the answer is the same.
            table = self.table(module)
        return None if table is None else table.versions

    # -- the scanner's questions (`name_sources.LibraryNames`) ------------------------------

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None:
        top = target.module.partition("/")[0]
        if not self.inside and top not in self._files.declared and top not in self._files.stdlib:
            return None
        if target.member is None:
            submodule = f"{target.module}/{name}" if target.module else name
            # The package's attribute after its `__init__` ran is the name (Python's import
            # semantics): its last binding, a submodule an import loads included (`_bindings`),
            # so a `def retry` after `from .retry import ...` is the function and a `def late`
            # before `from .late import y` the submodule; over a submodule of the same name, an
            # assignment of a name is what that name is, read one step as `_alias` reads (`path
            # = _path`); then a star import that gives it; the submodule only where the package
            # binds none.
            table = self.table(target.module) if target.module else None
            entries = () if table is None else table.names.get(name, ())
            values = [] if table is None else table.values.get(name, [])
            if (
                entries == (("own", "variable"),)
                and len(values) == 1
                and isinstance(values[0], ast.Name)
                and self._files.source(submodule) is not None
            ):
                # Over a submodule of the same name, what the assigned name is decides
                # whether the attribute is that module (`path = _path`) or another value.
                return self.defining(target.module, values[0].id, set()) or None
            if entries or (table is not None and table.stars):
                found = self.defining(target.module, name, set())
                if found or entries:
                    return found or None
            if self._files.source(submodule) is not None:
                return (Target(submodule),)
            return None
        if self._is_class(target.module, target.member):
            return (Target(target.module, f"{target.member}.{name}"),)
        return None

    def variable_type(self, target: Target) -> TypeRef | None:
        return self._attributes.variable_type(target)

    def attribute_type(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        return self._attributes.attribute_type(receiver, name)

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
        return self._calls.call_returns(
            owner,
            name,
            arguments,
            unpacked=unpacked,
            receiver=receiver,
            argument_types=argument_types,
            self_type=self_type,
        )

    def defines_coroutine(self, owner: str, name: str) -> bool:
        return self._calls.defines_coroutine(owner, name)

    def metaclass_call(
        self,
        metaclass: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | bool:
        return self._calls.metaclass_call(metaclass, arguments, argument_types, unpacked=unpacked)

    def construct(
        self,
        owner: str,
        arguments: Sequence[CallArgument],
        argument_types: Sequence[TypeRef | None],
    ) -> TypeRef | None:
        return self._calls.construct(owner, arguments, argument_types)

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
        return self._calls.place_types(
            owner, name, arguments, argument_types, receiver=receiver, self_type=self_type
        )

    def shape_of(self, symbol: str) -> ClassShape | None:
        """A library class's type parameters, written bases and members; None for a name
        that is not a library class."""
        if symbol in self._shapes:
            return self._shapes[symbol]
        self._shapes[symbol] = None
        target = self._files.target_of(symbol)
        table = None if target is None or target.member is None else self.table(target.module)
        node = None if table is None or target is None else class_node(table, target)
        if table is not None and node is not None:
            inside, self.inside = self.inside, True
            try:
                body = list(statements_of(node.body, table.versions))
                self._shapes[symbol] = class_shape(node, self.scope(table), body)
            finally:
                self.inside = inside
        return self._shapes[symbol]

    def headers(
        self,
        referenced: Iterable[str],
        own: set[str],
        document_id: str,
        called: Iterable[str] = (),
        extended: Iterable[str] = (),
    ) -> tuple[list[Fact], int, list[str]]:
        return self._headers.headers(referenced, own, document_id, called, extended)

    def assigned(self, target: Target) -> tuple[ast.expr, TypeScope] | None:
        """What a library name assigned once to a type names (`OpenTextMode = ...`), with
        the names of its module; None where it is not one such name."""
        if target.member is None or "." in target.member:
            return None
        defined = self.defining(target.module, target.member, set())
        if len(defined) != 1 or defined[0].member is None:
            return None
        table = self.table(defined[0].module)
        if table is None:
            return None
        values = table.values.get(defined[0].member, [])
        entries = table.names.get(defined[0].member, ())
        if len(values) != 1 or entries != (("own", "variable"),):
            return None
        return values[0], self.scope(table)

    def alias(self, target: Target) -> Alias | None:
        top = target.module.partition("/")[0]
        if not self.inside and top not in self._files.declared and top not in self._files.stdlib:
            return None
        if target not in self._aliases:
            # None while it is read: an alias that names itself keeps its name.
            self._aliases[target] = None
            self._aliases[target] = self._second_name(target)
        return self._aliases[target]

    def _second_name(self, target: Target) -> Alias | None:
        assigned = self.assigned(target)
        scope = None if assigned is None else assigned[1]
        bound = None if scope is None else scope.names.get(str(target.member))
        if scope is None or bound is None or len(bound.targets) != 1:
            return None
        inside, self.inside = self.inside, True
        try:
            named = alias_type(bound.targets[0], scope)
        finally:
            self.inside = inside
        if (
            named is not None
            and named.typed.symbol != UNION
            and is_annotated(bound.targets[0].alias_of, scope)
        ):
            # `UUID4 = Annotated[UUID, UuidVersion(4)]`: the name says more than the type does.
            return None
        return named

    # -- reading -------------------------------------------------------------------------

    def defining(self, module: str, name: str, seen: set[tuple[str, str]]) -> tuple[Target, ...]:
        """Where `module.name` is defined, through the module's imports and star imports:
        one target, or the closed list where branches bind it differently. Empty where no
        library read says."""
        if (module, name) in seen:
            return ()
        seen.add((module, name))
        table = self.table(module)
        if table is None:
            return ()
        entries = table.names.get(name)
        if entries is None:
            # A star import gives the names its module lists in `__all__`, or with no
            # `__all__` every name not starting with `_`.
            return _distinct(
                target
                for star in table.stars
                if self._exports(star, name)
                for target in self.defining(star, name, set(seen))
            )
        return _distinct(
            target for entry in entries for target in self._entry(module, name, entry, seen)
        )

    def _entry(
        self, module: str, name: str, entry: TableEntry, seen: set[tuple[str, str]]
    ) -> tuple[Target, ...]:
        if entry[0] == "own":
            return (Target(module, name),)
        if entry[0] == "module":
            return (Target(entry[1]),) if self._files.source(entry[1]) is not None else ()
        base, original = entry[1], entry[2]
        submodule = f"{base}/{original}" if base else original
        if self._files.source(submodule) is not None:
            return (Target(submodule),)
        top = base.partition("/")[0]
        if base and self._files.provider(top) is None:
            # Defined in a distribution this environment does not hold: the name is the
            # one the library's own import gives, and the scan says it was not read.
            if self.recording:
                note = (
                    f"{module.replace('/', '.')}.{name}: defined in {top}, "
                    "which is not installed in the scanned environment"
                )
                if note not in self.notes:
                    self.notes.append(note)
            return (Target(base, original),)
        return self.defining(base, original, seen)

    def _exports(self, module: str, name: str) -> bool:
        table = self.table(module)
        if table is None:
            return False
        if table.exports is not None:
            return name in table.exports
        return not name.startswith("_")

    def _is_class(self, module: str, member: str) -> bool:
        table = self.table(module)
        return table is not None and class_body(table, Target(module, member)) is not None

    def names_a_class(self, symbol: str) -> bool:
        target = self._files.target_of(symbol)
        return (
            target is not None
            and target.member is not None
            and self._is_class(target.module, target.member)
        )

    def scope(self, table: Table) -> TypeScope:
        if table.scope is None:
            source = table.source
            # The names are bound once, whoever asks first: they may lead into any installed
            # distribution.
            inside, self.inside = self.inside, True
            try:
                names: dict[str, Binding] = bind_names(
                    table.tree.body, source.module, is_package=source.is_package, index=self.index
                )
            finally:
                self.inside = inside
            table.scope = TypeScope(names=names, here=source.module, index=self.index)
        return table.scope

    def table(self, module: str) -> Table | None:
        if module in self._tables:
            if self._table_cap is not None:
                self._tables.move_to_end(module)
            return self._tables[module]
        source = self._files.source(module)
        table = None
        if source is not None:
            tree = self._tree(source)
            if tree is not None:
                table = Table(
                    source,
                    tree,
                    versions=version_tests(tree, self._files.python, self._files.release),
                )
                self._binding.add(module)
                try:
                    bind(tree.body, table, _package(source))
                finally:
                    self._binding.discard(module)
        self._tables[module] = table
        if self._table_cap is not None and len(self._tables) > self._table_cap:
            self._tables.popitem(last=False)
        return table

    def _tree(self, source: Source) -> ast.Module | None:
        """The module's source, with the types of its type file written into it
        (`type_overlay.py`)."""
        tree = _parsed(source)
        types = None if source.types is None or self._source_only else _parsed(source.types)
        if tree is None or types is None or source.types is None:
            return tree
        return with_types(
            tree,
            types,
            source_package=_package(source),
            types_package=_package(source.types),
            inherited=lambda path, name: self._inherits(source.module, path, name),
            versions=version_tests(types, self._files.python, self._files.release),
            has_file=lambda module: self._files.source(module) is not None,
        )

    def _inherits(self, module: str, path: str, name: str) -> bool:
        """Whether a class the source class `module.path` extends defines `name`: the member
        that runs, which the type file's own statement of it must not hide. `object`'s are
        every class's, and hide nothing."""
        if self._sources is None:
            archives, typeshed, environment, table_cap = self._given
            self._sources = Libraries(archives, typeshed, environment, table_cap, source_only=True)
        order = self._sources.hierarchy.order(type_symbol(Target(module, path)))
        return any(
            entry.symbol != PYTHON_OBJECT
            and (shape := self._sources.shape_of(entry.symbol)) is not None
            and name in shape.members
            for entry in (order or [])[1:]
        )


def _parsed(source: Source) -> ast.Module | None:
    try:
        return ast.parse(source.path.read_bytes(), filename=str(source.path))
    except (OSError, SyntaxError, ValueError, RecursionError):
        return None


def _package(source: Source) -> str:
    """The package a relative import of `source` starts from."""
    return source.module if source.is_package else source.module.rpartition("/")[0]


def _distinct(targets: Iterable[Target]) -> tuple[Target, ...]:
    return tuple(dict.fromkeys(targets))
