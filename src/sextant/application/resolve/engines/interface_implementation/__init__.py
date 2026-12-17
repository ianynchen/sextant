"""`interface_implementation` engine (D02 §2): a registration call binds a receiver, an
implementer of a declared interface, to a channel."""

from sextant.application.resolve.engines.interface_implementation.engine import (
    ENGINE,
    accepts_registration,
)

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "accepts_registration"]
