"""Which arm of a `sys.version_info` test a library read runs (ruling R22): the walk over
a file's statements that skips the arm the read does not run, and the decision of one test.
"""

import ast
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol

# What a statement can be inside: another statement's block, a handler's or a `case`'s.
_BLOCKS = (ast.stmt, ast.excepthandler, ast.match_case)


class VersionedIndex(Protocol):
    """What a statement walk reads of an index (`imports.ModuleIndex`)."""

    @property
    def versions(self) -> Callable[[str], "VersionTests | None"] | None: ...


@dataclass(frozen=True)
class VersionTests:
    """What one library module's `if` on the Python version is decided against (ruling
    R22): the Python it is read for, the names the module's imports bind to the module
    `sys` (`import sys`, `import sys as _sys`), and those they bind to `sys.version_info`
    (`from sys import version_info`). `release` is that Python's whole `sys.version_info`
    (`(3, 12, 4, "final", 0)`) where the environment states it; None where only the minor
    version is known."""

    python: tuple[int, int]
    modules: frozenset[str]
    values: frozenset[str]
    release: tuple[int | str, ...] | None = None


def version_tests(
    tree: ast.Module, python: tuple[int, int], release: tuple[int | str, ...] | None = None
) -> VersionTests:
    """The module's names for `sys` and `sys.version_info`, by its imports, wherever they
    are written. A name some import binds to anything else as well is neither: what it is
    when the test runs depends on which import ran."""
    modules: set[str] = set()
    values: set[str] = set()
    other: set[str] = set()
    for node in every_statement(tree.body):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sys":
                    modules.add(alias.asname or "sys")
                else:
                    other.add(alias.asname or alias.name.partition(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                if node.module == "sys" and node.level == 0 and alias.name == "version_info":
                    values.add(bound)
                else:
                    other.add(bound)
    return VersionTests(python, frozenset(modules - other), frozenset(values - other), release)


def every_statement(
    body: list[ast.stmt], index: "VersionedIndex | None" = None, here: str = ""
) -> Iterator[ast.AST]:
    """Every statement of `body` at every depth, as `ast.walk` meets them, with the handlers
    and `case`s that hold some; with `index`, not those of an arm of a version test the read
    does not run (`live_arm`). No expression holds a statement, so the walk never goes into
    one (plan 2 task 9b: walking every node was most of what `version_tests`,
    `module_names.rebound_names` and `scope_nodes.rebound_nonlocal` cost)."""
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        yield node
        live = (
            live_arm(node, index, here) if index is not None and isinstance(node, ast.If) else None
        )
        if live is not None:
            pending.extend(live)
        else:
            pending.extend(
                child for child in ast.iter_child_nodes(node) if isinstance(child, _BLOCKS)
            )


def live_arm(node: ast.If, index: VersionedIndex, here: str) -> list[ast.stmt] | None:
    """The one arm of `node` that runs, where `node` tests the Python version and `index`
    reads the library module `here` for a known Python (`ModuleIndex.versions`); None where
    both arms are read."""
    tests = index.versions(here) if index.versions is not None else None
    decided = None if tests is None else version_test(node.test, tests)
    if decided is None:
        return None
    return node.body if decided else node.orelse


def live_statements(body: list[ast.stmt], index: VersionedIndex, here: str) -> list[ast.stmt]:
    """`body` with each `if` on the Python version that `live_arm` decides replaced by the
    statements of its live arm, at every depth; every other statement as it is."""
    found: list[ast.stmt] = []
    for node in body:
        live = live_arm(node, index, here) if isinstance(node, ast.If) else None
        if live is None:
            found.append(node)
        else:
            found.extend(live_statements(live, index, here))
    return found


def version_test(test: ast.expr, tests: VersionTests) -> bool | None:
    """`sys.version_info >= (3, 11)` and its other comparisons, `sys` and `version_info`
    being whatever names the module's imports bind them to; None for any other test.

    Read as CPython reads it: the whole `sys.version_info` against the written tuple, so
    on 3.12.4 `> (3, 12)` holds (a longer tuple with an equal start is the greater) and
    `>= (3, 12, 1)` holds. Where only the minor version is known, the test is decided only
    where every release of that minor version gives one answer, its first (`3.12.0`
    alpha) and any later; else None, so both arms are read, never a guessed one."""
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and _names_version_info(test.left, tests)
        and isinstance(test.comparators[0], ast.Tuple)
    ):
        return None
    try:
        written = tuple(ast.literal_eval(part) for part in test.comparators[0].elts)
    except (ValueError, TypeError):
        return None
    if not all(isinstance(part, int | str) and not isinstance(part, bool) for part in written):
        return None
    if tests.release is not None:
        return _compared(test.ops[0], tests.release, written)
    first = _compared(test.ops[0], (*tests.python, 0, "alpha", 0), written)
    last = _compared(test.ops[0], (*tests.python, _LAST_MICRO), written)
    return first if first == last else None


# Above every micro version a release has: the last release of a minor version.
_LAST_MICRO = 1 << 30


def _compared(
    operator: ast.cmpop, running: tuple[int | str, ...], written: tuple[object, ...]
) -> bool | None:
    try:
        if isinstance(operator, ast.GtE):
            return running >= written
        if isinstance(operator, ast.Gt):
            return running > written
        if isinstance(operator, ast.Lt):
            return running < written
        if isinstance(operator, ast.LtE):
            return running <= written
    except TypeError:
        # A number written where the release has its level (`(3, 12, 0, 0)`): Python
        # itself raises.
        return None
    return None


def _names_version_info(node: ast.expr, tests: VersionTests) -> bool:
    if isinstance(node, ast.Name):
        return node.id in tests.values
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "version_info"
        and isinstance(node.value, ast.Name)
        and node.value.id in tests.modules
    )
