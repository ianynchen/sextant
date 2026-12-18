"""Reads top-down where each registration made on nothing is served."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.mount_nesting import Nesting
from sextant.application.resolve.shapes.mount_places import (
    OBJECT_KEY,
    ROOT,
    Mount,
    MountPath,
    Prefix,
    hole_at,
)
from sextant.application.resolve.shapes.mount_prefixes import MountPrefixes
from sextant.application.resolve.shapes.mount_rules import MountRule, MountRules
from sextant.application.resolve.shapes.rooting import names_router_object
from sextant.application.resolve.shapes.router_identity import named_module
from sextant.application.resolve.values import (
    PRODUCER_OBJECT,
    Path,
    Reader,
    producer_paths,
    write_path,
)
from sextant.domain.symbols import type_descriptor


class ListTree:
    """Where each registration made on nothing is served (design 2026-11-23 §4a), read once
    per reader."""

    def __init__(
        self,
        index: ValueIndex,
        rules: MountRules,
        declared: frozenset[tuple[str, str]],
        mounts: tuple[Mount, ...],
        prefix_reads: MountPrefixes,
        nesting: Nesting,
    ) -> None:
        self._index = index
        self._rules = rules
        self._declared = declared
        self._mounts = mounts
        self._prefix_reads = prefix_reads
        self._nesting = nesting
        # Where each registration made on nothing is served (`list_tree`).
        self._tree: dict[tuple[str, int], list[tuple[Prefix, Path]]] | None = None

    def _object_reader(self, rules: list[MountRule]) -> Reader:
        """The object reader `list_tree` follows a list's values with. It stops at the
        registrations, and at the constructions of a router object (a list may hold one,
        `urlpatterns = router.urls`, or a mount may take one, `include(router.urls)`): the
        object is placed as a registration is, at its construction."""
        stops = frozenset((owner, rule.method) for rule in rules for owner in rule.owners) | {
            call for call in self._declared if call[1] == "<init>"
        }
        return replace(PRODUCER_OBJECT, declared=stops)

    def list_tree(self) -> dict[tuple[str, int], list[tuple[Prefix, Path]]] | None:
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
        index, sites = self._index, self._index.calls.sites
        tree: dict[tuple[str, int], list[tuple[Prefix, Path]]] = {}
        self._tree = tree
        objects = self._object_reader(rules)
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
                tree.setdefault(OBJECT_KEY, []).append((parent, within or Path()))
                return
            for producer, path in producer_paths(index, source, slot, objects):
                joined = path if within is None else within.joined(path)
                if joined is None:
                    continue
                # The writes under a test the read came through: a list reached again through
                # another of them is read again, for that write's condition.
                under = joined.written_under()
                if producer.caller is None and (at := producer.made_by) is not None and at in sites:
                    if at in open_:
                        continue
                    # A call into code that is not read, its result a member (ruled 2026-11-24,
                    # OI-550): a mount whose prefix is not read; the lists it takes are served
                    # behind the hole naming it.
                    made = sites[at]
                    hole = hole_at(made, MountPath(None, None), "a call that is not read")
                    taking = (at, parent.text, parent.resolution, under)
                    if taking not in seen:
                        seen.add(taking)
                        behind = self._nesting.behind(parent, hole, MountPath(None, None), None)
                        for taken in range(len(made["arguments"] or [])):
                            members(made, taken, behind, joined, open_ | {at})
                    continue
                if producer.caller is None:
                    module = named_module(index, producer.ended_at, variables)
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
                for own in self._prefix_reads.prefixes(mount, 0, joined):
                    reached = (key, own.text, parent.text, parent.resolution, under)
                    if reached in seen:
                        continue
                    seen.add(reached)
                    members(
                        made,
                        router,
                        self._nesting.behind(parent, own, mount.paths[0], None),
                        joined,
                        open_ | {key},
                    )

        setting = self._rules.root_setting
        # One read per root and per tests of its write: two settings modules that name one
        # root give its routes one condition.
        rooted: set[tuple[str, Any]] = set()
        for symbol, writes in sorted(index.writes.constants.items()):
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
