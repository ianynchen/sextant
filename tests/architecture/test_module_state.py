"""No mutable state at module level (GUIDELINES §8): a value a function keeps in its module
outlives the run that made it and is shared with every other run in the process, so each needs
a rule for when it is dropped that the reader of the function cannot see.

A break is a name bound at module level to a container or to a call, which a function of the
same file changes. `functools.cache` and `lru_cache` are no break: they keep the answer of a
pure function, which no run can change.

Not seen: a change through another name (`kept = _KEPT; kept[k] = v`), and a value kept in an
attribute of an object the module holds.

A ratchet: today's are in `STATE`, all caches of one run. Part 2 of
docs/superpowers/specs/2026-12-16-coupling-design.md gives them to the run, and the list is
empty then.
"""

import ast

from ratchet import REPO

STATE: set[str] = {
    "sextant.application.resolve.base.effective_calls._BOUND",
    "sextant.application.resolve.shapes.call_facts._BOUND_INDEX",
    "sextant.application.resolve.shapes.client_base._BUILT",
    "sextant.application.resolve.shapes.client_options._READERS",
    "sextant.application.resolve.values.index_build._INDEX_BY_WORKSPACE",
}

_CHANGES = frozenset(
    [
        "add",
        "append",
        "clear",
        "discard",
        "extend",
        "insert",
        "pop",
        "popitem",
        "remove",
        "setdefault",
        "update",
    ]
)
_HELD = (ast.Call, ast.Dict, ast.DictComp, ast.List, ast.ListComp, ast.Set, ast.SetComp)


def _state(tree: ast.Module) -> set[str]:
    """The module-level names the file's functions change."""
    held = {
        target.id
        for node in tree.body
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, _HELD)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }
    changed = set()
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Global):
                changed.update(node.names)
            elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
                changed.add(ast.unparse(node.value))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _CHANGES
            ):
                changed.add(ast.unparse(node.func.value))
    written = {
        name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names
    }
    return (held & changed) | written


def test_no_new_state_at_module_level():
    src = REPO / "src"
    found = {
        f"{'.'.join(path.relative_to(src).with_suffix('').parts)}.{name}"
        for path in (src / "sextant").rglob("*.py")
        for name in _state(ast.parse(path.read_text(encoding="utf-8")))
    }

    assert found == STATE


def test_each_way_to_change_module_state_is_found():
    for change in ("_KEPT[1] = 2", "del _KEPT[1]", "_KEPT.clear()", "_KEPT.setdefault(1, 2)"):
        assert _state(ast.parse(f"_KEPT = {{}}\ndef f():\n    {change}\n")) == {"_KEPT"}, change
    assert _state(ast.parse("_LAST = None\ndef f():\n    global _LAST\n    _LAST = 1\n")) == {
        "_LAST"
    }


def test_a_table_that_is_only_read_is_no_state():
    assert (
        _state(ast.parse("_TABLE = {1: 2}\ndef f():\n    return _TABLE[1], _TABLE.get(1)\n"))
        == set()
    )
    assert _state(ast.parse("_TABLE = dict()\n_TABLE[1] = 2\n")) == set()
