"""The sections of the module document, in the order a reader meets them.

A section is a module here that binds a `SECTION` (`egress/render/section.py`): the tables it
reads and the function that builds its blocks. To add one is to write the module and its line in
`SECTIONS`; the composition root loads what `DOCUMENT_READS` names, and nothing else changes.

**Which sections print "None found."** Every one that answers "what does this module do" is
always present: the endpoint tables, and after them the two NON-WIRE sections (2O design §4) and
the traces. An empty inbox is not a finding; "this service runs no background work" and "this
service declares no error contract" both ARE, and a section that disappears leaves a reader
unable to tell that answer from a Sextant that never looked (FR-17). `## Open questions` and
`## Catalogs skipped` are hand-off inboxes, and are absent where they hold nothing.

**The order.** The non-wire sections are below the endpoint tables and above the ledger: they are
module SURFACE, like the tables, and not a hand-off inbox like the questions. `## Traces` is below
both, because a trace starts from a ROOT, and a root is an inbound endpoint OR a scheduled job
(2Q `I1`/`I3`): it is a claim about everything above it."""

from sextant.egress.render.section import Section
from sextant.egress.render.sections import (
    coverage,
    error_handling,
    inbound,
    known_gaps,
    open_questions,
    outbound,
    scheduled_work,
    skipped_catalogs,
    structure,
    title,
    traces,
)

SECTIONS: tuple[Section, ...] = (
    title.SECTION,
    coverage.SECTION,
    structure.SECTION,
    inbound.SECTION,
    outbound.SECTION,
    scheduled_work.SECTION,
    error_handling.SECTION,
    traces.SECTION,
    open_questions.SECTION,
    known_gaps.SECTION,
    skipped_catalogs.SECTION,
)

# Every table a section reads, by the names the workspace gives them: what the composition root
# loads, each once.
DOCUMENT_READS: tuple[str, ...] = tuple(
    sorted({name for section in SECTIONS for name in section.reads})
)
