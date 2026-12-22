"""The `scheduled_call` style: one call carries the schedule and the handler (design
2026-12-21 §5e, D9), writing `scheduled_work`."""

from sextant.application.resolve.engines.scheduled_call.engine import ENGINE

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE"]
