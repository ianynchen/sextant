"""`## Open questions`: what the analysis could not answer, one line for each question."""

import json

from sextant.domain.closed_sets import Anchor
from sextant.domain.enrichment import open_question_identity
from sextant.egress.render.detail_items import candidate_line
from sextant.egress.render.document_model import Block, MachineHeading, MachineList, runs_of
from sextant.egress.render.section import Built, Document, Place, Section
from sextant.egress.render.wire_cells import question_text


def build(document: Document) -> Built:
    """Rendered only when the ledger holds rows (2G design §8): a run with
    nothing to ask leaves the section absent, the `## Catalogs skipped`
    precedent rather than the NFR-7 "looked and found nothing" one —
    this is a hand-off inbox for 2K, and an empty inbox is not a finding."""
    rows, redactor = document.rows["open_questions"], document.redactor
    if not rows:
        return Built(())
    blocks: list[Block] = [MachineHeading(2, "Open questions")]
    places: list[tuple[Place, int]] = []
    for row in rows:
        question = str(row["question"])
        candidates = redactor.redact_candidates(json.loads(str(row["candidates"])))
        rendered = "; ".join(candidate_line(question, c) for c in candidates)
        item = runs_of(f"`{question_text(row, redactor)}` — {question}: {rendered}")
        # One question, one single-item `MachineList`: a `beside-open-
        # question` verdict has to land right after THIS question and no
        # other, so the question needs its own section index to anchor
        # on — a shared list covering every question would only ever let
        # a claim land after the last one.
        blocks.append(MachineList((item,)))
        # `beside-open-question`, per question: a verdict renders under the
        # very line it answers. Keyed on the row's own values, NOT on the
        # rendered line — matching on presentation would make placement
        # depend on how a line happens to be formatted. The key is the
        # SHARED `open_question_identity`, the very function validation
        # matches a verdict on (2K final review, F3): keying on the RAW
        # `path` here while validation canonicalized the redacted one meant
        # a verdict on a question whose path changes under redaction
        # validated cleanly and then rendered after the last question instead of
        # beside its question.
        places.append((open_question_identity(row, redactor), len(blocks)))
    # Where a `beside-open-question` claim goes when no single question owns
    # it: after the last question. Only a verdict names a question; every other
    # kind anchored here is a claim about the open questions as a group.
    places.append((Anchor.BESIDE_OPEN_QUESTION, len(blocks)))
    return Built(tuple(blocks), tuple(places))


SECTION = Section("open questions", reads=("open_questions",), build=build)
