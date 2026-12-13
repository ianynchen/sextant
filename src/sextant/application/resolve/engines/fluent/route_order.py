"""Orders the held-back routes that share a verb and a path (Vert.x spec §3b)."""

from typing import Any

from sextant.application.resolve.engines.fluent.context import Candidate
from sextant.application.resolve.engines.fluent.parts import LAST
from sextant.application.resolve.shapes.mount_places import ANY_ROUTER, Place, Prefix
from sextant.application.resolve.shapes.pass_through import file_unread
from sextant.application.resolve.shapes.router_identity import same_router
from sextant.domain.closed_sets import Resolution

# An order the chain set that could not be read: it orders against nothing.
_UNREAD_ORDER = "unread"


def order_of(captured: Any) -> int | str | None:
    """The order a chain set (`order: argN` or `order: last`, last call wins): a literal
    integer, `last`, None where none was set, or `_UNREAD_ORDER` where the argument is not a
    literal."""
    if captured is None:
        return None
    if captured == LAST:
        return LAST
    if isinstance(captured, dict) and isinstance(captured.get("value"), int):
        return int(captured["value"])
    return _UNREAD_ORDER


def placed(
    prefix: Prefix, registered: tuple[str, int], order: int | str | None
) -> frozenset[Place]:
    """Where a route stands (`Candidate.places`): the places its prefix was reached on, or a
    router nothing names, each ending with the route's own registration and order."""
    return frozenset(
        (*place[:-1], (place[-1][0], (registered, order)))
        for place in prefix.places or (ANY_ROUTER,)
    )


def _runs_before(first: Candidate, then: Candidate) -> bool:
    """Whether Vert.x certainly tries `first` before `then` (spec §3b): wherever either
    stands, the other stands on a router it meets, and every meeting tries `first` first
    (`_meets`). A router orders its own routes alone; a route on a router the other is not
    certainly on is in no known order against it."""
    met = [[_meets(one, other) for other in then.places] for one in first.places]
    return (
        all(any(meeting is not None for meeting in row) for row in met)
        and all(any(meeting is not None for meeting in column) for column in zip(*met))
        and all(meeting is not False for row in met for meeting in row)
    )


def _meets(first: Place, then: Place) -> bool | None:
    """Where two routes' places meet, whether `first` is certainly tried there before `then`;
    None where they never do — two routers made by two calls. A route served through a mount
    competes with the parent's own routes at the mount route's place, so they meet on the
    outermost router both are served from, and through one mount route on the next."""
    for (router, at), (other, other_at) in zip(first, then):
        if router is not None and other is not None and not same_router(router, other):
            return None
        if at != other_at:
            return at is not None and other_at is not None and _tried_before(at, other_at)
    return False


def _tried_before(
    first: tuple[tuple[str, int], int | str | None], then: tuple[tuple[str, int], int | str | None]
) -> bool:
    """Whether one router certainly tries the route at `first` before the one at `then`, each
    `(registered, order)`. Routes run by order; a route's own order is the router's count when
    it was made, so two routes nobody ordered are in root-call order within one method and in
    no known order across two. A literal `order(int)` orders against another literal, `last()`
    puts a route after every route not last, and equal orders fall back to registration. A
    route with an unread order, or one ordered against an unordered one, is in no known
    order."""
    (registered, order), (then_registered, then_order) = first, then
    if _UNREAD_ORDER in (order, then_order):
        return False
    if (order == LAST) != (then_order == LAST):
        return then_order == LAST
    if isinstance(order, int) and isinstance(then_order, int) and order != then_order:
        return order < then_order
    if (order is None) != (then_order is None):
        return False
    return registered[0] == then_registered[0] and registered[1] < then_registered[1]


def settle(
    candidates: list[Candidate],
    rows: list[dict[str, Any]],
    metadata: list[dict[str, Any]],
    unread: dict[tuple[str, str | None, str | None], dict[str, Any]],
) -> None:
    """The held-back inbound rows that answer (Vert.x spec §3b), written once every chain is
    read. Routes on one verb and path are one wire identity, tried in order: a route some
    other route certainly precedes never runs, since the one before it answers. Of those
    left, one handler is one row (Task 6's key, `resolved`); several handlers are each a row,
    `narrowed` — one of them answers, the code does not say which. Only where they can be on
    one router (`_may_share_router`): each router answers its own requests, so two routers'
    routes on one verb and path are each their router's answer (`OI-263`)."""
    groups: dict[tuple[Any, ...], list[Candidate]] = {}
    for candidate in candidates:
        row = candidate.row
        groups.setdefault((row["protocol"], row["method"] or "", row["path"]), []).append(candidate)
    for group in groups.values():
        # One handler is one row; two handler objects nothing names (handler NULL) are two
        # registrations, each with its own reason, never merged on the NULL.
        standing = [
            candidate
            for candidate in group
            if not any(_runs_before(other, candidate) for other in group if other is not candidate)
        ]
        kept: dict[Any, Candidate] = {}
        rivalled: set[Any] = set()
        for candidate in standing:
            key = _row_key(candidate)
            kept.setdefault(key, candidate)
            if any(
                _row_key(other) != key and _may_share_router(other, candidate) for other in standing
            ):
                rivalled.add(key)
        for key, candidate in kept.items():
            row = candidate.row
            if key in rivalled and row["resolution"] == str(Resolution.RESOLVED):
                row = {**row, "resolution": str(Resolution.NARROWED)}
            rows.append(row)
            metadata.extend(candidate.metadata)
            if candidate.unread is not None:
                file_unread(unread, row, candidate.unread)


def _row_key(candidate: Candidate) -> Any:
    """`settle`'s row key: the handler, or the registration for a handler nothing names."""
    handler = candidate.row["handler"]
    return handler if handler is not None else candidate.registered


def _may_share_router(first: Candidate, then: Candidate) -> bool:
    """Whether two routes can meet on one router (`_meets`): unless every place of each is on
    routers made by other calls than the other's."""
    return any(_meets(one, other) is not None for one in first.places for other in then.places)
