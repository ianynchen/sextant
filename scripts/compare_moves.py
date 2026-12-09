"""Is a split a pure move? Each definition of the old files, found again at HEAD and compared.

    python scripts/compare_moves.py BASE HEAD [--files old.py ...]

For every function and method in the old files at BASE (default: the `.py` files BASE and
HEAD differ in that exist at BASE), it finds the definition at HEAD by qualified name, under
any module of the old file's package tree, and compares the two ASTs. A class is looked for
by name only; its methods are compared one by one.

The ASTs are compared after these rewrites, which a split makes and which change nothing:

- docstrings are dropped, and the leading `_` of every name;
- a function's first parameter is read as `self`, so a method that became a function taking
  the former `self` state first (`def m(walk): walk.k()`) compares with the method;
- `self.<held>` is read as `self`, for each attribute `<held>` the HEAD body reaches through
  `self`, so a method moved to a class that holds the old object (`self.<held>.<m>(`)
  compares with the method (`self.<m>(`).

Where the exact qualified name is at HEAD and differs, or is absent, every definition of the
same name in the tree is tried, so a body moved behind a forwarder is still found.

It prints the compared, identical, differing, missing and new counts, then the differing
and missing names. Exit 1 if any definition is missing.
"""

import argparse
import ast
import copy
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass
class Result:
    compared: int = 0
    identical: list[str] = field(default_factory=list)
    differing: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


def _definitions(tree: ast.AST) -> dict[str, list[ast.AST]]:
    """Every class and function, by qualified name (`Class.method`, `outer.inner`)."""
    found: dict[str, list[ast.AST]] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, *_FUNCTIONS)):
                name = f"{prefix}{child.name}"
                found.setdefault(name, []).append(child)
                visit(child, f"{name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def _bare(qualname: str) -> str:
    return ".".join(part.lstrip("_") for part in qualname.split("."))


class _Normal(ast.NodeTransformer):
    """The rewrites a move makes: docstrings, leading `_`, the first parameter as `self`,
    and `self.<held>` as `self`."""

    def __init__(self, first: str | None, held: str | None) -> None:
        self.first = first
        self.held = held

    def _body(self, node: ast.AST) -> None:
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]

    def generic_visit(self, node: ast.AST) -> ast.AST:
        if isinstance(node, (ast.ClassDef, *_FUNCTIONS)):
            self._body(node)
            node.name = node.name.lstrip("_")
        if isinstance(node, ast.arg):
            node.arg = "self" if node.arg == self.first else node.arg.lstrip("_")
        elif isinstance(node, ast.keyword) and node.arg:
            node.arg = node.arg.lstrip("_")
        elif isinstance(node, ast.alias):
            node.name = node.name.lstrip("_")
            node.asname = node.asname and node.asname.lstrip("_")
        return super().generic_visit(node)

    def visit_Name(self, node: ast.Name) -> ast.AST:
        node.id = "self" if node.id == self.first else node.id.lstrip("_")
        return node

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        if (
            node.attr == self.held
            and isinstance(node.value, ast.Name)
            and node.value.id in ("self", self.first)
        ):
            return ast.Name(id="self", ctx=node.ctx)
        self.generic_visit(node)
        node.attr = node.attr.lstrip("_")
        return node


def _first(node: ast.AST) -> str | None:
    if not isinstance(node, _FUNCTIONS):
        return None
    positional = [*node.args.posonlyargs, *node.args.args]
    return positional[0].arg if positional else None


def _held(node: ast.AST, first: str | None) -> set[str]:
    """Each attribute the body reads on its first parameter: `self.<held>`."""
    return {
        one.attr
        for one in ast.walk(node)
        if isinstance(one, ast.Attribute)
        and isinstance(one.value, ast.Name)
        and one.value.id in ("self", first)
    }


def _normal(node: ast.AST, held: str | None = None) -> str:
    node = copy.deepcopy(node)
    first = _first(node)
    if first is not None:
        [*node.args.posonlyargs, *node.args.args][0].annotation = None
    return ast.dump(_Normal(first, held).visit(node))


def _same(old: ast.AST, new: ast.AST) -> bool:
    if isinstance(old, ast.ClassDef) or isinstance(new, ast.ClassDef):
        return isinstance(old, ast.ClassDef) and isinstance(new, ast.ClassDef)
    want = _normal(old)
    return any(_normal(new, held) == want for held in (None, *sorted(_held(new, _first(new)))))


def _trees(repo: Path, rev: str, roots: set[str]) -> dict[str, ast.Module]:
    listed = _git(repo, "ls-tree", "-r", "--name-only", rev, "--", *sorted(roots)).split()
    return {
        path: ast.parse(_git(repo, "show", f"{rev}:{path}"))
        for path in listed
        if path.endswith(".py")
    }


def compare(repo: Path, base: str, head: str, files: list[str] | None = None) -> Result:
    if files is None:
        changed = _git(repo, "diff", "--name-only", "--diff-filter=MD", base, head, "--", "*.py")
        files = changed.split()
    roots = {str(PurePosixPath(path).parent) for path in files}
    old = {path: _definitions(ast.parse(_git(repo, "show", f"{base}:{path}"))) for path in files}
    at_base = {name for tree in _trees(repo, base, roots).values() for name in _definitions(tree)}
    by_name: dict[str, list[tuple[str, ast.AST]]] = {}
    for tree in _trees(repo, head, roots).values():
        for name, nodes in _definitions(tree).items():
            by_name.setdefault(_bare(name), []).extend((name, node) for node in nodes)
    by_last: dict[str, list[tuple[str, ast.AST]]] = {}
    for bare, found in by_name.items():
        by_last.setdefault(bare.rsplit(".", 1)[-1], []).extend(found)

    result = Result()
    chosen: set[int] = set()
    for path in files:
        for name, nodes in old[path].items():
            for node in nodes:
                exact = by_name.get(_bare(name), [])
                alike = by_last.get(_bare(name).rsplit(".", 1)[-1], [])
                match = next((one for one in [*exact, *alike] if _same(node, one[1])), None)
                if match is not None:
                    chosen.add(id(match[1]))
                is_class = isinstance(node, ast.ClassDef)
                result.compared += not is_class
                if match is not None:
                    if not is_class:
                        result.identical.append(name)
                elif not is_class and (exact or alike):
                    result.differing.append(name)
                else:
                    result.missing.append(name)
    at_base_bare = {_bare(name) for name in at_base}
    result.new = sorted(
        name
        for found in by_name.values()
        for name, node in found
        if id(node) not in chosen and _bare(name) not in at_base_bare
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--files", nargs="+")
    args = parser.parse_args(argv)
    result = compare(Path.cwd(), args.base, args.head, args.files)
    print(
        f"compared {result.compared}  identical {len(result.identical)}  "
        f"differing {len(result.differing)}  missing {len(result.missing)}  "
        f"new {len(result.new)}"
    )
    for label, names in (("differing", result.differing), ("missing", result.missing)):
        for name in names:
            print(f"{label}: {name}")
    return 1 if result.missing else 0


if __name__ == "__main__":
    sys.exit(main())
