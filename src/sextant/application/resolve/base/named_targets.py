"""Names the class a call on a library type runs a method of, where no body of it was read.

- A type file states classes only a type checker sees (`@type_check_only`, `request.POST` as an
  `_ImmutableQueryDict`): the target is the real class it stands for.
- A method that a library type does not have and a class below it does (`order.watchers.live()`,
  where `live` is a method of one manager of the project): the object is of a class below, so a
  target on the library type names a method that does not exist. It is none. With no class below
  that has it, the name may be an attribute the library sets on its objects
  (`response.status_code`), which a type header does not list: the target stays, except on a
  call that writes arguments, which reads no attribute.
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

    def owner_of(self, owner: str, name: str, passes: bool = False) -> str | None:
        """The class a target of a call of `name` on `owner` names; None where no class of
        its lookup order has the method and the call `passes` arguments or a class below it has
        it, or a class of the module that shares a parent with it does (Django makes a
        relation's manager from the project's). `owner`
        itself for a type of the module, one whose order was not all read, and a method the
        language calls (`__iter__`, which another may stand for)."""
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
        if not read or any_name:
            return owner
        if passes:
            return None
        below = {*dispatch.subtypes.get(owner, ())}
        for parent in order[1:]:
            below.update(dispatch.scanned.intersection(dispatch.subtypes.get(parent, ())))
        return None if any(name in dispatch.declared_names.get(one, ()) for one in below) else owner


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
        and names.owner_of(
            bare_descriptor(str(site["owner"])), str(site["name"]), bool(site["arguments"])
        )
        is None
    )
