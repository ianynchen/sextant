"""`config_join` engine for endpoint derivation (D02 §2's `config_join`
style, reading §2d's two vocabularies).

The eighth style, and the first whose evidence is not a call site or an
annotation at all: **the code carries a name, and configuration says what
the name means** (D02 §2d). A declared bean's own name plus a
catalog-declared key template is an address; a module-level serializer class
under another declared key is a media type. Both halves read exactly one
input — the `resolved_config` table M04's pass 2 wrote (`resolve/rules/config.py`)
— which is why this style is the first to name a PIPELINE-declared
capability in `requires` (D02 §1).

**The name has two sources** (D02 §2d, 2O design §5a). `bean_name` is the
original: a declared method's own name. `annotation_value` is the second: the
value of a named ARGUMENT on a named annotation — a channel name written on
the method the framework wires to that channel. The DESTINATION side is
identical for both and is still `resolved_config` alone; what differs is only
where the name being asked about comes from, and a name whose destination
configuration never answers is handled differently by each (`derive_channels`
states why).

Three jobs, two of them here:

* `address_from_config` derives endpoint rows — one per selected binding —
  through the standard `call_endpoints` insert-if-absent every other style
  uses. `indexed` (spec 2026-09-21 §7b) is the address block's third form and
  the first whose NAME is in configuration too: items under a list prefix,
  each with fields, one of them a list of predicates read through a
  catalog-named grammar — a route declared wholly in configuration.
* `media_from_config` STAMPS `consumes`/`produces` onto rows other engines
  already minted, which is why this style runs LAST in the engine loop
  (`resolve/passes/endpoints.py`, the `protocol_hint` ordering precedent, D02 §3):
  a stamp cannot enrich a row that does not exist yet.
* The third — peer resolution — is a read (`resolve/passes/resolved_peers.py`), never
  a write: endpoint rows keep their expressions, `resolved_config` keeps the
  values, and nothing here rewrites a row per environment.

`gaps` is not a fourth job and derives nothing: it is the `channel_destination`
hand-off an `annotation_value` catalog files for a name configuration never
answered, and it rides the `service_identity` seam rather than `run` because
the ledger is reset AFTER the engine loop (`resolve/passes/pipeline.py`).

The channel edge is data since spec 2026-09-21 §3b: `run` also writes one
`read_by` row per indexed channel to `channel_bindings` (`derive_channels`),
so an engine that learns what FEEDS a channel can be joined to the handler
reading it (`resolve/passes/channel_bindings.py`), and `gaps` asks only about a
channel no `fed_by` row names.

Framework knowledge — which key template names a destination, which
functional interface means which binding suffix and direction, which
serializer class means which MIME type, which binder name means which
protocol — is catalog data. No framework name appears in this module.
"""

from sextant.application.resolve.engines.config_join.channels import channel_index
from sextant.application.resolve.engines.config_join.engine import (
    ENGINE,
    derives_rows,
    gaps,
    run,
    writes_only_the_channel_edge,
)

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "channel_index", "derives_rows", "gaps", "run", "writes_only_the_channel_edge"]
