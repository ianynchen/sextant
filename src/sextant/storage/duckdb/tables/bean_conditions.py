"""The `bean_conditions` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import EVIDENCE, GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# A bean that exists in some environments only (spec 2026-10-22-conditional-beans §2, §2a;
# the general rule spec 2026-10-21-conditional-controllers was a case of): the CONDITION
# Spring evaluates when it registers a bean, stated as a fact about the BEAN — structured
# for a machine, one row per (bean, registration route, condition, environment the module
# resolves) — and never deciding whether any row derived from it exists. `bean` is the
# class whose code runs, spelled as `symbols.symbol` spells a type (the spelling
# `symbols.enclosing` uses, which is how every derived row finds it); `bean_kind` is `class`
# (a condition on a scanned class), `factory` (on the `@Bean` method that constructs and
# returns it), `configuration` (on that method's configuration class) or `proxy` (on an
# INTERFACE the framework registers and implements at run time, CP-46 — the bean is the
# interface); `via` is that method, NULL for `class` and `proxy` — except on an inherited
# body's rows, copies of each heir's that keep its `bean_kind` with `via` the heir's own or the
# heir class (D01; `inherited` marks only a body no bean runs). `kind`, `expression` and
# `holds` are the conditions pass's encoding (CP-42, CP-43, CP-44): `profile`, `property`,
# `presence` (a bean-presence condition judged from the module's own beans, `resolution =
# partial` with the reason in `evidence`, spec §2c) or `other`, the expression JSON typed per
# kind, and the framework's own verdict for that environment or `unresolved`. A route with
# NO condition — an unconditional scan or factory of a class that also has a conditional
# route, or a plain `new` of it outside any factory (`bean_kind = constructed`) — is one row
# per environment with `kind` NULL: `true`, or `unresolved` for a plain `new`. Written only
# for a class with at least one conditional route. Replaced whole per resolve, as
# `endpoint_metadata` is.
TABLE = Table(
    name="bean_conditions",
    columns=(
        Column("bean", "TEXT", PLAIN),
        Column("bean_kind", "TEXT", PLAIN),
        Column("via", "TEXT", PLAIN),
        Column("kind", "TEXT", PLAIN),
        Column("expression", "TEXT", GRAMMAR),
        Column("environment", "TEXT", PLAIN),
        Column("holds", "TEXT", PLAIN),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", EVIDENCE),
    ),
    # Spec 2026-10-22-conditional-beans §2: the conditions every bean carries, keyed by the
    # bean. Ordered on the whole row — one bean may be reached by several routes, each a
    # (bean_kind, via), and several conditions per route.
    order=(
        "bean",
        "bean_kind",
        "via",
        "kind",
        "expression",
        "environment",
        "holds",
        "resolution",
        "evidence",
    ),
    form=STORED,
    derivations={
        # Replaced WHOLE per resolve, the `endpoint_metadata` discipline: a condition row surviving
        # from a previous pass would state it about a bean that may no longer carry it.
        # The interface beans are the same pass's, replaced with it.
        "bean_conditions_reset": Reset("bean_conditions", "interface_beans"),
        # The conditions pass's rows (`resolve/passes/bean_conditions.py`), deduplicated on the
        # whole row:
        # the table is a SET (D01 §3), and the one pass that writes it runs after the reset.
        "bean_conditions_insert": Rows(distinct=True),
    },
)
