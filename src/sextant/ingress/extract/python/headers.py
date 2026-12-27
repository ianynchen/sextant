"""Cuts a module to the header a library or project type needs."""

import ast
import copy
from collections.abc import Iterator, Mapping
from dataclasses import replace

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import ParentsUnread
from sextant.ingress.extract.python.class_heads import class_kind, class_shapes, parents
from sextant.ingress.extract.python.class_hierarchy import Alias
from sextant.ingress.extract.python.constructed_attributes import constructions
from sextant.ingress.extract.python.declared_types import declared_types, factory_calls
from sextant.ingress.extract.python.imports import ModuleIndex, bind_names
from sextant.ingress.extract.python.module_header import HeaderTypes
from sextant.ingress.extract.python.module_names import names
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.typing_rules import TypeScope, alias_type, type_symbol
from sextant.ingress.extract.python.version_tests import live_arm


def header_types(tree: ast.Module, module: str, types: TypeScope, is_package: bool) -> HeaderTypes:
    """What another file's header says (`project.ProjectHeaders`): its class shapes, the
    returns its `def`s declare, the attributes its class bodies declare, the type each
    module-level type alias (and each type variable) is, the function each module-level name is written from
    (`factory_calls`) and the construction of each class attribute, read as this file's own
    are. An alias bound two ways, or whose type the file does not name, has none."""
    classes = class_shapes(tree.body, module, types.names, types)
    returns, fields = declared_types(
        tree.body, module, types, is_package=is_package, index=types.index
    )
    factories = factory_calls(tree, types)
    aliases: dict[str, Alias] = {}
    for name, binding in types.names.items():
        if len(binding.targets) != 1:
            continue
        (target,) = binding.targets
        if target.module != module or target.member != name:
            continue
        if target.kind != "type_variable" and target.alias_of is None:
            continue
        typed = alias_type(target, types)
        if typed is not None:
            aliases[name] = typed
    made = constructions(tree.body, module, types, is_package=is_package, index=types.index)
    return classes, returns, fields, aliases, factories, made


def single_classes(
    tree: ast.Module, here: str, index: ModuleIndex
) -> tuple[dict[str, list[ast.ClassDef]], frozenset[str]]:
    """Each class the file's facts name by its statement alone (ruling R20), by its path
    (`Outer.Inner`), with the class statements from the outermost to it: one at module or
    class-body level, through `if`, `try`, `with`, loops and `match` as `file_facts` reads
    them, whose path no other class statement of the file holds (one inside a function has
    that function's name in its own, `outer$Local`). A class defined twice is not here:
    which statement the facts keep is the whole file's question. Beside them, the name of
    every such statement: a name none holds is no class of the file's facts. An arm of a
    version test the read does not run (`version_tests.live_arm`) holds no class statement."""
    every: dict[str, list[list[ast.ClassDef]]] = {}
    pending: list[tuple[list[ast.ClassDef], list[ast.stmt]]] = [([], tree.body)]
    while pending:
        outer, body = pending.pop()
        for statement in _scope_statements(body, index, here):
            if isinstance(statement, ast.ClassDef):
                chain = [*outer, statement]
                every.setdefault(".".join(part.name for part in chain), []).append(chain)
                pending.append((chain, statement.body))
    found = {path: chains[0] for path, chains in every.items() if len(chains) == 1}
    return found, frozenset(path.rpartition(".")[2] for path in every)


def _scope_statements(body: list[ast.stmt], index: ModuleIndex, here: str) -> Iterator[ast.stmt]:
    """Every statement of one scope that the read runs: `body`'s, and those of the blocks
    its compound statements hold (one arm of a decided version test), not a function's or a
    class's own body."""
    for node in body:
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        live = live_arm(node, index, here) if isinstance(node, ast.If) else None
        if live is not None:
            yield from _scope_statements(live, index, here)
            continue
        for _, value in ast.iter_fields(node):
            if not isinstance(value, list):
                continue
            for item in value:
                if isinstance(item, ast.stmt):
                    yield from _scope_statements([item], index, here)
                elif isinstance(item, ast.ExceptHandler | ast.match_case):
                    yield from _scope_statements(item.body, index, here)


def class_header(
    chain: list[ast.ClassDef], here: str, types: TypeScope, *, is_package: bool
) -> tuple[ConstructKind, list[str], ParentsUnread | None]:
    """What a type header says of the last class of `chain` (`single_classes`): its
    construct kind, its written parents and whether they stop early, read against the
    names `file_facts` reads its bases against (`types`, the module's, then each outer
    class body's), so the two agree."""
    path: str | None = None
    for outer in chain[:-1]:
        path = f"{path}.{outer.name}" if path else outer.name
        generic = types.with_type_parameters(outer.type_params)
        class_names = bind_names(
            outer.body, here, is_package=is_package, index=types.index, owner=path
        )
        types = replace(generic, class_names=class_names, self_type=type_symbol(Target(here, path)))
    node = chain[-1]
    written, parents_unread, _ = parents(node, types.with_type_parameters(node.type_params))
    return class_kind(node, types), written, parents_unread


def header_body_tree(
    tree: ast.Module,
    paths: list[str],
    index: ModuleIndex,
    here: str,
    whole: frozenset[str] = frozenset(),
    functions: Mapping[int, ast.stmt] | None = None,
) -> tuple[ast.Module, frozenset[str]]:
    """The library module `tree` as a type header reads its classes at `paths` (task 9c
    review C2): with `file_facts`, the reader of a module's own classes, over a copy that
    keeps what binds a name (imports, every class and function statement, each function's
    body left out and a module-level function's decorators and defaults with it), the
    classes' bodies, and of the module's other statements only the assignments to the names
    those classes use, followed through the names those assignments use in turn. Also those
    module-level names. A version test's arm the read does not run is left out, as
    `file_facts` leaves it. The top-level classes named in `whole` (a module class's lookup
    order holds them), and the classes nested in them it names (`Outer.Inner`), keep their
    functions' bodies, and the names those bodies use count as used. Each module-level function
    in `functions`, by the identity of its node, is kept as the statement given there, and its
    name is a used one. Nothing of `tree` itself is changed."""
    functions = functions or {}
    tops = {path.partition(".")[0] for path in paths}
    used: set[str] = set()
    for node in _scope_statements(tree.body, index, here):
        if isinstance(node, ast.ClassDef) and node.name in tops:
            used |= _class_names_used(node, node.name, whole)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and id(node) in functions:
            used |= {node.name} | _names_used(functions[id(node)])
    assignments = [
        node
        for node in _scope_statements(tree.body, index, here)
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.TypeAlias)
    ]
    while True:
        grown = set(used)
        for node in assignments:
            if _assigned(node) & used:
                grown |= _names_used(node)
        if grown == used:
            break
        used = grown
    body = _kept_statements(tree.body, used, index, here, tops, whole, functions)
    return ast.Module(body=body or [ast.Pass()], type_ignores=[]), frozenset(used)


def _class_names_used(node: ast.ClassDef, path: str, whole: frozenset[str]) -> set[str]:
    """Every name the class `node` at `path` reads: its functions' bodies too where `whole`
    names it, and so for a class nested in it that `whole` names (OI-545)."""
    if path in whole:
        return {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}
    if not any(one.startswith(path + ".") for one in whole):
        return _names_used(node)
    found: set[str] = set()
    for part in (*node.bases, *node.keywords, *node.decorator_list):
        found |= _names_used(part)
    for item in node.body:
        found |= (
            _class_names_used(item, f"{path}.{item.name}", whole)
            if isinstance(item, ast.ClassDef)
            else _names_used(item)
        )
    return found


def _class_kept(node: ast.ClassDef, path: str, whole: frozenset[str]) -> ast.ClassDef:
    """The class `node` at `path` as a header reads it: whole where `whole` names it, its
    functions' bodies left out otherwise, except a class nested in it that `whole` names, kept
    by this same rule (OI-545)."""
    if path in whole:
        return node
    if not any(one.startswith(path + ".") for one in whole):
        return without_function_bodies(node)
    copied = copy.copy(node)
    copied.body = [
        _class_kept(item, f"{path}.{item.name}", whole)
        if isinstance(item, ast.ClassDef)
        else without_function_bodies(item)
        for item in node.body
    ]
    return copied


def _names_used(node: ast.AST) -> set[str]:
    """Every name `node` reads, a function's own body left out."""
    found: set[str] = set()
    pending: list[ast.AST] = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, ast.Name):
            found.add(current.id)
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
            pending.extend([*current.decorator_list, current.args])
            if current.returns is not None:
                pending.append(current.returns)
            continue
        pending.extend(ast.iter_child_nodes(current))
    return found


def _assigned(node: ast.Assign | ast.AnnAssign | ast.TypeAlias) -> set[str]:
    targets = (
        node.targets
        if isinstance(node, ast.Assign)
        else [node.name if isinstance(node, ast.TypeAlias) else node.target]
    )
    return {name for target in targets for name in names(target)}


def _kept_statements(
    body: list[ast.stmt],
    used: set[str],
    index: ModuleIndex,
    here: str,
    tops: set[str],
    whole: frozenset[str],
    functions: Mapping[int, ast.stmt],
) -> list[ast.stmt]:
    kept: list[ast.stmt] = []
    for node in body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            kept.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in tops:
            kept.append(_class_kept(node, node.name, whole))
        elif isinstance(node, ast.ClassDef):
            # Another class binds its name and nothing a header class's body reads.
            kept.append(
                ast.copy_location(
                    ast.ClassDef(
                        name=node.name,
                        bases=[],
                        keywords=[],
                        body=[ast.Pass()],
                        decorator_list=[],
                        type_params=[],
                    ),
                    node,
                )
            )
        elif id(node) in functions:
            kept.append(functions[id(node)])
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            stub = without_function_bodies(node)
            stub.decorator_list = []
            stub.args = copy.copy(node.args)
            stub.args.defaults = []
            stub.args.kw_defaults = [None] * len(node.args.kwonlyargs)
            kept.append(stub)
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.TypeAlias):
            if _assigned(node) & used:
                kept.append(node)
        elif isinstance(node, ast.If):
            live = live_arm(node, index, here)
            if live is not None:
                kept.extend(_kept_statements(live, used, index, here, tops, whole, functions))
                continue
            inner = _kept_statements(node.body, used, index, here, tops, whole, functions)
            other = _kept_statements(node.orelse, used, index, here, tops, whole, functions)
            if inner or other:
                kept.append(
                    ast.copy_location(
                        ast.If(test=node.test, body=inner or [ast.Pass()], orelse=other), node
                    )
                )
        elif isinstance(node, ast.Try | ast.TryStar):
            inner = _kept_statements(node.body, used, index, here, tops, whole, functions)
            handlers = [
                ast.copy_location(
                    ast.ExceptHandler(
                        type=handler.type,
                        name=handler.name,
                        body=_kept_statements(
                            handler.body, used, index, here, tops, whole, functions
                        )
                        or [ast.Pass()],
                    ),
                    handler,
                )
                for handler in node.handlers
            ]
            if inner or any(not isinstance(h.body[0], ast.Pass) for h in handlers):
                kept.append(
                    ast.copy_location(
                        type(node)(
                            body=inner or [ast.Pass()],
                            handlers=handlers,
                            orelse=_kept_statements(
                                node.orelse, used, index, here, tops, whole, functions
                            ),
                            finalbody=_kept_statements(
                                node.finalbody, used, index, here, tops, whole, functions
                            ),
                        ),
                        node,
                    )
                )
    return kept


def without_function_bodies[N: ast.stmt](node: N) -> N:
    """A shallow copy of `node` with every function's body, at any depth, written `...`. The
    statements it keeps are `node`'s own, unchanged."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        stub = copy.copy(node)
        stub.body = [ast.copy_location(ast.Expr(value=ast.Constant(value=...)), node)]
        return stub
    copied = None
    for name, value in ast.iter_fields(node):
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            copied = copied or copy.copy(node)
            setattr(copied, name, [without_function_bodies(item) for item in value])
        elif (
            isinstance(value, list)
            and value
            and isinstance(value[0], ast.ExceptHandler | ast.match_case)
        ):
            copied = copied or copy.copy(node)
            parts = []
            for part in value:
                held = copy.copy(part)
                held.body = [without_function_bodies(item) for item in part.body]
                parts.append(held)
            setattr(copied, name, parts)
    return copied or node
