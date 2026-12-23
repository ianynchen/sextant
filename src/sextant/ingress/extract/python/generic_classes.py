"""Reads a class statement: its type parameters, its bases and its members.

A generic class's type parameters (`class C[T]`, `Generic[T]`, else the type variables of
its written bases in order) take the type arguments of a type written for it
(`class_hierarchy.py`).
"""

import ast

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.ingress.extract.python.class_hierarchy import ClassShape, is_variable
from sextant.ingress.extract.python.imports import is_typing
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    type_parameter_name,
    type_ref,
)

# The forms whose type arguments are a class's own type parameters, and nothing else.
_PARAMETER_FORMS = ("Generic", "Protocol")


# The decorator names of a property (by the name written, as
# `library_attributes._written_attribute`).
PROPERTIES = frozenset({"property", "cached_property"})


def is_property(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a `def` is decorated as a property, by the name the decorator writes."""
    return any(
        (d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", None)) in PROPERTIES
        for d in node.decorator_list
    )


def class_shape(node: ast.ClassDef, scope: TypeScope, body: list[ast.stmt]) -> ClassShape:
    """A class's shape, by the typing specification: the PEP 695 parameters; else those
    `Generic[...]` or `Protocol[...]` lists; else every type variable of its written bases,
    in the order they appear. `Generic` and `Protocol` add no methods and are not bases
    here; a base this file does not name leaves the bases unread."""
    generic = scope.with_type_parameters(node.type_params)
    listed: list[str] | None = (
        [type_parameter_name(p) for p in node.type_params] if node.type_params else None
    )
    bases: list[TypeRef] | None = []
    for base in node.bases:
        head = base.value if isinstance(base, ast.Subscript) else base
        targets = generic.lookup(head) if isinstance(head, ast.Name | ast.Attribute) else ()
        if len(targets) == 1 and any(is_typing(targets[0], f) for f in _PARAMETER_FORMS):
            if listed is None and isinstance(base, ast.Subscript):
                written = base.slice.elts if isinstance(base.slice, ast.Tuple) else [base.slice]
                found = [type_ref(part, generic) for part in written]
                listed = [t.symbol for t in found if t is not None and is_variable(t)]
            continue
        named = type_ref(base, generic)
        if named is None or not names_a_type(named.symbol) or bases is None:
            bases = None
            continue
        bases.append(named)
    if listed is None:
        listed = list(dict.fromkeys(_variables(bases or [])))
    methods = frozenset(
        n.name for n in body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    )
    properties = frozenset(
        n.name
        for n in body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and is_property(n)
    )
    held = None if bases is None else tuple(bases)
    metaclass = next(
        (
            written.symbol
            for keyword in node.keywords
            if keyword.arg == "metaclass"
            for written in [type_ref(keyword.value, generic)]
            if written is not None and names_a_type(written.symbol)
        ),
        None,
    )
    defaults = tuple(_default(name, generic) for name in listed)
    return ClassShape(
        tuple(listed), held, class_members(body), methods, metaclass, properties, defaults
    )


def _default(parameter: str, scope: TypeScope) -> TypeRef | None:
    """The written default of the type variable `parameter` (PEP 696)."""
    targets = scope.lookup(ast.Name(id=parameter))
    written = targets[0].alias_of if len(targets) == 1 else None
    return None if written is None else type_ref(written, scope)


def class_members(body: list[ast.stmt]) -> frozenset[str]:
    """The names a class body defines: its methods and its assigned attributes."""
    names: set[str] = set()
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return frozenset(names)


def _variables(types: list[TypeRef]) -> list[str]:
    found: list[str] = []
    for written in types:
        if is_variable(written):
            found.append(written.symbol)
        found += _variables(list(written.arguments))
    return found
