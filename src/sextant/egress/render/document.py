"""The module architecture document (M07). Adds no information: every row
comes from the workspace's tables, and every omission — the call graph, a Maven POM the
detector could not read correctly, a payload type nothing could expand, or a
catalog skipped by capability gating — is named rather than silently absent
(NFR-7).

**A section owns what it reads** (SEXTANT-603). Each one is a module of `sections/`; this file
joins them, and places the claims of an overlay between their blocks.

**Two serializers, one assembly (2K design §6/§6b).**
`assemble_module_document` produces the `AssembledDocument` — a list of typed
sections — and `markdown_document` writes it out as `architecture.md`. The
HTML emitter consumes the SAME list. Nothing downstream parses the finished
markdown to find out where a claim went: placement is decided once, in
`claim_interleave.py`, and a second serializer that had to re-derive it would
eventually disagree.

**Add-only.** An overlay's claims are INTERLEAVED at their anchors; machine
text is never rewritten, reordered or replaced. The machine half of the
document is emitted verbatim in the order it was built, and the only bytes an
overlay can add outside its own block are the blank lines that keep a
blockquote from swallowing the line after it. With no overlay the output is
byte-identical to what this renderer produced before any of this existed.
"""

from sextant.egress.render.claim_interleave import Anchors, interleave
from sextant.egress.render.document_model import AssembledDocument, Block
from sextant.egress.render.section import Document, Place, Section
from sextant.egress.render.sections import SECTIONS


def assemble_module_document(
    document: Document, sections: tuple[Section, ...] = SECTIONS
) -> AssembledDocument:
    """Adds no information. Every row comes from the graph, and every omission
    is stated (M07). Rendering the same report twice is byte-identical
    (NFR-1): nothing here reads a clock, and endpoint and shape order is
    whatever the graph query already fixed.

    The two columns that can carry an address — `path`, through
    `wire_identity`, and `peer` — pass `redactor` on their way into a line.
    One thing here renders a configuration VALUE: a property condition's
    evidence quotes the value each environment's configuration sets (spec
    2026-10-23-deployment-set-conditions §3b), stated on a bean's conditions
    line and a trace's candidate lines — so both read their evidence through
    `masked_evidence`, which masks each quoted value by its key under this
    redactor (`redact_condition_evidence`). Otherwise the module document names
    the expression a row carries and the KEYS pass 2 could not resolve, never
    the values behind them, so the resolved-config exposure this redactor
    closes is the export exit's (`storage/duckdb/bundle_export.py`)."""
    blocks: list[Block] = []
    places: dict[Place, int] = {}
    for section in sections:
        built = section.build(document)
        for place, offset in built.places:
            # The first question with an identity owns it, where two rows share one.
            places.setdefault(place, len(blocks) + offset)
        blocks += built.blocks
    return interleave(
        tuple(blocks),
        Anchors(places, len(blocks)),
        document.overlay,
        document.stale,
        document.redactor,
    )
