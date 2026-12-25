"""`LibraryCore` names what the library collaborators ask of the one `Libraries` object."""

import ast
from typing import Protocol

from sextant.ingress.extract.python.class_hierarchy import ClassShape, Hierarchy
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.library_tables import Table
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.typing_rules import TypeScope


class LibraryCore(Protocol):
    """What the library collaborators ask of the one `Libraries` object."""

    inside: bool
    recording: bool
    index: ModuleIndex
    hierarchy: Hierarchy

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None: ...

    def shape_of(self, symbol: str) -> ClassShape | None: ...

    def table(self, module: str) -> Table | None: ...

    def scope(self, table: Table) -> TypeScope: ...

    def defining(
        self, module: str, name: str, seen: set[tuple[str, str]]
    ) -> tuple[Target, ...]: ...

    def assigned(self, target: Target) -> tuple[ast.expr, TypeScope] | None: ...

    def names_a_class(self, symbol: str) -> bool: ...
