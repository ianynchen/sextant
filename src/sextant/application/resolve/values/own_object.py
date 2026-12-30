"""Which classes the object a method runs on can be, on one path."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.value_index import (
    INIT,
    Reached,
    Step,
    Trail,
    ValueIndex,
    object_of,
)
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.asker_frames import AskerFrames, frame_of
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.possible_classes import PossibleClasses
from sextant.application.resolve.values.terms import RUNS_ON, Frames
from sextant.domain.symbols import bare_descriptor, owner_of

# A class and the type arguments an object of it is written with (`Rows[One]`).
WrittenAs = tuple[str, tuple[str, ...]]


class OwnObject:
    """One per walk. A method of `Base` runs on objects of each class below it (`ClassReads.
    own_classes`); on one path it runs on the object it was called on:

        class Base:
            def current(self): return self.held
        class First(Base):
            def use(self): self.current().go()      # `current` runs on a `First`

    Only for a module that reads attributes by name (`calls_self`): the JVM's facts do not tell a
    call on `this` from one on a receiver with two producers."""

    def __init__(self, index: ValueIndex, asker_frames: AskerFrames) -> None:
        self._sites = index.calls.sites
        self._by_name = index.code.rules.attributes_by_name
        self._classes = index.code.fold(ClassReads)
        self._types = index.code.fold(TypeReads)
        self._possible = index.code.fold(PossibleClasses)
        self._asker_frames = asker_frames

    def narrowed(self, method: str, trail: Trail, frames: Frames) -> frozenset[str] | None:
        """The classes of the object `method` runs on where the path says more than its class
        does, else None."""
        every = self._classes.own_classes(method) if self._by_name else None
        if every is None or len(every) == 1:
            return None
        found = self._on_path(method, every, trail, frames, frozenset())
        return None if found == every else found

    def called_on(
        self, row: Mapping[str, Any], method: str, trail: Trail, frames: Frames
    ) -> frozenset[str] | None:
        """The classes of the object the call `row` in `method` is made on, where that is the
        object `method` runs on; else None."""
        if not self._classes.calls_self(row):
            return None
        found = self.narrowed(method, trail, frames)
        return self._classes.own_classes(method) if found is None else found

    def on_path(self, method: str, trail: Trail, frames: Frames) -> frozenset[str] | None:
        """The classes the path says the object `method` runs on is of, `method` read through
        its callers (no frame entered it); None where the path says no more than its class."""
        if frame_of(frames, method) is not None:
            return None
        held = self._stepped(self._classes.body_with_self(method), trail, frames)
        return None if held is None or held[3] == self._classes.running(method) else held[3]

    def stated(
        self, symbol: str, method: str, trail: Trail, frames: Frames
    ) -> frozenset[str] | None:
        """The classes the path says the object `method` reads its attribute `symbol` on is of
        (`RUNS_ON`), where the class model knows no such method: a read written on the object
        itself, `config.url` (`Returns.held`). None where the path says nothing."""
        if owner_of(bare_descriptor(symbol)) != owner_of(bare_descriptor(method)):
            return None
        held = self._stepped(method, trail, frames)
        return None if held is None else held[3]

    def written_as(
        self, symbol: str, method: str, trail: Trail, frames: Frames
    ) -> WrittenAs | None:
        """The class and the type arguments the object `method` reads its attribute `symbol` on is
        written with on this path (`rows: Rows[One]`, then `rows.first()`), which fill the type
        variables `method` reads by; None where the path states no type arguments, and where the
        attribute's class has no type variable."""
        if not self._types.class_parameters.get(owner_of(bare_descriptor(symbol)) or ""):
            return None
        return self._written(method, trail, frames, frozenset())

    def _written(
        self, method: str, trail: Trail, frames: Frames, seen: frozenset[str]
    ) -> WrittenAs | None:
        body = self._classes.body_with_self(method)
        held = self._stepped(body, trail, frames)
        if held is not None:
            return held[4] if len(held) > 4 and held[4][1] else None
        call = None if body in seen else self._asker_frames.frame_in(frames, body)
        row = None if call is None else self._sites.get(call)
        if call is None or row is None:
            return None
        if self._classes.calls_self(row) or self._classes.calls_super(row):
            return self._written(call[0], trail, frames, seen | {body})
        given = self._types.receiver_arguments(row)
        return (str(row["owner"]), given) if given else None

    @staticmethod
    def _stepped(body: str, trail: Trail, frames: Frames) -> tuple[Any, ...] | None:
        """What the trail says of the object `body` runs on (`RUNS_ON`), if anything."""
        here = (RUNS_ON, body, frame_of(frames, body))
        return next((step.context for step in trail if step.context[:3] == here), None)

    def _on_path(
        self, method: str, every: frozenset[str], trail: Trail, frames: Frames, seen: frozenset[str]
    ) -> frozenset[str]:
        """`every`, less what a write read for a known object says (`RUNS_ON`,
        `BindingWrites.binding_writes`), or the call the path entered `method` through. A step
        that leaves no class says nothing here: a class whose parents were not all read can be
        below a type the facts do not name."""
        body = self._classes.body_with_self(method)
        held = self._stepped(body, trail, frames)
        if held is not None:
            return every & held[3] or every
        call = None if body in seen else self._asker_frames.frame_in(frames, body)
        row = None if call is None else self._sites.get(call)
        if call is None or row is None:
            return every
        return every & self._called_on(row, call[0], every, trail, frames, seen | {body}) or every

    def _called_on(
        self,
        row: Mapping[str, Any],
        caller: str,
        every: frozenset[str],
        trail: Trail,
        frames: Frames,
        seen: frozenset[str],
    ) -> frozenset[str]:
        """The classes of the object the call `row` in `caller` is made on; `every` where the
        facts do not say."""
        owner = row.get("owner")
        if self._classes.calls_self(row) or self._classes.calls_super(row):
            own = self._classes.own_classes(caller)
            return every if own is None else self._on_path(caller, own, trail, frames, seen)
        if owner is None:
            return every
        if row["name"] == INIT and object_of(row) is not None and row["invoke_kind"] == "special":
            return frozenset((str(owner),))
        return self._possible.of(str(owner), self._types.receiver_arguments(row))


def read_on(
    body: str,
    classes: frozenset[str],
    trail: Trail,
    frames: Frames,
    read: Callable[[Trail, Frames], Sequence[Reached]],
) -> list[Reached]:
    """What `read` gives where `body` runs on an object of one of `classes`: the path says so
    (`RUNS_ON`) while it is read, and no more after."""
    step = Step((RUNS_ON, body, frame_of(frames, body), classes), RUNS_ON)
    return [
        (tuple(one for one in path if one != step), found)
        for path, found in read((*trail, step), frames)
    ]
