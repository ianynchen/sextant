"""One run of the resolver: the workspace it reads and writes, the catalogs and capabilities
it runs with, and what its steps share.

What every step of a run needs twice is built once and kept here, by the run that made it: a
second run, on the same workspace or another, builds its own. A value that reads only facts is
not kept here but in the workspace (`Workspace.once`), whose lifetime is the load's; a value
that reads a derived table is, because a derivation can change it between two resolves of one
load."""

from collections.abc import Callable, Collection, Sequence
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
