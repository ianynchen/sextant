"""The `channel_bindings` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import TEMPORARY, Column, Reset, Rows, Table

# A temp table a derivation stages (spec 2026-09-21 §3b): the channel edge, written by every
# engine that learns one end of a named channel and joined once per resolve by
# `resolve/passes/channel_bindings.py`. Temp because it is working state of one resolve: every
# edge that reaches a wire is in `endpoints` by the end of the resolve, and every one that does
# not is a `channel_destination` question.
#
# `channel` is the in-process channel's name; `role` is one of `fed_by` (an adapter or
# flow that feeds the channel — `symbol` the constructing method, `protocol` and
# `destination` the wire behind it), `read_by` (a handler whose annotation names the
# channel — `symbol` the handler, `protocol`/`destination` NULL: a reader knows nothing
# about the wire) and `sends_to` (a handler's OUTPUT channel — a link a flow captures
# after its handler; written by fluent, read by nothing yet, and the slot for a gateway
# or a direct send); `direction` is the direction the edge means for the endpoint row it
# may become; `resolution` is role-dependent (D01 §3): the channel NAME's on `read_by` —
# a name spelled as a configuration placeholder is resolved before it is written, and
# one configuration never answered stays as written, `unresolved`, and can join nothing —
# and the WIRE's on `fed_by`, the edge standing in for the row the chain would have
# written. `resolve/passes/channel_bindings.py` joins `fed_by` to
# `read_by` on `channel` once per resolve and mints one `endpoints` row per pair (and
# one with `handler` NULL for a feeder nobody reads); `config_join.gaps` files a
# `channel_destination` question only for a channel no `fed_by` row names.
TABLE = Table(
    name="channel_bindings",
    columns=(
        Column("channel", "TEXT", OMITTED),
        Column("role", "TEXT", OMITTED),
        Column("symbol", "TEXT", OMITTED),
        Column("protocol", "TEXT", OMITTED),
        Column("direction", "TEXT", OMITTED),
        Column("destination", "TEXT", OMITTED),
        Column("catalog_id", "TEXT", OMITTED),
        Column("resolution", "TEXT", OMITTED),
    ),
    # Spec 2026-09-21 §3b. The channel edge — `fed_by`/`read_by`/`sends_to` rows several
    # engines write — read once per resolve by the join pass and once by `config_join.gaps`.
    # Ordered on the whole row for the reason the two above are: one channel may be read
    # by several handlers and fed by several adapters, so nothing shorter is total.
    order=(
        "channel",
        "role",
        "symbol",
        "protocol",
        "direction",
        "destination",
        "catalog_id",
        "resolution",
    ),
    form=TEMPORARY,
    derivations={
        # Spec 2026-09-21 §3b. The same pair, for the same reason: the reset runs once per
        # resolve before `derive_endpoints` beside `route_requirements_reset`, the insert once
        # per engine run that learned an end of a channel.
        #
        # Spec 2026-09-21 §3b: the channel EDGE as data — who feeds a named in-process channel
        # (`fed_by`: an adapter or flow that captured the channel and the destination behind
        # it), who reads it (`read_by`: a handler whose annotation names it), and the slot for
        # later writers (`sends_to`). Written by more than one engine, joined once per resolve
        # by `resolve/passes/channel_bindings.py` into endpoint rows, and read by
        # `config_join.gaps`,
        # which asks only about a channel nothing fed.
        #
        # A TEMP table rather than a table of the schema (`tables/`) declares, for
        # `route_requirements`'
        # reason: it lives for the one resolve that reads it, is replaced by the next, and never
        # reaches the workspace file or an export bundle (each of its
        # columns is `OMITTED`). Replaced WHOLE, once per resolve, before `derive_endpoints`, beside
        # `endpoints_reset` — several catalogs write it, so a reset owned by one engine would
        # erase whichever ran first.
        "channel_bindings_reset": Reset("channel_bindings"),
        # Spec 2026-09-21 §3b. One row per channel edge an engine read: `role` says which end
        # (`fed_by`, `read_by`, `sends_to`), `symbol` the method at that end, `direction` the
        # direction the edge means for the row it may become, and `protocol`/`destination`
        # what the feeding end knows about the wire behind the channel (NULL on a reader —
        # a reader knows the channel's name and nothing about the wire). `resolution` is
        # ROLE-DEPENDENT: on `read_by` it is the channel NAME's — a name spelled as a
        # placeholder that configuration never answered stays as written, `unresolved`, and
        # joins nothing; on `fed_by` it is the WIRE's — the edge stands in for the row the
        # chain would have written, so an unread destination is an `unresolved` edge that
        # mints an `unresolved` row (D01 §3). Appended per engine run; the reset is the
        # pipeline's.
        "channel_bindings_insert": Rows(),
    },
)
