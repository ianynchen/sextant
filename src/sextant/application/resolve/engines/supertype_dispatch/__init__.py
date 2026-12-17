"""`supertype_dispatch` engine (D02 §2): the operations a class serves by overriding the
members a supertype dispatches to."""

from sextant.application.resolve.engines.supertype_dispatch.engine import ENGINE, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "run"]
