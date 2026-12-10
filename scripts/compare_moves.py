"""Is a split a pure move? Each definition of the old files, found again at HEAD and compared.

    python scripts/compare_moves.py BASE HEAD [--files old.py ...]

For every function and method in the old files at BASE (default: the `.py` files BASE and
HEAD differ in that exist at BASE, a file moved into a package included), it finds the
definition at HEAD by qualified name, under any module of the old file's package tree, and
compares the two ASTs. A class is looked for by name only; its methods are compared one by
one.

The ASTs are compared after these rewrites, which a split makes and which change nothing:

- docstrings are dropped, and the leading `_` of every name;
- a function's first parameter is read as `self`, so a method that became a function taking
  the former `self` state first (`def m(walk): walk.k()`) compares with the method;
- `self.<held>` is read as `self`, for each attribute `<held>` the HEAD body reaches through
  `self`, so a method moved to a class that holds the old object (`self.<held>.<m>(`)
  compares with the method (`self.<m>(`).

The same qualified name is tried first, for every definition; then every definition of the
same last name in the tree, so a body moved behind a forwarder is still found. Each HEAD
definition matches at most one old one, and a definition of a file BASE and HEAD hold
unchanged matches itself, so a deleted method beside an identical twin is missing.

It prints the compared, identical, differing, missing and new counts, then the differing
names and the missing names, each under its own heading. Exit 0 means every definition is
identical; exit 1 if any is missing or differs. A difference a commit explains is for its
reviewer to accept, never this tool.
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


def _sources(repo: Path, rev: str, roots: set[str]) -> dict[str, str]:
    listed = _git(repo, "ls-tree", "-r", "--name-only", rev, "--", *sorted(roots)).split()
    return {path: _git(repo, "show", f"{rev}:{path}") for path in listed if path.endswith(".py")}


def compare(repo: Path, base: str, head: str, files: list[str] | None = None) -> Result:
    if files is None:
        # `--no-renames`: a module moved into a package (`a.py` to `a/core.py`) is a deletion
        # of the old file, which is what is compared, not a rename git would leave out.
        changed = _git(
            repo, "diff", "--no-renames", "--name-only", "--diff-filter=MD", base, head, "--"
        )
        files = [path for path in changed.split() if path.endswith(".py")]
    roots = {str(PurePosixPath(path).parent) for path in files}
    at_base, at_head = _sources(repo, base, roots), _sources(repo, head, roots)
    head_nodes: list[tuple[str, ast.AST]] = []
    claimed: set[int] = set()
    # Every definition at BASE in the tree claims its match, so a body is matched once: a
    # definition deleted beside an identical twin is missing, not matched to the twin.
    old: list[tuple[str, str, ast.AST]] = []
    for path, text in at_head.items():
        definitions = _definitions(ast.parse(text))
        if at_base.get(path) == text:
            # Unchanged: each definition is its own match.
            claimed.update(id(node) for nodes in definitions.values() for node in nodes)
        head_nodes += [(name, node) for name, nodes in definitions.items() for node in nodes]
    for path, text in at_base.items():
        if at_head.get(path) != text:
            old += [
                (path, name, node)
                for name, nodes in _definitions(ast.parse(text)).items()
                for node in nodes
            ]
    by_name: dict[str, list[tuple[str, ast.AST]]] = {}
    by_last: dict[str, list[tuple[str, ast.AST]]] = {}
    for name, node in head_nodes:
        by_name.setdefault(_bare(name), []).append((name, node))
        by_last.setdefault(_bare(name).rsplit(".", 1)[-1], []).append((name, node))

    def candidates(name: str, exact: bool) -> list[tuple[str, ast.AST]]:
        if exact:
            return by_name.get(_bare(name), [])
        return by_last.get(_bare(name).rsplit(".", 1)[-1], [])

    matched: set[int] = set()
    # The same qualified name first, for every definition, then the same last name.
    for exact in (True, False):
        for _, name, node in old:
            if id(node) in matched:
                continue
            for _, one in candidates(name, exact):
                if id(one) not in claimed and _same(node, one):
                    claimed.add(id(one))
                    matched.add(id(node))
                    break

    result = Result()
    reported = set(files)
    for path, name, node in old:
        if path not in reported:
            continue
        is_class = isinstance(node, ast.ClassDef)
        result.compared += not is_class
        if id(node) in matched:
            if not is_class:
                result.identical.append(name)
        elif not is_class and any(
            id(one) not in claimed for _, one in [*candidates(name, True), *candidates(name, False)]
        ):
            result.differing.append(name)
        else:
            result.missing.append(name)
    base_names = {
        _bare(name) for text in at_base.values() for name in _definitions(ast.parse(text))
    }
    result.new = sorted(
        name
        for name, node in head_nodes
        if id(node) not in claimed and _bare(name) not in base_names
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
        if names:
            print(f"{label}:")
            for name in names:
                print(f"  {name}")
    return 1 if result.missing or result.differing else 0


if __name__ == "__main__":
    sys.exit(main())
