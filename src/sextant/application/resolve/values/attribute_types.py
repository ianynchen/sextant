"""Reads the type of an attribute read on an object (`hub.reg`), for the owner of a call on it.

The type is what the object's class says the attribute is: a written type, or what the class
assigns to it, each assignment one path (`Bindings`, the reader of `self.reg`). A read of a method
that a descriptor wraps (`@property`) runs that method, which `Returns` reads. This is a rule for
types alone: the value of an attribute of an object from outside stays `external`, since it is the
value one object holds.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.value_index import (
    INIT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Code,
    Reached,
    Trail,
)
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.terms import BINDING, Frames
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import bare_descriptor, member_field, owner_of
from sextant.domain.type_solving import CALLABLE_TYPES


class AttributeTypes:
    """The type of an attribute read on an object. One per walk."""

    def __init__(self, walk: Walking) -> None:
        self._walk = walk
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._classes = walk.index.code.fold(ClassReads)
        self._getters = walk.index.code.fold(_getters)

    def answers(
        self,
        row: Mapping[str, Any],
        owner: str,
        path: Trail,
        frames: "Frames",
        arguments: tuple[str, ...] = (),
    ) -> tuple[Reached, ...] | None:
        """What the attribute the read `row` names holds on an `owner`, whose type arguments
        are `arguments`; None where `row` is a call, where the read runs a getter, and where
        nothing in the code says what the attribute holds."""
        dispatch = self._index.dispatch
        if not self._walk.reader.declared_types or not row.get("read") or dispatch is None:
            return None
        if any(
            bare_descriptor(callee) in self._getters
            for callee in dispatch.candidates({**row, "owner": owner})
        ):
            return None
        symbol = member_field(owner, str(row["name"]))
        reached = self._walk.resolve((BINDING, symbol), path, frames)
        if any(answer.kind != UNRESOLVED for _, answer in reached):
            return reached
        written = [
            one
            for one in self._classes.namespace_of(symbol)[0]
            if self._index.edges.writers.get(one)
        ]
        assigned = self.assigned(symbol, written, arguments)
        return tuple((path, one) for one in assigned) or None

    def assigned(
        self, symbol: str, written: Sequence[str], arguments: tuple[str, ...] = ()
    ) -> tuple[Answer, ...]:
        """The classes the fields `written`, which a read of `symbol` may be, take from
        parameters written as a type variable of the class (`def __init__(self, c: T)`), each
        what the class read on (`symbol`'s) writes for that variable. Empty where a write takes
        anything else, or a type names no class."""
        owner = owner_of(bare_descriptor(symbol))
        writes = self._index.writes
        if owner is None or any(writes.constants.get(o) or writes.produced.get(o) for o in written):
            return ()
        found: dict[Answer, None] = {}
        for one in written:
            for writer in self._index.edges.writers.get(one, ()):
                stated = self._index.declared.declared_parameters.get(writer)
                mapped = (
                    None
                    if stated is None
                    else self._types.mapped(
                        stated, owner, owner_of(bare_descriptor(one)), arguments
                    )
                )
                classes = () if mapped is None else self._types.declared_classes_of(mapped)
                if not classes:
                    return ()
                found.update(
                    (
                        Answer(
                            kind=LITERAL,
                            value=member,
                            literal_kind=SYMBOL,
                            declared=True,
                            class_object=of_class,
                            arguments=given,
                        ),
                        None,
                    )
                    for member, of_class, given in classes
                )
        return tuple(found)


def _getters(code: Code) -> frozenset[str]:
    """The functions a read of their name runs, bare: each one handed to the construction of a
    descriptor (`@property`, a project's own class with `__get__`) by the decorator above it. A
    descriptor whose `__get__` gives a callable (`staticmethod`) hands the function out instead."""
    types = code.fold(TypeReads)
    gives_a_value: dict[str, bool] = {}
    found: set[str] = set()
    for site in code.calls.rows:
        arguments = site.get("arguments") or []
        if site["name"] != INIT or site["owner"] is None or not arguments:
            continue
        if arguments[0].get("kind") != "lambda":
            continue
        made = str(site["owner"])
        if made not in gives_a_value:
            descriptor = types.descriptor_of(made)
            gives = None if descriptor is None else descriptor[0]
            gives_a_value[made] = descriptor is not None and (
                gives is None or gives.get("symbol") not in CALLABLE_TYPES
            )
        if gives_a_value[made]:
            found.add(bare_descriptor(str(arguments[0].get("symbol"))))
    return frozenset(found)
