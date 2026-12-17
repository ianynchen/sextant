"""What an engine states about itself, so that no step of a run names a style to know when an
engine runs, what gates it or what it asks.

An engine module binds one `ENGINE`, and `engines.ENGINES` lists it. `derive_endpoints` and the
two passes that file an engine's questions read everything they need from that constant."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, NewType

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import Resolve

# When a catalog runs among the others (D02 §3). It is the engine's to say, never a request a
# catalog file makes, and within one turn the order is inbound before outbound, then the file
# name (NFR-1).
Turn = NewType("Turn", int)

# A catalog whose only effect is the names its channels are read by (spec 2026-09-21 §3a): an
# engine that resolves a channel by such a name runs in a later turn. It mints no row and stamps
# none, so nothing puts it last.
CHANNEL_NAMES = Turn(0)
# A row for what the code states: an annotation, a call, a supertype.
OBSERVED = Turn(1)
# A row nothing in the code states (a framework rule's, a schema's, a configuration key's), or a
# stamp on rows the engines before it minted. Its rows meet the insert-if-absent rule of
# `derive_call_endpoints.sql` after every observed one is in the table, so a prediction never
# displaces an observation.
LATE = Turn(2)
# A catalog that only stamps rows: after every catalog that still has rows to write, or the
# stamp reaches none of them and nothing says so.
STAMPS = Turn(3)


def observed(catalog: Catalog) -> Turn:
    return OBSERVED


def late(catalog: Catalog) -> Turn:
    return LATE


def addressed(catalog: Catalog) -> bool:
    """A catalog's rows are endpoints unless it derives program entry points (`root_kind`,
    design 2026-11-06-reading-decorators §5): a program is started, not addressed, so its rows
    go to `roots`."""
    return catalog.root_kind is None


def never(catalog: Catalog) -> bool:
    """The engine writes a table of its own (2O design §4): no catalog of it has a wire
    identity to declare."""
    return False


@dataclass(frozen=True)
class Gaps:
    """The open questions of an engine's catalogs. They are asked after every engine has run,
    because some answers are known only then (`Gaps.gated`)."""

    ask: Callable[[Resolve, Catalog], list[dict[str, Any]]]
    # Whether they are asked only of a catalog that ran. False where the questions read
    # evidence that names the framework, so a skipped catalog finds nothing, or the finished
    # tables, so a question is true whichever catalog was skipped.
    gated: bool


@dataclass(frozen=True)
class Engine:
    """One style of catalog (D02 §2) and all that is true of it."""

    style: str
    # Writes what one catalog derives, at the catalog's turn.
    derive: Callable[[Resolve, Catalog], None]
    turn: Callable[[Catalog], Turn] = observed
    # Whether a catalog mints rows into `endpoints`, and so declares a protocol and a direction.
    mints_endpoints: Callable[[Catalog], bool] = addressed
    # Whether the rule of the style holds only where the module's build declares the framework
    # (`base/dependencies.py`): true where code that names the framework nowhere can match. An
    # engine that matches an annotation, a type or a schema states False, because the match is
    # the evidence and a build that does not record a transitive would only take rows away.
    dependency_gated: bool = False
    # Runs once, before the first turn, with every catalog of the style that will run.
    prepare: Callable[[Resolve, Sequence[Catalog]], None] | None = None
    gaps: Gaps | None = None
