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
import string

from sextant.domain.facts import CallArgument, CallGuard, CallSiteFact, Fact, TypeRef
from sextant.ingress.extract.python.awaits import Awaits
from sextant.ingress.extract.python.body_imports import BodyImports
from sextant.ingress.extract.python.branches import Branches
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import (
    STRING,
    UNPACKED_POSITIONAL,
    Callee,
    FileContext,
    target,
)
from sextant.ingress.extract.python.containers import LITERAL_CLASSES, Containers
from sextant.ingress.extract.python.declarations import Declarations
from sextant.ingress.extract.python.frames import (
    UNKNOWN,
    Body,
    ModuleType,
    Part,
    Scope,
    hinted,
    part,
)
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.generic_classes import ClassShape, Hierarchy
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.imports import Target
from sextant.ingress.extract.python.merging import merge, under
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.names import Names, is_dotted, reference
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.scope_nodes import COMPREHENSIONS
from sextant.ingress.extract.python.statements import Statements
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.typing_rules import BUILTINS
from sextant.ingress.extract.python.written_returns import WrittenReturns

# `...`: the builtin constant it is (N2), the existing `field` kind.
_ELLIPSIS = CallArgument(kind="field", symbol=f"{BUILTINS}#Ellipsis.")
_FORMAT = "format"
_HOLE = "{}"


class BodyReader:
    """Reads the statements and expressions of every body of one file. The declarations
    (symbols, signatures, class parents) are written by `declarations.Declarations`."""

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
        self.narrowing = Narrowing(
            self.names.targets, self.names.is_self, lambda symbol: self.hierarchy.order(symbol)
        )

    def body(self, caller: str) -> Body:
        return self._counters.setdefault(caller, Body(caller))

    def full(self, descriptor: str) -> str:
        return self.context.prefix + descriptor

    # -- values --------------------------------------------------------------------------

    def value(self, node: ast.expr, scope: Scope) -> CallArgument:
        """One value as D00 §5's argument grammar, writing every call in it."""
        if id(node) in self.read_once:
            return self.read_once[id(node)]
        if isinstance(node, ast.Constant):
            return _constant(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and self.names.targets(node.func, scope) == (Target(BUILTINS, "list"),)
        ):
            # `list(x)` makes a new list of `x`'s elements: `[*x]` (ruled 2026-11-23).
            star = ast.copy_location(ast.Starred(value=node.args[0], ctx=ast.Load()), node)
            return self.value(ast.copy_location(ast.List(elts=[star], ctx=ast.Load()), node), scope)
        if isinstance(node, ast.Call):
            return self.calls.call(node, scope)
        if isinstance(node, ast.JoinedStr):
            return self._concat([node], scope)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = _added(node)
            if any(_is_text(part) for part in parts):
                return self._concat(parts, scope)
            return self.containers.sum(parts, scope)
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            return CallArgument(kind="int", value=-node.operand.value)
        if isinstance(node, ast.Name):
            if self.names.is_self(node, scope):
                return UNKNOWN
            if self.names.targets(node, scope) is None:
                return self.names.local(node.id, scope.frame) or UNKNOWN
        if isinstance(node, ast.Attribute) and self.names.is_self(node.value, scope):
            return CallArgument(kind="field", symbol=f"{scope.owner}{node.attr}.")
        if isinstance(node, ast.Attribute):
            attribute = self.names.attribute_read(node, scope)
            if attribute is not None:
                return attribute
        if isinstance(node, ast.Name | ast.Attribute) and is_dotted(node):
            targets = self.names.targets(node, scope)
            if targets:
                if len(targets) == 1:
                    return reference(targets[0])
                return CallArgument(kind="merge", candidates=[reference(t) for t in targets])
        if isinstance(node, ast.Attribute):
            # An attribute of a value (`obj.client`): the type a class of this file declares
            # for it (`client: HttpClient` in its body, PEP 526), where the value's class is
            # known; else a value this scanner does not follow.
            base = self.value(node.value, scope)
            held = self.names.typed(node.value, base, scope) or hinted(base, scope)
            defining = None if held is None else self.returns.member_field(held, node.attr)
            if defining is None:
                opened = self.names.parameter_read(node, scope) or UNKNOWN
                # The name read on a value of no known class, for a reader that counts reads (D2).
                return (
                    opened.model_copy(update={"attribute": node.attr})
                    if held is None and opened.kind == "unresolved"
                    else opened
                )
            # A read of the field the class declares (R23), as a JVM GETFIELD names it; its
            # declared type stays the scanner's, for the owner of a call on it.
            field_read = Part(kind="field", symbol=defining[0])
            field_read._typed = defining[1]
            return field_read
        if isinstance(node, ast.List | ast.Tuple):
            # A list's `*x` element is every element of `x`, unpacked there (D00 §5 `array`).
            elements = [
                self.value(element.value, scope).model_copy(update={"keyword": UNPACKED_POSITIONAL})
                if isinstance(element, ast.Starred) and isinstance(node, ast.List)
                else self.value(element, scope)
                for element in node.elts
            ]
            typed = self.containers.literal_type(node, node.elts, elements, scope)
            if isinstance(node, ast.Tuple) and any(
                isinstance(element, ast.Starred) for element in node.elts
            ):
                return part(typed)
            found = Part(kind="array", elements=elements, symbol=LITERAL_CLASSES[type(node)])
            found._typed = typed
            return found
        if isinstance(node, ast.Dict | ast.Set):
            containers = self.containers
            children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
            read = {id(child): self.value(child, scope) for child in children}
            if isinstance(node, ast.Set):
                elements = [read[id(e)] for e in node.elts]
                return part(containers.literal_type(node, node.elts, elements, scope))
            keys = [None if k is None else read[id(k)] for k in node.keys]
            return part(containers.dict_type(node, keys, [read[id(v)] for v in node.values], scope))
        if isinstance(node, ast.Lambda):
            return self.bodies.read_lambda(node, scope)
        if isinstance(node, ast.IfExp):
            self.value(node.test, scope)
            tested = scope.flow.here()
            outside = scope.guards
            arms = [self.guards.guard(node.test, holds, scope) for holds in (True, False)]
            scope.guards = outside if arms[0] is None else (*outside, arms[0])
            chosen = self.value(node.body, scope)
            ends = [scope.flow.here()]
            scope.flow.at(tested)
            scope.guards = outside if arms[1] is None else (*outside, arms[1])
            other = self.value(node.orelse, scope)
            scope.guards = outside
            scope.flow.join([*ends, scope.flow.here()])
            return merge([under(chosen, arms[0]), under(other, arms[1])])
        if isinstance(node, ast.BoolOp):
            # Each value is read only where the ones before it did not decide.
            values: list[CallArgument] = []
            ends_at: list[int | None] = []
            before: list[CallGuard | None] = []
            decides = isinstance(node.op, ast.Or)
            # An `isinstance` operand of an `and` narrows the operands after it (R33).
            narrowed: list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]] = []
            for position, operand in enumerate(node.values):
                value = self.value(operand, scope)
                last = position == len(node.values) - 1
                # The operand is the result where the ones before it did not decide, and it
                # decided itself (not the last one, which is the result either way).
                own = [] if last else [self.guards.guard(operand, decides, scope)]
                value = under(value, *before, *own)
                before.append(self.guards.guard(operand, not decides, scope))
                values.append(value)
                ends_at.append(scope.flow.here())
                if not decides and not last:
                    narrowed.extend(self.narrowing.narrow_in(operand, scope))
            self.narrowing.unnarrow_after(narrowed, scope)
            scope.flow.join(ends_at)
            return merge(values)
        if isinstance(node, ast.Await):
            written = len(self.facts)
            awaited = self.value(node.value, scope)
            if not isinstance(node.value, ast.Call):
                return self.awaits.await_value(node.value, awaited, scope)
            if awaited.source is not None:
                self.awaits.awaited_call(awaited.source, written, scope)
            return awaited
        if isinstance(node, ast.Yield):
            # What the generator hands out (N10); the expression's own value is what the
            # caller sends back in, which no fact names.
            yielded = (
                CallArgument(kind="null") if node.value is None else self.value(node.value, scope)
            )
            if scope.frame is not None and scope.frame.generator:
                self.bodies.write_return(yielded, scope, yielded=True)
            return UNKNOWN
        if isinstance(node, ast.NamedExpr):
            value = self.value(node.value, scope)
            self.stores.store(node.target, value, scope)
            return value
        if isinstance(node, COMPREHENSIONS):
            return self.containers.comprehension(node, scope)
        if isinstance(node, ast.Subscript):
            return self.protocols.subscript(node, scope)
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Attribute):
            texts = _compared_texts(node)
            written = len(self.facts)
            left = self.value(node.left, scope)
            at = len(self.facts) - 1 if len(self.facts) > written else None
            site = None if at is None else self.facts[at]
            others = [self.value(comparator, scope) for comparator in node.comparators]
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
                    self.compared[id(node)] = site.ordinal
                elif (
                    len(node.ops) == 1
                    and isinstance(node.ops[0], ast.Eq | ast.NotEq | ast.In | ast.NotIn)
                    and is_dotted(node.comparators[0])
                    and others[0].kind != UNKNOWN.kind
                ):
                    self.facts[at] = site.model_copy(
                        update={"compared_to": CallArgument(**others[0].model_dump())}
                    )
                    self.compared[id(node)] = site.ordinal
            return UNKNOWN
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.value(child, scope)
        return UNKNOWN

    def _concat(self, parts: list[ast.expr], scope: Scope) -> CallArgument:
        """A string the code assembles: the template with `{}` for each value, and the
        `dynamic` site whose arguments are those values (D00 §5 `concat`). With no value
        in it, it is the string itself, as javac folds a constant concatenation. Where its
        text holds `{}` beside a value, the template cannot tell it from a hole: unread."""
        template: list[str] = []
        operands: list[CallArgument] = []
        for term in parts:
            pieces = term.values if isinstance(term, ast.JoinedStr) else [term]
            for piece in pieces:
                if isinstance(piece, ast.Constant) and isinstance(piece.value, str):
                    template.append(piece.value)
                    continue
                written = piece.value if isinstance(piece, ast.FormattedValue) else piece
                operands.append(self.value(written, scope))
                template.append(_HOLE)
        text = "".join(template)
        if not operands:
            return CallArgument(kind="string", value=text)
        if text.count(_HOLE) != len(operands):
            # The text holds a `{}` (`{{}}`), which the template cannot tell from a hole.
            return UNKNOWN
        site = Callee(target(STRING, _FORMAT), "dynamic")
        produced = self.calls.invoke(site, operands, scope)
        return CallArgument(kind="concat", value=text, source=produced.source)

    def format(self, node: ast.Call, scope: Scope) -> CallArgument | None:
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
        values = {id(a): self.value(a, scope) for a in [*node.args, *named.values()]}
        text = "".join(template)
        if not holes:
            return CallArgument(kind="string", value=text)
        site = Callee(target(STRING, _FORMAT), "dynamic")
        produced = self.calls.invoke(site, [values[id(h)] for h in holes], scope)
        return CallArgument(kind="concat", value=text, source=produced.source)


# -- helpers -------------------------------------------------------------------------------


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
    return UNKNOWN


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


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def _added(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [*_added(node.left), *_added(node.right)]
    return [node]
