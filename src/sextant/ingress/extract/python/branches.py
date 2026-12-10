"""Joins the names of the paths a branch, a loop or a `try` takes.

A local name holds the last value written to it on this path. Where two paths join with
different values, the name is a `merge` of them, as a JVM frame slot two branches wrote; it
is `unresolved` where a path does not set it or sets a value not followed. Every path that
reaches the join counts: a loop's `continue`s and `break`s, and the values an exception may
leave a `try` or a swallowing `with` with.
"""

import ast
from typing import TYPE_CHECKING

from sextant.domain.facts import CallArgument, CallGuard, TypeRef
from sextant.ingress.extract.python.frames import RECEIVER, UNKNOWN, LoopJumps, Scope
from sextant.ingress.extract.python.merging import join, one_of
from sextant.ingress.extract.python.narrowing import kept, narrowed, unended
from sextant.ingress.extract.python.scope_nodes import assigned, own_nodes

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader


class Branches:
    """Reads the bodies of each branching statement of one file's reading."""

    def __init__(self, reader: "BodyReader") -> None:
        self._reader = reader

    def branch(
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
        in each body (`Narrowing.of`): the name holds its value with that type there, and past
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
                self._reader.stores.capture(captured, scope)
                self._reader.statements.read(body, scope)
                points.append(flow.here())
            scope.guards = outside
            flow.join(points)
            return
        before = frame.values
        before_fields = dict(frame.fields)
        ends = []
        end_fields: list[dict[str, TypeRef]] = []
        end_guards: list[CallGuard | None] = []
        typed_names: list[tuple[str, CallArgument, CallArgument]] = []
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
                elif held is not None and held is not RECEIVER:
                    frame.values[name] = narrowed(held, typed)
                    typed_names.append((name, frame.values[name], held))
            self._reader.stores.capture(captured, scope)
            self._reader.statements.read(body, scope)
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
                for name, made, held in typed_names:
                    if end.get(name) is made:
                        end[name] = held
        frame.values = join(ends, end_guards) if ends else dict(before)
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

    def loop(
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
                assigned(own_nodes(body))
                | ({n.id for n in ast.walk(target) if isinstance(n, ast.Name)} if target else set())
            )
        )
        if frame is not None:
            for name in assigned(own_nodes(body)) & set(frame.values):
                frame.values[name] = UNKNOWN
            frame.jumps.append(jumps)
            # The body runs again after what it ends (`Frame.fields`).
            frame.fields = unended(frame, body)
            fields_before = dict(frame.fields)
        loop = flow.loop()
        if test is not None:
            self._reader.expressions.value(test, scope)
        element = (
            UNKNOWN
            if iterator is None
            else self._reader.protocols.step(iterator, scope, asynchronous)
        )
        flow.loop_tested(loop, endless=isinstance(test, ast.Constant) and bool(test.value))
        if target is not None:
            self._reader.stores.store(target, element, scope)
        self._reader.statements.read(body, scope)
        if frame is not None:
            frame.jumps.pop()
            ended = [frame.values] if flow.here() is not None else []
            frame.values = join([before, *jumps.continues, *ended])
        flow.loop_body_end(loop)
        self._reader.statements.read(orelse, scope)
        if frame is not None:
            ended = [frame.values] if flow.here() is not None else []
            if jumps.breaks or ended:
                frame.values = join([*jumps.breaks, *ended])
            frame.fields = kept(frame, fields_before)
        flow.loop_end(loop)

    def try_(self, node: ast.Try | ast.TryStar, scope: Scope) -> None:
        """A handler starts with any value the body gave a name before it raised, and a
        `finally` with the names of every way out."""
        frame = scope.frame
        flow = scope.flow
        before = self.protect(scope)
        fields_before = {} if frame is None else dict(frame.fields)
        jumped = [(len(j.breaks), len(j.continues)) for j in frame.jumps] if frame else []
        attempt = flow.try_body(has_finally=bool(node.finalbody))
        self._reader.statements.read(node.body, scope)
        # A handler starts from any point of the body.
        handled = self.raised(before, scope, keep=True)
        flow.try_else(attempt)
        self._reader.statements.read(node.orelse, scope)
        flow.try_handlers(attempt)
        ends = [frame.values] if frame is not None and flow.here() is not None else []
        for handler in node.handlers:
            flow.handler(attempt)
            if frame is not None and handled is not None:
                frame.values = dict(handled)
                frame.fields = kept(frame, fields_before)
            if handler.type is not None:
                self._reader.expressions.value(handler.type, scope)
            flow.handler_matched(attempt, catches_all=handler.type is None)
            if handler.name is not None:
                self._reader.stores.store(
                    ast.Name(id=handler.name, ctx=ast.Store()), UNKNOWN, scope
                )
            self._reader.statements.read(handler.body, scope)
            if frame is not None and flow.here() is not None:
                ends.append(frame.values)
            flow.handler_end(attempt)
        # The `finally` also runs on the way out of an exception, a `return`, a `break` or
        # a `continue`, from any point of the body, the `else` and the handlers.
        raised = self.raised(before, scope)
        if frame is not None and before is not None:
            frame.fields = kept(frame, fields_before)
            normal = join(ends) if ends else dict(before)
            if node.finalbody and raised is not None:
                frame.values = join([*ends, raised])
            else:
                frame.values = normal
        flow.try_finally(attempt)
        self._reader.statements.read(node.finalbody, scope)
        flow.try_end(attempt)
        if frame is not None and before is not None and node.finalbody:
            # After it, only the normal way out goes on; the names the `finally` sets have
            # the values it gave them.
            settled = assigned(own_nodes(node.finalbody))
            finished = frame.values
            frame.values = {
                **normal,
                **{name: finished.get(name, UNKNOWN) for name in settled},
            }
            for jumps, (breaks, continues) in zip(frame.jumps, jumped, strict=False):
                for state in [*jumps.breaks[breaks:], *jumps.continues[continues:]]:
                    state.update({name: UNKNOWN for name in settled})

    def protect(self, scope: Scope) -> dict[str, CallArgument] | None:
        """Start a block an exception may leave from any point: the names now, and a
        record of every value the block gives a name. None outside a function."""
        frame = scope.frame
        if frame is None:
            return None
        frame.writes.append({})
        # A name an import binds holds a value this scanner does not follow.
        return {**{name: UNKNOWN for name in frame.imported}, **frame.values}

    def raised(
        self, before: dict[str, CallArgument] | None, scope: Scope, *, keep: bool = False
    ) -> dict[str, CallArgument] | None:
        """The names where an exception left the block `protect` started: each one the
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
            state[name] = one_of([before[name], *values] if name in before else values)
        return state
