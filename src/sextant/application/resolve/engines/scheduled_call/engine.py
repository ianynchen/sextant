"""`scheduled_call` engine (design 2026-12-21 §5e, D6, D9): one call registers a schedule and
its handler (`sender.add_periodic_task(30, cleanup.s(), name="x")`), written to
`scheduled_work`. The role on the JVM is Quartz's `scheduleJob(job, trigger)`.

This module claims the calls and joins what is read of each: the schedule (`schedules.py`),
the handler (`handlers.py`) and the name (`names.py`). The three of one row are read on one
path, so a helper two callers call pairs each caller's schedule with its own handler.

**Cost (GUIDELINES §8.7):** one walk for each of the three arguments of each claimed call, on
the value index the run already holds; no read at all where no call is claimed.
"""

from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import Trail
from sextant.application.resolve.engines.engine import Engine, never
from sextant.application.resolve.engines.scheduled_call.handlers import handlers_of
from sextant.application.resolve.engines.scheduled_call.names import names_of
from sextant.application.resolve.engines.scheduled_call.schedules import schedules_of
from sextant.application.resolve.engines.scheduled_call.words import (
    ScheduleCall,
    ScheduledCallWords,
    words_of,
)
from sextant.application.resolve.values.index_build import shared_index
from sextant.application.resolve.values.paths import combine
from sextant.application.resolve.values.walking import PRODUCER
from sextant.domain.symbols import bare_descriptor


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
        schedules = list(schedules_of(index, site, schedule_slot, words, stop_kinds))
        handlers: list[tuple[str | None, Trail]] = list(
            handlers_of(index, site, handler_slot, words, stop_views)
        )
        names = list(names_of(index, site, call))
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


ENGINE = Engine(style="scheduled_call", read=words_of, derive=run, mints_endpoints=never)
