"""Derives the endpoint rows of one reading of a chain."""

from dataclasses import replace
from itertools import product
from typing import Any

from sextant.application.resolve.engines.fluent.answering import _answering, _answering_symbol
from sextant.application.resolve.engines.fluent.class_views import _class_view, _with_tail
from sextant.application.resolve.engines.fluent.columns import _read_columns
from sextant.application.resolve.engines.fluent.context import (
    _Candidate,
    _DeriveContext,
    _Judged,
    _Kept,
)
from sextant.application.resolve.engines.fluent.handlers import _handler_paths
from sextant.application.resolve.engines.fluent.parameters import _row_parameters
from sextant.application.resolve.engines.fluent.parts import _ORDER, PATH_TAIL
from sextant.application.resolve.engines.fluent.request_flow import _wrapper_methods
from sextant.application.resolve.engines.fluent.responses import _handler_response
from sextant.application.resolve.engines.fluent.route_order import _order_of, _placed
from sextant.application.resolve.engines.fluent.side_rows import (
    _edge,
    _existence,
    _host_entries,
    _metadata_row,
    _recipe_roots,
    _registered,
    _registered_at,
)
from sextant.application.resolve.engines.fluent.verbs import (
    _narrowed_verbs,
    _root_method_kind,
    _verb_of,
)
from sextant.application.resolve.registration_conditions import Existence
from sextant.application.resolve.shapes.arguments import (
    QUERY_KIND,
    _capture_resolved,
    _string_value,
    query_entries,
)
from sextant.application.resolve.shapes.chains import (
    _COLLECTED,
    _DIRECTION,
    _LINK_SENDER,
    _READS_LINK,
    HANDLER_THROUGH,
    NARROWED_BY,
    ChainEnd,
    _site_key,
)
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EMPTY_PATH,
    SINGLE_SLASH,
    UNROOTED_PATH,
    file_not_read,
    file_refusal,
    is_unrooted,
)
from sextant.application.resolve.shapes.mounts import file_unread_prefix, weaker
from sextant.application.resolve.shapes.pass_through import ANSWERS, UNREADABLE, file_unread
from sextant.application.resolve.values import NON_ENUMERABLE
from sextant.domain.closed_sets import PATH_KIND_PATTERN, Resolution
from sextant.domain.paths import canonical_http_path, serves_urls

# The `read_by` end of the channel edge (spec 2026-09-21 §3b). The names the channel
# index already holds under it are read for the bean fold's name rung by
# `beans.known_channels`.
_READ_BY = "read_by"
# The edge's third role (§3b's reserved slot), and its first writer (fix round
# 1, finding 3): a `channel_link` captured AFTER a handler is that handler's
# OUTPUT channel, not the wire's feed.
_SENDS_TO = "sends_to"


def _derive_captured(
    end: ChainEnd,
    captures: dict[str, Any],
    context: "_DeriveContext",
    answered: "_Judged | None" = None,
) -> None:
    """`_derive`'s row for one reading of the chain's captures; `answered`, the handler where
    the captures were read for one method of a class (`_class_view`)."""
    # Spec 2026-09-21 §4: the root's own direction where it declared one,
    # the catalog's otherwise — read once, because every column and key
    # below that names a direction names this one.
    direction = captures.get(_DIRECTION, context.catalog.direction)
    # A handler that is a class below the catalog's `supertype` (`HANDLER_THROUGH`): one row per
    # method of the class's dispatch table.
    view = (
        _class_view(captures, context)
        if HANDLER_THROUGH in captures and direction == "inbound" and answered is None
        else None
    )
    if isinstance(view, list):
        # A registration that names one method of the class's table (`add_get('/x', View)`)
        # serves that method's row alone. A method text the table has no row for narrows
        # nothing (aiohttp's `*`, every method).
        written = captures.get("http_method")
        named = (
            _verb_of(written, context)
            if written is not None and not isinstance(written, tuple)
            else None
        )
        if named is not None and any(f.get("http_method") == named.upper() for f, _, _ in view):
            view = [each for each in view if each[0].get("http_method") == named.upper()]
        for filled, handled, inexact in view:
            _derive_captured(
                replace(end, inexact=True) if inexact else end, filled, context, handled
            )
        return
    # A module wrapper that hands the request to the handler for some methods only: one row
    # for each of those methods, the handler's; and one any-method row naming the wrapper,
    # which answers the other methods itself, in a way not read (`_wrapper_methods`).
    wrapped = (
        _wrapper_methods(captures, context)
        if answered is None
        and view is None
        and direction == "inbound"
        and "http_method" not in captures
        and context.verbless_serves is not None
        and not (
            NARROWED_BY in captures
            and _narrowed_verbs(
                captures.get("handler"),
                captures[NARROWED_BY],
                context,
                _handler_paths(captures.get("handler"), context),
            )[0]
            is not None
        )
        else None
    )
    if wrapped is not None:
        for method in wrapped[1]:
            _derive_captured(end, {**captures, "http_method": method}, context)
        _derive_captured(
            replace(end, inexact=True), captures, context, _Judged(wrapped[0], ANSWERS)
        )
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
    # (`from("a").channel("b").handle(h)`, `_READS_LINK`) reads the LINKED
    # channel, M4's rule under `channel_source` too: the framework subscribes
    # `h` to `b`, and `a → b` is the bridge the boundary states — so the edge
    # is `read_by(b, h)` and nothing is written for the source. A link before
    # the handler that could not be read (`channel(<spec>)`, residual fix)
    # is the same bridge to a channel nobody can name: nothing is written,
    # and never `read_by(a, h)` in its place. A link AFTER the handler
    # (`_LINK_SENDER`) is that handler's output, `sends_to`, the wire
    # branch's own edge written here too.
    # Spec §3b: the chain's handlers run in order until one does not pass the request on; that
    # one names the row. None where every one passes on: middleware, no row.
    answering = (
        answered
        if answered is not None
        else view
        if view is not None
        else _answering(captures.get("handler"), context)
    )
    last_handler = answering.symbol if answering is not None else None
    reads_link = _READS_LINK in captures
    read = _string_value(captures[_READS_LINK]) if reads_link else None
    sourced = "channel_source" in captures
    source = _string_value(captures.get("channel_source")) if sourced else None
    if sourced:
        if "channel" in captures:
            direction = "outbound"
        else:
            if not reads_link:
                read = source
            if read is not None and last_handler is not None:
                context.bindings.append(
                    _edge(_READ_BY, read, last_handler, context, "inbound", protocol=None)
                )
            sender = (
                _answering_symbol(captures[_LINK_SENDER], context)
                if _LINK_SENDER in captures
                else None
            )
            sent = _string_value(captures.get("channel_link"))
            if sent is not None and sender is not None:
                context.bindings.append(_edge(_SENDS_TO, sent, sender, context, "inbound"))
            return
    columns = _read_columns(end, captures, context, direction, answering, last_handler, reads_link)
    if columns is None:
        return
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
            existing[(id(prefix), under)] = _existence(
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
            # DR-6: a path the framework refuses is recorded and never reaches the
            # canonicaliser, whose leading-slash repair would serve an address the
            # framework does not. The framework looks at the first character alone, so a
            # partly read path is refused too where that character was read (`"bad" + id`);
            # one whose first piece is unread (`prefix + "/x"`) is undecided and keeps
            # today's behaviour (`inbound_routes.is_unrooted`).
            if (
                context.refuses_unrooted
                and direction == "inbound"
                and context.refusals is not None
                and url_resolution in (str(Resolution.RESOLVED), str(Resolution.PARTIAL))
                # A pattern is never checked: Vert.x skips `checkPath` for a regex route.
                and path_kind != PATH_KIND_PATTERN
                # A join that supplies the slash (`single_slash`) roots a path behind a prefix.
                and not (
                    prefix.text is not None
                    and context.catalog.matches.get("path_join") == SINGLE_SLASH
                )
                and is_unrooted(path, url_resolution == str(Resolution.RESOLVED))
            ):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=columns.refused_verb,
                    method_kind=_root_method_kind(columns.end, context),
                    path=path,
                    reason=UNROOTED_PATH,
                    caller=context.caller,
                    handler=columns.handler,
                )
                continue
            # A framework joining by plain concatenation serves the path as written
            # (`path_join: concatenate`, ruling R23; `single_slash`, D02): nothing is cleaned.
            if context.catalog.matches.get("path_join") not in (CONCATENATE, SINGLE_SLASH):
                path = canonical_http_path(path, path_kind)
        # A route the framework does not serve derives nothing — below a refusal, which the
        # framework raises when the route is made, before any `disable()` could run.
        if not columns.serving:
            continue
        # Every handler passes the request on (spec §3b): middleware serves nothing of its own.
        # Below a refusal too, which the framework raises before any handler runs.
        if answering is None:
            continue
        # **The query string is not part of the address** (`OI-151`), and it comes off HERE —
        # after the canonicaliser and before the dedup key below, which is built from the
        # path and must be built from the one the row publishes. `single_call` makes the same
        # call at the same point in its own loop; one function answers for both, which is
        # `OI-144`'s lesson about two engines and one piece of evidence.
        # A pattern's `?` is a quantifier, not a query string: it keeps every character.
        path, query = (path, ()) if path_kind == PATH_KIND_PATTERN else query_entries(path)
        # The mount's prefix goes in front of the address the route itself named and the
        # framework accepted (spec §3c), at the weaker of the two words.
        if path is not None and PATH_TAIL in captures:
            path = _with_tail(path, *captures[PATH_TAIL])
        if context.mounts is not None and path is not None:
            # A route expression's own text behind a prefix drops its leading `^`, as the
            # framework's route text does (probe: `_join_route('a/', '^in$')` is `a/in$`).
            if prefix.text and (peer, path, url_resolution) in columns.expression_kinds:
                path = path.removeprefix("^")
            path = context.mounts.joined(prefix, path, path_kind == PATH_KIND_PATTERN)
            # A mount with an empty prefix of a route whose path below it is empty too is one
            # the framework refuses (`empty_path`, plan 2026-11-08 N7): no row, the refusal
            # filed. Decided only on a route path read whole.
            if (
                context.refusals is not None
                and url_resolution == str(Resolution.RESOLVED)
                and any(not path[offset:] for offset in prefix.empty_after)
            ):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=columns.method_kind,
                    path=path,
                    reason=EMPTY_PATH,
                    caller=context.caller,
                    handler=columns.handler,
                )
                continue
            url_resolution = weaker(url_resolution, prefix.resolution)
            # A prefix not read whole says where it was not read (`mount_prefix`), filed for
            # the rows the run keeps, by the path the row publishes (`path_prefix` included).
            if prefix.unread and context.unread_prefixes is not None:
                file_unread_prefix(
                    context.unread_prefixes,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=columns.method_kind,
                    path=(
                        path
                        if context.path_prefix is None
                        or direction != "inbound"
                        or path_kind == PATH_KIND_PATTERN
                        else context.path_prefix + path
                    ),
                    path_kind=path_kind,
                    prefix=prefix,
                    caller=context.caller,
                )
        # The catalog's own literal goes in front of everything, mounts included; a pattern
        # is published verbatim (`url_is: pattern`).
        if (
            context.path_prefix is not None
            and path is not None
            and direction == "inbound"
            and path_kind != PATH_KIND_PATTERN
        ):
            path = context.path_prefix + path
        # Checkpoint ruling I1, folded in from single_call: a capture that
        # WAS reached but which the scanner could not read drops the row's
        # resolution; a capture never reached at all is simply not part of
        # this chain's declaration and cannot fail it. Presence of the key
        # is what separates the two — a reached step always writes its
        # declared field, even when the slot it addresses is empty (I4), so
        # `None` under a key that exists is a read failure while an absent
        # key is no claim at all. `verb is not None or verbless` is
        # single_call's own rule (`_verb_of` callers): the missing verb
        # narrows a verbless row's resolution only when a verb was declared
        # but unreadable, never when none was ever declared at all — "this
        # method calls something over a channel" stays true and useful on
        # its own.
        # **THE ROW CARRIES THE ADDRESS'S OWN WORD**, which is `single_call`'s rule
        # verbatim (`engines/single_call.py`, spec 2026-10-18 §5) and the other half of
        # `OI-144`. Recomputing `resolved`/`unresolved` from it threw away the third word
        # the address reader can answer: `partial`, for an address the walk assembled and
        # read part of. Measured on `fixtures/orders-fluentaddress`: the path reached this
        # line as `<host>/owners` with `partial` beside it, and the row published the path
        # at `unresolved` — denying the half that WAS read, one engine disagreeing with the
        # other about one piece of evidence.
        #
        # I1's rule is untouched and is the other half of the condition: every declared
        # capture must still have read, so `partial` is a statement about the ADDRESS and
        # never a licence for an unread body.
        # What the handler's parameters demand of a request on THIS row's path (N3, N4), and the
        # body among them: read per row, since a path variable a prefix adds is the path's.
        row_request_shape = columns.request_shape
        parameter_entries: list[dict[str, Any]] = []
        recipes: tuple[str, ...] = ()
        if (
            context.parameter_rules is not None
            and direction == "inbound"
            and columns.handler is not None
        ):
            refused_by, row_request_shape, parameter_entries, recipes = _row_parameters(
                columns.handler,
                verb,
                path,
                url_resolution,
                context.parameter_rules,
                context,
                captures.get("dependencies"),
                prefix,
            )
            # A refused route is never published, whether or not this run files questions.
            if refused_by is not None:
                if context.refusals is not None:
                    file_refusal(
                        context.refusals,
                        protocol=context.catalog.protocol,
                        method=verb,
                        method_kind=columns.method_kind,
                        path=path,
                        reason=refused_by,
                        caller=context.caller,
                        handler=columns.handler,
                    )
                continue
        captures_read = (
            (verb is not None or columns.verbless)
            # What the captures PRODUCED, the `single_call` change one engine along
            # (`OI-77`, W43's review): a body capture that filled its column did not fail.
            and _capture_resolved("body" in captures, columns.body_argument, columns.request_shape)
            and columns.response.read
        )
        resolution = (
            url_resolution
            if captures_read and url_resolution != str(Resolution.UNRESOLVED)
            else str(Resolution.UNRESOLVED)
        )
        # N9: a response read from the handler that names no one type leaves the row's address
        # read and its response not, so the row is no surer than `partial`.
        if not columns.response.whole and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        # A handler not readable here (spec §3b): its identity is read, whether it passes the
        # request on is decided in code this analysis does not read, so the row is `partial`
        # and a `handler_pass_through` question names that code.
        # A chain the walk back reached on an inexact path (spec 2026-11-02 rule 9, review 3
        # re-review M-B) is kept, never surer than `partial`.
        if columns.end.inexact and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        read_resolution = resolution
        unreadable = answering.outcome == UNREADABLE
        if unreadable and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        # An inbound row of a catalog declaring `passes_on` is held back (`_settle`): which of
        # the routes on its verb and path answers is decided once every chain is read, and the
        # dedup key below is applied there, among the routes that answer.
        ranked = (
            context.candidates is not None
            and direction == "inbound"
            and path is not None
            and (verb is not None or columns.verbless)
        )
        # Through `_metadata_row` like every other entry this engine writes, so the value is
        # masked by the same redactor on the same rule — a query parameter named
        # `access_token` is exactly the shape that matters.
        entries = [
            *(
                _metadata_row(entry, context, direction, verb, path)
                for entry in captures.get(_COLLECTED) or ()
            ),
            *(
                _metadata_row(
                    {
                        "kind": QUERY_KIND,
                        "name": {"kind": "string", "value": name},
                        "value": None if value is None else {"kind": "string", "value": value},
                    },
                    context,
                    direction,
                    verb,
                    path,
                )
                for name, value in query
            ),
            *parameter_entries,
            *_host_entries(prefix, context, direction, verb, path, columns.handler),
        ]
        kept: _Kept | None = None
        if path is not None and (verb is not None or columns.verbless) and not ranked:
            # `verb or ""` — single_call's own dedup key (`_matching_method`'s
            # caller): a verbless row has no method to distinguish it by, so
            # every verbless resolved identity collapses to `(protocol,
            # direction, "", path)`, deduping on `(protocol, direction, path)`
            # alone exactly as the brief requires; a verbed row's own `verb` is
            # always a non-empty string, so this is unchanged for every shipped
            # fluent catalog (okhttp/webclient/restclient), none of which is
            # verbless.
            #
            # **`caller` and `peer` ARE in the key** (F5 §6.1 rule 1, W27 fix), and this
            # comment used to say the opposite — "outbound producer rows collapse across
            # callers on wire identity alone". They should not. Measured on a two-caller
            # probe: two hosts and one path derived ONE row with the second caller gone —
            # no row, no peer, no gap, no question. That is RC-5, comparing identity
            # without `peer`, which W27 removed from the inbound/outbound merge and left
            # standing here.
            #
            # "Collapse only within one caller, where both sides are observable" (§6.1):
            # one method calling one target twice is still one row, because caller and
            # peer are equal there.
            #
            # **An INBOUND row is keyed on what it serves instead**: `(protocol, verb,
            # path, handler)`, with no `caller` and no `peer`. The method that registered a
            # route is not part of the route's wire identity, so the same route answered by
            # the same handler, registered from two methods, is one consumer registered
            # twice; the same handler on two routes, or two handlers on one route, stay two
            # rows. A NULL handler is a valid part: two handler-less registrations of one
            # route are one row. The outbound key is unchanged.
            inbound = direction == "inbound"
            key = (
                context.catalog.protocol,
                direction,
                verb or "",
                path,
                None if inbound else context.caller,
                None if inbound else peer,
                columns.handler if inbound else None,
            )
            # **Rule 4 for rows of one identity** (review 3 re-review 2, m-2). Every column this
            # row publishes beside its identity, with its metadata: two chains equal in all of
            # it are one request, and the row keeps the more exact resolution of the two; two
            # that differ in any of it are two requests the table cannot hold apart (one row
            # per identity, its metadata keyed to it), so the one row is true of neither alone
            # and no surer than `partial`.
            published = (
                columns.handler,
                row_request_shape,
                columns.response_shape,
                columns.consumes,
                columns.produces,
                path_kind,
                columns.method_kind,
                entries,
            )
            seen = context.seen.get(key)
            _recipe_roots(
                context, (*recipes, *columns.through), verb, path, columns.method_kind, path_kind
            )
            if seen is not None:
                seen.merged(published, resolution)
                _registered(context, seen.rows, alternatives)
                continue
            kept = _Kept(published)
            context.seen[key] = kept
        elif not ranked:
            # **One call gives one row** (ruled by the user 2026-11-05). A row the key above
            # does not hold (no path, or a verb not read) is not merged with another call's row
            # that reads the same: two requests whose address is not read are two rows. The
            # paths of ONE chain (rule 9) are one request, so the key is the call itself (its
            # root, its terminal, the call that sends it) with what identifies a row (verb,
            # path, caller, peer) and the channels its edges name, so no edge is dropped.
            # Paths that differ only in a published part (a body, a header) are one `partial`
            # row, the rule for rows of one identity above (round 4, ruled by the user
            # 2026-11-03); a verb or an address read on a branch stays a row of its own.
            one_call = (
                _site_key(columns.end.root) if columns.end.root else None,
                None if columns.end.terminal is None else _site_key(columns.end.terminal),
                None if columns.end.sent_at is None else _site_key(columns.end.sent_at),
                context.catalog.protocol,
                direction,
                verb,
                path,
                context.caller,
                peer,
                source,
                columns.link,
                read,
            )
            published = (
                columns.handler,
                row_request_shape,
                columns.response_shape,
                columns.consumes,
                columns.produces,
                path_kind,
                columns.method_kind,
                entries,
            )
            seen = context.exact.get(one_call)
            _recipe_roots(
                context, (*recipes, *columns.through), verb, path, columns.method_kind, path_kind
            )
            if seen is not None:
                seen.merged(published, resolution)
                _registered(context, seen.rows, alternatives)
                continue
            kept = _Kept(published)
            context.exact[one_call] = kept
        metadata: list[dict[str, Any]] = [] if ranked else context.metadata
        # Below the dedup `continue` on purpose: a row the key already saw writes no second
        # copy of its own metadata either.
        metadata.extend(entries)
        if source is not None:
            # Finding 4: the channel-sourced chain reached a wire — the source
            # channel's wire end is this row, an outbound `fed_by`.
            context.bindings.append(
                _edge("fed_by", source, context.caller, context, direction, path, resolution)
            )
        # Spec 2026-09-21 §5, §0b A4: a handler folded AFTER the link —
        # `.channel("x").handle(h)` — is a READER of the linked channel, the
        # same edge a handler's own annotation writes; the join pass then
        # mints the row naming the feeder and that reader, beside any other
        # reader of the channel. The channel is the one the handler FOLLOWED
        # (`_READS_LINK`), not the chain's last link, which a `.channel("y")`
        # after the handler overwrote (`OI-115`'s shape). Only a handler the
        # chain could name and a link it could read: an unread handler is no
        # reader, and an unreadable link is a channel nobody can name.
        if direction == "inbound" and read is not None and last_handler is not None:
            context.bindings.append(
                _edge(_READ_BY, read, last_handler, context, direction, protocol=None)
            )
        if columns.link is not None and direction == "inbound" and columns.link_after_handler:
            # Finding 3: a link AFTER the handler is the handler's OUTPUT channel
            # — `sends_to`, and the row derives with that handler: the wire's
            # consumer is known, and what it hands on is a separate edge.
            if columns.handler is not None:
                context.bindings.append(
                    _edge(_SENDS_TO, columns.link, columns.handler, context, direction)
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
                _edge("fed_by", columns.link, context.caller, context, direction, path, resolution)
            )
            if direction == "inbound":
                continue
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
            "resolution": resolution,
            "evidence": "compiler",
            "catalog_id": context.catalog.id,
            "request_shape": row_request_shape,
            "response_shape": columns.response_shape,
            "consumes": columns.consumes,
            "produces": columns.produces,
            "path_kind": path_kind if path is not None else None,
            "method_kind": columns.method_kind,
        }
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
            at = _registered_at(columns.end)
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
        # Dispatch that can run several bodies (`_Judged.alternatives`) is the narrowed case
        # several handlers on one route already are: one row per answering body, each judged
        # on its own, `narrowed` among them (`_settle`). The route's metadata goes with the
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
                    own = _handler_response(variant, context.response_fallback, context)
                    variant_row["response_shape"] = own.shape
                    if not own.whole and variant_resolution == str(Resolution.RESOLVED):
                        variant_row["resolution"] = str(Resolution.PARTIAL)
            variant_unread = variant.unread if variant.outcome == UNREADABLE else None
            _registered(context, [variant_row], alternatives)
            if ranked and context.candidates is not None:
                context.candidates.append(
                    _Candidate(
                        row=variant_row,
                        metadata=metadata if position == 0 else [],
                        registered=_registered_at(columns.end),
                        unread=variant_unread,
                        places=_placed(
                            prefix, _registered_at(columns.end), _order_of(captures.get(_ORDER))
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
