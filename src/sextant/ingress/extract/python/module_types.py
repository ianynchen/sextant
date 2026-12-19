"""Keeps the type every write in the file gives a module-level name.

A module-level name has the type of the values written to it in its file: one class (or
one callable) where every write gives it, read anywhere in the file. Two classes are a closed
list, and a write whose type is not known (a loop, an import, `global`) gives none: the
owner is then left to the resolver. A write from another file is not seen.
"""

from typing import TYPE_CHECKING

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import member_name, owner_of
from sextant.ingress.extract.python.class_objects import TYPE_OF, class_of, type_of
from sextant.ingress.extract.python.frames import ModuleType, Scope, known_type
from sextant.ingress.extract.python.imports import Target
from sextant.ingress.extract.python.typing_rules import type_symbol

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader


class ModuleTypes:
    """Keeps the type of each module-level name one reading of a file writes."""

    def __init__(
        self, reader: "BodyReader", rebound: set[str], module_types: dict[str, ModuleType] | None
    ) -> None:
        self._reader = reader
        self._state = reader.state
        # The module-level names some statement binds to a value that is not read as a write
        # (a loop, an import, `global`): their writes are not all known, so they have no type.
        self._rebound = rebound
        # The type of each module-level name, a class or a callable, by every write to it in
        # this file, as the previous reading of the file found them (`structure.file_facts`).
        # None on a first reading, which answers from the writes read so far and is kept only
        # where every answer it gave is the one all the file's writes give.
        self._module_types = module_types
        # Each module-level name's writes in this reading: the type of each value, None where
        # it is not known.
        self._module_writes: dict[str, list[ModuleType | None]] = {}
        # Each module-level name this reading asked about, with every answer it gave.
        self.consulted: dict[str, list[ModuleType | None]] = {}

    def module_type(self, target: Target) -> "ModuleType | None":
        """The type every write in this file gives the module-level name `target`, where
        it is one of this file's own names; None for any other target."""
        if (
            target.module != self._state.context.here
            or target.member is None
            or "." in target.member
            or target.kind not in ("variable", "function")
        ):
            return None
        return self.module_answer(target.member)

    def module_answer(self, name: str) -> "ModuleType | None":
        """The type of this file's module-level `name`, as this reading answers it, and
        recorded as asked."""
        if self._module_types is not None:
            answer = self._module_types.get(name)
        else:
            answer = self._one_type(name, self._module_writes.get(name, []))
        answers = self.consulted.setdefault(name, [])
        if answer not in answers:
            answers.append(answer)
        return answer

    def module_write(self, name: str, value: CallArgument, scope: Scope) -> None:
        """A module-level name written in this file, with the type of the value. A value
        read from another module-level name of this file (`alias = module`) has that name's
        type, settled by the same readings."""
        typed = type_of(value, scope)
        known = known_type(value, scope)
        if isinstance(typed, str) and known is not None and known.symbol == typed:
            # A generic instance keeps its type arguments (`_lru_cache_wrapper[Session]`): a
            # call on the name fills the class's type variables with them.
            typed = known if known.arguments else typed
        if typed is None and value.kind == "unresolved" and value.source is not None:
            # A call of a `def` that declares `-> X` gives an `X` (OI-444).
            typed = class_of(scope.body.declared.get(value.source))
        if typed is None and value.kind == "field" and value.symbol is not None:
            read = str(value.symbol)
            if owner_of(read) == type_symbol(Target(self._state.context.here)):
                typed = self.module_answer(member_name(read))
        self._module_writes.setdefault(name, []).append(typed)

    def _one_type(self, name: str, written: list["ModuleType | None"]) -> "ModuleType | None":
        """The one type every write gives; None where there is none, where a write's type
        is not known, or where writes give two (a closed list is never narrowed). Writes of
        one class with other type arguments (`[User()]` and `[]`) give that class."""
        if name in self._rebound or not written or written[0] is None:
            return None
        if all(t == written[0] for t in written):
            return written[0]
        names = [t.symbol if isinstance(t, TypeRef) and t.symbol != TYPE_OF else t for t in written]
        first = names[0]
        return first if isinstance(first, str) and all(n == first for n in names) else None

    def collect(self) -> dict[str, "ModuleType"]:
        """Each module-level name whose every write in this reading gives one type."""
        found: dict[str, ModuleType] = {}
        for name, written in self._module_writes.items():
            typed = self._one_type(name, written)
            if typed is not None:
                found[name] = typed
        return found

    def written_names(self) -> list[str]:
        """The module-level names this reading saw written."""
        return list(self._module_writes)

    def agrees(self, found: dict[str, "ModuleType"]) -> bool:
        """Whether every answer this reading gave is the type all the file's writes give."""
        return all(
            answer == found.get(name)
            for name, answers in self.consulted.items()
            for answer in answers
        )
