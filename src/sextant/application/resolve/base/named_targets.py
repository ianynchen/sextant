"""Names the class a call on a library type runs a method of, where no body of it was read.

- A type file states classes only a type checker sees (`@type_check_only`, `request.POST` as an
  `_ImmutableQueryDict`): the target is the real class it stands for.
- A library type whose whole lookup order was read, and that has no such method, runs none
  (`order.watchers.live()`, where `live` is a method of one manager of the project): a target
  there names a method that does not exist, so it is none.
"""

from dataclasses import dataclass

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.class_names import checker_only
from sextant.application.resolve.base.dispatch import VIRTUAL, Dispatch, dispatch_of
from sextant.domain.symbols import bare_descriptor

# What answers a read of a name no class of the order has.
_ANSWERS_ANY_NAME = frozenset({"__getattr__", "__getattribute__"})


@dataclass(frozen=True)
class NamedTargets:
    dispatch: Dispatch
    checker_only: frozenset[str]

    def owner_of(self, owner: str, name: str) -> str | None:
        """The class a target of a call of `name` on `owner` names; None where no class of
        its lookup order has the method. `owner` itself for a type of the module, one whose
        order was not all read, and a method the language calls (`__iter__`, which another
        may stand for)."""
        dispatch = self.dispatch
        if owner not in dispatch.header_names or name.startswith(("<", "__")):
            return owner
        order, unread = dispatch.order_through_headers(owner)
        having = {one for one in order if name in dispatch.header_names.get(one, ())}
        if having:
            real = having - self.checker_only
            if owner not in self.checker_only or not real:
                return owner
            return next(
                (
                    one
                    for one in order
                    if one not in self.checker_only
                    and real.intersection(dispatch.order_through_headers(one)[0])
                ),
                owner,
            )
        read = unread is None and all(one in dispatch.header_names for one in order)
        any_name = any(_ANSWERS_ANY_NAME & dispatch.header_names.get(one, set()) for one in order)
        return None if read and not any_name else owner


def named_targets(workspace: Workspace) -> NamedTargets:
    """The names of the load, read once."""
    return workspace.once(_named_targets)


def _named_targets(workspace: Workspace) -> NamedTargets:
    return NamedTargets(dispatch_of(workspace), checker_only(workspace))


def runs_nothing(names: NamedTargets, site: dict[str, object]) -> bool:
    """Whether `site`, a call on a value of a type its facts or its binding name, names a
    method that type does not have."""
    return (
        site["invoke_kind"] == VIRTUAL
        and site["owner"] is not None
        and names.owner_of(bare_descriptor(str(site["owner"])), str(site["name"])) is None
    )
