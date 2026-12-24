"""Identifies the router object a call makes, takes or names."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.value_index import (
    LITERAL,
    SYMBOL,
    Answer,
    ValueIndex,
    unscanned,
)
from sextant.application.resolve.shapes.mount_places import Router
from sextant.application.resolve.shapes.mount_rules import MountRule
from sextant.application.resolve.shapes.rooting import RouterObject, names_router_object
from sextant.application.resolve.values import (
    EXTERNAL,
    PRODUCER_OBJECT,
    Path,
    Producer,
    producer_paths,
)
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import RETURNS_RECEIVER
from sextant.domain.symbols import returned_type, type_descriptor


def mounts_a_router(
    index: ValueIndex,
    site: Mapping[str, Any],
    rule: MountRule,
    stops: frozenset[tuple[str, str]],
    router_object: RouterObject | None = None,
) -> bool:
    """Whether a call that is both a route root and a mount (`MountRule.registers`) mounts a
    router here: its router argument, read as a value, reaches a registration (a member of a
    list) or a string (a module's name, `router_named`). A function or a class there is a
    view: the call registers a route."""
    slot = argument_slot(site["arguments"] or [], rule.router_arg)
    if slot is None or slot == UNPACKED_SLOT:
        return False
    if reads_router_object(index, site, slot, router_object):
        return True
    variables = frozenset({rule.router_named} if rule.router_named is not None else ())
    for producer, _ in producer_paths(index, site, slot, replace(PRODUCER_OBJECT, declared=stops)):
        if producer.caller is not None and producer.identity in stops:
            return True
        if named_module(index, producer.ended_at, variables) is not None:
            return True
    return False


def reads_router_object(
    index: ValueIndex, site: Mapping[str, Any], slot: int, held: RouterObject | None
) -> bool:
    """Whether the argument at `slot` reads the object `held` names: the name or a member of
    it, or the result of a call on the name that a value model states returns its receiver
    (`admin.site.urls`, a property, where the facts know the type of the name)."""
    argument = (site.get("arguments") or [None])[slot]
    if held is None or names_router_object(held, argument):
        return held is not None
    source = argument.get("source") if isinstance(argument, Mapping) else None
    if source is None:
        return False
    caller = str(site["caller"])
    stated = index.code.fold(StatedReturns)
    return any(
        made.get("receiver_field") == held.field and _returns_receiver(stated.of(made))
        for ordinal in index.edges.producers.get((caller, int(str(source))), ())
        if (made := index.calls.sites.get((caller, ordinal))) is not None
    )


def _returns_receiver(stated: tuple[str, int] | None) -> bool:
    return stated is not None and stated[0] == RETURNS_RECEIVER


def named_module(index: ValueIndex, ended: Answer | None, variables: frozenset[str]) -> str | None:
    """The module a value the walk ended at names (`router_named`, D02), as the descriptor its
    variables are members of: a string by its dotted name (a module not in the scan too, whose
    variable no write holds); the module object, a symbol, where one of `variables` is written
    on it in the scanned code (a class, `V.as_view()`'s value, has no such variable). None for
    anything else."""
    if not variables or ended is None or ended.kind != LITERAL or not isinstance(ended.value, str):
        return None
    if ended.literal_kind != SYMBOL:
        return type_descriptor(ended.value)
    written = (
        field
        for variable in variables
        if (field := ended.value + variable + ".") in index.writes.constants
        or field in index.writes.produced
        or field in index.edges.writers
    )
    return ended.value if next(written, None) is not None else None


def router_producers(
    index: ValueIndex,
    router_types: frozenset[str],
    ancestors: Mapping[str, Sequence[tuple[str, str, bool]]],
    configuring: frozenset[tuple[str, str, str]] = frozenset(),
) -> frozenset[tuple[str, str]]:
    """The calls that MAKE a router, as the producer reader's `declared` stops (spec §3c),
    derived from the facts by type in one pass over the sites: every call whose body this
    module does not read and whose declared return is a router type, and every constructor
    of a class the facts show implementing one (`ancestors`, the dispatch hierarchy).

    A module method that returns a router is not one: it hands back a router something in
    its body made, and the walk descends into it, which is what lets a route and a mount in
    two methods meet at the call that made the router. Nor is a call that returns its own
    receiver (`configuring`, the catalog's `returns_receiver` calls: `router.errorHandler(…)`):
    it hands back the router it was called on, and the walk goes on through that receiver
    (coordinator ruling 2026-10-31: identity wins over the return type)."""
    found: set[tuple[str, str]] = set()
    library = unscanned(index)
    stated_new = index.code.fold(StatedReturns).new
    for site in index.calls.sites.values():
        call = (str(site.get("owner")), str(site["name"]))
        descriptor = site.get("descriptor")
        if call in found or not descriptor or (*call, str(descriptor)) in configuring:
            continue
        stated = stated_new.get(call)
        if stated is not None:
            # A call a value model states returns a new object (`returns_new`).
            if is_a(stated, router_types, ancestors):
                found.add(call)
        elif site["name"] == "<init>":
            if is_a(call[0], router_types, ancestors):
                found.add(call)
        elif call in library:
            returned = returned_type(str(descriptor))
            if returned is not None and is_a(returned, router_types, ancestors):
                found.add(call)
    return frozenset(found)


def is_a(
    type_: str,
    router_types: frozenset[str],
    ancestors: Mapping[str, Sequence[tuple[str, str, bool]]],
) -> bool:
    seen = {type_}
    frontier = [type_]
    while frontier:
        current = frontier.pop()
        if current in router_types:
            return True
        for parent, _, _ in ancestors.get(current, ()):
            if parent not in seen:
                seen.add(parent)
                frontier.append(parent)
    return False


def programs_of(workspace: Workspace, index: ValueIndex) -> dict[tuple[str, int], str]:
    """Each program the module's build declares (`module.entry_points`, design
    2026-11-06-reading-decorators §4 and §7a), by the call whose result its target names:
    `"sextant.cli.app:cli"` names the module-level name `cli`, the field
    `sextant/cli/app#cli.`, and the call whose result is written to it. Extras
    (`"a.b:main [extra]"`) are not part of the target. A target naming a function, an
    attribute path (`a.b:obj.attr`) or a name no call in the module writes names no call: such
    a program is not one this catalog's routers can be."""
    targets: dict[str, str] = {}
    for row in workspace.query("entry_points"):
        written = row["entry_points"]
        declared = json.loads(written) if isinstance(written, str) else written
        if not isinstance(declared, Mapping):
            continue
        for name, target in sorted(declared.items()):
            module, _, attribute = str(target).split("[", 1)[0].strip().partition(":")
            if module and attribute.isidentifier():
                targets.setdefault(type_descriptor(module) + attribute + ".", str(name))
    found: dict[tuple[str, int], str] = {}
    if not targets:
        return found
    for row in workspace.query("field_writes"):
        program = targets.get(str(row["field"]))
        value = row["value"]
        value = json.loads(value) if isinstance(value, str) else value
        source = value.get("source") if isinstance(value, Mapping) else None
        if program is None or source is None:
            continue
        writer = str(row["written_by"])
        for ordinal in index.edges.producers.get((writer, int(str(source))), ()):
            found.setdefault((writer, ordinal), program)
    return found


def router_of(made: tuple[str, str, int], path: Path) -> Router | None:
    """A router as a `Place` names it: the call that made it and the path it was reached on,
    or None for one handed in from outside — two such parameters are two names, and the
    caller outside the module may hand both the same router, so it may be any router
    (`OI-263`)."""
    return (made, path) if made[0] == "call" else None


def same_router(router: Router, other: Router) -> bool:
    """Whether two `Place` routers are one object: the same producer reached on agreeing
    paths (the user's ruling, 2026-10-30; the mount join's own test, `Path.joined`). Two calls
    of one factory helper run its producer twice, so their paths choose two calls of the
    helper and the routers are two (final review I1)."""
    return router[0] == other[0] and router[1].joined(other[1]) is not None


def identity(producer: Producer) -> tuple[str, str, int] | None:
    """Which object a producer-reader end names: the call that made it, or — for a router
    handed in from outside — the parameter it arrived at, `(method, index)`, the same object
    wherever it is read on agreeing paths. None for an end that names neither. The method is
    always the second element, for the callers that hand it back (`_unmounted`)."""
    if producer.caller is not None and producer.ordinal is not None:
        return ("call", producer.caller, producer.ordinal)
    if producer.parameter is not None and producer.reason == EXTERNAL:
        return ("parameter", producer.parameter[0], producer.parameter[1])
    return None
