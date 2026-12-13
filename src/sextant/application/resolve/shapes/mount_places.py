"""Defines the prefix values a mount reading yields."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sextant.application.resolve.shapes.inbound_routes import UNREAD_PREFIX
from sextant.application.resolve.shapes.mount_rules import MountRule
from sextant.application.resolve.values import Path
from sextant.domain.closed_sets import Resolution

# The named hole a program's name is where no entry point names the router (design
# 2026-11-06-reading-decorators §4): the program is named by how it is installed.
UNREAD_PROGRAM = "<program>"
# A template whose LAST piece is a hole (`{}`, `{name}`, `${…}`): what it ends with is unread.
_UNREAD_END = re.compile(r"\{[^{}]*\}$")
# Where the catalog's `router_object` is served, in the list tree (`ListTree.list_tree`).
_OBJECT_KEY = ("\x00router_object", -1)

_STRENGTH = (
    str(Resolution.RESOLVED),
    str(Resolution.NARROWED),
    str(Resolution.PARTIAL),
    str(Resolution.UNRESOLVED),
)


@dataclass(frozen=True)
class MountPath:
    """One way a mount call is reached: the call whose RECEIVER is the router it mounts on
    (the mount route's root, or the mount call itself) and where its path is read. A mount
    call in a helper, walked back to each caller's route (`ChainEnd.path`), is one of these
    per caller, each read on its own path."""

    parent: Mapping[str, Any] | None
    # `(site, slot)` the mount path is read at; None where the mount names no path (a route
    # with none, which mounts at the parent's root).
    prefix: tuple[Mapping[str, Any], int] | None
    # The mount path is a pattern (the route's `url_is`).
    pattern: bool = False
    # The path the chain walk took to the mount route's root (`ChainEnd.path`).
    within: Path | None = None
    # A mount path the walk captured without a position to read it at: not read.
    unread: bool = False
    # `(site, slot)` the mount's host is read at (`host_arg`); None for a mount with no host.
    host: tuple[Mapping[str, Any], int] | None = None
    # The order the mount route was given, as the engine reads a route's order, or None for
    # its registration order: where the mount stands among the parent's own routes.
    order: Any = None
    # A `chain_result` mount's chain end: the call whose result is the router it mounts.
    made: Mapping[str, Any] | None = None
    # The mount's own word where its route reads no argument for one and the catalog's
    # `path_fallback` names it from the handler (design 2026-11-06-reading-decorators §3c).
    named: str | None = None
    # The argument of `parent` that is the router mounted on (`parent_arg`); None where the
    # router mounted on is `parent`'s receiver.
    parent_arg: Any = None


@dataclass(frozen=True)
class Mount:
    """One mount call found: the rule it matched, the call itself, and every way it is
    reached (`MountPath`), one per chain end the walk gave for it."""

    rule: MountRule
    site: Mapping[str, Any]
    paths: tuple[MountPath, ...]

    @property
    def key(self) -> tuple[str, int]:
        return (str(self.site["caller"]), int(str(self.site["ordinal"])))


@dataclass(frozen=True)
class UnreadPrefix:
    """Why a prefix is the named hole: the mount call, the argument its prefix is read at, and
    what that argument read as (`mount_prefix`, D01)."""

    mount: str
    mount_ordinal: int
    at: str
    at_ordinal: int
    argument: int
    read: str


# Where a route is served under a prefix: one `(router, mount)` step per router, the
# outermost first, `router` the call that made it (`_identity`) with the path it was reached
# on (`_router`) or None for a router that may be any, and `mount` the place
# `((method, ordinal), order)` on that router of the mount route that serves the next one;
# None on the last step, the router the route itself is on.
Router = tuple[tuple[str, str, int], Path]
Place = tuple[tuple[Router | None, tuple[tuple[str, int], Any] | None], ...]
# The place of a route on a router nothing names.
ANY_ROUTER: Place = ((None, None),)


@dataclass(frozen=True)
class Prefix:
    """A prefix a route serves under, or None for the router's root, with its own word, and
    the mounts whose prefix in it was not read. `places` says on which routers, through which
    mounts (`Place`), and is not part of what the prefix is: empty where nothing was read."""

    text: str | None
    resolution: str
    unread: tuple[UnreadPrefix, ...] = ()
    places: frozenset[Place] = field(default=frozenset(), compare=False)
    # Where in `text` a mount refusing `empty_path` ended with an empty prefix of its own: a
    # route whose served path is empty from there on is refused (`EMPTY_PATH`).
    empty_after: tuple[int, ...] = ()
    # The paths a held prefix was read on (`router_holds`), each a choice of the calls that
    # built the router: folded into the router's `places` path, so whatever else is read on
    # the route is read on the same call (M-1). Not part of what the prefix is.
    read_on: frozenset[Path] = field(default=frozenset(), compare=False)
    # The paths each mount's own prefix value was read on, joined across the mounts the prefix
    # is behind (`Nesting.behind`): the calls that gave this prefix its words. Read only to say
    # which calls a row's registration ran through (OI-368, task 10b re-review R1-1); empty where
    # no value was walked. Not part of what the prefix is.
    chosen_on: frozenset[Path] = field(default=frozenset(), compare=False)
    # The host the routes are served on (`host_arg`, OI-368): `(text, resolution)`, the text
    # None where the walk read no string whole (never guessed); None for every host. Part of
    # what the prefix is: one router served on two hosts serves twice.
    host: tuple[str | None, str] | None = None


ROOT = Prefix(None, str(Resolution.RESOLVED))


def weaker(one: str, other: str) -> str:
    """The weaker of two resolution words."""
    return max(one, other, key=_STRENGTH.index)


def hole_at(call: Mapping[str, Any], at: MountPath, read: str) -> Prefix:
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
