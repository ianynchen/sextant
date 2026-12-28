"""Dispatches one statement to the job that reads it.

Every body is read: a module body and a class body (their `<clinit>`), a function, a nested
function and a `lambda`.

Each call's place in its body's control flow (D00 §5 rule 9) is read by `flow.py`, which
`statements.py` drives with the jobs it dispatches to.
"""

import ast
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from sextant.domain.facts import CallArgument
from sextant.ingress.extract.python.body_imports import BodyImports
from sextant.ingress.extract.python.branches import Branches
from sextant.ingress.extract.python.callees import Callees
from sextant.ingress.extract.python.declarations import Declarations
from sextant.ingress.extract.python.frames import RECEIVER, UNKNOWN, Scope
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.function_declarations import FunctionDeclarations
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.merging import join
from sextant.ingress.extract.python.narrowing import Narrowing, kept, narrowed
from sextant.ingress.extract.python.place_types import expect, takes_a_type
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.scope_nodes import captures
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.typing_rules import attribute_scope, type_ref
from sextant.ingress.extract.python.version_tests import live_arm

# What `with x as y` binds `y` to: `type(x).__enter__(x)`.
_ENTER = "__enter__"
_ASYNC_ENTER = "__aenter__"
# An element delete, as the language makes it (`del x[i]`).
_DELITEM = "__delitem__"
# A literal a local holds that the code it is handed to can change: read once as written.
_MUTABLE = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)


@dataclass(frozen=True, slots=True)
class StatementJobs:
    """The jobs a statement's reading hands it to."""

    callees: Callees
    protocols: Protocols
    stores: Stores
    guards: Guards
    branches: Branches
    imports: BodyImports
    bodies: FunctionBodies
    functions: FunctionDeclarations
    declarations: Declarations
    narrowing: Narrowing


class Statements:
    """Dispatches each statement of one file's reading."""

    def __init__(self, state: FileState, reading: Reading, jobs: StatementJobs) -> None:
        self._state = state
        self._reading = reading
        self._jobs = jobs

    def read(self, body: Iterable[ast.stmt], scope: Scope) -> None:
        """Read one block's statements in order."""
        held = scope.guards
        for node in body:
            self._statement(node, scope)
            after = self._jobs.guards.guard_after(node, scope)
            if after is not None:
                # What follows an arm that always leaves runs only where its test went the
                # other way (an early `return` or `raise`): guarded to the end of this block.
                scope.guards = (*scope.guards, after)
        scope.guards = held

    def _statement(self, node: ast.stmt, scope: Scope) -> None:
        if isinstance(node, ast.TypeAlias) and isinstance(node.name, ast.Name):
            # `type X = v` is read as `X = v` (ruling R6): the same calls, and a write of the
            # result to `X`. Python evaluates `v` when it is first asked for (`__value__`, as
            # FastAPI reads it), which changes when it runs, not what it is.
            node = ast.copy_location(ast.Assign(targets=[node.name], value=node.value), node)
        if not _raises_nothing(node):
            scope.flow.statement()
        # Each form has its method in `_STATEMENTS`; a form not there writes nothing.
        reader = _STATEMENTS.get(type(node))
        if reader is not None:
            reader(self, node, scope)

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> None:
        self._jobs.functions.function(node, scope)

    def _class(self, node: ast.ClassDef, scope: Scope) -> None:
        self._jobs.declarations.class_(node, scope)

    def _assignment(self, node: ast.Assign | ast.AnnAssign, scope: Scope) -> None:
        if isinstance(node, ast.AnnAssign) and node.value is not None and takes_a_type(node.value):
            written = type_ref(node.annotation, attribute_scope(node.annotation, scope.types))
            expect(node.value, written, self._state.expected)
        frame = scope.frame
        if frame is None:
            self._jobs.declarations.assignment(node, scope)
        elif node.value is not None:
            value = self._reading.value(node.value, scope)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                self._jobs.stores.store(target, value, scope)
                if isinstance(node.value, _MUTABLE) and isinstance(target, ast.Name):
                    frame.mutable.add(target.id)
        if frame is not None and isinstance(node, ast.AnnAssign):
            self._jobs.declarations.method_field(node, scope)
        if _only_a_call(node):
            scope.flow.quiet()

    def _expression(self, node: ast.Expr, scope: Scope) -> None:
        self._reading.value(node.value, scope)
        if _only_a_call(node):
            scope.flow.quiet()

    def _return(self, node: ast.Return, scope: Scope) -> None:
        frame = scope.frame
        value = (
            CallArgument(kind="null")
            if node.value is None
            else self._reading.value(node.value, scope)
        )
        if frame is not None and not frame.generator:
            self._jobs.bodies.write_return(value, scope)
        if _only_a_call(node):
            scope.flow.quiet()
        scope.flow.jump("return")

    def _jump(self, node: ast.Break | ast.Continue, scope: Scope) -> None:
        frame = scope.frame
        if frame is not None and frame.jumps and scope.flow.here() is not None:
            jumps = frame.jumps[-1]
            taken = jumps.breaks if isinstance(node, ast.Break) else jumps.continues
            taken.append(dict(frame.values))
        scope.flow.jump("break" if isinstance(node, ast.Break) else "continue")

    def _if(self, node: ast.If, scope: Scope) -> None:
        self._reading.value(node.test, scope)
        live = live_arm(node, self._state.context.index, self._state.context.here)
        runs = (
            self._jobs.guards.runs(node.test, scope)
            if scope.class_path is not None and scope.frame is None
            else None
        )
        if live is None and runs is not None:
            # A class body's `if TYPE_CHECKING:` and `if False:` never run (task 9c review
            # Minor 1, N2): both arms are read as before, and a name the dead arm declares
            # is marked so (`FileState.never_runs`), which keeps it out of a payload's
            # field set.
            dead_arm = node.orelse if runs else node.body
            for dead in ast.walk(ast.Module(body=dead_arm, type_ignores=[])):
                if isinstance(dead, ast.stmt):
                    self._state.never_runs.add(id(dead))
        if live is not None:
            # A library read for a known Python runs one arm of a version test.
            self._jobs.branches.branch([live], scope)
        else:
            self._jobs.branches.branch(
                [node.body, node.orelse],
                scope,
                narrows=self._jobs.narrowing.of(node.test, scope),
                guards=self._jobs.guards.arm_guards(node, scope),
            )

    def _for(self, node: ast.For | ast.AsyncFor, scope: Scope) -> None:
        asynchronous = isinstance(node, ast.AsyncFor)
        iterator = self._jobs.protocols.iterate(node.iter, scope, asynchronous=asynchronous)
        self._jobs.branches.loop(
            node.body,
            node.orelse,
            scope,
            target=node.target,
            iterator=iterator,
            asynchronous=asynchronous,
        )

    def _while(self, node: ast.While, scope: Scope) -> None:
        self._jobs.branches.loop(node.body, node.orelse, scope, test=node.test)

    def _with(self, node: ast.With | ast.AsyncWith, scope: Scope) -> None:
        frame = scope.frame
        enter = _ASYNC_ENTER if isinstance(node, ast.AsyncWith) else _ENTER
        managers = []
        before = self._jobs.branches.protect(scope)
        fields_before = {} if frame is None else dict(frame.fields)
        for item in node.items:
            manager = self._reading.value(item.context_expr, scope)
            entering = self._jobs.callees.on_value(manager, enter, scope)
            entered = self._reading.invoke(entering, [], scope)
            if item.optional_vars is not None:
                self._jobs.stores.store(item.optional_vars, entered, scope)
            managers.append(scope.flow.with_block())
        self.read(node.body, scope)
        # A manager may swallow what the block raised, and the code after the block
        # then runs with any value the block gave a name before it raised.
        swallowed = self._jobs.branches.raised(before, scope)
        for exit_point in reversed(managers):
            scope.flow.with_end(exit_point)
        if frame is not None and swallowed is not None:
            ended = [frame.values] if scope.flow.here() is not None else []
            frame.values = join([swallowed, *ended])
            frame.fields = kept(frame, fields_before)

    def _try(self, node: ast.Try | ast.TryStar, scope: Scope) -> None:
        self._jobs.branches.try_(node, scope)

    def _match(self, node: ast.Match, scope: Scope) -> None:
        frame = scope.frame
        subject = self._reading.value(node.subject, scope)
        # A case's guard runs where its pattern matched; where the pattern or the guard
        # fails, the next case is tried. The names a pattern captures are written where
        # it matched, so its guard and its body read them.
        flow = scope.flow
        starts: list[int | None] = []
        bound = [captures(case.pattern, subject) for case in node.cases]
        untried = flow.here()
        for case, captured in zip(node.cases, bound, strict=True):
            flow.at(untried)
            if case.guard is not None:
                held = None if frame is None else dict(frame.values)
                self._jobs.stores.capture(captured, scope)
                self._reading.value(case.guard, scope)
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
        self._jobs.branches.branch(
            [case.body for case in node.cases] + [[]],
            scope,
            [*starts, untried],
            [*bound, []],
        )

    def _raise(self, node: ast.Raise, scope: Scope) -> None:
        for part in (node.exc, node.cause):
            if part is not None:
                self._reading.value(part, scope)
        scope.flow.raises()

    def _assert(self, node: ast.Assert, scope: Scope) -> None:
        frame = scope.frame
        # `python -O` drops it; else a false test raises.
        skipped = scope.flow.here()
        self._reading.value(node.test, scope)
        passed = scope.flow.here()
        if node.msg is not None:
            self._reading.value(node.msg, scope)
        scope.flow.raises()
        scope.flow.join([skipped, passed])
        # Past it the test held (`if not t: raise`); `python -O` drops only the check.
        narrows = self._jobs.narrowing.of(node.test, scope)
        if narrows and frame is not None:
            for name, typed in narrows[0].items():
                local = frame.values.get(name)
                if "." in name:
                    frame.fields[name.partition(".")[2]] = typed
                elif local is not None and local is not RECEIVER:
                    frame.values[name] = narrowed(local, typed)

    def _delete(self, node: ast.Delete, scope: Scope) -> None:
        for target in _deleted(node.targets):
            if isinstance(target, ast.Subscript):
                self._jobs.protocols.subscript(target, scope, _DELITEM)
            else:
                self._jobs.stores.store(target, UNKNOWN, scope)

    def _import(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        self._jobs.imports.bind(node, scope)

    def _augmented(self, node: ast.AugAssign, scope: Scope) -> None:
        """`x += v` is `x = x + v`, with the target's object read once. A module or class
        name is written to its static field, as an assignment there is. An attribute's object, and
        an element's object and index, are read once too: `x[f()] += v` runs `f()` once (OI-513)."""
        target = node.target
        parts: list[ast.expr] = []
        if isinstance(target, ast.Subscript):
            index = target.slice
            bounds = (
                [index.lower, index.upper, index.step] if isinstance(index, ast.Slice) else [index]
            )
            parts = [target.value, *(b for b in bounds if b is not None)]
        elif isinstance(target, ast.Attribute):
            parts = [target.value]
        for piece in parts:
            self._state.read_once[id(piece)] = self._reading.value(piece, scope)
        loaded = _as_load(target)
        value = self._reading.value(ast.BinOp(left=loaded, op=node.op, right=node.value), scope)
        if scope.frame is None and isinstance(target, ast.Name):
            self._jobs.stores.write_field(f"{scope.owner}{target.id}.", value, scope)
        else:
            self._jobs.stores.store(target, value, scope)
        for piece in parts:
            self._state.read_once.pop(id(piece), None)


# Each form of statement to the method that reads it. A new form is one method and one line.
_STATEMENTS: dict[type[ast.stmt], Callable[[Statements, Any, Scope], None]] = {
    ast.FunctionDef: Statements._function,
    ast.AsyncFunctionDef: Statements._function,
    ast.ClassDef: Statements._class,
    ast.Assign: Statements._assignment,
    ast.AnnAssign: Statements._assignment,
    ast.AugAssign: Statements._augmented,
    ast.Expr: Statements._expression,
    ast.Return: Statements._return,
    ast.Break: Statements._jump,
    ast.Continue: Statements._jump,
    ast.If: Statements._if,
    ast.For: Statements._for,
    ast.AsyncFor: Statements._for,
    ast.While: Statements._while,
    ast.With: Statements._with,
    ast.AsyncWith: Statements._with,
    ast.Try: Statements._try,
    ast.TryStar: Statements._try,
    ast.Match: Statements._match,
    ast.Raise: Statements._raise,
    ast.Assert: Statements._assert,
    ast.Delete: Statements._delete,
    ast.Import: Statements._import,
    ast.ImportFrom: Statements._import,
}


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
