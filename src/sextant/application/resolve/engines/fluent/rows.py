"""Derives the endpoint rows of one reading of a chain."""

from dataclasses import replace
from itertools import product
from typing import Any

from sextant.application.resolve.engines.fluent.answering import answering_of, answering_symbol
from sextant.application.resolve.engines.fluent.class_views import class_view
from sextant.application.resolve.engines.fluent.columns import ChainColumns, read_columns
from sextant.application.resolve.engines.fluent.context import (
    Candidate,
    DeriveContext,
    Judged,
    Kept,
)
from sextant.application.resolve.engines.fluent.handlers import handler_paths_of
from sextant.application.resolve.engines.fluent.identities import kept_row
from sextant.application.resolve.engines.fluent.parts import ORDER
from sextant.application.resolve.engines.fluent.request_flow import wrapper_methods
from sextant.application.resolve.engines.fluent.responses import handler_response
from sextant.application.resolve.engines.fluent.route_order import order_of, placed
from sextant.application.resolve.engines.fluent.row_parts import row_parts
from sextant.application.resolve.engines.fluent.served_paths import accepted_path, served_path
from sextant.application.resolve.engines.fluent.side_rows import (
    edge,
    existence_of,
    recipe_roots,
    registered,
    registered_at,
)
from sextant.application.resolve.engines.fluent.verbs import captured_verb, narrowed_verbs
from sextant.application.resolve.rules.registration_conditions import Existence
from sextant.application.resolve.shapes.arguments import string_value
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_words import (
    DIRECTION,
    HANDLER_THROUGH,
    LINK_SENDER,
    NARROWED_BY,
    READS_LINK,
)
from sextant.application.resolve.shapes.inbound_routes import file_not_read
from sextant.application.resolve.shapes.mount_places import Prefix
from sextant.application.resolve.shapes.pass_through import ANSWERS, UNREADABLE, file_unread
from sextant.application.resolve.values import NON_ENUMERABLE
from sextant.domain.closed_sets import Resolution
from sextant.domain.paths import serves_urls

# The `read_by` end of the channel edge (spec 2026-09-21 §3b). The names the channel
# index already holds under it are read for the bean fold's name rung by
# `beans.known_channels`.
_READ_BY = "read_by"
# The edge's third role (§3b's reserved slot), and its first writer (fix round
# 1, finding 3): a `channel_link` captured AFTER a handler is that handler's
# OUTPUT channel, not the wire's feed.
_SENDS_TO = "sends_to"


def derive_captured(
    end: ChainEnd,
    captures: dict[str, Any],
    context: "DeriveContext",
    answered: "Judged | None" = None,
) -> None:
    """`derive`'s row for one reading of the chain's captures; `answered`, the handler where
    the captures were read for one method of a class (`class_view`)."""
    # Spec 2026-09-21 §4: the root's own direction where it declared one,
    # the catalog's otherwise — read once, because every column and key
    # below that names a direction names this one.
    direction = captures.get(DIRECTION, context.catalog.direction)
    # A handler that is a class below the catalog's `supertype` (`HANDLER_THROUGH`): one row per
    # method of the class's dispatch table.
    view = (
        class_view(captures, context)
        if HANDLER_THROUGH in captures and direction == "inbound" and answered is None
        else None
    )
    if isinstance(view, list):
        # A registration that names one method of the class's table (`add_get('/x', View)`)
        # serves that method's row alone. A method text the table has no row for narrows
        # nothing (aiohttp's `*`, every method).
        written = captures.get("http_method")
        named = (
            captured_verb(written, context)
            if written is not None and not isinstance(written, tuple)
            else None
        )
        if named is not None and any(f.get("http_method") == named.upper() for f, _, _ in view):
            view = [each for each in view if each[0].get("http_method") == named.upper()]
        for filled, handled, inexact in view:
            derive_captured(
                replace(end, inexact=True) if inexact else end, filled, context, handled
            )
        return
    # A module wrapper that hands the request to the handler for some methods only: one row
    # for each of those methods, the handler's; and one any-method row naming the wrapper,
    # which answers the other methods itself, in a way not read (`wrapper_methods`).
    wrapped = (
        wrapper_methods(captures, context)
        if answered is None
        and view is None
        and direction == "inbound"
        and "http_method" not in captures
        and context.verbless_serves is not None
        and not (
            NARROWED_BY in captures
            and narrowed_verbs(
                captures.get("handler"),
                captures[NARROWED_BY],
                context,
                handler_paths_of(captures.get("handler"), context),
            )[0]
            is not None
        )
        else None
    )
    if wrapped is not None:
        for method in wrapped[1]:
            derive_captured(end, {**captures, "http_method": method}, context)
        derive_captured(replace(end, inexact=True), captures, context, Judged(wrapped[0], ANSWERS))
        return
    # The consumer the chain captured, whatever the direction (read on the row
    # for an inbound one alone, below); and — fix round 1, finding 4 — a
    # channel-sourced chain (`from("ch")…`, spec §5), whose row is decided by
    # what it captured: a WIRE (a sink's `topic`, a composed exchange/routing
    # key) makes it the OUTBOUND row, `caller` the flow method, with an
    # outbound `fed_by` for the source channel (§3b: the channel's wire end
    # is known, so the question is not asked); a handler and no wire makes it
    # the source channel's READER — `read_by`, no row (§5: "a channel-sourced
    # flow with an inline handler is a channel consumer, not a wire"); neither
    # says nothing about any wire (a bridge, `from("a").channel("b")` — the
    # stated boundary). A source whose name could not be read consumes an
    # unknown channel: its wire still derives (no edge to write), its handler
    # reads nothing nameable. A handler folded AFTER a link the chain holds
    # (`from("a").channel("b").handle(h)`, `READS_LINK`) reads the LINKED
    # channel, M4's rule under `channel_source` too: the framework subscribes
    # `h` to `b`, and `a → b` is the bridge the boundary states — so the edge
    # is `read_by(b, h)` and nothing is written for the source. A link before
    # the handler that could not be read (`channel(<spec>)`, residual fix)
    # is the same bridge to a channel nobody can name: nothing is written,
    # and never `read_by(a, h)` in its place. A link AFTER the handler
    # (`LINK_SENDER`) is that handler's output, `sends_to`, the wire
    # branch's own edge written here too.
    # Spec §3b: the chain's handlers run in order until one does not pass the request on; that
    # one names the row. None where every one passes on: middleware, no row.
    answering = (
        answered
        if answered is not None
        else view
        if view is not None
        else answering_of(captures.get("handler"), context)
    )
    last_handler = answering.symbol if answering is not None else None
    reads_link = READS_LINK in captures
    read = string_value(captures[READS_LINK]) if reads_link else None
    sourced = "channel_source" in captures
    source = string_value(captures.get("channel_source")) if sourced else None
    if sourced:
        if "channel" in captures:
            direction = "outbound"
        else:
            if not reads_link:
                read = source
            if read is not None and last_handler is not None:
                context.bindings.append(
                    edge(_READ_BY, read, last_handler, context, "inbound", protocol=None)
                )
            sender = (
                answering_symbol(captures[LINK_SENDER], context)
                if LINK_SENDER in captures
                else None
            )
            sent = string_value(captures.get("channel_link"))
            if sent is not None and sender is not None:
                context.bindings.append(edge(_SENDS_TO, sent, sender, context, "inbound"))
            return
    columns = read_columns(end, captures, context, direction, answering, last_handler, reads_link)
    if columns is None:
        return
    _derive_rows(captures, context, direction, answering, last_handler, read, source, columns)


def _derive_rows(
    captures: dict[str, Any],
    context: "DeriveContext",
    direction: str,
    answering: "Judged | None",
    last_handler: str | None,
    read: str | None,
    source: str | None,
    columns: ChainColumns,
) -> None:
    """The rows of one reading of the chain: one per verb, destination and prefix that the
    framework serves."""
    # OI-368: where the calls making the row run, per prefix (the includes and mounts it is
    # served through), read once per prefix.
    existing: dict[tuple[int, Any], Existence | None] = {}
    for verb, (peer, path, url_resolution), prefix in product(
        columns.verbs, columns.destinations, columns.prefixes
    ):
        path_kind = columns.expression_kinds.get(
            (peer, path, url_resolution), columns.declared_path_kind
        )
        # An address nobody read takes no prefix: one row for it, not one per prefix.
        if path is None and prefix is not columns.prefixes[0]:
            continue
        under = tuple(
            dict.fromkeys(
                (*one, *other)
                for one in columns.verb_writes.get(verb, ((),))
                for other in columns.url_writes.get((peer, path, url_resolution), ((),))
            )
        )
        if (id(prefix), under) not in existing:
            existing[(id(prefix), under)] = existence_of(
                columns.end, prefix, direction, context, under
            )
        alternatives = existing[(id(prefix), under)]
        # A test decided false on every path the row's calls run on: they register nothing
        # (ruling R2 of 2026-11-25), as calls under `if False:` do.
        if alternatives is not None and not alternatives.tied:
            continue
        # 2O design §8, folded in from single_call: identity is the URL the
        # framework serves, canonicalized before the dedup key below is built
        # from it (`domain/paths.py`). Inert for every fluent catalog shipped
        # today, all of which are outbound — R8's exclusion, stated here
        # rather than left implicit, because a future inbound fluent catalog
        # would need it and would otherwise have to rediscover it.
        if path is not None and serves_urls(context.catalog.protocol, direction):
            path = accepted_path(
                path,
                url_resolution,
                path_kind,
                prefix,
                columns.refused_verb,
                columns.end,
                columns.handler,
                context,
                direction,
            )
            if path is None:
                continue
        # A route the framework does not serve derives nothing — below a refusal, which the
        # framework raises when the route is made, before any `disable()` could run.
        if not columns.serving:
            continue
        # Every handler passes the request on (spec §3b): middleware serves nothing of its own.
        # Below a refusal too, which the framework raises before any handler runs.
        if answering is None:
            continue
        served = served_path(
            path,
            peer=peer,
            url_resolution=url_resolution,
            path_kind=path_kind,
            verb=verb,
            prefix=prefix,
            captures=captures,
            context=context,
            direction=direction,
            columns=columns,
        )
        if served is None:
            continue
        path, query, url_resolution = served
        _derive_row(
            captures,
            context,
            direction=direction,
            answering=answering,
            last_handler=last_handler,
            read=read,
            source=source,
            columns=columns,
            verb=verb,
            peer=peer,
            path=path,
            url_resolution=url_resolution,
            query=query,
            prefix=prefix,
            path_kind=path_kind,
            alternatives=alternatives,
        )


def _derive_row(
    captures: dict[str, Any],
    context: "DeriveContext",
    *,
    direction: str,
    answering: "Judged",
    last_handler: str | None,
    read: str | None,
    source: str | None,
    columns: ChainColumns,
    verb: str | None,
    peer: str | None,
    path: str | None,
    url_resolution: str,
    query: tuple[tuple[str, str | None], ...],
    prefix: Prefix,
    path_kind: str | None,
    alternatives: Existence | None,
) -> None:
    """One row of the chain, on the path the framework serves it at: merged into an earlier row
    of its identity, or written with its edges and its metadata."""
    parts = row_parts(
        columns,
        captures,
        context,
        direction,
        answering,
        verb,
        path,
        url_resolution,
        query,
        prefix,
    )
    if parts is None:
        return
    # Every row not held back writes the `roots` rows of its recipes (N11), a merged one too.
    if not parts.ranked:
        recipe_roots(
            context, (*parts.recipes, *columns.through), verb, path, columns.method_kind, path_kind
        )
    merged, kept = kept_row(
        context,
        direction=direction,
        columns=columns,
        verb=verb,
        path=path,
        peer=peer,
        path_kind=path_kind,
        row_request_shape=parts.request_shape,
        entries=parts.entries,
        resolution=parts.resolution,
        alternatives=alternatives,
        ranked=parts.ranked,
        source=source,
        read=read,
    )
    if merged:
        return
    metadata: list[dict[str, Any]] = [] if parts.ranked else context.metadata
    # After the dedup (`identities.kept_row`'s `return`) on purpose: a row the key already saw
    # writes no second copy of its own metadata either.
    metadata.extend(parts.entries)
    if not _write_edges(
        context, direction, columns, last_handler, read, source, path, parts.resolution
    ):
        return
    row = {
        "protocol": context.catalog.protocol,
        "direction": direction,
        # Not `str(verb)`: a verbless chain's `verb` is genuinely None
        # (no root ever declared `http_method`), and `str(None)` would
        # write the literal text "None" into a column NULL is supposed
        # to mean "no verb" — single_call's own `method: verb` (never
        # stringified) is the same answer for the same reason.
        "method": verb,
        "path": path,
        "handler": columns.handler,
        "caller": context.caller,
        "peer": peer,
        "handler_signature": None,
        "resolution": parts.resolution,
        "evidence": "compiler",
        "catalog_id": context.catalog.id,
        "request_shape": parts.request_shape,
        "response_shape": columns.response_shape,
        "consumes": columns.consumes,
        "produces": columns.produces,
        "path_kind": path_kind if path is not None else None,
        "method_kind": columns.method_kind,
    }
    _file_unread_columns(context, direction, columns, verb, path, row)
    _write_variants(
        captures,
        context,
        answering=answering,
        columns=columns,
        row=row,
        read_resolution=parts.read_resolution,
        ranked=parts.ranked,
        metadata=metadata,
        prefix=prefix,
        alternatives=alternatives,
        kept=kept,
    )


def _write_edges(
    context: "DeriveContext",
    direction: str,
    columns: ChainColumns,
    last_handler: str | None,
    read: str | None,
    source: str | None,
    path: str | None,
    resolution: str,
) -> bool:
    """Writes the channel edges one row's chain names; False where the chain's `fed_by` edge
    stands in for an inbound row, which then derives nothing."""
    if source is not None:
        # Finding 4: the channel-sourced chain reached a wire — the source
        # channel's wire end is this row, an outbound `fed_by`.
        context.bindings.append(
            edge("fed_by", source, context.caller, context, direction, path, resolution)
        )
    # Spec 2026-09-21 §5, §0b A4: a handler folded AFTER the link —
    # `.channel("x").handle(h)` — is a READER of the linked channel, the
    # same edge a handler's own annotation writes; the join pass then
    # mints the row naming the feeder and that reader, beside any other
    # reader of the channel. The channel is the one the handler FOLLOWED
    # (`READS_LINK`), not the chain's last link, which a `.channel("y")`
    # after the handler overwrote (`OI-115`'s shape). Only a handler the
    # chain could name and a link it could read: an unread handler is no
    # reader, and an unreadable link is a channel nobody can name.
    if direction == "inbound" and read is not None and last_handler is not None:
        context.bindings.append(
            edge(_READ_BY, read, last_handler, context, direction, protocol=None)
        )
    if columns.link is not None and direction == "inbound" and columns.link_after_handler:
        # Finding 3: a link AFTER the handler is the handler's OUTPUT channel
        # — `sends_to`, and the row derives with that handler: the wire's
        # consumer is known, and what it hands on is a separate edge.
        if columns.handler is not None:
            context.bindings.append(
                edge(_SENDS_TO, columns.link, columns.handler, context, direction)
            )
    elif columns.link is not None:
        # Spec 2026-09-21 §3b: the `fed_by` edge — the wire this chain read,
        # the constructing method, the registration's direction. An inbound
        # chain writes the edge INSTEAD of its row (the plan's ruling: the
        # join pass owns rows for linked registrations, so a linked adapter
        # is never counted twice — and `call_endpoints`' guard would refuse
        # the minted row, handler and all, behind a chain row with the same
        # identity); an outbound one writes both, its edge existing so that
        # `config_join.gaps` stops asking who feeds the channel. The row's
        # own `resolution` travels with it: the edge stands in for the row.
        context.bindings.append(
            edge("fed_by", columns.link, context.caller, context, direction, path, resolution)
        )
        if direction == "inbound":
            return False
    return True


def _file_unread_columns(
    context: "DeriveContext",
    direction: str,
    columns: ChainColumns,
    verb: str | None,
    path: str | None,
    row: dict[str, Any],
) -> None:
    """Files why a column of one inbound row was not read, where nothing on the row says it."""
    # A column not read says why where nothing on the row does (`not_read`, ruled
    # 2026-11-25): the doubt of an any-method row, and a path not read of a registration
    # in a loop, whose values no rule lists.
    if direction == "inbound" and context.not_read is not None:
        if columns.doubt is not None and verb is None:
            file_not_read(
                context.not_read,
                row,
                column="method",
                reason=columns.doubt[0],
                at=columns.doubt[1],
                ordinal=columns.doubt[2],
            )
        at = registered_at(columns.end)
        if (
            path is None
            and context.values is not None
            and (context.values.sites.get(at) or {}).get("loop_group") is not None
        ):
            file_not_read(
                context.not_read,
                row,
                column="path",
                reason=NON_ENUMERABLE,
                at=at[0],
                ordinal=at[1],
            )


def _write_variants(
    captures: dict[str, Any],
    context: "DeriveContext",
    *,
    answering: "Judged",
    columns: ChainColumns,
    row: dict[str, Any],
    read_resolution: str,
    ranked: bool,
    metadata: list[dict[str, Any]],
    prefix: Prefix,
    alternatives: Existence | None,
    kept: Kept | None,
) -> None:
    """Writes one row per body the row's handler dispatch can run, held back for `settle`
    where the row is ranked."""
    # Dispatch that can run several bodies (`Judged.alternatives`) is the narrowed case
    # several handlers on one route already are: one row per answering body, each judged
    # on its own, `narrowed` among them (`settle`). The route's metadata goes with the
    # first, since every one is the same registration.
    variants = answering.alternatives or (answering,)
    for position, variant in enumerate(variants):
        variant_row = row
        if len(variants) > 1:
            variant_resolution = read_resolution
            if variant.outcome == UNREADABLE and variant_resolution == str(Resolution.RESOLVED):
                variant_resolution = str(Resolution.PARTIAL)
            variant_row = {**row, "handler": variant.symbol, "resolution": variant_resolution}
            if columns.from_handler and context.response_fallback is not None:
                # A response read from the handler is each body's own.
                own = handler_response(variant, context.response_fallback, context)
                variant_row["response_shape"] = own.shape
                if not own.whole and variant_resolution == str(Resolution.RESOLVED):
                    variant_row["resolution"] = str(Resolution.PARTIAL)
        variant_unread = variant.unread if variant.outcome == UNREADABLE else None
        registered(context, [variant_row], alternatives)
        if ranked and context.candidates is not None:
            context.candidates.append(
                Candidate(
                    row=variant_row,
                    metadata=metadata if position == 0 else [],
                    registered=registered_at(columns.end),
                    unread=variant_unread,
                    places=placed(
                        prefix, registered_at(columns.end), order_of(captures.get(ORDER))
                    ),
                )
            )
            continue
        if len(variants) > 1 and variant_row["resolution"] == str(Resolution.RESOLVED):
            variant_row = {**variant_row, "resolution": str(Resolution.NARROWED)}
        context.rows.append(variant_row)
        if kept is not None:
            kept.rows.append(variant_row)
        if variant_unread is not None and context.unread is not None:
            file_unread(context.unread, variant_row, variant_unread)
