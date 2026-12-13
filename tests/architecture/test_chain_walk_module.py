"""The chain walk knows nothing about endpoints (Quartz spec 2026-10-28 §3d).

`shapes/chains.py` and the `shapes/chain_*.py` modules beside it walk a builder chain —
roots, steps, captures, folding, joins, bean hops, lambda bodies, continuations — and yield
each chain's end. What an end BECOMES is its consumer's business: `fluent` turns one into
endpoint rows, and a scheduling engine turns one into `scheduled_work` rows. A walk that
learned an endpoint concept would put both derivations back in one module, which is the
thing the move exists to undo.

So no such module imports anything from `engines/`, and no source names the endpoint
vocabulary. `direction` is not on the list (plan ruling R1): a fluent root may carry its
own `direction:`, and the walk carries the root's declaration with the chain it starts
without reading it.
"""

import ast
from pathlib import Path

import pytest

SHAPES = Path(__file__).parents[2] / "src" / "sextant" / "application" / "resolve" / "shapes"
CHAINS = SHAPES / "chains.py"
CHAIN_MODULES = [CHAINS, *sorted(SHAPES.glob("chain_*.py"))]

ENDPOINT_WORDS = ("call_endpoints", "protocol", "client_base", "channel_bindings")


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("module", CHAIN_MODULES, ids=lambda path: path.name)
def test_chain_walk_names_no_endpoint_concept(module: Path):
    assert module.exists(), f"{module} does not exist"
    engines = sorted(
        name for name in _imported_modules(module) if "sextant.application.resolve.engines" in name
    )
    assert engines == [], f"shapes/{module.name} imports from engines/: {engines}"
    source = module.read_text(encoding="utf-8")
    named = [word for word in ENDPOINT_WORDS if word in source]
    assert named == [], f"shapes/{module.name} names endpoint concepts: {named}"
