"""Library signatures and types for the Python scanner (spec 2026-11-06 §3e "Libraries").

The scanned module's libraries are read from the project's installed environment, the
`site-packages` folder the detector reports (`ScanRequest.dependency_archives`), and from
the pinned typeshed copy Sextant ships (`resources/typeshed`). Nothing is imported, run
or downloaded: a library file is parsed with `ast`, as a module file is.

- **Which libraries:** each distribution the module declares and the environment holds,
  found by its `*.dist-info/RECORD`; and the standard library, from typeshed's `stdlib`
  (its `VERSIONS` file says which modules the environment's Python has). A declared
  library that is not installed has no symbols, so a name imported from it stays as the
  import line writes it (the detector says it is not installed).
- **Which files:** a type file (`.pyi`) before a source file. A distribution that ships
  no types (no `py.typed` marker) is read from its typeshed stub package where typeshed
  has one (`requests`).
- **Defining symbols:** a library name is always its defining symbol. A re-export is
  followed through the library's own imports (`from .routing import APIRouter`), into any
  distribution the environment holds, and through star imports (`__all__`, else every
  name not starting with `_`). A name the library binds differently in branches is the
  closed list of its bindings.
- **Lazily:** only the modules a name of the scanned module leads to are read, and each
  once. Their signatures are used inside the scanner only, to type the module's own call
  sites, values and returns.
- **Headers, as on the JVM (ruled A, 2026-11-06):** what is written of a library is one
  `type_header` (D00 §5) per library type the module refers to, then transitively up its
  bases, each with its `origin` (the distribution, or `typeshed@<commit>/<stub
  package>@<version>`). No library member, document or `symbol` fact is written: a
  library's bodies are read only when the module opts in (`extract_libraries`, D04 §2a).
- **Overloads:** a call's return type is the one overload the argument types choose, as
  a type checker chooses: the first that matches. An argument whose type is not known,
  where the overloads that match give it different parameter types, leaves the closed
  list of what those overloads return (`narrowed`). A literal is not callable, so it
  never fits a `Callable` parameter.
- **Type variables (OI-324):** a return written with a type variable takes the type the
  receiver's type arguments give it (`list[User].pop()` is a `User`), through the class's
  written bases to the one that defines the method (`dict_items[K, V].__iter__` is
  `ItemsView`'s), with `Self` the receiver's own type; and a function's own type variable
  takes the type of the argument that fills it (`sorted(users)` is a `list[User]`). The
  overload is chosen first; a type variable nothing fills leaves the call untyped. An
  argument whose type the scanner knows (a parameter written `int`, a slice) is checked
  against the overloads' parameters by class, as a literal is by value.
- **Callables (design 2026-11-06-reading-decorators §3b):** a return written
  `Callable[[P, ...], R]` is a callable whose call gives `R` (a decorator factory's
  result: `click.group()` returns `Callable[[F], Group]`). `R` is a class, or a type
  variable the call's arguments fill; the scanner reads the call (`written_returns.py`).

A `sys.version_info` test in a type file is read against the environment's Python (its
`site-packages` path names it); a `sys.platform` test is not decided, so both branches
are read.
"""

import ast
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.domain.facts import CallArgument, Fact, TypeRef
from sextant.ingress.extract.python.generic_classes import ClassShape, Hierarchy, class_shape
from sextant.ingress.extract.python.imports import (
    Binding,
    ModuleIndex,
    Returned,
    Target,
    bind_names,
)
from sextant.ingress.extract.python.library_attributes import LibraryAttributes
from sextant.ingress.extract.python.library_calls import LibraryCalls
from sextant.ingress.extract.python.library_files import LibraryFiles
from sextant.ingress.extract.python.library_headers import LibraryHeaders
from sextant.ingress.extract.python.library_overloads import LibraryOverloads
from sextant.ingress.extract.python.library_tables import (
    _bind,
    _class_body,
    _class_node,
    _Entry,
    _statements,
    _Table,
)
from sextant.ingress.extract.python.typing_rules import TypeScope
from sextant.ingress.extract.python.version_tests import VersionTests, version_tests


class Libraries:
    """The libraries of one scan (one environment), read lazily and each module once."""

    def __init__(
        self,
        archives: Sequence[LibraryRoot],
        typeshed: Path,
        environment: Path | None = None,
        table_cap: int | None = None,
    ) -> None:
        self._files = LibraryFiles(archives, typeshed, environment)
        # Where a name the scan follows is defined in a distribution that is not installed.
        self.notes: list[str] = []
        # Set while a library's own file is read: its names may lead into any installed
        # distribution, where a name of the scanned module starts only from a declared one.
        self._inside = False
        # Past `table_cap` entries the least recently asked module is dropped and re-parsed
        # on its next ask; the other caches are not bounded.
        self._table_cap = table_cap
        # The modules whose names are being bound: not in `_tables` yet, and not read again.
        self._binding: set[str] = set()
        self._tables: OrderedDict[str, _Table | None] = OrderedDict()
        # A library's own files are read for the environment's Python (ruling R22).
        self._index = ModuleIndex(frozenset(), self, versions=self._version_tests)
        self._recording = True
        # Each library class's type parameters, bases and members, read once, and the
        # lookup orders they give.
        self._shapes: dict[str, ClassShape | None] = {}
        self.hierarchy = Hierarchy(self.shape_of)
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
        (`_table`), which every read of the module starts from."""
        table = self._tables.get(module)
        if table is None and module not in self._tables and module not in self._binding:
            # Evicted since its read (`table_cap`): read again, so the answer is the same.
            table = self._table(module)
        return None if table is None else table.versions

    # -- the scanner's questions (`imports.LibraryNames`) ------------------------------

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None:
        top = target.module.partition("/")[0]
        if not self._inside and top not in self._files._declared and top not in self._files._stdlib:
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
            table = self._table(target.module) if target.module else None
            entries = () if table is None else table.names.get(name, ())
            values = [] if table is None else table.values.get(name, [])
            if (
                entries == (("own", "variable"),)
                and len(values) == 1
                and isinstance(values[0], ast.Name)
                and self._files._source(submodule) is not None
            ):
                # Over a submodule of the same name, what the assigned name is decides
                # whether the attribute is that module (`path = _path`) or another value.
                return self._defining(target.module, values[0].id, set()) or None
            if entries or (table is not None and table.stars):
                found = self._defining(target.module, name, set())
                if found or entries:
                    return found or None
            if self._files._source(submodule) is not None:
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

    def shape_of(self, symbol: str) -> ClassShape | None:
        """A library class's type parameters, written bases and members; None for a name
        that is not a library class."""
        if symbol in self._shapes:
            return self._shapes[symbol]
        self._shapes[symbol] = None
        target = self._files._target_of(symbol)
        table = None if target is None or target.member is None else self._table(target.module)
        node = None if table is None or target is None else _class_node(table, target)
        if table is not None and node is not None:
            inside, self._inside = self._inside, True
            try:
                body = list(_statements(node.body, table.versions))
                self._shapes[symbol] = class_shape(node, self._scope(table), body)
            finally:
                self._inside = inside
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

    # -- reading -------------------------------------------------------------------------

    def _defining(self, module: str, name: str, seen: set[tuple[str, str]]) -> tuple[Target, ...]:
        """Where `module.name` is defined, through the module's imports and star imports:
        one target, or the closed list where branches bind it differently. Empty where no
        library read says."""
        if (module, name) in seen:
            return ()
        seen.add((module, name))
        table = self._table(module)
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
                for target in self._defining(star, name, set(seen))
            )
        return _distinct(
            target for entry in entries for target in self._entry(module, name, entry, seen)
        )

    def _entry(
        self, module: str, name: str, entry: _Entry, seen: set[tuple[str, str]]
    ) -> tuple[Target, ...]:
        if entry[0] == "own":
            return (Target(module, name),)
        if entry[0] == "module":
            return (Target(entry[1]),) if self._files._source(entry[1]) is not None else ()
        base, original = entry[1], entry[2]
        submodule = f"{base}/{original}" if base else original
        if self._files._source(submodule) is not None:
            return (Target(submodule),)
        top = base.partition("/")[0]
        if base and self._files._provider(top) is None:
            # Defined in a distribution this environment does not hold: the name is the
            # one the library's own import gives, and the scan says it was not read.
            if self._recording:
                note = (
                    f"{module.replace('/', '.')}.{name}: defined in {top}, "
                    "which is not installed in the scanned environment"
                )
                if note not in self.notes:
                    self.notes.append(note)
            return (Target(base, original),)
        return self._defining(base, original, seen)

    def _exports(self, module: str, name: str) -> bool:
        table = self._table(module)
        if table is None:
            return False
        if table.exports is not None:
            return name in table.exports
        return not name.startswith("_")

    def _is_class(self, module: str, member: str) -> bool:
        table = self._table(module)
        return table is not None and _class_body(table, Target(module, member)) is not None

    def _names_a_class(self, symbol: str) -> bool:
        target = self._files._target_of(symbol)
        return (
            target is not None
            and target.member is not None
            and self._is_class(target.module, target.member)
        )

    def _scope(self, table: _Table) -> TypeScope:
        if table.scope is None:
            source = table.source
            names: dict[str, Binding] = bind_names(
                table.tree.body, source.module, is_package=source.is_package, index=self._index
            )
            table.scope = TypeScope(names=names, here=source.module, index=self._index)
        return table.scope

    def _table(self, module: str) -> _Table | None:
        if module in self._tables:
            if self._table_cap is not None:
                self._tables.move_to_end(module)
            return self._tables[module]
        source = self._files._source(module)
        table = None
        if source is not None:
            try:
                tree = ast.parse(source.path.read_bytes(), filename=str(source.path))
            except (OSError, SyntaxError, ValueError, RecursionError):
                tree = None
            if tree is not None:
                table = _Table(
                    source,
                    tree,
                    versions=version_tests(tree, self._files._python, self._files._release),
                )
                package = module if source.is_package else module.rpartition("/")[0]
                self._binding.add(module)
                try:
                    _bind(tree.body, table, package)
                finally:
                    self._binding.discard(module)
        self._tables[module] = table
        if self._table_cap is not None and len(self._tables) > self._table_cap:
            self._tables.popitem(last=False)
        return table


def _distinct(targets: Iterable[Target]) -> tuple[Target, ...]:
    return tuple(dict.fromkeys(targets))
