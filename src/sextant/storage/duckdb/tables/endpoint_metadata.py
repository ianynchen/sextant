"""The `endpoint_metadata` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, OMITTED, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# F5 §6.2 (W29). What an outbound call carries BESIDE its address and payload: an HTTP
# header or query parameter, a Kafka record header or partition key, an AMQP routing key,
# a JMS property, an SQS message attribute, a Pub/Sub attribute. It is what makes an
# outbound row identifiable — two calls to one path with different headers are two calls.
# And, since spec 2026-09-19 §5, what an INBOUND endpoint's framework demands of a
# request beside its address — the same columns, `caller` the handler, `requirement`
# stating what is enforced.
#
# **A side table, not columns on `endpoints`**, for the reason `scheduled_work` is its own
# table: the count is unbounded and per-entry. One row per entry, each carrying its OWN
# resolution and evidence, so a header whose value could not be read is visibly
# unresolved rather than absent — which is the difference between "this call sends no
# Authorization header" and "it sends one we could not read".
#
# In a bundle:
# F5 §6.2 (W29): exported WHOLE and unmasked here, which is the one place that reads
# differently from every other value column in this map. `value` was already redacted
# by the pass that wrote it — nothing in this system reads a metadata value, so there
# is no analysis to break by masking early and no second chance to forget. A mask
# applied here as well would be the redactor run twice over its own output.
#
# Its `path` is NOT that value, though: it is the endpoint's own identity column,
# carried so the row joins its endpoint, and an outbound path may be a whole address
# (`https://svc:s3cret@billing.internal/invoices`). Until 2026-10-23 it shipped verbatim
# beside the masked `endpoints.path` (OI-169), which put the credential in the bundle
# and broke the join a bundle reader makes on `path`. It masks by the address map, as
# `roots.path` does for the same reason.
TABLE = Table(
    name="endpoint_metadata",
    columns=(
        # The `endpoints` row this entry belongs to, for this resolve (follow-the-object,
        # Ruling 7). Bound when the entry is WRITTEN, by joining `endpoints` on the identity
        # columns below as the row was minted — no pass has rewritten them yet — and matched on
        # from then on: a pass that moves the row (the path prefix, a protocol reclassification)
        # moves the entry by this id, not by the address it had. NULL where no row matched when
        # it was written; where several did, one entry per row. It names nothing outside the run,
        # so the export and the read leave it out (`OMITTED`, and `distinct=True` below).
        Column("row_id", "BIGINT", OMITTED),
        # The endpoint this belongs to, by the columns that identify one (D01 §3). Carried
        # beside `row_id` rather than replaced by it: the id lives one resolve and the bundle
        # leaves it out, so these columns are what a reader outside the run joins on — the
        # `open_questions` reasoning. Kept equal to the row's own by the passes that rewrite it.
        Column("protocol", "TEXT", PLAIN),
        Column("direction", "TEXT", PLAIN),
        Column("method", "TEXT", PLAIN),
        Column("path", "TEXT", ADDRESS),
        # The caller, so two callers reaching one address keep their own metadata. Without
        # it the table would state one call's headers about another's — the identity defect
        # W27 removed from `endpoints`, reintroduced one table over.
        Column("caller", "TEXT", PLAIN),
        # Which KIND of thing this is, as the catalog declared it: `header`, `query`, `key`,
        # `routing_key`, `property`, `attribute`. Not a closed set in D00 — the vocabulary is
        # per protocol and the catalog names it, exactly as `semantics` on a wrapper is.
        Column("kind", "TEXT", PLAIN),
        # The entry's own name, verbatim: `Authorization`, `X-Tenant`, a partition key's
        # absent name (NULL — a Kafka key has no name, only a value).
        #
        # **These rows are a SET, and the order two values under one name were written in is
        # not preserved.** `header("Accept", "a", "b")` becomes two rows and the query sorts
        # them, for the determinism every other query here keeps (NFR-1). The loss is real
        # and small: HTTP orders repeated values, and nothing downstream reads one. An
        # `ordinal` column would preserve it and is not here because no consumer asked.
        Column("name", "TEXT", PLAIN),
        # **Redacted at the ORIGIN, never at export** (F5 §6.2). Nothing in this system reads
        # a metadata value — no pass substitutes one into an address the way `resolved_config`
        # is substituted — so the redacted value is the only one ever written down and there
        # is no export query to add and nothing to forget. A compiled-in
        # `Authorization: Bearer …` literal is realistic and the bundle is the trust boundary.
        Column("value", "TEXT", PLAIN),
        # D00 §4's sets. `unresolved` where the entry's presence is known and its value is
        # not — a header built from a variable, a value read from configuration.
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", PLAIN),
        # Spec 2026-09-19 §5a. What the FRAMEWORK enforces about this entry on an inbound row:
        # `required` (it rejects a request without it), `optional` (it serves one without it),
        # `absent` (Spring's `params = "!name"`). NULL on every outbound row — an entry sent
        # has no requirement — and on an inbound row the code states nothing about: a bare
        # read in a handler body says only that the handler READS the value (A3).
        Column("requirement", "TEXT", PLAIN),
    ),
    # DISTINCT because `row_id` is left out: one entry bound to two rows that share an
    # identity (two outbound rows differing only in `peer`) is two rows in the table, one
    # per row it follows, and one entry to a reader who joins on the identity columns.
    order=(
        "protocol",
        "direction",
        "method",
        "path",
        "caller",
        "kind",
        "name",
        "value",
        "resolution",
        "evidence",
        "requirement",
    ),
    form=STORED,
    derivations={
        # Replaced WHOLE per resolve, the `type_hierarchy`/`call_edges` discipline: this table
        # states what one pass read off one set of call sites, and a row surviving from a
        # previous pass would state it about calls that are no longer there.
        "endpoint_metadata_reset": Reset("endpoint_metadata"),
        "endpoint_metadata_insert": Statement("insert_endpoint_metadata.sql"),
    },
    distinct=True,
)
