"""What a part of the value walk asks of its walk, and the options of one kind of reader.

A leaf of the walk: it names no part and not `Walk`. It imports `AskerFrames`, which itself
imports only `terms`, so a part that takes `Walking` closes no import circle through
the walk.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol

from sextant.application.resolve.base.value_index import Reached, Trail, ValueIndex
from sextant.application.resolve.values.asker_frames import AskerFrames
from sextant.application.resolve.values.terms import (
    Ancestors,
    Counting,
    Frames,
    Identities,
    Position,
    Window,
)


@dataclass(frozen=True, slots=True)
class Reader:
    """The options of one kind of reader of the walk (`producers_of`, `producer_paths`, ...).
    The defaults are the value walk's own. Each option is true of every walk of the reader."""

    identities: Identities = ()
    # The producer reader's stop set (`producers_of`). Empty for the value walk, which is what
    # keeps its answers exactly what they were: `declared_producer` matches nothing.
    declared: frozenset[tuple[str, str]] = frozenset()
    # False answers a branch between literals `non_enumerable`, as before ruling 7 -- for the
    # one reader that can carry a single address and must not lose the one it had (`fluent`'s
    # assembled url, OI-134). Every other reader takes the default.
    branches: bool = True
    # The chain reader (`CHAIN`): a declared call is followed on through its receiver
    # rather than ending the path.
    along_receivers: bool = False
    # The producer-identity reader (a `producers_of` reader that sets it): an accessor on the
    # value does not open `escapes`. None for every other reader.
    past_accessors: Ancestors | None = None
    # The object reader (`Objects._objects`): which construction a receiver IS. No call made on
    # an object changes which `new` built it, so the `escapes` window does not apply.
    which_object: bool = False
    # The calls that return the object they were called on (ruling 4, spec 2026-10-30), as
    # `(owner, name, descriptor)`: one made on the value does not open `escapes`, and the chain
    # reader gathers it into the chain (`_configured_on`). Empty for every other reader.
    configuring: frozenset[tuple[str, str, str]] = frozenset()
    # The methods whose parameters END a path (a `producers_of` reader that sets it) rather
    # than cross to their callers. Empty for every other reader.
    stop_at_parameters_of: frozenset[str] = frozenset()
    # The producer reader (`producers_of`, `producer_paths`): two ends that differ only in the
    # parameter an `external` answer ended at are two ends (`distinct`). False for every other
    # reader, whose answers stay exactly what they were.
    parameters_apart: bool = False
    # Which splits count for the reader's row (`counts_split`); None, every one.
    counting: Counting = None
    # The calls the reader itself reads, by `(method, ordinal)` (the forward chain walk's
    # declared steps, for the execute-join `chain_joins.joined_through_values` reads): one made
    # on the value, or handed the value, does not open `escapes`, since what it does is read
    # where the reader reads it. Empty for every other reader.
    read_sites: frozenset[tuple[str, int]] = frozenset()
    # The call reader (`CALL_READER`, `PRODUCER_CALL`): a function value ends its path
    # naming the function's body. False for every other reader.
    functions: bool = False
    # The readers of what a call runs: a function under a decorator written to keep it is that
    # function. False for the readers of a registration (`PRODUCER_CALL`), to which each decorator
    # says something (`require_POST`).
    kept_functions: bool = False
    # The producer reader's stop set by site, `(method, ordinal)`: a call that makes an object
    # although its `(owner, name)` names no type (a mount's chain result, design
    # 2026-11-06-reading-decorators §4). Empty for every other reader.
    declared_sites: frozenset[tuple[str, int]] = frozenset()
    # The type reader (`TYPE`): where a body gives a call's result no type, the callee's
    # declared return does. False for every other reader, which never reads a declaration as a
    # value.
    declared_types: bool = False
    # The type reader's first question: a call whose method writes its return gives that type, and
    # the body is not read (`WrittenResults.first`). A walk that took one says so
    # (`READ_WRITTEN`), so its asker can read the bodies where the type is not enough.
    written_first: bool = False
    # The settings reader: a dict a name holds is read entry by entry, one path each
    # (`Path.place`). False for every other reader, for which a dict is no one value.
    entries: bool = False

    @property
    def on_one_object(self) -> bool:
        """Whether each step up to a caller keeps the classes of the object the path runs on
        (`ClassReads.calling`): for a reader of values, so that no address goes to a class that
        does not run it. The readers of what an object is (its class, the call that made it) ask
        of each call of the project; the path cap ends them at the callers of a base constructor,
        and past it the callers of one object lead on through the whole project (GUIDELINES §8.7)."""
        return not (
            self.declared_types or self.which_object or self.declared or self.declared_sites
        )

    def __post_init__(self) -> None:
        for name in (
            "declared",
            "configuring",
            "stop_at_parameters_of",
            "read_sites",
            "declared_sites",
        ):
            object.__setattr__(self, name, frozenset(getattr(self, name)))
        object.__setattr__(self, "identities", tuple(self.identities))


# One reader per kind, by the flags its callers pass (`Reader` says what each flag does). A set
# read from a catalog is filled in at the call: `replace(PRODUCER_OBJECT, declared=declared)`.
# The value walk, every option at its default: `Walk`'s default (`resolve_site`,
# `resolve_positions`, the hand-off reader).
VALUE_READER = Reader()
# The call reader: what a CALL of the value runs (`readers.Tests`, `recipes._read_recipe`).
CALL_READER = Reader(functions=True, kept_functions=True)
# The object walk of `Objects._objects_walked`: which construction a receiver is.
OBJECT_WALK = Reader(which_object=True)
# The producer reader (`producers_of`, `producer_paths`), and its kinds below.
PRODUCER = Reader(parameters_apart=True)
PRODUCER_CALL = Reader(parameters_apart=True, functions=True)
PRODUCER_OBJECT = Reader(parameters_apart=True, which_object=True)
PRODUCER_CALLED_OBJECT = Reader(
    parameters_apart=True, functions=True, kept_functions=True, which_object=True
)
# The type reader (`receiver_paths`): a receiver's TYPE, declared returns read; and the same
# where a written return is not enough: the bodies read, each path by what its body gives.
TYPE = replace(PRODUCER_CALLED_OBJECT, declared_types=True, written_first=True)
TYPE_OF_BODIES = replace(TYPE, written_first=False)
# The chain reader (`shapes.chains`, `scheduled_chain.schedules`): along receivers.
CHAIN = Reader(parameters_apart=True, along_receivers=True)
# The settings schedule reader: the call that made each entry of a dict.
PRODUCER_ENTRIES = Reader(parameters_apart=True, entries=True)


class Walking(Protocol):
    """What a part asks of its walk."""

    @property
    def index(self) -> ValueIndex: ...

    @property
    def deps(self) -> list[set[Any]]: ...

    reader: Reader
    cuts: int
    answers: tuple[str, int] | None
    own_cycles: int
    # What the walk read of its asker's frames: an object walk's answer is kept with them
    # (`Objects._objects_walked`).
    asker_frames: AskerFrames

    def resolve(self, position: Position, trail: Trail, frames: Frames) -> tuple[Reached, ...]: ...

    def entry(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: Frames,
    ) -> tuple[Reached, ...]: ...

    def entered_window(self, callee: str, parameter: int) -> tuple[Window, ...]: ...

    def not_kept(self, question: tuple[str, int] | None = None) -> None: ...

    def depends(self, read: Any) -> None: ...

    def depended(self, site: tuple[str, int]) -> tuple[str, ...]: ...

    def at(self, site: Mapping[str, Any], slot: int | str) -> tuple[Reached, ...]: ...

    def of_site(
        self, site: Mapping[str, Any], slot: int | str, trail: Trail, frames: Frames
    ) -> tuple[Reached, ...]: ...

    def inside(
        self,
        reader: Reader,
        *,
        shared: Any = None,
        asking: frozenset[tuple[str, tuple[str, int]]] = frozenset(),
        base: int | None = None,
    ) -> "Walking":
        """A walk started inside this one, handed this walk's `deps`."""
        ...
