"""`## Known gaps`: what this document does not say, each gap named (FR-17)."""

from sextant.egress.render.detail_items import library_gap_item
from sextant.egress.render.document_gaps import GAPS
from sextant.egress.render.document_model import MachineHeading, MachineList, runs_of
from sextant.egress.render.metadata import KNOWN_GAPS, known_gaps_of
from sextant.egress.render.section import Built, Document, Section


def build(document: Document) -> Built:
    module = document.module
    # The sentences of the gaps that are true of this module, by the key each one pairs
    # with in `KNOWN_GAPS` (Android outbound Task 7).
    stated = set(known_gaps_of(module))
    gap_items = [runs_of(gap) for key, gap in zip(KNOWN_GAPS, GAPS, strict=True) if key in stated]
    # Named one by one, because a compiled source nothing read is the one gap
    # a reader can act on: it says which part of the module this document is
    # silent about (FR-17, M03).
    gap_items += [
        runs_of(f"Not read, so nothing above accounts for it: `{source}`.")
        for source in document.uncovered
    ]
    # Named one by one for the same reason: a payload type nothing could open
    # is the gap between "this shape is the contract" and "this shape is as
    # much of the contract as anyone could see", and only the name says which
    # catalog entry would close it (FR-17).
    # F4 §5.2 (W25): the LEVER, not only the gap. A payload type nothing could open
    # used to render as a bare statement of absence, which tells a reader that something
    # is missing and nothing about how to get it — and the two ways to get it are both
    # things only they can do. A type compiled in a reactor sibling arrives once that
    # sibling is built; one compiled in a third-party jar arrives once `extract_libraries`
    # names it. Neither is something this analysis can do on the reader's behalf, which
    # is exactly why naming them is the whole value of the line (§8.1 rule 3).
    gap_items += [
        runs_of(
            f"Not expanded, so the shapes referring to it are open: `{symbol}`. "
            "Its fields arrive when the module that compiles it is built alongside this "
            "one, or — for a type from a dependency outside the build — when "
            "`extract_libraries` names that dependency in `.sextant.yml`."
        )
        for symbol in document.report.unexpanded_types
    ]
    # Named one by one for the same reason again: a library this module asked
    # to extract and nobody could read is the difference between "nothing is
    # called through it" and "nobody looked" (FR-17, M02). Both lists carry
    # `<coordinate>: <reason>`, and the reason is the point — it says what to
    # go and do, which a bare coordinate never could.
    gap_items += [
        library_gap_item("Not resolved", entry) for entry in module.libraries_not_resolved
    ]
    gap_items += [
        library_gap_item("Not scanned", entry) for entry in document.libraries_not_scanned
    ]
    return Built((MachineHeading(2, "Known gaps"), MachineList(tuple(gap_items))))


SECTION = Section("known gaps", reads=(), build=build)
