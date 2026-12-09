"""Code lines per file and per function: the measure the structure tests ratchet.

A code line holds code. Blank lines, comments and docstrings do not count. A Java file counts
in the same way: `//`, `/* */` and Javadoc do not count, and a string literal is code. The
Python rules are those `.superpowers/refactor-maps/loc.py` measured the refactor with.

    python scripts/code_lines.py [--functions] [--over N] <dir>...

prints each `.py` and `.java` file (with `--functions`, each Python function as
`path::qualname`) with more than N code lines (default 500), largest first.
"""

import argparse
import ast
import io
import tokenize
from pathlib import Path

_NOT_CODE = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }
)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _docstring_lines(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, *_FUNCTIONS)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.update(range(body[0].lineno, body[0].end_lineno + 1))
    return found


def _python_lines(source: str, tree: ast.AST) -> set[int]:
    """The numbers of the lines holding a token that is no comment and no docstring."""
    skip = _docstring_lines(tree)
    found: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type in _NOT_CODE:
            continue
        found.update(n for n in range(token.start[0], token.end[0] + 1) if n not in skip)
    return found


def _java_lines(source: str) -> set[int]:
    """The numbers of the lines holding a character outside a comment."""
    found: set[int] = set()
    line, i, end = 1, 0, len(source)
    while i < end:
        char = source[i]
        if char == "\n":
            line += 1
            i += 1
        elif source.startswith("//", i):
            i = source.find("\n", i)
            i = end if i < 0 else i
        elif source.startswith("/*", i):
            close = source.find("*/", i + 2)
            close = end if close < 0 else close + 2
            line += source.count("\n", i, close)
            i = close
        elif char in "\"'":
            # A string, a text block or a char literal: code on every line it spans.
            quote = '"""' if source.startswith('"""', i) else char
            j = i + len(quote)
            while j < end and not source.startswith(quote, j):
                j += 2 if source[j] == "\\" else 1
            j = min(j + len(quote), end)
            found.update(range(line, line + source.count("\n", i, j) + 1))
            line += source.count("\n", i, j)
            i = j
        else:
            if not char.isspace():
                found.add(line)
            i += 1
    return found


def code_lines(path: Path) -> int:
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".java":
        return len(_java_lines(source))
    return len(_python_lines(source, ast.parse(source)))


def function_code_lines(path: Path) -> dict[str, int]:
    """Each Python function's code lines, from its `def` line to its last, keyed by qualified
    name (`Class.method`, `outer.inner`). A nested function counts in its outer too. Two
    definitions of one name (a property's getter and setter) keep the larger."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = _python_lines(source, tree)
    found: dict[str, int] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, *_FUNCTIONS)):
                name = f"{prefix}{child.name}"
                if isinstance(child, _FUNCTIONS):
                    count = sum(1 for n in lines if child.lineno <= n <= child.end_lineno)
                    found[name] = max(count, found.get(name, 0))
                visit(child, f"{name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--functions", action="store_true")
    parser.add_argument("--over", type=int, default=500)
    parser.add_argument("dirs", nargs="+", type=Path)
    args = parser.parse_args(argv)
    rows: list[tuple[int, str]] = []
    for root in args.dirs:
        for path in sorted({*root.rglob("*.py"), *root.rglob("*.java")}):
            if args.functions:
                if path.suffix == ".py":
                    rows += [(n, f"{path}::{q}") for q, n in function_code_lines(path).items()]
            else:
                rows.append((code_lines(path), str(path)))
    for count, name in sorted(rows, key=lambda row: (-row[0], row[1])):
        if count > args.over:
            print(f"{count:6d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
