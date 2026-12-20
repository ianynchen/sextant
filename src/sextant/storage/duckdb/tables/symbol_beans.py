"""The `symbol_beans` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import Column, Table, View

# Which conditional bean a piece of code belongs to — the ONE rule for it (spec
# 2026-10-22-conditional-beans, decision 3; Task 5 ruling 1), read by `endpoint_conditions`,
# by `candidate_presence` and by the documents, so no reader carries a copy of it. A symbol's
# bean is that symbol itself where the conditions pass wrote rows for it (a lambda body a
# factory method creates), and otherwise its owner class (`enclosing`). Only symbols whose
# bean has rows in `bean_conditions` are here: a symbol absent from this view belongs to no
# conditional bean. A view, so it is never stale against the two it reads.
#
# **Two equi-joins, never one `OR` join** (GUIDELINES §8.7): a join on `bean = symbol OR
# (bean = enclosing AND NOT EXISTS …)` cannot be hashed and plans a nested loop — measured
# at review, 11 s for 20,000 endpoint rows against 12,000 condition rows, against 5 ms for
# the same rows this way. Each symbol is matched once: to itself where it is a bean, else
# (an anti-join on the beans) to its owner class.
SELECT = """
WITH beans AS (SELECT DISTINCT bean FROM bean_conditions)
SELECT DISTINCT s.symbol, own.bean
FROM symbols s JOIN beans own ON own.bean = s.symbol
UNION ALL
SELECT DISTINCT s.symbol, owner.bean
FROM symbols s
JOIN beans owner ON owner.bean = s.enclosing
LEFT JOIN beans own ON own.bean = s.symbol
WHERE own.bean IS NULL
"""

TABLE = Table(
    name="symbol_beans",
    columns=(
        Column("symbol", "VARCHAR", PLAIN),
        Column("bean", "VARCHAR", PLAIN),
    ),
    # The bean each code symbol belongs to — the one rule (own symbol, then owner class) the
    # `endpoint_conditions` view and the documents both read (Task 5, ruling 1). One row per
    # symbol whose bean is conditional.
    order=("symbol", "bean"),
    form=View(SELECT),
    derivations={},
)
