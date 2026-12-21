"""The `interface_beans` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Rows, Table

# Every INTERFACE the framework registers as a bean and implements at run time (CP-46; the
# bean model's `interface_registrations`), conditional or not, one row per type it is
# assignable to — itself and every supertype `type_hierarchy` reaches, bare. Written by the
# conditions pass beside `bean_conditions` and replaced whole with it; read by
# `candidate_presence`, where a call naming one of those types is answered by the
# framework's implementation too.
TABLE = Table(
    name="interface_beans",
    columns=(
        Column("bean", "TEXT", PLAIN),
        Column("type", "TEXT", PLAIN),
    ),
    # Every interface the framework registers and implements at run time, with each type it
    # is assignable to (CP-46) — what `candidate_presence` matches a call site's named type on.
    order=("bean", "type"),
    form=STORED,
    derivations={
        # The conditions pass's interface beans (`resolve/passes/bean_conditions.py`, CP-46): each
        # interface the framework implements, once per type it is assignable to — a SET, as
        # `bean_conditions`.
        "interface_beans_insert": Rows(distinct=True),
    },
)
