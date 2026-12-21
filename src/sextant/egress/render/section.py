"""What a section of the module document states about itself (M07) — `Section`: the tables it
reads and the function that builds it — and what it builds from: `Document`, the module, what
its resolve counted, and the rows of those tables.

`egress` reads and renders. The rows are loaded by the composition root (`sextant.api`) and
handed here as data, so no section can reach for a workspace: that is the import-linter
contract "Egress is read-only" in one line."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sextant.application.ports.detector import ModuleModel

# The walk's own answer, carried in as data (2Q `G4`/`I3`): the composition root calls
# `traces_of` and hands the result here, exactly as it hands every table.
from sextant.application.query.trace import Trace
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.domain.closed_sets import Anchor
from sextant.domain.enrichment import EnrichmentOverlay
from sextant.domain.redaction import Redactor
from sextant.egress.render.document_model import Block

# Redaction is DEFAULT-ON at this exit (2K design §1): a caller that names no
# redactor still gets the built-in set, so the failure mode of forgetting to
# wire one is a masked document, never a leaked one. The composition root
# passes the module's own redactor, widened by its `.sextant.yml`.
DEFAULT_REDACTOR = Redactor.from_rules()


@dataclass(frozen=True)
class Document:
    module: ModuleModel
    report: ResolveReport
    commit: str
    # The rows of each table a section reads, by the name the workspace reads it under. A
    # table nobody loaded is a `KeyError` with its name, never an empty list: an empty one
    # would print "None found." for a table nothing looked at.
    rows: Mapping[str, Sequence[dict[str, object]]]
    uncovered: tuple[str, ...] = ()
    # Carried in rather than read off `module`, unlike `libraries_not_resolved`:
    # resolution is a property of the module the detector described, while a
    # scan failing is something that happened during one analysis of it.
    libraries_not_scanned: tuple[str, ...] = ()
    # One walk per row of `roots`, already performed by
    # `application/query/trace.py` and handed in by the composition root.
    # Carried like every table this renderer shows and NOT re-derived
    # here: a renderer reaching for a workspace to walk a graph is derivation
    # hiding in presentation. Empty for a module that exposes nothing and
    # schedules nothing, which renders `None found.`
    traces: Sequence[Trace] = ()
    redactor: Redactor = DEFAULT_REDACTOR
    # The overlay, already schema-validated, or `None` for the ordinary module
    # with no enrichment at all — which assembles to one machine document and
    # therefore to exactly the document this renderer produced before 2K.
    overlay: EnrichmentOverlay | None = None
    # The positions in `overlay.claims` whose referents no longer exist
    # (`application/enrich/stale_claims`). Excluded from the document and
    # counted in a visible notice; the overlay file keeps them. Indices rather
    # than claims because the overlay is a list written wholesale, and a
    # position is what locates one in the file a reader would go and look at.
    stale: frozenset[int] = frozenset()
    _kept: dict[Callable[..., Any], Any] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def kept[T](self, build: Callable[["Document"], T]) -> T:
        """What `build(self)` returns, built once and handed back on every later call. Keyed by
        `build` itself, as `Resolve.kept` is, and read by every section and written by none."""
        if build not in self._kept:
            self._kept[build] = build(self)
        found: T = self._kept[build]
        return found


@dataclass(frozen=True)
class ConfigListing:
    """The place of a verdict on a configuration key (2N design §2): it answers one of the
    "Configuration key unresolved" lines, which the document prints as one listing."""


CONFIG_LISTING = ConfigListing()

# Where a claim of an overlay can go (2K design §6): one of the overlay's own anchors, the
# configuration listing, or beside the open question with this identity
# (`domain/enrichment.open_question_identity`).
type Place = Anchor | ConfigListing | tuple[str | None, ...]


@dataclass(frozen=True)
class Built:
    """A section's blocks, and the places among them where a claim can go. Each offset counts
    the blocks of THIS section that come before the claim.

    A place is recorded where it happens, as the section is built, rather than found afterwards
    by searching the finished document for a heading. A search would make placement depend on how
    a heading is spelled — and on whether an earlier claim's prose happened to contain the same
    words — which is precisely the markdown-parsing round trip §6b forbids."""

    blocks: tuple[Block, ...]
    places: tuple[tuple[Place, int], ...] = ()


@dataclass(frozen=True)
class Section:
    """One section of the document. `reads` names every table its `build` takes from
    `Document.rows`, and the composition root loads no other."""

    name: str
    reads: tuple[str, ...]
    build: Callable[[Document], Built]
