"""Reads the type of an attribute read on an object (`hub.reg`), for the owner of a call on it.

The type is what the object's class says the attribute is: a written type, or what the class
assigns to it, each assignment one path (`Bindings`, the reader of `self.reg`). A read of a method
that a descriptor wraps (`@property`) runs that method, which `Returns` reads. This is a rule for
types alone: the value of an attribute of an object from outside stays `external`, since it is the
value one object holds.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.dispatch import SPECIAL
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
        namespace = self._classes.namespace_of(symbol)[0]
        writes, written = self._index.writes, self._index.edges.writers
        assigning = [
            one
            for one in namespace
            if written.get(one) or writes.constants.get(one) or writes.produced.get(one)
        ]
        # The written type first: it is the type for the owner of a call (ruled 2026-12-02), and
        # the values are those of every object of the class (`coordinator.data`, which each of
        # Home Assistant's integrations fills with its own).
        # `super().objects` is what the parent's own class says, whatever a class below writes.
        on = (
            frozenset((owner,))
            if row["invoke_kind"] == SPECIAL
            else self._classes.type_and_below(owner)
        )
        declared = self.declared(
            symbol,
            bool(assigning) and not self._classes.class_body_only(assigning),
            (owner, arguments),
            on,
        )
        if declared:
            return tuple((path, one) for one in declared)
        reached = self._walk.resolve((BINDING, symbol, on), path, frames)
        if any(answer.kind != UNRESOLVED for _, answer in reached):
            return reached
        assigned = self.assigned(symbol, [one for one in namespace if written.get(one)], arguments)
        return tuple((path, one) for one in assigned) or None

    def declared(
        self,
        symbol: str,
        on_instance: bool = False,
        read_on: tuple[str, tuple[str, ...]] | None = None,
        own: frozenset[str] | None = None,
    ) -> tuple[Answer, ...]:
        """The classes the field `symbol` is declared to hold (`ClassReads.declaring`), for the
        type reader: each declaration's class, or each class of its union. None where the reader is
        another, no field of it is declared, or one declaration names no class (`Any`, a
        type variable, a type the file did not name): the list would not be closed.
        `on_instance`: a method writes the attribute, so the object an instance holds is read
        as itself (`class_body_only`, review R2-2) and only a class known to define `__get__`
        (`descriptor_of`, a data descriptor the class may hold, as `Mapped` is) is refused;
        else every class is held to `plain_attribute`. `read_on`: the class of the object read
        and its type arguments, which fill the type its class declares; a subclass is then one
        more class only where it declares the attribute again. `own`: the classes the method's
        own object can be, where they are known; each other class's declaration is left out."""
        if not self._walk.reader.declared_types or not self._index.declared.declared_fields:
            return ()
        found: dict[tuple[str, bool, tuple[str, ...]], None] = {}
        declaring = self._classes.declaring(symbol)
        owner, arguments = read_on or (None, ())
        for one, reader in declaring:
            if owner is not None and reader != owner and (one, owner) in declaring:
                continue
            if own is not None and reader is not None and reader not in own:
                continue
            written = self._index.declared.declared_fields.get(one)
            if written is not None and reader is not None:
                given_here = arguments if reader == owner else ()
                written = self._types.mapped(written, reader, owner_of(one), given_here)
            if written is None:
                continue
            held = self._types.declared_classes_of(written)
            given = [self._read_on_object(reader, *member) for member in held]
            # A class object read off an attribute is the class: its own `__get__` runs only
            # for an object of it; and what a `__get__` gives is the value, read no further.
            if not held or not all(
                read
                or of_class
                or self._types.plain_attribute(member)
                or (on_instance and self._types.descriptor_of(member) is None)
                for (member, of_class, _), read in zip(held, given, strict=True)
            ):
                return ()
            for member, read in zip(held, given, strict=True):
                found.update(dict.fromkeys(read or (member,)))
        return tuple(
            Answer(
                kind=LITERAL,
                value=member,
                literal_kind=SYMBOL,
                declared=True,
                class_object=of_class,
                arguments=given,
            )
            for member, of_class, given in found
        )

    def _read_on_object(
        self, reader: str | None, held: str, of_class: bool, arguments: tuple[str, ...]
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """What a field declared `held` gives an object of the class `reader` where `held` is a
        descriptor whose overloads state it (`TypeReads.object_read`); empty for any other."""
        if of_class or reader is None:
            return ()
        return self._types.object_read(held, arguments, reader)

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
