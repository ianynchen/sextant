"""The jobs a setting lists (design 2026-12-21 §5f, D10): each entry of the dict a
`scheduled_call` catalog names in `settings_entries` is one job.

The job is written as a job with a configured schedule is (`resolved_schedules.py`): its
expression is the entry's configuration key, and beside it one row per settings module holds
the schedule that module writes, read as the schedule argument of a call is
(`scheduled_call/schedules.py`). Its handler is that of the served row the entry names. Its
kind is the one every settings module that writes the entry gives it, else none.

**Cost (§8.7).** One walk of the named setting per settings module."""

import json
from dataclasses import dataclass, field, replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.base.value_index import ABSENT, LITERAL, STRING, ValueIndex
from sextant.application.resolve.engines import scheduled_call
from sextant.application.resolve.engines.scheduled_call.schedules import Schedule, schedule_of
from sextant.application.resolve.engines.scheduled_call.words import (
    ScheduledCallWords,
    SettingsEntries,
    words_of,
)
from sextant.application.resolve.rules.config import config_model_of, not_set, placeholder_rule
from sextant.application.resolve.rules.settings_sources import SettingsSource, settings_sources
from sextant.application.resolve.values import EXTERNAL, NOT_READABLE, shared_index
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.walking import PRODUCER_ENTRIES


@dataclass(frozen=True)
class _Entry:
    """One entry as one settings module writes it; None in the place of a value not read."""

    tasks: set[str | None] = field(default_factory=set)
    schedules: set[Schedule | None] = field(default_factory=set)


@dataclass(frozen=True)
class _Held:
    """What one settings module gives the setting: its entries by name, and why it holds more
    than was read, None where it does not."""

    entries: dict[str, _Entry] = field(default_factory=dict)
    unread: str | None = None


def record_settings_schedules(resolve: Resolve) -> None:
    """Adds the jobs of every named setting to `scheduled_work`, and the schedule each
    settings module gives them to `resolved_schedules`."""
    named = [
        (catalog, words, entries)
        for catalog in resolve.catalogs
        if catalog.style == scheduled_call.ENGINE.style
        for words in (words_of(catalog),)
        for entries in words.settings_entries
    ]
    sources = settings_sources(resolve) if named else []
    if not sources:
        return
    index = shared_index(resolve)
    placeholders, _ = placeholder_rule(config_model_of(resolve.catalogs))
    jobs: list[dict[str, object]] = []
    values: list[dict[str, object]] = []
    for catalog, words, entries in named:
        served = _served(resolve, entries.protocol)
        read = {s.environment: _read(index, s, words, entries) for s in sources}
        for name in sorted({name for found in read.values() for name in found.entries}):
            key = f"{entries.key}.{name}.{entries.schedule}"
            # handler -> the settings modules whose entry names it.
            named_by: dict[str | None, list[str]] = {}
            for environment, found in read.items():
                for task in found.entries[name].tasks or {None} if name in found.entries else ():
                    for handler in served.get(task, [None]):
                        named_by.setdefault(handler, []).append(environment)
            for handler in sorted(named_by, key=str):
                writers = named_by[handler]
                kinds = {
                    None if schedule is None else schedule[0]
                    for environment in writers
                    for schedule in read[environment].entries[name].schedules or {None}
                }
                job: dict[str, object] = {
                    "handler": handler,
                    "trigger": next(iter(kinds)) if len(kinds) == 1 else None,
                    "name": name,
                    "expression": placeholders["open"] + key + placeholders["close"],
                }
                jobs.append(_job(job, catalog))
                values += [
                    {
                        **job,
                        "environment": environment,
                        "keys": json.dumps([key]),
                        **_value(entries.key, key, found, name),
                    }
                    for environment, found in sorted(read.items())
                    # A module whose entry names another task has another job.
                    if environment in writers or name not in found.entries
                ]
    if jobs:
        resolve.workspace.derive("scheduled_work_insert", rows=jobs)
        resolve.workspace.derive("resolved_schedules_insert", rows=values)


def _served(resolve: Resolve, protocol: str) -> dict[str | None, list[str | None]]:
    """The handlers of the module's inbound rows of `protocol`, by path."""
    found: dict[str | None, list[str | None]] = {}
    for row in resolve.workspace.query("endpoints"):
        if (
            (row["protocol"], row["direction"]) == (protocol, "inbound")
            and row["path"] is not None
            and row["handler"] is not None
        ):
            found.setdefault(str(row["path"]), []).append(str(row["handler"]))
    return found


def _read(
    index: ValueIndex, source: SettingsSource, words: ScheduledCallWords, entries: SettingsEntries
) -> _Held:
    """What the settings module gives the setting."""
    if entries.key not in source.held:
        return _Held()
    reader = replace(PRODUCER_ENTRIES, declared=frozenset(words.kinds))
    found: dict[str, _Entry] = {}
    unread: str | None = None
    for producer, path in producer_paths(index, source.read_of(entries.key), 0, reader):
        place = path.place()
        ended = producer.ended_at
        if not place or not isinstance(place[0], str):
            if ended is None or ended.kind != ABSENT:  # `K = {}` holds no entry
                unread = producer.reason or NOT_READABLE
            continue
        entry = found.setdefault(place[0], _Entry())
        if place[1:] == (entries.handler_name,):
            text = ended is not None and ended.kind == LITERAL and ended.literal_kind == STRING
            entry.tasks.add(str(ended.value) if ended is not None and text else None)
        elif place[1:] == (entries.schedule,):
            entry.schedules.add(schedule_of(index, producer, words))
    return _Held(found, unread)


def _value(setting: str, key: str, held: _Held, name: str) -> dict[str, Any]:
    """The schedule one settings module gives the entry `name`, or why it has none."""
    value, reason, detail = None, None, None
    entry = held.entries.get(name)
    if entry is None and held.unread is not None:
        reason, detail = held.unread, f"the value written to {setting} was not read"
    elif entry is None:
        reason, detail = EXTERNAL, not_set(key)
    elif len(entry.schedules) > 1:
        reason, detail = NOT_READABLE, f"{key} has {len(entry.schedules)} values in this module"
    elif (schedule := next(iter(entry.schedules), None)) is None:
        reason, detail = NOT_READABLE, f"the value written to {key} was not read"
    else:
        _, value, _, resolution = schedule
        if resolution != "resolved":
            reason = NOT_READABLE
            detail = f"a part of the value written to {key} was not read"
    return {"value": value, "unresolved_reason": reason, "unresolved_detail": detail}


def _job(job: dict[str, object], catalog: Catalog) -> dict[str, object]:
    return {
        **job,
        "expression_source": None,
        "resolution": "unresolved",
        "evidence": "compiler",
        "catalog_id": catalog.id,
        "untied": None,
        "refused": None,
    }


PASS = Pass(
    "record_settings_schedules",
    record_settings_schedules,
    after=(
        After("derive_endpoints", "a job's handler is that of the served row it names"),
        After("record_resolved_schedules", "that pass empties `resolved_schedules`"),
    ),
)
