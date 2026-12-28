"""Reads the calls that write an attribute of an object by its name, as a setter does."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import Any, NamedTuple, Protocol
from weakref import WeakMethod

from sextant.application.resolve.base.value_index import Code, Kept, Reached, Trail
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.held_values import writes_by
from sextant.application.resolve.values.paths import combine
from sextant.application.resolve.values.terms import RECEIVER, End, Frames, StoreCall
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import bare_descriptor, member_name, owner_of

# `x.a = v` is `type(x).__setattr__(x, "a", v)`; `setattr(x, "a", v)` makes the same call.
_SETATTR = "__setattr__"
_BUILTIN = ("builtins#", "setattr")


class Store(NamedTuple):
    """One such call: its site, the slot of the object written on and the slot of the value,
    the class of that object where the facts or the receiver binding name it, and whether the
    name of the attribute is written."""

    site: tuple[str, int]
    on: int | str
    value: int
    owner: str | None
    named: bool = True


class AttributeStores:
    """The calls of a module that write an attribute by its name. A fold of `Code`."""

    def __init__(self, code: Code) -> None:
        self._classes = code.fold(ClassReads)
        self._module_types = code.fold(TypeReads).module_types
        self._by_name: dict[str, list[Store]] = {}
        # Those whose name is worked out when the program runs: each may write any attribute.
        self._any: list[Store] = []
        for site, row in code.calls.sites.items():
            store = _store(site, row, code.calls.bound_owners.get(site))
            if store is None:
                continue
            name = _written_name(row["arguments"][store.value - 1])
            if name is None:
                self._any.append(store._replace(named=False))
            else:
                self._by_name.setdefault(name, []).append(store)

    def of(self, symbol: str) -> tuple[Store, ...]:
        """The calls that can write the field `symbol`: those of its name, or of a name not
        known, on an object of its class, of one below or above it, or of a class not known. None for
        a name of a module, which is written as a field."""
        stores = (*self._by_name.get(member_name(symbol), ()), *self._any)
        owner = owner_of(bare_descriptor(symbol))
        if not stores or owner is None or owner in self._module_types:
            return ()
        return tuple(one for one in stores if one.owner is None or self._related(one.owner, owner))

    def _related(self, one: str, other: str) -> bool:
        below = self._classes.type_and_below
        return one in below(other) or other in below(one)


def _store(site: tuple[str, int], row: Mapping[str, Any], bound: str | None) -> Store | None:
    count = len(row.get("arguments") or ())
    if (row.get("owner"), row["name"]) == _BUILTIN and count == 3:
        return Store(site, 0, 2, None)
    if row["name"] != _SETATTR:
        return None
    if row.get("invoke_kind") == "static":
        # `object.__setattr__(x, "a", v)`: the class it is looked up on is not the object's.
        return Store(site, 0, 2, None) if count == 3 else None
    owner = row.get("owner")
    return Store(site, RECEIVER, 1, bound if owner is None else str(owner)) if count == 2 else None


def _written_name(entry: Mapping[str, Any]) -> str | None:
    return str(entry["value"]) if entry.get("kind") == "string" else None


type _Asking = frozenset[tuple[str, tuple[str, int]]]


class _ObjectsAt(Protocol):
    """`Objects._objects`."""

    def __call__(
        self, symbol: str, site: tuple[str, int], frames: Frames, asking: _Asking, slot: int | str
    ) -> tuple[tuple[End, ...], bool]: ...


class StoreCalls:
    """The calls that write a field by its name, with the objects each writes on. One per walk."""

    def __init__(self, walk: Walking, objects: _ObjectsAt, asking: _Asking) -> None:
        self._walk = walk
        self._index = walk.index
        self._deps = walk.deps
        # Weak: `Objects` holds this part, and a circle keeps the walk and its index in memory.
        self._objects = WeakMethod(objects)
        self._asking = asking
        self._classes = walk.index.code.fold(ClassReads)
        self._stores = walk.index.code.fold(AttributeStores)
        # Per field and reads in progress, as `Objects._setter_calls`.
        self._calls: Kept[tuple[str, _Asking], tuple[StoreCall, ...]] = Kept()

    def of(self, symbol: str, asking: _Asking) -> tuple[StoreCall, ...]:
        """Every call that writes `symbol` by its name, with the objects it writes on: as
        `Objects._setter_calls_of`. None for the type reader, which reads the class each such
        object is written to have (`field_writes`)."""
        if self._walk.reader.declared_types:
            return ()
        return self._calls.get((symbol, asking), self._deps, self._read, symbol, asking)

    def _read(self, symbol: str, asking: _Asking) -> tuple[tuple[StoreCall, ...], bool]:
        """`of`'s reading of the stores of `symbol`."""
        objects = self._objects()
        assert objects is not None
        found: list[StoreCall] = []
        for one in self._stores.of(symbol):
            ends = objects(symbol, one.site, (), asking, one.on)[0]
            if not one.named:
                # Neither the attribute nor the object is known: it says nothing of this field,
                # as a write by reflection says nothing on the JVM.
                ends = tuple(end for end in ends if end[0] is not None)
            found.append((one.site, one.value, ends, one.named))
        return tuple(found), True

    def on_own(
        self, symbol: str, own: AbstractSet[str] | None, trail: Trail, frames: Frames
    ) -> list[Reached]:
        """What those calls give an object of one of `own`, for a read not placed on one object:
        as a setter's parameter is read at each of its calls. Inexact where the call's object,
        or the name it writes, is not known. A write whose object has a known class is among the field's own writes
        (`BindingWrites.binding_writes`)."""
        # The walk of a store's object may read this field: asked once on a path.
        here = (symbol, (symbol, 0))
        if here in self._asking:
            return []
        written = {
            writer
            for writer in writes_by(self._index, symbol)
            if self._classes.on_another(writer, symbol)
        }
        found: list[Reached] = []
        for site, slot, ends, named in self.of(symbol, self._asking | {here}):
            if site[0] in written:
                continue
            for built, called_on, _, made in ends:
                on_object = combine(trail, called_on)
                if on_object is None or (built is not None and own is not None and made not in own):
                    continue
                answers = self._walk.of_site(self._index.calls.sites[site], slot, on_object, frames)
                found.extend(
                    (path, answer if built is not None and named else replace(answer, inexact=True))
                    for path, answer in answers
                )
        return found
