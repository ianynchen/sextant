"""Holds the state of one reading of a file, which the jobs that read its bodies share.

Each job is a class of its own module, which the reader builds (`Statements`, `Expressions`,
`CallSites`, ...) and which reaches the other jobs through it. Together they write the calls,
values and returns of every body as D00 facts (spec 2026-11-06 §3a, "Flow inside one function",
"Calls whose owner is not known", "Decorators"). The rules each job applies are in its own module.

What the reader holds is what several jobs write or read: the facts written so far, the counters
of each method, and what the file declares. What one job alone needs is kept by that job.
"""

from sextant.domain.facts import CallArgument, Fact, TypeRef
from sextant.ingress.extract.python.awaits import Awaits
from sextant.ingress.extract.python.body_imports import BodyImports
from sextant.ingress.extract.python.branches import Branches
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import FileContext
from sextant.ingress.extract.python.containers import Containers
from sextant.ingress.extract.python.declarations import Declarations
from sextant.ingress.extract.python.expressions import Expressions
from sextant.ingress.extract.python.frames import Body, ModuleType
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.generic_classes import ClassShape, Hierarchy
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.statements import Statements
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.written_returns import WrittenReturns


class BodyReader:
    """Holds the state of one reading of a file. Every collaborator is built here, once per
    reading, so what one keeps has the same scope."""

    def __init__(
        self,
        context: FileContext,
        rebound: set[str],
        module_types: dict[str, ModuleType] | None,
    ) -> None:
        self.context = context
        self.facts: list[Fact] = []
        # A nested function's or a lambda's bare descriptor, to its owner and name.
        self.methods: dict[str, tuple[str, str]] = {}
        # One counter set per method symbol: a name defined twice is one method with two
        # bodies, whose call ordinals, value ids and returns continue across both.
        self._counters: dict[str, Body] = {}
        # The module-level names of this file the body last wrote as a list, each with the
        # elements it holds at the line being read, where the body has written it in order;
        # None where it has no one value (`Stores.in_order`).
        self.lists: dict[str, list[CallArgument] | None] = {}
        # The parts of an augmented element store's target, already read, by node id: the store
        # takes the object and the index its read took (`Statements._augmented`).
        self.read_once: dict[int, CallArgument] = {}
        # The statements of a class body's arm that never runs (`if TYPE_CHECKING:`), by id.
        self.never_runs: set[int] = set()
        # Each comparison whose read carries `compared_with`, to that read's ordinal.
        self.compared: dict[int, int] = {}
        # Set while a guard's dotted reads are typed again (`Guards._fields`): reading them
        # writes no call.
        self.rereading = False
        # The return type each function and method of this file declares, by bare descriptor,
        # type variables kept (`own_return_type`); a name defined twice with two different
        # declared returns has none.
        self.own_returns: dict[str, TypeRef] = {}
        # The type each class of this file declares for an attribute in its body (`client:
        # HttpClient`, PEP 526), by bare field symbol (`app/m/C#client.`).
        self.own_fields: dict[str, TypeRef] = {}
        # The type parameters, written bases and members of each class this file defines, and
        # the lookup orders they and the libraries' classes give (`generic_classes.Hierarchy`).
        self.local_classes: dict[str, ClassShape] = {}
        self.declarations = Declarations(self)
        self.hierarchy = Hierarchy(self.declarations.shape_or_none)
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
            self.names.targets, self.names.is_self, lambda symbol: self.hierarchy.order(symbol)
        )

    def body(self, caller: str) -> Body:
        """The counters of the method `caller`, the same ones each time it is asked for."""
        return self._counters.setdefault(caller, Body(caller))

    def full(self, descriptor: str) -> str:
        """The whole symbol of a bare descriptor of this file."""
        return self.context.prefix + descriptor
