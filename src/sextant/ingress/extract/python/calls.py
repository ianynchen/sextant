"""Calls, values and returns of one Python body as D00 facts (spec 2026-11-06 §3a, "Flow
inside one function", "Calls whose owner is not known", "Decorators").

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

import ast
import builtins
import string
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import PrivateAttr

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import (
    CallArgument,
    CallGuard,
    CallSiteFact,
    CallTarget,
    Fact,
    FieldWriteFact,
    GuardWhen,
    MethodReturnFact,
    Signature,
    TypeRef,
)
from sextant.domain.symbols import (
    PY_SIGNATURE,
    member_name,
    member_type,
    method_descriptor,
    names_a_type,
    owner_of,
    without_type_marker,
)
from sextant.domain.type_solving import (
    AWAIT,
    AWAITABLES,
    CALLABLE_TYPE,
    GENERATOR,
    solve_type_variables,
)
from sextant.ingress.extract.python.flow import Flow
from sextant.ingress.extract.python.imports import (
    Binding,
    CallableType,
    ModuleIndex,
    Target,
    bind_names,
    every_statement,
    is_typing,
    live_arm,
    makes_a_class,
    resolve,
    star_base,
)
from sextant.ingress.extract.python.typing_rules import (
    ANY,
    BUILTINS,
    SELF,
    TUPLE,
    UNION,
    ClassShape,
    Hierarchy,
    TypeScope,
    parameter_mapping,
    substitute,
    type_ref,
    type_symbol,
    union_of,
)

INIT = "<init>"
CLINIT = "<clinit>"
# The name a call of a VALUE has: Python calls `type(value).__call__`.
CALL = "__call__"
# What `with x as y` binds `y` to: `type(x).__enter__(x)`.
_ENTER = "__enter__"
_ASYNC_ENTER = "__aenter__"
# What `for` calls: `type(xs).__iter__(xs)`, then `__next__` on the iterator per pass; and
# what a subscript calls, `type(xs).__getitem__(xs, i)`.
_ITER = "__iter__"
_NEXT = "__next__"
_ASYNC_ITER = "__aiter__"
_ASYNC_NEXT = "__anext__"
_GETITEM = "__getitem__"
# An element store and an element delete, as the language makes them (`x[i] = v`, `del x[i]`).
_SETITEM = "__setitem__"
_DELITEM = "__delitem__"
# What subscripting a type form calls (ruling R37; plan 2026-11-08 N2): the form's own
# `__class_getitem__`, a static call whose result is the type it makes.
_CLASS_GETITEM = "__class_getitem__"
# `...`: the builtin constant it is (N2), the existing `field` kind.
_ELLIPSIS = CallArgument(kind="field", symbol=f"{BUILTINS}#Ellipsis.")
# A descriptor's method: reading an attribute declared with its class runs it.
_GET = "__get__"
_SLICE = TypeRef(symbol="builtins/slice#")
# The type of a class object: `type[X]`, as the scanner holds a value written `type[X]` or
# `Type[X]` (a written type reads it as `X`, for a call through the class).
TYPE_OF = "builtins/type#"
# What a module-level name of this file holds, by every write to it (design §3b): the class
# of an instance (its symbol), a callable, or a class object (`type[X]`, ruling R17).
ModuleType = str | CallableType | TypeRef
_NONE = "builtins/None#"
_TYPING_MODULES = frozenset({"typing", "typing_extensions"})
# The arguments the language reads as a type expression (ruling R37): `cast`'s type and
# `isinstance`'s or `issubclass`'s class, by position.
_TYPE_ARGUMENTS = {
    ("typing#", "cast"): 0,
    ("typing_extensions#", "cast"): 0,
    ("builtins#", "isinstance"): 1,
    ("builtins#", "issubclass"): 1,
}
# The `dynamic` site an f-string or a string `+` is: its template is a `str.format` text.
_STRING = "builtins/str#"
_FUNCTION = "types/FunctionType#"
_FORMAT = "format"
_HOLE = "{}"
# A keyword argument unpacked from a mapping (`f(**options)`): its names are not written.
_UNPACKED = "**"
_UNPACKED_POSITIONAL = "*"
# The name prefix javac gives a lambda body in a static initializer and in a constructor.
_PREFIXES = {CLINIT: "static", INIT: "new"}

# The class a literal or a comprehension builds (OI-324 part 2).
_LITERAL_CLASSES: dict[type[ast.expr], str] = {
    ast.List: "builtins/list#",
    ast.Tuple: TUPLE,
    ast.Set: "builtins/set#",
    ast.Dict: "builtins/dict#",
}
_COMPREHENSION_CLASSES: dict[type[ast.expr], str] = {
    ast.ListComp: "builtins/list#",
    ast.SetComp: "builtins/set#",
    ast.DictComp: "builtins/dict#",
}

_UNKNOWN = CallArgument(kind="unresolved")
# What makes a test true (`CallGuard.when`), and what makes its negation true.
_OPPOSITE: dict[GuardWhen, GuardWhen] = {"true": "false", "false": "true"}
# The receiver of a method (`self`, `cls`). It is never a parameter (D00 §5 numbering) and
# reads as `unresolved` where it is used as a value; only its identity is tested.
_SELF = CallArgument(kind="unresolved")


class _Part(CallArgument):
    """A value the scanner knows the type of though no call produced it: a part of a
    tuple taken apart by position (`for k, v in d.items()`). It is `unresolved` in every
    fact; its type is the scanner's own, for the owner of a call on it."""

    _typed: TypeRef | None = PrivateAttr(default=None)


class _Narrowed(_Part):
    """A local's value inside a branch an `isinstance` test chose: the same value, every
    field as it was (so every fact reads as before), with the type the test gives it."""

    # The value the test narrowed, which the name holds again where the arms join (R33).
    _base: CallArgument | None = PrivateAttr(default=None)


def _narrowed(value: CallArgument, typed: TypeRef) -> CallArgument:
    found = _Narrowed(**dict(value))
    found._typed = typed
    found._base = value
    return found


class _Eliminated(TypeRef):
    """What is left of a type past an exact-type test that failed (`type(x) is C`, U7): the
    type, with the classes the test ruled out (`narrowed_exact`)."""

    _exact: tuple[str, ...] = PrivateAttr(default=())


def _unnarrow(scope: "Scope") -> None:
    """A call on the receiver may write any of its attributes: none stays narrowed."""
    if scope.frame is not None:
        scope.frame.fields = {}


def _kept(frame: "Frame", before: dict[str, TypeRef]) -> dict[str, TypeRef]:
    """The attribute types of `before` the frame still holds: a block that may end anywhere
    (a handler, a loop's last pass) keeps only what held before it and was not ended."""
    return {name: typed for name, typed in before.items() if frame.fields.get(name) == typed}


def _unended(frame: "Frame", body: list[ast.stmt]) -> dict[str, TypeRef]:
    """`frame`'s attribute types that `body` neither writes nor ends with a call on the
    receiver (or through `super()`): what holds at the start of each pass of a loop over it."""
    me = frame.self_name
    written: set[str] = set()
    for node in ast.walk(ast.Module(body=body, type_ignores=[])):
        if isinstance(node, ast.Call):
            called = node.func.value if isinstance(node.func, ast.Attribute) else node.func
            if (isinstance(called, ast.Name) and called.id == me) or (
                isinstance(called, ast.Call)
                and isinstance(called.func, ast.Name)
                and called.func.id == "super"
            ):
                return {}
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store | ast.Del)
            and isinstance(node.value, ast.Name)
            and node.value.id == me
        ):
            written.add(node.attr)
    return {name: typed for name, typed in frame.fields.items() if name not in written}


def _is_part(value: CallArgument) -> bool:
    """Whether `value` is an `unresolved` value only the scanner knows the type of: it folds
    as unknown where paths give different ones. A typed `array` keeps its own fact."""
    return isinstance(value, _Part) and value.kind == "unresolved"


def _part(typed: TypeRef) -> CallArgument:
    found = _Part(kind="unresolved")
    found._typed = typed
    return found


# A literal a local holds that the code it is handed to can change: read once as written.
_MUTABLE = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@dataclass(frozen=True)
class ParameterValues:
    """What a `def` evaluates for its parameters, by parameter name (D00 §5a `default`,
    `annotation_value`): the defaults, and the annotations that are not a plain type."""

    defaults: dict[str, CallArgument]
    annotated: dict[str, CallArgument]


@dataclass(frozen=True)
class FileContext:
    """What one file's facts are written against."""

    here: str
    is_package: bool
    index: ModuleIndex
    # `sextant-python <manager> <package> <version> `, ending in the separator.
    prefix: str
    document_id: str
    # A type file (`.pyi`): its functions' `...` bodies are written types, never code that
    # runs, so none of them returns `None` (fix round 2, `_read_function`).
    stub: bool = False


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
    # (`libraries.py`), keyed by the call's `result` value id, and the type a library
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


@dataclass(frozen=True)
class Callee:
    """What a call names, after its receiver was read."""

    target: CallTarget
    invoke_kind: str
    receiver: int | None = None
    receiver_parameter: int | None = None
    receiver_field: str | None = None
    receiver_field_kind: Literal["instance"] | None = None
    # The whole type written for the receiver, type arguments and all, where one is.
    typed: TypeRef | None = None
    # `typed` is what a function of this file declares it returns (`Body.declared`), not
    # the receiver's own written type: it gives the call no owner.
    hinted: bool = False
    # The body a `dynamic` site makes (D00 §5 `implementation`): a function with captures.
    implementation: str | None = None
    # The classes an `isinstance` test narrows the receiver to, where they are several (D00
    # §5 `narrowed`, U6): the call names no owner.
    narrowed: tuple[str, ...] | None = None
    # Beside `narrowed`, the classes an exact-type test ruled out of it (D00 §5, U7).
    narrowed_exact: tuple[str, ...] | None = None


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
    # The names a nested function declares `nonlocal` and writes (`_rebound_nonlocal`).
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


class BodyReader:
    """Reads the statements and expressions of every body of one file. The declarations
    (symbols, signatures, class parents) are written by the subclass."""

    _context: FileContext
    facts: list[Fact]
    # The statements of a class body's arm that never runs (`if TYPE_CHECKING:`), by id.
    _never_runs: set[int]
    # A nested function's or a lambda's bare descriptor, to its owner and name.
    _methods: dict[str, tuple[str, str]]
    # One counter set per method symbol: a name defined twice is one method with two
    # bodies, whose call ordinals, value ids and returns continue across both.
    _bodies: dict[str, Body]
    # The names each nested function or `lambda` captured, by the id of its node.
    _closures: dict[int, list[str]]
    # The module-level names of this file the body last wrote as a list, each with the
    # elements it holds at the line being read, where the body has written it in order;
    # None where it has no one value (`_in_order`).
    _lists: dict[str, list[CallArgument] | None]
    # The parts of an augmented element store's target, already read, by node id: the store
    # takes the object and the index its read took (`_augmented`).
    _read_once: dict[int, CallArgument]
    # Whether the names the module's star imports bind are written (`_starred_variables`).
    _stars_written: bool
    # The arms of an `if` whose star imports are written (`ProjectNames.star_arms`).
    _arms_written: set[int]
    # The type of each module-level name, a class or a callable, by every write to it in
    # this file, as the previous reading of the file found them (`structure.file_facts`).
    # None on a first reading, which answers from the writes read so far and is kept only
    # where every answer it gave is the one all the file's writes give.
    _module_types: dict[str, "ModuleType"] | None
    # The module-level names some statement binds to a value that is not read as a write
    # (a loop, an import, `global`): their writes are not all known, so they have no type.
    _rebound: set[str]
    # Each module-level name's writes in this reading: the type of each value, None where
    # it is not known.
    _module_writes: dict[str, list["ModuleType | None"]]
    # Each module-level name this reading asked about, with every answer it gave.
    consulted: dict[str, list["ModuleType | None"]]
    # The type parameters, written bases and members of each class this file defines, and
    # the lookup orders they and the libraries' classes give (`typing_rules.Hierarchy`).
    _local_classes: dict[str, ClassShape]
    _hierarchy: Hierarchy
    # The return type each function and method of this file declares, by bare descriptor,
    # type variables kept (`own_return_type`); a name defined twice with two different
    # declared returns has none.
    _own_returns: dict[str, TypeRef]
    # The type each class of this file declares for an attribute in its body (`client:
    # HttpClient`, PEP 526), by bare field symbol (`app/m/C#client.`).
    _own_fields: dict[str, TypeRef]
    # Set while a guard's dotted reads are typed again (`_fields`): reading them writes no call.
    _rereading: bool = False
    # What each test read (`_tested`), by the id of its node.
    _tests: dict[int, tuple[CallArgument | None, GuardWhen | None]]
    # Each comparison whose read carries `compared_with`, to that read's ordinal.
    _compared: dict[int, int]

    def _body(self, caller: str) -> Body:
        return self._bodies.setdefault(caller, Body(caller))

    # -- declarations, written by the subclass ----------------------------------------

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> None:
        raise NotImplementedError

    def _class(self, node: ast.ClassDef, scope: Scope) -> None:
        raise NotImplementedError

    def _assignment(self, node: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        raise NotImplementedError

    def _method_field(self, node: ast.AnnAssign, scope: Scope) -> None:
        raise NotImplementedError

    def _full(self, descriptor: str) -> str:
        raise NotImplementedError

    def _signature(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        types: TypeScope,
        *,
        skip_first: bool,
        values: ParameterValues | None = None,
    ) -> Signature:
        raise NotImplementedError

    def _symbol(
        self,
        descriptor: str,
        kind: ConstructKind,
        enclosing: str | None,
        start: int,
        end: int,
        *,
        signature: Signature | None = None,
        modifiers: dict[str, bool] | None = None,
    ) -> None:
        raise NotImplementedError

    # -- function bodies ---------------------------------------------------------------

    def _read_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        descriptor: str,
        scope: Scope,
        *,
        name: str,
        receiver_taken: bool,
        has_body: bool,
        types: TypeScope,
        class_receiver: bool = False,
    ) -> None:
        """A function's calls, returns and field writes, in its own method. `class_receiver`:
        the receiver is the class (a `@classmethod`'s `cls`), not an instance."""
        if not has_body:
            return
        frame = self._frame(node.args, node.body, scope, types, name, receiver_taken)
        frame.class_receiver = class_receiver
        self._hold_captured(node, frame)
        inner = Scope(
            owner=scope.owner,
            types=types,
            body=self._body(self._full(descriptor)),
            class_path=scope.class_path,
            frame=frame,
            super_owner=scope.super_owner if receiver_taken else None,
        )
        self._statements(node.body, inner)
        if frame.generator:
            self._return(_UNKNOWN, inner)
        elif self._context.stub and is_stub_body(node.body):
            # A type file's `...` body never runs, so it hands back no `None` (fix round 2): what
            # it gives is not written here, and the function's written return answers for it.
            self._return(_UNKNOWN, inner)
        elif _falls_through(node.body):
            self._return(CallArgument(kind="null"), inner)
        self._positions(inner)

    def _positions(self, scope: Scope) -> None:
        """Each call of the body read, with its place in the body's control flow."""
        for index, fields in scope.flow.positions():
            self.facts[index] = self.facts[index].model_copy(update=fields)

    def _frame(
        self,
        written: ast.arguments,
        body: list[ast.stmt],
        scope: Scope,
        types: TypeScope,
        name: str,
        receiver_taken: bool,
    ) -> Frame:
        ordered = [*written.posonlyargs, *written.args]
        self_name = ordered[0].arg if receiver_taken and ordered else None
        if self_name is not None:
            ordered = ordered[1:]
        ordered += [a for a in (written.vararg,) if a is not None]
        ordered += written.kwonlyargs
        ordered += [a for a in (written.kwarg,) if a is not None]
        values = {a.arg: CallArgument(kind="parameter", value=i) for i, a in enumerate(ordered)}
        declared = {
            a.arg: written
            for a in ordered
            if a.annotation is not None
            for written in (_declared_type(a.annotation, types),)
            if written is not None
        }
        own = list(_own_nodes(body))
        for node in own:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                annotated = _declared_type(node.annotation, types)
                if annotated is not None:
                    declared[node.target.id] = annotated
        global_names = {n for node in own if isinstance(node, ast.Global) for n in node.names}
        outer = {n for node in own if isinstance(node, ast.Nonlocal) for n in node.names}
        local_names = (_assigned(own) | set(values)) - global_names - outer
        rebound = _rebound_nonlocal(body) & local_names
        last_write: dict[str, int] = {}
        for node in own:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
                last_write[node.id] = max(last_write.get(node.id, 0), node.lineno)
        for shared in rebound & set(values):
            values[shared] = _UNKNOWN
        if self_name is not None:
            values[self_name] = _SELF
            local_names.add(self_name)
        return Frame(
            values=values,
            local_names=local_names,
            declared=declared,
            imported={},
            global_names=frozenset(global_names),
            prefix=_PREFIXES.get(name, name),
            enclosing=scope.frame,
            generator=any(isinstance(node, ast.Yield | ast.YieldFrom) for node in own),
            self_name=self_name,
            bindings=self._import_bindings(body, own),
            rebound=frozenset(rebound),
            last_write=last_write,
            parameter_count=len(ordered),
        )

    def _import_bindings(self, body: list[ast.stmt], own: list[ast.AST]) -> dict[str, Binding]:
        if not any(isinstance(node, ast.Import | ast.ImportFrom) for node in own):
            return {}
        context = self._context
        return bind_names(body, context.here, is_package=context.is_package, index=context.index)

    def _closure(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        descriptor: str,
        scope: Scope,
    ) -> CallArgument:
        """The function value a `def` or a `lambda` makes (D00 §5 `lambda`). Where its body
        reads names of an enclosing function, a `dynamic` site `types/FunctionType#<init>`
        takes their values as they are where the function is made, and the entry counts them
        (`captures`): the body holds them as the parameters after its written ones. A name
        written again after this line, or by a loop the line is in, has no one value here; it is
        `unresolved`."""
        names = self._free_names(node, scope.frame)
        if not names:
            return CallArgument(kind="lambda", symbol=descriptor, captures=0)
        held = []
        for name in names:
            frame = scope.frame
            while frame is not None and name not in frame.local_names:
                frame = frame.enclosing
            # A loop the `def` is in writes its names again on the next pass (OI-535).
            late = frame is not None and (
                frame.last_write.get(name, 0) > node.lineno
                or any(name in jumps.written for jumps in frame.jumps)
            )
            held.append(_UNKNOWN if late else self._local(name, scope.frame) or _UNKNOWN)
        self._closures[id(node)] = names
        produced = self._invoke(
            Callee(_target(_FUNCTION, INIT), "dynamic", implementation=descriptor), held, scope
        )
        return CallArgument(
            kind="lambda", symbol=descriptor, captures=len(names), source=produced.source
        )

    def _free_names(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, frame: Frame | None
    ) -> list[str]:
        """The names `node`'s body (a function nested in it too) reads that an enclosing
        function holds as a value, in the order they are first read. A function (the body's
        own name too, which it calls to run again) and a class are named directly, and the
        receiver stays the receiver."""
        if frame is None:
            return []
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        own = _held(node)
        loads = sorted((each.lineno, each.col_offset, each.id) for each in _reads_within(body))
        found: list[str] = []
        for _, _, name in loads:
            if name in own or name in found or name == getattr(node, "name", None):
                continue
            current: Frame | None = frame
            while current is not None:
                if name in current.global_names:
                    break
                if name in current.local_names:
                    value = current.values.get(name, _UNKNOWN)
                    direct = value.kind in ("class", "lambda")
                    if value is not _SELF and not direct:
                        found.append(name)
                    break
                current = current.enclosing
        return found

    def _hold_captured(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, frame: Frame
    ) -> None:
        """The body's captured names, after its written parameters."""
        names = self._closures.get(id(node), [])
        frame.captured = {name: frame.parameter_count + at for at, name in enumerate(names)}

    def _nested_name(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> str:
        """A function defined inside a function is a method of the same owner, named
        after the function that holds it (`outer$inner`), as kotlinc names a local
        function."""
        assert scope.frame is not None
        return f"{scope.frame.prefix}${node.name}"

    def _bind_nested(self, name: str, value: CallArgument, scope: Scope) -> None:
        """A `def` or `class` inside a function binds its name there."""
        if scope.frame is not None:
            self._store(ast.Name(id=name, ctx=ast.Store()), value, scope)

    def _method_known(self, descriptor: str, owner: str, name: str) -> None:
        self._methods[descriptor] = (owner, name)

    def _return(self, value: CallArgument, scope: Scope, yielded: bool = False) -> None:
        for arm, guards in arms(value, scope.guards):
            self.facts.append(
                MethodReturnFact(
                    document_id=self._context.document_id,
                    method=scope.body.caller,
                    ordinal=scope.body.returns,
                    value=arm,
                    yielded=yielded,
                    guards=list(guards) or None,
                )
            )
            scope.body.returns += 1

    # -- statements --------------------------------------------------------------------

    def _runs(self, test: ast.expr, scope: Scope) -> bool | None:
        """Whether an `if` test is true when the code runs, where the language fixes it: a
        constant, and `typing.TYPE_CHECKING`, which is false at run time (`not` either way).
        None for any other test."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self._runs(test.operand, scope)
            return None if inner is None else not inner
        if isinstance(test, ast.Constant):
            return bool(test.value)
        if isinstance(test, ast.Name | ast.Attribute):
            targets = self._targets(test, scope)
            if targets is not None and len(targets) == 1 and is_typing(targets[0], "TYPE_CHECKING"):
                return False
        return None

    def _statements(self, body: Iterable[ast.stmt], scope: Scope) -> None:
        held = scope.guards
        for node in body:
            self._statement(node, scope)
            after = self._guard_after(node, scope)
            if after is not None:
                # What follows an arm that always leaves runs only where its test went the
                # other way (an early `return` or `raise`): guarded to the end of this block.
                scope.guards = (*scope.guards, after)
        scope.guards = held

    def _guard(self, test: ast.expr, holds: bool, scope: Scope) -> CallGuard | None:
        """The guard an undecided test puts on the calls of its arm `holds` (D00 §5
        `call_site.guards`); None where the language decides the test (`_runs`)."""
        if _entry_point_test(test):
            return None
        runs = self._runs(test, scope)
        if runs is not None:
            # The arm the language never runs (OI-562) is under a test whose value is
            # written: the resolver decides it false, and what the arm holds gives nothing.
            # The arm that runs is under no test.
            return (
                None
                if runs == holds
                else CallGuard(
                    test=ast.unparse(test),
                    holds=holds,
                    value=CallArgument(kind="boolean", value=runs),
                    when="true",
                )
            )
        reads = _reads(test)
        value, when = self._tested(test, scope)
        operand, member = test, True
        while isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not):
            operand, member = operand.operand, not member
        compares = self._compared.get(id(operand))
        decided = compares is not None
        if compares is not None and isinstance(operand, ast.Compare):
            member = member == isinstance(operand.ops[0], ast.Eq | ast.In)
        else:
            # A comparison that is one part of the test: the test reads it, not decided.
            compares = next(
                (self._compared[id(part)] for part in ast.walk(test) if id(part) in self._compared),
                None,
            )
        return CallGuard(
            test=ast.unparse(test),
            holds=holds,
            reads=reads,
            fields=self._fields(reads, scope),
            value=value,
            when=when,
            compares=compares,
            member=member if decided else None,
        )

    def _tested(self, test: ast.expr, scope: Scope) -> tuple[CallArgument | None, GuardWhen | None]:
        """The one value a test reads and what of it makes the test true (`CallGuard.value`,
        `when`): `x`, `not x`, `x is None`, `x is not None`, with `x` a name or a dotted name.
        Read once per test, where the test is first read: the statements after an arm that
        always returns are under the value the test read, not one an arm wrote since."""
        if id(test) in self._tests:
            return self._tests[id(test)]
        operand: ast.expr = test
        when: GuardWhen = "true"
        while isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not):
            operand, when = operand.operand, _OPPOSITE[when]
        if (
            isinstance(operand, ast.Compare)
            and len(operand.ops) == 1
            and isinstance(operand.ops[0], ast.Is | ast.IsNot)
            and isinstance(operand.comparators[0], ast.Constant)
            and operand.comparators[0].value is None
        ):
            is_none = isinstance(operand.ops[0], ast.Is) == (when == "true")
            operand, when = operand.left, "null" if is_none else "not_null"
        found: tuple[CallArgument | None, GuardWhen | None] = (None, None)
        if _is_dotted(operand):
            self._rereading, held = True, self._rereading
            try:
                value = self._value(operand, scope)
            finally:
                self._rereading = held
            if value.kind != _UNKNOWN.kind:
                found = (value, when)
        self._tests[id(test)] = found
        return found

    def _fields(self, reads: list[str], scope: Scope) -> dict[str, str]:
        """Each dotted read of a test that is a read of a field, to that field's symbol, as the
        same text would be as a call argument (`_value`, R23; ruling R27). A read it cannot type
        is left out. A dotted name holds no call, so reading it writes none."""
        found: dict[str, str] = {}
        self._rereading = True
        try:
            for text in reads:
                node = ast.parse(text, mode="eval").body
                if isinstance(node, ast.Attribute):
                    value = self._value(node, scope)
                    if value.kind == "field" and value.symbol:
                        found[text] = value.symbol
        finally:
            self._rereading = False
        return found

    def _guard_after(self, node: ast.stmt, scope: Scope) -> CallGuard | None:
        """The guard an `if` puts on the statements after it, where exactly one of its arms
        always leaves by `return` and the test is undecided; None otherwise. An arm that always
        RAISES guards nothing: the test only decides whether the program goes on at all
        (`if bad: raise ValueError(...)`), and code that does not run is not Sextant's to
        describe (ruled 2026-11-07)."""
        if not isinstance(node, ast.If):
            return None
        body, orelse = _falls_through(node.body), _falls_through(node.orelse)
        if body == orelse or live_arm(node, self._context.index, self._context.here) is not None:
            return None
        if _always_raises(node.orelse if body else node.body):
            return None
        return self._guard(node.test, body, scope)

    def _arm_guards(self, node: ast.If, scope: Scope) -> list[CallGuard | None]:
        """The guard each arm of an undecided `if` puts on its calls: none on an arm whose
        other arm always raises, for the reason `_guard_after` gives."""
        return [
            None if _always_raises(node.orelse) else self._guard(node.test, True, scope),
            None if _always_raises(node.body) else self._guard(node.test, False, scope),
        ]

    def _statement(self, node: ast.stmt, scope: Scope) -> None:
        frame = scope.frame
        if isinstance(node, ast.TypeAlias) and isinstance(node.name, ast.Name):
            # `type X = v` is read as `X = v` (ruling R6): the same calls, and a write of the
            # result to `X`. Python evaluates `v` when it is first asked for (`__value__`, as
            # FastAPI reads it), which changes when it runs, not what it is.
            node = ast.copy_location(ast.Assign(targets=[node.name], value=node.value), node)
        if not _raises_nothing(node):
            scope.flow.statement()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            self._function(node, scope)
        elif isinstance(node, ast.ClassDef):
            self._class(node, scope)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            if frame is None:
                self._assignment(node, scope)
            elif node.value is not None:
                value = self._value(node.value, scope)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    self._store(target, value, scope)
                    if isinstance(node.value, _MUTABLE) and isinstance(target, ast.Name):
                        frame.mutable.add(target.id)
            if frame is not None and isinstance(node, ast.AnnAssign):
                self._method_field(node, scope)
            if _only_a_call(node):
                scope.flow.quiet()
        elif isinstance(node, ast.AugAssign):
            self._augmented(node, scope)
        elif isinstance(node, ast.Expr):
            self._value(node.value, scope)
            if _only_a_call(node):
                scope.flow.quiet()
        elif isinstance(node, ast.Return):
            value = (
                CallArgument(kind="null") if node.value is None else self._value(node.value, scope)
            )
            if frame is not None and not frame.generator:
                self._return(value, scope)
            if _only_a_call(node):
                scope.flow.quiet()
            scope.flow.jump("return")
        elif isinstance(node, ast.Break | ast.Continue):
            if frame is not None and frame.jumps and scope.flow.here() is not None:
                jumps = frame.jumps[-1]
                taken = jumps.breaks if isinstance(node, ast.Break) else jumps.continues
                taken.append(dict(frame.values))
            scope.flow.jump("break" if isinstance(node, ast.Break) else "continue")
        elif isinstance(node, ast.If):
            self._value(node.test, scope)
            live = live_arm(node, self._context.index, self._context.here)
            runs = (
                self._runs(node.test, scope)
                if scope.class_path is not None and frame is None
                else None
            )
            if live is None and runs is not None:
                # A class body's `if TYPE_CHECKING:` and `if False:` never run (task 9c review
                # Minor 1, N2): both arms are read as before, and a name the dead arm declares
                # is marked so (`never_runs`), which keeps it out of a payload's field set.
                dead_arm = node.orelse if runs else node.body
                for dead in ast.walk(ast.Module(body=dead_arm, type_ignores=[])):
                    if isinstance(dead, ast.stmt):
                        self._never_runs.add(id(dead))
            if live is not None:
                # A library read for a known Python runs one arm of a version test.
                self._branches([live], scope)
            else:
                self._branches(
                    [node.body, node.orelse],
                    scope,
                    narrows=self._narrowing(node.test, scope),
                    guards=self._arm_guards(node, scope),
                )
        elif isinstance(node, ast.For | ast.AsyncFor):
            asynchronous = isinstance(node, ast.AsyncFor)
            iterator = self._iterate(node.iter, scope, asynchronous=asynchronous)
            self._loop(
                node.body,
                node.orelse,
                scope,
                target=node.target,
                iterator=iterator,
                asynchronous=asynchronous,
            )
        elif isinstance(node, ast.While):
            self._loop(node.body, node.orelse, scope, test=node.test)
        elif isinstance(node, ast.With | ast.AsyncWith):
            enter = _ASYNC_ENTER if isinstance(node, ast.AsyncWith) else _ENTER
            managers = []
            before = self._protect(scope)
            fields_before = {} if frame is None else dict(frame.fields)
            for item in node.items:
                manager = self._value(item.context_expr, scope)
                entered = self._invoke(self._on_value(manager, enter, scope), [], scope)
                if item.optional_vars is not None:
                    self._store(item.optional_vars, entered, scope)
                managers.append(scope.flow.with_block())
            self._statements(node.body, scope)
            # A manager may swallow what the block raised, and the code after the block
            # then runs with any value the block gave a name before it raised.
            swallowed = self._raised(before, scope)
            for exit_point in reversed(managers):
                scope.flow.with_end(exit_point)
            if frame is not None and swallowed is not None:
                ended = [frame.values] if scope.flow.here() is not None else []
                frame.values = _join([swallowed, *ended])
                frame.fields = _kept(frame, fields_before)
        elif isinstance(node, ast.Try | ast.TryStar):
            self._try(node, scope)
        elif isinstance(node, ast.Match):
            subject = self._value(node.subject, scope)
            # A case's guard runs where its pattern matched; where the pattern or the guard
            # fails, the next case is tried. The names a pattern captures are written where
            # it matched, so its guard and its body read them.
            flow = scope.flow
            starts: list[int | None] = []
            captures = [_captures(case.pattern, subject) for case in node.cases]
            untried = flow.here()
            for case, captured in zip(node.cases, captures, strict=True):
                flow.at(untried)
                if case.guard is not None:
                    held = None if frame is None else dict(frame.values)
                    self._capture(captured, scope)
                    self._value(case.guard, scope)
                    if frame is not None and held is not None:
                        frame.values = held
                starts.append(flow.here())
                irrefutable = isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None
                untried = flow.join(
                    [
                        None if irrefutable else untried,
                        flow.here() if case.guard is not None else None,
                    ]
                )
            self._branches(
                [case.body for case in node.cases] + [[]],
                scope,
                [*starts, untried],
                [*captures, []],
            )
        elif isinstance(node, ast.Raise):
            for part in (node.exc, node.cause):
                if part is not None:
                    self._value(part, scope)
            scope.flow.raises()
        elif isinstance(node, ast.Assert):
            # `python -O` drops it; else a false test raises.
            skipped = scope.flow.here()
            self._value(node.test, scope)
            passed = scope.flow.here()
            if node.msg is not None:
                self._value(node.msg, scope)
            scope.flow.raises()
            scope.flow.join([skipped, passed])
            # Past it the test held (`if not t: raise`); `python -O` drops only the check.
            narrows = self._narrowing(node.test, scope)
            if narrows and frame is not None:
                for name, typed in narrows[0].items():
                    local = frame.values.get(name)
                    if "." in name:
                        frame.fields[name.partition(".")[2]] = typed
                    elif local is not None and local is not _SELF:
                        frame.values[name] = _narrowed(local, typed)
        elif isinstance(node, ast.Delete):
            for target in _deleted(node.targets):
                if isinstance(target, ast.Subscript):
                    self._subscript(target, scope, _DELITEM)
                else:
                    self._store(target, _UNKNOWN, scope)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            self._import(node, scope)

    def _augmented(self, node: ast.AugAssign, scope: Scope) -> None:
        """`x += v` is `x = x + v`, with the target's object read once. A module or class
        name is written to its static field, as an assignment there is. An element's object
        and index are read once too: `x[f()] += v` runs `f()` once (OI-513)."""
        target = node.target
        parts: list[ast.expr] = []
        if isinstance(target, ast.Subscript):
            index = target.slice
            bounds = (
                [index.lower, index.upper, index.step] if isinstance(index, ast.Slice) else [index]
            )
            parts = [target.value, *(b for b in bounds if b is not None)]
        for part in parts:
            self._read_once[id(part)] = self._value(part, scope)
        loaded = _as_load(target)
        value = self._value(ast.BinOp(left=loaded, op=node.op, right=node.value), scope)
        if scope.frame is None and isinstance(target, ast.Name):
            self._write_field(f"{scope.owner}{target.id}.", value, scope)
        else:
            self._store(target, value, scope, evaluate=False)
        for part in parts:
            self._read_once.pop(id(part), None)

    def _import(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        """An import inside a function binds a local name. A module-level name that
        branches bind to several things (`try: import ujson as json` / `except
        ImportError: import json`) is read as a static field, one write per binding, so a
        call on it names the field as its receiver and the resolver follows each write. So is
        a module-level import of one variable another file of the module defines (`from
        app.other import urlpatterns`): the name is that value, written once (ruling R9)."""
        context = self._context
        bound = bind_names([node], context.here, is_package=context.is_package, index=context.index)
        if scope.frame is not None:
            for name, binding in bound.items():
                # Branches that import one name differently give the closed list, as at
                # module level, never the import read last.
                final = scope.frame.bindings.get(name)
                closed = final is not None and all(t.kind is None for t in final.targets)
                scope.frame.imported[name] = final.targets if final and closed else binding.targets
                scope.frame.values.pop(name, None)
            return
        if scope.class_path is not None:
            return
        if any(alias.name == "*" for alias in node.names):
            self._starred_variables(node, scope)
        for name, binding in bound.items():
            final = scope.types.names.get(name)
            # An import of one project variable is that value, decided by the import's own
            # targets; a name the file rebinds is the file's own variable (fix round 3).
            if final is None or (
                len(final.targets) < 2
                and not (final.targets == binding.targets and self._a_variable(binding.targets))
            ):
                continue
            descriptor = f"{scope.owner}{name}."
            if descriptor not in scope.fields:
                scope.fields.add(descriptor)
                self._symbol(
                    descriptor,
                    ConstructKind.FIELD,
                    scope.owner,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    modifiers={"static": True},
                )
            self._write_field(descriptor, _reference(binding.targets[0]), scope)

    def _starred_variables(self, node: ast.ImportFrom | ast.Import, scope: Scope) -> None:
        """A module-level `from m import *` of a file of the module binds each variable it
        takes to this module's name, as an import of one variable does (ruling R9): that
        value, written once, for every name the module's read stars take and no statement of
        its own binds (`ProjectHeaders.starred_names`; the last star that takes a name gives
        it, `member`). Written at the first star no test is over, for every such star."""
        headers = self._context.index.headers
        here = self._context.here
        if headers is not None and scope.guards and isinstance(node, ast.ImportFrom):
            # A star in an arm of an `if` is a write under the arm's test of each variable
            # it gives (zulip's `configured_settings`), written once for the arm.
            base = star_base(node, here, is_package=self._context.is_package)
            arms = headers.star_arms(here)
            arm = next(
                (
                    at
                    for at, bases in enumerate(arms)
                    if base in bases and at not in self._arms_written
                ),
                None,
            )
            if arm is not None:
                self._arms_written.add(arm)
                for name, target in headers.arm_gives(here, arm).items():
                    self._starred_variable(name, target, node, scope)
            return
        if headers is None or scope.guards or self._stars_written:
            return
        self._stars_written = True
        for name in headers.starred_names(here):
            held = headers.star_binds(here, name)
            if held is not None:
                # A star under a test gives the source the name: the source's own name.
                if self._a_variable((held,)):
                    self._starred_variable(name, held, node, scope)
                continue
            targets = headers.plain_starred(here, name) or ()
            if len(targets) > 1 and all(self._a_variable((one,)) for one in targets):
                # The source binds the name on several statements (an import of it, then
                # a write under a test): its own name holds every one of them.
                giver = headers.star_giver(here, name)
                targets = (Target(giver, name),) if giver is not None else targets
            if not self._a_variable(targets):
                continue
            self._starred_variable(name, targets[0], node, scope)

    def _starred_variable(
        self, name: str, target: Target, node: ast.ImportFrom | ast.Import, scope: Scope
    ) -> None:
        """One name a star import binds: this module's field, written from `target`."""
        descriptor = f"{scope.owner}{name}."
        if descriptor not in scope.fields:
            scope.fields.add(descriptor)
            self._symbol(
                descriptor,
                ConstructKind.FIELD,
                scope.owner,
                node.lineno,
                node.end_lineno or node.lineno,
                modifiers={"static": True},
            )
        self._write_field(descriptor, _reference(target), scope)

    def _a_variable(self, targets: tuple[Target, ...] | list[Target]) -> bool:
        """Whether one import target is a variable another file of this module defines."""
        if len(targets) != 1:
            return False
        index, target = self._context.index, targets[0]
        return (
            target.member is not None
            and index.headers is not None
            and index.owns(target.module)
            and index.headers.names_a_variable(target.module, target.member)
        )

    def _branches(
        self,
        bodies: list[list[ast.stmt]],
        scope: Scope,
        starts: list[int | None] | None = None,
        captures: list[list[tuple[str, CallArgument]]] | None = None,
        narrows: list[dict[str, TypeRef]] | None = None,
        guards: list[CallGuard | None] | None = None,
    ) -> None:
        """Each body runs from the same names, and from `starts` in the control flow (by
        default, from where the branch is); after them, a name keeps a value only where
        every body that reaches the end gives it the same one, and is a `merge` where they
        give different ones. `captures` are the names each body starts by writing (a
        `match` case's pattern). `narrows` are the types an `isinstance` test gives a name
        in each body (`_narrowing`): the name holds its value with that type there, and past
        the branch only where that body is the one that reaches its end (the other returned
        or raised) and did not write the name. `guards` is the test each body runs under, None
        for one under none (`call_site.guards`)."""
        frame = scope.frame
        flow = scope.flow
        outside = scope.guards

        def enter(position: int) -> None:
            guard = guards[position] if guards else None
            scope.guards = outside if guard is None else (*outside, guard)

        if starts is None:
            starts = [flow.here()] * len(bodies)
        if captures is None:
            captures = [[] for _ in bodies]
        points: list[int | None] = []
        if frame is None:
            for position, (body, start, captured) in enumerate(
                zip(bodies, starts, captures, strict=True)
            ):
                flow.at(start)
                enter(position)
                self._capture(captured, scope)
                self._statements(body, scope)
                points.append(flow.here())
            scope.guards = outside
            flow.join(points)
            return
        before = frame.values
        before_fields = dict(frame.fields)
        ends = []
        end_fields: list[dict[str, TypeRef]] = []
        end_guards: list[CallGuard | None] = []
        narrowed: list[tuple[str, CallArgument, CallArgument]] = []
        for position, (body, start, captured) in enumerate(
            zip(bodies, starts, captures, strict=True)
        ):
            flow.at(start)
            enter(position)
            frame.values = dict(before)
            frame.fields = dict(before_fields)
            for name, typed in (narrows[position] if narrows else {}).items():
                held = frame.values.get(name)
                if "." in name:
                    frame.fields[name.partition(".")[2]] = typed
                elif held is not None and held is not _SELF:
                    frame.values[name] = _narrowed(held, typed)
                    narrowed.append((name, frame.values[name], held))
            self._capture(captured, scope)
            self._statements(body, scope)
            points.append(flow.here())
            if flow.here() is not None:
                ends.append(frame.values)
                end_fields.append(frame.fields)
                end_guards.append(guards[position] if guards else None)
        scope.guards = outside
        flow.join(points)
        if len(ends) > 1:
            # A narrowed type holds only on its own body's paths: where another body reaches
            # the join too, the name holds the value it had, untyped by the test.
            for end in ends:
                for name, made, held in narrowed:
                    if end.get(name) is made:
                        end[name] = held
        frame.values = _join(ends, end_guards) if ends else dict(before)
        # An attribute's type holds past the branch where every body reaching its end has it.
        frame.fields = (
            {
                name: typed
                for name, typed in end_fields[0].items()
                if all(end.get(name) == typed for end in end_fields)
            }
            if end_fields
            else before_fields
        )

    def _narrowing(self, test: ast.expr, scope: Scope) -> list[dict[str, TypeRef]] | None:
        """The types an `if` test gives local names in its two bodies (the typing
        specification's `isinstance` narrowing): `isinstance(x, C)` makes `x` a `C` in the
        body, `not isinstance(x, C)` in the `else`, and `a and b` gives the body both. A tuple
        of classes is their union, a closed list. An attribute of the receiver is narrowed
        too, keyed `self.s` (`Frame.fields`). A class the file does not name, a name that is
        not a local, or anything else narrows nothing."""
        frame = scope.frame
        if frame is None:
            return None
        positive = not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not))
        tested = test if positive else test.operand  # type: ignore[attr-defined]
        conjuncts = (
            list(tested.values)
            if positive and isinstance(tested, ast.BoolOp) and isinstance(tested.op, ast.And)
            else [tested]
        )
        found: dict[str, TypeRef] = {}
        exact: set[str] = set()
        for part in conjuncts:
            narrowed = self._type_test(part, scope)
            if narrowed is not None:
                found[narrowed[0]] = narrowed[1]
                if narrowed[2]:
                    exact.add(narrowed[0])
        if not found:
            return None
        # By elimination (R33): where the test is one `isinstance`, the other body has the
        # name's type minus the tested classes. Two tests joined by `and` rule out neither.
        ruled_out: dict[str, TypeRef] = {}
        if len(conjuncts) == 1:
            for name, typed in found.items():
                left = self._without(name, typed, scope, exact=name in exact)
                if left is not None:
                    ruled_out[name] = left
        return [found, ruled_out] if positive else [ruled_out, found]

    def _without(
        self, name: str, tested: TypeRef, scope: Scope, *, exact: bool = False
    ) -> TypeRef | None:
        """The type `name` has where an `isinstance` test for `tested` failed (R33, the typing
        specification's narrowing by elimination): its union, from the test that narrowed it
        or its written annotation, without each member that is a tested class or below one.
        None where it is no union of classes, or where nothing is left. Past an `exact` test
        (`type(x) is C`, U7) only C itself is left out, and what is left names C
        (`_Eliminated`, with every class an earlier exact test ruled out), which a subclass
        of C would put back."""
        frame = scope.frame
        if frame is None:
            return None
        if "." in name:
            current = frame.fields.get(name.partition(".")[2])
        else:
            held = frame.values.get(name)
            current = (
                held._typed
                if isinstance(held, _Narrowed)
                else frame.declared.get(name)
                or (None if held is None or held is _SELF else known_type(held, scope))
            )
        members = _classes_of_union(current)
        classes = (
            {tested.symbol}
            if tested.symbol != UNION
            else {str(member.symbol) for member in tested.arguments}
        )
        if members is None or current is None:
            return None
        # The written members, type arguments and all (`Iterable[str]` keeps its element).
        left = [
            member
            for member in current.arguments
            if (named := _class_of(member)) not in classes
            and (
                exact
                or not any(
                    entry.symbol in classes for entry in self._hierarchy.order(str(named)) or ()
                )
            )
        ]
        if not left or len(left) == len(current.arguments):
            return None
        joined = union_of(list(left))
        # An exact test ruled out earlier still names its class: a subclass of it passes that
        # test false and reaches here too (R29 review).
        ruled_out = set(getattr(current, "_exact", ())) | (classes if exact else set())
        if not ruled_out or joined is None:
            return joined
        eliminated = _Eliminated(**dict(joined))
        eliminated._exact = tuple(sorted(ruled_out))
        return eliminated

    def _type_test(self, test: ast.expr, scope: Scope) -> tuple[str, TypeRef, bool] | None:
        """An `isinstance` test, or an exact-type test (`type(x) is C`, `type(x) == C`, U7),
        as the name it tests, the type it gives it, and whether it is exact."""
        found = self._isinstance_test(test, scope)
        if found is not None:
            return (*found, False)
        if not (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Is | ast.Eq)
            and isinstance(test.left, ast.Call)
            and isinstance(test.left.func, ast.Name)
            and len(test.left.args) == 1
            and not test.left.keywords
            and isinstance(test.comparators[0], ast.Name | ast.Attribute)
            and self._targets(test.left.func, scope) == (Target(BUILTINS, "type"),)
        ):
            return None
        name = self._tested_name(test.left.args[0], scope)
        named = type_ref(test.comparators[0], scope.types)
        if name is None or named is None or _class_of(named) is None or named.arguments:
            return None
        return name, TypeRef(symbol=named.symbol), True

    def _tested_name(self, tested: ast.expr, scope: Scope) -> str | None:
        """The name a test reads: a local `x`, or an attribute of the receiver as `self.s`."""
        frame = scope.frame
        if isinstance(tested, ast.Attribute):
            if not (isinstance(tested.value, ast.Name) and self._is_self(tested.value, scope)):
                return None
            return f"{tested.value.id}.{tested.attr}"
        if not isinstance(tested, ast.Name):
            return None
        name = tested.id
        if frame is None or name not in frame.local_names or name not in frame.values:
            return None
        return name

    def _isinstance_test(self, test: ast.expr, scope: Scope) -> tuple[str, TypeRef] | None:
        """`isinstance(x, C)` on a local `x`, as `(x, C)`, or on an attribute of the receiver,
        as `("self.s", C)`; a tuple of classes `(A, B)` as their union. None for any other
        expression."""
        if not (
            isinstance(test, ast.Call)
            and len(test.args) == 2
            and not test.keywords
            and isinstance(test.args[0], ast.Name | ast.Attribute)
            and isinstance(test.func, ast.Name)
        ):
            return None
        targets = self._targets(test.func, scope)
        if targets != (Target(BUILTINS, "isinstance"),):
            return None
        name = self._tested_name(test.args[0], scope)
        if name is None:
            return None
        classes = _tested_classes(test.args[1])
        found: list[TypeRef | None] = []
        for one in classes:
            named = (
                type_ref(one, scope.types) if isinstance(one, ast.Name | ast.Attribute) else None
            )
            if named is None or _class_of(named) is None or named.arguments:
                return None
            found.append(TypeRef(symbol=named.symbol))
        joined = union_of(found)
        return None if joined is None else (name, joined)

    def _narrow_in(
        self, operand: ast.expr, scope: Scope
    ) -> list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]]:
        """Narrow what an `isinstance` operand of an `and` tests, for the operands after it
        (R33): each name, what it held before, and what it holds now."""
        frame = scope.frame
        tested = self._type_test(operand, scope) if frame is not None else None
        if frame is None or tested is None:
            return []
        name, typed, _ = tested
        if "." in name:
            attribute = name.partition(".")[2]
            held_field = frame.fields.get(attribute)
            frame.fields[attribute] = typed
            return [(name, held_field, typed)]
        held = frame.values.get(name)
        if held is None or held is _SELF:
            return []
        made = _narrowed(held, typed)
        frame.values[name] = made
        return [(name, held, made)]

    def _unnarrow_after(
        self,
        narrowed: list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]],
        scope: Scope,
    ) -> None:
        """Past the `and`, each name an operand narrowed holds what it held, unless an operand
        wrote it."""
        frame = scope.frame
        if frame is None:
            return
        for name, held, made in reversed(narrowed):
            if "." in name:
                attribute = name.partition(".")[2]
                if frame.fields.get(attribute) is made:
                    if held is None:
                        frame.fields.pop(attribute, None)
                    else:
                        frame.fields[attribute] = held  # type: ignore[assignment]
            elif frame.values.get(name) is made:
                frame.values[name] = held  # type: ignore[assignment]

    def _capture(self, captured: list[tuple[str, CallArgument]], scope: Scope) -> None:
        """Write each name a `match` pattern captured."""
        for name, value in captured:
            self._store(ast.Name(id=name, ctx=ast.Store()), value, scope)

    def _loop(
        self,
        body: list[ast.stmt],
        orelse: list[ast.stmt],
        scope: Scope,
        *,
        target: ast.expr | None = None,
        test: ast.expr | None = None,
        iterator: CallArgument | None = None,
        asynchronous: bool = False,
    ) -> None:
        """A loop body runs zero or more times, so a name it writes holds no one value at
        its start. Where the loop ends, a name holds its value from before, from the end of
        the body or from a `continue`; after the `else`, that value or one from a
        `break`, which skips the `else`."""
        frame = scope.frame
        flow = scope.flow
        before = dict(frame.values) if frame is not None else {}
        jumps = LoopJumps(
            written=frozenset(
                _assigned(_own_nodes(body))
                | ({n.id for n in ast.walk(target) if isinstance(n, ast.Name)} if target else set())
            )
        )
        if frame is not None:
            for name in _assigned(_own_nodes(body)) & set(frame.values):
                frame.values[name] = _UNKNOWN
            frame.jumps.append(jumps)
            # The body runs again after what it ends (`Frame.fields`).
            frame.fields = _unended(frame, body)
            fields_before = dict(frame.fields)
        loop = flow.loop()
        if test is not None:
            self._value(test, scope)
        element = _UNKNOWN if iterator is None else self._step(iterator, scope, asynchronous)
        flow.loop_tested(loop, endless=isinstance(test, ast.Constant) and bool(test.value))
        if target is not None:
            self._store(target, element, scope)
        self._statements(body, scope)
        if frame is not None:
            frame.jumps.pop()
            ended = [frame.values] if flow.here() is not None else []
            frame.values = _join([before, *jumps.continues, *ended])
        flow.loop_body_end(loop)
        self._statements(orelse, scope)
        if frame is not None:
            ended = [frame.values] if flow.here() is not None else []
            if jumps.breaks or ended:
                frame.values = _join([*jumps.breaks, *ended])
            frame.fields = _kept(frame, fields_before)
        flow.loop_end(loop)

    def _try(self, node: ast.Try | ast.TryStar, scope: Scope) -> None:
        frame = scope.frame
        flow = scope.flow
        before = self._protect(scope)
        fields_before = {} if frame is None else dict(frame.fields)
        jumped = [(len(j.breaks), len(j.continues)) for j in frame.jumps] if frame else []
        attempt = flow.try_body(has_finally=bool(node.finalbody))
        self._statements(node.body, scope)
        # A handler starts from any point of the body.
        handled = self._raised(before, scope, keep=True)
        flow.try_else(attempt)
        self._statements(node.orelse, scope)
        flow.try_handlers(attempt)
        ends = [frame.values] if frame is not None and flow.here() is not None else []
        for handler in node.handlers:
            flow.handler(attempt)
            if frame is not None and handled is not None:
                frame.values = dict(handled)
                frame.fields = _kept(frame, fields_before)
            if handler.type is not None:
                self._value(handler.type, scope)
            flow.handler_matched(attempt, catches_all=handler.type is None)
            if handler.name is not None:
                self._store(ast.Name(id=handler.name, ctx=ast.Store()), _UNKNOWN, scope)
            self._statements(handler.body, scope)
            if frame is not None and flow.here() is not None:
                ends.append(frame.values)
            flow.handler_end(attempt)
        # The `finally` also runs on the way out of an exception, a `return`, a `break` or
        # a `continue`, from any point of the body, the `else` and the handlers.
        raised = self._raised(before, scope)
        if frame is not None and before is not None:
            frame.fields = _kept(frame, fields_before)
            normal = _join(ends) if ends else dict(before)
            if node.finalbody and raised is not None:
                frame.values = _join([*ends, raised])
            else:
                frame.values = normal
        flow.try_finally(attempt)
        self._statements(node.finalbody, scope)
        flow.try_end(attempt)
        if frame is not None and before is not None and node.finalbody:
            # After it, only the normal way out goes on; the names the `finally` sets have
            # the values it gave them.
            assigned = _assigned(_own_nodes(node.finalbody))
            finished = frame.values
            frame.values = {
                **normal,
                **{name: finished.get(name, _UNKNOWN) for name in assigned},
            }
            for jumps, (breaks, continues) in zip(frame.jumps, jumped, strict=False):
                for state in [*jumps.breaks[breaks:], *jumps.continues[continues:]]:
                    state.update({name: _UNKNOWN for name in assigned})

    def _protect(self, scope: Scope) -> dict[str, CallArgument] | None:
        """Start a block an exception may leave from any point: the names now, and a
        record of every value the block gives a name. None outside a function."""
        frame = scope.frame
        if frame is None:
            return None
        frame.writes.append({})
        # A name an import binds holds a value this scanner does not follow.
        return {**{name: _UNKNOWN for name in frame.imported}, **frame.values}

    def _raised(
        self, before: dict[str, CallArgument] | None, scope: Scope, *, keep: bool = False
    ) -> dict[str, CallArgument] | None:
        """The names where an exception left the block `_protect` started: each one the
        block set holds its value from before (where it had one) or any value the block
        gave it. With `keep`, the block goes on being recorded."""
        frame = scope.frame
        if frame is None or before is None:
            return None
        writes = frame.writes[-1] if keep else frame.writes.pop()
        if not keep and frame.writes:
            # The enclosing block saw these values given too.
            for name, values in writes.items():
                frame.writes[-1].setdefault(name, []).extend(values)
        state = dict(before)
        for name, values in writes.items():
            state[name] = _one_of([before[name], *values] if name in before else values)
        return state

    def _store(
        self, target: ast.expr, value: CallArgument, scope: Scope, *, evaluate: bool = True
    ) -> None:
        """Write `value` to `target`: a local name, a field, or a part this scanner does
        not follow (a subscript, an attribute of another object)."""
        frame = scope.frame
        if isinstance(target, ast.Name):
            if frame is None:
                return
            if target.id in frame.global_names:
                self._write_field(f"{self._context.here}#{target.id}.", value, scope)
                return
            frame.local_names.add(target.id)
            frame.imported.pop(target.id, None)
            if target.id in frame.rebound:
                # A nested function rebinds it (`nonlocal`) at a time this body does not
                # order: no one value at any read.
                value = _UNKNOWN
            frame.values[target.id] = value
            frame.mutable.discard(target.id)
            if frame.writes:
                frame.writes[-1].setdefault(target.id, []).append(value)
        elif isinstance(target, ast.Tuple | ast.List):
            # Each name takes a part of the value: by position where its type is a tuple of
            # as many (`tuple[A, B]`), else a part this scanner does not split.
            parts = _parts(value, target.elts, scope)
            for position, element in enumerate(target.elts):
                part = _UNKNOWN if parts is None else _part(parts[position])
                self._store(element, part, scope, evaluate=evaluate)
        elif isinstance(target, ast.Starred):
            self._store(target.value, _UNKNOWN, scope, evaluate=evaluate)
        elif isinstance(target, ast.Attribute):
            if frame is not None and self._is_self(target.value, scope):
                frame.fields.pop(target.attr, None)
            written = self._field_target(target, scope)
            if written is not None:
                self._write_field(written, value, scope)
            elif evaluate:
                self._value(target.value, scope)
        elif isinstance(target, ast.Subscript):
            # `x[i] = v` is `x.__setitem__(i, v)`; after `x[i] += v`'s read, its object and
            # index are the ones that read took (`_augmented`).
            self._subscript(target, scope, _SETITEM, value)

    def _field_target(self, target: ast.Attribute, scope: Scope) -> str | None:
        """The field `target` names: an attribute of `self`, or of a module or a class
        this file names. None for an attribute of any other object."""
        if self._is_self(target.value, scope):
            return f"{scope.owner}{target.attr}."
        targets = self._targets(target.value, scope)
        if targets is not None and len(targets) == 1:
            found = targets[0]
            if found.member is None or found.kind == "class":
                return f"{type_symbol(found)}{target.attr}."
        return None

    def _write_field(self, written: str, value: CallArgument, scope: Scope) -> None:
        for arm, guards in arms(value, scope.guards):
            arm = self._in_order(written, arm, scope)
            parameter = arm.value if arm.kind == "parameter" else None
            self.facts.append(
                FieldWriteFact(
                    document_id=self._context.document_id,
                    field=written,
                    from_parameter=parameter if isinstance(parameter, int) else None,
                    value=None if isinstance(parameter, int) else arm,
                    written_by=scope.body.caller,
                    guards=list(guards) or None,
                    replaceable=self._replaceable(written),
                )
            )

    def _replaceable(self, written: str) -> bool | None:
        """`field_write.replaceable` of a write to the field `written`: true for a name of a
        module that a star import of that module can replace (ruling R10 of 2026-11-25)."""
        headers, owner = self._context.index.headers, owner_of(written)
        if headers is None or owner is None:
            return None
        return headers.replaceable_field(owner, member_name(written)) or None

    def _in_order(self, written: str, value: CallArgument, scope: Scope) -> CallArgument:
        """A write to a module-level name, read in the order the body runs: the name is a
        list from here on where the value is a list (`_is_list`, `_added`), and is not where
        it is anything else, a tuple too. A list is written with each `*name` in it replaced
        by the elements that name holds AT THIS LINE, where the body has written it in order:
        a copy taken here does not hold what is added to the name later (`a = list(b)`, then
        `b += [...]`). A name written under a test or in a loop has no one value from there
        on, and its `*name` stays a read of the name (every write of it). Another list added
        under a test stays a read of that name too: its members are served only where the test
        holds, which the write's own `guards` say (ruling R1 of 2026-11-25, OI-508)."""
        if scope.frame is not None or scope.class_path is not None:
            return value
        if value.kind != "array" or value.symbol != _LITERAL_CLASSES[ast.List]:
            self._lists.pop(written, None)
            return value
        elements: list[CallArgument] = []
        for element in value.elements or []:
            other = element.keyword == _UNPACKED_POSITIONAL and element.kind == "field"
            # A write under a test holds what it adds, never what a name held before it.
            held = self._lists.get(str(element.symbol)) if other and not scope.guards else None
            if held is not None:
                elements.extend(held)
            else:
                elements.append(element)
        straight = not scope.guards and not scope.flow.in_loop()
        self._lists[written] = elements if straight else None
        return value.model_copy(update={"elements": elements})

    def _added(self, node: ast.Call, scope: Scope) -> bool:
        """`x.append(v)` and `x.extend(vs)` on a module-level name of this file that holds a
        list: the write `x += [v]`, `x += vs` (ruled 2026-11-23). False for any other call."""
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr in ("append", "extend")
            and isinstance(func.value, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and scope.frame is None
            and scope.class_path is None
            and f"{scope.owner}{func.value.id}." in self._lists
        ):
            return False
        symbol = f"{scope.owner}{func.value.id}."
        added = self._value(node.args[0], scope)
        if func.attr == "append":
            new = [added]
        elif isinstance(node.args[0], ast.List) and added.kind == "array":
            new = list(added.elements or [])
        else:
            new = [added.model_copy(update={"keyword": _UNPACKED_POSITIONAL})]
        own = CallArgument(kind="field", symbol=symbol, keyword=_UNPACKED_POSITIONAL)
        made = _Part(kind="array", elements=[own, *new], symbol=_LITERAL_CLASSES[ast.List])
        made._typed = TypeRef(symbol=_LITERAL_CLASSES[ast.List])
        self._write_field(symbol, made, scope)
        return True

    # -- decorators ----------------------------------------------------------------------

    def _decorators(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, scope: Scope
    ) -> list[Callee]:
        """Python reads every decorator expression top to bottom before the definition."""
        return [self._decorator(decorator, scope) for decorator in node.decorator_list]

    def _apply(
        self,
        callees: list[Callee],
        decorated: CallArgument,
        scope: Scope,
        typed: TypeRef | None = None,
    ) -> CallArgument:
        """Then it applies them from the bottom up, each to the result of the one below
        it. The last result is what the name holds. `typed` is the type of what the first
        one takes, where it is known (a function's: `Callable[R]`, `R` its written return)."""
        current = decorated
        for callee in reversed(callees):
            current = self._invoke(callee, [current], scope, types=[typed])
            typed = known_type(current, scope)
        return current

    def _decorator(self, decorator: ast.expr, scope: Scope) -> Callee:
        if isinstance(decorator, ast.Name | ast.Attribute):
            return self._callee(decorator, scope)
        return self._on_value(self._value(decorator, scope), CALL, scope)

    # -- calls ---------------------------------------------------------------------------

    def _call(self, node: ast.Call, scope: Scope) -> CallArgument:
        if self._added(node, scope):
            return CallArgument(kind="null")
        formatted = self._format(node, scope)
        if formatted is not None:
            return formatted
        if self._names_a_new_type(node.func, scope) and len(node.args) == 1 and not node.keywords:
            # Calling a `NewType` hands its argument back (the typing specification): no call
            # runs that the facts could name, and the value is the argument.
            return self._value(node.args[0], scope)
        callee = self._callee(node.func, scope)
        positional = []
        types: list[TypeRef | None] = []
        type_at = _TYPE_ARGUMENTS.get((str(callee.target.owner), str(callee.target.name)))
        for position, argument in enumerate(node.args):
            if position == type_at:
                positional.append(self._type_form(argument, scope))
                types.append(self._class_object_form(argument, scope))
            elif isinstance(argument, ast.Starred):
                # Unpacked into the positional arguments (D00 §5 `keyword: "*"`): how many it
                # fills, and so where every later one lands, is not known. A name keeps its
                # `field` or its `parameter` (which value is unpacked, ruling R9); anything
                # else is `unresolved`.
                unpacked = self._value(argument.value, scope)
                positional.append(
                    (unpacked if unpacked.kind in ("field", "parameter") else _UNKNOWN).model_copy(
                        update={"keyword": _UNPACKED_POSITIONAL}
                    )
                )
                types.append(None)
            else:
                positional.append(self._value(argument, scope))
                types.append(self._typed(argument, positional[-1], scope))
        keywords = []
        for keyword in node.keywords:
            keywords.append((keyword.arg, self._value(keyword.value, scope)))
            types.append(self._typed(keyword.value, keywords[-1][1], scope))
        return self._invoke(
            callee,
            self._arguments(positional, keywords),
            scope,
            unpacked=any(isinstance(a, ast.Starred) for a in node.args),
            types=types,
        )

    def _arguments(
        self,
        positional: list[CallArgument],
        keywords: list[tuple[str | None, CallArgument]],
    ) -> list[CallArgument]:
        """The arguments as written (ruling R27): the positional ones in order, then each
        keyword one with its name in `keyword` (`**` for a mapping unpacked into them). The
        resolver binds them to the callee's parameters, by one calling rule for every call
        (`value_index.parameter_slots`)."""
        return positional + [
            value.model_copy(update={"keyword": name or _UNPACKED}) for name, value in keywords
        ]

    def _invoke(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool = False,
        types: list[TypeRef | None] | None = None,
    ) -> CallArgument:
        """Write the call; the value it gives. A constructor gives the `instance` whose
        `source` is its receiver, as `new` does on the JVM (D00 §5). `types` are the
        arguments' types where the scanner knows them, for the type the call gives."""
        constructs = callee.invoke_kind == "special" and callee.target.name == INIT
        result = None if constructs else scope.body.value_id()
        scope.flow.site(scope.body.ordinal, len(self.facts))
        self.facts.append(
            CallSiteFact(
                document_id=self._context.document_id,
                caller=scope.body.caller,
                target=callee.target,
                invoke_kind=callee.invoke_kind,
                ordinal=scope.body.ordinal,
                receiver=callee.receiver,
                receiver_parameter=callee.receiver_parameter,
                receiver_field=callee.receiver_field,
                receiver_field_kind=callee.receiver_field_kind,
                result=result,
                arguments=arguments,
                guards=list(scope.guards) or None,
                implementation=callee.implementation,
                narrowed=list(callee.narrowed) if callee.narrowed else None,
                narrowed_exact=list(callee.narrowed_exact) if callee.narrowed_exact else None,
            )
        )
        scope.body.ordinal += 1
        if result is not None:
            returned = self._library_returns(
                callee, arguments, scope, unpacked=unpacked, types=types or []
            )
            if isinstance(returned, CallableType):
                scope.body.callables[result] = returned
            elif returned is not None:
                scope.body.returned[result] = returned
                if self._coroutine(callee):
                    scope.body.coroutines.add(result)
            else:
                hinted = self._declared_result(callee)
                if hinted is not None:
                    scope.body.declared[result] = hinted
            return CallArgument(kind="unresolved", source=result)
        libraries = self._context.index.libraries
        if callee.receiver is not None and libraries is not None and not unpacked:
            made = libraries.construct(str(callee.target.owner), arguments, types or [])
            if made is not None:
                scope.body.returned[callee.receiver] = made
        if callee.receiver is not None:
            return CallArgument(kind="instance", symbol=callee.target.owner, source=callee.receiver)
        return _UNKNOWN

    def _callee(self, func: ast.expr, scope: Scope) -> Callee:
        """What `func(...)` calls. A name this file binds to a class is that class's
        `<init>`; to a function, or to a member of another module, a static call on its
        module type — whether that member is a class is in a file this scanner does not
        read, so the resolver decides. A call on a value names its receiver."""
        if isinstance(func, ast.Attribute):
            if _is_super(func.value, scope):
                _unnarrow(scope)
                return self._super(func.attr, scope)
            # `Base.__init__(self, …)` calls the method this scanner names `<init>`.
            attr = INIT if func.attr == "__init__" else func.attr
            if self._is_self(func.value, scope):
                _unnarrow(scope)
                return Callee(_target(scope.owner, attr), "virtual")
            if isinstance(func.value, ast.Attribute):
                read = self._attribute_read(func.value, scope)
                if read is not None:
                    return self._on_value(read, attr, scope)
            owners = self._targets(func.value, scope) if _is_dotted(func.value) else None
            if owners is not None and len(owners) == 1:
                owner = owners[0]
                defined = self._library_member(owner, attr)
                if defined is not None:
                    method_owner, method_name = _split(defined)
                    return Callee(_target(method_owner, method_name), "static")
                held = (
                    self._held_class(Target(owner.module, attr)) if owner.member is None else None
                )
                if held is not None:
                    # `routing.APIRouter(...)`, the name holding the class `X`: its construction.
                    return Callee(
                        _target(held, INIT),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(Target(owner.module, attr)),
                    )
                if owner.member is None or owner.kind == "class" or _is_builtin_class(owner):
                    return Callee(_target(type_symbol(owner), attr), "static")
                if owner.kind in (None, "variable"):
                    return Callee(
                        _target(self._module_class(owner), attr),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(owner),
                    )
            if owners is not None and len(owners) > 1:
                return Callee(
                    _target(None, attr),
                    "virtual",
                    scope.body.value_id(),
                    receiver_field=self._closed_list_field(func.value, scope),
                )
            value = self._value(func.value, scope)
            on_self = isinstance(func.value, ast.Attribute) and self._is_self(
                func.value.value, scope
            )
            declared = self._declared(func.value, scope)
            tested = (
                declared
                if on_self
                and isinstance(func.value, ast.Attribute)
                and scope.frame is not None
                and scope.frame.fields.get(func.value.attr) is declared
                else None
            )
            return self._on_value(
                value, attr, scope, declared=declared, on_self=on_self, tested=tested
            )
        if isinstance(func, ast.Name):
            if self._is_self(func, scope):
                _unnarrow(scope)
                if self._class_receiver(func, scope):
                    # `cls()` constructs the class the method was called through: this
                    # class or a subclass, the closed list a virtual `<init>` reads (R37).
                    return Callee(_target(scope.owner, INIT), "virtual")
                return Callee(_target(scope.owner, CALL), "virtual")
            targets = self._targets(func, scope)
            if targets is None:
                local = self._local(func.id, scope.frame)
                if local is not None and local.kind == "lambda" and local.symbol in self._methods:
                    method_owner, method_name = self._methods[str(local.symbol)]
                    return Callee(_target(method_owner, method_name), "static")
                if local is not None and local.kind == "class" and local.symbol is not None:
                    return Callee(_target(local.symbol, INIT), "special", scope.body.value_id())
                return self._on_value(
                    local or _UNKNOWN, CALL, scope, declared=self._declared(func, scope)
                )
            if len(targets) == 1:
                target = targets[0]
                if target.kind == "class" or _is_builtin_class(target):
                    return Callee(
                        _target(type_symbol(target), INIT), "special", scope.body.value_id()
                    )
                if target.kind == "variable":
                    typed = self._module_type(target)
                    receiver = scope.body.value_id()
                    if isinstance(typed, TypeRef) and typed.symbol != TYPE_OF:
                        # The name holds an instance of a generic class: its `__call__`,
                        # with the instance's type arguments.
                        return Callee(
                            _target(typed.symbol, CALL),
                            "virtual",
                            receiver,
                            receiver_field=_field_of(target),
                            typed=typed,
                        )
                    if isinstance(typed, TypeRef):
                        # The name holds the class `X` (a written `type[X]`): calling it
                        # constructs `X` or a subclass, as `cls()` does (R37).
                        return Callee(
                            _target(_class_of(typed), INIT),
                            "virtual",
                            receiver,
                            receiver_field=_field_of(target),
                        )
                    if isinstance(typed, CallableType):
                        # The name holds a callable: what calling it gives is read with
                        # its arguments, as for a call's own result.
                        scope.body.callables[receiver] = typed
                    return Callee(
                        _target(typed if isinstance(typed, str) else None, CALL),
                        "virtual",
                        receiver,
                        receiver_field=_field_of(target),
                    )
                held = self._held_class(target)
                if held is not None:
                    # Another file's name that holds the class `X`: the same construction.
                    return Callee(
                        _target(held, INIT),
                        "virtual",
                        scope.body.value_id(),
                        receiver_field=_field_of(target),
                    )
                if target.member is not None and target.kind in (None, "function"):
                    method_owner, method_name = _split(target)
                    return Callee(_target(method_owner, method_name), "static")
            if len(targets) > 1:
                return Callee(
                    _target(None, CALL),
                    "virtual",
                    scope.body.value_id(),
                    receiver_field=self._closed_list_field(func, scope),
                )
        return self._on_value(self._value(func, scope), CALL, scope)

    def _names_a_new_type(self, func: ast.expr, scope: Scope) -> bool:
        """Whether `func` names a `NewType` (`imports.py`), on every binding it has."""
        if not isinstance(func, ast.Name | ast.Attribute):
            return False
        targets = self._targets(func, scope)
        return bool(targets) and all(target.kind == "new_type" for target in targets or ())

    def _attribute_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`request.args`: the attribute `args` of a value whose library class is known. A
        class's file writes its type (`Libraries.attribute_type`); the read is a call on the
        class that DEFINES the attribute, named as the attribute, which gives that type — as
        a getter call is on the JVM, so a call made on the result has a receiver to follow.
        None where the value's class or the attribute's type is not known."""
        libraries = self._context.index.libraries
        if libraries is None or not isinstance(node.value, ast.Name | ast.Attribute):
            return None
        held = self._declared(node.value, scope)
        if (
            held is None
            and isinstance(node.value, ast.Name)
            and scope.frame is not None
            and node.value.id in scope.frame.local_names
        ):
            # A local name with no written type holds the class of what this body made for it
            # (`sub = web.Application()`), as a call made on the name has that owner.
            made = scope.frame.values.get(node.value.id)
            held = None if made is None else known_type(made, scope)
        if held is None and _is_dotted(node.value):
            targets = self._targets(node.value, scope)
            if targets is not None and len(targets) == 1 and targets[0].kind in (None, "variable"):
                # A library's variable, or a name another file of the module writes from one
                # construction (`router = DefaultRouter()`, R23).
                held = self._library_variable(targets[0]) or self._project_variable(targets[0])
        if held is None or _class_of(held) is None or held.symbol == UNION:
            return None
        found = libraries.attribute_type(held, node.attr)
        if found is None and self._project_shape(held.symbol) is not None:
            # A class of the module that takes the attribute from a library base
            # (`class R(DefaultRouter)`, `R().urls`): the first class of its lookup order that
            # declares the name answers, where that is a library class.
            defining_entry = next(
                (
                    entry
                    for entry in self._hierarchy.order(held.symbol) or ()
                    if node.attr in _members(self._hierarchy.shape_of(entry.symbol))
                ),
                None,
            )
            if defining_entry is not None and self._project_shape(defining_entry.symbol) is None:
                found = libraries.attribute_type(defining_entry, node.attr)
        if found is None:
            return None
        defining, typed = found
        if self._rereading:
            # A test read again for its guard (`_fields`) wrote its calls the first time.
            return _UNKNOWN
        callee = self._on_value(self._value(node.value, scope), node.attr, scope, declared=held)
        made = self._invoke(replace(callee, target=_target(defining, node.attr)), [], scope)
        if made.source is not None and typed is not None:
            scope.body.returned[made.source] = typed
        return made

    def _parameter_read(self, node: ast.Attribute, scope: Scope) -> CallArgument | None:
        """`request.method` where `request` is a parameter whose class is not known (approved
        2026-11-23, spec 2026-11-23-python-django-redesign §2 item 13): the read
        `_attribute_read` writes for a known class, a call named as the attribute on the value,
        with no owner and no arguments; the resolver names the owner where it can, as it does
        for a method call on such a value. A parameter whose written class neither declares the
        attribute (R23's field) nor has its type written (`_attribute_read`) gets the same
        call, which the resolver binds to that class. The value read is the call's result,
        of no known type, so a call made on it has that read as its receiver
        (`request.GET.get('q')`). None where no call is written."""
        if self._rereading or not isinstance(node.value, ast.Name) or scope.frame is None:
            return None
        if self._targets(node.value, scope) is not None:
            return None
        held = self._local(node.value.id, scope.frame)
        if held is not None and held.kind == "parameter":
            return self._invoke(self._on_value(held, node.attr, scope), [], scope)
        return None

    def _library_member(self, owner: Target, name: str) -> Target | None:
        """`module.name` for a library module, as the library defines it: a re-export is
        its defining module's (`requests.get` is `requests.api.get`)."""
        index = self._context.index
        if owner.member is not None or index.libraries is None or index.owns(owner.module):
            return None
        found = index.libraries.member(owner, name)
        # A closed list (the library's branches bind the name differently) names no one
        # module: the call keeps the owner its own line writes.
        if found is None or len(found) != 1:
            return None
        (defined,) = found
        if defined.member is None or "." in defined.member:
            return None
        return defined

    def _coroutine(self, callee: Callee) -> bool:
        """Whether the library function `callee` runs is written `async def` (U9): on its
        owner, or on the class its receiver is typed with."""
        libraries = self._context.index.libraries
        owner = callee.target.owner or (None if callee.typed is None else callee.typed.symbol)
        name = callee.target.name
        return (
            libraries is not None
            and owner is not None
            and name is not None
            and libraries.defines_coroutine(str(owner), str(name))
        )

    def _library_returns(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        scope: Scope,
        *,
        unpacked: bool,
        types: list[TypeRef | None],
    ) -> TypeRef | CallableType | None:
        """The type a library call returns, where its written signature chooses one, or
        the callable it returns; and the type a call of such a callable gives. On a union
        receiver, the one type every member gives, else none: several types are never
        one."""
        libraries = self._context.index.libraries
        owner = callee.target.owner
        if callee.target.name == INIT and callee.invoke_kind == "virtual" and owner is not None:
            # A class object called: an instance of its class (a subclass's, maybe).
            return TypeRef(symbol=owner)
        if owner is None and callee.target.name == CALL and callee.receiver is not None:
            called = scope.body.callables.get(callee.receiver)
            given = None if called is None else _call_gives(called, arguments, scope, types)
            return TypeRef(symbol=given) if isinstance(given, str) else given
        constructed = self._constructed(callee, arguments, types, unpacked=unpacked)
        if constructed is not None:
            return constructed
        if libraries is None or callee.target.name is None:
            return None
        name = str(callee.target.name)
        typed = callee.typed
        if owner is None and callee.hinted and typed is not None and typed.symbol != UNION:
            return self._returns_on(typed, name, arguments, types, unpacked=unpacked)
        if owner is None:
            if typed is None or typed.symbol != UNION:
                return None
            each = [
                self._returns_on(member, name, arguments, types, unpacked=unpacked)
                for member in typed.arguments
            ]
            first = each[0] if each else None
            return first if first is not None and all(t == first for t in each) else None
        receiver = typed if typed is not None and typed.symbol == owner else TypeRef(symbol=owner)
        return self._returns_on(receiver, name, arguments, types, unpacked=unpacked)

    def _constructed(
        self,
        callee: Callee,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | None:
        """The instance a static call naming a class makes (ruling R17): the file writes
        `module#Name`, since it cannot see that another file's name is a class, and calling a
        class gives an instance of it. A class of the module is known by its header, a
        library's by the library's own file, whose constructor fills the class's type
        parameters where it can. None for a call naming no class."""
        owner, name = callee.target.owner, callee.target.name
        if callee.invoke_kind != "static" or owner is None or name is None:
            return None
        named = member_type(owner, name)
        module = without_type_marker(owner)
        if named is None or makes_a_class(Target(module, name)):
            # A functional `NamedTuple` or `TypedDict` makes a new class, which has no class
            # symbol: the result has no type.
            return None
        if self._project_shape(named) is not None:
            # The call names the module that defines the class (`ProjectHeaders.member`), and
            # is a construction only where that module binds the name to the class alone, as
            # the resolver reads it (`effective_calls._class_calls`).
            headers = self._context.index.headers
            if module != self._context.here and (
                headers is None or not headers.binds_class(module, name)
            ):
                return None
            return TypeRef(symbol=named)
        libraries = self._context.index.libraries
        if libraries is None or libraries.shape_of(named) is None:
            return None
        return self._metaclass_made(named, arguments, types, unpacked=unpacked)

    def _metaclass_made(
        self,
        named: str,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | None:
        """What calling the library class `named` makes, by the typing specification: an
        instance of it, unless a metaclass (its own, or a base's) defines a `__call__` that
        gives something else (`Libraries.metaclass_call`): another class, or a new class
        with no class symbol (`Enum("Color", "RED GREEN")`), which has no type."""
        libraries = self._context.index.libraries
        assert libraries is not None
        metaclass = next(
            (
                shape.metaclass
                for entry in [TypeRef(symbol=named), *(libraries.hierarchy.order(named) or [])]
                if (shape := libraries.shape_of(entry.symbol)) is not None
                and shape.metaclass is not None
            ),
            None,
        )
        made = (
            True
            if metaclass is None
            else libraries.metaclass_call(metaclass, arguments, types, unpacked=unpacked)
        )
        if made is True:
            return libraries.construct(named, arguments, types) or TypeRef(symbol=named)
        return made if isinstance(made, TypeRef) else None

    def _returns_on(
        self,
        receiver: TypeRef,
        name: str,
        arguments: list[CallArgument],
        types: list[TypeRef | None],
        *,
        unpacked: bool,
    ) -> TypeRef | CallableType | None:
        """What `name` called on a value of type `receiver` returns. A class of this file is
        looked up through its written bases (C3): a method it or a base of this file defines
        is a body, which the resolver follows; one a library class defines is read there,
        with what the receiver's type arguments give that class's type parameters."""
        libraries = self._context.index.libraries
        assert libraries is not None
        owner = receiver.symbol
        shape = self._project_shape(owner)
        if shape is not None:
            order = self._hierarchy.order(owner)
            entries = [] if order is None else order
            defining = next(
                (e for e in entries if name in _members(self._hierarchy.shape_of(e.symbol))),
                None,
            )
            if defining is None or self._project_shape(defining.symbol) is not None:
                return None
            given = parameter_mapping(receiver, shape)
            instance = substitute(defining, given) or TypeRef(symbol=defining.symbol)
            found = libraries.call_returns(
                defining.symbol,
                name,
                arguments,
                unpacked=unpacked,
                receiver=instance,
                argument_types=types,
                self_type=receiver,
            )
        else:
            found = libraries.call_returns(
                owner, name, arguments, unpacked=unpacked, receiver=receiver, argument_types=types
            )
        if found is None or found.resolution != "resolved" or len(found.types) != 1:
            return None
        (returned,) = found.types
        if isinstance(returned, CallableType):
            return returned
        if returned.symbol == UNION or _class_of(returned) is not None:
            return returned
        return None

    def _declared_result(self, callee: Callee) -> TypeRef | None:
        """The type a call of a function or method of this file declares it returns: a
        module-level function's, or the method a class of this file defines for the
        receiver (C3, through bases of this file), its type variables filled by the
        receiver's type arguments. None where the callee is another file's or a library's,
        or declares nothing that names a class."""
        owner, name = callee.target.owner, callee.target.name
        if name is None or name == INIT:
            return None
        if owner is None:
            typed = callee.typed if callee.hinted else None
            return None if typed is None else self._declared_on(typed, name)
        if self._project_shape(owner) is None and callee.invoke_kind == "static":
            # A module-level function, of this file or (by its header) another of the module.
            return _a_class(self._project_return(method_descriptor(owner, name, PY_SIGNATURE)))
        if self._project_shape(owner) is not None:
            typed = callee.typed
            receiver = (
                typed if typed is not None and typed.symbol == owner else TypeRef(symbol=owner)
            )
            return self._declared_on(receiver, name)
        return None

    def _declared_on(self, receiver: TypeRef, name: str) -> TypeRef | None:
        """What `name` called on a `receiver` of a class of this file declares it returns."""
        owner = receiver.symbol
        shape = self._project_shape(owner)
        if shape is None:
            return None
        order = self._hierarchy.order(owner)
        entries = [TypeRef(symbol=owner)] if order is None else order
        defining = next(
            (e for e in entries if name in _members(self._hierarchy.shape_of(e.symbol))), None
        )
        defining_shape = None if defining is None else self._project_shape(defining.symbol)
        if defining is None or defining_shape is None:
            return None
        written = self._project_return(method_descriptor(defining.symbol, name, PY_SIGNATURE))
        if written is None:
            return None
        instance = substitute(defining, parameter_mapping(receiver, shape)) or defining
        mapping = parameter_mapping(instance, defining_shape)
        # `Self` is the receiver's own class (the class the call was made through).
        return _a_class(substitute(written, {**mapping, SELF: receiver}))

    def _declared_field_on(self, receiver: TypeRef, name: str) -> TypeRef | None:
        """The type a class of this file (or a base of this file, by C3) declares for the
        attribute `name` of a `receiver`, its type variables filled by the receiver's type
        arguments; None where no class of this file declares it, or it names no class."""
        found = self._defining_field(receiver, name)
        return None if found is None else found[1]

    def _defining_field(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        """The field a class of the module has as a member (a PEP 526 declaration, a `def` or a
        class-body write) for the attribute `name` of a `receiver`, the first class of its
        lookup order that does, with what `_declared_field_on` answers for its type (None where
        none is declared); None where no class of the module has it (R23: such a read is a
        read of that field)."""
        owner = receiver.symbol
        shape = self._project_shape(owner)
        if shape is None:
            return None
        order = self._hierarchy.order(owner)
        entries = [TypeRef(symbol=owner)] if order is None else order
        defining = next(
            (e for e in entries if name in _members(self._hierarchy.shape_of(e.symbol))), None
        )
        defining_shape = None if defining is None else self._project_shape(defining.symbol)
        if defining is None or defining_shape is None:
            return None
        field = f"{defining.symbol}{name}."
        written = self._project_field(field)
        if written is None:
            # A `def` or a class-body write is a member with no declared type: still a read of
            # that member (D2), its type unknown, named by the receiver's own class (the
            # qualifying type of a JVM member read; the resolver finds it in that class's lookup
            # order, so a sibling's override is never reached). A property is read by running
            # its getter: the read keeps the fact it had.
            return None if name in defining_shape.properties else (f"{owner}{name}.", None)
        instance = substitute(defining, parameter_mapping(receiver, shape)) or defining
        mapping = parameter_mapping(instance, defining_shape)
        return field, self._read_through(_a_class(substitute(written, mapping)), receiver)

    def _read_through(self, declared: TypeRef | None, receiver: TypeRef) -> TypeRef | None:
        """What reading an attribute declared `declared` on a `receiver` gives: the declared
        type itself, unless its class is a descriptor (it has `__get__`, as SQLAlchemy's
        `Mapped[T]` has), whose `__get__` runs and gives what it is written to return for an
        instance (`T`); None where that is not known, or a union holds a descriptor."""
        if declared is None:
            return None
        members = list(declared.arguments) if declared.symbol == UNION else [declared]
        if not any(self._is_descriptor(member) for member in members):
            return declared
        if declared.symbol == UNION or self._context.index.libraries is None:
            return None
        got = self._returns_on(
            declared, "__get__", [_UNKNOWN, _UNKNOWN], [receiver, None], unpacked=False
        )
        return got if isinstance(got, TypeRef) and _a_class(got) is not None else None

    def _is_descriptor(self, typed: TypeRef) -> bool:
        """Whether `typed`'s class defines `__get__`, by its lookup order; a class whose
        order is not read counts as one, since it may."""
        owner = _class_of(typed)
        if owner is None:
            return False
        order = self._hierarchy.order(owner)
        if order is None:
            return self._hierarchy.shape_of(owner) is None or _GET in _members(
                self._hierarchy.shape_of(owner)
            )
        return any(_GET in _members(self._hierarchy.shape_of(entry.symbol)) for entry in order)

    def _project_shape(self, symbol: str) -> ClassShape | None:
        """A class of the module: this file's, else another file's by its header."""
        found = self._local_classes.get(symbol)
        headers = self._context.index.headers
        if found is None and headers is not None:
            found = headers.shape_of(symbol)
        return found

    def _project_return(self, descriptor: str) -> TypeRef | None:
        """The return a `def` of the module declares: this file's, else by its header."""
        found = self._own_returns.get(descriptor)
        headers = self._context.index.headers
        if found is None and headers is not None:
            found = headers.returns(descriptor)
        return found

    def _project_field(self, field: str) -> TypeRef | None:
        """The type a class body of the module declares for an attribute."""
        found = self._own_fields.get(field)
        headers = self._context.index.headers
        if found is None and headers is not None:
            found = headers.field(field)
        return found

    def _super(self, name: str, scope: Scope) -> Callee:
        """`super().m()` from a method: `special` on the class's first written parent, as
        the JVM's `super.m()` names the direct superclass. The `super()` call itself is
        the receiver, as `aload_0` is, and is not written."""
        method = INIT if name == "__init__" else name
        if scope.super_owner is not None:
            return Callee(_target(scope.super_owner, method), "special")
        return Callee(_target(None, method), "virtual", scope.body.value_id())

    def _on_value(
        self,
        value: CallArgument,
        name: str,
        scope: Scope,
        *,
        declared: TypeRef | None = None,
        on_self: bool = False,
        protocol: bool = False,
        tested: TypeRef | None = None,
    ) -> Callee:
        """A call named `name` on `value`. The owner is the type written for it where
        there is one; else it is left to the resolver, and the receiver is named. A
        `protocol` call (one syntax makes, `xs[i]`, `for x in xs`) on a value of type
        `type[X]` runs on the class object, never on an `X`: no owner, and the resolver
        reads the class (ruling R37). `tested` is the type an `isinstance` test gives an
        attribute of the receiver (`self.s`); where a test narrows to several classes, the
        call names them (`narrowed`, U6)."""
        if value.kind == "class" and value.symbol is not None:
            return Callee(_target(value.symbol, name), "static")
        if value.kind == "instance" and value.symbol is not None:
            made = None if value.source is None else scope.body.returned.get(value.source)
            return Callee(
                _target(value.symbol, name),
                "virtual",
                value.source,
                typed=made or TypeRef(symbol=value.symbol),
            )
        if value.kind in ("string", "concat"):
            declared = TypeRef(symbol=_STRING)
        if isinstance(value, _Narrowed):
            # The `isinstance` test chose this branch: the value is that class here, whatever
            # its annotation says it may be.
            declared = value._typed
            tested = declared
        if declared is None:
            declared = known_type(value, scope)
        # What a function of this file declares the value is: it names no owner (the body's
        # returns run, and the resolver follows them), and types only what is read off it.
        hinted = False
        if declared is None:
            declared = _hinted(value, scope)
            if declared is None and value.kind == "field" and on_self and value.symbol:
                # `self.client`: what the class declares the attribute holds. Its writes, which
                # the resolver follows (ruling R33), are what the object holds.
                declared = self._declared_field_on(
                    TypeRef(symbol=scope.owner), member_name(str(value.symbol))
                )
            hinted = declared is not None
        held = _class_object_held(declared)
        if protocol and held is not None:
            declared = None
        elif name == CALL and held is not None:
            # Calling a class object constructs it (R37): `X` or a subclass, as `cls()` is.
            name = INIT
            declared = held
            hinted = False
        owner = None if hinted else _class_of(declared)
        narrowed = _classes_of_union(tested) if owner is None and tested is declared else None
        exact = tuple(getattr(tested, "_exact", ())) if tested is declared else ()
        if exact and not hinted:
            # Past an exact-type test the resolver decides whether the class it ruled out
            # comes back (a subclass of it fails the test): no owner here (U7).
            owner = None
            narrowed = _classes_of_union(tested) or (
                (str(_class_of(tested)),) if _class_of(tested) else None
            )
        exact = exact if narrowed else ()
        if value.kind == "parameter" and isinstance(value.value, int):
            return Callee(
                _target(owner, name),
                "virtual",
                None if owner is not None else scope.body.value_id(),
                receiver_parameter=value.value,
                typed=declared,
                narrowed=narrowed,
                narrowed_exact=exact or None,
            )
        receiver = value.source if value.source is not None else scope.body.value_id()
        if value.kind == "field":
            return Callee(
                _target(owner, name),
                "virtual",
                receiver,
                receiver_field=value.symbol,
                receiver_field_kind="instance" if on_self else None,
                typed=declared,
                hinted=hinted,
                narrowed=narrowed,
                narrowed_exact=exact or None,
            )
        return Callee(
            _target(owner, name),
            "virtual",
            receiver,
            typed=declared,
            hinted=hinted,
            narrowed=narrowed,
            narrowed_exact=exact or None,
        )

    def _closed_list_field(self, node: ast.expr, scope: Scope) -> str | None:
        """The static field a module-level name bound to a closed list is read as."""
        if (
            isinstance(node, ast.Name)
            and scope.types.names.get(node.id) is not None
            and (scope.frame is None or self._local(node.id, scope.frame) is None)
        ):
            return f"{self._context.here}#{node.id}."
        return None

    # -- values --------------------------------------------------------------------------

    def _value(self, node: ast.expr, scope: Scope) -> CallArgument:
        """One value as D00 §5's argument grammar, writing every call in it."""
        if id(node) in self._read_once:
            return self._read_once[id(node)]
        if isinstance(node, ast.Constant):
            return _constant(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and self._targets(node.func, scope) == (Target(BUILTINS, "list"),)
        ):
            # `list(x)` makes a new list of `x`'s elements: `[*x]` (ruled 2026-11-23).
            star = ast.copy_location(ast.Starred(value=node.args[0], ctx=ast.Load()), node)
            return self._value(
                ast.copy_location(ast.List(elts=[star], ctx=ast.Load()), node), scope
            )
        if isinstance(node, ast.Call):
            return self._call(node, scope)
        if isinstance(node, ast.JoinedStr):
            return self._concat([node], scope)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = _added(node)
            if any(_is_text(part) for part in parts):
                return self._concat(parts, scope)
            return self._sum(parts, scope)
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            return CallArgument(kind="int", value=-node.operand.value)
        if isinstance(node, ast.Name):
            if self._is_self(node, scope):
                return _UNKNOWN
            if self._targets(node, scope) is None:
                return self._local(node.id, scope.frame) or _UNKNOWN
        if isinstance(node, ast.Attribute) and self._is_self(node.value, scope):
            return CallArgument(kind="field", symbol=f"{scope.owner}{node.attr}.")
        if isinstance(node, ast.Attribute):
            attribute = self._attribute_read(node, scope)
            if attribute is not None:
                return attribute
        if isinstance(node, ast.Name | ast.Attribute) and _is_dotted(node):
            targets = self._targets(node, scope)
            if targets:
                if len(targets) == 1:
                    return _reference(targets[0])
                return CallArgument(kind="merge", candidates=[_reference(t) for t in targets])
        if isinstance(node, ast.Attribute):
            # An attribute of a value (`obj.client`): the type a class of this file declares
            # for it (`client: HttpClient` in its body, PEP 526), where the value's class is
            # known; else a value this scanner does not follow.
            base = self._value(node.value, scope)
            held = self._typed(node.value, base, scope) or _hinted(base, scope)
            defining = None if held is None else self._defining_field(held, node.attr)
            if defining is None:
                opened = self._parameter_read(node, scope) or _UNKNOWN
                # The name read on a value of no known class, for a reader that counts reads (D2).
                return (
                    opened.model_copy(update={"attribute": node.attr})
                    if held is None and opened.kind == "unresolved"
                    else opened
                )
            # A read of the field the class declares (R23), as a JVM GETFIELD names it; its
            # declared type stays the scanner's, for the owner of a call on it.
            field_read = _Part(kind="field", symbol=defining[0])
            field_read._typed = defining[1]
            return field_read
        if isinstance(node, ast.List | ast.Tuple):
            # A list's `*x` element is every element of `x`, unpacked there (D00 §5 `array`).
            elements = [
                self._value(element.value, scope).model_copy(
                    update={"keyword": _UNPACKED_POSITIONAL}
                )
                if isinstance(element, ast.Starred) and isinstance(node, ast.List)
                else self._value(element, scope)
                for element in node.elts
            ]
            typed = self._literal_type(node, node.elts, elements, scope)
            if isinstance(node, ast.Tuple) and any(
                isinstance(element, ast.Starred) for element in node.elts
            ):
                return _part(typed)
            found = _Part(kind="array", elements=elements, symbol=_LITERAL_CLASSES[type(node)])
            found._typed = typed
            return found
        if isinstance(node, ast.Dict | ast.Set):
            children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
            read = {id(child): self._value(child, scope) for child in children}
            if isinstance(node, ast.Set):
                return _part(
                    self._literal_type(node, node.elts, [read[id(e)] for e in node.elts], scope)
                )
            keys = [None if k is None else read[id(k)] for k in node.keys]
            return _part(self._dict_type(node, keys, [read[id(v)] for v in node.values], scope))
        if isinstance(node, ast.Lambda):
            return self._lambda(node, scope)
        if isinstance(node, ast.IfExp):
            self._value(node.test, scope)
            tested = scope.flow.here()
            outside = scope.guards
            arms = [self._guard(node.test, holds, scope) for holds in (True, False)]
            scope.guards = outside if arms[0] is None else (*outside, arms[0])
            chosen = self._value(node.body, scope)
            ends = [scope.flow.here()]
            scope.flow.at(tested)
            scope.guards = outside if arms[1] is None else (*outside, arms[1])
            other = self._value(node.orelse, scope)
            scope.guards = outside
            scope.flow.join([*ends, scope.flow.here()])
            return _merge([_under(chosen, arms[0]), _under(other, arms[1])])
        if isinstance(node, ast.BoolOp):
            # Each value is read only where the ones before it did not decide.
            values: list[CallArgument] = []
            ends_at: list[int | None] = []
            before: list[CallGuard | None] = []
            decides = isinstance(node.op, ast.Or)
            # An `isinstance` operand of an `and` narrows the operands after it (R33).
            narrowed: list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]] = []
            for position, operand in enumerate(node.values):
                value = self._value(operand, scope)
                last = position == len(node.values) - 1
                # The operand is the result where the ones before it did not decide, and it
                # decided itself (not the last one, which is the result either way).
                own = [] if last else [self._guard(operand, decides, scope)]
                value = _under(value, *before, *own)
                before.append(self._guard(operand, not decides, scope))
                values.append(value)
                ends_at.append(scope.flow.here())
                if not decides and not last:
                    narrowed.extend(self._narrow_in(operand, scope))
            self._unnarrow_after(narrowed, scope)
            scope.flow.join(ends_at)
            return _merge(values)
        if isinstance(node, ast.Await):
            written = len(self.facts)
            awaited = self._value(node.value, scope)
            if not isinstance(node.value, ast.Call):
                return self._await_value(node.value, awaited, scope)
            if awaited.source is not None:
                self._awaited_call(awaited.source, written, scope)
            return awaited
        if isinstance(node, ast.Yield):
            # What the generator hands out (N10); the expression's own value is what the
            # caller sends back in, which no fact names.
            yielded = (
                CallArgument(kind="null") if node.value is None else self._value(node.value, scope)
            )
            if scope.frame is not None and scope.frame.generator:
                self._return(yielded, scope, yielded=True)
            return _UNKNOWN
        if isinstance(node, ast.NamedExpr):
            value = self._value(node.value, scope)
            self._store(node.target, value, scope)
            return value
        if isinstance(node, _COMPREHENSIONS):
            return self._comprehension(node, scope)
        if isinstance(node, ast.Subscript):
            return self._subscript(node, scope)
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Attribute):
            texts = _compared_texts(node)
            written = len(self.facts)
            left = self._value(node.left, scope)
            at = len(self.facts) - 1 if len(self.facts) > written else None
            site = None if at is None else self.facts[at]
            others = [self._value(comparator, scope) for comparator in node.comparators]
            if (
                at is not None
                and isinstance(site, CallSiteFact)
                and site.result is not None
                and site.result == left.source
                and not site.arguments
            ):
                # The read's value goes nowhere but into this comparison (D00 §5
                # `compared_with`, `compared_to`).
                if texts is not None:
                    self.facts[at] = site.model_copy(update={"compared_with": texts})
                    self._compared[id(node)] = site.ordinal
                elif (
                    len(node.ops) == 1
                    and isinstance(node.ops[0], ast.Eq | ast.NotEq | ast.In | ast.NotIn)
                    and _is_dotted(node.comparators[0])
                    and others[0].kind != _UNKNOWN.kind
                ):
                    self.facts[at] = site.model_copy(
                        update={"compared_to": CallArgument(**others[0].model_dump())}
                    )
                    self._compared[id(node)] = site.ordinal
            return _UNKNOWN
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._value(child, scope)
        return _UNKNOWN

    def _parameter_values(self, written: ast.arguments, scope: Scope) -> ParameterValues:
        """What a `def` or a `lambda` evaluates for its parameters where it is defined, in
        `scope`, the body that runs it (plan 2026-11-08 N1): each default, then each
        annotation that is not a plain type (`_annotation_value`), in Python's order. Every
        call in them is written there, and each parameter's value names it."""
        positional = [*written.posonlyargs, *written.args]
        defaults: dict[str, CallArgument] = {}
        # `defaults` fill the last positional parameters; `kw_defaults` is None where a
        # keyword-only parameter has none.
        for argument, default in zip(
            positional[len(positional) - len(written.defaults) :], written.defaults, strict=True
        ):
            defaults[argument.arg] = self._value(default, scope)
        for keyword, given in zip(written.kwonlyargs, written.kw_defaults, strict=True):
            if given is not None:
                defaults[keyword.arg] = self._value(given, scope)
        annotated: dict[str, CallArgument] = {}
        everyone = [*positional, written.vararg, *written.kwonlyargs, written.kwarg]
        for parameter in everyone:
            if parameter is not None and parameter.annotation is not None:
                value = self._annotation_value(parameter.annotation, scope)
                if value is not None:
                    annotated[parameter.arg] = value
        return ParameterValues(defaults, annotated)

    def _annotation_value(self, annotation: ast.expr, scope: Scope) -> CallArgument | None:
        """An annotation's value where it is not a plain type (N2): an `Annotated[...]` is the
        `__class_getitem__` call that makes it; a name bound to a module-level type alias, of
        this file or another file of the module (`DbSession`), is that alias's `field`. None
        for any other annotation, whose value the type already says."""
        if isinstance(annotation, ast.Subscript) and isinstance(
            annotation.value, ast.Name | ast.Attribute
        ):
            targets = self._targets(annotation.value, scope)
            if targets is not None and len(targets) == 1 and is_typing(targets[0], "Annotated"):
                return self._type_form(annotation, scope)
            return None
        if not isinstance(annotation, ast.Name | ast.Attribute):
            return None
        targets = self._targets(annotation, scope)
        if targets is None or len(targets) != 1:
            return None
        target = targets[0]
        member = target.member
        if member is None:
            return None
        if target.kind == "type_alias":
            return _reference(target)
        headers = self._context.index.headers
        if (
            target.kind is None
            and headers is not None
            and self._context.index.owns(target.module)
            and headers.names_an_alias(target.module, member)
        ):
            return _reference(target)
        return None

    def _concat(self, parts: list[ast.expr], scope: Scope) -> CallArgument:
        """A string the code assembles: the template with `{}` for each value, and the
        `dynamic` site whose arguments are those values (D00 §5 `concat`). With no value
        in it, it is the string itself, as javac folds a constant concatenation. Where its
        text holds `{}` beside a value, the template cannot tell it from a hole: unread."""
        template: list[str] = []
        operands: list[CallArgument] = []
        for part in parts:
            pieces = part.values if isinstance(part, ast.JoinedStr) else [part]
            for piece in pieces:
                if isinstance(piece, ast.Constant) and isinstance(piece.value, str):
                    template.append(piece.value)
                    continue
                written = piece.value if isinstance(piece, ast.FormattedValue) else piece
                operands.append(self._value(written, scope))
                template.append(_HOLE)
        text = "".join(template)
        if not operands:
            return CallArgument(kind="string", value=text)
        if text.count(_HOLE) != len(operands):
            # The text holds a `{}` (`{{}}`), which the template cannot tell from a hole.
            return _UNKNOWN
        site = Callee(_target(_STRING, _FORMAT), "dynamic")
        produced = self._invoke(site, operands, scope)
        return CallArgument(kind="concat", value=text, source=produced.source)

    def _format(self, node: ast.Call, scope: Scope) -> CallArgument | None:
        """`"...".format(...)` on a string literal: the template its text makes, each
        replacement field a `{}` filled by its argument, by position, by number or by name
        (D00 §5 `concat`, as `_concat` writes it). None, the call unread as before, where a
        field has a conversion, a format spec, an attribute or an index, where automatic and
        numbered fields are mixed, where an argument is unpacked, or where a field has no
        argument: Python raises for the last two of those, and the others make text this
        reader does not model. So is a text that holds `{}` (`{{}}`) beside a field: the
        template cannot tell it from a hole (OI-519)."""
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == _FORMAT
            and isinstance(func.value, ast.Constant)
            and isinstance(func.value.value, str)
            and not any(isinstance(a, ast.Starred) for a in node.args)
            and all(k.arg is not None for k in node.keywords)
        ):
            return None
        named = {str(k.arg): k.value for k in node.keywords}
        try:
            fields = list(string.Formatter().parse(func.value.value))
        except ValueError:
            return None
        template: list[str] = []
        holes: list[ast.expr] = []
        automatic, numbered = 0, False
        filled: ast.expr | None
        for literal, name, spec, conversion in fields:
            template.append(literal)
            if name is None:
                continue
            if spec or conversion is not None:
                return None
            if name == "":
                filled = node.args[automatic] if automatic < len(node.args) else None
                automatic += 1
            elif name.isdigit():
                numbered = True
                filled = node.args[int(name)] if int(name) < len(node.args) else None
            elif name.isidentifier():
                filled = named.get(name)
            else:
                return None
            if filled is None or (automatic > 0 and numbered):
                return None
            holes.append(filled)
            template.append(_HOLE)
        if "".join(template).count(_HOLE) != len(holes):
            # The text holds a `{}` (`{{}}`), which the template cannot tell from a hole.
            return None
        # Python evaluates every argument, in the order written, before it formats.
        values = {id(a): self._value(a, scope) for a in [*node.args, *named.values()]}
        text = "".join(template)
        if not holes:
            return CallArgument(kind="string", value=text)
        site = Callee(_target(_STRING, _FORMAT), "dynamic")
        produced = self._invoke(site, [values[id(h)] for h in holes], scope)
        return CallArgument(kind="concat", value=text, source=produced.source)

    def _sum(self, parts: list[ast.expr], scope: Scope) -> CallArgument:
        """`a + b` with no text in it. Where one operand is known to be a list (written as
        one, or a module-level name of this file every write of which is one or that this
        body last wrote as one), every operand
        is: `list.__add__` takes a list alone, so code where one is not raises. The value is
        then the list it makes (D00 §5 `array`): a written list's elements in place, each
        other operand as its own entry marked `*`, unpacked there. Any other sum is unread."""
        values = [self._value(part, scope) for part in parts]
        if not any(self._is_list(value, scope) for value in values):
            return _UNKNOWN
        elements: list[CallArgument] = []
        for part, value in zip(parts, values, strict=True):
            if isinstance(part, ast.List) and value.kind == "array":
                elements.extend(value.elements or [])
            else:
                elements.append(value.model_copy(update={"keyword": _UNPACKED_POSITIONAL}))
        found = _Part(kind="array", elements=elements, symbol=_LITERAL_CLASSES[ast.List])
        found._typed = TypeRef(symbol=_LITERAL_CLASSES[ast.List])
        return found

    def _is_list(self, value: CallArgument, scope: Scope) -> bool:
        typed = _type_of(value, scope)
        if typed is None and value.kind == "field" and value.symbol is not None:
            read = str(value.symbol)
            if read in self._lists:
                # The module-level name was last written as a list in this body.
                return True
            if owner_of(read) == type_symbol(Target(self._context.here)):
                typed = self._module_answer(member_name(read))
        if isinstance(typed, TypeRef) and typed.symbol != TYPE_OF:
            typed = typed.symbol
        return typed == _LITERAL_CLASSES[ast.List]

    def _lambda(self, node: ast.Lambda, scope: Scope) -> CallArgument:
        """A `lambda` is a method of its own, named as javac names a lambda body
        (`lambda$<method>$<n>`, numbered per method); its value is its one return."""
        values = self._parameter_values(node.args, scope)
        prefix = scope.frame.prefix if scope.frame is not None else _PREFIXES[CLINIT]
        name = f"lambda${prefix}${scope.body.lambdas}"
        scope.body.lambdas += 1
        descriptor = method_descriptor(scope.owner, name, PY_SIGNATURE)
        self._method_known(descriptor, scope.owner, name)
        self._symbol(
            descriptor,
            ConstructKind.METHOD,
            scope.owner,
            node.lineno,
            node.end_lineno or node.lineno,
            signature=self._signature(node, scope.types, skip_first=False, values=values),
            modifiers={"abstract": False, "static": True, "varargs": node.args.vararg is not None},
        )
        made = self._closure(node, descriptor, scope)
        frame = self._frame(node.args, [], scope, scope.types, name, receiver_taken=False)
        self._hold_captured(node, frame)
        inner = Scope(
            owner=scope.owner,
            types=scope.types,
            body=self._body(self._full(descriptor)),
            class_path=scope.class_path,
            frame=frame,
        )
        self._return(self._value(node.body, inner), inner)
        self._positions(inner)
        return made

    def _comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp, scope: Scope
    ) -> CallArgument:
        """A comprehension runs in the method that holds it (PEP 709). Its own names
        hold one element at a time, and are gone after it."""
        frame = scope.frame
        flow = scope.flow
        saved = (dict(frame.values), set(frame.local_names)) if frame is not None else None
        # Each `for` is a loop; an `if` that is false takes its next element. A generator
        # expression runs its elements when it is consumed, possibly after this body ended.
        lazy = isinstance(node, ast.GeneratorExp)
        loops = []
        for generator in node.generators:
            asynchronous = bool(generator.is_async)
            iterator = self._iterate(generator.iter, scope, asynchronous=asynchronous)
            loops.append(flow.loop())
            if lazy and len(loops) == 1:
                # Its `iter()` runs now; every `next()` runs when it is consumed, so none
                # of them is on this body's way to its end.
                flow.loop_tested(loops[-1])
                flow.defer(True)
                element = self._step(iterator, scope, asynchronous)
            else:
                element = self._step(iterator, scope, asynchronous)
                flow.loop_tested(loops[-1])
            self._store(generator.target, element, scope, evaluate=False)
            for condition in generator.ifs:
                self._value(condition, scope)
                flow.loop_test(loops[-1])
        parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        made = [(part, self._value(part, scope)) for part in parts]
        typed = [self._element_type(part, value, scope) for part, value in made]
        if lazy:
            flow.defer(False)
        # An exhausted inner loop takes the outer loop's next element.
        for loop in reversed(loops):
            flow.loop_body_end(loop)
        flow.loop_end(loops[0])
        if frame is not None and saved is not None:
            frame.values, frame.local_names = saved
        if lazy:
            return _UNKNOWN
        # The object it builds is its class, with the type of what each pass adds.
        symbol = _COMPREHENSION_CLASSES[type(node)]
        if any(part is None for part in typed):
            return _part(TypeRef(symbol=symbol))
        return _part(TypeRef(symbol=symbol, arguments=[p for p in typed if p is not None]))

    # -- container literals (OI-324 part 2) ----------------------------------------------

    def _literal_type(
        self,
        node: ast.List | ast.Tuple | ast.Set,
        written: list[ast.expr],
        elements: list[CallArgument],
        scope: Scope,
    ) -> TypeRef:
        """The type a list, tuple or set literal builds: its class, with its elements'
        types where every one is known. Several types are their union (a closed list, never
        one of them); a tuple keeps them by position. An empty literal, a starred element or
        an element of no known type gives the class alone."""
        symbol = _LITERAL_CLASSES[type(node)]
        if not written or any(isinstance(element, ast.Starred) for element in written):
            return TypeRef(symbol=symbol)
        types = [self._element_type(w, e, scope) for w, e in zip(written, elements, strict=True)]
        if any(found is None for found in types):
            return TypeRef(symbol=symbol)
        if isinstance(node, ast.Tuple):
            return TypeRef(symbol=symbol, arguments=[t for t in types if t is not None])
        joined = union_of(list(types))
        return TypeRef(symbol=symbol, arguments=[] if joined is None else [joined])

    def _dict_type(
        self,
        node: ast.Dict,
        keys: list[CallArgument | None],
        values: list[CallArgument],
        scope: Scope,
    ) -> TypeRef:
        """A dict literal's type: `dict[K, V]` where every key and value has a known type,
        each the union of what is written; an unpacked `**mapping` or an unknown one gives
        `dict` alone."""
        dict_type = TypeRef(symbol=_LITERAL_CLASSES[ast.Dict])
        if not keys or any(key is None for key in keys):
            return dict_type
        key_types = [
            self._element_type(w, k, scope)
            for w, k in zip(node.keys, keys, strict=True)
            if w is not None and k is not None
        ]
        value_types = [
            self._element_type(w, v, scope) for w, v in zip(node.values, values, strict=True)
        ]
        joined = [union_of(list(key_types)), union_of(list(value_types))]
        if any(t is None for t in [*key_types, *value_types]) or any(j is None for j in joined):
            return dict_type
        return dict_type.model_copy(update={"arguments": [j for j in joined if j is not None]})

    def _element_type(self, node: ast.expr, value: CallArgument, scope: Scope) -> TypeRef | None:
        """The type of one element the code writes: a literal's own class, else what the
        scanner knows of the value (`_typed`). None where it is not known."""
        if isinstance(node, ast.Constant):
            if node.value is None:
                return TypeRef(symbol=_NONE, nullable=True)
            literal = type(node.value)
            if literal in (str, int, float, bool, bytes, complex):
                return TypeRef(symbol=f"{BUILTINS}/{literal.__name__}#")
            return None
        if value.kind in ("string", "concat"):
            return TypeRef(symbol=_STRING)
        return self._typed(node, value, scope)

    # -- names ---------------------------------------------------------------------------

    def _is_self(self, node: ast.expr, scope: Scope) -> bool:
        """Whether `node` is the method's receiver. A nested function or a `lambda` sees
        the receiver of the method that holds it, as a JVM lambda body sees `this`."""
        if not isinstance(node, ast.Name):
            return False
        current = scope.frame
        while current is not None:
            if node.id in current.global_names:
                return False
            if node.id in current.local_names:
                return node.id == current.self_name and current.values.get(node.id) is _SELF
            current = current.enclosing
        return False

    def _class_receiver(self, node: ast.Name, scope: Scope) -> bool:
        """Whether the receiver `node` names is a class (`cls` of a `@classmethod`)."""
        current = scope.frame
        while current is not None:
            if node.id in current.local_names:
                return current.class_receiver
            current = current.enclosing
        return False

    def _local(self, name: str, frame: Frame | None) -> CallArgument | None:
        """The value of a function's own name, or None where `name` is not one. A name
        of an enclosing function is the parameter that holds it (`_closure`), except a
        function with no capture or a class it defines, which is named directly."""
        current, nested = frame, False
        while current is not None:
            if name in current.global_names:
                return None
            if name in current.local_names:
                value = current.values.get(name, _UNKNOWN)
                if value is _SELF:
                    return _UNKNOWN
                if nested and frame is not None and name in frame.captured:
                    return CallArgument(kind="parameter", value=frame.captured[name])
                if nested and value.kind not in ("lambda", "class"):
                    return _UNKNOWN
                if nested and value.kind == "lambda" and value.source is not None:
                    # A function of the enclosing body is named by its body alone: where it
                    # was made, with what it captured, is that body's own value id.
                    return CallArgument(kind="lambda", symbol=value.symbol, captures=0)
                if name in current.mutable:
                    # A list can change once it is handed out, as a JVM array that
                    # reaches another call does: the first read gets the literal, a
                    # later read gets `unresolved`.
                    current.mutable.discard(name)
                    # Its class does not change; what it holds may have (OI-324 part 2).
                    typed = value._typed if isinstance(value, _Part) else None
                    current.values[name] = (
                        _UNKNOWN if typed is None else _part(TypeRef(symbol=typed.symbol))
                    )
                return value
            current, nested = current.enclosing, True
        return None

    def _targets(self, node: ast.expr, scope: Scope) -> tuple[Target, ...] | None:
        """The symbols a written name or dotted name refers to, through the function's
        own imports and then the module's names. None where its first name is a local
        value: it is followed as a value, not as a symbol."""
        head = node
        while isinstance(head, ast.Attribute):
            head = head.value
        if not isinstance(head, ast.Name):
            return None
        if isinstance(node, ast.Attribute):
            prefix = self._targets(node.value, scope)
            if prefix is None or not prefix or not all(map(self._names_a_namespace, prefix)):
                # An attribute of a value: no symbol names it.
                return None
        current = scope.frame
        while current is not None:
            if head.id in current.global_names:
                break
            if head.id in current.imported:
                local = {head.id: Binding(current.imported[head.id])}
                return resolve(node, local, self._context.index)
            if head.id in current.local_names:
                return None
            current = current.enclosing
        return scope.types.lookup(node)

    def _names_a_namespace(self, target: Target) -> bool:
        """Whether an attribute of `target` is a member a symbol names: `target` is a
        module, a class, or a member of a library module, which the import rule reads as
        a module (`imports.member_of`). A variable's attribute is a value's."""
        return (
            target.member is None
            or target.kind == "class"
            or _is_builtin_class(target)
            or (target.kind is None and not self._context.index.owns(target.module))
        )

    def _declared(self, node: ast.expr, scope: Scope) -> TypeRef | None:
        """The type written for a local name, where one is written; for a module-level
        name, the class its file writes to it."""
        if (
            isinstance(node, ast.Name)
            and scope.frame is not None
            and node.id in scope.frame.local_names
        ):
            return scope.frame.declared.get(node.id)
        if (
            isinstance(node, ast.Attribute)
            and scope.frame is not None
            and node.attr in scope.frame.fields
            and self._is_self(node.value, scope)
        ):
            # An `isinstance` test chose this path: the attribute is that class here.
            return scope.frame.fields[node.attr]
        if isinstance(node, ast.Name):
            targets = self._targets(node, scope)
            if targets is not None and len(targets) == 1:
                typed = self._module_type(targets[0])
                if isinstance(typed, TypeRef):
                    return typed
                if isinstance(typed, str):
                    return TypeRef(symbol=typed)
                return self._project_variable(targets[0])
        if isinstance(node, ast.Attribute) and _is_dotted(node):
            # `os.environ[...]`: a variable of a library module, typed by its own file.
            targets = self._targets(node, scope)
            if targets is not None and len(targets) == 1 and targets[0].kind in (None, "variable"):
                return self._library_variable(targets[0])
        return None

    def _typed(self, node: ast.expr, value: CallArgument, scope: Scope) -> TypeRef | None:
        """The type of a value the code passes on, where the scanner knows it: the type
        written for the name, else the type of what produced the value."""
        declared = self._declared(node, scope) if isinstance(node, ast.Name) else None
        found = declared or known_type(value, scope)
        if found is None and value.kind == "lambda" and value.symbol is not None:
            # A function of the module, as the callable it is (`type_solving`).
            return function_type(self._project_return(str(value.symbol)))
        return found

    # -- iteration and subscripts (OI-324) ---------------------------------------------

    def _iterate(self, iterable: ast.expr, scope: Scope, *, asynchronous: bool) -> CallArgument:
        """`iter(xs)`: the value, then `type(xs).__iter__(xs)`; the iterator it gives."""
        value = self._value(iterable, scope)
        name = _ASYNC_ITER if asynchronous else _ITER
        return self._invoke(self._protocol(value, name, iterable, scope), [], scope)

    def _step(self, iterator: CallArgument, scope: Scope, asynchronous: bool) -> CallArgument:
        """`next(it)`, at the head of each pass: the element. `async for` awaits what
        `__anext__` returns, so the element has the awaited type."""
        name = _ASYNC_NEXT if asynchronous else _NEXT
        element = self._invoke(self._on_value(iterator, name, scope), [], scope)
        if asynchronous and element.source is not None:
            self._await_type(element.source, scope, step=True)
        return element

    def _awaited_call(self, result: int, written: int, scope: Scope) -> None:
        """`await f()` (U8): the call that gave `result` is marked `awaited` (D00 §5), and the
        value has the awaited type (`_await_type`)."""
        for at in range(len(self.facts) - 1, written - 1, -1):
            site = self.facts[at]
            if isinstance(site, CallSiteFact) and site.result == result:
                self.facts[at] = site.model_copy(update={"awaited": True})
                self._await_type(result, scope)
                return

    def _await_value(self, node: ast.expr, value: CallArgument, scope: Scope) -> CallArgument:
        """`await <name>` (`t = f(); await t`, inside U8): Python calls the value's
        `__await__`, written as that protocol call (as `async for` writes `__anext__`), marked
        `awaited`; its result is the value read through `await`, typed by `_await_type`. The
        name itself keeps its value (`t.cancel()`)."""
        typed = self._typed(node, value, scope)
        written = len(self.facts)
        result = self._invoke(self._on_value(value, AWAIT, scope, declared=typed), [], scope)
        if result.source is None:
            return result
        for at in range(len(self.facts) - 1, written - 1, -1):
            site = self.facts[at]
            if isinstance(site, CallSiteFact) and site.result == result.source:
                self.facts[at] = site.model_copy(update={"awaited": True})
                break
        scope.body.returned.pop(result.source, None)
        if typed is not None:
            scope.body.returned[result.source] = typed
        if value.kind == "unresolved" and value.source in scope.body.coroutines:
            scope.body.coroutines.add(result.source)
        self._await_type(result.source, scope)
        return result

    def _await_type(self, result: int, scope: Scope, *, step: bool = False) -> None:
        """The type awaiting the value `result` gives, from written signatures only (U8, and
        `async for`'s step): a written `Awaitable[X]` or `Coroutine[..., X]`'s last argument,
        else what the class's `__await__`, found through its lookup order, writes its
        `Generator` to return. Never the awaitable class itself: where no such type is
        written, the value has none. A call of a library `async def` is not read again: its
        written return is the awaited value (U9). A class that defines no `__await__` keeps its type: it is
        what the `async def` that gave it writes it returns, the facts' reading of `async
        def`; so does a class whose order is not read, as before, except for `async for`'s
        `step`, which drops it, as before (review 1, minor 6)."""
        typed = scope.body.returned.get(result)
        if typed is None or result in scope.body.coroutines:
            # An `async def`'s call is already its written return, the awaited value (U9).
            return
        awaited: TypeRef | None = typed
        if typed.symbol in AWAITABLES:
            awaited = typed.arguments[-1] if typed.arguments else None
        else:
            order = self._hierarchy.order(typed.symbol)
            shapes = None if order is None else [self._hierarchy.shape_of(e.symbol) for e in order]
            if step and (shapes is None or not all(shapes)):
                awaited = None
            elif shapes is not None and all(shapes) and any(AWAIT in _members(s) for s in shapes):
                found = self._returns_on(typed, AWAIT, [], [], unpacked=False)
                awaited = (
                    found.arguments[-1]
                    if isinstance(found, TypeRef)
                    and found.symbol == GENERATOR
                    and len(found.arguments) == 3
                    else None
                )
        if awaited is None:
            scope.body.returned.pop(result, None)
        else:
            scope.body.returned[result] = awaited

    def _protocol(self, value: CallArgument, name: str, node: ast.expr, scope: Scope) -> Callee:
        """A protocol method Python looks up on the value's type. A class's own type is its
        metaclass, which this scanner does not read, so on a class the owner is left to
        the resolver."""
        if value.kind == "class":
            return Callee(_target(None, name), "virtual", scope.body.value_id())
        on_self = isinstance(node, ast.Attribute) and self._is_self(node.value, scope)
        return self._on_value(
            value,
            name,
            scope,
            declared=self._declared(node, scope),
            on_self=on_self,
            protocol=True,
        )

    def _subscript(
        self,
        node: ast.Subscript,
        scope: Scope,
        name: str = _GETITEM,
        stored: CallArgument | None = None,
    ) -> CallArgument:
        """`xs[i]` is `type(xs).__getitem__(xs, i)`; a store `xs[i] = v` is `__setitem__(i, v)`
        and `del xs[i]` is `__delitem__(i)` (`name`, `stored`). A slice is a `slice` object, which the
        argument grammar does not hold: it is `unresolved`, with the type `slice` for the
        overload it chooses. `pair[1]` on a `tuple[A, B]` is that position's type, the
        typing specification's rule for a tuple. Subscripting a class or a typing form
        (`list[int]`, `Optional[X]`) makes a type: the static call `<form>#__class_getitem__`
        (`_class_getitem`)."""
        if name == _GETITEM and self._names_a_type_form(node.value, scope):
            form = self._form(node.value, scope)
            if form is not None:
                return self._class_getitem(form, node, scope)
            self._value(node.value, scope)
            self._value(node.slice, scope)
            return _UNKNOWN
        container = self._value(node.value, scope)
        if name == _GETITEM and container.kind == "class" and container.symbol is not None:
            return self._class_getitem(container.symbol, node, scope)
        if isinstance(node.slice, ast.Slice):
            for bound in (node.slice.lower, node.slice.upper, node.slice.step):
                if bound is not None:
                    self._value(bound, scope)
            index: CallArgument = _UNKNOWN
            index_type: TypeRef | None = _SLICE
        else:
            index = self._value(node.slice, scope)
            index_type = self._typed(node.slice, index, scope)
        callee = self._protocol(container, name, node.value, scope)
        arguments = [index] if stored is None else [index, stored]
        result = self._invoke(callee, arguments, scope, types=[index_type])
        held = callee.typed
        if (
            held is not None
            and held.symbol == TUPLE
            and len(held.arguments) > 1
            and index.kind == "int"
            and isinstance(index.value, int)
            and -len(held.arguments) <= index.value < len(held.arguments)
            and result.source is not None
        ):
            scope.body.returned[result.source] = held.arguments[index.value]
        return result

    def _type_form(self, node: ast.expr, scope: Scope) -> CallArgument:
        """A type expression (ruling R37): a class base, `cast`'s type, `isinstance`'s
        class. A subscript in it makes a type (`__class_getitem__`), whatever its name
        binds to, so it is no `__getitem__` call: it is the form's `__class_getitem__` where the
        form is named (`_form`), and its parts read as before where it is not. Any other part
        is read as a value."""
        if isinstance(node, ast.Subscript):
            form = self._form(node.value, scope)
            if form is not None:
                return self._class_getitem(form, node, scope)
            self._type_form(node.value, scope)
            self._type_form(node.slice, scope)
            return _UNKNOWN
        if isinstance(node, ast.Tuple) or (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)
        ):
            for part in node.elts if isinstance(node, ast.Tuple) else [node.left, node.right]:
                self._type_form(part, scope)
            return _UNKNOWN
        return self._value(node, scope)

    def _class_object_form(self, node: ast.expr, scope: Scope) -> TypeRef | None:
        """The type of a type expression that names one class, as the annotation reader reads
        it (a forward reference `"Client"`, `Client | None`): the class object `type[C]`
        (`cast(Client, v)` is `cast(typ: type[_T], ...)` given `type[Client]`). None for any
        other form."""
        named = type_ref(node, scope.types)
        if named is None or _class_of(named) is None or named.arguments:
            return None
        return TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=named.symbol)])

    def _class_getitem(self, form: str, node: ast.Subscript, scope: Scope) -> CallArgument:
        """`form[a, b]` evaluated: the static call `<form>#__class_getitem__` (plan 2026-11-08
        N2), one argument per index element in written order, each read as a type expression
        is (`Annotated[int, Depends(f)]` writes `Depends(f)` and hands its result on). Its
        result is the type form."""
        written = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        arguments = [self._type_form(element, scope) for element in written]
        return self._invoke(Callee(_target(form, _CLASS_GETITEM), "static"), arguments, scope)

    def _form(self, node: ast.expr, scope: Scope) -> str | None:
        """The one type form `node` names, as `_names_a_type_form` reads it: a class of this
        file, a builtin class, a typing form or a library class. None where it names none of
        them, or several: the form is not known, and no call is written for it."""
        if not self._names_a_type_form(node, scope):
            return None
        targets = self._targets(node, scope)
        return type_symbol(targets[0]) if targets is not None and len(targets) == 1 else None

    def _names_a_type_form(self, node: ast.expr, scope: Scope) -> bool:
        """Whether `node` names a class or one of typing's forms, whose subscript is a
        type: a class of this file, a builtin, a typing form, or a class a library
        defines. A name imported from another file of the module may be a class too; the
        resolver tells (ruling R37)."""
        if not isinstance(node, ast.Name | ast.Attribute):
            return False
        targets = self._targets(node, scope)
        return bool(targets) and all(
            t.kind == "class"
            or _is_builtin_class(t)
            or t.module in _TYPING_MODULES
            or self._library_class(t)
            for t in targets or ()
        )

    def _library_class(self, target: Target) -> bool:
        index = self._context.index
        return (
            target.kind is None
            and target.member is not None
            and index.libraries is not None
            and not index.owns(target.module)
            and index.libraries.shape_of(type_symbol(target)) is not None
        )

    def _module_class(self, target: Target) -> str | None:
        """The class whose instance (or, for a class object, whose class) a module-level
        name of this file holds: the owner of a call made on the name."""
        typed = self._module_type(target)
        if typed is None:
            typed = self._library_variable(target)
        if isinstance(typed, TypeRef):
            return _class_of(typed)
        return typed if isinstance(typed, str) else None

    def _held_class(self, target: Target) -> str | None:
        """The class `X` a module-level name of another file of the module holds, where every
        write in that file gives it a written `type[X]` (`project.ProjectHeaders`). A write
        in a third file is not seen (design 2026-11-06-reading-decorators §3b): the resolver
        follows the name's writes."""
        headers = self._context.index.headers
        if (
            headers is None
            or target.member is None
            or "." in target.member
            or target.module == self._context.here
        ):
            return None
        return headers.class_object(target.module, target.member)

    def _library_variable(self, target: Target) -> TypeRef | None:
        """The class a variable of a LIBRARY module is written to hold, as its own file writes
        it (R16): the question `_module_type` answers for this file's names, answered for
        another module's from that module's text."""
        libraries = self._context.index.libraries
        if libraries is None or self._context.index.owns(target.module):
            return None
        return libraries.variable_type(target)

    def _project_variable(self, target: Target) -> TypeRef | None:
        """The class a module-level name of ANOTHER file of the module holds, where that file
        writes it from one construction of one class (`settings = Settings()`, ruling R23):
        the question `_library_variable` answers for a library's names."""
        headers = self._context.index.headers
        if (
            headers is None
            or target.member is None
            or "." in target.member
            or target.module == self._context.here
            or target.kind not in (None, "variable")
        ):
            return None
        held = headers.variable_class(target.module, target.member)
        return None if held is None else TypeRef(symbol=held)

    def _module_type(self, target: Target) -> "ModuleType | None":
        """The type every write in this file gives the module-level name `target`, where
        it is one of this file's own names; None for any other target."""
        if (
            target.module != self._context.here
            or target.member is None
            or "." in target.member
            or target.kind not in ("variable", "function")
        ):
            return None
        return self._module_answer(target.member)

    def _module_answer(self, name: str) -> "ModuleType | None":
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

    def _module_write(self, name: str, value: CallArgument, scope: Scope) -> None:
        """A module-level name written in this file, with the type of the value. A value
        read from another module-level name of this file (`alias = module`) has that name's
        type, settled by the same readings."""
        typed = _type_of(value, scope)
        known = known_type(value, scope)
        if isinstance(typed, str) and known is not None and known.symbol == typed:
            # A generic instance keeps its type arguments (`_lru_cache_wrapper[Session]`): a
            # call on the name fills the class's type variables with them.
            typed = known if known.arguments else typed
        if typed is None and value.kind == "unresolved" and value.source is not None:
            # A call of a `def` that declares `-> X` gives an `X` (OI-444).
            typed = _class_of(scope.body.declared.get(value.source))
        if typed is None and value.kind == "field" and value.symbol is not None:
            read = str(value.symbol)
            if owner_of(read) == type_symbol(Target(self._context.here)):
                typed = self._module_answer(member_name(read))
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

    def module_types(self) -> dict[str, "ModuleType"]:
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


# -- helpers -------------------------------------------------------------------------------


def _target(owner: str | None, name: str) -> CallTarget:
    return CallTarget(owner=owner, name=name, descriptor=PY_SIGNATURE)


def _type_of(value: CallArgument, scope: Scope) -> "ModuleType | None":
    """The type of a value this body made: a constructed object's class, or the class or
    callable a call's written signature gives. A call written to give `type[X]` gives the
    class object `X` (ruling R17): a function of this file that declares it too, since the
    written type fixes the class, where an instance type it declares names no owner
    (`Callee.hinted`). None for any other value."""
    if value.kind == "instance":
        return value.symbol
    if isinstance(value, _Part):
        return _class_of(value._typed)
    if value.kind == "unresolved" and value.source is not None:
        typed = scope.body.returned.get(value.source)
        if typed is None:
            held = _class_object(scope.body.declared.get(value.source))
            return held or scope.body.callables.get(value.source)
        return _class_object(typed) or _class_of(typed)
    return None


def _class_object_held(typed: TypeRef | None) -> TypeRef | None:
    """What a class object (`type[X]`) holds: `X`; for a union of class objects
    (`type[A] | type[B]`), the union of what each holds. None for any other type."""
    if typed is None:
        return None
    if typed.symbol == TYPE_OF and len(typed.arguments) == 1:
        return typed.arguments[0]
    if typed.symbol == UNION and typed.arguments:
        held = [_class_object_held(member) for member in typed.arguments]
        if all(one is not None for one in held):
            return typed.model_copy(update={"arguments": held})
    return None


def _class_object(typed: TypeRef | None) -> TypeRef | None:
    """`type[X]` for one class `X`, as a module-level name holding the class object is
    typed; None for anything else."""
    if typed is None or typed.symbol != TYPE_OF or len(typed.arguments) != 1:
        return None
    held = _class_of(typed.arguments[0])
    return None if held is None else TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=held)])


def _members(shape: ClassShape | None) -> frozenset[str]:
    return frozenset() if shape is None else shape.members


def known_type(value: CallArgument, scope: Scope) -> TypeRef | None:
    """The whole type of a value this body made, type arguments and all: a constructed
    object's, a library call result's, or a tuple part's. None for any other value."""
    if isinstance(value, _Part):
        return value._typed
    if value.source is None:
        return None
    if value.kind == "instance" and value.symbol is not None:
        return scope.body.returned.get(value.source) or TypeRef(symbol=value.symbol)
    if value.kind == "unresolved":
        return scope.body.returned.get(value.source)
    return None


def _parts(value: CallArgument, targets: list[ast.expr], scope: Scope) -> list[TypeRef] | None:
    """The types a tuple target's names take by position: those of a `tuple[A, B]` of as
    many parts. None where the value's type says no arity (`tuple[A, ...]`, a list) or a
    name is starred."""
    typed = known_type(value, scope)
    if typed is None and value.kind == "unresolved" and value.source is not None:
        typed = scope.body.declared.get(value.source)
    if (
        typed is None
        or typed.symbol != TUPLE
        or len(typed.arguments) < 2
        or len(typed.arguments) != len(targets)
        or any(isinstance(target, ast.Starred) for target in targets)
    ):
        return None
    return list(typed.arguments)


def _call_gives(
    called: CallableType,
    arguments: list[CallArgument],
    scope: Scope,
    types: Sequence[TypeRef | None] = (),
) -> "ModuleType | None":
    """What a call of `Callable[[P, ...], R]` gives: `R` where it is a class, its type
    variables filled by the positional arguments' types where each is (a decorator factory's
    `_lru_cache_wrapper[_T]` from the function's written return, `type_solving`, one left
    open where nothing fills it); where `R` is a type variable, the type of the positional argument whose parameter is that
    variable. None where neither is known (`Callable[[FC], FC]` applied to a function)."""
    result = called.returns.symbol
    unknown = any(argument.keyword == _UNPACKED_POSITIONAL for argument in arguments)
    positional = [argument for argument in arguments if argument.keyword is None]
    if names_a_type(result):
        if result in (ANY, UNION):
            return None
        solved = (
            {}
            if unknown or not called.returns.arguments
            else solve_type_variables(called.parameters or (), list(types)[: len(positional)])
        )
        # A type argument nothing fills stays the open variable it is written as (the
        # `ParamSpec` of `_RetryDecorated[P, R]`), as a header's written return keeps it.
        kept = {one.symbol: one for one in called.returns.arguments if not names_a_type(one.symbol)}
        filled = substitute(called.returns, {**kept, **solved}) if solved else None
        return filled if filled is not None and filled.arguments else result
    if unknown:
        # Where each later argument lands is not known.
        return None
    for parameter, argument in zip(called.parameters or (), positional, strict=False):
        if parameter.symbol == result:
            return _type_of(argument, scope)
    return None


def dict_construction(node: ast.expr | None) -> ast.expr | None:
    """A dict display whose every key is text, `{"a": x}`, as the `dict(a=x)` it builds (task
    9c): the same object, written as a call a reader of call arguments reads. Any other value
    as it is."""
    if not isinstance(node, ast.Dict) or not node.keys:
        return node
    if not all(isinstance(key, ast.Constant) and isinstance(key.value, str) for key in node.keys):
        return node
    call = ast.Call(
        func=ast.Name(id="dict", ctx=ast.Load()),
        args=[],
        keywords=[
            ast.keyword(arg=key.value, value=value)  # type: ignore[union-attr]
            for key, value in zip(node.keys, node.values, strict=True)
        ],
    )
    return ast.fix_missing_locations(ast.copy_location(call, node))


def _split(target: Target) -> tuple[str, str]:
    """A member target as its owning type and its own name: `app/m#` and `x` for the
    module-level `x`, `app/m/C#` and `x` for the class attribute `C.x`."""
    assert target.member is not None
    path, _, name = target.member.rpartition(".")
    return type_symbol(Target(target.module, path or None)), name


def _field_of(target: Target) -> str | None:
    if target.member is None:
        return None
    owner, name = _split(target)
    return f"{owner}{name}."


def _reference(target: Target) -> CallArgument:
    """A name used as a value: a module or class is a `class` reference, a function a
    function reference (`lambda`), anything else a static `field`."""
    if target.member is None or target.kind == "class" or _is_builtin_class(target):
        return CallArgument(kind="class", symbol=type_symbol(target))
    owner, name = _split(target)
    if target.kind == "function" or (target.module == BUILTINS and callable(_builtin(name))):
        return CallArgument(
            kind="lambda", symbol=method_descriptor(owner, name, PY_SIGNATURE), captures=0
        )
    return CallArgument(kind="field", symbol=f"{owner}{name}.")


def _constant(value: object) -> CallArgument:
    if isinstance(value, bool):
        return CallArgument(kind="boolean", value=value)
    if isinstance(value, int):
        return CallArgument(kind="int", value=value)
    if isinstance(value, str):
        return CallArgument(kind="string", value=value)
    if value is None:
        return CallArgument(kind="null")
    if value is Ellipsis:
        return _ELLIPSIS
    return _UNKNOWN


def _unguarded(value: CallArgument) -> CallArgument:
    return value.model_copy(update={"guards": None}) if value.guards else value


def _under(value: CallArgument, *guards: CallGuard | None) -> CallArgument:
    """`value` as a candidate of a `merge` it is the value under `guards`, outermost first
    (D00 §5 `merge`); a test the language decides (None) adds none."""
    held = [guard for guard in guards if guard is not None]
    if not held:
        return value
    return value.model_copy(update={"guards": [*held, *(value.guards or [])]})


def arms(
    value: CallArgument, outside: tuple[CallGuard, ...]
) -> list[tuple[CallArgument, tuple[CallGuard, ...]]]:
    """What a write or a return of `value` is: one entry per candidate of a merge a test
    chose between, under `outside` and the candidate's own tests, and the value itself
    where no test chose."""
    if value.kind != "merge" or not any(c.guards for c in value.candidates or []):
        return [(value, outside)]
    return [
        arm
        for candidate in value.candidates or []
        for arm in arms(_unguarded(candidate), (*outside, *(candidate.guards or [])))
    ]


def _opposed(one: CallArgument, other: CallArgument) -> list[CallGuard] | None:
    """The tests two candidates of one value share where they differ only by the opposite
    `holds` of one test (`x if c else x`), else None: no test chose between them."""
    first, second = one.guards or [], other.guards or []
    if not first or len(first) != len(second):
        return None
    apart = [at for at, (a, b) in enumerate(zip(first, second, strict=True)) if a != b]
    if (
        len(apart) != 1
        or first[apart[0]].model_copy(update={"holds": not first[apart[0]].holds})
        != second[apart[0]]
    ):
        return None
    return [guard for at, guard in enumerate(first) if at != apart[0]]


def _merge(candidates: list[CallArgument]) -> CallArgument:
    """One of several values, identical ones folded (D00 §5 `merge`). A tuple part is an
    `unresolved` value in the facts, and folds as one where the parts differ. One value under
    both arms of one test folds to one under the tests the arms share; one value under any
    other tests stays a candidate under each."""
    if any(_unguarded(candidate) != _unguarded(candidates[0]) for candidate in candidates):
        candidates = [_UNKNOWN if _is_part(c) else c for c in candidates]
    folded: list[CallArgument] = []
    for candidate in candidates:
        for at, held in enumerate(folded):
            if held == candidate:
                break
            shared = (
                _opposed(held, candidate) if _unguarded(held) == _unguarded(candidate) else None
            )
            if shared is not None:
                folded[at] = (
                    _unguarded(held) if not shared else held.model_copy(update={"guards": shared})
                )
                break
        else:
            folded.append(candidate)
    return folded[0] if len(folded) == 1 else CallArgument(kind="merge", candidates=folded)


def _join(
    ends: list[dict[str, CallArgument]], guards: list[CallGuard | None] | None = None
) -> dict[str, CallArgument]:
    """The names after several paths meet: a value where every path gives the same one,
    else a `merge` of each path's value, as a JVM frame slot two branches wrote (D00 §5).
    A name some path does not set is `unresolved`. `guards` is the test each path ran under."""
    joined: dict[str, CallArgument] = {}
    for name in dict.fromkeys(key for end in ends for key in end):
        joined[name] = _one_of([end.get(name, _UNKNOWN) for end in ends], guards)
    return joined


def _unnarrowed(value: CallArgument) -> CallArgument:
    """The value a narrowing was made from, before any test narrowed it."""
    while isinstance(value, _Narrowed) and value._base is not None:
        value = value._base
    return value


def _common_base(values: list[CallArgument]) -> CallArgument | None:
    """The nearest value every one of `values` was narrowed from (itself included), where
    one of them is a narrowing; None where they share none."""
    if not any(isinstance(value, _Narrowed) for value in values):
        return None

    def chain(value: CallArgument) -> list[CallArgument]:
        found = [value]
        while isinstance(value, _Narrowed) and value._base is not None:
            value = value._base
            found.append(value)
        return found

    others = [chain(value) for value in values[1:]]
    for candidate in chain(values[0]):
        if all(any(one is candidate for one in other) for other in others):
            return candidate
    return None


def _one_of(
    values: list[CallArgument], guards: list[CallGuard | None] | None = None
) -> CallArgument:
    """One of `values`: itself where they are all one, `unresolved` where one of them is a
    value this scanner did not follow, else their `merge`, each value under its `guards`."""
    if all(value is values[0] for value in values):
        return values[0]
    # A narrowing ends where the arms join (R33): the name holds the nearest value every arm
    # narrowed from (a narrowing made before the arms holds past them).
    common = _common_base(values)
    if common is not None:
        return common
    values = [_unnarrowed(value) for value in values]
    if all(value == values[0] for value in values):
        return values[0]
    if any(value == _UNKNOWN or _is_part(value) for value in values):
        return _UNKNOWN
    return _merge(
        [
            _under(c, guard)
            for value, guard in zip(values, guards or [None] * len(values), strict=True)
            for c in (value.candidates or [value])
        ]
    )


def _declared_type(annotation: ast.expr, types: TypeScope) -> TypeRef | None:
    """The type a written annotation gives a value: a class, with its type arguments, or a
    union of them. `Any`, a type variable or an unnamed type gives none."""
    found = type_ref(annotation, types)
    if found is None or not names_a_type(found.symbol) or found.symbol == ANY:
        return None
    return found


def own_return_type(annotation: ast.expr, types: TypeScope) -> TypeRef | None:
    """The type a function of this file declares it returns, as the scanner reads it off a
    call's result: the written type, type variables kept for the receiver's type arguments to
    fill, and `type[X]` the class object (`typing_rules`). None where the file does not
    name it, or it is `Any`."""
    found = type_ref(annotation, types)
    if found is None or found.symbol == ANY:
        return None
    return found


def _hinted(value: CallArgument, scope: Scope) -> TypeRef | None:
    """What a function of this file declares a call result is (`Body.declared`)."""
    if value.kind == "unresolved" and value.source is not None:
        return scope.body.declared.get(value.source)
    return None


def function_type(returned: TypeRef | None) -> TypeRef | None:
    """A function's value as the callable it is, `Callable[R]`, where the return `R` its
    `def` writes names a class (`type_solving.solve_type_variables` reads it); None
    otherwise."""
    held = _a_class(returned)
    return None if held is None else TypeRef(symbol=CALLABLE_TYPE, arguments=[held])


def _a_class(typed: TypeRef | None) -> TypeRef | None:
    """`typed` where it names a class, a class object or a union of them; None for a type
    variable left unfilled, `Any`, an unnamed type or `None` itself."""
    if typed is None or typed.symbol in (ANY, _NONE):
        return None
    if typed.symbol == UNION:
        return typed if all(_class_of(member) for member in typed.arguments) else None
    return typed if _class_of(typed) is not None else None


def _tested_classes(written: ast.expr) -> list[ast.expr]:
    """The classes the second argument of `isinstance` writes: a tuple `(A, B)` or a union
    `A | B` (U6), each read as one class, nested forms flattened; else the one expression."""
    if isinstance(written, ast.Tuple):
        return [one for element in written.elts for one in _tested_classes(element)]
    if isinstance(written, ast.BinOp) and isinstance(written.op, ast.BitOr):
        return _tested_classes(written.left) + _tested_classes(written.right)
    return [written]


def _classes_of_union(typed: TypeRef | None) -> tuple[str, ...] | None:
    """The classes a union an `isinstance` test gives names, each one a class; None for any
    other type (U6)."""
    if typed is None or typed.symbol != UNION:
        return None
    found = tuple(_class_of(member) for member in typed.arguments)
    if len(found) < 2 or any(one is None for one in found):
        return None
    return tuple(dict.fromkeys(str(one) for one in found))


def _class_of(typed: TypeRef | None) -> str | None:
    """The one class a type names, as the owner of a call on a value of it. A union,
    `Any` or a type variable gives none. A class object's (`type[X]`) is `X`: a call
    through the class, as the scanner has always read it."""
    if typed is not None and typed.symbol == TYPE_OF and len(typed.arguments) == 1:
        return _class_of(typed.arguments[0])
    if typed is None or not names_a_type(typed.symbol) or typed.symbol in (UNION, ANY):
        return None
    return typed.symbol


def _builtin(name: str) -> object:
    return getattr(builtins, name, None)


def _is_builtin_class(target: Target) -> bool:
    return (
        target.module == BUILTINS
        and target.member is not None
        and isinstance(_builtin(target.member), type)
    )


def _entry_point_test(test: ast.expr) -> bool:
    """`__name__ == "__main__"` (either way round, or `!=`): whether the module runs as the
    program. Ruled 2026-11-09 (task 10b review, Major 2): an entry point, not a condition on what
    exists, so it guards nothing and its calls run wherever the module does."""
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq | ast.NotEq)
    ):
        return False
    sides = (test.left, test.comparators[0])
    return any(isinstance(side, ast.Name) and side.id == "__name__" for side in sides) and any(
        isinstance(side, ast.Constant) and side.value == "__main__" for side in sides
    )


def _always_raises(body: list[ast.stmt]) -> bool:
    """Whether every way through `body` ends in a raise: its end is not reached
    (`_falls_through`, which reads `with`, `try`, `finally` and `match` as the flow does), and
    nothing in it leaves otherwise (a `return`, or a `break` or `continue` of an enclosing
    loop). Review Minor 8: one reading of the statements, not a second."""
    return not _falls_through(body) and not any(_leaves_otherwise(node) for node in body)


def _leaves_otherwise(node: ast.AST, in_loop: bool = False) -> bool:
    """Whether `node` holds a `return`, or a `break`/`continue` not of a loop inside it; a
    nested function or class is its own body."""
    if isinstance(node, ast.Return):
        return True
    if isinstance(node, ast.Break | ast.Continue):
        return not in_loop
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
        return False
    inner = in_loop or isinstance(node, ast.For | ast.AsyncFor | ast.While)
    return any(_leaves_otherwise(child, inner) for child in ast.iter_child_nodes(node))


def _reads(test: ast.expr) -> list[str]:
    """The names and dotted names `test` reads, as written, in the order it reads them, each
    once (`CallGuard.reads`): a dotted name is read whole, never its parts."""
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.expr) and _is_dotted(node):
            found.append(ast.unparse(node))
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(test)
    return list(dict.fromkeys(found))


def _compared_texts(node: ast.Compare) -> list[str] | None:
    """The written texts `node` compares its left side with: `x == "A"`, `x != "A"`,
    `x in ("A", "B")`, `x not in {"A"}`; None for every other comparison."""
    if len(node.ops) != 1:
        return None
    other = node.comparators[0]
    if isinstance(node.ops[0], ast.Eq | ast.NotEq):
        members = [other]
    elif isinstance(node.ops[0], ast.In | ast.NotIn) and isinstance(
        other, ast.Tuple | ast.List | ast.Set
    ):
        members = other.elts
    else:
        return None
    texts = [m.value for m in members if isinstance(m, ast.Constant) and isinstance(m.value, str)]
    return texts if texts and len(texts) == len(members) else None


def _is_dotted(node: ast.expr) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _is_super(node: ast.expr, scope: Scope) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
        and scope.types.lookup(node.func) == (Target(BUILTINS, "super"),)
    )


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def _added(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [*_added(node.left), *_added(node.right)]
    return [node]


def _deleted(targets: list[ast.expr]) -> list[ast.expr]:
    """The targets `del` deletes, a tuple's or a list's taken apart (`del (x[0], y)`)."""
    return [
        part
        for target in targets
        for part in (
            _deleted(target.elts) if isinstance(target, ast.Tuple | ast.List) else [target]
        )
    ]


def _as_load(node: ast.expr) -> ast.expr:
    """`node` read rather than written, for `x += v`."""
    if isinstance(node, ast.Name):
        return ast.Name(id=node.id, ctx=ast.Load())
    if isinstance(node, ast.Attribute):
        return ast.Attribute(value=node.value, attr=node.attr, ctx=ast.Load())
    if isinstance(node, ast.Subscript):
        return ast.Subscript(value=node.value, slice=node.slice, ctx=ast.Load())
    return node


def _held(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> set[str]:
    """The names a function holds itself: its parameters and what its own scope writes, but a
    name it declares `global` or `nonlocal`."""
    body = [node.body] if isinstance(node, ast.Lambda) else node.body
    written = node.args
    own = _assigned(_own_nodes(body)) | {
        a.arg
        for a in (
            *written.posonlyargs,
            *written.args,
            *written.kwonlyargs,
            *(x for x in (written.vararg, written.kwarg) if x is not None),
        )
    }
    declared = {
        n
        for each in _own_nodes(body)
        if isinstance(each, ast.Global | ast.Nonlocal)
        for n in each.names
    }
    return own - declared


def _reads_within(nodes: Iterable[ast.AST]) -> Iterator[ast.Name]:
    """Every name read in `nodes`, in the functions nested in them too, but a nested function's
    or `lambda`'s reads of the names it holds itself (`_held`, OI-536)."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            inner = [node.body] if isinstance(node, ast.Lambda) else node.body
            held = _held(node)
            yield from (read for read in _reads_within(inner) if read.id not in held)
            # Its decorators, defaults and annotations are read where it is made.
            stack.extend(child for child in ast.iter_child_nodes(node) if child not in inner)
            continue
        stack.extend(ast.iter_child_nodes(node))


def _own_nodes(body: Iterable[ast.AST]) -> Iterator[ast.AST]:
    """Every node of one function's own scope: not inside a nested function, class,
    `lambda` or comprehension, whose names are their own."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _NESTED_SCOPES):
            # The name it binds, its decorators and its defaults are in this scope.
            if not isinstance(node, ast.Lambda):
                stack.extend(node.decorator_list)
            continue
        if isinstance(node, _COMPREHENSIONS):
            stack.append(node.generators[0].iter)
            continue
        stack.extend(ast.iter_child_nodes(node))


def _rebound_nonlocal(body: list[ast.stmt]) -> set[str]:
    """The names a function nested at any depth in `body` declares `nonlocal` and writes:
    it may run at any time the enclosing body hands it on to, so that body cannot order
    those writes against its own reads. A name of a deeper function bound again between
    is counted too, which can only leave a value unknown."""
    found: set[str] = set()
    for node in every_statement(body):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            own = list(_own_nodes(node.body))
            declared = {n for each in own if isinstance(each, ast.Nonlocal) for n in each.names}
            found |= declared & _assigned(own)
    return found


def _captures(pattern: ast.pattern, subject: CallArgument) -> list[tuple[str, CallArgument]]:
    """The names a `match` case's pattern binds, each with its value: the subject itself for
    a capture of the whole (`case Client() as s`, `case s`), and a part of it, which this
    scanner does not split, for every other (`case [s, *rest]`, `case {"k": s, **rest}`)."""
    found: list[tuple[str, CallArgument]] = []
    for node in ast.walk(pattern):
        if isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
            found.append((node.name, subject if node is pattern else _UNKNOWN))
        elif isinstance(node, ast.MatchMapping) and node.rest:
            found.append((node.rest, _UNKNOWN))
    return found


def _assigned(nodes: Iterable[ast.AST]) -> set[str]:
    """The names nodes of one scope write: Python makes each of them local."""
    found: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            found.add(node.id)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            found.update(
                (alias.asname or alias.name).partition(".")[0]
                for alias in node.names
                if alias.name != "*"
            )
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            found.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            found.add(node.rest)
    return found


def is_stub_body(body: list[ast.stmt]) -> bool:
    """Whether a body is only `...`, `pass` and a docstring: no code to run."""
    return all(
        isinstance(node, ast.Pass)
        or (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and (node.value.value is Ellipsis or isinstance(node.value.value, str))
        )
        for node in body
    )


def _falls_through(body: list[ast.stmt]) -> bool:
    """Whether the end of `body` is reachable: no `return` or `raise` on every path."""
    return all(_statement_falls_through(node) for node in body)


def _statement_falls_through(node: ast.stmt) -> bool:
    if isinstance(node, ast.Return | ast.Raise):
        return False
    if isinstance(node, ast.If):
        return _falls_through(node.body) or _falls_through(node.orelse)
    if isinstance(node, ast.While):
        endless = isinstance(node.test, ast.Constant) and node.test.value is True
        return not endless or _breaks(node.body)
    if isinstance(node, ast.With | ast.AsyncWith):
        return _falls_through(node.body)
    if isinstance(node, ast.Try | ast.TryStar):
        tried = _falls_through(node.body + node.orelse) or any(
            _falls_through(handler.body) for handler in node.handlers
        )
        return tried and _falls_through(node.finalbody)
    if isinstance(node, ast.Match):
        irrefutable = any(
            isinstance(case.pattern, ast.MatchAs)
            and case.pattern.pattern is None
            and case.guard is None
            for case in node.cases
        )
        return not irrefutable or any(_falls_through(case.body) for case in node.cases)
    return True


def _breaks(body: list[ast.stmt]) -> bool:
    """Whether a `break` of this loop is in `body`: anywhere in it but a nested function,
    a class, or the body of a nested loop (whose `break`s are its own; its `else` is
    this loop's)."""
    for node in body:
        if isinstance(node, ast.Break):
            return True
        inner: list[ast.stmt] = []
        if isinstance(node, ast.If):
            inner = [*node.body, *node.orelse]
        elif isinstance(node, ast.For | ast.AsyncFor | ast.While):
            inner = node.orelse
        elif isinstance(node, ast.Try | ast.TryStar):
            handlers = [s for handler in node.handlers for s in handler.body]
            inner = [*node.body, *handlers, *node.orelse, *node.finalbody]
        elif isinstance(node, ast.With | ast.AsyncWith):
            inner = node.body
        elif isinstance(node, ast.Match):
            inner = [s for case in node.cases for s in case.body]
        if _breaks(inner):
            return True
    return False


def _raises_nothing(node: ast.stmt) -> bool:
    """Whether a statement can raise nothing of its own: `pass`, a jump, `global`, a
    docstring, or a `return` of a name or a constant."""
    if isinstance(node, ast.Pass | ast.Break | ast.Continue | ast.Global | ast.Nonlocal):
        return True
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant)
    if isinstance(node, ast.Return):
        return node.value is None or isinstance(node.value, ast.Constant | ast.Name)
    return False


def _only_a_call(node: ast.Expr | ast.Assign | ast.AnnAssign | ast.Return) -> bool:
    """Whether the statement is one call and nothing that may raise after it: `a()`,
    `x = a()`, `return a()`."""
    if isinstance(node, ast.Assign | ast.AnnAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not all(isinstance(target, ast.Name) for target in targets):
            return False
    return isinstance(node.value, ast.Call)
