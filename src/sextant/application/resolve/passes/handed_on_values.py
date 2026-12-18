"""Finds the functions the module hands on as values."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.base.written_types import TypeReads
from sextant.domain.symbols import bare_descriptor, member_name, method_name, owner_of


def function_of(method: str) -> tuple[str, str]:
    """A method as `(owner, name)`, the spelling a value naming it is matched in."""
    bare = bare_descriptor(method)
    return str(owner_of(bare)), method_name(bare)


def handed_on_as_values(
    index: ValueIndex,
    unread: frozenset[tuple[str, int]],
    stated: frozenset[tuple[str, str, str, int]] = frozenset(),
) -> set[tuple[str, str]]:
    """Every function the module hands on as a VALUE to code the walk does not read, as
    `(owner, name)`: a `lambda` entry's body, and a binding nothing writes and declares as no
    field whose name its owner declares a method of — a function a file imports from another
    and uses as a value, read as a field because the file cannot see that it is a function
    (spec 2026-11-06 §3b). `escapes` is a value handed to code that was not read, so: an
    argument counts unless every receiver of it is module code the walk reads (`_Uses`); a
    module-level name bound to the function as it is (an import, `b = a`) counts only where
    some read of that name as a value counts (`_Uses.name_read`); a class-level one, whose
    reads cannot all be found, a return, a list, a merge or any other field write counts."""
    dispatch = index.dispatch
    found: set[tuple[str, str]] = set()
    entries = list(_entries(index))
    # Where each name is read as a value (a `field` entry), by its field symbol.
    reads: dict[str, list[_Read]] = {}
    for method, entry, at, field in entries:
        if entry.get("kind") == "field" and entry.get("symbol") is not None:
            reads.setdefault(bare_descriptor(str(entry["symbol"])), []).append(
                (method, at, field, entry)
            )
    uses = _Uses(index, unread, stated, reads)
    for method, entry, at, field in entries:
        kind = entry.get("kind")
        symbol = entry.get("symbol")
        if symbol is None:
            continue
        function: tuple[str, str] | None = None
        if kind == "lambda":
            function = function_of(str(symbol))
        elif kind == "field" and dispatch is not None:
            bare = bare_descriptor(str(symbol))
            owner = owner_of(bare)
            if owner is not None and bare not in dispatch.scanned:
                # The member a read names is found in the named class's lookup order and, the
                # object being any subtype, in each subtype's (the body that runs).
                functions = [
                    (declaring, member_name(bare))
                    for declaring in dict.fromkeys(
                        next(
                            (
                                each
                                for each in dispatch.lookup_order(type_)
                                if member_name(bare) in dispatch.declared_names.get(each, ())
                            ),
                            None,
                        )
                        for type_ in (owner, *dispatch.subtypes.get(owner, ()))
                    )
                    if declaring is not None
                ]
                for function in functions:
                    _hand_on(uses, found, method, entry, at, field, function)
                continue
        if function is None:
            continue
        _hand_on(uses, found, method, entry, at, field, function)
    return found


def _hand_on(
    uses: "_Uses",
    found: set[tuple[str, str]],
    method: str,
    entry: Mapping[str, Any],
    at: tuple[int, int] | None,
    field: str | None,
    function: tuple[str, str],
) -> None:
    """Add `function` to `found` unless every use of the value is followed."""
    if at is not None and uses.followed(method, *at, set(), function):
        return
    if at is None and uses.binds_a_name_read(method, field, entry, function, set()):
        return
    found.add(function)


def _binds_a_name(writer: str, field: str, entry: Mapping[str, Any]) -> bool:
    """Whether a write is a module's or a class's body binding one of its own names to a
    function as it is (`from .a import f`, `b = a`)."""
    bare = bare_descriptor(writer)
    return (
        method_name(bare) == "<clinit>"
        and owner_of(bare) == owner_of(field)
        and entry.get("kind") in ("field", "lambda")
        and not entry.get("captures")
    )


def stated_calls_of(catalogs: Sequence[Catalog]) -> frozenset[tuple[str, str, str, int]]:
    """The calls a value model states change nothing of the value at one argument and hand
    it nowhere (`hand_off_effects` with no `binds`, `refuses` or `hands_to`, D02 §1f), in a
    site's own spelling: `setattr(f, name, v)` at `f`. The same on every catalog."""
    return frozenset(
        (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"]))
        for e in (catalogs[0].hand_off_effects if catalogs else ())
        if not e.get("binds") and not e.get("refuses") and not e.get("hands_to")
    )


def unread_sites(workspace: Workspace) -> frozenset[tuple[str, int]]:
    """The sites `call_edges` draws to code not read (a row naming no callee): a library, a
    target no lookup reached."""
    return frozenset(
        (str(row["caller"]), int(str(row["ordinal"])))
        for row in workspace.query("call_edges")
        if row["callee"] is None
    )


# What `_Uses._kept` answers for a parameter its body hands back as it is.
_RETURNED = "returned"
# One read of a name as a value: the method, the site and slot of a top-level argument, the
# field a field write's own value is written to, and the entry.
_Read = tuple[str, tuple[int, int] | None, str | None, Mapping[str, Any]]


class _Uses:
    """Whether a value handed to a call is read where it goes: every body the call reaches
    is module code, and there the parameter that receives it is only called, or handed on
    the same way (a nested function's capture of it included), or handed back as it is to a
    caller that writes it to the function's own name (a decorator: `@callback def f`), or
    handed to a call a value model states hands it nowhere (`setattr(f, name, v)` at `f`). A
    field write of it (as it is, or in a list or a tuple written there), any other use of a
    returned value, a list or a merge holding it, or any call to code not read, is not
    followed. Known limit: a dict written in place (`{'k': fn}`) is not seen, since the
    scanner keeps only the dict's type."""

    def __init__(
        self,
        index: ValueIndex,
        unread: frozenset[tuple[str, int]],
        stated: frozenset[tuple[str, str, str, int]] = frozenset(),
        reads: Mapping[str, list[_Read]] | None = None,
    ) -> None:
        self._index = index
        self._module_types = index.code.fold(TypeReads).module_types
        self._unread = unread
        self._stated = stated
        self._reads = reads or {}
        self._reading: set[str] = set()
        self._sites: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
        for (method, ordinal), site in index.calls.sites.items():
            self._sites.setdefault(method, []).append((ordinal, site))
        self._stored = {
            (method, parameter)
            for entries in index.edges.writers.values()
            for method, parameter in entries
        }
        # Each method's field writes of a written value (`self.items = [fn]`), with the field.
        self._written: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
        for held in (index.writes.constants, index.writes.produced):
            for field, writes in held.items():
                for writer, entry in writes:
                    if writer:
                        self._written.setdefault(writer, []).append((field, entry))

    def followed(
        self,
        method: str,
        ordinal: int,
        slot: int,
        seen: set[tuple[str, int]],
        function: tuple[str, str],
    ) -> bool:
        captured = self._index.edges.captured_as.get((method, ordinal, slot))
        if captured is not None:
            return self._kept(*captured, seen, function) is True
        site = self._index.calls.sites.get((method, ordinal)) or {}
        if (str(site.get("owner")), str(site.get("name")), str(site.get("descriptor")), slot) in (
            self._stated
        ):
            # A call a value model states changes nothing of the value and hands it nowhere.
            return True
        callees = self._index.call_edges.callees.get((method, ordinal))
        if not callees or (method, ordinal) in self._unread:
            return False
        for callee in callees:
            parameter = self._index.code.parameter_of(method, ordinal, callee, slot)
            kept = False if parameter is None else self._kept(callee, parameter, seen, function)
            if kept == _RETURNED:
                if not self._names_itself(method, ordinal, function):
                    return False
            elif kept is not True:
                return False
        return True

    def _kept(
        self, body: str, parameter: int, seen: set[tuple[str, int]], function: tuple[str, str]
    ) -> bool | str:
        """True where `body` only calls its `parameter` or hands it on followed; `_RETURNED`
        where it also hands it back as it is; False otherwise."""
        if (body, parameter) in seen:
            return True
        seen.add((body, parameter))
        if (body, parameter) in self._stored or any(
            _holds(entry, parameter) for _, entry in self._written.get(body, ())
        ):
            return False
        returned = [entry for _, entry in self._index.returned.values.get(body, ())]
        if any(
            _holds(entry, parameter) and not _is_parameter(entry, parameter) for entry in returned
        ):
            return False
        for ordinal, site in self._sites.get(body, ()):
            for slot, argument in enumerate(site.get("arguments") or []):
                if _is_parameter(argument, parameter):
                    if not self.followed(body, ordinal, slot, seen, function):
                        return False
                elif _holds(argument, parameter):
                    return False
        return _RETURNED if any(_is_parameter(entry, parameter) for entry in returned) else True

    def name_read(self, field: str, function: tuple[str, str], names: set[str]) -> bool:
        """Whether every read of the module-level name `field` as a value is followed: an
        argument followed to its end, or another module-level name bound to it (an import)
        whose own reads are. A name of a class is never: its reads through a subclass or an
        object are spelled otherwise or not written at all (`r.handler` on a local object is
        an `unresolved` entry with no source), so they cannot all be found."""
        if owner_of(field) not in self._module_types:
            return False
        # A name already being read on this question (`f = dec(f)` read again through `f`).
        if field in names or field in self._reading:
            return True
        names.add(field)
        self._reading.add(field)
        try:
            return all(
                (at is not None and self.followed(reader, *at, set(), function))
                or (at is None and self.binds_a_name_read(reader, bound, entry, function, names))
                for reader, at, bound, entry in self._reads.get(field, ())
            )
        finally:
            self._reading.discard(field)

    def binds_a_name_read(
        self,
        writer: str,
        field: str | None,
        entry: Mapping[str, Any],
        function: tuple[str, str],
        names: set[str],
    ) -> bool:
        """Whether a write binds a module-level name to the function as it is (an import,
        `b = a`) and every read of that name is followed."""
        return (
            field is not None
            and _binds_a_name(writer, field, entry)
            and self.name_read(bare_descriptor(field), function, names)
        )

    def _names_itself(self, method: str, ordinal: int, function: tuple[str, str]) -> bool:
        """Whether the result of the call at `(method, ordinal)` goes only to the function's
        own name (`f = dec(f)`, what `@dec` makes), so the name still holds the function, and
        every read of that name as a value is followed (`name_read`)."""
        site = self._index.calls.sites.get((method, ordinal)) or {}
        result = site.get("result")
        if result is None:
            return False
        own = f"{function[0]}{function[1]}."
        if any(
            _holds_value(argument, result)
            for _, other in self._sites.get(method, ())
            for argument in other.get("arguments") or []
        ) or any(
            _holds_value(entry, result) for _, entry in self._index.returned.values.get(method, ())
        ):
            return False
        named = [
            field for field, entry in self._written.get(method, ()) if _holds_value(entry, result)
        ]
        return (
            bool(named)
            and all(bare_descriptor(field) == own for field in named)
            and self.name_read(own, function, set())
        )


def _holds_value(entry: Mapping[str, Any], value: int) -> bool:
    """Whether `entry` is the value `value` of its method, or holds it in a list or a merge."""
    return (entry.get("kind") != "parameter" and entry.get("source") == value) or any(
        isinstance(inner, Mapping) and _holds_value(inner, value)
        for key in ("elements", "candidates")
        for inner in entry.get(key) or []
    )


def _is_parameter(entry: Mapping[str, Any], parameter: int) -> bool:
    return entry.get("kind") == "parameter" and entry.get("value") == parameter


def _holds(entry: Mapping[str, Any], parameter: int) -> bool:
    """Whether `entry` is the parameter or holds it in a list or a merge."""
    return _is_parameter(entry, parameter) or any(
        isinstance(inner, Mapping) and _holds(inner, parameter)
        for key in ("elements", "candidates")
        for inner in entry.get(key) or []
    )


def _entries(
    index: ValueIndex,
) -> Iterator[tuple[str, Mapping[str, Any], tuple[int, int] | None, str | None]]:
    """Every argument-grammar entry the index holds, nested ones too, with the method it is
    read in (a field write naming no method is read in none, `""`); for an argument at the
    top level, its site's ordinal and its slot; for a field write's own value, the field."""
    for (method, ordinal), site in index.calls.sites.items():
        for slot, argument in enumerate(site.get("arguments") or []):
            yield method, argument, (ordinal, slot), None
            for _, inner in list(_nested(method, argument))[1:]:
                yield method, inner, None, None
    for method, returns in index.returned.values.items():
        for _, entry in returns:
            for _, inner in _nested(method, entry):
                yield method, inner, None, None
    for field, writes in index.writes.constants.items():
        for writer, entry in writes:
            for at, (_, inner) in enumerate(_nested(writer or "", entry)):
                yield writer or "", inner, None, (field if at == 0 else None)


def _nested(method: str, entry: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    yield method, entry
    for key in ("elements", "candidates"):
        for inner in entry.get(key) or []:
            if isinstance(inner, Mapping):
                yield from _nested(method, inner)
