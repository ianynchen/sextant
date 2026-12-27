"""Reads what a `scheduled_call` catalog says (design 2026-12-21 §6 D9): the record the engine
runs on, or the refusal of a catalog whose words cannot be honoured."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.value_index import NUMBER
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.values.rows import argument_reference


@dataclass(frozen=True)
class ScheduleCall:
    """One call that registers a schedule. Each position is an argument reference."""

    # A LIST or a scalar (§3.1).
    owners: tuple[str, ...]
    method: str
    schedule: Any
    handler: Any
    name: Any


@dataclass(frozen=True)
class SettingsEntries:
    """One setting whose every entry is a schedule (design 2026-12-21 §6 D10)."""

    # The setting's name.
    key: str
    # The protocol of the served rows an entry names its handler by.
    protocol: str
    # The keys of an entry that hold the handler's name and the schedule.
    handler_name: str
    schedule: str


@dataclass(frozen=True)
class ScheduledCallWords:
    calls: tuple[ScheduleCall, ...]
    # The calls that hand back another form of the handler (the D4 word, `handler_sends`).
    views: frozenset[str]
    # The kind of a schedule by the class it is, keyed `(owner, "<init>")`.
    kinds: Mapping[tuple[str, str], str]
    # The kind of a schedule written or read as a literal, by the literal's kind (D00 §5).
    literal_kinds: Mapping[str, str]
    # Read by `passes/settings_schedules.py`.
    settings_entries: tuple[SettingsEntries, ...] = ()


def words_of(catalog: Catalog) -> ScheduledCallWords:
    matches = catalog.matches
    where = f"loading catalog {catalog.source}:"
    calls, views = matches.get("calls"), matches.get("views")
    kinds = matches.get("kinds")
    if not isinstance(calls, list) or not calls:
        raise CatalogError(f"{where} `calls` must be a non-empty list (D9)")
    if not isinstance(views, list) or not all(isinstance(view, str) for view in views):
        raise CatalogError(f"{where} `views` must be a list of method names, got {views!r}")
    if not isinstance(kinds, dict) or not all(
        isinstance(made, str) and ("." in made or made == NUMBER) and isinstance(kind, str)
        for made, kind in kinds.items()
    ):
        raise CatalogError(
            f"{where} `kinds` must map a dotted class or `{NUMBER}` to a kind, got {kinds!r}"
        )
    return ScheduledCallWords(
        calls=tuple(_call(catalog, row) for row in calls),
        views=frozenset(views),
        kinds={_constructor(catalog, made): kind for made, kind in kinds.items() if "." in made},
        literal_kinds={made: kind for made, kind in kinds.items() if "." not in made},
        settings_entries=tuple(
            _settings_entries(catalog, row) for row in matches.get("settings_entries", ())
        ),
    )


def _settings_entries(catalog: Catalog, row: Any) -> SettingsEntries:
    keys = {"key", "protocol", "handler_name", "schedule"}
    if (
        not isinstance(row, dict)
        or set(row) != keys
        or not all(isinstance(value, str) for value in row.values())
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: a row of `settings_entries` states exactly "
            f"{sorted(keys)}, each a name, got {row!r}"
        )
    return SettingsEntries(**row)


def _constructor(catalog: Catalog, dotted: str) -> tuple[str, str]:
    """A schedule is made by constructing a class, which the walk reads as its `<init>`."""
    (owner,) = catalog_symbols(dotted, f"{catalog.source}: kinds")
    return owner, "<init>"


def _call(catalog: Catalog, row: Any) -> ScheduleCall:
    where = f"loading catalog {catalog.source}: a row of `calls`"
    keys = {"owner", "method", "schedule", "handler", "name"}
    if not isinstance(row, dict) or set(row) != keys or not isinstance(row["method"], str):
        raise CatalogError(f"{where} states exactly {sorted(keys)}, got {row!r}")
    references = {}
    for key in ("schedule", "handler", "name"):
        references[key] = argument_reference(row[key], spelled=False)
        if references[key] is None:
            raise CatalogError(f"{where}: `{key}` is no argument reference: {row[key]!r}")
    return ScheduleCall(
        owners=catalog_symbols(row["owner"], f"{catalog.source}: owner"),
        method=row["method"],
        **references,
    )
