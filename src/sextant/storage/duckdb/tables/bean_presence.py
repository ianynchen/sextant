"""The `bean_presence` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import EVIDENCE, PLAIN
from sextant.storage.duckdb.tables.table import Column, Table, View

# Where each conditional bean EXISTS, per environment (ruled 2026-10-22): a class exists
# wherever ANY of its registration routes registers it — OR across routes, AND across one
# route's conditions — because each scan, import or factory registers its own definition.
# A route is a bean's rows under one `via` (NULL for the scanned class). A route holds
# where every condition of it holds, fails where any fails, and is `unresolved` otherwise;
# a condition-less bean route holds everywhere and a plain `new` is `unresolved`. The bean
# holds where any route holds, fails where every route fails, and is `unresolved` otherwise,
# its evidence then naming what left each open route open: a plain `new`, a configured
# value this analysis does not know (a placeholder nothing fills), a composed profile
# expression, a condition it does not evaluate, or a bean-presence verdict left open.
#
# `resolution` says how firmly (spec §2c): a bean-presence verdict is `partial`, decided
# from the module's own beans only, and a verdict resting on one is `partial` too —
# `unresolved` > `partial` > `resolved`, by what DECIDES the outcome. A route that fails is
# `resolved` when a `resolved` row fails it and `partial` when only `partial` rows do; one
# that holds is `partial` when any of its rows is. The bean holds `resolved` when a
# `resolved` route holds — a `partial` route beside it decides nothing — and `partial` when
# only `partial` routes hold; it fails `partial` when any failing route is `partial`. A
# `partial` verdict's evidence is the reason its `partial` rows give.
SELECT = """
WITH reasons AS (
    SELECT *,
           CASE WHEN holds <> 'unresolved' THEN NULL
                WHEN evidence <> 'compiler' THEN evidence
                WHEN kind = 'property' THEN 'the configured value is unknown here: '
                     || expression || ' reads a placeholder nothing fills'
                WHEN kind = 'profile' THEN 'a composed profile expression, not evaluated: '
                     || expression
                ELSE 'a condition this analysis does not evaluate: ' || coalesce(expression, '')
           END AS reason
    FROM bean_conditions
),
routes AS (
    SELECT bean, coalesce(via, '') AS route, environment,
           CASE WHEN bool_or(holds = 'false') THEN 'false'
                WHEN bool_and(holds = 'true') THEN 'true'
                ELSE 'unresolved' END AS holds,
           CASE WHEN bool_or(holds = 'false' AND resolution = 'resolved') THEN 'resolved'
                WHEN bool_or(holds = 'false') THEN 'partial'
                WHEN bool_and(holds = 'true') AND bool_and(resolution = 'resolved')
                     THEN 'resolved'
                WHEN bool_and(holds = 'true') THEN 'partial'
                ELSE 'unresolved' END AS resolution,
           string_agg(DISTINCT reason, '; ' ORDER BY reason) AS reason,
           string_agg(DISTINCT evidence, '; ' ORDER BY evidence)
               FILTER (WHERE resolution = 'partial') AS hedge
    FROM reasons
    GROUP BY bean, coalesce(via, ''), environment
)
SELECT bean, environment,
       CASE WHEN bool_or(holds = 'true') THEN 'true'
            WHEN bool_and(holds = 'false') THEN 'false'
            ELSE 'unresolved' END AS holds,
       CASE WHEN bool_or(holds = 'true' AND resolution = 'resolved') THEN 'resolved'
            WHEN bool_or(holds = 'true') THEN 'partial'
            WHEN bool_and(holds = 'false') AND bool_and(resolution = 'resolved') THEN 'resolved'
            WHEN bool_and(holds = 'false') THEN 'partial'
            ELSE 'unresolved' END AS resolution,
       CASE WHEN bool_or(holds = 'true' AND resolution = 'resolved') THEN 'compiler'
            WHEN bool_or(holds = 'true')
                 THEN string_agg(DISTINCT hedge, '; ' ORDER BY hedge) FILTER (WHERE holds = 'true')
            WHEN bool_and(holds = 'false') AND bool_and(resolution = 'resolved') THEN 'compiler'
            WHEN bool_and(holds = 'false')
                 THEN string_agg(DISTINCT hedge, '; ' ORDER BY hedge)
                          FILTER (WHERE resolution = 'partial')
            ELSE string_agg(DISTINCT reason, '; ' ORDER BY reason)
                     FILTER (WHERE holds = 'unresolved')
            END AS evidence
FROM routes
GROUP BY bean, environment
"""

TABLE = Table(
    name="bean_presence",
    columns=(
        Column("bean", "VARCHAR", PLAIN),
        Column("environment", "VARCHAR", PLAIN),
        Column("holds", "VARCHAR", PLAIN),
        Column("resolution", "VARCHAR", PLAIN),
        Column("evidence", "VARCHAR", EVIDENCE),
    ),
    # Where each conditional bean exists, per environment — the view folding the rows above
    # (OR across routes, AND within one; ruled 2026-10-22).
    order=("bean", "environment"),
    form=View(SELECT),
    derivations={},
)
