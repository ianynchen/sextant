"""Reads a field an object holds that no written constructor writes.

    class Config:
        url: str = "http://default/"
    Config(url="http://given/").url

A keyword of the construction names the declared field it fills; a field no argument fills holds
the value its class writes for it. Only for a module whose objects' attributes are read by name:
a JVM record's constructor is in its class file and is read as any other.
"""

from collections.abc import Mapping
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_MAPPING
from sextant.application.resolve.base.value_index import Reached, Trail
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.paths import only, unresolved
from sextant.application.resolve.values.rows import owner_and_name
from sextant.application.resolve.values.terms import NOT_READABLE, SLOT, Frames
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.symbols import bare_descriptor


class GivenFields:
    """One per walk: it reads the walk's index."""

    def __init__(self, walk: Walking, writes: BindingWrites) -> None:
        self._walk = walk
        self._writes = writes
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)

    def answers(
        self, symbol: str, call: tuple[str, int], made: str, trail: Trail, frames: Frames
    ) -> tuple[Reached, ...]:
        """What the field `symbol` of a `made` holds where no written constructor writes it and
        `call` runs the one the code does not write; empty where one does, and where another
        class of its lookup order declares the field first."""
        name = owner_and_name(bare_descriptor(symbol))[1]
        if not self._classes.holds_as_declared(symbol, made):
            return ()
        arguments = self._index.calls.sites[call].get("arguments") or []
        for slot, argument in enumerate(arguments):
            if argument.get("keyword") == name:
                return self._walk.resolve((SLOT, *call, slot), trail, frames)
        if any(argument.get("keyword") in (None, UNPACKED_MAPPING) for argument in arguments):
            # A positional or an unpacked argument may fill it, and nothing says which it does.
            return only(trail, unresolved(NOT_READABLE))
        written = self._index.writes.defaults.get(symbol, ())
        if not written:
            return only(trail, unresolved(NOT_READABLE))
        constants: list[tuple[str, Mapping[str, Any]]] = []
        produced: list[tuple[str, Mapping[str, Any]]] = []
        for writer, entry in written:
            (constants if entry.get("source") is None else produced).append((writer, entry))
        return self._writes.binding_writes(
            (), tuple(constants), tuple(produced), symbol, trail, frames
        )
