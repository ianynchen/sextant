"""The `call_sites` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
SELECT document_id,
       payload ->> 'caller'                    AS caller,
       payload -> 'target' ->> 'owner'         AS owner,
       payload -> 'target' ->> 'name'          AS name,
       payload -> 'target' ->> 'descriptor'    AS descriptor,
       payload ->> 'invoke_kind'               AS invoke_kind,
       -- Capability 9.17: the lambda body a `dynamic` site dispatches into,
       -- bare-spelled (D00 §5). `->>` on an absent key is SQL NULL, which is
       -- the answer for every site whose target already names its callee —
       -- the extractor writes the key only where there is a body to name.
       payload ->> 'implementation'            AS implementation,
       (payload ->> 'ordinal')::INTEGER        AS ordinal,
       (payload ->> 'receiver')::INTEGER       AS receiver,
       -- Spec §10a: the receiver as the enclosing method's parameter N, where it is one.
       -- `->>` on an absent key is SQL NULL, which is today's meaning for every site
       -- that carries no such parameter.
       (payload ->> 'receiver_parameter')::INTEGER AS receiver_parameter,
       -- D00 §5: the field a `getstatic` receiver, or a `getfield` on `this`, was read
       -- from; NULL elsewhere. `receiver_field_kind` is `instance` for the second.
       payload ->> 'receiver_field'            AS receiver_field,
       payload ->> 'receiver_field_kind'       AS receiver_field_kind,
       (payload ->> 'result')::INTEGER         AS result,
       payload ->  'arguments'                 AS arguments,
       -- Rule 9 (spec 2026-11-02-per-path-truth, D00 §5): the nearest call that ran before
       -- this one on every path, NULL where none did; whether this one runs on every path to
       -- a normal return, NULL only where the position was never computed; the nearest call
       -- that runs after this one on every path to a normal return, NULL where none does; and
       -- whether every path from this one ends at a normal return, NULL only where not computed;
       -- and the loop it is in, named by the loop's lowest call ordinal, NULL where none.
       (payload ->> 'dominator')::INTEGER      AS dominator,
       (payload ->> 'on_every_exit')::BOOLEAN  AS on_every_exit,
       (payload ->> 'post_dominator')::INTEGER AS post_dominator,
       (payload ->> 'reaches_return')::BOOLEAN AS reaches_return,
       (payload ->> 'loop_group')::INTEGER     AS loop_group,
       -- D00 §5 (OI-368): the undecided tests the call runs under within its own body, a
       -- JSON list of `{test, holds, reads}`; NULL where it runs under none and on the JVM.
       payload ->> 'guards'                    AS guards,
       -- D00 §5 (fact schema 26): the texts a read's value is compared with, where that is
       -- its only use; a JSON list, NULL elsewhere and on the JVM.
       payload ->> 'compared_with'             AS compared_with,
       -- Fact schema 28: the one value a read is compared with that is no written text, in
       -- the argument grammar; NULL elsewhere and on the JVM.
       payload ->  'compared_to'               AS compared_to,
       -- Fact schema 29 (U6): the classes an `isinstance` test narrows the receiver to,
       -- where they are several; a JSON list, NULL elsewhere and on the JVM.
       payload ->> 'narrowed'                  AS narrowed,
       -- Fact schema 29 (U7): the classes an exact-type test ruled out of `narrowed`; a JSON
       -- list, NULL elsewhere and on the JVM.
       payload ->> 'narrowed_exact'            AS narrowed_exact,
       -- Fact schema 29 (U8): TRUE where the code reads the call's result through `await`;
       -- NULL elsewhere and on the JVM.
       (payload ->> 'awaited')::BOOLEAN        AS awaited,
       -- Fact schema 32: TRUE where the site is an attribute read, with no parentheses; NULL
       -- on every call and on the JVM.
       (payload ->> 'read')::BOOLEAN           AS read,
       -- Fact schema 32: the several values the call's object is one of, in the argument
       -- grammar; NULL elsewhere and on the JVM.
       payload ->  'receiver_value'            AS receiver_value
FROM raw_facts WHERE kind = 'call_site'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

# In a bundle:
# `arguments` and `args` carry JSON the analysis read out of code, and a
# hardcoded `https://user:pass@host` literal lands in one whole. They pass
# `redact_json` — userinfo stripping over every string leaf — and NOT the
# key-based rule: a call argument is not a configuration key, and the path
# and URL literals in one ARE the wire identities the linking tier matches
# services on (2K Task 1 review, ruled). Joined on the column's own
# canonical JSON text, which is what `Schema.stage` staged.
TABLE = Table(
    name="call_sites",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("caller", "VARCHAR", PLAIN),
        Column("owner", "VARCHAR", PLAIN),
        Column("name", "VARCHAR", PLAIN),
        Column("descriptor", "VARCHAR", PLAIN),
        Column("invoke_kind", "VARCHAR", PLAIN),
        Column("implementation", "VARCHAR", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        Column("receiver", "INTEGER", PLAIN),
        Column("receiver_parameter", "INTEGER", PLAIN),
        Column("receiver_field", "VARCHAR", PLAIN),
        Column("receiver_field_kind", "VARCHAR", PLAIN),
        Column("result", "INTEGER", PLAIN),
        Column("arguments", "JSON", GRAMMAR),
        Column("dominator", "INTEGER", PLAIN),
        Column("on_every_exit", "BOOLEAN", PLAIN),
        Column("post_dominator", "INTEGER", PLAIN),
        Column("reaches_return", "BOOLEAN", PLAIN),
        Column("loop_group", "INTEGER", PLAIN),
        Column("guards", "VARCHAR", GRAMMAR),
        Column("compared_with", "VARCHAR", PLAIN),
        Column("compared_to", "JSON", PLAIN),
        Column("narrowed", "VARCHAR", PLAIN),
        Column("narrowed_exact", "VARCHAR", PLAIN),
        Column("awaited", "BOOLEAN", PLAIN),
        Column("read", "BOOLEAN", PLAIN),
        Column("receiver_value", "JSON", GRAMMAR),
    ),
    # `ordinal` alone would tie across callers; `caller` first is what makes
    # the ordering total, the same reason `shape_fields` orders by
    # `shape_id, ordinal` rather than `ordinal` alone (NFR-1).
    order=("caller", "ordinal"),
    form=FactView(SELECT),
    derivations={},
)
