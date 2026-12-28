"""Names the class a call runs a method of, where no body of it was read.

- A type file states classes only a type checker sees (`@type_check_only`, `request.POST` as an
  `_ImmutableQueryDict`): the target is the real class it stands for.
- A Python class every member of which was read, and that has no such member
  (`description.value_fn`, `value_fn` a field of a class below `Description`;
  `order.watchers.live()`, where `live` is a method of one manager of the project): the line
  never runs on an object of it. No target rather than a wrong one. A library's class is one as
  a class of the module is: its header lists its functions, and its facts the names its body
  writes and its methods set on the object (D00 §5 `type_header`). A class of the module below a
  library's is not one: the library may write names on it when the program runs.
- A class with a parent the code gives as a value (`Base = make()`) may have a method no class
  read has, and that method may be one of the module's own: what the call runs is not known.
  Below a library class the code names, the call leaves the module, and its target stays.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.class_names import checker_only
from sextant.application.resolve.base.dispatch import SPECIAL, VIRTUAL, Dispatch, dispatch_of
from sextant.domain.symbols import (
    SETTER_SUFFIX,
    bare_descriptor,
    member_name,
    nested_type,
    owner_of,
)

# What answers a read of a name no class of the order has.
_ANSWERS_ANY_NAME = frozenset({"__getattr__", "__getattribute__"})
# What a library class that sets names worked out when the program runs has
# (`library_members.ANY_NAME`).
_SETS_ANY_NAME = "__dict__"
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
        """Whether `owner` is a class whose every member was read and `name` is none of them."""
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
        may_add = not item and self._parent_may_add(owner, order)
        if any(
            one not in dispatch.scanned and (one not in dispatch.header_names or may_add)
            for one in order
        ):
            return False
        names = frozenset().union(*map(self._names, order))
        if name in names or (not item and _ANSWERS_ANY_NAME & names):
            return False
        if item or not self._sets_any(order):
            return True
        # What the class sets may be `name`, unless that is the name of a class below it.
        return any(
            name in self._names(one)
            for below in dispatch.subtypes.get(owner, ())
            for one in dispatch.order_through_headers(below)[0]
        )

    def _parent_may_add(self, owner: str, order: Sequence[str]) -> bool:
        """Whether a library parent of `owner`, a class of the module, may write names on it when
        the program runs (`link("Page", back="book")`); the platform's classes write none."""
        dispatch = self.dispatch
        return owner in dispatch.scanned and not dispatch.platform.issuperset(
            one for one in order if one not in dispatch.scanned
        )

    def _sets_any(self, order: Sequence[str]) -> bool:
        # The platform's type files state the name of `type` itself, which sets nothing.
        return any(
            _SETS_ANY_NAME in self.attributes.get(one, ()) and one not in self.dispatch.platform
            for one in order
        )

    def may_have(self, owner: str, name: str) -> bool:
        """Whether `owner` has `name` only as one it, or a library parent of it, may set when the
        program runs: every class of its order was read, and none states the name."""
        if not self.dispatch.rules.attributes_by_name or name.startswith(("<", "__")):
            return False
        order, unread = self.dispatch.order_through_headers(owner)
        names = frozenset().union(*map(self._names, order))
        return (
            unread is None
            and name not in names
            and not _ANSWERS_ANY_NAME & names
            and (self._sets_any(order) or self._parent_may_add(owner, order))
        )

    def _names(self, owner: str) -> frozenset[str]:
        """Every name the class `owner` itself has."""
        return (
            self.attributes.get(owner, frozenset())
            | self.dispatch.declared_names.get(owner, frozenset())
            | self.dispatch.header_names.get(owner, frozenset())
        )

    def owner_of(self, owner: str, name: str) -> str:
        """The class a target of a call or read of `name` on `owner` names."""
        if owner in self.checker_only and not name.startswith("<"):
            return self._running(owner, name) or owner
        return owner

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
    """The names each class holds a value under: the fields it declares, those code writes or
    stores from outside (`x.url = v`, the call of the setter `url=`), and the classes its body
    names."""
    found: dict[str, set[str]] = defaultdict(set)
    for query, column in (("declared_symbols", "symbol"), ("field_writes", "field")):
        for row in workspace.query(query):
            bare = "" if row[column] is None else bare_descriptor(str(row[column]))
            owner = owner_of(bare) if bare.endswith(".") and not bare.endswith(").") else None
            if owner is not None:
                found[owner].add(member_name(bare))
            elif (nested := nested_type(bare)) is not None:
                found[nested[0]].add(nested[1])
    for row in workspace.query("call_sites"):
        name = str(row["name"])
        if row["owner"] is not None and name.endswith(SETTER_SUFFIX):
            found[str(row["owner"])].update((name, name.removesuffix(SETTER_SUFFIX)))
    return {owner: frozenset(names) for owner, names in found.items()}


def runs_nothing(names: NamedTargets, site: dict[str, object]) -> bool:
    """Whether `site`, a call on a value of a type its facts or its binding name, or a
    `super().m()`, names a method that type does not have."""
    if site["invoke_kind"] not in (VIRTUAL, SPECIAL) or site["owner"] is None:
        return False
    owner, name = bare_descriptor(str(site["owner"])), str(site["name"])
    return names.lacks(owner, name)


def ends_unknown(names: NamedTargets, site: dict[str, object]) -> bool:
    """Whether `site` may run a method of a parent the code gives as a value."""
    if site["invoke_kind"] not in (VIRTUAL, SPECIAL) or site["owner"] is None:
        return False
    return any(
        names.not_known(owner, str(site["name"])) for owner in names.dispatch.next_owners(site)
    )
