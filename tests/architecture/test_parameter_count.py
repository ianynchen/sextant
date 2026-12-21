"""A function takes at most 8 parameters, `self` and `cls` not counted (SEXTANT-603). One that
takes more takes parts of one thing: the thing is a record with a name.

A ratchet, as the sizes are: a listed function may shrink, never grow, and leaves the list at
8. The design (docs/superpowers/specs/2026-12-16-coupling-design.md, "The 28 wide functions")
names the part that narrows each. The end is an empty list.
"""

import importlib.util
import sys

from ratchet import REPO, ratchet

_spec = importlib.util.spec_from_file_location("import_graph", REPO / "scripts" / "import_graph.py")
assert _spec is not None and _spec.loader is not None
import_graph = importlib.util.module_from_spec(_spec)
sys.modules["import_graph"] = import_graph
_spec.loader.exec_module(import_graph)

LIMIT = 8

WIDE: dict[str, int] = {}


def test_no_function_takes_more_parameters_than_listed():
    assert ratchet(import_graph.wide_functions(REPO / "src", LIMIT), WIDE, LIMIT) == []
