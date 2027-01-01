"""Reads a name or attribute binding."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.declared_types import holds_no_none
from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.value_index import (
    INIT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import SELF, TypeReads
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.getters import Getters
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.kept_decorators import KeptDecorators
from sextant.application.resolve.values.objects import Objects
from sextant.application.resolve.values.outside import OutsideReads
from sextant.application.resolve.values.own_object import OwnObject, WrittenAs
from sextant.application.resolve.values.paths import declared_as, only, unresolved
from sextant.application.resolve.values.rows import owner_and_name
from sextant.application.resolve.values.terms import (
    CALLER_OF,
    ESCAPES,
    EXTERNAL,
    NO_WRITER,
    NOT_READABLE,
    WRAPPING_DEPTH,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.symbols import bare_descriptor, member_field, owner_of


class Bindings:
    """Reads a name or attribute binding.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `OutsideReads`, `BindingWrites`, `Objects`, `CallIdentity`, `AttributeTypes`
    and `OwnObject`."""

    def __init__(
        self,
        walk: Walking,
        outside: OutsideReads,
        writes: BindingWrites,
        objects: Objects,
        identity: CallIdentity,
        attributes: AttributeTypes,
        own_object: OwnObject,
        kept: KeptDecorators,
    ) -> None:
        self._walk = walk
        self._attributes = attributes
        self._own_object = own_object
        self._writes = writes
        self._objects = objects
        self._identity = identity
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._types = walk.index.code.fold(TypeReads)
        self._getters = walk.index.code.fold(Getters)
        self._overloads = walk.index.code.fold(Overloads)
        self._outside = outside
        self._kept = kept

    def binding(
        self,
        symbol: str,
        trail: Trail,
        frames: "Frames",
        unseen: bool = False,
        read_on: tuple[str, int] | None = None,
        own: frozenset[str] | None = None,
        written_as: WrittenAs | None = None,
    ) -> tuple[Reached, ...]:
        """A value read out of a named mutable location (§5a: a binding, never a field —
        it is a field in one language, a module-level variable in another, a package var
        or a closure cell elsewhere).

        **THE SIXTH EDGE, as of 2026-10-18.** Each `written_by` entry says which method
        wrote this binding and from which of its parameters, and the answer is that
        parameter resolved in the writing method — `parameter`'s own crossing, so nothing
        new follows the edge. What this method adds is one hop, not a mechanism.

        **Several writers are several answers**, and spec 2026-10-18 §4 rules that this is
        exactness rather than doubt where every writer is in this module: a field assigned
        by two constructions holds two values, both real, and one row each is what ruling 1
        has always said about an enumerable set. Where a writer's own callers are outside
        what was scanned, the crossing answers `external` and the row says so.

        **A CONSTANT write is answered without crossing anything** (`OI-138` cause 2, 2026-10-18):
        `private String hostname = "http://visits-service/"` compiles to `ALOAD 0; LDC;
        PUTFIELD`, the fact now carries that constant, and the answer is the literal itself.
        Before it, the fact could only point at a parameter, so this write emitted nothing and
        this method answered `no_writer` about a literal one line above the read — measured on
        `spring-petclinic-microservices`, where it cost an outbound host and left the row with
        no address at all.

        **A write from a CALL'S RESULT is resolved in the writing method** (CP-33 rows 6-7,
        2026-10-26). A file-level `val client = HttpClient(CIO) { … }` compiles to
        `invokestatic; putstatic` in `<clinit>`, and the fact carries the value as the
        argument entry a call result already is — `unresolved` with its `source` — so the
        answer is that entry resolved in `<clinit>`'s frame by the same `entry` a call
        argument there would get: through an in-module callee's returns, an identity entry,
        or `external` for a factory nobody scanned. A STATIC field needs nothing extra: its
        read and its `putstatic` carry the same symbol, and no receiver is compared for any
        binding.

        **`no_writer` still means something, and it is narrower again:** no write of this
        binding was REPORTED. The remaining shapes are a value built with `new`, a value
        parked in a local before the write, a computed assignment, plus a container writing
        the field reflectively, which no bytecode can show (`@Autowired` field injection,
        §8.2's territory, and the reason `mall-admin` answers nothing here).

        **The frame travels with the hop.** A binding write is resolved in the WRITING
        method's frame, which is not this read's: the parameter index means something only
        inside the declaration that introduced it, so handing `frames` on unchanged is what
        lets a nested descent stay correct.
        """
        namespace, beyond = self._classes.namespace_of(symbol)
        written_ones = self._attributes.assigning(symbol)
        if read_on is not None and not self._walk.reader.declared_types:
            # What a construction gives a field its class declares is a write of it too.
            declaring = self._index.writes.instance_fields
            written_ones = [one for one in namespace if one in written_ones or one in declaring]
        # **A declared attribute is its declaration's type where no write says more**
        # (OI-324 part 2), for the type reader: `client: HttpClient` in a class body (PEP 526),
        # on every type of the read's namespace (ruling R33), one answer per class. A write
        # whose value the walk reads no type of, a write by code nothing scanned, and no write
        # at all (a dataclass's generated `__init__`) take it.
        on = own
        if frames and (unseen or read_on is not None):
            # Read through the call of the innermost frame (`Objects.object_site`).
            on = self._own_classes(symbol, trail, frames)
            written_as = self._own_object.written_as(symbol, frames[-1][0], trail, frames)
        declared = self._attributes.declared(
            symbol,
            bool(written_ones) and not self._classes.class_body_only(written_ones),
            written_as,
            own=on,
            own_object=own is not None and written_as is None,
        )
        stated = bool(declared) and self._attributes.typed_on(symbol, on)
        if not declared and self._walk.reader.declared_types:
            # An attribute every write fills with a typed parameter holds that type, whoever
            # calls the function.
            declared = self._attributes.assigned(symbol, written_ones)
            stated = bool(declared)
        if not written_ones and declared:
            return tuple((trail, answer) for answer in declared)
        if self._walk.reader.functions and not declared:
            functions = self._functions(symbol, written_ones, trail, frames, unseen, read_on, own)
            if functions:
                return functions
        if not written_ones:
            return self._unwritten(symbol, trail, beyond)
        got, own = self._got_below(symbol, on, own, trail)
        if self._walk.reader.declared_types:
            # Also where the filled type names no class: another object's value is still not this
            # one's, and a wrong class is worse than none.
            written_ones = list(self._attributes.says_of(symbol, written_ones, on))
        if stated and (not written_ones or self._attributes.says_all(declared)):
            # No write says more than the written type, so none is followed (`coordinator.data`,
            # which each of Home Assistant's integrations writes its own of).
            return self._identity.distinct([*got, *((trail, one) for one in declared)])
        reached = list(got)
        for one in written_ones:
            reached.extend(self._attribute(one, trail, frames, unseen, read_on, own))
        if not reached and (own is not None or not beyond):
            # Every write is made on another class's objects: none on this one.
            reached.append((trail, unresolved(NO_WRITER)))
        if beyond:
            reached.append((trail, unresolved(EXTERNAL)))
        if (
            self._types.descriptors
            and owner_of(bare_descriptor(symbol)) not in self._types.module_types
        ):
            if self._classes.class_body_only(written_ones) or any(
                self._declares_descriptor(one) for one in written_ones
            ):
                reached = _through_descriptors(self._index, self._types, written_ones, reached)
            else:
                reached = self._found_on_class(written_ones, reached, trail, frames)
        if declared:
            # For the owner of a call the written type IS the type (ruled 2026-12-02): it
            # replaces a write by code nothing scanned too, as a written return does, and
            # fills the type arguments a written value leaves open (`narrower_classes`: `XS: list[A]
            # = [A(), B()]` is a `list[A]`). Where the classes of the object are known, the type
            # each writes for the attribute is narrower than one its parent's code is written
            # with (`description: SwitchDescription`, passed to a base class's constructor).
            # Not else: a subclass's declaration is among them, and no type of the base's objects.
            # The written type holds on every path into the attribute, so where it stands for a
            # write it is one row on the read's own path, not one per write: as `open_filled`
            # gives a parameter's.
            reached = [
                typed
                for path, answer in reached
                for typed in (
                    [(trail, one) for one in declared]
                    if answer.kind == UNRESOLVED or self._overloads.rules_out(declared, answer)
                    else [
                        (path, one)
                        for one in self._types.narrower_classes(
                            answer,
                            declared,
                            subclasses=stated and on is not None and answer.declared,
                        )
                    ]
                    or [(path, answer)]
                )
            ]
            reached = [
                (trail, said)
                if stated and (said := self._attributes.says_no_more(one[1], declared))
                else one
                for one in reached
            ]
        return self._identity.distinct(reached)

    def _functions(
        self,
        symbol: str,
        written_ones: list[str],
        trail: Trail,
        frames: "Frames",
        unseen: bool,
        read_on: tuple[str, int] | None,
        own: frozenset[str] | None,
    ) -> tuple[Reached, ...]:
        """**A name a `def` binds is that function** (Python's rule), for the call reader: a file
        importing it reads it as a field, which nothing writes because the `def` is the binding
        (`from deps import get_db`, then `Depends(get_db)`). One answer per function of the
        name, as a `lambda` entry names its body. A `def` with a decorator, one of
        `written_ones`, is what the decorator gives, else, for a reader of what a call runs,
        the function where the decorator is written to keep it. Empty where the name holds
        anything but functions."""
        functions, beyond = self._classes.bound_functions(symbol)
        if any(self._getters.runs(one) for one in functions) or not (
            self._classes.defined_only(written_ones) if written_ones else functions
        ):
            return ()
        reached: list[Reached] = []
        for function in functions:
            field = member_field(*owner_and_name(function))
            itself = (trail, Answer(kind=LITERAL, literal_kind=SYMBOL, value=function))
            if field not in written_ones:
                reached.append(itself)
                continue
            read = list(self._attribute(field, trail, frames, unseen, read_on, own))
            if owner_of(field) not in self._types.module_types:
                read = _through_descriptors(self._index, self._types, [field], read)
            known = all(answer.kind != UNRESOLVED for _, answer in read)
            kept = (
                not known and self._walk.reader.kept_functions and self._kept.keeps(field, function)
            )
            reached.extend((itself,) if kept else read)
        if beyond:
            reached.append((trail, unresolved(EXTERNAL)))
        return self._identity.distinct(reached)

    def _unwritten(self, symbol: str, trail: Trail, beyond: bool) -> tuple[Reached, ...]:
        """What a read of `symbol`, which nothing scanned writes and no `def` binds, gives;
        `beyond`: code not scanned may write it."""
        if beyond:
            return only(trail, unresolved(EXTERNAL))
        named = self._classes.named_type_in(symbol)
        if named is not None:
            return only(
                trail,
                Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, class_object=True),
            )
        return only(trail, unresolved(NO_WRITER))

    def _got_below(
        self, symbol: str, on: frozenset[str] | None, own: frozenset[str] | None, trail: Trail
    ) -> tuple[tuple[Reached, ...], frozenset[str] | None]:
        """What a read of the attribute `symbol` gives on each class that writes it as a property
        (`Getters`), as its getter is written to return, and `own` without those classes. Nothing
        where every class does: the read is then the getter's."""
        owner = owner_of(bare_descriptor(symbol))
        if not self._walk.reader.declared_types or owner is None:
            return (), own
        name = owner_and_name(bare_descriptor(symbol))[1]
        classes = self._classes.type_and_below(owner) if on is None else on
        getters, holding = self._getters.split(name, classes)
        if not getters or not holding:
            return (), own
        written, unwritten = self._attributes.written_to_return(getters, owner)
        found = [*written, *([unresolved(NOT_READABLE)] if unwritten else ())]
        return tuple((trail, one) for one in found), None if own is None else own & holding

    def at_limit(
        self,
        method: str,
        index: int,
        trail: Trail,
        frames: "Frames",
        reached: tuple[Reached, ...],
    ) -> tuple[Reached, ...]:
        """`open_filled`, by the limit of a type variable of the class (`T: Base`), for a parameter
        `method` itself reads. Not for one read on the way to another value, up to a caller or in
        a callee: the class of the object that value is on, or the call, may say more
        (`Entity(Holder[One])` hands `Holder.__init__` a `One`, whatever the limit there is)."""
        written = self._index.declared.declared_parameters.get((method, index))
        if (
            not self._walk.reader.declared_types
            or written is None
            or frames
            or any(step.context[0] == CALLER_OF for step in trail)
        ):
            return reached
        limited = self._types.at_limits(written, owner_of(bare_descriptor(method)) or "")
        if limited is written:
            return reached
        # What `open_filled` gave with the variable in it (`list[T]`) is that type at its limit.
        said = self._parameter_classes(written)
        left = tuple((path, unresolved(EXTERNAL) if one in said else one) for path, one in reached)
        return self._opened(limited, trail, left)

    def open_filled(
        self, method: str, index: int, trail: Trail, reached: tuple[Reached, ...]
    ) -> tuple[Reached, ...]:
        """For the type reader, each path the callers of parameter `index` of `method` leave
        with no value — none calls it, or the path ends `external`, `not_readable`,
        `non_enumerable`, `cycle` or any other reason but `escapes` — is answered instead by
        the classes the parameter is written to hold, `declared` (ruling R40, OI-324 part 2
        round 3; for the owner of a call the written type is the type, ruled 2026-12-02, as
        the scanner reads a parameter it names); the callers' values come first, path by path
        (`repo: Base` given a `Sub()` is a `Sub`).
        An `escapes` path has a value, changed after it was made, and gains nothing. A written
        type naming no class the workspace knows adds nothing. The written type holds on every
        path into the parameter, so it is one row per class on the parameter's own path, not one
        per open path: the caller paths are not multiplied (the path cap counts them)."""
        if not self._walk.reader.declared_types:
            return reached
        written = self._index.declared.declared_parameters.get((method, index))
        return reached if written is None else self._opened(written, trail, reached)

    def _opened(
        self, written: Mapping[str, Any], trail: Trail, reached: tuple[Reached, ...]
    ) -> tuple[Reached, ...]:
        """`open_filled`, for a parameter `written` so."""
        # A parameter that holds `None` on every path its callers show holds an object of its
        # written type where a call on it runs: `None` has no method.
        # Nor is a `None` handed to a type that holds none, as a written return (ruling R21).
        only_none = bool(reached) and all(answer.null for _, answer in reached)
        no_none = holds_no_none(written)
        opened = [
            (answer.kind == UNRESOLVED and answer.reason != ESCAPES) or (no_none and answer.null)
            for _, answer in reached
        ]
        declared = self._parameter_classes(written)
        # Nor is a value of a class the written type excludes (`old: dict` handed what a call
        # written `-> dict | str` gives), as a value a body returns against its written return.
        opened = [
            is_open or self._overloads.rules_out(declared, answer)
            for is_open, (_, answer) in zip(opened, reached, strict=True)
        ]
        if not only_none and not any(opened):
            return reached
        if not declared:
            return reached
        # For the owner of a call the written type IS the type (ruled 2026-12-02), as the
        # scanner reads a parameter it names: it replaces each open path.
        kept = tuple(one for one, is_open in zip(reached, opened, strict=True) if not is_open)
        return (*kept, *((trail, one) for one in declared))

    def written_whole(self, method: str, index: int) -> tuple[Answer, ...]:
        """For the type reader, the classes parameter `index` of `method` is written to hold,
        where no caller can say more (`AttributeTypes.says_all`); else empty."""
        written = (
            self._index.declared.declared_parameters.get((method, index))
            if self._walk.reader.declared_types
            else None
        )
        classes = () if written is None else self._parameter_classes(written)
        return classes if self._attributes.says_all(classes) else ()

    def _parameter_classes(self, written: Mapping[str, Any]) -> tuple[Answer, ...]:
        return tuple(
            declared_as(member, of_class, given)
            for member, of_class, given in self._types.declared_classes_of(written)
        )

    def _found_on_class(
        self, written_ones: list[str], reached: list[Reached], trail: Trail, frames: "Frames"
    ) -> list[Reached]:
        """`reached`, for an attribute that a class body and a method both write: an object the
        class body writes is found on the class, so its `__get__` runs (`_through_descriptors`);
        one a method writes is read as itself."""
        if not any(self._is_descriptor(answer) for _, answer in reached):
            return reached
        on_class: set[object] = set()
        for one in written_ones:
            constants, produced = self._classes.class_body_writes(one)
            found = self._writes.binding_writes((), constants, produced, one, trail, frames)
            on_class.update(answer.value for _, answer in found if self._is_descriptor(answer))
        return [
            each
            for path, answer in reached
            for each in (
                _through_descriptors(self._index, self._types, written_ones, [(path, answer)])
                if answer.value in on_class
                else [(path, answer)]
            )
        ]

    def _is_descriptor(self, answer: Answer) -> bool:
        return (
            answer.literal_kind == SYMBOL
            and not answer.class_object
            and self._types.descriptor_of(str(answer.value)) is not None
        )

    def _declares_descriptor(self, field: str) -> bool:
        """Whether the class body states that `field` is a descriptor (`owner = Link(C)`): every
        read on an object runs its `__get__`, whatever a method assigns."""
        written = self._index.declared.declared_fields.get(field)
        return written is not None and any(
            not of_class and self._types.descriptor_of(held) is not None
            for held, of_class, _ in self._types.declared_classes_of(written)
        )

    def _attribute(
        self,
        symbol: str,
        trail: Trail,
        frames: "Frames",
        unseen: bool,
        read_on: tuple[str, int] | None,
        own: frozenset[str] | None = None,
    ) -> tuple[Reached, ...]:
        """The answers one written binding of `binding`'s read gives."""
        if unseen:
            return self._outside.from_outside(symbol, trail, frames)
        if read_on is not None:
            scoped = self._objects.object_writes(symbol, read_on, trail, frames)
            if scoped is not None:
                return scoped
            # Placed on no one object: the classes it can be of are what is left to say
            # (`read_on` is the call of the innermost frame, `Objects.object_site`).
            own = self._own_object.narrowed(frames[-1][0], trail, frames)
            row = self._index.calls.sites[read_on]
            if row.get("read") and not self._classes.calls_self(row):
                # The values of every object of the class: which one this is, nothing says. A
                # method's own object is the one the read of its field takes too.
                every = self._classes.own_object(symbol, frames[-1][0]) if own is None else own
                found = self._attribute(symbol, trail, frames, False, None, every)
                return tuple((path, replace(answer, inexact=True)) for path, answer in found)
        if own is not None:
            return self._own_writes(symbol, own, trail, frames)
        return self._writes.binding_writes(
            self._index.edges.writers.get(symbol, ()),
            self._index.writes.constants.get(symbol, ()),
            self._index.writes.produced.get(symbol, ()),
            symbol,
            trail,
            frames,
        )

    def _own_classes(self, symbol: str, trail: Trail, frames: "Frames") -> frozenset[str] | None:
        """The classes of the object the method of the innermost frame reads `symbol` on."""
        method = frames[-1][0]
        found = self._own_object.narrowed(method, trail, frames)
        return self._classes.own_object(symbol, method) if found is None else found

    def _own_writes(
        self, symbol: str, own: frozenset[str], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """The writes of `symbol` made on an object of one of the classes `own`, the read's
        own object (`own_object`; rule 6, "a field is read per object"): a write in a method
        of a class none of whose objects is one of them is another object's, and so is a
        constructor parameter's value at a construction of another class. Where the walk
        cannot tell (a write no method makes, a call on another object), the write stays. A
        class attribute (a class body's write) is one of these objects' only where it is the
        first in that object's class's lookup order and no constructor of it writes the name
        over it (`_class_values`)."""
        written, constants, produced = (
            self._index.edges.writers.get(symbol, ()),
            self._index.writes.constants.get(symbol, ()),
            self._index.writes.produced.get(symbol, ()),
        )
        kept_written, kept_constants, kept_produced = self._classes.own_kept(symbol, own)
        return self._writes.binding_writes(
            tuple(written[at] for at in kept_written),
            tuple(constants[at] for at in kept_constants),
            tuple(produced[at] for at in kept_produced),
            symbol,
            trail,
            frames,
            own,
        )


def _through_descriptors(
    index: ValueIndex, types: TypeReads, written_ones: list[str], reached: list[Reached]
) -> list[Reached]:
    """A class attribute's answers read as Python's attribute lookup reads them (task 9c
    re-review N1): an object whose class (by its ancestors, nearest first) declares
    `__get__` gives what `__get__` is written to return where that names a class; where
    it names a type variable and the class's constructor takes a callable (a decorator
    wrapping a function, pydantic's `deprecated_instance_property`), what the wrapped
    function is written to return; else, or where that is a descriptor in turn, nothing
    read. Never a descriptor class."""
    found: list[Reached] = []
    for path, answer in reached:
        held = (
            answer.value
            if answer.kind == LITERAL
            and answer.literal_kind == SYMBOL
            and not answer.class_object
            and isinstance(answer.value, str)
            else None
        )
        descriptor = None if held is None else types.descriptor_of(held)
        if descriptor is None:
            found.append((path, answer))
            continue
        written, takes_callable = descriptor
        if written is not None and written.get("symbol") == SELF:
            # `__get__` hands back the descriptor object itself.
            found.append((path, answer))
            continue
        classes = () if written is None else types.declared_classes_of(written)
        if not classes and takes_callable and written is not None:
            wrapped = _wrapped_return(index, types, written_ones)
            classes = () if wrapped is None else types.declared_classes_of(wrapped)
        if any(
            not of_class and types.descriptor_of(one) is not None for one, of_class, _ in classes
        ):
            # What `__get__` gives is a descriptor in turn, whose own read is another
            # lookup's: not this value.
            classes = ()
        if classes:
            found.extend(
                (
                    path,
                    declared_as(one, of_class, given),
                )
                for one, of_class, given in classes
            )
        else:
            found.append((path, unresolved(NOT_READABLE)))
    return found


def _wrapped_return(
    index: ValueIndex, types: TypeReads, written_ones: list[str]
) -> Mapping[str, Any] | None:
    """What the function a decorator wraps is written to return: through each call-result
    write of the attribute, the first positional argument of the call that made it, and of
    any call that made that argument (a decorator below it), to the function itself. None
    where the writes disagree or reach no function."""
    found: list[Mapping[str, Any] | None] = []
    for one in written_ones:
        for method, entry in index.writes.produced.get(one, ()):
            current: Mapping[str, Any] | None = entry
            answer: Mapping[str, Any] | None = None
            for _ in range(WRAPPING_DEPTH):
                if current is None:
                    break
                if current.get("kind") == "lambda" and current.get("symbol") is not None:
                    answer = types.function_returns.get(
                        owner_and_name(bare_descriptor(str(current["symbol"])))
                    )
                    break
                source = current.get("source")
                site = None if source is None else _made(index, method, int(source))
                if site is None:
                    break
                positional = [
                    argument
                    for argument in site.get("arguments") or []
                    if argument.get("keyword") is None
                ]
                current = positional[0] if positional else None
            found.append(answer)
    if not found or any(one != found[0] for one in found[1:]):
        return None
    return found[0]


def _made(index: ValueIndex, method: str, value: int) -> Mapping[str, Any] | None:
    """The call in `method` that made value `value`: the call whose result it is, or the
    construction whose object it is (its own receiver)."""
    for ordinal in (
        *index.edges.producers.get((method, value), ()),
        *index.calls.receivers.get((method, value), ()),
    ):
        site = index.calls.sites.get((method, ordinal))
        if site is not None and (
            site.get("result") == value
            or (site.get("name") == INIT and site.get("receiver") == value)
        ):
            return site
    return None
