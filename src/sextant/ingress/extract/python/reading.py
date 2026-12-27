"""What the jobs of one reading of a file share, and the three entries of its recursion.

Reading Python is recursive: a statement holds expressions, and an expression can hold a body.
Each job of the body reader takes `Reading` for that recursion, `FileState` for what several jobs
write or read, and by name the jobs it uses (SEXTANT-603, part 6). No job takes the whole reader.
"""

import ast
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    CallArgument,
    Fact,
    Parameter,
    Signature,
    SymbolFact,
    TypeParameter,
    TypeRef,
)
from sextant.ingress.extract.python.calls import Callee, FileContext
from sextant.ingress.extract.python.class_hierarchy import ClassShape, Hierarchy, completed
from sextant.ingress.extract.python.constructed_attributes import Construction
from sextant.ingress.extract.python.frames import Body, Scope


class Reading(Protocol):
    """The three entries a job calls back into: an expression, a block, a call."""

    def value(self, node: ast.expr, scope: Scope) -> CallArgument:
        """One value as D00 §5's argument grammar, writing every call in it."""
        ...

    def read(self, body: Iterable[ast.stmt], scope: Scope) -> None:
        """Read one block's statements in order."""
        ...

    def invoke(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool = False,
        types: list[TypeRef | None] | None = None,
    ) -> CallArgument:
        """Write the call; the value it gives."""
        ...


# The keys of a dict, each with the keys of the dict it holds, None where it holds none.
type Keys = dict[str, Keys | None]


@dataclass(slots=True)
class FileState:
    """What several jobs of one reading write or read: the facts written so far, the counters
    of each method, and what the file declares. A reading has its own, and a job reads it each
    time, because a read replaces some of it (`Declarations.module`, `Guards`)."""

    context: FileContext
    facts: list[Fact] = field(default_factory=list)
    # A nested function's or a lambda's bare descriptor, to its owner and name.
    methods: dict[str, tuple[str, str]] = field(default_factory=dict)
    # The module-level names of this file the body last wrote as a list, each with the
    # elements it holds at the line being read, where the body has written it in order;
    # None where it has no one value (`Stores.in_order`).
    lists: dict[str, list[CallArgument] | None] = field(default_factory=dict)
    # The module-level names of this file the body wrote, each with the keys it holds so far
    # where one write in straight-line code made it a dict, else None (`Stores.entry_added`).
    maps: dict[str, Keys | None] = field(default_factory=dict)
    # The parts of an augmented element store's target, already read, by node id: the store
    # takes the object and the index its read took (`Statements._augmented`).
    read_once: dict[int, CallArgument] = field(default_factory=dict)
    # The statements of a class body's arm that never runs (`if TYPE_CHECKING:`), by id.
    never_runs: set[int] = field(default_factory=set)
    # Each comparison whose read carries `compared_to`, to that read's value.
    compared: dict[int, CallArgument] = field(default_factory=dict)
    # Set while a guard's dotted reads are typed again (`Guards._fields`): reading them
    # writes no call.
    rereading: bool = False
    # The return type each function and method of this file declares, by bare descriptor,
    # type variables kept (`own_return_type`); a name defined twice with two different
    # declared returns has none.
    own_returns: dict[str, TypeRef] = field(default_factory=dict)
    # The type each class of this file declares for an attribute in its body (`client:
    # HttpClient`, PEP 526), by bare field symbol (`app/m/C#client.`).
    own_fields: dict[str, TypeRef] = field(default_factory=dict)
    # The parameters of each `def` of this file, by bare descriptor, one list per overload:
    # read when a call first asks (`place_types`).
    own_parameters: Callable[[], Mapping[str, Sequence[Sequence[Parameter]]]] = dict
    # The type each `lambda` and each construction is expected to be by the place it is
    # written in, by node id (`place_types.expect`).
    expected: dict[int, TypeRef] = field(default_factory=dict)
    # The call each class of this file writes an attribute from, by bare field symbol.
    own_constructions: dict[str, Construction] = field(default_factory=dict)
    # The type parameters, written bases and members of each class this file defines, and
    # the lookup orders they and the libraries' classes give (`class_hierarchy.Hierarchy`).
    local_classes: dict[str, ClassShape] = field(default_factory=dict)
    # Set by the reader once it can look a class up; `Declarations.module` replaces it.
    hierarchy: Hierarchy = field(init=False)
    # One counter set per method symbol: a name defined twice is one method with two
    # bodies, whose call ordinals, value ids and returns continue across both.
    _counters: dict[str, Body] = field(default_factory=dict)

    def body(self, caller: str) -> Body:
        """The counters of the method `caller`, the same ones each time it is asked for."""
        return self._counters.setdefault(caller, Body(caller))

    def full(self, descriptor: str) -> str:
        """The whole symbol of a bare descriptor of this file."""
        return self.context.prefix + descriptor

    def symbol(
        self,
        descriptor: str,
        kind: ConstructKind,
        enclosing: str | None,
        start: int,
        end: int,
        *,
        signature: Signature | None = None,
        modifiers: dict[str, bool] | None = None,
        type_parameters: list[TypeParameter] | None = None,
    ) -> None:
        """Write one `symbol` fact, each type of its signature with the type arguments it leaves
        to their defaults."""
        if signature is not None:
            shape_of = self.hierarchy.shape_of
            signature = signature.model_copy(
                update={
                    "parameters": [
                        p.model_copy(update={"type": completed(p.type, shape_of)})
                        for p in signature.parameters
                    ],
                    "returns": None
                    if signature.returns is None
                    else completed(signature.returns, shape_of),
                }
            )
        self.facts.append(
            SymbolFact(
                document_id=self.context.document_id,
                symbol=self.full(descriptor),
                construct_kind=kind,
                enclosing=None if enclosing is None else self.full(enclosing),
                signature=signature,
                line_start=start,
                line_end=end,
                modifiers=modifiers or {},
                type_parameters=type_parameters or [],
            )
        )
