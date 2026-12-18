"""Reads a field on an object from outside what was scanned."""

from dataclasses import replace
from typing import TYPE_CHECKING

from sextant.application.resolve.base.value_index import LITERAL, SYMBOL, Answer, Reached, Trail
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.paths import unresolved
from sextant.application.resolve.values.rows import constructs
from sextant.application.resolve.values.terms import EXTERNAL, Frames

if TYPE_CHECKING:
    from sextant.application.resolve.values.core import Walk
    from sextant.application.resolve.values.writes import BindingWrites


class OutsideReads:
    """Reads a field on an object from outside what was scanned, for `Bindings` (`binding`'s
    `unseen`) and `Objects` (`object_writes`).

    One per walk: it reads the walk's reader and index, and the writes through `BindingWrites`."""

    def __init__(self, walk: "Walk", writes: "BindingWrites") -> None:
        self._walk = walk
        self._index = walk._index
        self._types = walk._index.code.fold(TypeReads)
        self._writes = writes

    def from_outside(self, symbol: str, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        """**A field read on an object from outside what was scanned borrows no other
        object's writes** (OI-222, ruled 2026-10-29). A write a setter or a constructor's
        PARAMETER makes is a value for the object that call was made on, and nothing ties
        that object to this one: DolphinScheduler's `CronUtils` sets a default cron on a
        `Schedule` it builds itself, and a trigger reading `schedule.getCrontab()` off a row
        from the database published that default as its schedule. What a constructor writes
        WITHOUT a parameter (an initialiser) every instance gets, so it stays; where anything
        was dropped, `external` stands beside it and the kept value is INEXACT, because the
        dropped writes are proof the value can be something else: an entity's field default
        read off a database row is a default, never the row's value.

        Read for an object every path to which is from outside (`binding`'s `unseen`), and
        for each such path to an object that other paths place (`object_writes`).

        For the type reader, a dropped parameter write answers the classes its parameter is
        written to hold, `declared` (A8; the written type is the type, ruled 2026-12-02): a
        type written on the parameter holds for every object the call builds or sets, so
        "nothing ties that object to this one" does not apply to it. `external` stands beside
        only where some dropped write gives no written class."""
        written = self._index.edges.writers.get(symbol, ())
        constants = self._index.writes.constants.get(symbol, ())
        produced = self._index.writes.produced.get(symbol, ())
        kept_constants = tuple(
            (writer, entry) for writer, entry in constants if constructs(writer, symbol)
        )
        kept_produced = tuple(
            (writer, entry) for writer, entry in produced if constructs(writer, symbol)
        )
        open_drop = len(kept_constants) < len(constants) or len(kept_produced) < len(produced)
        declared: dict[Answer, None] = {}
        for method, index in written:
            given = self._index.declared.declared_parameters.get((method, index))
            classes = (
                self._types.declared_classes_of(given)
                if self._walk.reader.declared_types and given is not None
                else ()
            )
            open_drop = open_drop or not classes
            declared.update(
                (
                    Answer(
                        kind=LITERAL,
                        value=one,
                        literal_kind=SYMBOL,
                        declared=True,
                        class_object=of_class,
                        arguments=given,
                    ),
                    None,
                )
                for one, of_class, given in classes
            )
        kept = self._writes.binding_writes((), kept_constants, kept_produced, symbol, trail, frames)
        if not open_drop and not declared:
            return kept
        return tuple(
            dict.fromkeys(
                [(path, replace(answer, inexact=open_drop)) for path, answer in kept]
                + [(trail, answer) for answer in declared]
                + ([(trail, unresolved(EXTERNAL))] if open_drop else [])
            )
        )
