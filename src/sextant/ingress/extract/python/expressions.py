"""Reads one expression as D00 §5's argument grammar.

Values are D00 §5's argument grammar:
- an f-string, or `+` with a string literal, is `concat`: the template, with `{}` for each
  value, and a `dynamic` site `builtins/str#format` whose arguments fill the holes;
- a list or a tuple is `array`, a function is `lambda`, a parameter is `parameter`;
- `a if c else b` and `a or b` are `merge`;
- `await x` is the value of `x`;
- a constructed object is `instance`, whose `source` is the constructor's receiver.
"""

import ast
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sextant.domain.facts import CallArgument, CallGuard, CallSiteFact, TypeRef
from sextant.ingress.extract.python.awaits import Awaits
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.calls import (
    FORMAT,
    HOLE,
    STRING,
    UNPACKED_POSITIONAL,
    Callee,
    target,
)
from sextant.ingress.extract.python.containers import Containers
from sextant.ingress.extract.python.frames import UNKNOWN, Part, Scope, hinted, part
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.imports import Target
from sextant.ingress.extract.python.merging import merge, under
from sextant.ingress.extract.python.names import Names, is_dotted, reference
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.scope_nodes import COMPREHENSIONS
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_refs import BUILTINS, LITERAL_CLASSES
from sextant.ingress.extract.python.written_returns import WrittenReturns

# `...`: the builtin constant it is (N2), the existing `field` kind.
_ELLIPSIS = CallArgument(kind="field", symbol=f"{BUILTINS}#Ellipsis.")


@dataclass(frozen=True, slots=True)
class ExpressionJobs:
    """The jobs an expression's reading hands its parts to."""

    returns: WrittenReturns
    names: Names
    callees: Callees
    awaits: Awaits
    protocols: Protocols
    stores: Stores
    containers: Containers
    guards: Guards
    calls: CallSites
    bodies: FunctionBodies
    narrowing: Narrowing


class Expressions:
    """Reads each expression of one file's reading."""

    def __init__(self, state: FileState, jobs: ExpressionJobs) -> None:
        self._state = state
        self._jobs = jobs

    def value(self, node: ast.expr, scope: Scope) -> CallArgument:
        """One value as D00 §5's argument grammar, writing every call in it. Each form has
        its method in `_READS`; a form not there is read through its parts."""
        if id(node) in self._state.read_once:
            return self._state.read_once[id(node)]
        reader = _READS.get(type(node))
        return self._parts(node, scope) if reader is None else reader(self, node, scope)

    def _parts(self, node: ast.expr, scope: Scope) -> CallArgument:
        """A form this reader does not model: the calls in its parts, and no value."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.value(child, scope)
        return UNKNOWN

    def _literal(self, node: ast.Constant, scope: Scope) -> CallArgument:
        return _constant(node.value)

    def _call(self, node: ast.Call, scope: Scope) -> CallArgument:
        if (
            isinstance(node.func, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and self._jobs.names.targets(node.func, scope) == (Target(BUILTINS, "list"),)
        ):
            # `list(x)` makes a new list of `x`'s elements: `[*x]` (ruled 2026-11-23).
            star = ast.copy_location(ast.Starred(value=node.args[0], ctx=ast.Load()), node)
            return self.value(ast.copy_location(ast.List(elts=[star], ctx=ast.Load()), node), scope)
        return self._jobs.calls.call(node, scope)

    def _joined(self, node: ast.JoinedStr, scope: Scope) -> CallArgument:
        return self._concat([node], scope)

    def _binary(self, node: ast.BinOp, scope: Scope) -> CallArgument:
        if not isinstance(node.op, ast.Add):
            return self._parts(node, scope)
        parts = _added(node)
        if any(_is_text(term) for term in parts):
            return self._concat(parts, scope)
        return self._jobs.containers.sum(parts, scope)

    def _unary(self, node: ast.UnaryOp, scope: Scope) -> CallArgument:
        if isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            value = node.operand.value
            # `type`, not `isinstance`: `-True` is no number the code writes.
            if type(value) is int or (type(value) is float and math.isfinite(value)):
                return CallArgument(kind="number", value=-value)
        return self._parts(node, scope)

    def _name(self, node: ast.Name, scope: Scope) -> CallArgument:
        if self._jobs.names.is_self(node, scope):
            return UNKNOWN
        if self._jobs.names.targets(node, scope) is None:
            return self._jobs.names.local(node.id, scope.frame) or UNKNOWN
        return self._dotted(node, scope) or self._parts(node, scope)

    def _attribute(self, node: ast.Attribute, scope: Scope) -> CallArgument:
        if self._jobs.names.is_self(node.value, scope):
            return CallArgument(kind="field", symbol=f"{scope.owner}{node.attr}.")
        attribute = self._jobs.callees.attribute_read(node, scope)
        if attribute is not None:
            return attribute
        dotted = self._dotted(node, scope)
        if dotted is not None:
            return dotted
        # An attribute of a value (`obj.client`): the type a class of this file declares
        # for it (`client: HttpClient` in its body, PEP 526), where the value's class is
        # known; else a value this scanner does not follow.
        base = self.value(node.value, scope)
        held = self._jobs.names.typed(node.value, base, scope) or hinted(base, scope)
        defining = None if held is None else self._jobs.returns.member_field(held, node.attr)
        if defining is None:
            opened = self._jobs.callees.parameter_read(node, scope) or UNKNOWN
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

    def _dotted(self, node: ast.Name | ast.Attribute, scope: Scope) -> CallArgument | None:
        """A dotted name the file binds: the target it names, or each of several. None where
        it names none."""
        if not is_dotted(node):
            return None
        targets = self._jobs.names.targets(node, scope)
        if not targets:
            return None
        if len(targets) == 1:
            return reference(targets[0])
        return CallArgument(kind="merge", candidates=[reference(t) for t in targets])

    def _sequence(self, node: ast.List | ast.Tuple, scope: Scope) -> CallArgument:
        # A list's `*x` element is every element of `x`, unpacked there (D00 §5 `array`).
        elements = [
            self.value(element.value, scope).model_copy(update={"keyword": UNPACKED_POSITIONAL})
            if isinstance(element, ast.Starred) and isinstance(node, ast.List)
            else self.value(element, scope)
            for element in node.elts
        ]
        typed = self._jobs.containers.literal_type(node, node.elts, elements, scope)
        if isinstance(node, ast.Tuple) and any(
            isinstance(element, ast.Starred) for element in node.elts
        ):
            return part(typed)
        found = Part(kind="array", elements=elements, symbol=LITERAL_CLASSES[type(node)])
        found._typed = typed
        return found

    def _collection(self, node: ast.Dict | ast.Set, scope: Scope) -> CallArgument:
        containers = self._jobs.containers
        children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
        read = {id(child): self.value(child, scope) for child in children}
        if isinstance(node, ast.Set):
            elements = [read[id(e)] for e in node.elts]
            return part(containers.literal_type(node, node.elts, elements, scope))
        keys = [None if k is None else read[id(k)] for k in node.keys]
        found = Part(kind="unresolved")
        found._typed = containers.dict_type(node, keys, [read[id(v)] for v in node.values], scope)
        texts = [k.value if isinstance(k, ast.Constant) else None for k in node.keys]
        module_level = scope.frame is None and scope.class_path is None
        if module_level and all(isinstance(text, str) for text in texts):
            found._entries = {
                str(text): read[id(v)] for text, v in zip(texts, node.values, strict=True)
            }
        return found

    def _lambda(self, node: ast.Lambda, scope: Scope) -> CallArgument:
        return self._jobs.bodies.read_lambda(node, scope)

    def _if_expression(self, node: ast.IfExp, scope: Scope) -> CallArgument:
        self.value(node.test, scope)
        tested = scope.flow.here()
        outside = scope.guards
        arms = [self._jobs.guards.guard(node.test, holds, scope) for holds in (True, False)]
        scope.guards = outside if arms[0] is None else (*outside, arms[0])
        chosen = self.value(node.body, scope)
        ends = [scope.flow.here()]
        scope.flow.at(tested)
        scope.guards = outside if arms[1] is None else (*outside, arms[1])
        other = self.value(node.orelse, scope)
        scope.guards = outside
        scope.flow.join([*ends, scope.flow.here()])
        return merge([under(chosen, arms[0]), under(other, arms[1])])

    def _boolean(self, node: ast.BoolOp, scope: Scope) -> CallArgument:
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
            own = [] if last else [self._jobs.guards.guard(operand, decides, scope)]
            value = under(value, *before, *own)
            before.append(self._jobs.guards.guard(operand, not decides, scope))
            values.append(value)
            ends_at.append(scope.flow.here())
            if not decides and not last:
                narrowed.extend(self._jobs.narrowing.narrow_in(operand, scope))
        self._jobs.narrowing.unnarrow_after(narrowed, scope)
        scope.flow.join(ends_at)
        return merge(values)

    def _await(self, node: ast.Await, scope: Scope) -> CallArgument:
        written = len(self._state.facts)
        awaited = self.value(node.value, scope)
        if not isinstance(node.value, ast.Call):
            return self._jobs.awaits.await_value(node.value, awaited, scope)
        if awaited.source is not None:
            self._jobs.awaits.awaited_call(awaited.source, written, scope)
        return awaited

    def _yield(self, node: ast.Yield, scope: Scope) -> CallArgument:
        # What the generator hands out (N10); the expression's own value is what the
        # caller sends back in, which no fact names.
        yielded = CallArgument(kind="null") if node.value is None else self.value(node.value, scope)
        if scope.frame is not None and scope.frame.generator:
            self._jobs.bodies.write_return(yielded, scope, yielded=True)
        return UNKNOWN

    def _named(self, node: ast.NamedExpr, scope: Scope) -> CallArgument:
        value = self.value(node.value, scope)
        self._jobs.stores.store(node.target, value, scope)
        return value

    def _comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp, scope: Scope
    ) -> CallArgument:
        return self._jobs.containers.comprehension(node, scope)

    def _subscript(self, node: ast.Subscript, scope: Scope) -> CallArgument:
        return self._jobs.protocols.subscript(node, scope)

    def _compare(self, node: ast.Compare, scope: Scope) -> CallArgument:
        if not isinstance(node.left, ast.Attribute):
            return self._parts(node, scope)
        texts = _compared_texts(node)
        written = len(self._state.facts)
        left = self.value(node.left, scope)
        at = len(self._state.facts) - 1 if len(self._state.facts) > written else None
        site = None if at is None else self._state.facts[at]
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
                self._state.facts[at] = site.model_copy(update={"compared_with": texts})
                self._state.compared[id(node)] = site.ordinal
            elif (
                len(node.ops) == 1
                and isinstance(node.ops[0], ast.Eq | ast.NotEq | ast.In | ast.NotIn)
                and is_dotted(node.comparators[0])
                and others[0].kind != UNKNOWN.kind
            ):
                self._state.facts[at] = site.model_copy(
                    update={"compared_to": CallArgument(**others[0].model_dump())}
                )
                self._state.compared[id(node)] = site.ordinal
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
                template.append(HOLE)
        text = "".join(template)
        if not operands:
            return CallArgument(kind="string", value=text)
        if text.count(HOLE) != len(operands):
            # The text holds a `{}` (`{{}}`), which the template cannot tell from a hole.
            return UNKNOWN
        site = Callee(target(STRING, FORMAT), "dynamic")
        produced = self._jobs.calls.invoke(site, operands, scope)
        return CallArgument(kind="concat", value=text, source=produced.source)


# Each form of expression to the method that reads it. A new form is one method and one line.
_READS: dict[type[ast.expr], Callable[[Expressions, Any, Scope], CallArgument]] = {
    ast.Constant: Expressions._literal,
    ast.Call: Expressions._call,
    ast.JoinedStr: Expressions._joined,
    ast.BinOp: Expressions._binary,
    ast.UnaryOp: Expressions._unary,
    ast.Name: Expressions._name,
    ast.Attribute: Expressions._attribute,
    ast.List: Expressions._sequence,
    ast.Tuple: Expressions._sequence,
    ast.Dict: Expressions._collection,
    ast.Set: Expressions._collection,
    ast.Lambda: Expressions._lambda,
    ast.IfExp: Expressions._if_expression,
    ast.BoolOp: Expressions._boolean,
    ast.Await: Expressions._await,
    ast.Yield: Expressions._yield,
    ast.NamedExpr: Expressions._named,
    **dict.fromkeys(COMPREHENSIONS, Expressions._comprehension),
    ast.Subscript: Expressions._subscript,
    ast.Compare: Expressions._compare,
}


def _constant(value: object) -> CallArgument:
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
