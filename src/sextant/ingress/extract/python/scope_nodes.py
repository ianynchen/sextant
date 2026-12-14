"""Lists the nodes of one function's own scope, with the names they bind or read."""

import ast
from collections.abc import Iterable, Iterator

from sextant.domain.facts import CallArgument
from sextant.ingress.extract.python.frames import UNKNOWN
from sextant.ingress.extract.python.version_tests import every_statement

_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def held(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> set[str]:
    """The names a function holds itself: its parameters and what its own scope writes, but a
    name it declares `global` or `nonlocal`."""
    body = [node.body] if isinstance(node, ast.Lambda) else node.body
    written = node.args
    own = assigned(own_nodes(body)) | {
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
        for each in own_nodes(body)
        if isinstance(each, ast.Global | ast.Nonlocal)
        for n in each.names
    }
    return own - declared


def reads_within(nodes: Iterable[ast.AST]) -> Iterator[ast.Name]:
    """Every name read in `nodes`, in the functions nested in them too, but a nested function's
    or `lambda`'s reads of the names it holds itself (`held`, OI-536)."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            inner = [node.body] if isinstance(node, ast.Lambda) else node.body
            own = held(node)
            yield from (read for read in reads_within(inner) if read.id not in own)
            # Its decorators, defaults and annotations are read where it is made.
            stack.extend(child for child in ast.iter_child_nodes(node) if child not in inner)
            continue
        stack.extend(ast.iter_child_nodes(node))


def own_nodes(body: Iterable[ast.AST]) -> Iterator[ast.AST]:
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
        if isinstance(node, COMPREHENSIONS):
            stack.append(node.generators[0].iter)
            continue
        stack.extend(ast.iter_child_nodes(node))


def rebound_nonlocal(body: list[ast.stmt]) -> set[str]:
    """The names a function nested at any depth in `body` declares `nonlocal` and writes:
    it may run at any time the enclosing body hands it on to, so that body cannot order
    those writes against its own reads. A name of a deeper function bound again between
    is counted too, which can only leave a value unknown."""
    found: set[str] = set()
    for node in every_statement(body):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            own = list(own_nodes(node.body))
            declared = {n for each in own if isinstance(each, ast.Nonlocal) for n in each.names}
            found |= declared & assigned(own)
    return found


def captures(pattern: ast.pattern, subject: CallArgument) -> list[tuple[str, CallArgument]]:
    """The names a `match` case's pattern binds, each with its value: the subject itself for
    a capture of the whole (`case Client() as s`, `case s`), and a part of it, which this
    scanner does not split, for every other (`case [s, *rest]`, `case {"k": s, **rest}`)."""
    found: list[tuple[str, CallArgument]] = []
    for node in ast.walk(pattern):
        if isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
            found.append((node.name, subject if node is pattern else UNKNOWN))
        elif isinstance(node, ast.MatchMapping) and node.rest:
            found.append((node.rest, UNKNOWN))
    return found


def assigned(nodes: Iterable[ast.AST]) -> set[str]:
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
