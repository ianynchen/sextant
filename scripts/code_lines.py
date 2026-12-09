"""Code lines per file and per function: the measure the structure tests ratchet.

A code line holds code. Blank lines, comments and docstrings do not count. A Java file counts
in the same way: `//`, `/* */` and Javadoc do not count, and a string literal is code. The
Python rules are those `.superpowers/refactor-maps/loc.py` measured the refactor with.

    python scripts/code_lines.py [--functions] [--over N] <dir>...

prints each `.py` and `.java` file (with `--functions`, each function, method and Java
constructor as `path::qualname`) with more than N code lines (default 500), largest first.
"""

import argparse
import ast
import io
import re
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


def _java_scan(source: str) -> tuple[set[int], str]:
    """The numbers of the lines holding a character outside a comment, and the source with each
    comment blanked and each string's text masked (`"xx"`), newlines kept, for reading its
    structure."""
    found: set[int] = set()
    masked: list[str] = []
    line, i, end = 1, 0, len(source)
    while i < end:
        char = source[i]
        if char == "\n":
            line += 1
            i += 1
            masked.append(char)
        elif source.startswith("//", i) or source.startswith("/*", i):
            close = source.find("\n" if source[i + 1] == "/" else "*/", i + 2)
            close = end if close < 0 else close + (0 if source[i + 1] == "/" else 2)
            line += source.count("\n", i, close)
            masked.append("".join(one if one == "\n" else " " for one in source[i:close]))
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
            masked.append("".join(one if one in "\n\"'" else "x" for one in source[i:j]))
            i = j
        else:
            if not char.isspace():
                found.add(line)
            i += 1
            masked.append(char)
    return found, "".join(masked)


def code_lines(path: Path) -> int:
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".java":
        return len(_java_scan(source)[0])
    return len(_python_lines(source, ast.parse(source)))


_JAVA_TYPE = re.compile(r"\b(class|interface|enum|record)\s+(\w+)")
_JAVA_METHOD = re.compile(r"(\w+)\s*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(?:throws\s+[\w.,\s<>?]+)?$")


def _java_function_lines(source: str) -> dict[str, int]:
    """Each Java method's and constructor's code lines (a record's compact constructor, `Foo {`,
    too), from the line of its name to its closing brace, keyed `Outer.Inner.method`. A lambda
    or an anonymous class counts in the method that holds it. Overloads keep the largest."""
    lines, masked = _java_scan(source)
    found: dict[str, int] = {}
    # Each open brace: ("type", name, kind), ("method", key, first line), or ("block",).
    stack: list[tuple] = []
    header_start = 0
    for i, char in enumerate(masked):
        if char in ";}":
            if char == "}" and stack:
                opened = stack.pop()
                if opened[0] == "method":
                    last = masked.count("\n", 0, i) + 1
                    count = sum(1 for n in lines if opened[2] <= n <= last)
                    found[opened[1]] = max(count, found.get(opened[1], 0))
            header_start = i + 1
        elif char == "{":
            header = masked[header_start:i]
            in_type = not stack or stack[-1][0] == "type"
            typed = _JAVA_TYPE.search(header)
            method = _JAVA_METHOD.search(header.strip()) if in_type else None
            if stack and in_type and stack[-1][2] == "record" and typed is None:
                # A compact constructor: the record's own name and a body, no parameter list.
                method = re.search(rf"\b({stack[-1][1]})$", header.strip()) or method
            if in_type and typed is not None:
                stack.append(("type", typed.group(2), typed.group(1)))
            elif method is not None and not re.search(r"\bnew\s|=", header):
                names = [one[1] for one in stack if one[0] == "type"]
                at = header_start + len(header) - len(header.lstrip()) + method.start(1)
                first = masked.count("\n", 0, at) + 1
                stack.append(("method", ".".join([*names, method.group(1)]), first))
            else:
                stack.append(("block",))
            header_start = i + 1
    return found


def function_code_lines(path: Path) -> dict[str, int]:
    """Each function's code lines, from its `def` line (Java: the line of its name) to its
    last, keyed by qualified name (`Class.method`, `outer.inner`). A nested function counts in
    its outer too. Two definitions of one name (a property's getter and setter, a Java
    overload) keep the larger."""
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".java":
        return _java_function_lines(source)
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
                rows += [(n, f"{path}::{q}") for q, n in function_code_lines(path).items()]
            else:
                rows.append((code_lines(path), str(path)))
    for count, name in sorted(rows, key=lambda row: (-row[0], row[1])):
        if count > args.over:
            print(f"{count:6d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
