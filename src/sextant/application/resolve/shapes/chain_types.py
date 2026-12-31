"""The types a chain of a catalog can be on, so that a call on any other type is not walked back
from (`chains._walk_back`, spec 2026-12-30 §2).

A chain is on what its first call gives, then on what each later call of it gives there. The
code writes what a call gives: the return in the method's descriptor, or the written
return of the function or of its type header."""

from collections.abc import Callable, Collection, Iterable, Mapping
from functools import cache
from typing import Any

from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.type_lattice import ASSIGNABLE, UNREAD, type_lattice
from sextant.application.resolve.base.value_index import INIT, ValueIndex
from sextant.application.resolve.base.written_types import AWAIT, TypeReads
from sextant.domain.symbols import returned_type
from sextant.domain.type_solving import AWAITABLES

_NONE = "builtins/None#"


def other_types(
    index: ValueIndex,
    started: Iterable[Mapping[str, Any]],
    methods: Mapping[str, Collection[tuple[str, ...] | None]],
    stated: Collection[str],
) -> Callable[[str], bool]:
    """Whether a type is one no chain can be on. `started` are the calls that start a chain,
    `methods` each method a chain is made of with the owners each entry of it names (None:
    any), `stated` the types the catalog names.

    A type is another only where it is no parent of a type of the chain, no class below one, no
    structural type, has no class below both, and the parents of both are all read (`_apart`).
    Where a call of the chain gives no known type, no type is known to be another."""
    dispatch = index.dispatch
    held = None if dispatch is None else _chain_types(index, dispatch, started, methods, stated)
    if dispatch is None or held is None:
        return lambda type_: False
    apart = _apart(index, dispatch)
    return cache(lambda type_: type_ != dispatch.root and all(apart(one, type_) for one in held))


def _apart(index: ValueIndex, dispatch: Dispatch) -> Callable[[str, str], bool]:
    """Whether the code read says that no object is of both of two types."""
    is_a: Callable[[str, str], bool | None]
    if index.rules.type_headers:
        is_a = index.code.fold(Overloads).is_a
    else:
        lattice = type_lattice(index.code.workspace)

        def is_a(one: str, other: str) -> bool | None:
            return (
                None if (found := lattice.assignable(one, other)) == UNREAD else found == ASSIGNABLE
            )

    below = dispatch.subtypes
    return lambda one, other: (
        is_a(one, other) is False
        and is_a(other, one) is False
        and set(below.get(one, ())).isdisjoint(below.get(other, ()))
    )


def _chain_types(
    index: ValueIndex,
    dispatch: Dispatch,
    started: Iterable[Mapping[str, Any]],
    methods: Mapping[str, Collection[tuple[str, ...] | None]],
    stated: Collection[str],
) -> set[str] | None:
    """The types a chain can be on; None where a call of it gives no known type."""
    gives = (
        _written_gives(index, dispatch)
        if index.rules.type_headers
        else _descriptor_gives(index, dispatch)
    )
    called = sorted({str(one["name"]) for one in index.calls.sites.values()} & set(methods))
    found: set[str] = set()
    pending = list(stated)
    for site in started:
        owner = str(site["owner"])
        given = {owner} if site["name"] == INIT else gives(owner, str(site["name"]), True)
        if given is None:
            return None
        # A function of a module is called on no object.
        on = given if site.get("invoke_kind") == "static" else {*given, owner}
        if not on:
            return None
        pending.extend(on)
    while pending:
        type_ = pending.pop()
        if type_ in found:
            continue
        if type_ == dispatch.root:
            return None
        found.add(type_)
        # The code awaits an object of the type, or calls a method of the chain on it.
        for name in (AWAIT, *called):
            if name != AWAIT and not any(
                owners is None or type_ in owners for owners in methods[name]
            ):
                continue
            given = gives(type_, name, False)
            if given is None:
                return None
            pending.extend(given)
    return found


# What a call of a method gives on a type, by the type and the method's name: no type where it
# gives none, None where it is not known. The last argument: whether the code makes that call, so
# that a method not found is not known either.
type _Gives = Callable[[str, str, bool], set[str] | None]


def _descriptor_gives(index: ValueIndex, dispatch: Dispatch) -> _Gives:
    """The returns the descriptors of the module's own calls write, a call through a parent of
    the type or a class below it too."""
    returns: dict[str, set[tuple[str, str]]] = {}
    for site in index.calls.sites.values():
        if site["owner"] is not None and (given := returned_type(str(site["descriptor"] or "()V"))):
            returns.setdefault(str(site["name"]), set()).add((str(site["owner"]), given))
    apart = _apart(index, dispatch)
    return lambda type_, name, made: {
        given for owner, given in returns.get(name, ()) if owner == type_ or not apart(owner, type_)
    }


def _written_gives(index: ValueIndex, dispatch: Dispatch) -> _Gives:
    """The return written on the first type of the lookup order that has the method."""
    types = index.code.fold(TypeReads)

    def gives(type_: str, name: str, made: bool) -> set[str] | None:
        for one in dispatch.order_through_headers(type_)[0]:
            at = (one, name)
            if f"{one}{name}." in index.declared.static_fields:
                # The name holds what a decorator or an assignment gave it.
                return None
            if at in types.header_overloads or at in types.function_returns:
                overloads = types.header_overloads.get(at) or [((), types.function_returns[at])]
                written = [given and types.mapped(given, type_, one) for _, given in overloads]
                if name == AWAIT:
                    # It is written to return a generator, whose own return `await` gives.
                    written = [given and _last_argument(given) for given in written]
                return _classes(types, written)
            if name in dispatch.declared_names.get(one, ()):
                return None
        return None if made else set()

    return gives


def _last_argument(written: Mapping[str, Any]) -> Mapping[str, Any] | None:
    arguments = written.get("arguments")
    return arguments[-1] if arguments else None


def _classes(types: TypeReads, written: Iterable[Mapping[str, Any] | None]) -> set[str] | None:
    """The classes the `written` returns name, an awaited one's too; None where one names none."""
    found: set[str] = set()
    for one in written:
        if one is None:
            return None
        if one.get("symbol") == _NONE:
            continue
        if one.get("symbol") in AWAITABLES:
            named = _classes(types, [_last_argument(one)])
        else:
            named = {class_ for class_, _, _ in types.declared_classes_of(one)} or None
        if named is None:
            return None
        found |= named
    return found
