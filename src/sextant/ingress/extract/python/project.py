"""`ProjectHeaders` follows a name across the module's file headers, each read once (OI-324
part 2, round 1; user choice A, 2026-11-07).

A file's header is parsed once per scan, whichever files import it.

- **Defining symbols, as for a library:** a name another file re-exports (`from .order import
  Order` in `polar/models/__init__.py`) or aliases (`Logger = structlog.stdlib.BoundLogger`)
  is followed to where it is defined: a class of the module, or a library's defining symbol
  (`libraries.py`). Each answer is a pure function of the headers read, followed afresh per
  question, so it never depends on which file asked first.
- **Reuse (OI-325):** every header a file's reading consults is recorded among the questions
  that file asked the module index (`("header", module)`), and its answer is the header's
  digest: a re-read of another file's header that changes re-reads this one, and a change to
  that file's bodies alone does not.
"""

import ast
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from sextant.domain.facts import Parameter, TypeRef
from sextant.domain.symbols import (
    is_type_descriptor,
    without_type_marker,
)
from sextant.ingress.extract.python.class_hierarchy import Alias, ClassShape
from sextant.ingress.extract.python.declared_types import declared_parameters
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.module_header import (
    HeaderTypes,
    ModuleHeader,
    read_header,
    read_module,
)
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.own_sources import content_hash, type_file
from sextant.ingress.extract.python.project_types import ProjectTypes
from sextant.ingress.extract.python.typing_rules import TypeScope, type_symbol

# The question a file asks the module index for another file's header (`ModuleIndex.asked`).
HEADER = "header"


class ProjectHeaders:
    """The headers of the module's files, read lazily, each once per scan.

    `files` are the module's files by module path, with whether each is a package;
    `previous` each file's content hash and header digest from the previous scan, so a
    question about a file that did not change is answered without reading it."""

    def __init__(
        self,
        files: Mapping[str, tuple[Path, bool]],
        previous: Mapping[str, tuple[str, str]],
        plain: ModuleIndex,
        read: Callable[[ast.Module, str, TypeScope, bool], HeaderTypes],
    ) -> None:
        self._files = files
        self._previous = previous
        # The index a header is bound against: the module's paths and the libraries, with no
        # headers of its own, so one file's header never reads another's.
        self._plain = plain
        # `headers`' reader of a module body: its class shapes, declared returns,
        # attribute declarations, type aliases and the functions module-level names are
        # written from (handed in, as `headers` is the module that reads it).
        self._read = read
        self._headers: dict[str, ModuleHeader | None] = {}
        # Each module file by its type symbol (`replaceable_field`), built when first asked.
        self._by_symbol: dict[str, str] | None = None
        self._hashes: dict[str, str | None] = {}
        # The parameters each file's `def`s are written with, read when a call first asks.
        self._parameters: dict[str, dict[str, list[list[Parameter]]]] = {}
        # Each answer, with the modules whose headers it read.
        self._canonical: dict[str, tuple[str, frozenset[str]]] = {}
        self._starred_names: dict[str, tuple[tuple[str, ...], frozenset[str]]] = {}
        # The questions of the file being read (`ModuleIndex.asked`), set by the scan.
        self.asked: set[tuple[str, str]] | None = None
        # The type each header writes for a name, return or field (`project_types.py`).
        self._types = ProjectTypes(
            self.header, self.member, self.canonical, self.written_parameters, files, plain
        )

    # -- what a reading of another file consults ------------------------------------------

    def header(self, module: str) -> ModuleHeader | None:
        """`module`'s header, recorded as read by the file being read."""
        if module not in self._files:
            return None
        if self.asked is not None:
            self.asked.add((HEADER, module))
        if module not in self._headers:
            self._headers[module] = read_header(
                module, *self._files[module], self._plain, self._read
            )
        return self._headers[module]

    def written_parameters(self, module: str) -> Mapping[str, list[list[Parameter]]]:
        """The parameters `module`'s `def`s are written with (`declared_parameters`), read on
        their own: few calls ask, and a header held for the whole scan stays small. The header's
        digest covers them."""
        if self.header(module) is None:
            return {}
        if module not in self._parameters:
            path, is_package = self._files[module]
            found = read_module(module, path, is_package, self._plain)
            self._parameters[module] = (
                {}
                if found is None
                else declared_parameters(found[0].body, found[1], is_package=is_package)
            )
        return self._parameters[module]

    def member(
        self, module: str, name: str, seen: frozenset[tuple[str, str]] = frozenset()
    ) -> tuple[Target, ...] | None:
        """Where `module.name` is defined, through the module files' re-exports and aliases:
        a name `module` itself defines, a library's defining symbol, or the closed list where
        `module`'s branches bind it differently. None where `module` is no file of the module
        or does not bind `name` (a submodule, a star import): the path stays as written."""
        header = self.header(module)
        if header is None or (module, name) in seen:
            return None
        binding = header.names.get(name)
        if binding is None:
            return self._starred(module, header, name, seen)
        found: list[Target] = []
        for target in binding.targets:
            if target.module == module and target.member == name:
                # A class a call makes keeps saying so (`new_class`); every other own name is
                # followed by what it is bound to.
                found.append(
                    Target(module, name, "new_class")
                    if target.kind == "new_class"
                    else Target(module, name)
                )
            elif target.member is not None and "." not in target.member:
                deeper = self.member(target.module, target.member, seen | {(module, name)})
                reached = deeper or (Target(target.module, target.member),)
                if target.kind == "new_type":
                    # A `NewType` keeps saying it is one: a call of it is no construction.
                    reached = tuple(replace(one, kind="new_type") for one in reached)
                found.extend(reached)
            else:
                # A `NewType`, or a class a call makes, keeps saying it is one: a call of it
                # is no construction of a known class.
                kind = target.kind if target.kind in ("new_type", "new_class") else None
                found.append(Target(target.module, target.member, kind))
        return tuple(dict.fromkeys(found))

    def _starred(
        self, module: str, header: ModuleHeader, name: str, seen: frozenset[tuple[str, str]]
    ) -> tuple[Target, ...] | None:
        """Where `module.name` is defined when `module` binds `name` by no statement of its own
        but a `from m import *` may: Python's rule, the last star that takes the name winning.
        A star takes a name its source lists in `__all__`, else any without a leading `_`. A
        source that is no file of the module (a library) says nothing, so the name stays as
        written. Where a star in an arm of an `if` gives the name too, the closed list."""
        plain = self._starred_in(header.stars, module, name, seen)
        tested = [
            one
            for arm in header.tested_stars
            for one in self._starred_in(arm, module, name, seen) or ()
        ]
        return tuple(dict.fromkeys((*(plain or ()), *tested))) if tested else plain

    def _starred_in(
        self, bases: tuple[str, ...], module: str, name: str, seen: frozenset[tuple[str, str]]
    ) -> tuple[Target, ...] | None:
        """`_starred`, for the stars of one run of statements: the last that takes the name."""
        for base in reversed(bases):
            source = self.header(base)
            if source is None:
                continue
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            found = self.member(base, name, seen | {(module, name)})
            if found is not None:
                return found
        return None

    def plain_starred(self, module: str, name: str) -> tuple[Target, ...] | None:
        """Where the `name` is defined that `module` takes by a star no test is over."""
        header = self.header(module)
        if header is None or name in header.names:
            return None
        return self._starred_in(header.stars, module, name, frozenset())

    def star_holder(self, module: str, name: str, seen: frozenset[str] = frozenset()) -> str | None:
        """The module whose own name holds the `name` that `module` takes by a star alone,
        where a star under a test gives it: `module` where the star is its own, else the
        first such module on the chain of stars no test is over. None where no star under
        a test gives the name."""
        header = self.header(module)
        if header is None or module in seen or name in header.names:
            return None
        if any(self._starred_in(arm, module, name, frozenset()) for arm in header.tested_stars):
            return module
        for base in reversed(header.stars):
            source = self.header(base)
            if source is None:
                continue
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            if name in source.names or name in self.starred_names(base):
                return self.star_holder(base, name, seen | {module})
        return None

    def star_binds(self, module: str, name: str) -> Target | None:
        """The name a star of `module` that no test is over binds `name` to, where a star
        under a test gives the source the name (`star_holder`); None where none does."""
        header = self.header(module)
        for base in reversed(header.stars if header is not None else ()):
            source = self.header(base)
            if source is None:
                continue
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            if name in source.names or name in self.starred_names(base):
                holder = self.star_holder(base, name)
                return None if holder is None else Target(holder, name)
        return None

    def star_arms(self, module: str) -> tuple[tuple[str, ...], ...]:
        """`ModuleHeader.tested_stars` of `module`."""
        header = self.header(module)
        return () if header is None else header.tested_stars

    def arm_gives(self, module: str, arm: int) -> dict[str, Target]:
        """What the stars of one arm (`star_arms`) bind in `module`, by name: each variable
        the last star of the arm that takes it gives, and no statement of `module` binds, to
        the name a read of it reads: the source's own name where its statements write it
        more than once or a star under a test gives it, else where it is defined."""
        header = self.header(module)
        if header is None:
            return {}
        givers: dict[str, str] = {}
        for base in header.tested_stars[arm]:
            source = self.header(base)
            if source is None:
                continue
            for name in {*source.names, *self.starred_names(base)} - set(header.names):
                if name in source.exports if source.exports is not None else name[:1] != "_":
                    givers[name] = base
        found: dict[str, Target] = {}
        for name, base in sorted(givers.items()):
            if not self.names_a_variable(base, name):
                continue
            holder = self.star_holder(base, name)
            defined = self.member(base, name) or ()
            if holder is not None:
                found[name] = Target(holder, name)
            elif len(defined) == 1:
                found[name] = defined[0]
            else:
                # The source binds the name on several statements: its own name holds them.
                found[name] = Target(base, name)
        return found

    def star_giver(self, module: str, name: str) -> str | None:
        """The module whose own statements bind the `name` that `module` takes by a star
        alone: the last star that takes it (`_starred`'s rule). None where that source takes
        the name by a star of its own, or no read star gives it."""
        header = self.header(module)
        for base in reversed(header.stars if header is not None else ()):
            source = self.header(base)
            if source is None:
                continue
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            if name in source.names:
                return base
            if name in self.starred_names(base):
                return None
        return None

    def starred_names(self, module: str, seen: frozenset[str] = frozenset()) -> tuple[str, ...]:
        """The names `module` binds by a `from m import *` the header reads and by no
        statement of its own, sorted: each name a source binds or takes by a star of its own,
        that the star takes (`_starred`'s rule)."""
        if seen:
            return self._starred_names_of(module, seen)
        cached = self._starred_names.get(module)
        if cached is not None:
            # The headers its answer read are read again by every file that asks.
            if self.asked is not None:
                self.asked.update((HEADER, base) for base in cached[1])
            return cached[0]
        outer, self.asked = self.asked, set()
        try:
            found = self._starred_names_of(module, seen)
        finally:
            consulted, self.asked = self.asked, outer
        self._starred_names[module] = (found, frozenset(base for _, base in consulted))
        if self.asked is not None:
            self.asked.update(consulted)
        return found

    def _starred_names_of(self, module: str, seen: frozenset[str]) -> tuple[str, ...]:
        header = self.header(module)
        if header is None or module in seen:
            return ()
        found: set[str] = set()
        for base in (*header.stars, *(base for arm in header.tested_stars for base in arm)):
            source = self.header(base)
            if source is None:
                continue
            held = {*source.names, *self.starred_names(base, seen | {module})}
            found |= {
                name
                for name in held
                if (name in source.exports if source.exports is not None else name[:1] != "_")
            }
        return tuple(sorted(found - set(header.names)))

    def star_may_rebind(self, module: str, name: str, seen: frozenset[str] = frozenset()) -> bool:
        """Whether a `from m import *` of `module` may bind `name`, beside what the module's
        own statements bind it to: a star whose source is read and binds the name, and a star
        whose source is not read (a library, a file that is absent, a star inside an `if` or
        a `try`). A name the module body assigns after its last star (`settled`) is the
        module's own: no star the header reads replaces it. The other order, a write and
        then a star that binds the name, is not read as the star's value (OI-565): the name
        then has no one value this reading can state."""
        header = self.header(module)
        if header is None or module in seen:
            return False
        if header.stars_unread:
            return True
        if name in header.settled:
            return False
        for base in header.stars:
            source = self.header(base)
            if source is None:
                return True
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            if name in source.names or self.star_may_rebind(base, name, seen | {module}):
                return True
        return False

    def replaceable(self, module: str, name: str, seen: frozenset[str] = frozenset()) -> bool:
        """Whether a star import can give `module.name` another value than the one a write of
        it states (ruling R10 of 2026-11-25, `field_write.replaceable`). A name the module's
        own statements bind: where a star may bind it too (`star_may_rebind`). A name the
        module takes by a star alone (`starred_names`, the last star that gives it, as
        `_starred` reads it): where a star of the module is not read, or the name is
        replaceable in the module that gives it."""
        header = self.header(module)
        if header is None or module in seen:
            return False
        if name in header.names:
            return self.star_may_rebind(module, name)
        if header.stars_unread or any(self.header(base) is None for base in header.stars):
            return True
        for base in reversed(header.stars):
            source = self.header(base)
            assert source is not None
            if name not in source.exports if source.exports is not None else name.startswith("_"):
                continue
            if name in source.names or name in self.starred_names(base):
                return self.replaceable(base, name, seen | {module})
        return False

    def replaceable_field(self, owner: str, name: str) -> bool:
        """`replaceable`, for the name `name` of the module file whose type symbol is `owner`;
        false for any other owner (a class)."""
        if self._by_symbol is None:
            self._by_symbol = {type_symbol(Target(module)): module for module in self._files}
        module = self._by_symbol.get(owner)
        return module is not None and self.replaceable(module, name)

    def replaced_star(self, module: str, name: str, defined: tuple[Target, ...]) -> bool:
        """Whether `module.name`, defined at `defined` (`member`), is a variable `module` takes
        by a star import alone and another star import can replace (`replaceable`): a read of
        it is then a read of `module`'s own name, never of the name where it is defined."""
        header = self.header(module)
        if self.star_holder(module, name) is not None and self.names_a_variable(module, name):
            # A star under a test gives the name: the module's own name holds each write.
            return True
        return (
            header is not None
            and name not in header.names
            and len(defined) == 1
            and defined[0].member is not None
            and self.replaceable(module, name)
            and self.names_a_variable(defined[0].module, defined[0].member)
        )

    def names_a_value(self, module: str, name: str) -> bool:
        """Whether `module.name`, followed to where it is defined, is bound to a value, a
        function or a type alias rather than a class (`SaveFixture = Callable[...]`): such a
        name, written as a type in another file, names no class there."""
        return self._bound_to(module, name, ("variable", "function", "type_alias", "new_class"))

    def names_a_variable(self, module: str, name: str) -> bool:
        """Whether `module.name`, followed to where it is defined, is bound to a variable on
        every statement: an import of it binds the importing module's name to that value."""
        return self._bound_to(module, name, ("variable",))

    def _bound_to(self, module: str, name: str, kinds: tuple[str, ...]) -> bool:
        defined = self.member(module, name)
        if not defined:
            return False
        for target in defined:
            header = self.header(target.module) if target.member is not None else None
            if header is None:
                return False
            binding = header.names.get(target.member or "")
            if binding is None or any(
                own.kind not in kinds for own in binding.targets if own.module == target.module
            ):
                return False
            if not any(own.module == target.module for own in binding.targets):
                return False
        return True

    def canonical(self, symbol: str) -> str:
        """A type symbol written by import path, as the class it is defined as: a class a
        module file re-exports is that file's class (`polar/models/Order#` is
        `polar/models/order/Order#`), a library one its defining symbol. Unchanged where it is
        already, or where the path cannot be followed."""
        cached = self._canonical.get(symbol)
        if cached is not None:
            # The headers its answer read are read again by every file that asks.
            if self.asked is not None:
                self.asked.update((HEADER, module) for module in cached[1])
            return cached[0]
        outer, self.asked = self.asked, set()
        try:
            found = self._follow(symbol)
        finally:
            consulted, self.asked = self.asked, outer
        self._canonical[symbol] = (found, frozenset(module for _, module in consulted))
        if self.asked is not None:
            self.asked.update(consulted)
        return found

    def _follow(self, symbol: str) -> str:
        found = symbol
        path = without_type_marker(symbol)
        module, _, member = path.rpartition("/")
        if (
            is_type_descriptor(symbol)
            and "$" not in member
            and path not in self._files
            and module in self._files
        ):
            header = self.header(module)
            if header is not None and symbol not in header.classes:
                targets = self.member(module, member)
                if targets is not None and len(targets) == 1 and targets[0].member is not None:
                    found = type_symbol(targets[0])
        return found

    def shape_of(self, symbol: str) -> ClassShape | None:
        return self._types.shape_of(symbol)

    def returns(self, descriptor: str) -> TypeRef | None:
        return self._types.returns(descriptor)

    def parameters(self, descriptor: str) -> list[list[Parameter]]:
        return self._types.parameters(descriptor)

    def field(self, field: str) -> TypeRef | None:
        return self._types.field(field)

    def class_field(self, field: str) -> TypeRef | None:
        return self._types.class_field(field)

    def names_an_alias(self, module: str, name: str) -> bool:
        return self._types.names_an_alias(module, name)

    def alias(self, module: str, name: str) -> Alias | None:
        return self._types.alias(module, name)

    def binds_class(self, module: str, name: str) -> bool:
        return self._types.binds_class(module, name)

    def class_object(self, module: str, name: str) -> str | None:
        return self._types.class_object(module, name)

    def variable_class(self, module: str, name: str) -> str | None:
        return self._types.variable_class(module, name)

    def digest(self, module: str) -> str | None:
        """The digest of `module`'s header, for the reuse key: the previous scan's where the
        file's content is the same, else read now. None where `module` is no readable file."""
        entry = self._files.get(module)
        if entry is None:
            return None
        if module not in self._hashes:
            try:
                content = entry[0].read_bytes()
            except OSError:
                content = None
            self._hashes[module] = (
                None if content is None else content_hash(content, type_file(entry[0]))
            )
        previous = self._previous.get(module)
        if previous is not None and previous[0] == self._hashes[module]:
            return previous[1]
        if module not in self._headers:
            self._headers[module] = read_header(
                module, *self._files[module], self._plain, self._read
            )
        built = self._headers[module]
        return None if built is None else built.digest
