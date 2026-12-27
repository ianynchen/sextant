"""Holds the state of one reading of a file, which the jobs that read its bodies share.

Each job is a class of its own module, which the reader builds from the bottom up
(`ModuleTypes`, ..., `Statements`). A job takes `reading.FileState` (what several jobs write or
read: the facts written so far, the counters of each method, what the file declares), the
`reading.Reading` (the three recursions: `value`, `read`, `invoke`), and by name the jobs it
uses. No job holds the reader. Together they write the calls, values and returns of every body
as D00 facts (spec 2026-11-06 §3a, "Flow inside one function", "Calls whose owner is not known",
"Decorators"). The rules each job applies are in its own module. What one job alone needs is
kept by that job.
"""

import ast
from collections.abc import Iterable
from weakref import proxy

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
from sextant.ingress.extract.python.expressions import ExpressionJobs, Expressions
from sextant.ingress.extract.python.frames import ModuleType, Scope
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.function_declarations import FunctionDeclarations
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.place_types import PlaceTypes
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.statements import StatementJobs, Statements
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.written_attributes import WrittenAttributes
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
        state = self.state = FileState(context)
        # The jobs hold this reader weakly, so a dropped reader is freed at once, not by the
        # cycle collector. The jobs stay in one circle (`state.hierarchy` holds
        # `declarations.shape_or_none`), which the collector frees, as before part 6.
        reading: Reading = proxy(self)
        # Each job is built after the jobs it takes, and takes this reader as its `Reading`.
        self.module_types = ModuleTypes(state, rebound, module_types)
        self.returns = WrittenReturns(state)
        self.attributes = WrittenAttributes(state, self.returns)
        self.names = Names(state, self.module_types, self.returns)
        self.callees = Callees(
            state, reading, self.module_types, self.returns, self.attributes, self.names
        )
        self.awaits = Awaits(state, reading, self.returns, self.names, self.callees)
        self.protocols = Protocols(reading, self.names, self.callees, self.awaits)
        self.stores = Stores(
            state, reading, self.names, self.protocols, self.returns, self.attributes
        )
        self.narrowing = Narrowing(
            self.names.targets, self.names.is_self, lambda symbol: state.hierarchy.order(symbol)
        )
        self.guards = Guards(state, reading, self.names, self.narrowing)
        self.containers = Containers(
            state,
            reading,
            self.module_types,
            self.names,
            self.protocols,
            self.stores,
            self.guards,
            self.narrowing,
        )
        self.calls = CallSites(
            state,
            reading,
            self.returns,
            self.names,
            self.callees,
            self.protocols,
            self.stores,
            PlaceTypes(state, self.returns, self.attributes),
        )
        self.branches = Branches(reading, self.protocols, self.stores)
        self.imports = BodyImports(state, self.stores)
        self.bodies = FunctionBodies(state, reading, self.names, self.protocols, self.stores)
        self.functions = FunctionDeclarations(
            state, self.module_types, self.stores, self.calls, self.bodies
        )
        self.declarations = Declarations(
            state, reading, self.module_types, self.protocols, self.stores, self.calls, self.bodies
        )
        state.hierarchy = Hierarchy(self.declarations.shape_or_none)
        self.expressions = Expressions(
            state,
            ExpressionJobs(
                self.attributes,
                self.names,
                self.callees,
                self.awaits,
                self.protocols,
                self.stores,
                self.containers,
                self.guards,
                self.calls,
                self.bodies,
                self.narrowing,
            ),
        )
        self.statements = Statements(
            state,
            reading,
            StatementJobs(
                self.callees,
                self.protocols,
                self.stores,
                self.guards,
                self.branches,
                self.imports,
                self.bodies,
                self.functions,
                self.declarations,
                self.narrowing,
            ),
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
