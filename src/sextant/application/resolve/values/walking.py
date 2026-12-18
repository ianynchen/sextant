"""What a part of the value walk asks of its walk, and the options of one kind of reader.

A leaf: it names no part and not `Walk`, so a part that takes `Walking` closes no import
circle through the walk.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from sextant.application.resolve.base.value_index import Reached, Trail, ValueIndex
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

    # The producer reader's declared-producer stop set (`producers_of`). Empty for the value
    # walk, which is what keeps its answers exactly what they were.
    identities: Identities = ()
    declared: frozenset[tuple[str, str]] = frozenset()
    # False answers a branch between literals `non_enumerable`, for the one reader that can
    # carry a single address and must not lose the one it had (`fluent`'s assembled url).
    branches: bool = True
    # The chain reader: a declared call is followed on through its receiver.
    along_receivers: bool = False
    # The producer-identity reader: an accessor on the value does not open `escapes`.
    past_accessors: Ancestors | None = None
    # The object reader: which construction a receiver IS; the `escapes` window does not apply.
    which_object: bool = False
    # The calls that return the object they were called on, as `(owner, name, descriptor)`.
    configuring: frozenset[tuple[str, str, str]] = frozenset()
    # The methods whose parameters END a path rather than cross to their callers.
    stop_at_parameters_of: frozenset[str] = frozenset()
    # Two ends that differ only in the parameter an `external` answer ended at are two ends.
    parameters_apart: bool = False
    # Which splits count for the reader's row (`counts_split`); None, every one.
    counting: Counting = None
    # The calls the reader itself reads, by `(method, ordinal)`.
    read_sites: frozenset[tuple[str, int]] = frozenset()
    # The call reader: a function value ends its path naming the function's body.
    functions: bool = False
    # The producer reader's stop set by site, `(method, ordinal)`.
    declared_sites: frozenset[tuple[str, int]] = frozenset()
    # The type reader: where a body gives a call's result no type, the callee's declared
    # return does.
    declared_types: bool = False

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


class Walking(Protocol):
    """What a part asks of its walk."""

    @property
    def index(self) -> ValueIndex: ...

    @property
    def deps(self) -> list[set[Any]]: ...

    reader: Reader
    cuts: int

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
