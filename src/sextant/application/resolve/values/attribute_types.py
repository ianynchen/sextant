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
from sextant.application.resolve.base.type_arguments import names_one_of
from sextant.application.resolve.base.value_index import (
    UNRESOLVED,
    Answer,
    Reached,
    Trail,
)
from sextant.application.resolve.base.written_types import TypeReads, bound_owner
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.getters import Getters
from sextant.application.resolve.values.paths import declared_as
from sextant.application.resolve.values.possible_classes import PossibleClasses
from sextant.application.resolve.values.terms import BINDING, NO_WRITER, Frames
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import bare_descriptor, member_field, owner_of


class AttributeTypes:
    """The type of an attribute read on an object. One per walk."""

    def __init__(self, walk: Walking) -> None:
        self._walk = walk
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._classes = walk.index.code.fold(ClassReads)
        self._getters = walk.index.code.fold(Getters)
        self._possible = walk.index.code.fold(PossibleClasses)
        # `declared`'s memo: a read is asked once for each path its object is reached by.
        self._typed: dict[tuple[Any, ...], tuple[Answer, ...]] = {}

    def answers(
        self,
        row: Mapping[str, Any],
        owner: str,
        path: Trail,
        frames: "Frames",
        arguments: tuple[str, ...] = (),
        on_class: bool = False,
    ) -> tuple[Reached, ...] | None:
        """What the attribute the read `row` names holds on an `owner`, whose type arguments
        are `arguments`, or on that class itself (`on_class`), on each class whose objects hold a
        value there; None where `row` is a call, where every such class runs a getter, and where
        nothing in the code says what the attribute holds."""
        if not self._walk.reader.declared_types or not row.get("read"):
            return None
        getters, on = self.split(row, owner, arguments)
        if not on:
            return None
        symbol = member_field(owner, str(row["name"]))
        assigning = self.assigning(symbol)
        # The written type first: it is the type for the owner of a call (ruled 2026-12-02), and
        # the values are those of every object of the class (`coordinator.data`, which each of
        # Home Assistant's integrations fills with its own).
        declared = self.declared(
            symbol,
            bool(assigning) and not self._classes.class_body_only(assigning),
            (owner, arguments),
            on,
            on_class,
        )
        if declared:
            # A class that writes the attribute with no written type above it holds its own value.
            stated = {reader for _, reader in self._classes.declaring(symbol)}
            untyped = on & {owner_of(one) for one in assigning} - stated
            return (
                *((path, one) for one in declared),
                *(self._walk.resolve((BINDING, symbol, untyped), path, frames) if untyped else ()),
            )
        # A type variable the object's own type states is that class, whoever fills another
        # object of the class (`coordinator: Coordinator[Weather]`).
        written = self._index.edges.writers
        fields = [one for one in self._classes.namespace_of(symbol)[0] if written.get(one)]
        filled = self.assigned(symbol, fields, arguments, filled_only=True)
        if filled:
            return tuple((path, one) for one in filled)
        # Read on an `owner`, and not on the reading method's own object.
        reached = self._walk.resolve((BINDING, symbol, on, (owner, arguments)), path, frames)
        if any(
            answer.kind != UNRESOLVED or (getters and answer.reason != NO_WRITER)
            for _, answer in reached
        ):
            return reached
        assigned = self.assigned(symbol, fields, arguments)
        return tuple((path, one) for one in assigned) or None

    def split(
        self,
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...] = (),
        own: frozenset[str] | None = None,
    ) -> tuple[Sequence[str], frozenset[str]]:
        """The getters the read `row` runs on an `owner`, and the classes it can be of whose
        objects hold a value there (`Getters.split`); of the classes `own` alone, where given."""
        classes = self._read_as(row, owner, arguments)
        return self._getters.split(
            str(row["name"]), classes if own is None else classes & own or classes
        )

    def assigning(self, symbol: str) -> list[str]:
        """The fields a read of `symbol` can be that some code read here writes."""
        writes, written = self._index.writes, self._index.edges.writers
        return [
            one
            for one in self._classes.namespace_of(symbol)[0]
            if written.get(one) or writes.constants.get(one) or writes.produced.get(one)
        ]

    def declares(self, symbol: str) -> bool:
        """Whether a class a read of `symbol` can be on declares it as a field its objects hold."""
        declared = self._index.writes.instance_fields
        return any(one in declared for one in self._classes.namespace_of(symbol)[0])

    def differs_on_class(
        self, row: Mapping[str, Any], owner: str, arguments: tuple[str, ...]
    ) -> bool:
        """Whether the attribute the read `row` names is written to give the class `owner` itself
        another value than an object of it (a descriptor's `__get__` for no object)."""
        symbol, read_on = member_field(owner, str(row["name"])), (owner, arguments)
        return self.declared(symbol, False, read_on) != self.declared(
            symbol, False, read_on, on_class=True
        )

    def got(
        self, row: Mapping[str, Any], owner: str, arguments: tuple[str, ...] = ()
    ) -> tuple[tuple[Answer, ...], frozenset[str]]:
        """What the getters the read `row` runs on an `owner` and the classes below it are
        written to return (`written_to_return`), and those whose bodies are left to read. One
        with no written return below a written type of the attribute gives that type, as a value
        assigned there does (`answers`)."""
        getters = self.split(row, owner, arguments)[0]
        found, unwritten = self.written_to_return(getters, owner, arguments)
        symbol = member_field(owner, str(row["name"]))
        stated = {reader for _, reader in self._classes.declaring(symbol)} if unwritten else set()
        below = frozenset(one for one in map(owner_of, unwritten) if one in stated and one)
        above = self.declared(symbol, True, own=below) if below else ()
        if above:
            unwritten = frozenset(one for one in unwritten if owner_of(one) not in below)
        return tuple(dict.fromkeys((*found, *above))), unwritten

    def written_to_return(
        self, getters: Sequence[str], owner: str, arguments: tuple[str, ...] = ()
    ) -> tuple[tuple[Answer, ...], frozenset[str]]:
        """The classes `getters` are written to return, read on an `owner`, for the owner of a
        call the type (ruled 2026-12-02); and the getters whose written return names no class."""
        assert self._index.dispatch is not None
        above = self._index.dispatch.lookup_order(owner)
        found: dict[Answer, None] = {}
        unwritten: set[str] = set()
        for getter in getters:
            declaring = owner_of(getter)
            written = self._index.declared.declared_returns.get(getter)
            if written is not None and declaring is not None:
                # A class below fills no type variable of its own from the class read on.
                reader, given = (owner, arguments) if declaring in above else (declaring, ())
                written = self._types.mapped(written, reader, declaring, given)
            held = () if written is None else self._types.declared_classes_of(written)
            found.update(dict.fromkeys(declared_as(*one) for one in held))
            if not held:
                unwritten.add(getter)
        return tuple(found), frozenset(unwritten)

    def _read_as(
        self, row: Mapping[str, Any], owner: str, arguments: tuple[str, ...]
    ) -> frozenset[str]:
        """The classes the object, an `owner` with the type `arguments`, can be of.
        `super().objects` is what the parent's own class says, whatever a class below writes."""
        if row["invoke_kind"] == SPECIAL:
            return frozenset((owner,))
        return self._possible.of(owner, arguments)

    def declared(
        self,
        symbol: str,
        on_instance: bool = False,
        read_on: tuple[str, tuple[str, ...]] | None = None,
        own: frozenset[str] | None = None,
        on_class: bool = False,
        own_object: bool = False,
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
        own object can be, where they are known; each other class's declaration is left out.
        `on_class`: read on the class itself. `own_object`: read by a method on its own object,
        where a type variable nothing fills is its limit (`TypeReads.mapped`)."""
        if not self._walk.reader.declared_types or not self._index.declared.declared_fields:
            return ()
        key = (symbol, on_instance, read_on, own, on_class, own_object)
        held = self._typed.get(key)
        if held is None:
            held = self._typed[key] = self._written(*key)
        return held

    def _written(
        self,
        symbol: str,
        on_instance: bool,
        read_on: tuple[str, tuple[str, ...]] | None,
        own: frozenset[str] | None,
        on_class: bool,
        own_object: bool,
    ) -> tuple[Answer, ...]:
        """`declared`, worked out."""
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
                written = self._types.mapped(
                    written, reader, owner_of(one), given_here, own_object=own_object
                )
            if written is None:
                continue
            held = self._types.declared_classes_of(written)
            given = [self._read_on_object(reader, on_class, *member) for member in held]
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
        return tuple(declared_as(member, of_class, given) for member, of_class, given in found)

    def typed_on(self, symbol: str, on: frozenset[str] | None) -> bool:
        """Whether the attribute `symbol` itself has a written type on each class `on` of the
        object it is read on (None: its own class and any below it)."""
        owner, typed = owner_of(symbol), {reader for _, reader in self._classes.declaring(symbol)}
        return owner in typed if on is None else bool(on) and on <= typed

    def says_of(
        self, symbol: str, written: Sequence[str], on: frozenset[str] | None
    ) -> Sequence[str]:
        """The fields of `written`, which a read of `symbol` on an object of the classes `on` may
        be, that say something of that object. Where the attribute is written as a type variable
        and each class of `on` fills it (`class Live(Base[Reading])`, `data: T`), a value the code
        of a parent with the variable open assigns is any object's: only the fields of a class
        that fills it are left."""
        if not self._filled(symbol, on):
            return written
        return [one for one in written if self._filled(one, frozenset((owner_of(one) or "",)))]

    def _filled(self, symbol: str, on: frozenset[str] | None) -> bool:
        fields = self._index.declared.declared_fields
        read_on = [
            (one, reader)
            for one, reader in self._classes.declaring(symbol)
            if reader is not None and (on is None or reader in on)
        ]
        return bool(read_on) and all(
            (written := fields.get(one)) is not None
            and self._types.filled(written, reader, owner_of(one) or "")
            for one, reader in read_on
        )

    def says_all(self, written: tuple[Answer, ...]) -> bool:
        """Whether no value can say more than the `written` types (`ClassReads.whole`, and no
        type argument left open)."""
        return bool(written) and all(
            not one.class_object
            and not self._types.leaves_open(one)
            and (held := bound_owner(one)) is not None
            and self._classes.whole(held)
            for one in written
        )

    def says_no_more(self, answer: Answer, written: tuple[Answer, ...]) -> Answer | None:
        """The one of the `written` types that `answer` says no more than: that type itself, or an
        object of exactly its class where no class is below it. What it holds is what is written
        (`kept: dict[str, One]` is no `dict[str, Two]`, whatever value it is given). None where
        there is no such one."""
        dispatch, held = self._index.dispatch, bound_owner(answer)
        below = dispatch is None or held is None or bool(dispatch.subtypes.get(held))
        if held is None or (below and not answer.declared):
            return None
        same = [
            one
            for one in written
            if bound_owner(one) == held and one.class_object == answer.class_object
        ]
        for one in same:
            if answer.arguments in ((), one.arguments):
                return one
        return same[0] if len(same) == 1 and not self._types.leaves_open(same[0]) else None

    def _read_on_object(
        self,
        reader: str | None,
        on_class: bool,
        held: str,
        of_class: bool,
        arguments: tuple[str, ...],
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """What a field declared `held` gives an object of the class `reader` (`on_class`: that
        class) where `held` is a
        descriptor whose overloads state it (`TypeReads.object_read`); empty for any other."""
        if of_class or reader is None:
            return ()
        return self._types.object_read(held, arguments, reader, on_class)

    def assigned(
        self,
        symbol: str,
        written: Sequence[str],
        arguments: tuple[str, ...] = (),
        filled_only: bool = False,
    ) -> tuple[Answer, ...]:
        """The classes the fields `written`, which a read of `symbol` may be, take from
        parameters written as a type variable of the class (`def __init__(self, c: T)`), each
        what the class read on (`symbol`'s) writes for that variable. Empty where a write takes
        anything else, or a type names no class; with `filled_only`, also where no parameter is
        written with a type variable the class read on fills."""
        owner = owner_of(bare_descriptor(symbol))
        writes = self._index.writes
        if owner is None or any(writes.constants.get(o) or writes.produced.get(o) for o in written):
            return ()
        found: dict[Answer, None] = {}
        filled = False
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
                if stated is None or not classes:
                    return ()
                filled = filled or names_one_of(
                    stated,
                    self._types.class_parameters.get(owner_of(bare_descriptor(one)) or "", ()),
                )
                found.update(
                    (
                        declared_as(member, of_class, given),
                        None,
                    )
                    for member, of_class, given in classes
                )
        return tuple(found) if filled or not filled_only else ()
