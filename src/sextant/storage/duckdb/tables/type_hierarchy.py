"""The `type_hierarchy` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# In a bundle:
# F3 §4.2. Both carry only symbols, a closed-set value and an integer — no address,
# config value or bytecode string — so redaction has nothing to reach here, the same
# reason `call_edges` above is exported whole. W34's ratchet requires them: a table
# in the schema and absent from the export is a test failure.
TABLE = Table(
    name="type_hierarchy",
    columns=(
        # The subtype, bare (D00 §5a) — the spelling `call_sites.owner` uses, so a site
        # joins straight to its own ancestry with no rewriting.
        Column("child", "TEXT", PLAIN),
        # One supertype of `child`. A class contributes its superclass and every interface
        # it declares; an interface contributes its extended interfaces.
        Column("ancestor", "TEXT", PLAIN),
        # `extends` or `implements`, as the class file spelled it. Kept because 5.4.3.3
        # searches the superclass chain BEFORE the interfaces, and a reader checking a
        # resolution has to be able to see which arm answered.
        Column("kind", "TEXT", PLAIN),
        # Where this ancestor sits in the search: `0` for the direct superclass, then each
        # declared interface in the order the class file lists them. The JVM resolves in
        # this order and so does `method_resolution`, so the order is DATA rather than an
        # implementation detail of whichever pass happens to walk it.
        Column("position", "INTEGER", PLAIN),
        # Whether this workspace read the ancestor's own class file. **This is the column
        # that separates "external boundary" from "unresolved"** — an unscanned ancestor is
        # why a method can be genuinely unreachable while the subtype is fully known, and
        # without it a reader cannot tell that case from a type we simply have not walked.
        Column("scanned", "BOOLEAN", PLAIN),
    ),
    order=("child", "position", "ancestor"),
    form=STORED,
    derivations={
        # Replaced WHOLE per resolve, the `call_edges` discipline: this table states what one
        # pass resolved, and a row surviving from a previous pass would state it about facts
        # that are no longer there.
        "type_hierarchy_reset": Reset("type_hierarchy"),
        # F3 §4.2. One row per (child, direct ancestor), in JVMS 5.4.3.3's search order —
        # `position` 0 is the superclass, then each declared interface as the class file lists
        # them. `scanned` is what separates "external boundary" from "unresolved".
        "type_hierarchy_insert": Rows(),
    },
)
