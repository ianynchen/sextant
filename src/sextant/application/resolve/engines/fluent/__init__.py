"""fluent engine for endpoint derivation (D02 §2's `fluent` style).

No single call carries the declaration here — the request is assembled
across several calls on a builder, so the derivation is a walk over one
caller's own `call_sites` (`shapes/chains.py`, which documents the walk:
roots, steps, terminals, the backward prefix). This engine turns each
executable chain's end the walk yields into its endpoint row — one endpoint
per path that ever reached a terminal; a chain that never reaches a terminal
derives nothing (D02 §4's "the true answer").

Shares `argument_descriptor` (`shapes/payload_rooting.py`), `url_of`
(`shapes/call_urls.py`) and `supertype_reference_by_type` (`shapes/call_facts.py`)
verbatim with `single_call` — the same D00 §5 argument grammar,
resolved here off a captured step argument rather than a `methods` row's
positional slot.
"""

from sextant.application.resolve.engines.fluent.engine import ENGINE, run
from sextant.application.resolve.engines.fluent.parts import PUBLISHED_PARTS, UNPUBLISHED_PARTS

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "PUBLISHED_PARTS", "UNPUBLISHED_PARTS", "run"]
