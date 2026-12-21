"""The `endpoint_conditions` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN, carried
from sextant.storage.duckdb.tables.table import Column, Table, View

# The conditions an endpoint row carries, read through the bean its code lives in (spec
# 2026-10-22-conditional-beans, decision 3): a VIEW, so no row copies them, and kept under
# PR #61's name and columns — `caller`, `via`, `bean_kind` and `bean` appended, in that order — so
# the documents, the system tier (which federates it by name) and the bundle read what they
# read before, now for rows of every direction. A row's code is its handler, or its caller
# where it has no handler (an outbound call); its bean is `symbol_beans`' answer for that
# symbol. `via` tells two routes of one bean apart: two mutually exclusive factories are two routes,
# each holding somewhere, and whether the row EXISTS in an environment is `bean_presence`'s answer
# (OR across routes), never "every row here holds". Condition-less route rows (`kind` NULL) are no
# condition and are left out.
# Last in this file because a view binds at creation, and `symbols` is defined above.
#
# **The bean is the code's own where the code is a bean, and otherwise the class SERVING
# the row** (ruling 8 of the 2026-10-30 object-identity design, fix round 1) — not
# `symbol_beans`' owner class. Spring reads a bean's conditions off the class it registers,
# and `@Conditional` is not `@Inherited`: a mapping `OrderController` inherits runs
# `CrudController`'s method, so reading the handler's enclosing class gave that row the
# base's conditions (none, or the wrong ones) and never `OrderController`'s. `served_by` is
# that class; NULL from an engine composing none, which falls back to the enclosing class
# exactly as `symbol_beans` reads it. Two equi-joins, never one `OR` join, for the reason
# `symbol_beans` gives (§8.7): the own-symbol arm, then the serving-class arm anti-joined
# against it.
SELECT = """
WITH beans AS (SELECT DISTINCT bean FROM bean_conditions),
endpoint_beans AS (
    SELECT e.protocol, e.direction, e.method, e.path, e.handler, e.caller, own.bean
    FROM endpoints e
    JOIN beans own ON own.bean = coalesce(e.handler, e.caller)
    UNION ALL
    SELECT e.protocol, e.direction, e.method, e.path, e.handler, e.caller, served.bean
    FROM endpoints e
    LEFT JOIN symbols s ON s.symbol = coalesce(e.handler, e.caller)
    JOIN beans served ON served.bean = coalesce(e.served_by, s.enclosing)
    LEFT JOIN beans own ON own.bean = coalesce(e.handler, e.caller)
    WHERE own.bean IS NULL
)
SELECT DISTINCT e.protocol, e.direction, e.method, e.path, e.handler, b.kind, b.expression,
       b.environment, b.holds, b.resolution, b.evidence, e.caller, b.via, b.bean_kind, e.bean
FROM endpoint_beans e
JOIN bean_conditions b ON b.bean = e.bean
WHERE b.kind IS NOT NULL
"""

# In a bundle:
# Structured for a machine (ruling 1, 2026-10-22): the conditions rows go out as they
# are, the document being the one verbose rendering of them — the bean's own rows and the
# view every endpoint row reads them through (spec 2026-10-22-conditional-beans), the
# symbol-to-bean rule both views use, and the per-environment candidates of every narrowed
# call site a trace block states. Three of their columns reach a value redaction exists
# for, and each is masked by the map its value belongs to. `endpoint_conditions.path` is
# the endpoint row's own `path` — an outbound row's address, URL userinfo and all — so it
# masks by the address map `endpoints.path` uses. `expression` quotes a condition's
# annotation arguments verbatim (a `havingValue` is a string out of bytecode), so it takes
# the `redact_json` pass `annotations.args` takes. `evidence` is free text quoting that
# expression, the raw spelling of a placeholder in the configuration, or a configured
# value, so it takes `redact_condition_evidence` — `redact_text`'s strip, over text that is
# not a JSON document, with each configured value it quotes masked by its key
# (`EVIDENCE`). `symbol_beans` and `interface_beans` hold symbols only.
TABLE = Table(
    name="endpoint_conditions",
    columns=(
        Column("protocol", "VARCHAR", PLAIN),
        Column("direction", "VARCHAR", PLAIN),
        Column("method", "VARCHAR", PLAIN),
        Column("path", "VARCHAR", carried("endpoints", "path")),
        Column("handler", "VARCHAR", PLAIN),
        Column("kind", "VARCHAR", PLAIN),
        Column("expression", "VARCHAR", carried("bean_conditions", "expression")),
        Column("environment", "VARCHAR", PLAIN),
        Column("holds", "VARCHAR", PLAIN),
        Column("resolution", "VARCHAR", PLAIN),
        Column("evidence", "VARCHAR", carried("bean_conditions", "evidence")),
        Column("caller", "VARCHAR", PLAIN),
        Column("via", "VARCHAR", PLAIN),
        Column("bean_kind", "VARCHAR", PLAIN),
        Column("bean", "VARCHAR", PLAIN),
    ),
    # F5 §6.2 (W29). Ordered on the whole row because nothing shorter is total: one call
    # may carry several headers, and two callers may reach one address with different ones
    # — so the endpoint columns alone tie, and `kind, name` ties for a repeated header
    # name, which is legal HTTP. A tie is an order that can change between runs (NFR-1).
    # Spec 2026-10-21-conditional-controllers (ruled 2026-10-22), read since spec
    # 2026-10-22-conditional-beans through the VIEW of that name: the conditions an endpoint
    # row's bean carries, one row per environment, in the order a reader compares them —
    # endpoint, then environment. `caller`, `via` and `bean_kind` last, the view's own order;
    # they join the ORDER BY so an outbound row (no handler) and two routes of one bean are as
    # total an order as one inbound row (NFR-1).
    order=(
        "protocol",
        "direction",
        "method",
        "path",
        "handler",
        "kind",
        "expression",
        "environment",
        "caller",
        "via",
        "bean_kind",
        "bean",
    ),
    form=View(SELECT),
    derivations={},
)
