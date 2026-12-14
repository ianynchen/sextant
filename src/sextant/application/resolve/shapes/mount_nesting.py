"""Composes a mounted prefix behind its parent's."""

from collections.abc import Mapping

from sextant.application.resolve.shapes.inbound_routes import join_prefix
from sextant.application.resolve.shapes.mount_places import (
    ANY_ROUTER,
    UNREAD_PROGRAM,
    MountPath,
    Prefix,
    Router,
    weaker,
)
from sextant.application.resolve.shapes.mount_rules import MountRules
from sextant.domain.closed_sets import Resolution


class Nesting:
    """Joins a mount's prefix behind the prefixes of the router it is mounted on."""

    def __init__(self, rules: MountRules, programs: Mapping[tuple[str, int], str] | None) -> None:
        self._rules = rules
        # A `root_kind: entry_point` catalog's program names (design
        # 2026-11-06-reading-decorators §4), by the call whose result an entry point names
        # (`programs_of`); None for every other catalog, whose outermost word is as read.
        self._programs = programs

    def behind(self, parent: Prefix, own: Prefix, at: MountPath, made: Router | None) -> Prefix:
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
