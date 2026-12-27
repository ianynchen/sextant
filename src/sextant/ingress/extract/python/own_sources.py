"""A module file of the project with its own type file (`store.pyi` beside `store.py`), read as a
library's is (`type_overlay.py`): the source says what exists and what runs, the type file adds
the types."""

import ast
import hashlib
from pathlib import Path
from typing import Any

from sextant.ingress.extract.python.type_overlay import with_types

_PLACE = ("lineno", "col_offset", "end_lineno", "end_col_offset")


def type_file(path: Path) -> bytes | None:
    """The type file beside the source `path`; None where there is none."""
    try:
        return path.with_suffix(".pyi").read_bytes()
    except OSError:
        return None


def content_hash(content: bytes, types: bytes | None) -> str:
    """The hash of all that is read for one module file."""
    digest = hashlib.sha256(content)
    if types is not None:
        digest.update(b"\0" + types)
    return "sha256:" + digest.hexdigest()


def own_tree(content: bytes, types: bytes | None, filename: str, package: str) -> ast.Module:
    """The tree of a module file in `package`, with what its type file states. A type file that
    is no Python states nothing."""
    tree = ast.parse(content, filename=filename)
    if types is None:
        return tree
    try:
        stated = ast.parse(types)
    except (SyntaxError, ValueError):
        return tree
    for node in ast.walk(stated):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            # A type file runs nothing: a body it writes checks its own types.
            node.body = [ast.Expr(ast.Constant(...))]
    for node in ast.walk(stated):
        _put(node, dict.fromkeys(_PLACE, 0))
    merged = with_types(
        tree,
        stated,
        source_package=package,
        types_package=package,
        # The project's class is all here, so a member only the type file has does not exist.
        inherited=lambda path, name: True,
    )
    _place(merged, dict(zip(_PLACE, (1, 0, 1, 0), strict=True)))
    return merged


def _place(node: ast.AST, at: dict[str, Any]) -> None:
    """Gives each node of the type file, which has no place in the source, the place of the
    definition it is the type of, else `at`, the place of the statement around it."""
    # The `body` of a lambda or of `a if b else c` is one expression.
    body = getattr(node, "body", None)
    written = {
        one.name: one
        for one in (body if isinstance(body, list) else ())
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and one.lineno
    }
    for child in ast.iter_child_nodes(node):
        if getattr(child, "lineno", None) == 0:
            source = written.get(getattr(child, "name", ""))
            _put(child, at if source is None else _of(source))
        _place(child, _of(child) if hasattr(child, "lineno") else at)


def _of(node: ast.AST) -> dict[str, Any]:
    return {name: getattr(node, name) for name in _PLACE}


def _put(node: ast.AST, place: dict[str, Any]) -> None:
    if "lineno" in node._attributes:
        for name, value in place.items():
            setattr(node, name, value)
