"""Names the class a call runs a method of, where no body of it was read.

- A type file states classes only a type checker sees (`@type_check_only`, `request.POST` as an
  `_ImmutableQueryDict`): the target is the real class it stands for.
- A method that a library type does not have and a class below it does (`order.watchers.live()`,
  where `live` is a method of one manager of the project): the object is of a class below, so a
  target on the library type names a method that does not exist. It is none. With no class below
  that has it, the name may be an attribute the library sets on its objects
  (`response.status_code`), which a type header does not list: the target stays, except on a
  call, which reads no attribute (D00 §5 `read`), and beside another class the value may be of
  whose name a class below has (`AbstractBaseUser | AnonymousUser`, `nick` a field of the
  project's `User`): the name is the project's.
- A Python class every member of which was read, and that has no such member
  (`description.value_fn`, `value_fn` a field of a class below `Description`): the line never
  runs on an object of it. No target rather than a wrong one. A library's class is one only for
  `x[key]`: Python looks for the method of an item on the class, never on the object, so what
  the library sets on its objects does not count.
- A class with a parent the code gives as a value (`Base = make()`) may have a method no class
  read has, and that method may be one of the module's own: what the call runs is not known.
  Below a library class the code names, the call leaves the module, and its target stays.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.class_names import checker_only
from sextant.application.resolve.base.dispatch import SPECIAL, VIRTUAL, Dispatch, dispatch_of
from sextant.domain.symbols import bare_descriptor, member_name, nested_type, owner_of

# What answers a read of a name no class of the order has.
_ANSWERS_ANY_NAME = frozenset({"__getattr__", "__getattribute__"})
# What `x[key]` runs: a method of the class, which nothing else stands for (`for` without an
# `__iter__` runs `__getitem__`).
_ITEM_METHODS = frozenset({"__getitem__", "__setitem__", "__delitem__"})


@dataclass(frozen=True)
class NamedTargets:
    dispatch: Dispatch
    checker_only: frozenset[str]
    # Each Python class of the module to the names of its attributes, written or declared.
    attributes: dict[str, frozenset[str]] = field(default_factory=dict)
    # `lacks`' answers.
    _lacking: dict[tuple[str, str], bool] = field(default_factory=dict, compare=False, repr=False)

    def lacks(self, owner: str, name: str) -> bool:
        """Whether `owner` is a class whose every member was read and `name` is none of them. A
        library's own class is one only for an item's method: it may set an attribute on its
        objects that its header does not list, where the platform's type files state every
        one."""
        if not self.dispatch.rules.attributes_by_name:
            return False
        if name.startswith(("<", "__")) and name not in _ITEM_METHODS:
            return False
        key = (owner, name)
        if key not in self._lacking:
            self._lacking[key] = self._lacks(owner, name)
        return self._lacking[key]

    def _lacks(self, owner: str, name: str) -> bool:
        dispatch = self.dispatch
        if owner == dispatch.root:
            return True  # `object` has the methods the language calls, and no other.
        order, unread = dispatch.order_through_headers(owner)
        if unread is not None:
            return False
        item = name in _ITEM_METHODS
        for one in order:
            if one in dispatch.scanned:
                names = self.attributes.get(one, frozenset()) | dispatch.declared_names.get(
                    one, set()
                )
            elif (item or one in dispatch.platform) and one in dispatch.header_names:
                names = dispatch.header_names[one]
            else:
                return False
            if name in names or (not item and _ANSWERS_ANY_NAME & names):
                return False
        return True

    def owner_of(self, owner: str, name: str, called: bool = False) -> str | None:
        """The class a target of a call of `name` on `owner` names; None where no class of
        its lookup order has it and `name` is `called`, not read, or a class below it has
        it, or it is a method of a class of the module that shares a parent with it (Django
        makes a relation's manager from the project's). `owner`
        itself for a type of the module, one whose order was not all read, and a method the
        language calls (`__iter__`, which another may stand for)."""
        dispatch = self.dispatch
        if owner in self.checker_only and not name.startswith("<"):
            running = self._running(owner, name)
            if running is not None:
                return running
        if owner not in dispatch.header_names or name.startswith(("<", "__")):
            return owner
        order, unread = dispatch.order_through_headers(owner)
        if any(name in dispatch.header_names.get(one, ()) for one in order):
            return owner
        read = unread is None and all(one in dispatch.header_names for one in order)
        any_name = any(_ANSWERS_ANY_NAME & dispatch.header_names.get(one, set()) for one in order)
        if not read or any_name:
            return owner
        if called:
            return None
        if any(self._writes(one, name) for one in dispatch.subtypes.get(owner, ())):
            return None
        beside = {
            one
            for parent in order[1:]
            for one in dispatch.scanned.intersection(dispatch.subtypes.get(parent, ()))
        }
        return (
            None if any(name in dispatch.declared_names.get(one, ()) for one in beside) else owner
        )

    def not_known(self, owner: str, name: str) -> bool:
        """Whether `owner`'s lookup order ends at a value (`Dispatch.ends_at_value`), and no
        class before that end has `name` or answers for any name."""
        dispatch = self.dispatch
        if name.startswith(("<", "__")) and name not in _ITEM_METHODS:
            return False
        order, unread = dispatch.order_through_headers(owner)
        return dispatch.ends_at_value(unread) and not any(
            wanted in dispatch.header_names.get(one, ()) or self._writes(one, wanted)
            for one in order
            for wanted in (name, *_ANSWERS_ANY_NAME)
        )

    def _running(self, owner: str, name: str) -> str | None:
        """The class a program makes in place of `owner`, a class only a type checker sees: the
        first real one of its order that has `name`, itself or by a parent."""
        dispatch = self.dispatch
        for one in dispatch.order_through_headers(owner)[0]:
            if one not in self.checker_only and any(
                name in dispatch.header_names.get(parent, ()) or self._writes(parent, name)
                for parent in dispatch.order_through_headers(one)[0]
                if parent not in self.checker_only
            ):
                return one
        return None

    def _writes(self, owner: str, name: str) -> bool:
        return name in self.dispatch.declared_names.get(owner, ()) or name in self.attributes.get(
            owner, ()
        )

    def stated(self, owner: str, name: str) -> bool:
        """Whether `name` on `owner` is more than an attribute the library may set: a class of
        `owner`'s order has it, or not every class of the order was read."""
        dispatch = self.dispatch
        if owner not in dispatch.header_names or name.startswith(("<", "__")):
            return True
        order, unread = dispatch.order_through_headers(owner)
        return unread is not None or any(
            name in dispatch.header_names.get(one, (name,)) or self._writes(one, name)
            for one in order
        )


def named_targets(workspace: Workspace) -> NamedTargets:
    """The names of the load, read once."""
    return workspace.once(_named_targets)


def _named_targets(workspace: Workspace) -> NamedTargets:
    dispatch = dispatch_of(workspace)
    return NamedTargets(
        dispatch,
        checker_only(workspace),
        _attributes(workspace) if dispatch.rules.attributes_by_name else {},
    )


def _attributes(workspace: Workspace) -> dict[str, frozenset[str]]:
    """The names each class holds a value under: the fields it declares, those code writes, and the
    classes its body names."""
    found: dict[str, set[str]] = defaultdict(set)
    for query, column in (("declared_symbols", "symbol"), ("field_writes", "field")):
        for row in workspace.query(query):
            bare = "" if row[column] is None else bare_descriptor(str(row[column]))
            owner = owner_of(bare) if bare.endswith(".") and not bare.endswith(").") else None
            if owner is not None:
                found[owner].add(member_name(bare))
            elif (nested := nested_type(bare)) is not None:
                found[nested[0]].add(nested[1])
    return {owner: frozenset(names) for owner, names in found.items()}


def runs_nothing(names: NamedTargets, site: dict[str, object]) -> bool:
    """Whether `site`, a call on a value of a type its facts or its binding name, or a
    `super().m()`, names a method that type does not have."""
    if site["invoke_kind"] not in (VIRTUAL, SPECIAL) or site["owner"] is None:
        return False
    owner, name = bare_descriptor(str(site["owner"])), str(site["name"])
    return names.owner_of(owner, name, not site.get("read")) is None or names.lacks(owner, name)


def ends_unknown(names: NamedTargets, site: dict[str, object]) -> bool:
    """Whether `site` may run a method of a parent the code gives as a value."""
    if site["invoke_kind"] not in (VIRTUAL, SPECIAL) or site["owner"] is None:
        return False
    return any(
        names.not_known(owner, str(site["name"])) for owner in names.dispatch.next_owners(site)
    )
