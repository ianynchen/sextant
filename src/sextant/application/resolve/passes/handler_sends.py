"""A send on a handler this module serves is a hop to it (design 2026-12-21 §5c, D4).

The user's ruling: *"A service that calls its inbound endpoints is not an outbound call.
It's just a call hop that's traceable."* A framework may send to a handler through the handler
itself (`send_email.delay(data)`), so no name is read at the send: the receiver is the handler.

## The rule, all of it catalog data

An inbound catalog's `matches.handler_sends` names the `methods` that send and the `views`
that hand back another form of their receiver (`send_email.s(1).delay()`). The receiver of
each call of a method is walked as the receiver binder walks it; a path that reaches a function
which is the `handler` of one of the catalog's rows is a hop to it, keyed at the send's call
site, one per path. A receiver that reaches no such function writes nothing, so a call of the
same name on anything else stays as it is. A view is followed where the method that sends makes
it; a signature held in a field or handed in is not.

## A send by name

An outbound catalog of the same protocol names the call that sends by name (`owner`, and a
method with `channel_arg`). A name such a call is given that this module serves is a hop to
the handler; `self_calls` drops its outbound row (design 2026-12-21 §5d, D8).

## Cost (GUIDELINES §8.7)

One read of `endpoints`, and one receiver walk per call of a named method, on the value index
the run already holds; a view adds one walk of its receiver.
"""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.base.value_index import LITERAL, ValueIndex
from sextant.application.resolve.engines.single_call.words import words_of
from sextant.application.resolve.values.index_build import shared_index
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.rows import called_function
from sextant.application.resolve.values.terms import RECEIVER
from sextant.application.resolve.values.walking import PRODUCER, PRODUCER_CALLED_OBJECT
from sextant.domain.symbols import bare_descriptor


def record_handler_sends(resolve: Resolve) -> None:
    """Inserts into `hops` the sends of every catalog that declares `handler_sends`. Inserts
    only: the pipeline resets the table before its first writer, `rpc_hops`."""
    declared = {c.id: c for c in resolve.catalogs if c.handler_sends}
    if not declared:
        return
    served: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for row in resolve.workspace.query("endpoints"):
        catalog_id = str(row["catalog_id"])
        if catalog_id not in declared or str(row["direction"]) != "inbound":
            continue
        if row["handler"] is not None and row["path"] is not None:
            paths = served.setdefault(catalog_id, {})
            handler = str(row["handler"])
            paths.setdefault(bare_descriptor(handler), []).append((str(row["path"]), handler))
    if not served:
        return
    index = shared_index(resolve)
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}
    for catalog_id, handlers in served.items():
        catalog = declared[catalog_id]
        sends = catalog.handler_sends or {}
        methods, views = set(sends.get("methods", ())), set(sends.get("views", ()))
        for site in index.calls.sites.values():
            if site.get("name") not in methods or site.get("receiver") is None:
                continue
            for function in _received(index, site, views, set()):
                for path, handler in handlers.get(function, ()):
                    row = _hop(site, catalog.protocol, path, handler)
                    rows.setdefault(tuple(row.values()), row)
    for row in _sends_by_name(resolve, index, declared, served):
        rows.setdefault(tuple(row.values()), row)
    if rows:
        resolve.workspace.derive("hops_insert", rows=list(rows.values()))


def _sends_by_name(
    resolve: Resolve,
    index: ValueIndex,
    declared: Mapping[str, Catalog],
    served: Mapping[str, Mapping[str, list[tuple[str, str]]]],
) -> Iterator[dict[str, Any]]:
    """A hop for each call that names a served handler's path to send to it."""
    handlers: dict[tuple[str, str], list[str]] = {}
    for catalog_id, functions in served.items():
        for path, handler in (one for ends in functions.values() for one in ends):
            handlers.setdefault((declared[catalog_id].protocol, path), []).append(handler)
    for catalog in resolve.catalogs:
        if catalog.style != "single_call" or catalog.direction != "outbound":
            continue
        if catalog.protocol not in {protocol for protocol, _ in handlers}:
            continue
        words = words_of(catalog)
        named = {row.name: row.channel_arg for row in words.methods if row.channel_arg}
        # A call through a subclass runs the owner's method, as the engine that writes the
        # outbound row reads it (`Dispatch.heirs`).
        owners = set(words.owners)
        if index.dispatch is not None:
            owners.update(
                heir
                for owner in words.owners
                for name in named
                for heir in index.dispatch.heirs(owner, name)
            )
        for key, site in index.calls.sites.items():
            channel = named.get(str(site.get("name")))
            owner = site.get("owner") or index.calls.bound_owners.get(key)
            if channel is None or owner not in owners:
                continue
            slot = argument_slot(site["arguments"] or [], channel.reference)
            if slot is None or slot == UNPACKED_SLOT:
                continue
            for producer, _ in producer_paths(index, site, slot, PRODUCER):
                ended = producer.ended_at
                if ended is None or ended.kind != LITERAL:
                    continue
                for handler in handlers.get((catalog.protocol, str(ended.value)), ()):
                    yield _hop(site, catalog.protocol, str(ended.value), handler)


def _hop(site: Mapping[str, Any], protocol: str, path: str, handler: str) -> dict[str, Any]:
    return {
        "caller": site["caller"],
        "ordinal": site["ordinal"],
        "protocol": protocol,
        "path": path,
        "handler": handler,
        "evidence": "compiler",
    }


def _received(
    index: ValueIndex,
    site: Mapping[str, Any],
    views: set[str],
    seen: set[tuple[str, int]],
) -> Iterator[str]:
    """The functions `site`'s receiver is, through any view call it is the result of."""
    caller = str(site["caller"])
    ordinals = index.edges.producers.get((caller, int(str(site["receiver"]))), ())
    made = [index.calls.sites.get((caller, ordinal)) for ordinal in ordinals]
    viewed = [m for m in made if m and m.get("name") in views and m.get("receiver") is not None]
    for view in viewed:
        key = (caller, int(str(view["ordinal"])))
        if key not in seen:
            seen.add(key)
            yield from _received(index, view, views, seen)
    if viewed:
        return
    for producer, _ in producer_paths(index, site, RECEIVER, PRODUCER_CALLED_OBJECT):
        ended = producer.ended_at
        function = None if ended is None else called_function(ended)
        if function is not None:
            yield function


PASS = Pass(
    "record_handler_sends",
    record_handler_sends,
    after=(
        After("derive_endpoints", "a hop ends at the handler of an inbound row"),
        After("bind_receivers", "the receiver is walked on the final edges"),
        After("record_rpc_hops", "that pass empties `hops`, which both write"),
    ),
)
