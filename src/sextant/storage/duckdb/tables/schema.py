"""The tables of one workspace together: the `CREATE` script, the derivations and reads by
name, the export of each table and the staging of the masks. Built once per workspace."""

from collections.abc import Mapping
from types import MappingProxyType

import duckdb

from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.tables.masks import (
    MASKS,
    Carried,
    Keyed,
    KeyedMask,
    Mask,
    Omitted,
    Plain,
)
from sextant.storage.duckdb.tables.table import (
    SQL_DIR,
    Column,
    FactView,
    Loaded,
    Reset,
    Rows,
    Statement,
    Table,
    qualified,
    term_column,
)


class Schema:
    def __init__(self, tables: tuple[Table, ...]) -> None:
        self.tables = tables
        by_name: dict[str, Table] = {}
        for table in tables:
            if table.name in by_name:
                raise ValueError(f"two tables are named `{table.name}`")
            by_name[table.name] = table
        self._by_name = MappingProxyType(by_name)
        for table in tables:
            self._check(table)
        derivations: dict[str, tuple[str, bool]] = {}
        for table in tables:
            for name, derivation in table.derivations.items():
                if name in derivations:
                    raise ValueError(f"two tables own the derivation `{name}`")
                derivations[name] = self._sql_of(table, derivation)
        self._derivations = MappingProxyType(derivations)
        self.create_sql = "\n\n".join(table.create() for table in tables if table.create())
        self.reads: Mapping[str, str] = MappingProxyType(
            {table.name: table.ordered_read() for table in tables}
        )
        self.fact_reads = frozenset(
            table.name for table in tables if isinstance(table.form, (FactView, Loaded))
        )
        self.fact_views = tuple(table for table in tables if isinstance(table.form, FactView))
        self.exported = tuple(
            sorted((table for table in tables if table.exported_columns), key=lambda t: t.name)
        )

    def _check(self, table: Table) -> None:
        names = {column.name for column in table.columns} | {"rowid"}
        for term in table.order:
            if term_column(term) not in names:
                raise ValueError(f"`{table.name}` orders by `{term}`, which names no column")
        for column in table.columns:
            mask = column.mask
            if isinstance(mask, Keyed) and mask.key not in names:
                raise ValueError(f"`{table.name}.{column.name}` is keyed on no column")
            if isinstance(mask, Carried) and self._base(mask) is None:
                raise ValueError(
                    f"`{table.name}.{column.name}` is carried from `{mask.table}.{mask.column}`, "
                    "which is no masked column"
                )
        for derivation in table.derivations.values():
            if isinstance(derivation, Reset):
                unknown = [name for name in derivation.tables if name not in self._by_name]
                if unknown:
                    raise ValueError(f"`{table.name}` resets no table `{unknown[0]}`")

    def _base(self, carried: Carried) -> Mask | None:
        """The mask of the column `carried` names, where it is a `Mask`."""
        base = self._by_name.get(carried.table)
        column = base.column(carried.column) if base is not None else None
        return column.mask if column is not None and isinstance(column.mask, Mask) else None

    def _sql_of(self, table: Table, derivation: object) -> tuple[str, bool]:
        if isinstance(derivation, Rows):
            return table.inserted(derivation), derivation.chunked
        if isinstance(derivation, Reset):
            return "\n".join(self._by_name[name].emptied() for name in derivation.tables), False
        assert isinstance(derivation, Statement)
        return (SQL_DIR / derivation.file).read_text(encoding="utf-8"), False

    def table(self, name: str) -> Table:
        return self._by_name[name]

    def derivation(self, name: str) -> tuple[str, bool]:
        """The SQL of the derivation `name` and whether a long `$rows` is written in slices."""
        return self._derivations[name]

    def _mask_of(self, column: Column) -> Mask | Keyed | None:
        mask = column.mask
        if isinstance(mask, Carried):
            base = self._base(mask)
            assert base is not None
            return base
        if isinstance(mask, (Plain, Omitted)):
            return None
        return mask

    def export(self, name: str) -> str:
        """The query that writes `name` to a bundle: each column not omitted, a masked one
        through its staged map, in the table's order."""
        table = self._by_name[name]
        projected, joins = [], []
        for index, column in enumerate(table.exported_columns):
            mask = self._mask_of(column)
            if mask is None:
                projected.append(f"t.{column.quoted}")
                continue
            alias = f"m{index}"
            cast = "::JSON" if column.type.upper() == "JSON" else ""
            projected.append(
                f"coalesce({alias}.masked{cast}, t.{column.quoted}) AS {column.quoted}"
            )
            if isinstance(mask, Keyed):
                joins.append(
                    f'LEFT JOIN {mask.mask.staged_as} {alias} ON {alias}.key = t."{mask.key}" '
                    f"AND {alias}.value = t.{column.quoted}::VARCHAR"
                )
            else:
                joins.append(
                    f"LEFT JOIN {mask.staged_as} {alias} "
                    f"ON {alias}.original = t.{column.quoted}::VARCHAR"
                )
        source = (
            "(SELECT DISTINCT "
            + ", ".join(column.quoted for column in table.exported_columns)
            + f" FROM {name})"
            if table.distinct
            else name
        )
        order = ", ".join(qualified(term, "t") for term in table.order)
        return (
            f"SELECT {', '.join(projected)}\nFROM {source} t\n"
            + "".join(f"{join}\n" for join in joins)
            + f"ORDER BY {order}"
        )

    def staging(self, mask: Mask | KeyedMask) -> str | None:
        """The DISTINCT values of every column `mask` masks, carried ones aside (their values
        are their base column's); None where no column has it."""
        selects = []
        for table in self.tables:
            for column in table.columns:
                held = column.mask
                if isinstance(held, Keyed) and held.mask is mask:
                    selects.append(
                        f'SELECT DISTINCT "{held.key}" AS key, {column.quoted} AS value '
                        f"FROM {table.name} WHERE {column.quoted} IS NOT NULL"
                    )
                elif held is mask:
                    selects.append(
                        f"SELECT DISTINCT {column.quoted}::VARCHAR AS original "
                        f"FROM {table.name} WHERE {column.quoted} IS NOT NULL"
                    )
        return " UNION ".join(selects) or None

    def stage(self, connection: duckdb.DuckDBPyConnection, redactor: Redactor) -> tuple[str, ...]:
        """Stages every mask of `MASKS`: only the values `redactor` changes. Returns the staged
        tables, which the caller drops when the export is written."""
        for mask in MASKS:
            sql = self.staging(mask)
            found = connection.execute(sql).fetchall() if sql is not None else []
            rows: list[tuple[str, ...]]
            if isinstance(mask, KeyedMask):
                columns = "key VARCHAR, value VARCHAR, masked VARCHAR"
                rows = [
                    (str(key), str(value), masked)
                    for key, value in found
                    if (masked := mask.redact(redactor, str(key), str(value))) != str(value)
                ]
            else:
                assert mask.redact is not None
                columns = "original VARCHAR, masked VARCHAR"
                rows = [
                    (str(original), masked)
                    for (original,) in found
                    if (masked := mask.redact(redactor, str(original))) != str(original)
                ]
            connection.execute(f"CREATE OR REPLACE TEMP TABLE {mask.staged_as}({columns})")
            if rows:
                placeholders = ", ".join("?" for _ in rows[0])
                connection.executemany(
                    f"INSERT INTO {mask.staged_as} VALUES ({placeholders})", rows
                )
        return tuple(mask.staged_as for mask in MASKS)
