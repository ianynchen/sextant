"""Holds the state of one reading of a file, which the jobs that read its bodies share.

Each job is a class of its own module, which the reader builds (`Statements`, `Expressions`,
`CallSites`, ...) and which reaches the other jobs through it. Together they write the calls,
values and returns of every body as D00 facts (spec 2026-11-06 §3a, "Flow inside one function",
"Calls whose owner is not known", "Decorators"). The rules each job applies are in its own module.

What the reader holds is what several jobs write or read: the facts written so far, the counters
of each method, and what the file declares. What one job alone needs is kept by that job.
"""

import ast
from collections.abc import Iterable

from sextant.domain.facts import CallArgument, TypeRef
from sextant.ingress.extract.python.awaits import Awaits
from sextant.ingress.extract.python.body_imports import BodyImports
from sextant.ingress.extract.python.branches import Branches
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import Callee, FileContext
from sextant.ingress.extract.python.class_hierarchy import Hierarchy
from sextant.ingress.extract.python.containers import Containers
from sextant.ingress.extract.python.declarations import Declarations
from sextant.ingress.extract.python.expressions import Expressions
from sextant.ingress.extract.python.frames import ModuleType, Scope
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.function_declarations import FunctionDeclarations
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.statements import Statements
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.written_returns import WrittenReturns


class BodyReader:
    """Holds the state of one reading of a file (`state`), and is its `Reading`. Every
    collaborator is built here, once per reading, so what one keeps has the same scope."""

    def __init__(
        self,
        context: FileContext,
        rebound: set[str],
        module_types: dict[str, ModuleType] | None,
    ) -> None:
        self.state = FileState(context)
        self.declarations = Declarations(self)
        self.functions = FunctionDeclarations(self)
        self.state.hierarchy = Hierarchy(self.declarations.shape_or_none)
        self.module_types = ModuleTypes(self, rebound, module_types)
        self.returns = WrittenReturns(self)
        self.awaits = Awaits(self)
        self.protocols = Protocols(self)
        self.containers = Containers(self)
        self.guards = Guards(self)
        self.imports = BodyImports(self)
        self.stores = Stores(self)
        self.branches = Branches(self)
        self.bodies = FunctionBodies(self)
        self.calls = CallSites(self)
        self.callees = Callees(self)
        self.names = Names(self)
        self.statements = Statements(self)
        self.expressions = Expressions(self)
        self.narrowing = Narrowing(
            self.names.targets,
            self.names.is_self,
            lambda symbol: self.state.hierarchy.order(symbol),
        )

    def value(self, node: ast.expr, scope: Scope) -> CallArgument:
        return self.expressions.value(node, scope)

    def read(self, body: Iterable[ast.stmt], scope: Scope) -> None:
        self.statements.read(body, scope)

    def invoke(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool = False,
        types: list[TypeRef | None] | None = None,
    ) -> CallArgument:
        return self.calls.invoke(callee, arguments, scope, unpacked=unpacked, types=types)
