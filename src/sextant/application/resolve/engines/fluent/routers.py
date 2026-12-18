"""Reads which mounts serve each router of the module (Vert.x spec §3c)."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.engines.fluent.context import EntryPoints
from sextant.application.resolve.engines.fluent.handlers import handed_back, handler_symbol
from sextant.application.resolve.engines.fluent.parts import ORDER, URL_IS
from sextant.application.resolve.engines.fluent.route_order import order_of
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_entries import ChainWords
from sextant.application.resolve.shapes.chain_match import site_key
from sextant.application.resolve.shapes.chains import configuring_calls
from sextant.application.resolve.shapes.inbound_routes import fallback_word
from sextant.application.resolve.shapes.mount_holds import RouterHolds
from sextant.application.resolve.shapes.mount_places import Mount, MountPath
from sextant.application.resolve.shapes.mount_rules import CHAIN_RESULT, MountRule, MountRules
from sextant.application.resolve.shapes.mounts import MountReader
from sextant.application.resolve.shapes.router_identity import mounts_a_router, router_producers
from sextant.application.resolve.values import (
    EXTERNAL,
    PRODUCER_CALL,
    producer_paths,
)
from sextant.domain.closed_sets import PATH_KIND_PATTERN
from sextant.domain.symbols import bare_descriptor, method_name


def _fallback_word(end: ChainEnd, entry_points: EntryPoints) -> str | None:
    """A mount chain's own word from its handler's name (`path_fallback`), or None where its
    handler is not a function this module names or no fallback is declared."""
    fallback = entry_points.path_fallback.of(end.root)
    handler = handler_symbol(end.captures.get("handler"), dict(entry_points.method_symbols))
    if fallback is None or handler is None:
        return None
    return fallback_word(fallback, method_name(bare_descriptor(handler)))


def mounts_of(
    ends: Sequence[ChainEnd],
    rules: MountRules,
    index: ValueIndex,
    resolve: Resolve,
    refuses_unrooted: bool,
    chain: ChainWords,
    entry_points: "EntryPoints | None" = None,
) -> tuple[MountReader | None, dict[tuple[str, int], Mount], dict[int, int]]:
    """The module's mounts (Vert.x spec §3c), by the mount call's site, the reader of the
    prefixes they give, and which way to its mount each mount chain end is (by `id`, for
    filing its refusals); None and nothing where the module mounts nothing, so its routes
    read nothing more.

    A `prefix_from: receiver_path` mount is a chain end whose terminal is the mount call: its
    path is the route's own `url` capture, read at the position the capture carries, and the
    router it mounts on is its root's receiver. A mount call in a helper walked back to each
    caller's route is one chain end per caller, and each is a way of its own (`MountPath`),
    read on its own path. A `prefix_arg` mount is a call of its own, found in one pass over
    the sites."""
    found: dict[tuple[str, int], tuple[MountRule, Mapping[str, Any], list[MountPath]]] = {}
    ways: dict[int, int] = {}
    for end in ends:
        terminal = end.terminal
        # A `chain_result` mount is matched on the chain's ROOT, and the router it mounts is
        # what the chain's terminal returns (design 2026-11-06-reading-decorators §4).
        rule = next(
            (
                rule
                for rule in rules.mounts
                if not rule.by_call
                and terminal is not None
                and rule.matches(end.root if rule.router_arg == CHAIN_RESULT else terminal)
            ),
            None,
        )
        if rule is None or terminal is None:
            continue
        mounted_by = end.root if rule.router_arg == CHAIN_RESULT else terminal
        url = end.captures.get("url")
        at = url.get(CAPTURED_AT) if isinstance(url, dict) else None
        read = index.calls.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        # The mount's own word from its handler, where its route writes none
        # (`path_fallback`, design §3c): the argument is absent, not unread.
        named = (
            _fallback_word(end, entry_points)
            if entry_points is not None and "url" in end.captures and url is None
            else None
        )
        way = MountPath(
            end.root or None,
            None if read is None or at is None else (read, int(at[2])),
            pattern=URL_IS.get(str(end.captures.get("url_is"))) == PATH_KIND_PATTERN,
            within=end.path,
            unread="url" in end.captures and read is None and named is None,
            order=order_of(end.captures.get(ORDER)),
            made=terminal if rule.router_arg == CHAIN_RESULT else None,
            named=named,
        )
        paths = found.setdefault(site_key(mounted_by), (rule, mounted_by, []))[2]
        if way not in paths:
            paths.append(way)
        ways[id(end)] = paths.index(way)
    # A router argument is a router where it reaches a registration, or the construction of a
    # router object (`include(router.urls)`).
    stops = frozenset(
        (owner, rule.method) for rule in rules.mounts if rule.registers for owner in rule.owners
    ) | {
        call
        for call in router_producers(
            index, rules.router_types, resolve.workspace.once(dispatch_of).ancestors
        )
        if call[1] == "<init>"
    }
    # A mount call on another file's variable (`from app.notes import api`, `api.init_app(app)`)
    # has the owner the binding gave it, as a chain's root has (`bound_call_site_index`).
    owners = resolve.kept(bound_owners)
    for site in index.calls.sites.values():
        bound = owners.get(site_key(site))
        owned = site if bound is None else {**site, "owner": bound}
        for rule in rules.mounts:
            if (
                rule.by_call
                and rule.matches(owned)
                and (
                    not rule.registers
                    or mounts_a_router(index, site, rule, stops, rules.router_object)
                )
                # A call that names no parent mounts nothing (`Api()`, `parent_arg`).
                and (
                    rule.parent_arg is None
                    or argument_slot(site["arguments"] or [], rule.parent_arg) is not None
                )
            ):
                slot = (
                    None
                    if rule.prefix_arg is None
                    else argument_slot(site["arguments"] or [], rule.prefix_arg)
                )
                read_at = None if slot is None or slot == UNPACKED_SLOT else (site, slot)
                # The host a `host_arg` mount serves on, read as the prefix is (OI-368); an
                # argument not written, or one that may be in an unpacked value, is no host
                # read: `_hosted` answers it `unresolved`.
                host_slot = (
                    None
                    if rule.host_arg is None
                    else argument_slot(site["arguments"] or [], rule.host_arg)
                )
                host_at = (
                    (site, host_slot)
                    if host_slot is not None and host_slot != UNPACKED_SLOT
                    else ((site, -1) if rule.host_arg is not None else None)
                )
                # A prefix argument the call does not write is the parameter's default, the
                # empty prefix: the router mounts at the parent's root. One that may be in an
                # unpacked value is not read.
                found.setdefault(
                    site_key(site),
                    (
                        rule,
                        site,
                        [
                            MountPath(
                                site,
                                read_at,
                                unread=slot == UNPACKED_SLOT,
                                host=host_at,
                                parent_arg=rule.parent_arg,
                            )
                        ],
                    ),
                )
    # A catalog whose routers hold a prefix of their own (`router_holds`) reads it even where
    # the module mounts nothing; so does one whose routes are made on nothing, whose router is
    # the list holding them (ruling R8: a list no reader can place is behind `<prefix>`).
    made_on_nothing = entry_points is None and any(
        end.root and end.root.get("invoke_kind") == "static" for end in ends
    )
    # And one whose routers are placed by the lists a root setting names: a router object no
    # list holds is behind the hole too.
    if not found and not rules.holds and not made_on_nothing and rules.root_setting is None:
        return None, {}, {}
    mounts = {key: Mount(rule, site, tuple(paths)) for key, (rule, site, paths) in found.items()}
    reader = router_reader(
        index,
        resolve.workspace,
        rules,
        list(mounts.values()),
        refuses_unrooted,
        chain,
        None if entry_points is None else entry_points.programs,
        owners,
    )
    return reader, mounts, ways


def bound_owners(resolve: Resolve) -> dict[tuple[str, int], str]:
    """The one owner the binding gave each call whose facts name none (`settled_owners`), by
    the call's site."""
    sites = effective_call_sites(resolve.workspace)
    return {site_key(sites[position]): owner for position, owner in settled_owners(resolve).items()}


def unread_router(end: ChainEnd, rules: MountRules, index: ValueIndex) -> bool:
    """Whether `end` is a route made by a call that may be a mount (`MountRule.registers`,
    not one here: `mounts_a_router`) whose router argument the walk reads as no value on any
    path (`include(router.urls)` on an object no code here builds, `include(lib.urls())`): it
    reaches no function, as a call of it would, and no path ends at a library call a value
    model states hands on what it wraps (`login_required(view)`, judged by the handler reader,
    `walked_handler`)."""
    terminal = end.terminal
    rule = next(
        (
            rule
            for rule in rules.mounts
            if rule.registers and terminal is not None and rule.matches(terminal)
        ),
        None,
    )
    if rule is None or terminal is None:
        return False
    slot = argument_slot(terminal["arguments"] or [], rule.router_arg)
    if slot is None or slot == UNPACKED_SLOT:
        return False
    for producer, _ in producer_paths(index, terminal, slot, PRODUCER_CALL):
        if producer.ended_at is not None:
            return False
        if producer.reason != EXTERNAL:
            continue
        made = producer.made_by
        site = None if made is None else index.calls.sites.get(made)
        if made is None or site is None or handed_back(index, made[0], site) is not None:
            return False
    return True


def router_reader(
    index: ValueIndex,
    workspace: Workspace,
    rules: MountRules,
    mounts: Sequence[Mount],
    refuses_unrooted: bool,
    chain: ChainWords,
    programs: Mapping[tuple[str, int], str] | None = None,
    owners: Mapping[tuple[str, int], str] | None = None,
) -> MountReader:
    """The reader of which router a route is made on and what serves it, over `mounts`."""
    configuring = configuring_calls(chain, index.calls.sites.values())
    dispatch = workspace.once(dispatch_of)
    declared = router_producers(index, rules.router_types, dispatch.ancestors, configuring)
    return MountReader(
        index,
        rules,
        declared,
        mounts,
        refuses_unrooted,
        configuring,
        programs,
        RouterHolds(index, rules, dispatch if rules.holds else None, owners),
    )
