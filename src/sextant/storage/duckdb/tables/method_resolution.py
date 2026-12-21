"""The `method_resolution` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# JVMS 5.4.3.3's two halves, computed in ONE pass and never cached (F3 §4.2).
#
# **Why two tables, `type_hierarchy` and this one.** Storing RESOLUTIONS rather than only
# ancestors is required, not a convenience: a reader holding a flat ancestor list cannot tell which
# ancestor answered, and the answer depends on a search order the list does not carry.
# `type_hierarchy` says what the shape is; `method_resolution` says what the shape
# ANSWERED, per method actually called.
#
# **5.4.3.4's maximal-specificity rule is NOT implemented**, and saying so is the point
# of a stated reason. Where two unrelated interfaces both declare a signature the walk
# takes the first in the class file's own `interfaces` order; the JVM's answer is that
# two maximally-specific non-abstract candidates are an `IncompatibleClassChangeError`,
# i.e. there is no single body to name. No corpus measured so far contains the shape.
# An earlier draft of this comment cited 5.4.3.4 as a REASON for the two tables, which
# claimed an implementation that does not exist.
#
# Both are replaced whole per resolve, like `call_edges` and `return_flows`, from the
# same pass that writes those — the one place "which method can this site run" is
# answered.
#
# One row per (class, name, descriptor) a CALL SITE actually names — not per method
# declared, which would be the whole hierarchy's cross product for no reader's benefit.
TABLE = Table(
    name="method_resolution",
    columns=(
        # The owner named at the call site, bare.
        Column("class", "TEXT", PLAIN),
        # The method's own name and its erased JVM descriptor, verbatim from the site, so a
        # row can be joined back to the call that asked for it without recomposing anything.
        Column("name", "TEXT", PLAIN),
        Column("descriptor", "TEXT", PLAIN),
        # The type whose class file declares the body, bare — the answer 5.4.3.3 returns.
        # NULL when there is none in this workspace, and `reason` then says which kind of
        # none it is. A row NEVER carries both a NULL here and a reason claiming success.
        Column("declaring_class", "TEXT", PLAIN),
        # NULL when a body was found (`declaring_class` then says where; equal to `class`
        # means declared here). Otherwise one word of the general list (`values._REASONS`):
        # `external` when the type that would hold the declaration is not in the scanned
        # code, `not_readable` when every type reached was read and none declares it.
        Column("reason", "TEXT", PLAIN),
        # A sentence for a person that names the type. No code reads it.
        Column("detail", "TEXT", PLAIN),
    ),
    order=("class", "name", "descriptor"),
    form=STORED,
    derivations={
        # Replaced WHOLE per resolve, the `call_edges` discipline: this table states what one
        # pass resolved, and a row surviving from a previous pass would state it about facts
        # that are no longer there.
        "method_resolution_reset": Reset("method_resolution"),
        # F3 §4.2. One row per (class, name, descriptor) an EFFECTIVE CALL SITE names — not per
        # method declared, which would be the hierarchy's cross product for no reader's benefit,
        # and not per triple the bytecode wrote: a `$default` bridge is re-targeted to the
        # sibling it stands for before the writer asks (spec 2026-09-22 §1a).
        # `reason` and `detail` are NULL for a found body; otherwise one general reason and a
        # sentence for a person (spec 2026-11-05 §3b).
        "method_resolution_insert": Rows(),
    },
)
