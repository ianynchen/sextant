"""Merges each derived row into the earlier row of its identity."""

from typing import Any

from sextant.application.resolve.engines.fluent.columns import _ChainColumns
from sextant.application.resolve.engines.fluent.context import _DeriveContext, _Kept
from sextant.application.resolve.engines.fluent.side_rows import _recipe_roots, _registered
from sextant.application.resolve.registration_conditions import Existence
from sextant.application.resolve.shapes.chains import _site_key


def _kept_row(
    context: "_DeriveContext",
    *,
    direction: str,
    columns: _ChainColumns,
    verb: str | None,
    path: str | None,
    peer: str | None,
    path_kind: str | None,
    row_request_shape: str | None,
    entries: list[dict[str, Any]],
    recipes: tuple[str, ...],
    resolution: str,
    alternatives: Existence | None,
    ranked: bool,
    source: str | None,
    read: str | None,
) -> tuple[bool, _Kept | None]:
    """Whether an earlier row of the row's identity took it in (its resolution merged), and
    else the record that keeps the new row; None for a row held back for `_settle`."""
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
            return True, None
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
            return True, None
        kept = _Kept(published)
        context.exact[one_call] = kept
    return False, kept
