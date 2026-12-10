"""Decides whether the end of a body is reached."""

import ast


def always_raises(body: list[ast.stmt]) -> bool:
    """Whether every way through `body` ends in a raise: its end is not reached
    (`falls_through`, which reads `with`, `try`, `finally` and `match` as the flow does), and
    nothing in it leaves otherwise (a `return`, or a `break` or `continue` of an enclosing
    loop). Review Minor 8: one reading of the statements, not a second."""
    return not falls_through(body) and not any(_leaves_otherwise(node) for node in body)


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


def falls_through(body: list[ast.stmt]) -> bool:
    """Whether the end of `body` is reachable: no `return` or `raise` on every path."""
    return all(_statement_falls_through(node) for node in body)


def _statement_falls_through(node: ast.stmt) -> bool:
    if isinstance(node, ast.Return | ast.Raise):
        return False
    if isinstance(node, ast.If):
        return falls_through(node.body) or falls_through(node.orelse)
    if isinstance(node, ast.While):
        endless = isinstance(node.test, ast.Constant) and node.test.value is True
        return not endless or _breaks(node.body)
    if isinstance(node, ast.With | ast.AsyncWith):
        return falls_through(node.body)
    if isinstance(node, ast.Try | ast.TryStar):
        tried = falls_through(node.body + node.orelse) or any(
            falls_through(handler.body) for handler in node.handlers
        )
        return tried and falls_through(node.finalbody)
    if isinstance(node, ast.Match):
        irrefutable = any(
            isinstance(case.pattern, ast.MatchAs)
            and case.pattern.pattern is None
            and case.guard is None
            for case in node.cases
        )
        return not irrefutable or any(falls_through(case.body) for case in node.cases)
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


def raises_nothing(node: ast.stmt) -> bool:
    """Whether a statement can raise nothing of its own: `pass`, a jump, `global`, a
    docstring, or a `return` of a name or a constant."""
    if isinstance(node, ast.Pass | ast.Break | ast.Continue | ast.Global | ast.Nonlocal):
        return True
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant)
    if isinstance(node, ast.Return):
        return node.value is None or isinstance(node.value, ast.Constant | ast.Name)
    return False


def only_a_call(node: ast.Expr | ast.Assign | ast.AnnAssign | ast.Return) -> bool:
    """Whether the statement is one call and nothing that may raise after it: `a()`,
    `x = a()`, `return a()`."""
    if isinstance(node, ast.Assign | ast.AnnAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not all(isinstance(target, ast.Name) for target in targets):
            return False
    return isinstance(node.value, ast.Call)
