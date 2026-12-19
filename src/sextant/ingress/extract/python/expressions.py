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
import string
from typing import TYPE_CHECKING

from sextant.domain.facts import CallArgument, CallGuard, CallSiteFact, TypeRef
from sextant.ingress.extract.python.calls import STRING, UNPACKED_POSITIONAL, Callee, target
from sextant.ingress.extract.python.containers import LITERAL_CLASSES
from sextant.ingress.extract.python.frames import UNKNOWN, Part, Scope, hinted, part
from sextant.ingress.extract.python.imports import Target
from sextant.ingress.extract.python.merging import merge, under
from sextant.ingress.extract.python.names import is_dotted, reference
from sextant.ingress.extract.python.scope_nodes import COMPREHENSIONS
from sextant.ingress.extract.python.type_refs import BUILTINS

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader

# `...`: the builtin constant it is (N2), the existing `field` kind.
_ELLIPSIS = CallArgument(kind="field", symbol=f"{BUILTINS}#Ellipsis.")
_FORMAT = "format"
_HOLE = "{}"


class Expressions:
    """Reads each expression of one file's reading."""

    def __init__(self, reader: "BodyReader") -> None:
        self._reader = reader
        self._state = reader.state

    def value(self, node: ast.expr, scope: Scope) -> CallArgument:
        """One value as D00 §5's argument grammar, writing every call in it."""
        if id(node) in self._state.read_once:
            return self._state.read_once[id(node)]
        if isinstance(node, ast.Constant):
            return _constant(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and self._reader.names.targets(node.func, scope) == (Target(BUILTINS, "list"),)
        ):
            # `list(x)` makes a new list of `x`'s elements: `[*x]` (ruled 2026-11-23).
            star = ast.copy_location(ast.Starred(value=node.args[0], ctx=ast.Load()), node)
            return self.value(ast.copy_location(ast.List(elts=[star], ctx=ast.Load()), node), scope)
        if isinstance(node, ast.Call):
            return self._reader.calls.call(node, scope)
        if isinstance(node, ast.JoinedStr):
            return self._concat([node], scope)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = _added(node)
            if any(_is_text(term) for term in parts):
                return self._concat(parts, scope)
            return self._reader.containers.sum(parts, scope)
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            return CallArgument(kind="int", value=-node.operand.value)
        if isinstance(node, ast.Name):
            if self._reader.names.is_self(node, scope):
                return UNKNOWN
            if self._reader.names.targets(node, scope) is None:
                return self._reader.names.local(node.id, scope.frame) or UNKNOWN
        if isinstance(node, ast.Attribute) and self._reader.names.is_self(node.value, scope):
            return CallArgument(kind="field", symbol=f"{scope.owner}{node.attr}.")
        if isinstance(node, ast.Attribute):
            attribute = self._reader.names.attribute_read(node, scope)
            if attribute is not None:
                return attribute
        if isinstance(node, ast.Name | ast.Attribute) and is_dotted(node):
            targets = self._reader.names.targets(node, scope)
            if targets:
                if len(targets) == 1:
                    return reference(targets[0])
                return CallArgument(kind="merge", candidates=[reference(t) for t in targets])
        if isinstance(node, ast.Attribute):
            # An attribute of a value (`obj.client`): the type a class of this file declares
            # for it (`client: HttpClient` in its body, PEP 526), where the value's class is
            # known; else a value this scanner does not follow.
            base = self.value(node.value, scope)
            held = self._reader.names.typed(node.value, base, scope) or hinted(base, scope)
            defining = None if held is None else self._reader.returns.member_field(held, node.attr)
            if defining is None:
                opened = self._reader.names.parameter_read(node, scope) or UNKNOWN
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
            typed = self._reader.containers.literal_type(node, node.elts, elements, scope)
            if isinstance(node, ast.Tuple) and any(
                isinstance(element, ast.Starred) for element in node.elts
            ):
                return part(typed)
            found = Part(kind="array", elements=elements, symbol=LITERAL_CLASSES[type(node)])
            found._typed = typed
            return found
        if isinstance(node, ast.Dict | ast.Set):
            containers = self._reader.containers
            children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
            read = {id(child): self.value(child, scope) for child in children}
            if isinstance(node, ast.Set):
                elements = [read[id(e)] for e in node.elts]
                return part(containers.literal_type(node, node.elts, elements, scope))
            keys = [None if k is None else read[id(k)] for k in node.keys]
            return part(containers.dict_type(node, keys, [read[id(v)] for v in node.values], scope))
        if isinstance(node, ast.Lambda):
            return self._reader.bodies.read_lambda(node, scope)
        if isinstance(node, ast.IfExp):
            self.value(node.test, scope)
            tested = scope.flow.here()
            outside = scope.guards
            arms = [self._reader.guards.guard(node.test, holds, scope) for holds in (True, False)]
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
                own = [] if last else [self._reader.guards.guard(operand, decides, scope)]
                value = under(value, *before, *own)
                before.append(self._reader.guards.guard(operand, not decides, scope))
                values.append(value)
                ends_at.append(scope.flow.here())
                if not decides and not last:
                    narrowed.extend(self._reader.narrowing.narrow_in(operand, scope))
            self._reader.narrowing.unnarrow_after(narrowed, scope)
            scope.flow.join(ends_at)
            return merge(values)
        if isinstance(node, ast.Await):
            written = len(self._state.facts)
            awaited = self.value(node.value, scope)
            if not isinstance(node.value, ast.Call):
                return self._reader.awaits.await_value(node.value, awaited, scope)
            if awaited.source is not None:
                self._reader.awaits.awaited_call(awaited.source, written, scope)
            return awaited
        if isinstance(node, ast.Yield):
            # What the generator hands out (N10); the expression's own value is what the
            # caller sends back in, which no fact names.
            yielded = (
                CallArgument(kind="null") if node.value is None else self.value(node.value, scope)
            )
            if scope.frame is not None and scope.frame.generator:
                self._reader.bodies.write_return(yielded, scope, yielded=True)
            return UNKNOWN
        if isinstance(node, ast.NamedExpr):
            value = self.value(node.value, scope)
            self._reader.stores.store(node.target, value, scope)
            return value
        if isinstance(node, COMPREHENSIONS):
            return self._reader.containers.comprehension(node, scope)
        if isinstance(node, ast.Subscript):
            return self._reader.protocols.subscript(node, scope)
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Attribute):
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
        produced = self._reader.calls.invoke(site, operands, scope)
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
        produced = self._reader.calls.invoke(site, [values[id(h)] for h in holes], scope)
        return CallArgument(kind="concat", value=text, source=produced.source)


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
