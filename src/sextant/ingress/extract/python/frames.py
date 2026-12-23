"""What the jobs that read one body hand one another: its counters (`Body`, which
`reading.FileState` keeps), its names (`Frame`, made by `function_bodies.py`), the loop being read
(`LoopJumps`, made by `branches.py`), the scope being read (`Scope`, made by `function_bodies.py`
and `declarations.py`), and the values only the scanner knows the type of (`Part`)."""

import math
from dataclasses import dataclass, field

from pydantic import PrivateAttr

from sextant.domain.facts import CallArgument, CallGuard, TypeRef
from sextant.domain.type_solving import CALLABLE_TYPE
from sextant.ingress.extract.python.flow import Flow
from sextant.ingress.extract.python.name_sources import Binding, CallableType, Target
from sextant.ingress.extract.python.type_refs import BUILTINS
from sextant.ingress.extract.python.typing_rules import TypeScope

# What a module-level name of this file holds, by every write to it (design §3b): the class
# of an instance (its symbol), a callable, or a class object (`type[X]`, ruling R17).
ModuleType = str | CallableType | TypeRef

UNKNOWN = CallArgument(kind="unresolved")
# `...`: the builtin constant it is (N2), the existing `field` kind.
_ELLIPSIS = CallArgument(kind="field", symbol=f"{BUILTINS}#Ellipsis.")


# The receiver of a method (`self`, `cls`). It is never a parameter (D00 §5 numbering) and
# reads as `unresolved` where it is used as a value; only its identity is tested.
RECEIVER = CallArgument(kind="unresolved")


class Part(CallArgument):
    """A value the scanner knows the type of though no call produced it: a part of a
    tuple taken apart by position (`for k, v in d.items()`). It is `unresolved` in every
    fact; its type is the scanner's own, for the owner of a call on it."""

    _typed: TypeRef | None = PrivateAttr(default=None)
    # The entries of a dict literal whose every key is a written text, for the one place that
    # writes them (`Stores.in_order`).
    _entries: dict[str, CallArgument] | None = PrivateAttr(default=None)


def is_part(value: CallArgument) -> bool:
    """Whether `value` is an `unresolved` value only the scanner knows the type of: it folds
    as unknown where paths give different ones. A typed `array` keeps its own fact."""
    return isinstance(value, Part) and value.kind == "unresolved"


def part(typed: TypeRef) -> CallArgument:
    found = Part(kind="unresolved")
    found._typed = typed
    return found


@dataclass
class Body:
    """One method's own counters: call ordinals, value ids, return ordinals and lambda
    numbers are per method (D00 §5)."""

    caller: str
    ordinal: int = 0
    next_value: int = 0
    returns: int = 0
    lambdas: int = 0
    # The type a library call's result is, by the library's written signature
    # (`library_calls.py`), keyed by the call's `result` value id, and the type a library
    # class's constructor makes, keyed by its receiver's.
    returned: dict[int, TypeRef] = field(default_factory=dict)
    # The callable a library call's result is (`Callable[[P, ...], R]`), keyed the same way.
    callables: dict[int, CallableType] = field(default_factory=dict)
    # The type a call of a function or method of this file DECLARES it returns, keyed by the
    # call's `result`: no owner is written from it for a call on the result, since the body's
    # returns, which the resolver follows, are what runs; it types only what the scanner
    # reads off the result through a library's signature (an element, a part, an entered
    # value), which nothing else can answer.
    declared: dict[int, TypeRef] = field(default_factory=dict)
    # The `result` of each call of a library `async def` (U9): its written return is already
    # what awaiting the call gives, so `await` reads it no further.
    coroutines: set[int] = field(default_factory=set)

    def value_id(self) -> int:
        found = self.next_value
        self.next_value += 1
        return found


@dataclass
class Frame:
    """The names of one function body while it is read."""

    values: dict[str, CallArgument]
    local_names: set[str]
    # The type a written annotation gives a parameter or a local: a class, or a union.
    declared: dict[str, TypeRef]
    imported: dict[str, tuple[Target, ...]]
    global_names: frozenset[str]
    # The name a nested function or a lambda of this body starts with.
    prefix: str
    enclosing: "Frame | None"
    generator: bool
    self_name: str | None = None
    # The names that hold a list literal no read has handed out yet.
    mutable: set[str] = field(default_factory=set)
    # What the body's imports bind, branches read as at module level.
    bindings: dict[str, Binding] = field(default_factory=dict)
    # Per loop being read, innermost last: the names at each `break` and each `continue`.
    jumps: list["LoopJumps"] = field(default_factory=list)
    # Per protected block being read (a `try`, a `with`), innermost last: every value each
    # name was given in it, which an exception may leave the block with.
    writes: list[dict[str, list[CallArgument]]] = field(default_factory=list)
    # The names a nested function declares `nonlocal` and writes (`rebound_nonlocal`).
    rebound: frozenset[str] = frozenset()
    # The receiver is the class the method was called through (`cls`), not an instance.
    class_receiver: bool = False
    # The names of enclosing functions this body reads, each as the parameter that holds it
    # (D00 §5 `captures`): they follow the written parameters.
    captured: dict[str, int] = field(default_factory=dict)
    # The last line each name is written on in this body.
    last_write: dict[str, int] = field(default_factory=dict)
    # How many parameters the body is written with, the receiver not counted.
    parameter_count: int = 0
    # The types an `isinstance` test gives attributes of the receiver (`self.s`), by name:
    # each holds until the body writes that attribute or calls a method on the receiver
    # (controller's call 3 of the written-types design, A14).
    fields: dict[str, TypeRef] = field(default_factory=dict)


@dataclass
class LoopJumps:
    """The names where a loop's `break`s and `continue`s leave from."""

    breaks: list[dict[str, CallArgument]] = field(default_factory=list)
    continues: list[dict[str, CallArgument]] = field(default_factory=list)
    # The names the loop writes, its target's and its body's: written again on its next pass.
    written: frozenset[str] = frozenset()


@dataclass
class Scope:
    """The body being read: the type it belongs to, its names and its counters."""

    owner: str
    types: TypeScope
    body: Body
    # The dotted class path (`Outer.Inner`), or None outside a class.
    class_path: str | None = None
    fields: set[str] = field(default_factory=set)
    # Set for a function body; None for a module or a class body.
    frame: Frame | None = None
    protocol: bool = False
    # The first written parent of the class, where `super()` starts: `builtins/object#`
    # where none is written, None where the first parent is not a class name.
    super_owner: str | None = None
    # This reading of the body's control flow (one per body, D00 §5 rule 9).
    flow: Flow = field(default_factory=Flow)
    # False in the body of a class written `total=False` (a `TypedDict`'s keys may be left out
    # unless written `Required[...]`, the typing specification).
    total: bool = True
    # The undecided tests the statement being read runs under within this body, outermost
    # first (D00 §5 `call_site.guards`, OI-368): written on every call read here.
    guards: tuple[CallGuard, ...] = ()


def known_type(value: CallArgument, scope: Scope) -> TypeRef | None:
    """The whole type of a value this body made, type arguments and all: a constructed
    object's, a library call result's, or a tuple part's. None for any other value."""
    if isinstance(value, Part):
        return value._typed
    if value.source is None:
        return None
    if value.kind == "instance" and value.symbol is not None:
        return scope.body.returned.get(value.source) or TypeRef(symbol=value.symbol)
    if value.kind == "unresolved":
        return scope.body.returned.get(value.source)
    return None


def callable_type(value: CallArgument, scope: Scope) -> TypeRef | None:
    """The type of a callable a call's written signature gives, as the facts write a function
    value: `Callable[R]`, `R` what calling it gives. None for any other value."""
    if value.kind != "unresolved" or value.source is None:
        return None
    held = scope.body.callables.get(value.source)
    return None if held is None else TypeRef(symbol=CALLABLE_TYPE, arguments=[held.returns])


def hinted(value: CallArgument, scope: Scope) -> TypeRef | None:
    """What a function of this file declares a call result is (`Body.declared`)."""
    if value.kind == "unresolved" and value.source is not None:
        return scope.body.declared.get(value.source)
    return None


def constant(value: object) -> CallArgument:
    """The value a written literal is."""
    if isinstance(value, bool):
        return CallArgument(kind="boolean", value=value)
    # An infinite float (`1e999`) is no number a fact can hold.
    if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
        return CallArgument(kind="number", value=value)
    if isinstance(value, str):
        return CallArgument(kind="string", value=value)
    if value is None:
        return CallArgument(kind="null")
    if value is Ellipsis:
        return _ELLIPSIS
    return UNKNOWN
