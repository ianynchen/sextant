"""The `candidate_presence` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN, carried
from sextant.storage.duckdb.tables.table import Column, Table, View

# Which candidates of a call site exist in each environment (spec 2026-10-22-conditional-beans
# §3, second bullet; Task 5 ruling 3; Task 7b fix ruling 1): the per-site, per-environment
# answer as rows, so a machine reads it without re-implementing the join. Read, never
# written: `call_edges` and its resolutions are unchanged (spec §4), and every candidate is
# here — none dropped in any environment. A site is listed where a NARROWED candidate's bean
# is conditional (`symbol_beans`), or where an INTERFACE bean's framework-generated
# implementation answers it — an `interface` call naming a type the interface is assignable
# to (`interface_beans`), whatever the site's resolution. Then every candidate of it is
# listed: a body with a conditional bean with its bean's `bean_presence` verdict, resolution
# and evidence; a body with none with `bean` NULL holding `true` (`resolved`) in every
# environment; a framework-generated implementation with `callee` NULL and `bean` the
# interface, its `bean_presence` verdict where it is conditional and `true` everywhere where
# it is not. A site with none of these has no rows, and its trace renders as it always did.
# The environments are the module's: those the conditions pass wrote, or (a module whose
# only interface beans are unconditional) `resolved_config`'s, else `default`, as the pass
# has them.
#
# Equi-joins only, for the reason `symbol_beans` gives (§8.7): one hash join per step, and
# the unconditional arms cross joins against the handful of environments.
SELECT = """
WITH edges AS (
    SELECT DISTINCT c.caller, c.ordinal, c.callee, c.resolution, m.bean
    FROM call_edges c
    LEFT JOIN symbol_beans m ON m.symbol = c.callee
    WHERE c.callee IS NOT NULL
),
proxied AS (
    SELECT DISTINCT c.caller, c.ordinal, i.bean
    FROM call_edges c
    JOIN interface_beans i ON i.type = split_part(c.target, '#', 1) || '#'
    WHERE c.invoke_kind = 'interface'
),
sites AS (
    SELECT DISTINCT caller, ordinal FROM edges WHERE resolution = 'narrowed' AND bean IS NOT NULL
    UNION
    SELECT DISTINCT caller, ordinal FROM proxied
),
listed AS (
    SELECT e.caller, e.ordinal, e.callee, e.bean FROM edges e
    JOIN sites s ON s.caller = e.caller AND s.ordinal = e.ordinal
),
conditional AS (SELECT DISTINCT bean FROM bean_conditions),
environments AS (
    SELECT environment FROM bean_conditions
    UNION
    SELECT environment FROM resolved_config
    UNION
    SELECT 'default' AS environment
    WHERE NOT EXISTS (SELECT 1 FROM bean_conditions) AND NOT EXISTS (SELECT 1 FROM resolved_config)
)
SELECT l.caller, l.ordinal, l.callee, l.bean, p.environment, p.holds, p.resolution, p.evidence
FROM listed l JOIN bean_presence p ON p.bean = l.bean
UNION ALL
SELECT l.caller, l.ordinal, l.callee, NULL AS bean, e.environment, 'true' AS holds,
       'resolved' AS resolution, 'compiler' AS evidence
FROM listed l CROSS JOIN environments e
WHERE l.bean IS NULL
UNION ALL
SELECT x.caller, x.ordinal, NULL AS callee, x.bean, p.environment, p.holds, p.resolution,
       p.evidence
FROM proxied x JOIN bean_presence p ON p.bean = x.bean
UNION ALL
SELECT x.caller, x.ordinal, NULL AS callee, x.bean, e.environment, 'true' AS holds,
       'resolved' AS resolution, 'compiler' AS evidence
FROM proxied x
LEFT JOIN conditional k ON k.bean = x.bean
CROSS JOIN environments e
WHERE k.bean IS NULL
"""

TABLE = Table(
    name="candidate_presence",
    columns=(
        Column("caller", "VARCHAR", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        Column("callee", "VARCHAR", PLAIN),
        Column("bean", "VARCHAR", PLAIN),
        Column("environment", "VARCHAR", PLAIN),
        Column("holds", "VARCHAR", PLAIN),
        Column("resolution", "VARCHAR", PLAIN),
        Column("evidence", "VARCHAR", carried("bean_presence", "evidence")),
    ),
    # Which candidates of each narrowed call site exist in each environment (spec §3; Task 5,
    # ruling 3): every candidate of a site with a conditional one, per environment. Ordered on
    # the site, then the candidate, then the environment — the order a trace block reads it.
    order=("caller", "ordinal", "callee NULLS LAST", "bean", "environment"),
    form=View(SELECT),
    derivations={},
)
