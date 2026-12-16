"""Answers where each route is served, for one resolve (`MountReader`).

Sub-router mounts: a route registered on a router takes the prefix of every mount that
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
receiver to join, so where it is served is read top-down (`ListTree`). From each root (the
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
made on nothing is served is one top-down read per reader (`ListTree`): one producer read
per root and per (mount, prefix, parent) reached, each member read once; then a route asks one
dict lookup. No query.

**Where each part lives:** the catalog's mount words in `mount_rules.py`; the prefix values and
the named hole in `mount_places.py`; the router a call makes, takes or names in
`router_identity.py`; the prefix one mount gives in `mount_prefixes.py`; the prefix a router's
construction holds in `mount_holds.py`; a prefix behind its parent's in `mount_nesting.py`; the
list tree in `mount_lists.py`; the open-question rows in `mount_questions.py`. Here: where a
router is served, and the producers it is reached by.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.value_index import UNPACKED_SLOT, ValueIndex, argument_slot
from sextant.application.resolve.shapes.inbound_routes import UNREAD_PREFIX
from sextant.application.resolve.shapes.mount_holds import RouterHolds
from sextant.application.resolve.shapes.mount_lists import ListTree
from sextant.application.resolve.shapes.mount_nesting import Nesting
from sextant.application.resolve.shapes.mount_places import (
    ANY_ROUTER,
    OBJECT_KEY,
    ROOT,
    Mount,
    MountPath,
    Prefix,
    Router,
    UnreadPrefix,
    hole_at,
)
from sextant.application.resolve.shapes.mount_prefixes import MountPrefixes
from sextant.application.resolve.shapes.mount_rules import (
    CHAIN_RESULT,
    RESULT,
    MountRule,
    MountRules,
)
from sextant.application.resolve.shapes.router_identity import identity, router_of
from sextant.application.resolve.values import RECEIVER, Path, Producer, producer_paths
from sextant.domain.closed_sets import Resolution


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
        self._index = index
        self._rules = rules
        self._declared = declared
        self._mounts = tuple(mounts)
        # The calls whose results are the routers `chain_result` mounts mount: each a stop of
        # the producer reader, as a router type's maker is (`router_producers`).
        self._made = frozenset(
            (str(at.made["caller"]), int(str(at.made["ordinal"])))
            for mount in self._mounts
            for at in mount.paths
            if at.made is not None
        ) | frozenset(mount.key for mount in self._mounts if mount.rule.router_arg == RESULT)
        self._configuring = configuring
        self._producers: dict[tuple[str, int, int | str], tuple[tuple[Producer, Path], ...]] = {}
        self._called_by: dict[str, tuple[tuple[str, int], ...]] | None = None
        # The four collaborators, built once per reader, so each memo they hold is this
        # reader's.
        self._prefix_reads = MountPrefixes(workspace, index, rules, refuses_unrooted)
        self._router_holds = RouterHolds(workspace, index, rules, dispatch, owners)
        self._nesting = Nesting(rules, programs)
        self._lists = ListTree(
            index, rules, declared, self._mounts, self._prefix_reads, self._nesting
        )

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
            tree = self._lists.list_tree()
            if tree is not None:
                key = (str(root["caller"]), int(str(root["ordinal"])))
                held: dict[Prefix, Prefix] = {}
                for prefix, path in tree.get(OBJECT_KEY if on_object else key, ()):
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

    def refusals(self, mount: Mount) -> tuple[tuple[int, str, str], ...]:
        """`MountPrefixes.refusals`."""
        return self._prefix_reads.refusals(mount)

    def held_refusals(self) -> tuple[tuple[Mapping[str, Any], str, str], ...]:
        """`RouterHolds.held_refusals`."""
        return self._router_holds.held_refusals()

    def dependencies_of(self, prefix: Prefix) -> tuple[tuple[Mapping[str, Any], int, Path], ...]:
        """Where the dependencies a route served under `prefix` takes are written (plan
        2026-11-08 N6), as `(call, slot, path)` to read each at, every place once: on each of
        its places (`Prefix.places`), outermost first, each router's own (`router_holds`'
        `dependencies_arg`, read where its prefix is, `RouterHolds.held_at`) and each mount's
        (`mount[].dependencies_arg`). A mount declaring none hands no dependency on, its own
        or any router's above it: it serves its router as an application of its own (a
        Starlette `mount`), where an include registers the router's routes on the router it
        includes them in. A router handed in from outside names no construction, and none."""
        found: dict[tuple[str, int, int, Path], tuple[Mapping[str, Any], int, Path]] = {}
        for place in prefix.places:
            held: list[tuple[Mapping[str, Any], int, Path]] = []
            for step, (router, mount) in enumerate(place):
                if router is not None:
                    held.extend(self._router_holds.held_dependencies(router))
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

    def _served(
        self, made: tuple[str, str, int] | None, path: Path, mounting: frozenset[Any]
    ) -> list[Prefix]:
        """The prefixes of the router `made` (`identity`), as reached on `path`: one per mount
        that received the same router on a path agreeing with it, behind that mount's own
        router's prefixes; and the root wherever an execution `path` allows reaches no mount
        (`_unmounted`). A mount the framework refuses gives no prefix, and the executions it
        covers serve nothing. `mounting` holds the mounts this read is inside, so a router
        mounted into itself ends rather than recurses.

        The same router is the same producer — or, for a router handed in from outside, the
        same parameter it arrived at (`identity`): two ends there on agreeing paths are one
        object."""
        if made is None:
            return [replace(ROOT, places=frozenset({ANY_ROUTER}))]
        tree = self._lists.list_tree() if made[0] == "call" else None
        if tree is not None:
            return _placed(made, path, tree)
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
                    for own in self._prefix_reads.prefixes(mount, way, joined):
                        for parent in self._parents(at, joined, mounting | {mount.key}):
                            # The router's place carries the path the mount agreed on, so
                            # what else the route reads is read on that same call (M-1).
                            prefix = self._nesting.behind(parent, own, at, router_of(made, joined))
                            if own.text == "" and "empty_path" in mount.rule.refuses:
                                prefix = replace(
                                    prefix,
                                    empty_after=(*prefix.empty_after, len(prefix.text or "")),
                                )
                            # A prefix the mount writes leaves the router's own held one out.
                            replaces = mount.rule.prefix_replaces_own and at.prefix is not None
                            (replaced if replaces else found).append(prefix)
        if self._unmounted(path, made[1], reached, frozenset()):
            places = frozenset({((router_of(made, path), None),)})
            maker = self._index.sites.get((made[1], made[2])) if made[0] == "call" else None
            if maker is not None and any(
                rule.only_mounted
                for rule, _, _ in self._router_holds.held_at(maker, path, frozenset()) or ()
            ):
                # A router that serves only where it is mounted, and no mount read reaches it.
                hole = hole_at(
                    maker, MountPath(maker, None), "a router no mount that is read puts on another"
                )
                found.append(replace(hole, places=places))
            else:
                found.append(replace(ROOT, places=places))
        held = self._router_holds.holds(made, path)
        if held is not None:
            found = [
                holding
                for prefix in found
                for own in held
                if (holding := self._router_holds.holding(prefix, own)) is not None
            ]
        return [*found, *replaced]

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
            else tuple((identity(p), on) for p, on in self._producers_of(at.parent, at.parent_arg))
        )
        for made, parent_path in parents:
            joined = path.joined(parent_path)
            if joined is not None:
                ended = True
                found.extend(self._served(made, joined, mounting))
        return found if ended else [ROOT]

    def outermost(self, prefix: Prefix, word: str) -> str:
        """`Nesting.outermost`."""
        return self._nesting.outermost(prefix, word)

    def program(self, router: Router | None) -> str:
        """`Nesting.program`."""
        return self._nesting.program(router)

    def joined(self, prefix: Prefix, path: str, pattern: bool) -> str:
        """`Nesting.joined`."""
        return self._nesting.joined(prefix, path, pattern)

    def _mounted(
        self, mount: Mount
    ) -> tuple[tuple[tuple[str, str, int] | None, Path, tuple[tuple[int, MountPath], ...]], ...]:
        """Each router `mount` mounts (`identity`), with the path it was reached on and the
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
                (identity(producer), path, ways)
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
        return tuple((identity(p), path) for p, path in self._producers_of(site, RECEIVER))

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


def _placed(
    made: tuple[str, str, int],
    path: Path,
    tree: Mapping[tuple[str, int], Sequence[tuple[Prefix, Path]]],
) -> list[Prefix]:
    """The prefixes of a router object where the catalog's mounts are members of lists
    (`ListTree.list_tree`): each place the top-down read reached the object's construction at,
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
        places = frozenset((*place[:-1], (on, None)) for place in prefix.places or (ANY_ROUTER,))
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
