"""Lists the module-level names a statement binds outside a plain write."""

import ast

from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.version_tests import every_statement, live_arm


def rebound_names(tree: ast.Module, index: ModuleIndex, here: str) -> set[str]:
    """The module-level names some statement binds to a value this scanner does not read
    as a write: a loop or `with` target, an import, `del`, `:=`, an `except ... as`, a
    `match` capture, `+=`, or a `global` in a function. Such a name's
    writes are not all known, so it has no class. A library file's version tests are
    decided: the arm its Python does not run binds nothing."""
    rebound: set[str] = set()
    for node in every_statement(tree.body, index, here):
        if isinstance(node, ast.Global):
            rebound.update(node.names)
    for node in module_level(tree.body, index, here):
        if isinstance(node, ast.Import | ast.ImportFrom):
            rebound.update(
                (alias.asname or alias.name).partition(".")[0]
                for alias in node.names
                if alias.name != "*"
            )
        elif isinstance(node, ast.For | ast.AsyncFor):
            rebound.update(names(node.target))
        elif isinstance(node, ast.With | ast.AsyncWith):
            for item in node.items:
                if item.optional_vars is not None:
                    rebound.update(names(item.optional_vars))
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                rebound.update(names(target))
        elif isinstance(node, ast.AugAssign | ast.NamedExpr):
            rebound.update(names(node.target))
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            rebound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest is not None:
            rebound.add(node.rest)
    return rebound


def module_level(body: list[ast.stmt], index: ModuleIndex, here: str) -> list[ast.AST]:
    """Every node of the module's own scope: its statements and expressions, not the
    bodies of the functions and classes it defines (a comprehension's `:=` binds here),
    nor the arm of a version test a library file's Python does not run."""
    found: list[ast.AST] = []
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        found.append(node)
        live = live_arm(node, index, here) if isinstance(node, ast.If) else None
        if isinstance(node, ast.If) and live is not None:
            pending.extend([node.test, *live])
            continue
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            # Its decorators and defaults run here; its body does not.
            pending.extend(getattr(node, "decorator_list", []))
            pending.extend(d for d in [*node.args.defaults, *node.args.kw_defaults] if d)
            continue
        if isinstance(node, ast.ClassDef):
            pending.extend([*node.decorator_list, *node.bases, *node.keywords])
            continue
        pending.extend(ast.iter_child_nodes(node))
    return found


def names(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Tuple | ast.List):
        return [name for element in target.elts for name in names(element)]
    if isinstance(target, ast.Starred):
        return names(target.value)
    return []
