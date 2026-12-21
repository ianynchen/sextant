"""The `constants` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# D00 §5's `constant` (W4): a compile-time constant field and its value, from
# JVMS 4.7.2's `ConstantValue`. Its stated consumer is topic and URL
# resolution — `static final String TOPIC = "orders"` is how a great many real
# listeners name their destination.
#
# `value` stays JSON rather than being cast to text: the attribute admits a
# String or a numeric, a consumer resolving an address needs the one and a
# consumer reading a port needs the other, and flattening here would put a
# re-parse between them and the class file.
SELECT = """
SELECT document_id,
       payload ->> 'symbol' AS symbol,
       payload ->  'value'  AS value
FROM raw_facts WHERE kind = 'constant'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

# In a bundle:
# A constant IS a string read out of bytecode, which is the exact
# population `GRAMMAR`'s userinfo rule exists for — the same rule
# `call_sites.arguments` takes. Exporting it clear while `raw_facts` ships
# the same literal masked would put both spellings in one bundle.
TABLE = Table(
    name="constants",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("symbol", "VARCHAR", PLAIN),
        Column("value", "JSON", GRAMMAR),
    ),
    # D00 §5's `constant` (W4), which had no producer until `ConstantValue` was
    # read. Ordered on the symbol, which is unique per field.
    order=("symbol",),
    form=FactView(SELECT),
    derivations={},
)
