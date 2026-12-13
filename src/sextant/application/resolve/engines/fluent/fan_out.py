"""Splits one chain end into the readings a row is derived from."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.engines.fluent.addresses import (
    composed_field_of,
    with_request_options,
)
from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.engines.fluent.parts import OPTIONS
from sextant.application.resolve.engines.fluent.rows import derive_captured
from sextant.application.resolve.engines.fluent.urls import class_paths
from sextant.application.resolve.shapes.arguments import _CAPTURED_AT
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_words import _COMPOSE, _DIRECTION, CLASS_PATH
from sextant.application.resolve.shapes.mount_places import Prefix
from sextant.application.resolve.values import Path, resolve_positions_on_paths


def derive(end: ChainEnd, context: "DeriveContext") -> None:
    """One chain's row (or, for an inbound chain that linked a channel, its
    `fed_by` edge instead — the join pass mints the row).

    A registration chain's `handler` (spec 2026-09-21 §3c) is the consumer it
    captured, written on an INBOUND row only: a `lambda` argument's body,
    joined to its full method symbol; NULL for the literal `none` (a
    `discard` step — the true answer), for a poisoned capture (a `divert`
    before it — §5), for an argument of any other kind (a bean handler, the
    bean fold's word), and for a chain that never reached a handler step.
    **The handler never moves the row's resolution**: the row's identity is
    the wire (`protocol`, `path`), which the chain read or did not, and a
    known wire whose consumer is unread is a resolved row with `handler`
    NULL — not an unresolved row, which would say the WIRE was unread.
    `evidence` is a closed set, so the reason stays in the walk, not the
    row.

    **Each prefix is read on its own call** (M-1): where the route's prefixes were reached on
    several paths — a factory building a router per call, included per call — the route is
    derived once per path, its captures (path, verbs, handler) read on that path alone and
    with that path's prefixes, so one call's prefix never pairs with another call's capture."""
    if (
        context.prefixes is None
        and context.routers is not None
        and end.root
        and end.captures.get(_DIRECTION, context.catalog.direction) == "inbound"
    ):
        prefixes = context.routers.of_route(end.root, end.path)
        for path, served in _per_call(prefixes, context.path):
            derive(end, replace(context, path=path, prefixes=served))
        return
    if not context.per_caller:
        callers = _callers_of_url(end.captures, context)
        if callers:
            for path in callers:
                derive(end, replace(context, path=path, per_caller=True))
            return
    captures = dict(end.captures)
    if CLASS_PATH in captures:
        # A registration made on no object that writes a keyword may name the object it is
        # made on (`register(Model, site=other)`): which one is not read, so no row is surer
        # than `partial`.
        named = (
            end.root is not None
            and end.root.get("receiver") is None
            and end.root.get("receiver_field") is None
            and any(argument.get("keyword") for argument in end.root["arguments"] or ())
        )
        for filled, exact in class_paths(captures, context):
            derive_captured(
                end if exact and not named else replace(end, inexact=True), filled, context
            )
        return
    if _COMPOSE in captures:
        composed_field, halves, join = captures[_COMPOSE]
        captures = {**captures, composed_field: composed_field_of(halves, join, captures, context)}
    if OPTIONS not in captures:
        derive_captured(end, captures, context)
        return
    # A request made from an options object (spec 2026-11-02 rule 4): one reading per path the
    # object is read on, each its own row, never one merged answer. An inexact path is no surer
    # than `partial`, as a chain the walk back reached inexactly is.
    for filled, exact in with_request_options(captures, context):
        derive_captured(end if exact else replace(end, inexact=True), filled, context)


def _callers_of_url(captures: Mapping[str, Any], context: "DeriveContext") -> list[Path]:
    """The paths a registration in a helper is derived on, one per caller, where its `url` and
    its `handler` are both read at a position and the url is read through two calls or more
    (`def add(view, url): api.add_resource(view, url)`): each caller's url is read with that
    caller's handler, never with another's (M-1, as a prefix is). Each path holds the calls
    alone. Empty where the url is read on one call, so the end is derived as it stands."""
    url, handler = captures.get("url"), captures.get("handler")
    at = url.get(_CAPTURED_AT) if isinstance(url, dict) else None
    if (
        at is None
        or not isinstance(handler, dict)
        or handler.get(_CAPTURED_AT) is None
        or context.values is None
        or context.workspace is None
        or captures.get(_DIRECTION, context.catalog.direction) != "inbound"
    ):
        return []
    site = context.values.sites.get((str(at[0]), int(str(at[1]))))
    if site is None:
        return []
    found: dict[tuple[Any, ...], Path] = {}
    for read, _ in resolve_positions_on_paths(
        context.workspace, {"url": (site, at[2])}, context.values, within=context.path
    ):
        chosen = tuple(sorted(read.calls_into().items()))
        path: Path | None = context.path or Path()
        for callee, (caller, ordinal) in chosen:
            path = path.entering(callee, caller, ordinal) if path is not None else None
        if path is not None:
            found.setdefault(chosen, path)
    return list(found.values()) if len(found) > 1 else []


def _per_call(
    prefixes: tuple[Prefix, ...], within: Path | None
) -> list[tuple[Path | None, tuple[Prefix, ...]]]:
    """The paths a route is derived on, each with the prefixes served on it (`derive`): one
    per distinct path the prefixes' routers were reached on (`Prefix.places`), where there are
    several; otherwise the one path the end was walked on, with every prefix. A prefix whose
    router was reached on no path of its own is served on every one."""
    paths: dict[Path, list[Prefix]] = {}
    anywhere: list[Prefix] = []
    for prefix in prefixes:
        reached = {router[1] for place in prefix.places if (router := place[-1][0]) is not None}
        if not reached:
            anywhere.append(prefix)
        for path in reached:
            paths.setdefault(path, []).append(prefix)
    if len(paths) < 2:
        return [(within, prefixes)]
    return [
        (path, (*served, *anywhere))
        for path, served in sorted(paths.items(), key=lambda item: repr(item[0]))
    ]
