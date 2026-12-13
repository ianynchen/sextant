"""Reads the prefix a router's construction holds."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import Dispatch
from sextant.application.resolve.shapes.inbound_routes import join_prefix
from sextant.application.resolve.shapes.mount_places import (
    MountPath,
    Prefix,
    Router,
    hole_at,
    weaker,
)
from sextant.application.resolve.shapes.mount_prefixes import (
    _joined_text,
    _prefix_refusal,
    _read_as,
    _stated,
    _text_of,
)
from sextant.application.resolve.shapes.mount_rules import HoldRule, MountRules
from sextant.application.resolve.shapes.router_identity import _is_a
from sextant.application.resolve.value_index import UNPACKED_SLOT, ValueIndex, argument_slot
from sextant.application.resolve.values import Path, resolve_positions, resolve_positions_on_paths
from sextant.domain.closed_sets import Resolution


class RouterHolds:
    """The prefix each router's construction holds (`router_holds`), each (construction, path)
    read once per reader."""

    def __init__(
        self,
        workspace: Workspace,
        index: ValueIndex,
        rules: MountRules,
        dispatch: Dispatch | None,
        owners: Mapping[tuple[str, int], str] | None,
    ) -> None:
        self._workspace = workspace
        # The owner the binding gave a call whose facts name none (a call on another file's
        # variable), by its site: a hold entry matches it as a mount does.
        self._owners = owners or {}
        # The module's dispatch, for the `__init__` a subclass construction runs
        # (`held_at`); None where the catalog declares no `router_holds`.
        self._dispatch = dispatch
        self._sites_by_caller: dict[str, list[Mapping[str, Any]]] | None = None
        self._index = index
        self._rules = rules
        self._held: dict[tuple[tuple[str, int], Path], tuple[Prefix, ...] | None] = {}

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

    def held_dependencies(self, router: Router) -> list[tuple[Mapping[str, Any], int, Path]]:
        """Where the router `router` holds dependencies from its construction (`router_holds`),
        read where its prefix is read (`held_at`)."""
        made, path = router
        site = self._index.sites.get((made[1], made[2])) if made[0] == "call" else None
        if site is None or not self._rules.holds:
            return []
        found: list[tuple[Mapping[str, Any], int, Path]] = []
        for rule, at, on in self.held_at(site, path, frozenset(), "dependencies_arg") or []:
            slot = argument_slot(at["arguments"] or [], rule.dependencies_arg)
            if slot is not None and slot != UNPACKED_SLOT:
                found.append((at, slot, on))
        return found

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

    def holds(self, made: tuple[str, str, int], path: Path) -> tuple[Prefix, ...] | None:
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
        reads = None if site is None else self.held_at(site, path, frozenset())
        held: tuple[Prefix, ...] | None = None
        if site is not None and reads is not None:
            found: dict[Prefix, Prefix] = {}
            if not reads:
                hole = hole_at(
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

    def held_at(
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
                deeper = self.held_at(inner, entered, seen | {key}, holding)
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
            return [hole_at(site, at, "a value the walk captured at no position")]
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
            return [hole_at(site, at, "a default prefix made from an argument not written")]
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
                prefix = hole_at(site, at, _read_as(answers["0"]))
            else:
                narrowed = any(_stated(answer, on).narrowed for answer in answers.values())
                prefix = Prefix(
                    text[0], str(Resolution.NARROWED if narrowed else Resolution.RESOLVED)
                )
            kept = found.get(prefix, prefix)
            found[prefix] = replace(kept, read_on=kept.read_on | {on})
        if not read:
            hole = hole_at(site, at, "nothing on this path")
            found[hole] = hole
        return list(found.values())

    def holding(self, prefix: Prefix, held: Prefix) -> Prefix | None:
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
