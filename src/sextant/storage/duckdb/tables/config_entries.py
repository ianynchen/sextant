"""The `config_entries` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import CONFIG_VALUE, PLAIN, keyed
from sextant.storage.duckdb.tables.table import Column, FactView, Table

SELECT = """
-- `seq` is declaration order within the entry's file: a config_entry fact
-- carries no explicit sequence field of its own (D00 §5c) because a fact
-- file is written in declaration order (D00 §7) and `rowid` already
-- reconstructs it losslessly — the same precedent `symbols.seq` states
-- above, reused rather than re-derived.
SELECT document_id,
       payload ->> 'key_raw'              AS key_raw,
       payload ->> 'key_path'             AS key_path,
       payload ->> 'value'                AS value,
       (payload ->> 'doc_index')::INTEGER AS doc_index,
       rowid                              AS seq
FROM raw_facts WHERE kind = 'config_entry'
"""

# In a bundle:
# The raw half of `resolved_config` — a configuration value as the file
# declared it, before the resolver joined profiles and placeholders. It is
# therefore exactly as disclosing as the resolved column beside it, and
# exporting it in the clear beside a masked `resolved_config` would mask
# nothing at all.
TABLE = Table(
    name="config_entries",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("key_raw", "VARCHAR", PLAIN),
        Column("key_path", "VARCHAR", PLAIN),
        Column("value", "VARCHAR", keyed(CONFIG_VALUE, "key_path")),
        Column("doc_index", "INTEGER", PLAIN),
        Column("seq", "BIGINT", PLAIN),
    ),
    # `resolve/rules/config.py`'s own input: every config_entry, in declaration
    # order within its document (`config_entries.seq`, D00 §5c) and its
    # document ahead of that (`document_id`) so a multi-document file's own
    # documents are read together, `doc_index` breaking the tie between them
    # — the same NFR-1 ordering role `call_sites`'s `caller, ordinal` plays.
    order=("document_id", "doc_index", "seq"),
    form=FactView(SELECT),
    derivations={},
)
