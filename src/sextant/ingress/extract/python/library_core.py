"""`LibraryCore` names what the library collaborators ask of the one `Libraries` object."""

from typing import Protocol

from sextant.ingress.extract.python.generic_classes import ClassShape, Hierarchy
from sextant.ingress.extract.python.imports import ModuleIndex, Target
from sextant.ingress.extract.python.library_tables import _Table
from sextant.ingress.extract.python.typing_rules import TypeScope


class LibraryCore(Protocol):
    """What the library collaborators ask of the one `Libraries` object."""

    _inside: bool
    _recording: bool
    _index: ModuleIndex
    hierarchy: Hierarchy

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None: ...

    def shape_of(self, symbol: str) -> ClassShape | None: ...

    def _table(self, module: str) -> _Table | None: ...

    def _scope(self, table: _Table) -> TypeScope: ...

    def _defining(
        self, module: str, name: str, seen: set[tuple[str, str]]
    ) -> tuple[Target, ...]: ...

    def _names_a_class(self, symbol: str) -> bool: ...
