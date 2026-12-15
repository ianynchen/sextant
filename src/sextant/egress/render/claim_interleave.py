"""Places enrichment claims among the machine sections."""

from dataclasses import dataclass

from pydantic import ValidationError

from sextant.domain.closed_sets import Anchor
from sextant.domain.enrichment import Claim, ConfigQuestionRef, EnrichmentOverlay, VerdictClaim
from sextant.domain.redaction import Redactor
from sextant.egress.render.document_model import (
    AssembledDocument,
    EnrichmentSection,
    Section,
    StaleNoticeSection,
)


class ClaimRedactionError(ValueError):
    """A redaction rule that leaves a claim unreadable.

    The redactor is applied to a claim's own strings at assembly, and the
    result is re-validated against the claim's schema. Almost every rule leaves
    that intact — it rewrites prose. A pathological one (a value pattern
    matching `llm`, say, or one that eats a required field whole) does not, and
    the honest answer is to refuse the render and say which rule did what: the
    alternative is publishing a claim with a field replaced by a marker, or
    reporting a repository's own `redact:` section as a crash in the tool.
    """


@dataclass(frozen=True)
class _Anchors:
    """The indices into the assembled `sections` list that the four anchors of
    `domain/enrichment.Anchor` name (2K design §6; keyed on SECTION INDEX
    rather than line offset since 2M design §5b's typed-section refactor —
    the flat line list these used to be offsets into is gone).

    Recorded WHERE THEY HAPPEN, as the sections are built, rather than found
    afterwards by searching the finished document for a heading. A search
    would make placement depend on how a heading is spelled — and on whether
    an earlier claim's prose happened to contain the same words — which is
    precisely the markdown-parsing round trip §6b forbids.
    """

    structure_end: int
    endpoints_end: int
    # One entry per open question, in the order the section renders them: the
    # row's identity and the index just past its own single-item section.
    beside_question: tuple[tuple[tuple[str | None, ...], int], ...]
    questions_end: int
    # Where a config-shaped verdict lands (2N design §2): the index just past
    # the Coverage section's single `MachineList`, which is where the
    # "Configuration key unresolved" lines it answers are printed. One index
    # for the whole listing, not one per row — unlike `beside_question`,
    # config rows are not each given their own single-item section.
    config_end: int
    document_end: int

    def index_of(self, claim: Claim) -> int:
        """Where `claim` goes. An endpoint-shaped `beside-open-question`
        verdict goes under the line of the very question it answers; a
        config-shaped one goes beside the coverage table's unresolved-
        configuration listing; anything else anchored there goes after the
        last question, since nothing in a component, section or diagram claim
        names a single row."""
        if claim.anchor is Anchor.AFTER_COMPONENT_OVERVIEW:
            return self.structure_end
        if claim.anchor is Anchor.AFTER_ENDPOINT_TABLE:
            return self.endpoints_end
        if claim.anchor is Anchor.END_OF_DOCUMENT:
            return self.document_end
        if isinstance(claim, VerdictClaim):
            if isinstance(claim.question, ConfigQuestionRef):
                return self.config_end
            for identity, index in self.beside_question:
                if identity == claim.question.identity:
                    return index
        return self.questions_end


def _interleave(
    machine_sections: tuple[Section, ...],
    anchors: _Anchors,
    overlay: EnrichmentOverlay | None,
    stale: frozenset[int],
    redactor: Redactor,
) -> AssembledDocument:
    """The typed machine sections and the overlay's claims as one ordered
    section list.

    **Deterministic by construction** (NFR-1): claims are grouped by the
    section index their anchor resolves to, the indices are visited in
    ascending document order, and within one index the claims keep the order
    the overlay file lists them in. Nothing here sorts by content, so
    re-running assembly over the same workspace and the same overlay produces
    the same list.

    With 2M design §5b's typed sections, there is no line list left to slice:
    a claim at index N is simply inserted before `machine_sections[N]` (or
    after everything, at `N == len(machine_sections)`), which is what makes
    this a single pass over the machine list rather than the line-splitting
    this used to be.
    """
    placed: dict[int, list[Claim]] = {}
    if overlay is not None:
        for index, claim in enumerate(overlay.claims):
            if index in stale:
                continue
            placed.setdefault(anchors.index_of(claim), []).append(
                _redacted_claim(index, claim, redactor)
            )

    # A claim dropped silently is exactly what this file's own discipline
    # refuses everywhere else (NFR-7's visible stale-claim notice, below): a
    # section index outside the document's own range would otherwise sit in
    # `placed` unvisited by either loop below and vanish with no trace. Every
    # `_Anchors.index_of` result is built from `len(sections)` at some point
    # during assembly, so this never fires in practice — it is here for the
    # day a future anchor kind computes one wrong, so that bug is a loud
    # failure here rather than a claim quietly missing from the page.
    for section_index in placed:
        if not 0 <= section_index <= len(machine_sections):
            raise ValueError(
                f"claim anchor resolved to section index {section_index}, outside "
                f"the document's own 0..{len(machine_sections)} range — a claim must "
                "never be silently dropped"
            )

    sections: list[Section] = []
    for index, section in enumerate(machine_sections):
        if index in placed:
            assert overlay is not None
            sections.append(EnrichmentSection(overlay.produced_by, tuple(placed[index])))
        sections.append(section)
    if len(machine_sections) in placed:
        assert overlay is not None
        sections.append(
            EnrichmentSection(overlay.produced_by, tuple(placed[len(machine_sections)]))
        )
    if stale and overlay is not None:
        sections.append(StaleNoticeSection(overlay.produced_by, len(stale)))
    return tuple(sections)


def _redacted_claim(index: int, claim: Claim, redactor: Redactor) -> Claim:
    """One claim with every string it carries passed through the redactor.

    **Belt and braces, stated as such.** A claim's prose is model output that
    already came back through Sextant's own tools, and those redact on read
    (2K design §4) — so in the ordinary case this changes nothing. It is
    applied anyway because the overlay has a second door: `--ingest` accepts
    answers from an agent that ran under its own permissions and outside our
    jail (design §3's honesty note), and render is a publishing exit. Masking
    at ASSEMBLY rather than in a serializer is what makes it apply to both
    outputs: the HTML emitter reads these same claims.

    `redact_json` over the model's own JSON, rather than a hand-written walk
    of the four claim shapes: one traversal that already knows to touch string
    leaves and leave object keys alone, and a fifth claim kind inherits it
    without anyone remembering to extend a walk.

    Re-validated afterwards, and a failure is `ClaimRedactionError` naming the
    claim: a repository's `redact:` section can widen masking into any value
    pattern it likes, including one that eats a required field or the evidence
    marker itself. That is the repository's own input written wrong (D04 §2a),
    so it is refused with a message rather than raised as a pydantic traceback
    from inside a renderer.
    """
    masked = redactor.redact_json(claim.model_dump_json())
    try:
        return type(claim).model_validate_json(masked)
    except ValidationError as broken:
        raise ClaimRedactionError(
            f"a redaction rule rewrote enrichment claim {index} "
            f"({claim.kind}) into something the claim schema refuses — "
            f"widen the rule less, or narrow what it matches: {broken}"
        ) from broken
