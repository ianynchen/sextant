"""Answers is-a questions over the module's type graph."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dependencies import resolved_by_the_build_tool
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.domain.symbols import bare_descriptor

# `TypeLattice.assignable`'s three answers.
ASSIGNABLE = "assignable"
NOT_ASSIGNABLE = "not_assignable"
UNREAD = "unread"


class TypeLattice:
    """The module's type hierarchy, as the bean rungs read it: each type's direct supertypes
    (`dispatch.ancestry_of`), and which types were READ — scanned (the module, a reactor
    sibling, an opted-in library), or a dependency whose class-file header was read
    (`type_header`). A type outside both was not read: its supertypes are not known. `own`
    are the module's types and its siblings'; `resolved` whether the build tool answered the
    module's classpath, so every type a jar holds had its header read. The platform's root class is never a
    recorded supertype (D00 §5), so a walk ends at the last type that names one."""

    def __init__(
        self,
        ancestors: Mapping[str, Sequence[tuple[str, str, bool]]],
        scanned: frozenset[str],
        headers: frozenset[str],
        own: frozenset[str],
        resolved: bool,
    ) -> None:
        self._ancestors = ancestors
        self._read = scanned | headers
        self._own = own
        self._resolved = resolved
        self._answers: dict[tuple[str, str], str] = {}

    def is_read(self, bare: str) -> bool:
        """Whether this type's own place in the hierarchy was read."""
        return bare in self._read

    def assignable(self, child: str, declared: str) -> str:
        """Whether a value of `child` can be given where `declared` is asked for.
        `ASSIGNABLE` where the walk from `child` reaches `declared`. `NOT_ASSIGNABLE` where it
        does not and either every type on the walk was read, or no type the walk left unread
        can reach `declared`:
        - `declared` is the module's own or a sibling's: no dependency extends a type of the
          module that depends on it;
        - `declared` was read and the classpath was resolved: every type a jar holds then has
          its header, so a type with none is the platform's, and a platform type extends
          nothing in a jar or in the module.
        `UNREAD` otherwise: a type whose supertypes are not known may reach `declared`."""
        key = (child, declared)
        if key not in self._answers:
            self._answers[key] = self._walk(child, declared)
        return self._answers[key]

    def _walk(self, child: str, declared: str) -> str:
        seen: set[str] = set()
        pending = [child]
        unread = False
        while pending:
            current = pending.pop()
            if current == declared:
                return ASSIGNABLE
            if current in seen:
                continue
            seen.add(current)
            unread = unread or current not in self._read
            pending.extend(ancestor for ancestor, _, _ in self._ancestors.get(current, ()))
        if not unread or declared in self._own:
            return NOT_ASSIGNABLE
        if self._resolved and declared in self._read:
            return NOT_ASSIGNABLE
        return UNREAD


def type_lattice(workspace: Workspace) -> TypeLattice:
    """The module's `TypeLattice`, built once per load (GUIDELINES §8.7): the hierarchy
    `dispatch_of` already read, one read of the dependency headers and of the module's own
    types, and whether the build tool resolved the classpath."""
    return workspace.once(_lattice)


def _lattice(workspace: Workspace) -> TypeLattice:
    dispatch = workspace.once(dispatch_of)
    headers = frozenset(
        bare_descriptor(str(row["symbol"])) for row in workspace.query("type_headers")
    )
    own = frozenset(bare_descriptor(str(row["symbol"])) for row in workspace.query("own_types"))
    return TypeLattice(
        dispatch.ancestors,
        frozenset(dispatch.scanned),
        headers,
        own,
        resolved_by_the_build_tool(workspace),
    )
