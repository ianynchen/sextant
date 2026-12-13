"""Sub-router mounts: a route registered on a router takes the prefix of every mount that
received that same router (Vert.x spec 2026-10-30 §3c). Names no framework: every owner,
method, type and refusal is the catalog's.

**A router is the object a producer made, reached along a call path** (user ruling
2026-10-30, review issue 2) — never which factory made it. A route root's receiver is
followed to its producer with the value walk's producer reader (`values.producer_paths`),
whose stops are derived from the facts by type (`router_producers`); a mount call's router
argument is followed the same way. A route whose receiver reaches the producer a mount's
argument reaches, on paths that agree (`Path.joined`), takes that mount's prefix, and the
prefix is read WITHIN the joined path (`resolve_positions(..., within=)`), as Quartz reads a
trigger's parts where it was scheduled. So a helper that builds and mounts a router per call
gives each caller's routes that caller's prefix, never the other's.

**Where a router is served:**
- under every mount that received it on the route's path, one prefix each, `resolved`
  (enumerable is exact); each prefix behind the prefixes of the router it was mounted on
  (nested mounts compose);
- at its root, as read, on every execution that reaches no mount — built here and never
  mounted, a helper's router on the caller's path that does not mount it, or produced outside
  the module (a path that ends at no call this module made);
- behind a named hole, `<prefix>`, at `partial`, where a mount received it and the mount path
  was not read whole: a placeholder that says what is missing, never a complete-looking path,
  with a `mount_prefix` question naming the mount call and the argument not read.

**A mount the framework refuses** (`refuses`) is recorded and serves nothing (DR-6): the
framework throws at the mount call, so a route reached only through it derives no row, and
one reached through another serving path keeps that row. The refusals are a mount path with
no trailing wildcard (`exact`), a pattern path (`pattern`), a mount point given the wildcard
(`wildcard`), an unrooted mount path where the catalog refuses one, and for a prefix (plan
2026-11-08 N7, ruling R4) a non-empty one not starting with `/` (`unrooted`), one ending in `/`
(`trailing_slash`), and a mount with an empty prefix of a route whose path below it is empty
too (`empty_path`, decided per route: `Prefix.empty_after`).

**A prefix the router holds** (`router_holds`, plan 2026-11-08 N7): a router whose producer is
a construction a hold entry names (`APIRouter(prefix="/orders")`) carries that prefix in front
of every route registered on it and of every mount made on it, behind every prefix it is
served under — the framework composes its prefixes, where two mounts are two serving places.
It is read on the producer the route's receiver reached, within the same path, so a factory
helper's routers each hold their own caller's prefix. A held prefix the framework refuses
(`refuses`) gives the router no serving place at all.

**A list is a router** (design 2026-11-23 §4a): a route made by a call on nothing has no
receiver to join, so where it is served is read top-down (`_list_tree`). From each root (the
variable `router_named` names, in each module a written `root_setting` names) and through each
mount, the members of the list are asked of the value walk (`producer_paths`, the registration
calls its stops): a list held in a name, a copy, a sum and a helper are read as any value is,
each caller on its own path. A member that is a mount is gone through under its own prefix
behind its parents'; a router argument that is a string names a module, whose variable is the
list. A mount of a module that is not in the workspace adds nothing. A call that is both a
route root and a mount (`path(p, include(x))`, `path(p, view)`) is a mount only where its
router argument reads as a router (`mounts_a_router`). A registration that no root and no
readable mount reaches is behind the named hole `<prefix>`, at `partial`, never at the root:
the framework serves only what the root reaches. A call into code that is not read whose
result is a member (`i18n_patterns(*x)`) is a mount whose prefix is not read: the lists it
takes are behind the hole naming it (ruled 2026-11-24, OI-550).

**Cost** (spec §5): one producer read per route-root receiver and one per mount argument and
mount receiver, each cached here and run on the resolve's shared index; one `within=` read of
the mount path per (mount, path) pair actually joined, cached; one read of each mount path on
every path, for its refusals. Nested mounts recurse once per level. A module with no mount
reads nothing: every route serves at its root. Which executions reach no mount is decided
from the mount paths already read and the callers that take a helper's router back
(`ValueIndex.returns`, turned round once per reader): no read of its own. Where each route
made on nothing is served is one top-down read per reader (`_list_tree`): one producer read
per root and per (mount, prefix, parent) reached, each member read once; then a route asks one
dict lookup. No query.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import Dispatch
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EXACT_MOUNT_PATH,
    PATTERN_MOUNT_PATH,
    SINGLE_SLASH,
    UNREAD_PREFIX,
    UNROOTED_PATH,
    WILDCARD_MOUNT_POINT,
    is_unrooted,
    join_prefix,
)
from sextant.application.resolve.shapes.mount_places import (
    _OBJECT_KEY,
    _UNREAD_END,
    ANY_ROUTER,
    ROOT,
    UNREAD_PROGRAM,
    Mount,
    MountPath,
    Prefix,
    Router,
    UnreadPrefix,
    weaker,
)
from sextant.application.resolve.shapes.mount_prefixes import (
    _joined_text,
    _prefix_refusal,
    _read_as,
    _stated,
    _text_of,
)
from sextant.application.resolve.shapes.mount_rules import (
    CHAIN_RESULT,
    RESULT,
    HoldRule,
    MountRule,
    MountRules,
)
from sextant.application.resolve.shapes.rooting import names_router_object
from sextant.application.resolve.shapes.route_expression import paths_of
from sextant.application.resolve.shapes.router_identity import (
    _identity,
    _is_a,
    _named_module,
    _router,
)
from sextant.application.resolve.value_index import UNPACKED_SLOT, Answer, ValueIndex, argument_slot
from sextant.application.resolve.values import (
    RECEIVER,
    Path,
    Producer,
    producer_paths,
    resolve_positions,
    resolve_positions_on_paths,
    write_path,
)
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import type_descriptor


class MountReader:
    """Which prefixes a route serves under, for one resolve's mounts (module docstring)."""

    def __init__(
        self,
        workspace: Workspace,
        index: ValueIndex,
        rules: MountRules,
        declared: frozenset[tuple[str, str]],
        mounts: Sequence[Mount],
        refuses_unrooted: bool,
        configuring: frozenset[tuple[str, str, str]] = frozenset(),
        programs: Mapping[tuple[str, int], str] | None = None,
        dispatch: Dispatch | None = None,
        owners: Mapping[tuple[str, int], str] | None = None,
    ) -> None:
        self._workspace = workspace
        # The owner the binding gave a call whose facts name none (a call on another file's
        # variable), by its site: a hold entry matches it as a mount does.
        self._owners = owners or {}
        # The module's dispatch, for the `__init__` a subclass construction runs
        # (`_held_at`); None where the catalog declares no `router_holds`.
        self._dispatch = dispatch
        self._sites_by_caller: dict[str, list[Mapping[str, Any]]] | None = None
        self._index = index
        self._rules = rules
        self._declared = declared
        self._mounts = tuple(mounts)
        # A `root_kind: entry_point` catalog's program names (design
        # 2026-11-06-reading-decorators §4), by the call whose result an entry point names
        # (`programs_of`); None for every other catalog, whose outermost word is as read.
        self._programs = programs
        # The calls whose results are the routers `chain_result` mounts mount: each a stop of
        # the producer reader, as a router type's maker is (`router_producers`).
        self._made = frozenset(
            (str(at.made["caller"]), int(str(at.made["ordinal"])))
            for mount in self._mounts
            for at in mount.paths
            if at.made is not None
        ) | frozenset(mount.key for mount in self._mounts if mount.rule.router_arg == RESULT)
        self._refuses_unrooted = refuses_unrooted
        self._configuring = configuring
        self._producers: dict[tuple[str, int, int | str], tuple[tuple[Producer, Path], ...]] = {}
        self._read: dict[tuple[tuple[str, int], int, Path], tuple[Prefix, ...]] = {}
        self._refused: dict[tuple[str, int], tuple[tuple[int, str, str], ...]] = {}
        self._called_by: dict[str, tuple[tuple[str, int], ...]] | None = None
        self._held: dict[tuple[tuple[str, int], Path], tuple[Prefix, ...] | None] = {}
        # Where each registration made on nothing is served (`_list_tree`).
        self._tree: dict[tuple[str, int], list[tuple[Prefix, Path]]] | None = None

    def of_route(self, root: Mapping[str, Any], within: Path | None) -> tuple[Prefix, ...]:
        """The prefixes a route whose root call is `root` serves under, each once: its
        receiver followed to the router's producer, on every path the walk takes (and within
        `within`, the path the chain walk took to the root, where it took one). Empty where
        every way the router is reached runs through a mount the framework refuses: nothing
        serves the route. The root alone where the walk reaches no end at all. A prefix
        reached several ways is one, holding every way's `places`."""
        # A registration made on nothing is placed by the lists that hold it, read top-down
        # from each root and each mount (design 2026-11-23 §4a).
        unbound = root.get("invoke_kind") == "static" and root.get("receiver") is None
        # A registration on the catalog's `router_object`, by a call on that name or by a call
        # on no object, is served where the object is mounted.
        held_object = self._rules.router_object
        on_object = held_object is not None and (
            unbound or root.get("receiver_field") == held_object[0]
        )
        if unbound or on_object:
            tree = self._list_tree()
            if tree is not None:
                key = (str(root["caller"]), int(str(root["ordinal"])))
                held: dict[Prefix, Prefix] = {}
                for prefix, path in tree.get(_OBJECT_KEY if on_object else key, ()):
                    if within is not None and path.joined(within) is None:
                        continue
                    # The place is the registration on the path the read reached it by, so
                    # what else the route reads is read on that same call (M-1): a helper
                    # called from two lists gives each its own path under its own prefix.
                    # It stands at the end of each way the prefix was reached, behind the
                    # mounts on that way: a mount written under a test is one of the calls
                    # the row's registration ran through.
                    on: Router = (("call", *key), path)
                    places = frozenset(
                        (*place[:-1], (on, None)) for place in prefix.places or (ANY_ROUTER,)
                    )
                    merged = held.get(prefix)
                    held[prefix] = replace(
                        prefix, places=places if merged is None else merged.places | places
                    )
                if held:
                    return tuple(held.values())
                # A list no readable mount and no root reaches: where it is served is not
                # read, so the route is behind the named hole, never at the root.
                return (
                    Prefix(
                        UNREAD_PREFIX,
                        str(Resolution.PARTIAL),
                        (
                            UnreadPrefix(
                                mount=key[0],
                                mount_ordinal=key[1],
                                at=key[0],
                                at_ordinal=key[1],
                                argument=-1,
                                read="a list no readable mount and no root reaches",
                            ),
                        ),
                    ),
                )
        found: dict[Prefix, Prefix] = {}
        ended = False
        if unbound and (str(root.get("owner")), str(root["name"])) in self._declared:
            # A registration made on nothing whose result is itself an object the catalog's
            # mounts take (a route definition handed to `add_routes`): it is served where
            # that object is mounted.
            made_ = ("call", str(root["caller"]), int(str(root["ordinal"])))
            return tuple(self._served(made_, within or Path(), frozenset()))
        for made, path in self._routers_of(root):
            joined = path if within is None else path.joined(within)
            if joined is not None:
                ended = True
                for prefix in self._served(made, joined, frozenset()):
                    kept = found.get(prefix)
                    found[prefix] = (
                        prefix
                        if kept is None
                        else replace(kept, places=kept.places | prefix.places)
                    )
        return tuple(found.values()) if ended else (ROOT,)

    def _list_tree(self) -> dict[tuple[str, int], list[tuple[Prefix, Path]]] | None:
        """Where each registration made on nothing is served (design 2026-11-23 §4a):
        `(registration site) -> [(prefix, path)]`, read top-down once per reader (module
        docstring). Empty where no root and no mount reaches a list; None where no mount rule
        of the catalog is on a call that also registers routes."""
        rules = [
            rule
            for rule in self._rules.mounts
            if rule.by_call and (rule.registers or rule.router_named is not None)
        ]
        if not rules:
            return None
        if self._tree is not None:
            return self._tree
        index, sites = self._index, self._index.sites
        tree: dict[tuple[str, int], list[tuple[Prefix, Path]]] = {}
        self._tree = tree
        # The registrations, and the constructions of a router object (a list may hold one,
        # `urlpatterns = router.urls`, or a mount may take one, `include(router.urls)`): the
        # object is placed as a registration is, at its construction.
        stops = frozenset((owner, rule.method) for rule in rules for owner in rule.owners) | {
            call for call in self._declared if call[1] == "<init>"
        }
        mounts = {mount.key: mount for mount in self._mounts}
        variables = frozenset(rule.router_named for rule in rules if rule.router_named is not None)
        seen: set[tuple[Any, ...]] = set()

        def named(caller: str, module: str, variable: str) -> dict[str, Any]:
            symbol = module + variable + "."
            return {
                "caller": caller,
                "ordinal": -1,
                "arguments": [{"kind": "field", "symbol": symbol}],
            }

        def members(
            source: Mapping[str, Any],
            slot: int,
            parent: Prefix,
            within: Path | None,
            open_: frozenset[Any],
        ) -> None:
            # `open_`: the calls and modules the read is inside on this path. One met again is
            # not entered again (the walk's `cycle`): a name whose write hands it to a call
            # reads that write too, and a module may include itself.
            if isinstance(slot, int) and names_router_object(
                self._rules.router_object, (source.get("arguments") or [None])[slot]
            ):
                tree.setdefault(_OBJECT_KEY, []).append((parent, within or Path()))
                return
            for producer, path in producer_paths(index, source, slot, stops, which_object=True):
                joined = path if within is None else within.joined(path)
                if joined is None:
                    continue
                # The writes under a test the read came through: a list reached again through
                # another of them is read again, for that write's condition.
                under = joined.written_under()
                if producer.caller is None and producer.made_by in sites:
                    if producer.made_by in open_:
                        continue
                    # A call into code that is not read, its result a member (ruled 2026-11-24,
                    # OI-550): a mount whose prefix is not read; the lists it takes are served
                    # behind the hole naming it.
                    made = sites[producer.made_by]
                    hole = self._hole_at(made, MountPath(None, None), "a call that is not read")
                    taking = (producer.made_by, parent.text, parent.resolution, under)
                    if taking not in seen:
                        seen.add(taking)
                        behind = self._behind(parent, hole, MountPath(None, None), None)
                        for taken in range(len(made["arguments"] or [])):
                            members(made, taken, behind, joined, open_ | {producer.made_by})
                    continue
                if producer.caller is None:
                    module = _named_module(index, producer.ended_at, variables)
                    if module is None:
                        continue
                    for variable in sorted(variables):
                        read = (module, variable, parent.text, parent.resolution, under)
                        if read not in seen and (module, variable) not in open_:
                            seen.add(read)
                            members(
                                named(str(source["caller"]), module, variable),
                                0,
                                parent,
                                joined,
                                open_ | {(module, variable)},
                            )
                    continue
                key = (str(producer.caller), int(str(producer.ordinal)))
                mount = mounts.get(key)
                if mount is None:
                    tree.setdefault(key, []).append((parent, joined))
                    continue
                made = sites[key]
                router = argument_slot(made["arguments"] or [], mount.rule.router_arg)
                if router is None or router == UNPACKED_SLOT:
                    continue
                if key in open_:
                    continue
                for own in self._prefixes(mount, 0, joined):
                    reached = (key, own.text, parent.text, parent.resolution, under)
                    if reached in seen:
                        continue
                    seen.add(reached)
                    members(
                        made,
                        router,
                        self._behind(parent, own, mount.paths[0], None),
                        joined,
                        open_ | {key},
                    )

        setting = self._rules.root_setting
        # One read per root and per tests of its write: two settings modules that name one
        # root give its routes one condition.
        rooted: set[tuple[str, Any]] = set()
        for symbol, writes in sorted(index.constants.items()):
            if setting is None or not symbol.endswith(f"#{setting}."):
                continue
            for writer, written in writes:
                if written.get("kind") != "string" or writer is None:
                    continue
                module = type_descriptor(str(written["value"]))
                if (module, written.get("guards")) in rooted:
                    continue
                rooted.add((module, written.get("guards")))
                # The routes of a root are served where the setting names that root (ruling
                # R3 of 2026-11-25): a condition on the key, which a deployment sets, in the
                # spelling of a test record and with the value a property condition has.
                held = json.dumps(
                    [
                        {
                            "test": f"{setting} == {str(written['value'])!r}",
                            "holds": True,
                            "reads": [setting],
                            "fields": {setting: symbol},
                            "having_value": str(written["value"]),
                        }
                    ],
                    sort_keys=True,
                )
                for variable in sorted(variables):
                    members(
                        named(str(writer), module, variable),
                        0,
                        ROOT,
                        # A root written under a test serves its routes where the test holds.
                        write_path(symbol, writer, written, held),
                        frozenset({(module, variable)}),
                    )
        return tree

    def refusals(self, mount: Mount) -> tuple[tuple[int, str, str], ...]:
        """`(way, mount path, reason)` for every way the framework refuses `mount`, `way`
        being the index of the `MountPath` it was reached by, each path read on every path
        the code gives (one read per way, cached per mount). A path read only in part is
        refused where the part read decides it; a pattern whatever it reads."""
        if mount.key in self._refused:
            return self._refused[mount.key]
        found: list[tuple[int, str, str]] = []
        for way, at in enumerate(mount.paths):
            if at.prefix is None:
                if at.unread and at.pattern and "pattern" in mount.rule.refuses:
                    found.append((way, UNREAD_PREFIX, PATTERN_MOUNT_PATH))
                continue
            for answers in resolve_positions(
                self._workspace, {"prefix": at.prefix}, self._index, within=at.within
            ):
                text = _text_of(answers["prefix"])
                if text is None:
                    if at.pattern and "pattern" in mount.rule.refuses:
                        found.append((way, UNREAD_PREFIX, PATTERN_MOUNT_PATH))
                    continue
                reason = self._refusal(mount, at, *text)
                if reason is not None:
                    found.append((way, text[0], reason))
        self._refused[mount.key] = tuple(dict.fromkeys(found))
        return self._refused[mount.key]

    def held_refusals(self) -> tuple[tuple[Mapping[str, Any], str, str], ...]:
        """`(construction, prefix, reason)` for every router construction a `router_holds`
        entry names whose prefix the framework refuses, read on every path the code gives
        (the construction raises, so nothing on that router is served)."""
        found: dict[tuple[str, int, str, str], tuple[Mapping[str, Any], str, str]] = {}
        for site in self._index.sites.values():
            rule = self._hold_rule(site)
            slot = (
                None
                if rule is None or rule.prefix_arg is None
                else argument_slot(site["arguments"] or [], rule.prefix_arg)
            )
            if rule is None or slot is None or slot == UNPACKED_SLOT:
                continue
            for answers in resolve_positions(
                self._workspace, {"prefix": (site, slot)}, self._index
            ):
                text = _text_of(answers["prefix"])
                reason = None if text is None else _prefix_refusal(rule.refuses, *text)
                if text is not None and reason is not None:
                    key = (str(site["caller"]), int(str(site["ordinal"])), text[0], reason)
                    found.setdefault(key, (site, text[0], reason))
        return tuple(found.values())

    def dependencies_of(self, prefix: Prefix) -> tuple[tuple[Mapping[str, Any], int, Path], ...]:
        """Where the dependencies a route served under `prefix` takes are written (plan
        2026-11-08 N6), as `(call, slot, path)` to read each at, every place once: on each of
        its places (`Prefix.places`), outermost first, each router's own (`router_holds`'
        `dependencies_arg`, read where its prefix is, `_held_at`) and each mount's
        (`mount[].dependencies_arg`). A mount declaring none hands no dependency on, its own
        or any router's above it: it serves its router as an application of its own (a
        Starlette `mount`), where an include registers the router's routes on the router it
        includes them in. A router handed in from outside names no construction, and none."""
        found: dict[tuple[str, int, int, Path], tuple[Mapping[str, Any], int, Path]] = {}
        for place in prefix.places:
            held: list[tuple[Mapping[str, Any], int, Path]] = []
            for step, (router, mount) in enumerate(place):
                if router is not None:
                    held.extend(self._held_dependencies(router))
                if mount is None:
                    continue
                rule_site = self._mount_at(mount[0])
                if rule_site is None:
                    continue
                rule, site = rule_site
                if rule.dependencies_arg is None:
                    held = []
                    continue
                slot = argument_slot(site["arguments"] or [], rule.dependencies_arg)
                below = place[step + 1][0] if step + 1 < len(place) else None
                if slot is not None and slot != UNPACKED_SLOT:
                    held.append((site, slot, Path() if below is None else below[1]))
            for site, slot, path in held:
                key = (str(site["caller"]), int(str(site["ordinal"])), slot, path)
                found.setdefault(key, (site, slot, path))
        return tuple(found.values())

    def _held_dependencies(self, router: Router) -> list[tuple[Mapping[str, Any], int, Path]]:
        """Where the router `router` holds dependencies from its construction (`router_holds`),
        read where its prefix is read (`_held_at`)."""
        made, path = router
        site = self._index.sites.get((made[1], made[2])) if made[0] == "call" else None
        if site is None or not self._rules.holds:
            return []
        found: list[tuple[Mapping[str, Any], int, Path]] = []
        for rule, at, on in self._held_at(site, path, frozenset(), "dependencies_arg") or []:
            slot = argument_slot(at["arguments"] or [], rule.dependencies_arg)
            if slot is not None and slot != UNPACKED_SLOT:
                found.append((at, slot, on))
        return found

    def _mount_at(self, key: tuple[str, int]) -> tuple[MountRule, Mapping[str, Any]] | None:
        """The mount whose call, or one of whose ways' parent call, is `key` (a `Place`'s
        mount), with its rule."""
        for mount in self._mounts:
            if mount.key == key or any(
                at.parent is not None
                and (str(at.parent["caller"]), int(str(at.parent["ordinal"]))) == key
                for at in mount.paths
            ):
                return mount.rule, mount.site
        return None

    def _hold_rule(self, site: Mapping[str, Any], holding: str = "prefix_arg") -> HoldRule | None:
        bound = self._owners.get((str(site["caller"]), int(str(site["ordinal"]))))
        if bound is not None:
            site = {**site, "owner": bound}
        return next(
            (
                rule
                for rule in self._rules.holds
                if rule.matches(site) and getattr(rule, holding) is not None
            ),
            None,
        )

    def _holds(self, made: tuple[str, str, int], path: Path) -> tuple[Prefix, ...] | None:
        """The prefixes the router `made` holds from its construction (`router_holds`), read
        within `path`, the path its producer was reached on: one per value read, the named
        hole where it is not read whole, none where the framework refuses it. None where the
        router holds no prefix: no hold entry names its producer, or the call writes none (the
        empty prefix, the framework's default)."""
        if made[0] != "call" or not self._rules.holds:
            return None
        key = ((made[1], made[2]), path)
        if key in self._held:
            return self._held[key]
        site = self._index.sites.get((made[1], made[2]))
        reads = None if site is None else self._held_at(site, path, frozenset())
        held: tuple[Prefix, ...] | None = None
        if site is not None and reads is not None:
            found: dict[Prefix, Prefix] = {}
            if not reads:
                hole = self._hole_at(
                    site, MountPath(site, None), "a constructor that hands on no prefix it reads"
                )
                found[hole] = hole
            written = [(self._held_read(*read), read[2]) for read in reads]
            for prefixes, at_path in written:
                # A construction on one path that writes no prefix holds the empty one there.
                for prefix in (
                    prefixes
                    if prefixes is not None
                    else [Prefix("", str(Resolution.RESOLVED), read_on=frozenset({at_path}))]
                ):
                    kept = found.get(prefix, prefix)
                    found[prefix] = replace(kept, read_on=kept.read_on | prefix.read_on)
            # Where no construction writes one at all, the router holds no prefix.
            held = (
                None
                if written and all(prefixes is None for prefixes, _ in written)
                else tuple(found.values())
            )
        self._held[key] = held
        return held

    def _held_at(
        self,
        site: Mapping[str, Any],
        path: Path,
        seen: frozenset[tuple[str, int]],
        holding: str = "prefix_arg",
    ) -> list[tuple[HoldRule, Mapping[str, Any], Path]] | None:
        """Where the prefix a router construction holds is written: the construction itself
        where a hold entry names it (its owners widened to the heirs that inherit the
        constructor, `with_heirs`); else, for a construction of a subclass of a hold owner
        whose own `__init__` runs, each hold-matching construction of a supertype that body
        makes (`super().__init__(prefix=prefix)`), read on the path entering that body from
        this construction, so its parameters are this call's arguments. None where the
        construction makes no router that holds a prefix; empty where it does and the body
        that runs hands none on that can be read (the prefix is then not read). `holding` is
        the hold entries' key read: `prefix_arg`, or `dependencies_arg` for what a router's
        construction holds besides (N6); only the entries declaring it are read."""
        rule = self._hold_rule(site, holding)
        if rule is not None:
            return [(rule, site, path)]
        dispatch = self._dispatch
        owner = str(site.get("owner"))
        holders = frozenset(
            owner
            for rule in self._rules.holds
            if getattr(rule, holding) is not None
            for owner in rule.owners
        )
        if site["name"] != "<init>" or dispatch is None or owner in holders:
            return None
        if not _is_a(owner, holders, dispatch.ancestors):
            return None
        found: list[tuple[HoldRule, Mapping[str, Any], Path]] = []
        for body in dispatch.candidates(dict(site)):
            entered = path.entering(body, str(site["caller"]), int(str(site["ordinal"])))
            if entered is None:
                continue
            for inner in self._body_sites(body):
                key = (str(inner["caller"]), int(str(inner["ordinal"])))
                inner_owner = str(inner.get("owner"))
                if (
                    inner["name"] != "<init>"
                    or key in seen
                    or inner_owner == owner
                    or not _is_a(owner, frozenset({inner_owner}), dispatch.ancestors)
                ):
                    continue
                deeper = self._held_at(inner, entered, seen | {key}, holding)
                if deeper:
                    found.extend(deeper)
        return found

    def _body_sites(self, method: str) -> list[Mapping[str, Any]]:
        """The calls `method`'s body makes, from the shared index, grouped once per reader."""
        if self._sites_by_caller is None:
            grouped: dict[str, list[Mapping[str, Any]]] = {}
            for site in self._index.sites.values():
                grouped.setdefault(str(site["caller"]), []).append(site)
            self._sites_by_caller = grouped
        return self._sites_by_caller.get(method, [])

    def _held_read(
        self, rule: HoldRule, site: Mapping[str, Any], path: Path
    ) -> list[Prefix] | None:
        """The prefixes one hold-matching construction writes, read within `path`: one per
        value read, each with the paths it was read on (`read_on`); the named hole where it
        is not read whole; none where the framework refuses it. None where the call writes
        none (the framework's default, the empty prefix), or the rule reads none."""
        if rule.prefix_arg is None:
            return None
        slot = argument_slot(site["arguments"] or [], rule.prefix_arg)
        at = MountPath(site, None if slot is None or slot == UNPACKED_SLOT else (site, slot))
        if slot == UNPACKED_SLOT:
            return [self._hole_at(site, at, "a value the walk captured at no position")]
        # Where the call writes none, the texts and arguments of `prefix_default`, joined.
        parts: tuple[Any, ...] = ({},) if slot is not None else (rule.prefix_default or ())
        if not parts:
            return None
        slots = [
            slot if slot is not None else argument_slot(site["arguments"] or [], part)
            for part in parts
            if not isinstance(part, str)
        ]
        written = [each for each in slots if each is not None and each != UNPACKED_SLOT]
        if len(written) != len(slots):
            return [self._hole_at(site, at, "a default prefix made from an argument not written")]
        read = resolve_positions_on_paths(
            self._workspace,
            {str(index): (site, each) for index, each in enumerate(written)},
            self._index,
            within=path,
        )
        found: dict[Prefix, Prefix] = {}
        for on, answers in read:
            text = _joined_text(parts, [_text_of(answers[str(i)]) for i in range(len(slots))])
            if text is not None and rule.strip_trailing is not None:
                text = (text[0].rstrip(rule.strip_trailing), text[1])
            if text is not None and _prefix_refusal(rule.refuses, *text) is not None:
                continue
            if text is None or not text[1]:
                prefix = self._hole_at(site, at, _read_as(answers["0"]))
            else:
                narrowed = any(_stated(answer, on).narrowed for answer in answers.values())
                prefix = Prefix(
                    text[0], str(Resolution.NARROWED if narrowed else Resolution.RESOLVED)
                )
            kept = found.get(prefix, prefix)
            found[prefix] = replace(kept, read_on=kept.read_on | {on})
        if not read:
            hole = self._hole_at(site, at, "nothing on this path")
            found[hole] = hole
        return list(found.values())

    def _holding(self, prefix: Prefix, held: Prefix) -> Prefix | None:
        """`held`, the router's own prefix, behind `prefix`, one it is served under, the
        router's place narrowed to the paths `held` was read on; None where no such path
        agrees with the one the router was reached on."""
        text = (
            held.text
            if prefix.text is None
            else join_prefix(prefix.text, str(held.text), self._rules.path_join)
        )
        places = prefix.places
        if held.read_on:
            places = frozenset(
                (*place[:-1], (((router[0], joined) if router is not None else None), mount))
                for place in prefix.places
                for router, mount in (place[-1],)
                for on in held.read_on
                if (joined := (on if router is None else router[1].joined(on))) is not None
            )
            if not places:
                return None
        return replace(
            prefix,
            text=text,
            resolution=weaker(prefix.resolution, held.resolution),
            unread=(*prefix.unread, *held.unread),
            places=places,
        )

    def _served(
        self, made: tuple[str, str, int] | None, path: Path, mounting: frozenset[Any]
    ) -> list[Prefix]:
        """The prefixes of the router `made` (`_identity`), as reached on `path`: one per mount
        that received the same router on a path agreeing with it, behind that mount's own
        router's prefixes; and the root wherever an execution `path` allows reaches no mount
        (`_unmounted`). A mount the framework refuses gives no prefix, and the executions it
        covers serve nothing. `mounting` holds the mounts this read is inside, so a router
        mounted into itself ends rather than recurses.

        The same router is the same producer — or, for a router handed in from outside, the
        same parameter it arrived at (`_identity`): two ends there on agreeing paths are one
        object."""
        if made is None:
            return [replace(ROOT, places=frozenset({ANY_ROUTER}))]
        tree = self._list_tree() if made[0] == "call" else None
        if tree is not None:
            return self._placed(made, path, tree)
        found: list[Prefix] = []
        replaced: list[Prefix] = []
        reached: list[Path] = []
        for mount in self._mounts:
            if mount.key in mounting:
                continue
            for mounted, mount_path, ways in self._mounted(mount):
                if mounted != made:
                    continue
                for way, at in ways:
                    joined = path.joined(mount_path)
                    if joined is not None and at.within is not None:
                        joined = joined.joined(at.within)
                    if joined is None:
                        continue
                    reached.append(joined)
                    for own in self._prefixes(mount, way, joined):
                        for parent in self._parents(at, joined, mounting | {mount.key}):
                            # The router's place carries the path the mount agreed on, so
                            # what else the route reads is read on that same call (M-1).
                            prefix = self._behind(parent, own, at, _router(made, joined))
                            if own.text == "" and "empty_path" in mount.rule.refuses:
                                prefix = replace(
                                    prefix,
                                    empty_after=(*prefix.empty_after, len(prefix.text or "")),
                                )
                            # A prefix the mount writes leaves the router's own held one out.
                            replaces = mount.rule.prefix_replaces_own and at.prefix is not None
                            (replaced if replaces else found).append(prefix)
        if self._unmounted(path, made[1], reached, frozenset()):
            places = frozenset({((_router(made, path), None),)})
            maker = self._index.sites.get((made[1], made[2])) if made[0] == "call" else None
            if maker is not None and any(
                rule.only_mounted for rule, _, _ in self._held_at(maker, path, frozenset()) or ()
            ):
                # A router that serves only where it is mounted, and no mount read reaches it.
                hole = self._hole_at(
                    maker, MountPath(maker, None), "a router no mount that is read puts on another"
                )
                found.append(replace(hole, places=places))
            else:
                found.append(replace(ROOT, places=places))
        held = self._holds(made, path)
        if held is not None:
            found = [
                holding
                for prefix in found
                for own in held
                if (holding := self._holding(prefix, own)) is not None
            ]
        return [*found, *replaced]

    def _placed(
        self,
        made: tuple[str, str, int],
        path: Path,
        tree: Mapping[tuple[str, int], Sequence[tuple[Prefix, Path]]],
    ) -> list[Prefix]:
        """The prefixes of a router object where the catalog's mounts are members of lists
        (`_list_tree`): each place the top-down read reached the object's construction at,
        through a mount that takes it or as the list itself, on a path agreeing with `path`.
        An object the read does not reach is behind the named hole, as a list no root reaches
        is: the framework serves only what the root reaches."""
        key = (made[1], made[2])
        found: dict[Prefix, Prefix] = {}
        for prefix, reached in tree.get(key, ()):
            joined = path.joined(reached)
            if joined is None:
                continue
            on: Router = (made, joined)
            places = frozenset(
                (*place[:-1], (on, None)) for place in prefix.places or (ANY_ROUTER,)
            )
            kept = found.get(prefix)
            found[prefix] = replace(prefix, places=places if kept is None else kept.places | places)
        if found:
            return list(found.values())
        return [
            Prefix(
                UNREAD_PREFIX,
                str(Resolution.PARTIAL),
                (
                    UnreadPrefix(
                        mount=key[0],
                        mount_ordinal=key[1],
                        at=key[0],
                        at_ordinal=key[1],
                        argument=-1,
                        read="a router no readable mount and no root reaches",
                    ),
                ),
            )
        ]

    def _unmounted(
        self, path: Path, method: str, reached: list[Path], entered: frozenset[str]
    ) -> bool:
        """Whether some execution `path` allows reaches none of the mounts in `reached` — the
        router served as read, at its root (enumerable is exact: a helper's router mounted on
        one caller's path and served unmounted on another's is served both ways).

        A path no mount path agrees with reaches none. Otherwise each caller that can run
        `method` (the method holding the producer, then each caller in turn, as the router
        is handed back out) is a choice of its own, and a choice no mount path agrees with
        is such an execution. A method nothing in the module calls ends the search."""
        agreeing = [mounted for mounted in reached if path.joined(mounted) is not None]
        if not agreeing:
            return True
        if method in entered:
            return False
        for caller, ordinal in self._callers(method):
            chosen = path.entering(method, caller, ordinal)
            if chosen is not None and self._unmounted(chosen, caller, agreeing, entered | {method}):
                return True
        return False

    def _callers(self, method: str) -> tuple[tuple[str, int], ...]:
        """The calls that run `method` and take what it hands back (`ValueIndex.returns`,
        turned round once per reader)."""
        if self._called_by is None:
            called_by: dict[str, list[tuple[str, int]]] = {}
            for (caller, _), returned in self._index.returns.items():
                for ordinal, callee in returned:
                    called_by.setdefault(callee, []).append((caller, ordinal))
            self._called_by = {
                callee: tuple(dict.fromkeys(sites)) for callee, sites in called_by.items()
            }
        return self._called_by.get(method, ())

    def _parents(self, at: MountPath, path: Path, mounting: frozenset[Any]) -> list[Prefix]:
        """The prefixes of the router a mount reached by `at` mounts ON, read on `path`; the
        root where the walk reaches no end."""
        if at.parent is None:
            return [ROOT]
        found: list[Prefix] = []
        ended = False
        parents = (
            self._routers_of(at.parent)
            if at.parent_arg is None
            else tuple((_identity(p), on) for p, on in self._producers_of(at.parent, at.parent_arg))
        )
        for made, parent_path in parents:
            joined = path.joined(parent_path)
            if joined is not None:
                ended = True
                found.extend(self._served(made, joined, mounting))
        return found if ended else [ROOT]

    def _prefixes(self, mount: Mount, way: int, path: Path) -> tuple[Prefix, ...]:
        """`mount`'s own prefixes, reached by its `way`, read within `path`: the mount path
        with its trailing wildcard and the `/` before it removed, a refused one giving none,
        one not read whole the named hole."""
        key = (mount.key, way, path)
        if key in self._read:
            return self._read[key]
        at = mount.paths[way]
        found: list[Prefix] = []
        if at.pattern and "pattern" in mount.rule.refuses:
            pass
        elif at.unread:
            found.append(self._hole(mount, at, "a value the walk captured at no position"))
        elif at.named is not None:
            # The mount's own word, named from its handler (`path_fallback`): exact.
            found.append(Prefix(at.named, str(Resolution.RESOLVED)))
        elif at.prefix is None:
            found.append(Prefix("", str(Resolution.RESOLVED)))
        else:
            read = resolve_positions_on_paths(
                self._workspace, {"prefix": at.prefix}, self._index, within=path
            )
            for on, answers in read:
                found.extend(
                    replace(prefix, chosen_on=frozenset({on}))
                    for prefix in self._prefixes_of(mount, at, _stated(answers["prefix"], on))
                )
            if not read:
                found.append(self._hole(mount, at, "nothing on this path"))
        if at.host is not None:
            found = [hosted for prefix in found for hosted in self._hosted(prefix, at.host, path)]
        # One prefix per text, with every path it was read on.
        merged: dict[Prefix, Prefix] = {}
        for prefix in found:
            kept = merged.get(prefix)
            merged[prefix] = (
                prefix
                if kept is None
                else replace(kept, chosen_on=kept.chosen_on | prefix.chosen_on)
            )
        self._read[key] = tuple(merged.values())
        return self._read[key]

    def _hosted(
        self, prefix: Prefix, host: tuple[Mapping[str, Any], int], path: Path
    ) -> list[Prefix]:
        """`prefix` served on the host the mount's `host_arg` names, one per host read within
        `path`: a string read whole is the host (`narrowed` where it is one of several), a
        template its text with the holes unfilled at `partial`, anything else no text at
        `unresolved`. Each keeps the path its host was read on beside its own (M-1)."""
        found: list[Prefix] = []
        if host[1] < 0:
            return [replace(prefix, host=(None, str(Resolution.UNRESOLVED)))]
        for on, answers in resolve_positions_on_paths(
            self._workspace, {"host": host}, self._index, within=path
        ):
            answer = answers["host"]
            text = _text_of(answer)
            if text is None:
                read: tuple[str | None, str] = (None, str(Resolution.UNRESOLVED))
            elif not text[1]:
                read = (text[0], str(Resolution.PARTIAL))
            else:
                read = (
                    text[0],
                    str(Resolution.NARROWED if answer.narrowed else Resolution.RESOLVED),
                )
            chosen = frozenset(
                joined
                for mine in prefix.chosen_on or frozenset({on})
                if (joined := mine.joined(on)) is not None
            )
            found.append(replace(prefix, host=read, chosen_on=chosen))
        return found or [replace(prefix, host=(None, str(Resolution.UNRESOLVED)))]

    def _hole(self, mount: Mount, at: MountPath, read: str) -> Prefix:
        """The named hole for `mount`'s prefix, saying where it was read and what it read."""
        return self._hole_at(mount.site, at, read)

    def _hole_at(self, call: Mapping[str, Any], at: MountPath, read: str) -> Prefix:
        """The named hole for the prefix the call `call` gives (a mount, or a construction
        holding one), read at `at`."""
        site, argument = at.prefix if at.prefix is not None else (call, -1)
        return Prefix(
            UNREAD_PREFIX,
            str(Resolution.PARTIAL),
            (
                UnreadPrefix(
                    mount=str(call["caller"]),
                    mount_ordinal=int(str(call["ordinal"])),
                    at=str(site["caller"]),
                    at_ordinal=int(str(site["ordinal"])),
                    argument=argument,
                    read=read,
                ),
            ),
        )

    def _prefixes_of(self, mount: Mount, at: MountPath, answer: Answer) -> list[Prefix]:
        """The prefixes one read of a mount path gives: a route expression's exact paths each
        (`url_is: expression`), the named hole where the reads do not make it exact; any other
        mount path one prefix, or none where it is refused."""
        prefix = self._prefix_of(mount, at, answer)
        if prefix is None or not mount.rule.expression or prefix.text == UNREAD_PREFIX:
            return [] if prefix is None else [prefix]
        paths, exact = paths_of(prefix.text or "", prefix=True)
        if not exact:
            return [self._hole(mount, at, f"a route expression not read exactly: {prefix.text}")]
        return [replace(prefix, text=path) for path in paths]

    def _prefix_of(self, mount: Mount, at: MountPath, answer: Answer) -> Prefix | None:
        text = _text_of(answer)
        if text is not None and self._refusal(mount, at, *text) is not None:
            return None
        if text is None or not text[1]:
            return self._hole(mount, at, _read_as(answer))
        mounted = text[0]
        wildcard = mount.rule.wildcard
        if wildcard is not None and mounted.endswith(wildcard):
            mounted = mounted[: -len(wildcard)]
        # The `/` before the wildcard, or ending a mount point, is the separator the join
        # supplies: `/api/*`, `/api*` and `/api/` all mount at `/api`. A framework that strips
        # every trailing copy says so (`strip_trailing`): `/api//` mounts at `/api` too.
        # A join of plain concatenation supplies no separator, so nothing is removed.
        strip = mount.rule.strip_trailing
        if strip is not None:
            mounted = mounted.rstrip(strip)
        elif self._rules.path_join != CONCATENATE:
            mounted = mounted.removesuffix("/")
        resolution = Resolution.NARROWED if answer.narrowed else Resolution.RESOLVED
        return Prefix(mounted, str(resolution))

    def _refusal(self, mount: Mount, at: MountPath, text: str, whole: bool) -> str | None:
        """The word the framework's refusal of a mount path is filed under, or None. A path
        read in part (`whole` False, holes `{…}` unfilled) is refused where the part read
        decides it: an unrooted first piece, or a last piece read without the wildcard (an
        exact path) or with it (a mount point given it)."""
        refuses = mount.rule.refuses
        if at.pattern:
            return PATTERN_MOUNT_PATH if "pattern" in refuses else None
        # A join that supplies the slash (`single_slash`) takes the empty prefix; its `refuses`
        # word `unrooted` still refuses a non-empty one without the `/`.
        if (
            self._refuses_unrooted
            and self._rules.path_join != SINGLE_SLASH
            and is_unrooted(text, whole)
        ):
            return UNROOTED_PATH
        refused = _prefix_refusal(refuses, text, whole)
        if refused is not None:
            return refused
        wildcard = mount.rule.wildcard
        if wildcard is None or not (whole or not _UNREAD_END.search(text)):
            return None
        if "exact" in refuses and not text.endswith(wildcard):
            return EXACT_MOUNT_PATH
        if "wildcard" in refuses and text.endswith(wildcard):
            return WILDCARD_MOUNT_POINT
        return None

    def _behind(self, parent: Prefix, own: Prefix, at: MountPath, made: Router | None) -> Prefix:
        """`own` joined behind `parent`, at the weaker of their two words. The router `made`
        is served from the parent's, at the mount route's place there (`Place`): the parent
        tries its own routes and the mount route in their order, so a mounted router's routes
        compete with the parent's own at that one place, nested mounts each a step."""
        text = (
            own.text
            if parent.text is None or own.text is None
            else join_prefix(parent.text, own.text, self._rules.path_join)
        )
        resolution = weaker(parent.resolution, own.resolution)
        if self._programs is not None and parent.text is None and own.text is not None:
            text, program = self._outermost(parent, own.text, made)
            if program == UNREAD_PROGRAM:
                resolution = weaker(resolution, str(Resolution.PARTIAL))
        mount = (
            ((str(at.parent["caller"]), int(str(at.parent["ordinal"]))), at.order)
            if at.parent is not None
            else None
        )
        places = frozenset(
            (*place[:-1], (place[-1][0], mount), (made, None))
            for place in parent.places or (ANY_ROUTER,)
        )
        chosen = parent.chosen_on or own.chosen_on
        if parent.chosen_on and own.chosen_on:
            chosen = frozenset(
                joined
                for outer in parent.chosen_on
                for inner in own.chosen_on
                if (joined := outer.joined(inner)) is not None
            )
        return Prefix(
            text,
            resolution,
            (*parent.unread, *own.unread),
            places,
            parent.empty_after,
            chosen_on=chosen,
            # The innermost host is the one a request must match to reach the router.
            host=own.host if own.host is not None else parent.host,
        )

    def _outermost(self, parent: Prefix, word: str, made: Router | None) -> tuple[str, str]:
        """The outermost word of an entry-point prefix and the program word in it (design
        2026-11-06-reading-decorators §4): a program is started by the name it is installed
        under, so the outermost router's word is that name. Where the parent is a router no
        mount names (`grp = Group()`), it has no word of its own: the program's name goes in
        front of `word`. Where it is no router (the outermost mount sits on nothing), `word`
        is the outermost router's own and is replaced."""
        routers = sorted(
            {place[-1][0] for place in parent.places or (ANY_ROUTER,)} - {None}, key=repr
        )
        if not routers:
            program = self.program(made)
            return program, program
        names = {self.program(router) for router in routers}
        program = names.pop() if len(names) == 1 else UNREAD_PROGRAM
        return join_prefix(program, word, self._rules.path_join), program

    def outermost(self, prefix: Prefix, word: str) -> str:
        """A command's path where its router is served at its root (`prefix.text` None) and
        is a router no mount names: the program's name in front of `word`."""
        return self._outermost(prefix, word, None)[0]

    def program(self, router: Router | None) -> str:
        """The name of the entry point that names the object `router` is (`programs_of`), or
        the named hole `<program>`."""
        if router is None or self._programs is None or router[0][0] != "call":
            return UNREAD_PROGRAM
        return self._programs.get((router[0][1], router[0][2]), UNREAD_PROGRAM)

    def joined(self, prefix: Prefix, path: str, pattern: bool) -> str:
        """A route's own `path` behind `prefix` (`path_join`); a pattern verbatim, since the
        framework matches it against what follows the prefix as written."""
        if prefix.text is None:
            return path
        return join_prefix(prefix.text, path, None if pattern else self._rules.path_join)

    def _mounted(
        self, mount: Mount
    ) -> tuple[tuple[tuple[str, str, int] | None, Path, tuple[tuple[int, MountPath], ...]], ...]:
        """Each router `mount` mounts (`_identity`), with the path it was reached on and the
        ways to the mount it is mounted by: the producers of its router argument, by every
        way; or, for a `chain_result` mount, the call that ends each way's chain, by that way
        alone."""
        ways = tuple(enumerate(mount.paths))
        if mount.rule.router_arg == RESULT:
            return ((("call", *mount.key), Path(), ways),)
        if mount.rule.parent_arg is not None:
            # The router is what the call constructs, or the call's receiver.
            if mount.site["name"] == "<init>":
                return ((("call", *mount.key), Path(), ways),)
            return tuple((made, path, ways) for made, path in self._routers_of(mount.site))
        if mount.rule.router_arg != CHAIN_RESULT:
            return tuple(
                (_identity(producer), path, ways)
                for producer, path in self._producers_of(mount.site, mount.rule.router_arg)
            )
        return tuple(
            (
                ("call", str(at.made["caller"]), int(str(at.made["ordinal"]))),
                Path(),
                ((way, at),),
            )
            for way, at in ways
            if at.made is not None
        )

    def routers_of(
        self, site: Mapping[str, Any]
    ) -> tuple[tuple[tuple[str, str, int] | None, Path], ...]:
        """The routers the call `site` is made on (`_routers_of`), for the route reader."""
        return self._routers_of(site)

    def _routers_of(
        self, site: Mapping[str, Any]
    ) -> tuple[tuple[tuple[str, str, int] | None, Path], ...]:
        """The routers the call `site` is made on, each with the path it was reached on: its
        receiver followed to its producers."""
        return tuple((_identity(p), path) for p, path in self._producers_of(site, RECEIVER))

    def _producers_of(
        self, site: Mapping[str, Any], slot: Any
    ) -> tuple[tuple[Producer, Path], ...]:
        """The producers of `site`'s receiver (`RECEIVER`) or of the argument a catalog's
        reference names (`argument_slot`), each with its path."""
        if slot != RECEIVER:
            slot = argument_slot(site["arguments"] or [], slot)
            if slot is None or slot == UNPACKED_SLOT:
                return ()
        key = (str(site["caller"]), int(str(site["ordinal"])), slot)
        if key not in self._producers:
            self._producers[key] = producer_paths(
                self._index,
                site,
                slot,
                self._declared,
                configuring=self._configuring,
                which_object=True,
                declared_sites=self._made,
            )
        return self._producers[key]
