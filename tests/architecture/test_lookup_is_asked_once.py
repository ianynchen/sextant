"""The module fact's lookup rule is compared in one place, `base/call_rules.py` (`lookup_of`
reads it off the workspace's rows, `rules_of` turns it into questions). Every other place asks `CallRules` the one
question it needs, so a new language is one constant there and no search through the
resolver."""

import ast
from pathlib import Path

RESOLVE = Path(__file__).parents[2] / "src" / "sextant" / "application" / "resolve"
RULES = {"c3", "jvm"}


def _names_a_rule(node: ast.AST) -> bool:
    if isinstance(node, ast.Set):
        return any(_names_a_rule(one) for one in node.elts)
    return isinstance(node, ast.Constant) and node.value in RULES


def _comparisons(path: Path) -> set[str]:
    """`file:function` of each comparison with a rule's name."""
    found: set[str] = set()
    for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(function, ast.FunctionDef):
            for node in ast.walk(function):
                if isinstance(node, ast.Compare) and any(
                    _names_a_rule(one) for one in [node.left, *node.comparators]
                ):
                    found.add(f"{path.relative_to(RESOLVE)}:{function.name}")
    return found


def test_lookup_is_asked_once() -> None:
    comparing = {
        place
        for path in RESOLVE.rglob("*.py")
        if path.name != "call_rules.py"
        for place in _comparisons(path)
    }
    assert not comparing, sorted(comparing)


def test_a_new_language_is_one_constant():
    """A third `CallRules` with `arguments_by_name` alone binds a keyword argument by name, and
    each other question answers as the JVM's does."""
    import sys
    from dataclasses import fields, replace

    sys.path.insert(0, str(Path(__file__).parents[1] / "application"))
    from indexes import index_of

    from sextant.application.resolve.base.call_rules import JVM, CallRules

    named = CallRules(
        **{**{one.name: False for one in fields(CallRules)}, "arguments_by_name": True}
    )
    site = {"name": "f", "arguments": [{"keyword": "b"}, {"keyword": None}]}
    index = index_of(
        sites={("a", 0): site}, call_parameters={"f": [("a", "positional"), ("b", "positional")]}
    )
    code = replace(index.code, rules=named)

    assert code.argument_slots("a", 0, "f") == (1, 0)
    assert index.code.argument_slots("a", 0, "f") == (0, 1)
    assert {
        one.name for one in fields(CallRules) if getattr(named, one.name) != getattr(JVM, one.name)
    } == {"arguments_by_name"}
