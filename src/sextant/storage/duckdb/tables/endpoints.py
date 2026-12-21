"""The `endpoints` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, OMITTED, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# Pre-declared so the "endpoints" query always succeeds, even when every
# catalog is skipped by capability gating and derive_endpoints.sql never
# runs (D02 §2, M04): a weaker scanner must degrade visibly via
# skipped_catalogs, not crash. derive_endpoints.sql still replaces this
# table whole via CREATE OR REPLACE TABLE whenever at least one catalog runs.
#
# `endpoint_candidates`, the working table `derive_endpoints.sql` makes and
# `insert_endpoints.sql` reads, has no module: the statement makes it with
# `CREATE OR REPLACE TEMP TABLE … AS SELECT`, so its columns are that SELECT's. It is
# a temp table a DERIVATION stages (P-4): every annotation-driven
# catalog's candidate endpoint rows, written by `derive_endpoints.sql` once per
# resolve and read by `insert_endpoints.sql` once per catalog. Temp for the
# reason the redaction maps are: it is working state of one resolve, never
# part of the schema and never in a bundle — every row it holds that survives
# its catalog's turn is in `endpoints`, and every row that does not was
# refused by the earlier-catalog-wins rule.
#
# In a bundle:
# `path` and `peer` are the columns that can carry a whole address (D01
# §3, 2I's unsplit-expression ruling), so they carry URL userinfo too.
# Ordered on the table's own columns — `e.path`, not the projected alias —
# so masking a row cannot reorder the file (NFR-1). `row_id` is left out:
# it names a row for one resolve and nothing outside it.
TABLE = Table(
    name="endpoints",
    columns=(
        # This row's identity for one resolve (follow-the-object, Ruling 7): minted
        # by the INSERT that writes the row, one above the highest id already in
        # the table, in a fixed order, so a second resolve of the same facts mints
        # the same ids. Never a DEFAULT or sequence: a migrated workspace gets a
        # column added with its TYPE only, so the id must come from the writer.
        # It names nothing outside the run, so the export leaves it out.
        Column("row_id", "BIGINT", OMITTED),
        Column("protocol", "TEXT", PLAIN),
        Column("direction", "TEXT", PLAIN),
        Column("method", "TEXT", PLAIN),
        Column("path", "TEXT", ADDRESS),
        Column("handler", "TEXT", PLAIN),
        Column("handler_signature", "JSON", PLAIN),
        # The client-side method symbol (D01 §3, amended this phase): an
        # outbound row carries `caller` with `handler` NULL; a `both` row keeps
        # both. `peer` is the declared target hint — a service name or a literal
        # authority — that the system tier later resolves to a participant; NULL
        # where the base address lives in builder code the annotations never see.
        Column("caller", "TEXT", PLAIN),
        Column("peer", "TEXT", ADDRESS),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", PLAIN),
        # The id of the catalog that derived this row (2E-prep design §1a):
        # provenance for rule scoping, never part of wire identity, never
        # compared across services.
        Column("catalog_id", "TEXT", PLAIN),
        Column("request_shape", "TEXT", PLAIN),
        Column("response_shape", "TEXT", PLAIN),
        # JSON arrays of MIME strings, or NULL where no declaration is
        # derivable from any evidence source (2E design §4): carried data,
        # never identity — dedup and merge never compare these two columns.
        Column("consumes", "TEXT", PLAIN),
        Column("produces", "TEXT", PLAIN),
        # What is on this channel's wire, and how much the answer is worth (2G
        # design §4, §5). Both are stamped by one late pass over every row
        # (`resolve/passes/format.py`), never by a derivation: `format` is one of D00's
        # format values or NULL, and `format_resolution` is the same resolution
        # set every other column uses — `resolved` where declared evidence named
        # the wire outright, `narrowed` where only a framework default or the
        # payload's own type suggested it, `unresolved` where nothing did.
        # As the ladder writes them, `format` is NULL exactly when
        # `format_resolution` is `unresolved`, and **nothing breaks that pair
        # today**. One statement used to: `merge_endpoints.sql` kept the
        # surviving row's format while taking the WEAKER of the two halves'
        # markers, so a merged row could read (`protobuf`, `unresolved`) — and
        # that statement is gone with the merge (F5 §6.1, W27), because folding
        # two directions into one row is a claim about the far end of a call.
        # A reader should still treat `format_resolution` as the authority on
        # trust and `format` as an answer worth showing beside it: that is what
        # the two columns mean, whether or not any writer currently separates
        # them.
        Column("format", "TEXT", PLAIN),
        Column("format_resolution", "TEXT", PLAIN),
        # The class that SERVES this row (ruling 8 of the 2026-10-30 object-identity
        # design): the type whose prefix and gate an annotation-derived row was
        # composed with — the handler's own class for an ordinary mapping, and the
        # concrete subclass for a mapping it inherits without overriding, or for an
        # inherited exposed member (`A-M15`), whose handler is declared in a base.
        # The row exists where this class's bean does, so `endpoint_conditions` reads
        # the bean here. NULL from an engine that composes no type with a row, which
        # then falls back to the handler's (or caller's) enclosing class. Last, so a
        # workspace migrated by adding columns has the same column order.
        Column("served_by", "TEXT", PLAIN),
        # Two markers about the row's OWN address, read by the canonicaliser and the linker off
        # the row they already hold (`closed_sets.PATH_KIND_PATTERN`, `ANY_METHOD`). `path_kind`
        # is `pattern` where the path is a regular expression the framework matches rather than
        # a template it serves, NULL otherwise: a pattern is never canonicalised and never
        # linked by path. `method_kind` is `any` where the row serves every HTTP method, NULL
        # otherwise; a NULL `method` WITHOUT it still means "nobody read the verb". Columns, not
        # `endpoint_metadata` entries, because `system_endpoints` is the one list the linker
        # reads and a side table would add a read per row. Last, as `served_by` was.
        Column("path_kind", "TEXT", PLAIN),
        Column("method_kind", "TEXT", PLAIN),
    ),
    # `handler` is part of the ordering, not decoration: two mappings may share
    # a wire identity, and an ordering with ties is an ordering that can change
    # between runs (NFR-1). `caller` closes another tie: an outbound row has
    # no handler at all, so a messaging row whose destination could not be read
    # (`method`/`path`/`handler` all NULL — `sendDefault`, and a reply whose
    # `@SendTo` names nothing) ties with every other such row on the first four
    # columns, leaving their order the insert order rather than an ordering.
    # `row_id` closes the last: one call to one path of two peers is two rows (OI-633).
    order=("protocol", "method", "path", "handler", "caller", "row_id"),
    form=STORED,
    derivations={
        # P-4: `endpoints` derives EVERY annotation-driven catalog's candidate rows
        # in one execution, into the temp table `endpoint_candidates`, which
        # `endpoints_insert` then reads one catalog at a time — the statement's
        # cost is its size at bind time, so it runs once per resolve where it ran
        # once per catalog.
        "endpoints": Statement("derive_endpoints.sql"),
        "endpoints_insert": Statement("insert_endpoints.sql"),
        "endpoint_candidates_address": Statement("address_endpoint_candidates.sql"),
        "call_endpoints": Statement("derive_call_endpoints.sql"),
        # Clears the endpoint table for one resolve. `derive_endpoints.sql` appends,
        # because D02 §5 has two catalogs both matching and both producing endpoints;
        # the whole-table rebuild therefore happens once per resolve, here, rather
        # than once per catalog. The table itself is never dropped: the schema
        # pre-declares it so the "endpoints" query still succeeds when capability
        # gating skips every catalog and no derivation runs at all.
        "endpoints_reset": Reset("endpoints"),
        "endpoint_contracts": Statement("derive_endpoint_contracts.sql"),
        "prefix_endpoint_paths": Statement("prefix_endpoint_paths.sql"),
        "stamp_media": Statement("stamp_media.sql"),
        "stamp_declared_response": Statement("stamp_declared_response.sql"),
        "stamp_declared_request": Statement("stamp_declared_request.sql"),
        "stamp_format": Statement("stamp_format.sql"),
        "bind_request_shape": Statement("bind_request_shape.sql"),
        "reclassify_protocol": Statement("reclassify_protocol.sql"),
        # 2Q `G4`. A reset/insert pair owned by its one writing pass, as above.
        # F4 §5.2 (W24). Runs from inside `derive_endpoints`, immediately before the merge
        # — see the statement's own header for why that ordering is load-bearing.
        "borrowed_endpoints_drop": Statement("drop_borrowed_endpoints.sql"),
        # Spec 2026-10-25 §3c. Runs from `resolve/passes/self_calls.py`, right after
        # `derive_endpoints`,
        # and from `resolve/dispatch_hops.record_key_handlers` (spec 2026-11-04 §3d item 6).
        "self_call_endpoints_drop": Statement("drop_self_call_endpoints.sql"),
    },
)
