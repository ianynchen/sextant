"""The `shapes` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# Pre-declared for the same reason as `endpoints` above: a scanner too weak
# to populate shapes must still answer the "shapes"/"shape_fields" query
# with an empty result, not an error, and degrade visibly through
# skipped_catalogs instead. Tasks 9-11 replace these whole via CREATE OR
# REPLACE TABLE once shape derivation runs.
TABLE = Table(
    name="shapes",
    columns=(
        Column("shape_id", "TEXT", PLAIN),
        Column("content_hash", "TEXT", PLAIN),
        Column("open", "BOOLEAN", PLAIN),
        # Where the class file declaring this shape was read from (D00 §2's `origin_tier`),
        # F4 §5.2 (W25). `module_output` for the module's own types; `dependency` for a type
        # reached across the module edge — a reactor sibling or an opted-in library.
        #
        # Carried because crossing that edge is what makes most shapes describable at all,
        # and a reader deciding how much to trust a contract has to be able to see that its
        # fields came from a neighbour's compiled output rather than from the module in
        # front of them. NULL where the shape was never expanded, which is the same row
        # `open` is already true on.
        Column("origin_tier", "TEXT", PLAIN),
    ),
    order=("shape_id",),
    form=STORED,
    derivations={
        "shapes": Statement("derive_shapes.sql"),
        # Clears both shape tables for one resolve, for the reason
        # endpoints_reset clears its own: derive_shapes.sql and
        # derive_shape_fields.sql are insert-if-absent, because two catalogs may both
        # reach the same type and it is one shape rather than two. That discipline
        # makes the whole-table rebuild a once-per-resolve act, not a per-catalog one
        # — and without it a reused workspace keeps a previous resolve's shapes,
        # which is a field list nothing in the current run produced.
        #
        # Fields first, then the shape rows: `shapes` is the key both halves test for
        # "already settled" (see derive_shape_fields.sql), so emptying it first would
        # leave a window in which the fields are orphaned rather than gone. The
        # tables themselves are never dropped — schema.sql pre-declares them so the
        # "shapes"/"shape_fields" queries still answer when capability gating skips
        # every catalog and no derivation runs at all.
        "shapes_reset": Reset("shape_fields", "shapes"),
    },
)
