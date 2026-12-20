"""A table or view of the workspace: its columns, the mask of each, its order, how it is made,
and the SQL of one table — its `CREATE`, its reset, its plain insert and its ordered read.

One module of this package holds one `Table`. What reaches across tables — the export, the
staging of the masks, the derivations by name — is `schema.Schema`'s.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from sextant.storage.duckdb.tables.masks import ColumnMask, Omitted

# Where a `Statement`'s file is: the statements with real logic stay beside the workspace.
SQL_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Column:
    """One column. The mask has no default: whoever adds a column says how it leaves."""

    name: str
    type: str
    mask: ColumnMask

    @property
    def quoted(self) -> str:
        return f'"{self.name}"'


@dataclass(frozen=True)
class Stored:
    """A table of the database, emptied and filled by its derivations."""


@dataclass(frozen=True)
class Loaded:
    """The fact table: `load_facts` empties and fills it, and no derivation writes it."""


@dataclass(frozen=True)
class Temporary:
    """Working state of one resolve: made by its reset, never part of the schema on disk."""


@dataclass(frozen=True)
class View:
    select: str


@dataclass(frozen=True)
class FactView:
    """A view over `raw_facts` that `load_facts` materializes into `fact_<name>`.

    Measured on `mall-admin` (648 documents, 75,614 facts), a view is re-evaluated on EVERY
    query — the JSON extraction and the selection subquery both — and `derive_endpoint_shapes`
    ran `annotations_of` 629 times at 32ms each to fetch 369 rows. So each fact view is
    materialized into a `fact_<view>` table once per load (`_materialize_facts`), and the view
    is re-pointed at that table: the named queries and the derivations stay exactly as
    written. `documents` comes first, `selected_documents` reads it, and every fact view after
    those filters on `selected_documents`. A view over derived tables
    (`call_edges_by_callee`, `roots_by_address`) is a `View`: it reads no JSON.
    """

    select: str


Form = Stored | Loaded | Temporary | View | FactView

STORED = Stored()
LOADED = Loaded()
TEMPORARY = Temporary()


@dataclass(frozen=True)
class Rows:
    """The plain insert of the bound `$rows`, one row each. `distinct` keeps one of equal
    rows of one call; `chunked` writes a long list in slices of `_CHUNK_ROWS`, in one
    transaction (`DuckDbWorkspace.derive`)."""

    distinct: bool = False
    chunked: bool = False


@dataclass(frozen=True, init=False)
class Reset:
    """Empties `tables`, in this order (a temporary table is made again)."""

    tables: tuple[str, ...]

    def __init__(self, *tables: str) -> None:
        object.__setattr__(self, "tables", tables)


@dataclass(frozen=True)
class Statement:
    """A statement with real logic: a file in `storage/duckdb/`."""

    file: str


Derivation = Rows | Reset | Statement

# A term of `order` starts with the column it orders by: `from_parameter NULLS LAST`,
# `value::VARCHAR`, `"group"`. `rowid` is DuckDB's own.
_TERM = re.compile(r'^("[^"]+"|\w+)(.*)$', re.DOTALL)


def term_column(term: str) -> str:
    match = _TERM.match(term.strip())
    assert match is not None, term
    return match.group(1).strip('"')


def qualified(term: str, alias: str) -> str:
    """`term` with its column read off `alias`: the export orders by the table's own values,
    never by a masked projection of the same name, so masking a row cannot reorder the file."""
    match = _TERM.match(term.strip())
    assert match is not None, term
    return f"{alias}.{match.group(1)}{match.group(2)}"


def _struct_type(column: Column) -> str:
    """The type a bound row carries the column in: JSON travels as text and is cast."""
    return "VARCHAR" if column.type.upper() in ("TEXT", "JSON") else column.type


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    order: tuple[str, ...]
    form: Form
    derivations: Mapping[str, Derivation]
    # The SQL of the named read where it is not the ordered read (its module says why).
    read: str | None = None
    # The read and the export give each row of the exported columns once.
    distinct: bool = False
    _names: tuple[str, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "derivations", MappingProxyType(dict(self.derivations)))
        object.__setattr__(self, "_names", tuple(column.name for column in self.columns))

    @property
    def exported_columns(self) -> tuple[Column, ...]:
        return tuple(column for column in self.columns if not isinstance(column.mask, Omitted))

    def column(self, name: str) -> Column | None:
        return next((column for column in self.columns if column.name == name), None)

    def _declared(self) -> str:
        return ",\n".join(f"    {column.quoted} {column.type}" for column in self.columns)

    def create(self) -> str:
        """The statement that makes the table when a workspace opens; "" for a temporary one,
        which its reset makes."""
        if isinstance(self.form, (View, FactView)):
            return f"CREATE OR REPLACE VIEW {self.name} AS\n{self.form.select.strip()};"
        if isinstance(self.form, Temporary):
            return ""
        return f"CREATE TABLE IF NOT EXISTS {self.name} (\n{self._declared()}\n);"

    def emptied(self) -> str:
        if isinstance(self.form, Temporary):
            return f"CREATE OR REPLACE TEMP TABLE {self.name} (\n{self._declared()}\n);"
        if isinstance(self.form, (View, FactView)):
            raise TypeError(f"the view `{self.name}` has no rows of its own to empty")
        return f"DELETE FROM {self.name};"

    def inserted(self, rows: Rows) -> str:
        names = ", ".join(column.quoted for column in self.columns)
        values = ", ".join(
            f"r.{column.quoted}::JSON" if column.type.upper() == "JSON" else f"r.{column.quoted}"
            for column in self.columns
        )
        struct = ", ".join(f"{column.quoted} {_struct_type(column)}" for column in self.columns)
        distinct = "DISTINCT " if rows.distinct else ""
        return (
            f"INSERT INTO {self.name} ({names})\n"
            f"SELECT {distinct}{values}\n"
            f"FROM (SELECT UNNEST($rows::STRUCT({struct})[]) AS r);"
        )

    def ordered_read(self) -> str:
        if self.read is not None:
            return self.read
        projected = (
            "DISTINCT " + ", ".join(column.quoted for column in self.exported_columns)
            if self.distinct
            else "*"
        )
        return f"SELECT {projected} FROM {self.name} ORDER BY {', '.join(self.order)}"
