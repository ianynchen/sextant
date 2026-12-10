"""Holds the state of one reading of a file, which the jobs that read its bodies share.

Each job is a class of its own module, which the reader builds (`Statements`, `Expressions`,
`CallSites`, ...) and which reaches the other jobs through it. Together they write the calls,
values and returns of every body as D00 facts (spec 2026-11-06 §3a, "Flow inside one function",
"Calls whose owner is not known", "Decorators"), as follows.

Every body is read: a module body and a class body (their `<clinit>`), a function, a nested
function and a `lambda`. Each call is a `call_site` with the same meaning the JVM extractor
gives it (D00 §5):
- `invoke_kind` is `static` for a function, `virtual` for a call on an object and `special`
  for a constructor (`<init>`) and for `super().m()`;
- a call on a value whose type this file does not write names its receiver's value id and
  leaves the owner to the resolver;
- `receiver` and `result` are value ids, one counter per method, and an argument a call
  produced carries that call's `result` as its `source`.

Values are D00 §5's argument grammar:
- an f-string, or `+` with a string literal, is `concat`: the template, with `{}` for each
  value, and a `dynamic` site `builtins/str#format` whose arguments fill the holes;
- a list or a tuple is `array`, a function is `lambda`, a parameter is `parameter`;
- `a if c else b` and `a or b` are `merge`;
- `await x` is the value of `x`;
- a constructed object is `instance`, whose `source` is the constructor's receiver.

Arguments are written as the call writes them (ruling R27): the positional ones in order, an
unpacked sequence among them marked `keyword: "*"`, then each keyword one with its name in
`keyword` (`**` for an unpacked mapping). The resolver binds them to parameters.

A local name holds the last value written to it on this path. Where two paths join with
different values, the name is a `merge` of them, as a JVM frame slot two branches wrote; it
is `unresolved` where a path does not set it or sets a value not followed. Every path that
reaches the join counts: a loop's `continue`s and `break`s, and the values an exception may
leave a `try` or a swallowing `with` with. Each call's place in its body's control flow (D00 §5
rule 9) is read by `flow.py`, which the statements below drive.

Every `return` is a `method_return`, plus the implicit `return None` where the end of the
body is reachable. A generator returns a generator object, so its one `method_return` is
`unresolved`; each `yield` it makes is a `method_return` of its own marked `yielded`, the value
yielded (a bare `yield` yields `None`), numbered among the body's returns before the generator
object's (plan 2026-11-08 N10). `yield from` hands on another iterator's values one by one and
is no value here. An `@overload` stub, and an abstract or `Protocol` method whose body is only
`...`, `pass` or a docstring, has no body and no `method_return` (spec §3b).

`self.x = …` and `C.x = …` are `field_write`s. A write to an attribute of another object is
not written: `field_write` has no key for its receiver.

A call's owner is the type the code writes for its receiver (design
2026-11-06-reading-decorators §3b), with `declared` evidence as every written type:
- a library call's result has the class its written signature returns (`libraries.py`), and
  calling a result written `Callable[[P, ...], R]` gives `R`, where a type variable in `R`
  takes the type of the argument that fills it (`click.group()` applied to `cli` is a
  `Group`). Where `R` is still not a class, the result has no type;
- a library method whose written return holds a type variable gives the type the receiver's
  type arguments, the class's own written bases (a class of this file among them) or the
  arguments fill it with (OI-324, `libraries.py`); a method a class of this file defines
  has a body, which the resolver follows, so its own signature is not read here;
- `for x in xs` is `xs.__iter__()`, then `__next__()` on the iterator before each pass,
  each a call site, as javac writes `iterator()` and `next()` for a for-each loop
  (`__aiter__` and `__anext__` for `async for`, whose step is awaited); a comprehension's
  `for` is the same. A tuple target takes a `tuple[A, B]` apart by position; `xs[i]` is
  `xs.__getitem__(i)`. Subscripting a class or a typing form makes a type, not an item
  read, and is not a call here;
- a module-level name has the type of the values written to it in its file: one class (or
  one callable) where every write gives it, read anywhere in the file. Two classes are a closed
  list, and a write whose type is not known (a loop, an import, `global`) gives none: the
  owner is then left to the resolver. A write from another file is not seen.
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
