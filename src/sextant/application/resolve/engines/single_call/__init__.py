"""single_call engine for endpoint derivation (D02 §2's `single_call` style).

One call carries the whole outbound declaration — a `RestTemplate.postForObject`,
a `.exchange` — so this pass reads `call_sites` directly rather than joining
annotation facts: it matches each site against the catalog's declared
`methods` by name, resolves the verb (a literal or an `enum` argument's own
symbol), splits the url argument into peer and path (CP-2) — or, for a
`channel_arg` destination, keeps it whole and peerless — and resolves the
request/response descriptors from the call's own arguments through
`shapes.payload_rooting.argument_descriptor` (D02 §2h). Framework knowledge — the
owner type, which argument is which, the PTR/call-wrapper rules — arrives as
catalog data; this module never names a framework.
"""

from sextant.application.resolve.engines.single_call.engine import ENGINE, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "run"]
