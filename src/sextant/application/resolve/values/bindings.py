"""Reads a name or attribute binding."""

from collections.abc import Mapping
from typing import Any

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
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.objects import Objects
from sextant.application.resolve.values.outside import OutsideReads
from sextant.application.resolve.values.paths import only, unresolved
from sextant.application.resolve.values.rows import owner_and_name
from sextant.application.resolve.values.terms import (
    ESCAPES,
    EXTERNAL,
    NO_WRITER,
    NOT_READABLE,
    WRAPPING_DEPTH,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.symbols import bare_descriptor, owner_of


class Bindings:
    """Reads a name or attribute binding.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `OutsideReads`, `BindingWrites`, `Objects`, `CallIdentity` and `AttributeTypes`."""

    def __init__(
        self,
        walk: Walking,
        outside: OutsideReads,
        writes: BindingWrites,
        objects: Objects,
        identity: CallIdentity,
        attributes: AttributeTypes,
    ) -> None:
        self._walk = walk
        self._attributes = attributes
        self._writes = writes
        self._objects = objects
        self._identity = identity
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._types = walk.index.code.fold(TypeReads)
        self._outside = outside

    def binding(
        self,
        symbol: str,
        trail: Trail,
        frames: "Frames",
        unseen: bool = False,
        read_on: tuple[str, int] | None = None,
        own: frozenset[str] | None = None,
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
        written_ones = [
            one
            for one in namespace
            if self._index.edges.writers.get(one)
            or self._index.writes.constants.get(one)
            or self._index.writes.produced.get(one)
        ]
        # **A declared attribute is its declaration's type where no write says more**
        # (OI-324 part 2), for the type reader: `client: HttpClient` in a class body (PEP 526),
        # on every type of the read's namespace (ruling R33), one answer per class. A write
        # whose value the walk reads no type of, a write by code nothing scanned, and no write
        # at all (a dataclass's generated `__init__`) take it.
        declared = self._declared_field(
            symbol, bool(written_ones) and not self._classes.class_body_only(written_ones)
        )
        if not declared and self._walk.reader.declared_types:
            declared = self._attributes.assigned(symbol, written_ones)
        if not written_ones and declared:
            return tuple((trail, answer) for answer in declared)
        if not written_ones:
            if beyond:
                return only(trail, unresolved(EXTERNAL))
            # **A name a `def` binds is that function** (Python's rule), for the call reader: a
            # file importing it reads it as a field, which nothing writes because the `def` is
            # the binding (`from deps import get_db`, then `Depends(get_db)`). One answer per
            # function of the name, as a `lambda` entry names its body.
            named_functions = (
                self._classes.bound_functions(symbol) if self._walk.reader.functions else ()
            )
            if named_functions:
                return tuple(
                    (trail, Answer(kind=LITERAL, literal_kind=SYMBOL, value=function))
                    for function in named_functions
                )
            named = self._classes.named_type_in(symbol)
            if named is not None:
                return only(
                    trail,
                    Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, class_object=True),
                )
            return only(trail, unresolved(NO_WRITER))
        reached: list[Reached] = []
        for one in written_ones:
            reached.extend(self._attribute(one, trail, frames, unseen, read_on, own))
        if own is not None and not reached:
            # Every write is made on another class's objects: none on this one.
            reached.append((trail, unresolved(NO_WRITER)))
        if beyond:
            reached.append((trail, unresolved(EXTERNAL)))
        if (
            self._types.descriptors
            and owner_of(bare_descriptor(symbol)) not in self._types.module_types
            and (
                self._classes.class_body_only(written_ones)
                or any(self._declares_descriptor(one) for one in written_ones)
            )
        ):
            reached = _through_descriptors(self._index, self._types, written_ones, reached)
        if declared:
            # For the owner of a call the written type IS the type (ruled 2026-12-02): it
            # replaces a write by code nothing scanned too, as a written return does, and
            # fills the type arguments a written value leaves open (`narrower_classes`: `XS: list[A]
            # = [A(), B()]` is a `list[A]`). Not a narrower class: a subclass's declaration
            # (`processor: GoveeProcessor`) is among them, and no type of the base's objects.
            reached = [
                typed
                for path, answer in reached
                for typed in (
                    [(path, one) for one in declared]
                    if answer.kind == UNRESOLVED
                    else [
                        (path, one)
                        for one in self._types.narrower_classes(answer, declared, subclasses=False)
                    ]
                    or [(path, answer)]
                )
            ]
        return self._identity.distinct(reached)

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
        if written is None:
            return reached
        # A parameter that holds `None` on every path its callers show holds an object of its
        # written type where a call on it runs: `None` has no method.
        only_none = bool(reached) and all(answer.null for _, answer in reached)
        if not only_none and not any(
            answer.kind == UNRESOLVED and answer.reason != ESCAPES for _, answer in reached
        ):
            return reached
        declared = tuple(
            Answer(
                kind=LITERAL,
                value=member,
                literal_kind=SYMBOL,
                declared=True,
                class_object=of_class,
                arguments=given,
            )
            for member, of_class, given in self._types.declared_classes_of(written)
        )
        if not declared:
            return reached
        # For the owner of a call the written type IS the type (ruled 2026-12-02), as the
        # scanner reads a parameter it names: it replaces each open path.
        kept = tuple(
            (path, answer)
            for path, answer in reached
            if answer.kind != UNRESOLVED or answer.reason == ESCAPES
        )
        return (*kept, *((trail, one) for one in declared))

    def _declared_field(self, symbol: str, on_instance: bool = False) -> tuple[Answer, ...]:
        """The classes the field `symbol` is declared to hold (`ClassReads.declaring`), for the
        type reader: each declaration's class, or each class of its union. None where the reader is
        another, no field of it is declared, or one declaration names no class (`Any`, a
        type variable, a type the file did not name): the list would not be closed.
        `on_instance`: a method writes the attribute, so the object an instance holds is read
        as itself (`class_body_only`, review R2-2) and only a class known to define `__get__`
        (`descriptor_of`, a data descriptor the class may hold, as `Mapped` is) is refused;
        else every class is held to `plain_attribute`."""
        if not self._walk.reader.declared_types or not self._index.declared.declared_fields:
            return ()
        found: dict[tuple[str, bool, tuple[str, ...]], None] = {}
        for one, reader in self._classes.declaring(symbol):
            written = self._index.declared.declared_fields.get(one)
            if written is not None and reader is not None:
                written = self._types.mapped(written, reader, owner_of(one))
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

    def _declares_descriptor(self, field: str) -> bool:
        """Whether the class body states that `field` is a descriptor (`owner = Link(C)`): every
        read on an object runs its `__get__`, whatever a method assigns."""
        written = self._index.declared.declared_fields.get(field)
        return written is not None and any(
            not of_class and self._types.descriptor_of(held) is not None
            for held, of_class, _ in self._types.declared_classes_of(written)
        )

    def _read_on_object(
        self, reader: str | None, held: str, of_class: bool, arguments: tuple[str, ...]
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """What a field declared `held` gives an object of the class `reader` where `held` is a
        descriptor whose overloads state it (`TypeReads.object_read`); empty for any other."""
        if of_class or reader is None:
            return ()
        return self._types.object_read(held, arguments, reader)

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
                    Answer(
                        kind=LITERAL,
                        value=one,
                        literal_kind=SYMBOL,
                        declared=True,
                        class_object=of_class,
                        arguments=given,
                    ),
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
