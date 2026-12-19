"""No import circle: modules that reach one another through their imports are one module in
several files, since none can be read, tested or changed without the rest (SEXTANT-603).

Every import counts, one under `TYPE_CHECKING` and one inside a function too. A ratchet:
today's circles are in `CIRCLES`. A new one fails, and one that got smaller or opened must be
written so here. The end is an empty list.
"""

import importlib.util
import sys

from ratchet import REPO

_spec = importlib.util.spec_from_file_location("import_graph", REPO / "scripts" / "import_graph.py")
assert _spec is not None and _spec.loader is not None
import_graph = importlib.util.module_from_spec(_spec)
sys.modules["import_graph"] = import_graph
_spec.loader.exec_module(import_graph)

# Each circle, with the part of docs/superpowers/specs/2026-12-16-coupling-design.md that opens it.
CIRCLES: list[frozenset[str]] = [
    # The Python body reader (part 6 of the design opens it).
    frozenset(
        {
            f"sextant.ingress.extract.python.{name}"
            for name in (
                "body_reader",
                "declarations",
                "expressions",
                "function_bodies",
                "function_declarations",
                "statements",
            )
        }
    ),
]


def test_the_import_circles_are_the_listed_ones():
    assert {tuple(sorted(one)) for one in import_graph.circles(REPO / "src")} == {
        tuple(sorted(one)) for one in CIRCLES
    }
