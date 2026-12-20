"""The `resolved_config` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import CONFIG_VALUE, PLAIN, keyed
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# Pre-declared for the same reason as `endpoints`/`shapes` above: M04 pass 2
# (`resolve/rules/config.py`) must answer the "resolved_config" query with an
# empty result, not an error, when no catalog declares a config_model or no
# config file was read (2F design §2). `resolve_config` replaces it whole
# via resolved_config_reset.sql + insert_resolved_config.sql once per
# resolve — unconditionally, so an empty resolve still leaves an empty
# table rather than a stale previous run's rows.
#
# In a bundle:
# The live exposure 2K closes: this table's `value` column exported
# verbatim. Joined on (key, value) rather than key alone because one key
# resolves to different values in different environments, and the mask a
# key pattern produces is the same either way only by coincidence — a
# value pattern's is not.
TABLE = Table(
    name="resolved_config",
    columns=(
        Column("key", "TEXT", PLAIN),
        Column("value", "TEXT", keyed(CONFIG_VALUE, "key")),
        # The file that won precedence for this key in this profile's layering
        # (D02 §2i's config_model) — NULL only when the key was never declared
        # for this environment at all, so no file ever won it (D01).
        Column("source", "TEXT", PLAIN),
        Column("environment", "TEXT", PLAIN),
        # NULL where the value is read whole. One word of the general reason list
        # (`values._REASONS`): `external` for a key the deployment sets or a remote import,
        # `cycle` for a placeholder chain that loops. Beside a `value` on a `partial` row: the
        # reason of the part that was not read.
        Column("unresolved_reason", "TEXT", PLAIN),
        # Text for a person that names the key and the place (`orders.url is not set`).
        # The environment is a column of the row. NULL exactly when `unresolved_reason` is. No code
        # branches on it.
        Column("unresolved_detail", "TEXT", PLAIN),
        # `resolved`: `value` is what the repository states. `partial`: `value` holds a named
        # hole (`<not read>/login/`, `${KEY:-<default>}`) for a part that was not read, and the
        # reason says why (ruled 2026-11-27, as an endpoint row with a hole in its path).
        # `unresolved`: no `value`. Set by the insert from the two columns above.
        Column("resolution", "TEXT", PLAIN),
    ),
    # `resolved_config`'s own export/read shape (D01): ordered by
    # `environment, key` so "unresolved for prod, resolved for dev" reads as
    # two adjacent rows rather than an arbitrary interleaving (NFR-1).
    order=("environment", "key"),
    form=STORED,
    derivations={
        # Clears resolved_config for one resolve. Mirrors endpoints_reset /
        # shapes_reset: the table itself is never dropped (schema.sql
        # pre-declares it), and this runs exactly once per resolve, unconditionally
        # before resolve_config's per-model inserts (`resolve/rules/config.py`) — so a
        # resolve with no declared config_model, or no config facts at all, still
        # leaves an empty table rather than a stale previous run's rows (2F design
        # §2).
        "resolved_config_reset": Reset("resolved_config", "config_existence"),
        "resolved_config_insert": Statement("insert_resolved_config.sql"),
    },
)
