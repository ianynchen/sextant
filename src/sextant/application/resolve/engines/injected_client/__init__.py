"""`injected_client` engine (D02 §2): an outbound service a module is handed a client stub of
by its framework."""

from sextant.application.resolve.engines.injected_client.engine import ENGINE, gaps, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "gaps", "run"]
