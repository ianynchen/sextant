"""`LibraryHeaders` writes the `type_header` facts of the library types a module refers to.

- **Functions (approved by the user 2026-12-26):** a module's header lists the functions of the
  module that the scanned facts or a read library body call, as a class's lists its methods.
- **Headers, as on the JVM (ruled A, 2026-11-06):** what is written of a library is one
  `type_header` (D00 §5) per library type the module refers to, then transitively up its
  bases, each with its `origin` (the distribution, or `typeshed@<commit>/<stub
  package>@<version>`). No library member, document or `symbol` fact is written: a
  library's bodies are read only when the module opts in (`extract_libraries`, D04 §2a).
"""

import ast
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    AnnotationUse,
    CallArgument,
    CallSiteFact,
    Fact,
    FieldWriteFact,
    HeaderMethod,
    MethodReturnFact,
    ParentsUnread,
    SymbolFact,
    TypeHeaderFact,
    TypeParameter,
    TypeRef,
)
from sextant.domain.symbols import (
    NOT_APPLICABLE,
    PY_SIGNATURE,
    PYTHON_SCHEME,
    bare_descriptor,
    member_name,
    member_type,
    method_descriptor,
    method_name,
    owner_of,
    without_type_marker,
)
from sextant.ingress.extract.python.built_returns import built_class
from sextant.ingress.extract.python.calls import CLINIT, FileContext
from sextant.ingress.extract.python.class_heads import formal_parameters
from sextant.ingress.extract.python.class_hierarchy import completed
from sextant.ingress.extract.python.headers import (
    class_header,
    header_body_tree,
    single_classes,
    without_function_bodies,
)
from sextant.ingress.extract.python.library_core import LibraryCore, reading_inside
from sextant.ingress.extract.python.library_files import LibraryFiles, Provider
from sextant.ingress.extract.python.library_members import member_symbols
from sextant.ingress.extract.python.library_tables import Table, statements_of
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.named_types import written_symbols
from sextant.ingress.extract.python.structure import file_facts
from sextant.ingress.extract.python.type_overlay import checker_only
from sextant.ingress.extract.python.typing_rules import type_symbol, written_type

_PACKAGE_MANAGER = "pypi"
# Python's root type: every class has it and no base list writes it, so it gets no header,
# as the JVM's root type gets none (D00 §5 `type_header`).
_C3_ROOT = "builtins/object#"
# The kinds of library declaration a header is written for: a type (a Python module is a
# type, ruling R4), never a member.
_TYPE_KINDS = frozenset(
    {ConstructKind.CLASS, ConstructKind.PROTOCOL, ConstructKind.ENUM, ConstructKind.MODULE}
)
_FUNCTIONS = (ConstructKind.METHOD, ConstructKind.CONSTRUCTOR)


@dataclass(frozen=True)
class _Declared:
    """What a type header says of a library type: its symbol, construct kind, written
    parents, and whether they stop early."""

    symbol: str
    construct_kind: ConstructKind
    superclass: str | None
    interfaces: list[str]
    parents_unread: ParentsUnread | None
    # The class's path in its module where one class statement holds it, so its body can be
    # read (fact schema 12); None where only a whole-module read answers.
    body: tuple[str, str] | None = None
    annotations: tuple[AnnotationUse, ...] = ()


@dataclass(frozen=True)
class _Bodies:
    """One library module's class bodies, read for their type headers (`LibraryHeaders.
    _class_bodies`): the facts, each class's functions and class-statement keywords by class
    symbol, the classes the class bodies call or declare a field to hold (each may get a header),
    and what the functions' bodies and decorators call, a class or a function."""

    facts: list[Fact]
    methods: dict[str, list[HeaderMethod]]
    keywords: dict[str, list[CallArgument] | None]
    called: list[str]
    run: list[str]


class _WholeModule:
    """`LibraryHeaders._class_declaration`'s answer where only a read of the whole module
    says what its facts hold for the symbol."""


WHOLE_MODULE = _WholeModule()


def _below_stubs(facts: Sequence[Fact]) -> frozenset[int]:
    """The functions written below `@overload` stubs of the same name, by identity: a type
    checker reads the stubs alone, so they say no type of a call."""
    stubbed: set[str] = set()
    hidden: set[int] = set()
    for fact in facts:
        if not isinstance(fact, SymbolFact) or fact.construct_kind not in _FUNCTIONS:
            continue
        if (fact.modifiers or {}).get("abstract"):
            stubbed.add(fact.symbol)
        elif fact.symbol in stubbed:
            hidden.add(id(fact))
    return frozenset(hidden)


def _header_method(name: str, fact: SymbolFact) -> HeaderMethod:
    if fact.signature is None:
        return HeaderMethod(name=name)
    return HeaderMethod(
        name=name, returns=fact.signature.returns, parameters=fact.signature.parameters
    )


class LibraryHeaders:
    """The type headers of the library types one scan's modules refer to, read through the
    one `Libraries` object of the scan."""

    def __init__(self, core: LibraryCore, files: LibraryFiles) -> None:
        self._core = core
        self._files = files
        # Each library module's own `symbol` facts, read once: where a header's construct
        # kind and written bases come from. They are not written.
        self._symbols: dict[str, dict[str, SymbolFact]] = {}

    def headers(
        self,
        referenced: Iterable[str],
        own: set[str],
        document_id: str,
        called: Iterable[str] = (),
        extended: Iterable[str] = (),
    ) -> tuple[list[Fact], int, list[str]]:
        """A `type_header` (D00 §5) for every library type the module refers to, then
        transitively up each one's written bases, as the JVM scanner reads a classpath:
        the symbol, construct kind, `superclass` and `interfaces` mapped from the bases as
        the scanner maps a module class's (first base `superclass`, the rest `interfaces`,
        `object` not written), no annotation (a decorator is a call), and the `origin`.
        Also how many referenced types no library holds (`type_headers_unlocated`), and a
        line for each library class whose bases are not all read: `type_header` has no
        key to say so, so it gets no header, and a lookup reaching it ends there.

        `called` are the classes a static call may name (`called_types`): each gets a header
        where a library declares that class, and is no unlocated type where none does, since
        the call may name a function, which its module's header then lists.

        `extended` are the bases the module's own classes write: each library class in a
        module class's lookup order (one of them, or up their bases) has its functions' bodies
        read, as a module method's are: the method `symbol`, its call sites, returns and field
        writes, in the header document (ruling 2026-11-23, option B)."""
        declared_types: list[tuple[_Declared, Provider]] = []
        unlocated = 0
        not_read: list[str] = []
        seen = set(own) | {_C3_ROOT}
        queue = [symbol for symbol in sorted(set(referenced)) if symbol not in seen]
        seen.update(queue)
        # Only a member the library's own file defines as a class: deciding it reads the
        # class statements of one parsed file, where a declaration reads the whole module.
        maybe_types: set[str] = set()
        # The functions the calls name, by module.
        functions: dict[str, set[str]] = {}

        def ask(symbols: Iterable[str], run: bool = True) -> None:
            for symbol in symbols:
                if symbol in seen:
                    continue
                if self._core.names_a_class(symbol):
                    seen.add(symbol)
                    maybe_types.add(symbol)
                    queue.append(symbol)
                elif (
                    run and (target := self._files.target_of(symbol)) is not None and target.member
                ):
                    functions.setdefault(target.module, set()).add(target.member)
                    module = type_symbol(Target(target.module))
                    if module not in seen:
                        seen.add(module)
                        queue.append(module)

        ask(sorted(set(called)))
        # Each library module's class bodies, read once (task 9c review C2): the facts, and
        # per class its functions and its class-statement keywords.
        bodies: dict[str, _Bodies] = {}
        read_paths: dict[str, set[str]] = {}
        grown = True
        while queue or grown:
            grown = False
            while queue:
                symbol = queue.pop(0)
                found = self._declaration(symbol)
                if found is None:
                    if symbol not in maybe_types:
                        unlocated += 1
                    continue
                declared, provider = found
                if declared.parents_unread is not None:
                    not_read.append(
                        f"{without_type_marker(symbol).replace('/', '.').replace('$', '.')}: "
                        f"{declared.parents_unread.detail}; no type header is written for it"
                    )
                    continue
                declared_types.append((declared, provider))
                for parent in [declared.superclass, *declared.interfaces]:
                    bare = bare_descriptor(parent) if parent is not None else None
                    if bare is not None and bare not in seen:
                        seen.add(bare)
                        queue.append(bare)
            in_order = self._in_order(extended, declared_types)
            # A class a read body calls gets a header, as one a module's call names does. A
            # module read before for other classes is read again with every class it holds now
            # (a class queued later, `typing.Iterator` after `typing.Iterable`, has its body).
            wanted: dict[str, list[str]] = {module: [] for module in functions}
            for declared, _provider in declared_types:
                if declared.body is not None:
                    wanted.setdefault(declared.body[0], []).append(declared.body[1])
            for module, paths in wanted.items():
                names = functions.get(module, set())
                if module in bodies and names | set(paths) <= read_paths[module]:
                    continue
                read_paths[module] = names | set(paths)
                whole = [path for path in paths if type_symbol(Target(module, path)) in in_order]
                read = self._class_bodies(module, paths, document_id, whole, frozenset(names))
                bodies[module] = read
                grown = True
                ask(read.called, run=False)
                ask(read.run)
        return self._written(declared_types, bodies, document_id), unlocated, not_read

    def _written(
        self,
        declared_types: Sequence[tuple[_Declared, Provider]],
        bodies: Mapping[str, _Bodies],
        document_id: str,
    ) -> list[Fact]:
        """A `type_header` for each of `declared_types`, then the facts of the `bodies` read."""
        facts: list[Fact] = []
        listed = {owner: found for read in bodies.values() for owner, found in read.methods.items()}
        for declared, provider in declared_types:
            body = None if declared.body is None else bodies.get(declared.body[0])
            owner = None if declared.body is None else type_symbol(Target(*declared.body))
            parameters, supertype, generic_interfaces = self._generics(declared)
            facts.append(
                TypeHeaderFact(
                    document_id=document_id,
                    symbol=declared.symbol,
                    construct_kind=declared.construct_kind,
                    superclass=declared.superclass,
                    interfaces=declared.interfaces,
                    annotations=list(declared.annotations),
                    origin=provider.origin,
                    version=provider.version,
                    methods=listed.get(
                        bare_descriptor(declared.symbol), None if body is None else []
                    ),
                    keywords=None if body is None or owner is None else body.keywords.get(owner),
                    type_parameters=parameters,
                    supertype=supertype,
                    generic_interfaces=generic_interfaces,
                )
            )
        for module_bodies in bodies.values():
            facts.extend(module_bodies.facts)
        return facts

    def _generics(
        self, declared: _Declared
    ) -> tuple[list[TypeParameter], TypeRef | None, list[TypeRef]]:
        """A library class's type parameters and its written parents with their type
        arguments, paired with `superclass` and `interfaces` as a module class's `symbol` fact
        pairs them (U1): what `dict[str, Client]`'s `_VT` is to a reader of the facts."""
        if declared.construct_kind == ConstructKind.MODULE:
            return [], None, []
        shape = self._core.shape_of(bare_descriptor(declared.symbol))
        if shape is None:
            return [], None, []
        bases = [
            completed(base, self._core.shape_of) for base in shape.bases or () if base.arguments
        ]
        generic: list[TypeRef | None] = [
            None
            if parent is None
            else next((b for b in bases if b.symbol == bare_descriptor(parent)), None)
            for parent in [declared.superclass, *declared.interfaces]
        ]
        return (
            formal_parameters(shape),
            generic[0] if generic else None,
            [base for base in generic[1:] if base is not None],
        )

    def _declaration(self, symbol: str) -> tuple[_Declared, Provider] | None:
        """What the library's own `symbol` fact for the type `symbol` (a class or a module)
        says, as the scanner reads a module file, and where it was read from. Read from the
        class statement alone where that is what the fact rests on (ruling R20), else from
        the whole module."""
        target = self._files.target_of(symbol)
        if target is None:
            return None
        table = self._core.table(target.module)
        if table is None:
            return None
        declared = self._class_declaration(table, target, symbol)
        if isinstance(declared, _WholeModule):
            fact = self._module_symbols(table).get(symbol)
            declared = (
                None
                if fact is None
                else _Declared(
                    fact.symbol,
                    fact.construct_kind,
                    fact.superclass,
                    list(fact.interfaces),
                    fact.parents_unread,
                )
            )
        if declared is None or declared.construct_kind not in _TYPE_KINDS:
            return None
        return declared, (table.source.types or table.source).provider

    def _class_declaration(
        self, table: Table, target: Target, symbol: str
    ) -> _Declared | _WholeModule | None:
        """The type `symbol` as its module's `symbol` facts would say, read without them:
        a module is a module; a class one class statement of the file holds is read from
        that statement, its bases looked up as `file_facts` looks them up (a library's own
        file, so any installed distribution, recording no note); a name no class statement
        holds is no type. Anything else is the whole module's question."""
        source = table.source
        prefix = _prefix(source.provider)
        if type_symbol(target) != symbol:
            return WHOLE_MODULE
        if target.member is None:
            return _Declared(prefix + symbol, ConstructKind.MODULE, None, [], None)
        if table.classes is None:
            table.classes = single_classes(table.tree, table.source.module, self._core.index)
        chains, named = table.classes
        chain = chains.get(target.member)
        if chain is None:
            return WHOLE_MODULE if target.member.rpartition(".")[2] in named else None
        recording, self._core.recording = self._core.recording, False
        inside, self._core.inside = self._core.inside, True
        try:
            kind, written, parents_unread = class_header(
                chain, source.module, self._core.scope(table), is_package=source.is_package
            )
        finally:
            self._core.recording = recording
            self._core.inside = inside
        return _Declared(
            prefix + symbol,
            kind,
            prefix + written[0] if written else None,
            [prefix + parent for parent in written[1:]],
            parents_unread,
            (source.module, target.member),
            checker_only(chain[-1]),
        )

    @staticmethod
    def _in_order(
        extended: Iterable[str], declared_types: list[tuple[_Declared, Provider]]
    ) -> set[str]:
        """The library classes, bare, a module class's lookup order holds: each base the
        module's classes write that a header is written for, then up each one's bases."""
        parents = {
            bare_descriptor(declared.symbol): [
                bare_descriptor(parent)
                for parent in [declared.superclass, *declared.interfaces]
                if parent is not None
            ]
            for declared, _provider in declared_types
            if declared.construct_kind != ConstructKind.MODULE
        }
        found: set[str] = set()
        pending = [bare_descriptor(base) for base in extended]
        while pending:
            type_ = pending.pop()
            if type_ in parents and type_ not in found:
                found.add(type_)
                pending.extend(parents[type_])
        return found

    def _class_bodies(
        self,
        module: str,
        paths: list[str],
        document_id: str,
        whole: Sequence[str] = (),
        functions: frozenset[str] = frozenset(),
    ) -> "_Bodies":
        """The bodies of `module`'s classes at `paths`, read by the scanner's own reader
        (`file_facts`) over the module with every function body left out and only the
        module-level names those classes use (`headers.header_body_tree`), as the type
        header's own facts (fact schema 12, task 9c review C2): each class's names, their
        writes and the calls its body makes, the module-level names it uses with theirs; each
        class's functions with their return types, and its class-statement keywords. No class
        symbol. The classes at `whole` keep their functions' bodies, read as a module class's:
        every method `symbol` (nested functions and lambdas among them) and the call sites,
        returns and field writes of those bodies. The others' methods stay unread. The module's own
        `functions` are read as a class's methods are."""
        table = self._core.table(module)
        assert table is not None
        source = table.source
        here = source.module
        owners = {type_symbol(Target(here, path)) for path in paths}
        full = frozenset(whole)
        read_owners = {type_symbol(Target(here, path)) for path in full}
        module_type = type_symbol(Target(here))
        tree, names = header_body_tree(
            table.tree, paths, self._core.index, here, full, self._called(table, functions)
        )
        context = FileContext(
            here,
            source.is_package,
            self._core.index,
            _prefix(source.provider),
            document_id,
            stub=source.types is not None or source.path.suffix == ".pyi",
        )
        with reading_inside(self._core):
            read = file_facts(tree, context, 1)
        bodies = {method_descriptor(owner, CLINIT, PY_SIGNATURE) for owner in owners}
        module_body = method_descriptor(module_type, CLINIT, PY_SIGNATURE)
        kept: list[Fact] = []
        methods: dict[str, list[HeaderMethod]] = {}
        hidden = _below_stubs(read.facts)
        keywords: dict[str, list[CallArgument] | None] = {}
        called: list[str] = []
        run: list[str] = []
        for fact in read.facts:
            if isinstance(fact, SymbolFact):
                bare = bare_descriptor(fact.symbol)
                holder = owner_of(bare)
                if bare in owners:
                    keywords[bare] = fact.keywords
                elif (
                    bare in bodies
                    or bare == module_body
                    or (holder in owners and fact.construct_kind == ConstructKind.FIELD)
                ):
                    kept.append(fact)
                    if holder in owners and fact.signature:
                        # The class a field is declared to hold gets a header, as a class
                        # the body calls does: a read of the field names it (ruling R28).
                        called.extend(written_symbols(fact.signature.returns))
                elif fact.construct_kind in _FUNCTIONS and (
                    holder in owners or (holder == module_type and method_name(bare) in functions)
                ):
                    name = method_name(bare)
                    if holder in read_owners:
                        kept.append(fact)
                        # A nested function or a lambda (`dispatch$inner`, `lambda$dispatch$0`)
                        # is no function of the class.
                        if "$" in name and CLINIT not in name:
                            continue
                    if fact.signature is not None:
                        # The class a function is written to return gets a header, as a
                        # declared field's does (R28): a call of it names it (`Iterator`, U1).
                        called.extend(written_symbols(fact.signature.returns))
                    if id(fact) not in hidden:
                        methods.setdefault(holder, []).append(_header_method(name, fact))
                elif (
                    holder == module_type
                    and fact.construct_kind == ConstructKind.FIELD
                    and bare[len(holder) :].removesuffix(".") in names
                ):
                    kept.append(fact)
            elif isinstance(fact, FieldWriteFact):
                writer = bare_descriptor(fact.written_by or "")
                if (
                    writer in bodies
                    or owner_of(writer) in read_owners
                    or (
                        writer == module_body
                        and bare_descriptor(fact.field)[len(module_type) :].removesuffix(".")
                        in names
                    )
                ):
                    kept.append(fact)
            elif isinstance(fact, CallSiteFact):
                caller = bare_descriptor(fact.caller)
                if caller in bodies or caller == module_body or owner_of(caller) in read_owners:
                    kept.append(fact)
                    target = fact.target
                    if fact.invoke_kind == "static" and target.owner and target.name:
                        candidate = member_type(target.owner, target.name)
                        if candidate is not None:
                            (called if caller in bodies else run).append(candidate)
            elif (
                isinstance(fact, MethodReturnFact)
                and owner_of(bare_descriptor(fact.method)) in read_owners
            ):
                kept.append(fact)
        kept.extend(self._members(table, paths, document_id, kept, methods))
        return _Bodies(kept, methods, keywords, list(dict.fromkeys(called)), run)

    @staticmethod
    def _members(
        table: Table,
        paths: list[str],
        document_id: str,
        kept: Iterable[Fact],
        methods: Mapping[str, list[HeaderMethod]],
    ) -> list[Fact]:
        """What the classes at `paths` hold that no fact of `kept` and no method says
        (`library_members.py`)."""
        known: dict[str, set[str]] = defaultdict(set)
        for fact in kept:
            if isinstance(fact, SymbolFact):
                bare = bare_descriptor(fact.symbol)
                known[owner_of(bare) or ""].add(member_name(bare))
        for owner, listed in methods.items():
            known[owner].update(method.name for method in listed)
        found: list[Fact] = []
        for path in paths:
            chain = None if table.classes is None else table.classes[0].get(path)
            if chain is None:
                continue
            owner = type_symbol(Target(table.source.module, path))
            body = statements_of(chain[-1].body, table.versions)
            prefix = _prefix(table.source.provider)
            found.extend(member_symbols(body, owner, prefix, document_id, known[owner]))
        return found

    def _called(self, table: Table, names: frozenset[str]) -> Mapping[int, ast.stmt]:
        """Each function of the module that `names` names, by the identity of its node, without
        its body. One that writes no return says the class its body builds (`built_class`), as
        the read of a call of it does."""
        found: dict[int, ast.stmt] = {}
        for node in statements_of(table.tree.body, table.versions):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or (
                node.name not in names
            ):
                continue
            stub = without_function_bodies(node)
            if node.returns is None and (built := built_class(node)) is not None:
                with reading_inside(self._core):
                    made = written_type(built, self._core.scope(table))
                if self._core.names_a_class(made.symbol):
                    stub.returns = built
            found[id(node)] = stub
        return found

    def _module_symbols(self, table: Table) -> dict[str, SymbolFact]:
        module = table.source.module
        if module not in self._symbols:
            source = table.source
            context = FileContext(
                module, source.is_package, self._core.index, _prefix(source.provider), ""
            )
            recording, self._core.recording = self._core.recording, False
            inside, self._core.inside = self._core.inside, True
            try:
                read = file_facts(table.tree, context, 1)
            finally:
                self._core.recording = recording
                self._core.inside = inside
            self._symbols[module] = {
                bare_descriptor(fact.symbol): fact
                for fact in read.facts
                if isinstance(fact, SymbolFact)
            }
        return self._symbols[module]


# -- the types the module refers to -------------------------------------------------------


def _prefix(provider: Provider) -> str:
    """The symbol prefix of a library module's facts: its distribution and version."""
    manager = NOT_APPLICABLE if provider.package == NOT_APPLICABLE else _PACKAGE_MANAGER
    return f"{PYTHON_SCHEME} {manager} {provider.package} {provider.version} "
