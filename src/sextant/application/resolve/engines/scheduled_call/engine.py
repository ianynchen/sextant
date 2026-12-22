"""`scheduled_call` engine (design 2026-12-21 §5e, D6, D9): one call registers a schedule and
its handler (`sender.add_periodic_task(30, cleanup.s(), name="x")`), written to
`scheduled_work`. The role on the JVM is Quartz's `scheduleJob(job, trigger)`.

**The handler** is the function the signature argument stands for, through the catalog's
`views` (`shapes/sent_functions.py`). A signature that reaches none gives the row with no
handler, never a guessed one.

**The schedule** is read by the value walk. A number is `number_kind`. A call the catalog's
`kinds` names is that kind, written as the code writes it (`shapes/chain_text.py`); a part
not read is written `<not read>` and the row is `partial`. Anything else is no kind and no
expression: `unresolved` where a call made it, else `partial`.

The handler, schedule and name of one row are read on one path, so a helper two callers call
pairs each caller's schedule with its own handler.

**Cost (GUIDELINES §8.7):** one walk for each of the three arguments of each claimed call, on
the value index the run already holds; no read at all where no call is claimed.
"""

from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import (
    LITERAL,
    NUMBER,
    STRING,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.engines.engine import Engine, never
from sextant.application.resolve.engines.scheduled_call.words import (
    ScheduleCall,
    ScheduledCallWords,
    words_of,
)
from sextant.application.resolve.shapes.chain_text import chain_text
from sextant.application.resolve.shapes.sent_functions import sent_functions
from sextant.application.resolve.values.index_build import shared_index
from sextant.application.resolve.values.paths import combine
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.rows import called_function
from sextant.application.resolve.values.walking import PRODUCER, PRODUCER_CALLED_OBJECT
from sextant.domain.symbols import bare_descriptor, method_descriptor, short_class_name

_HOLE = "<not read>"
_RESOLVED, _PARTIAL, _UNRESOLVED = "resolved", "partial", "unresolved"
# One reading of the schedule: `(trigger, expression, expression_source, resolution)`.
_Schedule = tuple[str | None, str | None, str | None, str]


def run(resolve: Resolve, catalog: Catalog, words: ScheduledCallWords) -> None:
    claims: dict[tuple[str, str], ScheduleCall] = {
        (owner, call.method): call for call in words.calls for owner in call.owners
    }
    index = shared_index(resolve)
    if index.dispatch is not None:
        # A call through a subclass runs the owner's method (`Dispatch.heirs`).
        for (owner, method), call in list(claims.items()):
            for heir in index.dispatch.heirs(owner, method):
                claims.setdefault((heir, method), call)
    sites = []
    for key, site in sorted(index.calls.sites.items()):
        receiver = site.get("owner") or index.calls.bound_owners.get(key)
        if (claim := claims.get((str(receiver), str(site["name"])))) is not None:
            sites.append((site, claim))
    if not sites:
        return
    symbols = {
        bare_descriptor(str(row["symbol"])): str(row["symbol"])
        for row in resolve.workspace.query("method_symbols")
    }
    # The calls a walk stops at: those that make a schedule of a known kind, and the views.
    stop_kinds = replace(PRODUCER, declared=frozenset(words.kinds))
    stop_views = replace(
        PRODUCER,
        declared_sites=frozenset(
            key for key, site in index.calls.sites.items() if site.get("name") in words.views
        ),
    )
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}
    for site, call in sites:
        schedule_slot = argument_slot(site["arguments"] or [], call.schedule)
        handler_slot = argument_slot(site["arguments"] or [], call.handler)
        if schedule_slot in (None, UNPACKED_SLOT) or handler_slot in (None, UNPACKED_SLOT):
            continue
        schedules = list(_schedules(index, site, schedule_slot, words, stop_kinds))
        handlers: list[tuple[str | None, Trail]] = list(
            _handlers(index, site, handler_slot, words, stop_views)
        )
        names = list(_names(index, site, call))
        unread: list[tuple[str | None, Trail]] = [(None, ())]
        for schedule, one in schedules:
            for handler, two in handlers or unread:
                if (both := combine(one, two)) is None:
                    continue
                for name, three in names:
                    if combine(both, three) is None:
                        continue
                    trigger, expression, source, resolution = schedule
                    row = {
                        "handler": None if handler is None else symbols.get(handler),
                        "trigger": trigger,
                        "name": name,
                        "expression": expression,
                        "expression_source": source,
                        "resolution": resolution,
                        "evidence": "compiler",
                        "catalog_id": catalog.id,
                        "untied": None,
                        "refused": None,
                    }
                    rows.setdefault(tuple(row.values()), row)
    resolve.workspace.derive("scheduled_work_insert", rows=list(rows.values()))


def _schedules(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    words: ScheduledCallWords,
    reader: Any,
) -> Iterator[tuple[_Schedule, Trail]]:
    for producer, path in producer_paths(index, site, slot, reader):
        ended = producer.ended_at
        if producer.caller is not None and producer.ordinal is not None:
            yield _built(index, producer.caller, producer.ordinal, words), path.trail
        elif (
            ended is not None
            and ended.kind == LITERAL
            and ended.literal_kind == NUMBER
            and not ended.inexact
        ):
            yield (words.number_kind, str(ended.value), None, _RESOLVED), path.trail
        else:
            yield _unread(index, site, slot), path.trail


def _built(index: ValueIndex, caller: str, ordinal: int, words: ScheduledCallWords) -> _Schedule:
    """The schedule a call of a known kind makes, written as the code writes it. A nested call
    is a part not read: `effective` is empty, so no receiver is guessed."""
    made = index.calls.sites[(caller, ordinal)]
    owner = str(made["owner"])
    kind = words.kinds[(owner, str(made["name"]))]
    written = {**made, "name": short_class_name(owner), "arguments": _arguments(index, made)}
    text = chain_text([written], {}, hole=_HOLE)
    assert text is not None  # with a hole every argument has a text
    return kind, text, None, _PARTIAL if _HOLE in text else _RESOLVED


def _arguments(index: ValueIndex, made: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """`made`'s arguments, a name that holds one number or text on every path written as it."""
    written: list[Mapping[str, Any]] = []
    for slot, entry in enumerate(made["arguments"]):
        if entry.get("kind") == "field":
            values = {
                (ended.literal_kind, ended.value)
                if (ended := producer.ended_at) is not None
                and ended.kind == LITERAL
                and ended.literal_kind in (NUMBER, STRING)
                and not ended.inexact
                else None
                for producer, _ in producer_paths(index, made, slot, PRODUCER)
            }
            if len(values) == 1 and (read := values.pop()) is not None:
                entry = {"kind": read[0], "value": read[1], "keyword": entry.get("keyword")}
        written.append(entry)
    return written


def _unread(index: ValueIndex, site: Mapping[str, Any], slot: int) -> _Schedule:
    """No kind and no expression. Where a call of this method made the argument, it is named."""
    source = site["arguments"][slot].get("source")
    caller = str(site["caller"])
    ordinals = (
        index.edges.producers.get((caller, int(str(source))), ()) if source is not None else ()
    )
    made = index.calls.sites.get((caller, min(ordinals))) if ordinals else None
    if made is None or not made.get("owner"):
        return None, None, None, _PARTIAL if made is None else _UNRESOLVED
    symbol = method_descriptor(
        str(made["owner"]), str(made["name"]), str(made.get("descriptor") or "()")
    )
    return None, None, symbol, _UNRESOLVED


def _handlers(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    words: ScheduledCallWords,
    reader: Any,
) -> Iterator[tuple[str, Trail]]:
    """The functions the signature argument stands for: the view call that made it, then that
    call's receiver; or the task handed over itself (Celery reads its name)."""
    for producer, path in producer_paths(index, site, slot, reader):
        if producer.caller is None or producer.ordinal is None:
            continue
        view = index.calls.sites[(producer.caller, producer.ordinal)]
        if view.get("receiver") is None:
            continue
        for function, trail in sent_functions(index, view, set(words.views), set()):
            if (both := combine(path.trail, trail)) is not None:
                yield function, both
    for producer, path in producer_paths(index, site, slot, PRODUCER_CALLED_OBJECT):
        ended = producer.ended_at
        if ended is not None and (task := called_function(ended)) is not None:
            yield task, path.trail


def _names(
    index: ValueIndex, site: Mapping[str, Any], call: ScheduleCall
) -> Iterator[tuple[str | None, Trail]]:
    """The entry's name: `""` where the call writes none, NULL where it is not read."""
    slot = argument_slot(site["arguments"] or [], call.name)
    if slot is None:
        yield "", ()
        return
    if slot == UNPACKED_SLOT:
        yield None, ()
        return
    for producer, path in producer_paths(index, site, slot, PRODUCER):
        ended = producer.ended_at
        name = None
        if ended is not None and ended.kind == LITERAL and ended.literal_kind == STRING:
            name = str(ended.value)
        yield name, path.trail


ENGINE = Engine(style="scheduled_call", read=words_of, derive=run, mints_endpoints=never)
