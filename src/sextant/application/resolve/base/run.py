"""One run of the resolver: the workspace it reads and writes, the catalogs and capabilities
it runs with, and what its steps share. And what a step of it is: a `Pass`, which states the
tables it needs empty and the passes it follows.

What every step of a run needs twice is built once and kept here, by the run that made it: a
second run, on the same workspace or another, builds its own. A value that reads only facts is
not kept here but in the workspace (`Workspace.once`), whose lifetime is the load's; a value
that reads a derived table is, because a derivation can change it between two resolves of one
load."""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace


class Resolve:
    """One run. `catalogs` is every catalog of the run in the loader's order, `capabilities`
    what the scanners and the run itself have earned, `shadow` whether the run also records
    what the value walk would resolve."""

    def __init__(
        self,
        workspace: Workspace,
        catalogs: Sequence[Catalog] = (),
        capabilities: Collection[str] = (),
        *,
        shadow: bool = False,
    ) -> None:
        self.workspace = workspace
        self.catalogs = tuple(catalogs)
        self.capabilities = frozenset(capabilities)
        self.shadow = shadow
        self._kept: dict[Callable[..., Any], Any] = {}

    def kept[T](self, build: Callable[["Resolve"], T]) -> T:
        """What `build(self)` returns, built once and handed back on every later call until
        `bindings_changed`. Keyed by `build` itself, as `Workspace.once` is, and read by every
        consumer and written by none."""
        if build not in self._kept:
            self._kept[build] = build(self)
        found: T = self._kept[build]
        return found

    def bindings_changed(self) -> None:
        """Drops everything kept: `bound_receivers` was rewritten, and what is kept here may
        have been read from it."""
        self._kept.clear()


@dataclass(frozen=True)
class SkippedCatalog:
    catalog_id: str
    missing_capabilities: tuple[str, ...]
    # The boundary kinds this catalog would have fed had it run (spec 2026-10-22 §4b),
    # recorded here because the catalog is in hand and a bundle's reader will not have it.
    feeds: tuple[str, ...] = ()
    # WHICH gate skipped it, one of `observability`'s `SKIP_` constants (ruled 2026-10-22):
    # the map reads it to tell a framework simply not used from a gap, so it is data, never parsed
    # from `missing_capabilities`' prose. `None` only where nothing recorded one — a
    # skip read back from a `metadata.json` written before the field existed.
    cause: str | None = None


@dataclass(frozen=True)
class Outcome:
    """What a pass reports beside the rows it writes, each part empty where it has none."""

    skipped: tuple[SkippedCatalog, ...] = ()
    # How many catalogs that RAN feed each boundary kind (spec 2026-10-22 §4b); kinds with
    # none are absent.
    catalogs_run: Mapping[str, int] = field(default_factory=dict)
    # The types an expansion reached and could not open (FR-17).
    unexpanded_types: tuple[str, ...] = ()
    value_resolutions: int = 0

    def joined(self, other: "Outcome | None") -> "Outcome":
        """This and `other` as one. A type two passes walked into is reported once: the gap is
        in the type, not in how many passes met it."""
        if other is None:
            return self
        kinds = dict.fromkeys([*self.catalogs_run, *other.catalogs_run])
        return Outcome(
            skipped=(*self.skipped, *other.skipped),
            catalogs_run={
                kind: self.catalogs_run.get(kind, 0) + other.catalogs_run.get(kind, 0)
                for kind in kinds
            },
            unexpanded_types=tuple(
                dict.fromkeys([*self.unexpanded_types, *other.unexpanded_types])
            ),
            value_resolutions=self.value_resolutions + other.value_resolutions,
        )


@dataclass(frozen=True)
class After:
    """A pass that must have run before, by its name, and why."""

    name: str
    because: str


@dataclass(frozen=True)
class Pass:
    """One step of a run. The module that owns the step states it in a constant, and `PASSES`
    (`resolve/passes/pipeline.py`) lists it at its place.

    `empties` names the tables the runner empties just before `run`: those more than one
    writer fills, each of which only inserts, so that a reset inside one would erase what the
    other wrote. The first pass that writes such a table states it. A table with one writer is
    emptied by that writer, or here where the writer may return before it writes. Both are
    unconditional: a resolve with nothing to write leaves an empty table, never the last
    resolve's rows."""

    name: str
    run: Callable[[Resolve], Outcome | None]
    empties: tuple[str, ...] = ()
    after: tuple[After, ...] = ()
