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
            "sextant.ingress.extract.python.awaits",
            "sextant.ingress.extract.python.body_imports",
            "sextant.ingress.extract.python.body_reader",
            "sextant.ingress.extract.python.branches",
            "sextant.ingress.extract.python.call_sites",
            "sextant.ingress.extract.python.callees",
            "sextant.ingress.extract.python.containers",
            "sextant.ingress.extract.python.declarations",
            "sextant.ingress.extract.python.expressions",
            "sextant.ingress.extract.python.function_bodies",
            "sextant.ingress.extract.python.function_declarations",
            "sextant.ingress.extract.python.guards",
            "sextant.ingress.extract.python.module_types",
            "sextant.ingress.extract.python.names",
            "sextant.ingress.extract.python.protocols",
            "sextant.ingress.extract.python.statements",
            "sextant.ingress.extract.python.stores",
            "sextant.ingress.extract.python.written_returns",
        }
    ),
    # The value walk (part 5).
    frozenset(
        {
            "sextant.application.resolve.values.parameter_markers",
            "sextant.application.resolve.values.bindings",
            "sextant.application.resolve.values.core",
            "sextant.application.resolve.values.decided",
            "sextant.application.resolve.values.elements",
            "sextant.application.resolve.values.identity",
            "sextant.application.resolve.values.merges",
            "sextant.application.resolve.values.objects",
            "sextant.application.resolve.values.parameters",
            "sextant.application.resolve.values.producers",
            "sextant.application.resolve.values.readers",
            "sextant.application.resolve.values.recipes",
            "sextant.application.resolve.values.returns",
            "sextant.application.resolve.values.stated",
            "sextant.application.resolve.values.windows",
            "sextant.application.resolve.values.writes",
        }
    ),
    # Part 1.
    frozenset(
        {
            "sextant.application.resolve.shapes.contracts",
            "sextant.application.resolve.shapes.parse_binding",
            "sextant.application.resolve.shapes.payload_rooting",
        }
    ),
    # Part 1.
    frozenset(
        {
            "sextant.ingress.extract.python.generic_classes",
            "sextant.ingress.extract.python.imports",
            "sextant.ingress.extract.python.typing_rules",
        }
    ),
    # Part 1.
    frozenset(
        {
            "sextant.agents",
            "sextant.agents.tradewind",
        }
    ),
]


def test_the_import_circles_are_the_listed_ones():
    assert {tuple(sorted(one)) for one in import_graph.circles(REPO / "src")} == {
        tuple(sorted(one)) for one in CIRCLES
    }
