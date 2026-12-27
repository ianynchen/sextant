"""Reads the types a module's functions declare."""

import ast
from collections.abc import Iterator
from dataclasses import replace

from sextant.domain.facts import Parameter, TypeRef
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor
from sextant.ingress.extract.python.calls import INIT
from sextant.ingress.extract.python.imports import (
    ModuleIndex,
    bind_names,
    calls_through,
    holds_decorated_value,
)
from sextant.ingress.extract.python.module_names import module_level, names, rebound_names
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.signatures import signature
from sextant.ingress.extract.python.type_refs import BUILTINS
from sextant.ingress.extract.python.typing_rules import (
    SELF,
    TypeScope,
    attribute_scope,
    own_return_type,
    type_symbol,
)
from sextant.ingress.extract.python.version_tests import live_statements

SETTER_SUFFIX = "="


def factory_calls(tree: ast.Module, types: TypeScope) -> dict[str, tuple[Target, ...]]:
    """The function each module-level name is written from, where every write to it in the
    file is a call of a named function or class (`APIRouter = get_api_router_class(APIRoute)`,
    `settings = Settings()`), by name: the callee's target, as the file binds it. What the
    call returns is read by `project.ProjectHeaders.class_object` and `variable_class`, which
    may read another file's header (rulings R17, R23). A name some statement binds in a way not read as a write (`rebound_names`), that
    the file also binds as a function, a class or an import, or that a write gives any other
    value, has none: the resolver follows its writes."""
    rebound = rebound_names(tree, types.index, types.here)
    through = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and calls_through(node, types.lookup)
    }
    written: dict[str, list[Target | None]] = {}
    for node in module_level(tree.body, types.index, types.here):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        called = _called_function(value, types, through)
        for target in targets:
            for name in names(target):
                written.setdefault(name, []).append(
                    called if isinstance(target, ast.Name) else None
                )
    found: dict[str, tuple[Target, ...]] = {}
    for name, writes in written.items():
        binding = types.names.get(name)
        if (
            name in rebound
            or binding is None
            or any(target.kind != "variable" for target in binding.targets)
            or any(write is None for write in writes)
        ):
            continue
        found[name] = tuple(dict.fromkeys(write for write in writes if write is not None))
    return found


def _called_function(value: ast.expr, types: TypeScope, through: set[str]) -> Target | None:
    """The one function or class a call written `f(...)` names, as the file binds `f`, a
    `def` of `through` (decorated by a call-through wrapper) included; None for any other
    value."""
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and isinstance(value.func.value, ast.Name)
    ):
        # `routers.DefaultRouter()`: a member of a module the file binds by that name.
        held = types.names.get(value.func.value.id)
        if held is None or len(held.targets) != 1 or held.targets[0].member is not None:
            return None
        return Target(held.targets[0].module, value.func.attr)
    if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name):
        return None
    binding = types.names.get(value.func.id)
    if binding is None or len(binding.targets) != 1:
        return None
    (target,) = binding.targets
    if (
        target.kind not in (None, "function", "class")
        and not (target.kind == "variable" and target.member in through)
        or target.member is None
        or "." in target.member
    ):
        return None
    return target


def class_bodies(
    body: list[ast.stmt], here: str, types: TypeScope, *, is_package: bool, index: ModuleIndex
) -> Iterator[tuple[str | None, str, list[ast.stmt], TypeScope]]:
    """The module body, then each class body of the file, nested ones too: its class path (None
    for the module), its type symbol, its live statements with no class among them, and the names
    it reads. In a library file, a statement of the live arm of a version test is read as one of
    the body it is in, and the other arm is not read (`version_tests.live_statements`)."""
    pending: list[tuple[str | None, list[ast.stmt], TypeScope]] = [(None, body, types)]
    while pending:
        path, statements, scope = pending.pop(0)
        kept: list[ast.stmt] = []
        for node in live_statements(statements, index, here):
            if not isinstance(node, ast.ClassDef):
                kept.append(node)
                continue
            inner = f"{path}.{node.name}" if path else node.name
            generic = scope.with_type_parameters(node.type_params)
            class_names = bind_names(
                node.body, here, is_package=is_package, index=index, owner=inner
            )
            nested = replace(
                generic, class_names=class_names, self_type=type_symbol(Target(here, inner))
            )
            pending.append((inner, node.body, nested))
        yield path, type_symbol(Target(here, path)), kept, scope


def declared_types(
    body: list[ast.stmt], here: str, types: TypeScope, *, is_package: bool, index: ModuleIndex
) -> tuple[dict[str, TypeRef], dict[str, TypeRef]]:
    """The return type each module-level function and each method of a class of this
    file declares, read where its annotation is read (`FunctionDeclarations.function`), by
    bare descriptor: what a call of it declares it gives (`own_return_type`). A name defined
    twice keeps one only where every definition declares the same; a decorated one has none.
    Beside them, the type each class body declares for an attribute (`client:
    HttpClient`, PEP 526), by field symbol, read the same way."""
    found: dict[str, TypeRef | None] = {}
    fields: dict[str, TypeRef | None] = {}
    for path, owner, statements, scope in class_bodies(
        body, here, types, is_package=is_package, index=index
    ):
        for node in statements:
            if (
                path is not None
                and isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
            ):
                field = f"{owner}{node.target.id}."
                typed = own_return_type(node.annotation, attribute_scope(node.annotation, scope))
                fields[field] = None if field in fields and fields[field] != typed else typed
                continue
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            receiver = _receiver_name(node, scope) if path is not None else None
            for statement in ast.walk(node) if receiver is not None else ():
                # `self.client: HttpClient = ...` in a method declares the attribute as a
                # class-body `client: HttpClient` does (PEP 526), under the same rule.
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Attribute)
                    and isinstance(statement.target.value, ast.Name)
                    and statement.target.value.id == receiver
                ):
                    field = f"{owner}{statement.target.attr}."
                    typed = own_return_type(
                        statement.annotation, scope.with_type_parameters(node.type_params)
                    )
                    fields[field] = None if field in fields and fields[field] != typed else typed
            # A decorated name holds what its decorators made (`f = dec(f)`), whose call
            # the function's own declaration does not describe.
            # A module-level call-through wrapper gives what the `def` declares (OI-444).
            decorated = holds_decorated_value(node, scope.lookup, index) and not (
                path is None and calls_through(node, scope.lookup)
            )
            name = node.name
            if path is not None and name == "__init__":
                name = INIT
            elif path is not None and is_setter(node):
                name = name + SETTER_SUFFIX
            descriptor = method_descriptor(owner, name, PY_SIGNATURE)
            written = (
                None
                if node.returns is None or decorated
                else own_return_type(
                    node.returns,
                    replace(
                        scope, self_type=SELF if scope.self_type else None
                    ).with_type_parameters(node.type_params),
                )
            )
            if descriptor in found and found[descriptor] != written:
                written = None
            found[descriptor] = written
    return (
        {key: value for key, value in found.items() if value is not None},
        {key: value for key, value in fields.items() if value is not None},
    )


def declared_parameters(
    body: list[ast.stmt], types: TypeScope, *, is_package: bool
) -> dict[str, list[list[Parameter]]]:
    """The parameters of each module-level function and each method of a class of this file, by
    bare descriptor, the receiver left out: one list for each statement that defines it. One
    whose decorator gives another value than the function has none."""
    found: dict[str, list[list[Parameter]]] = {}
    for path, owner, statements, scope in class_bodies(
        body, types.here, types, is_package=is_package, index=types.index
    ):
        for node in statements:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or is_setter(node):
                continue
            if holds_decorated_value(node, scope.lookup, types.index) and not (
                path is None and calls_through(node, scope.lookup)
            ):
                continue
            static = any(
                target == Target(BUILTINS, "staticmethod")
                for decorator in node.decorator_list
                for target in scope.lookup(decorator)
            )
            name = INIT if path is not None and node.name == "__init__" else node.name
            written = signature(
                node,
                scope.with_type_parameters(node.type_params),
                skip_first=path is not None and not static,
            )
            found.setdefault(method_descriptor(owner, name, PY_SIGNATURE), []).append(
                written.parameters
            )
    return found


def _receiver_name(node: ast.FunctionDef | ast.AsyncFunctionDef, scope: TypeScope) -> str | None:
    """The name a method's instance receiver takes: its first parameter, None for a
    `staticmethod` or a `classmethod` (whose first parameter is the class)."""
    written = [*node.args.posonlyargs, *node.args.args]
    bound = {
        target
        for decorator in node.decorator_list
        for target in scope.lookup(decorator)
        if target in (Target(BUILTINS, "staticmethod"), Target(BUILTINS, "classmethod"))
    }
    return written[0].arg if written and not bound else None


def is_setter(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`@x.setter` on `def x`: the setter of the property `x`, a member of its own."""
    return any(
        isinstance(decorator, ast.Attribute)
        and decorator.attr == "setter"
        and isinstance(decorator.value, ast.Name)
        and decorator.value.id == node.name
        for decorator in node.decorator_list
    )
