"""Names the class a function that writes no return type builds what it returns from."""

import ast


def built_class(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.expr | None:
    """The name a function with no return annotation calls to build what it returns: every
    `return` of its own body (not a nested function's) gives one call of the same name
    (`return Namespace(...)`), or a local name the body writes once, with such a call
    (`ns = Namespace(...)`, `return ns`). None for a generator, for a body that returns
    anything else on some path, and where the returns name two things. A name the body binds
    itself is no module name: a parameter, an import, a nested `def` or class, and a returned
    name that is a parameter too (the caller may hand in another object) give None. Whether
    the name is a class is the caller's check (`_gives_a_class`): a call of a function says
    nothing."""
    returns: list[ast.Return] = []
    stores: dict[str, list[ast.expr | None]] = {}
    arguments = node.args
    for parameter in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *filter(None, (arguments.vararg, arguments.kwarg)),
    ):
        stores.setdefault(parameter.arg, []).append(None)
    pending: list[ast.AST] = list(node.body)
    while pending:
        each = pending.pop()
        if isinstance(each, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            stores.setdefault(each.name, []).append(None)
            continue
        if isinstance(each, ast.Lambda):
            continue
        if isinstance(each, ast.Import | ast.ImportFrom):
            for alias in each.names:
                stores.setdefault((alias.asname or alias.name).split(".")[0], []).append(None)
        if isinstance(each, ast.MatchAs | ast.MatchStar) and each.name is not None:
            stores.setdefault(each.name, []).append(None)
        if isinstance(each, ast.Yield | ast.YieldFrom):
            return None
        if isinstance(each, ast.Return):
            returns.append(each)
        if isinstance(each, ast.Name) and isinstance(each.ctx, ast.Store):
            stores.setdefault(each.id, []).append(None)
        if (
            isinstance(each, ast.Assign)
            and len(each.targets) == 1
            and isinstance(each.targets[0], ast.Name)
        ):
            # Counted once here, with its value; the target is not visited again.
            stores.setdefault(each.targets[0].id, []).append(each.value)
            pending.append(each.value)
            continue
        pending.extend(ast.iter_child_nodes(each))
    built: dict[str, ast.expr] = {}
    for returned in returns:
        value = returned.value
        if isinstance(value, ast.Name):
            written = stores.get(value.id, [])
            value = written[0] if len(written) == 1 else None
        if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name | ast.Attribute):
            return None
        named: ast.expr = value.func
        while isinstance(named, ast.Attribute):
            named = named.value
        if not isinstance(named, ast.Name) or named.id in stores:
            return None
        built[ast.dump(value.func)] = value.func
    return next(iter(built.values())) if len(built) == 1 else None
