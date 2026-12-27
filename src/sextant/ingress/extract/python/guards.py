"""Puts a test's guard on the calls it decides."""

import ast
from typing import NamedTuple

from sextant.domain.facts import CallArgument, CallGuard, GuardWhen
from sextant.ingress.extract.python.frames import UNKNOWN, Scope
from sextant.ingress.extract.python.imports import is_typing
from sextant.ingress.extract.python.names import Names, is_dotted
from sextant.ingress.extract.python.narrowing import Narrowing
from sextant.ingress.extract.python.reachability import always_raises, falls_through
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.version_tests import live_arm

# What makes a test true (`CallGuard.when`), and what makes its negation true.
_OPPOSITE: dict[GuardWhen, GuardWhen] = {
    "true": "false",
    "false": "true",
    "one_of": "not_one_of",
    "not_one_of": "one_of",
}


class _Tested(NamedTuple):
    """The one value a test reads and what of it makes the test true (`when`), with the
    `classes` an `isinstance` test names."""

    value: CallArgument | None = None
    when: GuardWhen | None = None
    classes: list[str] | None = None


class Guards:
    """Reads each test of one file's reading as the guard it is."""

    def __init__(
        self, state: FileState, reading: Reading, names: Names, narrowing: Narrowing
    ) -> None:
        self._state = state
        self._reading = reading
        self._names = names
        self._narrowing = narrowing
        # What each test read (`_tested`), by the id of its node.
        self._tests: dict[int, _Tested] = {}

    def runs(self, test: ast.expr, scope: Scope) -> bool | None:
        """Whether an `if` test is true when the code runs, where the language fixes it: a
        constant, and `typing.TYPE_CHECKING`, which is false at run time (`not` either way).
        None for any other test."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self.runs(test.operand, scope)
            return None if inner is None else not inner
        if isinstance(test, ast.Constant):
            return bool(test.value)
        if isinstance(test, ast.Name | ast.Attribute):
            targets = self._names.targets(test, scope)
            if targets is not None and len(targets) == 1 and is_typing(targets[0], "TYPE_CHECKING"):
                return False
        return None

    def guard(self, test: ast.expr, holds: bool, scope: Scope) -> CallGuard | None:
        """The guard an undecided test puts on the calls of its arm `holds` (D00 §5
        `call_site.guards`); None where the language decides the test (`runs`)."""
        if _entry_point_test(test):
            return None
        runs = self.runs(test, scope)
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
        tested = self._compared(test) or self._tested(test, scope)
        return CallGuard(
            test=ast.unparse(test),
            holds=holds,
            reads=reads,
            fields=self._fields(reads, scope),
            value=tested.value,
            when=tested.when,
            classes=tested.classes,
        )

    def _compared(self, test: ast.expr) -> _Tested | None:
        """The read a comparison in `test` compares (`call_site.compared_to`), and `when` where
        the test is that comparison or its negation; with no `when` where it is one part of the
        test, which reads the value in a way not decided. None where it compares no read."""
        operand: ast.expr = test
        when: GuardWhen = "one_of"
        while isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not):
            operand, when = operand.operand, _OPPOSITE[when]
        value = self._state.compared.get(id(operand))
        if value is not None and isinstance(operand, ast.Compare):
            is_one = isinstance(operand.ops[0], ast.Eq | ast.In)
            return _Tested(value, when if is_one else _OPPOSITE[when])
        parts = (self._state.compared.get(id(part)) for part in ast.walk(test))
        value = next((one for one in parts if one is not None), None)
        return None if value is None else _Tested(value)

    def _tested(self, test: ast.expr, scope: Scope) -> _Tested:
        """The one value a test reads and what of it makes the test true (`CallGuard.value`,
        `when`): `x`, `not x`, `x is None`, `x is not None`, with `x` a name or a dotted name;
        and `isinstance(x, C)`, with the classes it names.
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
        found = _Tested()
        named = self._narrowing.tested_classes(operand, scope)
        if named is not None:
            value = self._read_again(named[0], scope)
            if value != UNKNOWN:
                found = _Tested(value, "one_of" if when == "true" else "not_one_of", named[1])
        elif is_dotted(operand):
            value = self._read_again(operand, scope)
            if value.kind != UNKNOWN.kind:
                found = _Tested(value, when)
        self._tests[id(test)] = found
        return found

    def _read_again(self, node: ast.expr, scope: Scope) -> CallArgument:
        self._state.rereading, held = True, self._state.rereading
        try:
            return self._reading.value(node, scope)
        finally:
            self._state.rereading = held

    def _fields(self, reads: list[str], scope: Scope) -> dict[str, str]:
        """Each dotted read of a test that is a read of a field, to that field's symbol, as the
        same text would be as a call argument (`Expressions.value`, R23; ruling R27). A read it
        cannot type is left out. A dotted name holds no call, so reading it writes none."""
        found: dict[str, str] = {}
        self._state.rereading = True
        try:
            for text in reads:
                node = ast.parse(text, mode="eval").body
                if isinstance(node, ast.Attribute):
                    value = self._reading.value(node, scope)
                    if value.kind == "field" and value.symbol:
                        found[text] = value.symbol
        finally:
            self._state.rereading = False
        return found

    def guard_after(self, node: ast.stmt, scope: Scope) -> CallGuard | None:
        """The guard an `if` puts on the statements after it, where exactly one of its arms
        always leaves by `return` and the test is undecided; None otherwise. An arm that always
        RAISES guards nothing: the test only decides whether the program goes on at all
        (`if bad: raise ValueError(...)`), and code that does not run is not Sextant's to
        describe (ruled 2026-11-07)."""
        if not isinstance(node, ast.If):
            return None
        body, orelse = falls_through(node.body), falls_through(node.orelse)
        if (
            body == orelse
            or live_arm(node, self._state.context.index, self._state.context.here) is not None
        ):
            return None
        if always_raises(node.orelse if body else node.body):
            return None
        return self.guard(node.test, body, scope)

    def arm_guards(self, node: ast.If, scope: Scope) -> list[CallGuard | None]:
        """The guard each arm of an undecided `if` puts on its calls: none on an arm whose
        other arm always raises, for the reason `guard_after` gives."""
        return [
            None if always_raises(node.orelse) else self.guard(node.test, True, scope),
            None if always_raises(node.body) else self.guard(node.test, False, scope),
        ]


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


def _reads(test: ast.expr) -> list[str]:
    """The names and dotted names `test` reads, as written, in the order it reads them, each
    once (`CallGuard.reads`): a dotted name is read whole, never its parts."""
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.expr) and is_dotted(node):
            found.append(ast.unparse(node))
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(test)
    return list(dict.fromkeys(found))
