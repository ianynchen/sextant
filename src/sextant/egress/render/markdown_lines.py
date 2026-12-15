"""Writes an assembled document as markdown."""

from collections.abc import Sequence

from sextant.domain.enrichment import (
    UNANSWERED,
    Claim,
    ComponentClaim,
    ConfigQuestionRef,
    DiagramClaim,
    Provenance,
    SectionClaim,
    VerdictClaim,
)
from sextant.egress.render.document_model import (
    HEADING_MARKERS,
    AssembledDocument,
    EnrichmentSection,
    MachineDetail,
    MachineDiagram,
    MachineHeading,
    MachineList,
    MachineParagraph,
    MachineSection,
    MachineTable,
    Run,
    Section,
    StaleNoticeSection,
)


def _runs_to_markdown(runs: Sequence[Run]) -> str:
    """The exact inverse of `runs_of` over the two kinds `runs_of` can ever
    produce: a code run is rewrapped in backticks, a text run passes through
    unchanged, and the two concatenate back into the original markdown. A
    `shaperef` run — never one `runs_of` itself produces, only `_shape_ref` —
    renders as its bare name: markdown has no in-page link to give it, so
    NAMING the shape is the whole of what this serializer owes a reader
    (2M design §5c; `html.py`'s own emitter is what turns the same run into
    a link)."""
    return "".join(f"`{content}`" if kind == "code" else content for kind, content in runs)


def markdown_document(sections: AssembledDocument) -> str:
    """`architecture.md` from an assembled document.

    Machine lines are emitted verbatim, in order, and a `MachineDiagram` is
    re-fenced into exactly the three-plus-n lines it was lifted from — so with
    no overlay the bytes are the ones this renderer produced before any of 2K
    existed, which is what the golden document pins.

    **Exactly one blank line between ANY two adjacent sections whose own
    lines do not already touch one** (fix round 1, HIGH — generalized past
    2K's own enrichment-only rule below, which is now this rule's special
    case rather than a second one living beside it). Required, not cosmetic,
    for two different reasons that both land on the same fix: an enrichment
    blockquote followed immediately by a list item swallows that item as a
    lazy continuation, so a claim would eat the next open question; and a
    plain paragraph landing immediately under a pipe table with no blank
    line between them is read by GFM as one more row of the table itself —
    four empty cells a reader never wrote (the media legend under the
    inbound endpoint table is exactly this, since a `MachineTable` and the
    `MachineParagraph` after it were the first two adjacent sections in this
    document that both actually need a separator neither already supplies).
    Where the neighbouring lines already begin or end with a blank of their
    own — a heading's own leading blank, `### Shapes` right before its first
    entry — none is added, so this never doubles what a section already
    provides for itself.

    **One deliberate exception: two adjacent `MachineList` sections stay
    tight, no blank forced between them.** `## Open questions` builds ONE
    single-item `MachineList` per question (`Anchors`'s own docstring: a
    `beside-open-question` claim has to land right after THIS question and
    no other, which is only possible if each question owns its own section
    index) — several of those, with no claim landing between any two of
    them, are meant to read as ONE continuous bulleted list, the same way
    `## Coverage`'s bullets do from inside a single `MachineList`. The
    general rule would otherwise read consecutive questions as two
    paragraphs' worth of unrelated bullets rather than one list.
    """
    lines: list[str] = []
    for index, section in enumerate(sections):
        if isinstance(section, EnrichmentSection | StaleNoticeSection):
            if lines and lines[-1] != "":
                lines.append("")
            lines += _enrichment_lines(section)
        else:
            lines += _machine_lines(section, is_first=index == 0) or ()
        following = sections[index + 1] if index + 1 < len(sections) else None
        following_lines = () if following is None else _opening_lines(following)
        both_lists = isinstance(section, MachineList) and isinstance(following, MachineList)
        if (
            not both_lists
            and lines
            and lines[-1] != ""
            and following_lines
            and following_lines[0] != ""
        ):
            lines.append("")
    return "\n".join(lines) + "\n"


def _opening_lines(section: Section) -> Sequence[str]:
    """The lines `section` would render as, machine or enrichment alike —
    used ONLY to peek at whether the NEXT section already opens on a blank
    line of its own, from `markdown_document`'s blank-line rule above. Each
    section still renders through its own branch when its own turn comes;
    this never decides what gets written, only whether a separator is still
    needed before it."""
    if isinstance(section, EnrichmentSection | StaleNoticeSection):
        return _enrichment_lines(section)
    return _machine_lines(section) or ()


def _machine_lines(section: Section, is_first: bool = False) -> tuple[str, ...] | None:
    """The markdown lines of a MACHINE section — or `None` for a section that
    is not machine text at all. One place decides what "machine" means, so
    the emitter's blank-line rule and its per-kind rendering rule cannot
    disagree about a diagram — or, now, about a heading, a list, a table or a
    detail block.

    `is_first` matters only for `MachineHeading`: every heading is preceded
    by a blank line EXCEPT the module title, which opens the document."""
    if isinstance(section, MachineHeading):
        lines = () if is_first else ("",)
        return (*lines, f"{HEADING_MARKERS[section.level]}{section.text}", "")
    if isinstance(section, MachineParagraph):
        return (_runs_to_markdown(section.runs),)
    if isinstance(section, MachineList):
        return tuple(f"- {_runs_to_markdown(item)}" for item in section.items)
    if isinstance(section, MachineTable):
        return _table_lines(section)
    if isinstance(section, MachineDetail):
        return _detail_lines(section)
    if isinstance(section, MachineSection):
        return section.lines
    if isinstance(section, MachineDiagram):
        fence = ("```mermaid", *section.mermaid.split("\n"), "```")
        if section.elides is None:
            return fence
        # The blank line is `_claim_lines`' own shape for a `DiagramClaim`,
        # kept identical here: a line landing directly under a closing fence
        # reads as part of the code block in some renderers, and a machine
        # diagram's elision must be as visible as a model's.
        return (*fence, "", f"Elides: {section.elides}")
    return None


def _table_lines(table: MachineTable, indent: str = "") -> tuple[str, ...]:
    """One `MachineTable` as markdown pipe-table lines, `indent` spaces before
    every `|` — `""` for a top-level endpoint table, four spaces for a shape
    table nested inside a `MachineDetail` entry, matching the indent the
    line-based renderer this replaces always used for a nested one."""
    header = f"{indent}| " + " | ".join(table.headers) + " |"
    separator = f"{indent}|" + "|".join("---" for _ in table.headers) + "|"
    rows = tuple(
        f"{indent}| " + " | ".join(_runs_to_markdown(cell) for cell in row) + " |"
        for row in table.rows
    )
    return (header, separator, *rows)


def _detail_lines(detail: MachineDetail) -> tuple[str, ...]:
    """One `MachineDetail` as the two-level markdown list it always was: the
    header entry (`entries[0]`) as the unindented bullet, then every entry
    after it nested one level, either as an inline `label: body` or as a
    `label:` followed by its table indented four spaces.

    No leading blank line of its own (fix round 1, HIGH): `markdown_document`
    now guarantees exactly one between this block and whatever precedes it —
    an endpoint table, the media legend, another detail block, a heading —
    so a leading blank hardcoded here on top of that would double up
    whenever the block right before this one ALSO ends on non-blank content
    that the shared rule would already have separated (this is what fixed
    the double blank line between `### Shapes` and its first entry)."""
    lines: list[str] = []
    for index, entry in enumerate(detail.entries):
        prefix = "-" if index == 0 else "  -"
        title = _runs_to_markdown(entry.title)
        if entry.table is not None:
            lines.append(f"{prefix} {title}:")
            lines.append("")
            lines += _table_lines(entry.table, indent="    ")
        elif entry.body is not None:
            lines.append(f"{prefix} {title}: {_runs_to_markdown(entry.body)}")
        else:
            lines.append(f"{prefix} {title}")
    return tuple(lines)


def _provenance_line(provenance: Provenance) -> str:
    """The header every enrichment block sits under: what the block is, the
    evidence marker it carries, and the run that produced it (2K design §6,
    "clearly marked")."""
    return f"**Enrichment — evidence: llm** (model {provenance.model}, agent {provenance.agent})"


def _enrichment_lines(section: EnrichmentSection | StaleNoticeSection) -> list[str]:
    """One enrichment block as markdown: a horizontal rule, the provenance
    header, each claim blank-line separated, and a closing rule.

    The rules are the markdown answer to the HTML serializer's bordered,
    badged box: they bound the block on BOTH sides, so a reader always sees
    where the model's text ends and the machine document resumes. The old
    form marked only the first line (as a blockquote), which left the claims
    visually indistinguishable from machine prose — and a blockquote is also
    why this is rules rather than `> `-prefixing the whole block: a mermaid
    fence inside a blockquote does not render on GitHub, and a diagram claim
    must render in BOTH outputs or the two disagree."""
    if isinstance(section, StaleNoticeSection):
        return [
            "---",
            "",
            f"{_provenance_line(section.provenance)} — {_stale_sentence(section.count)}",
            "",
            "---",
        ]
    lines = ["---", "", _provenance_line(section.provenance)]
    for claim in section.claims:
        lines += ["", *_claim_lines(claim)]
    lines += ["", "---"]
    return lines


def _stale_sentence(count: int) -> str:
    """The visible count of what is not shown (2K design §6). Never a silent
    omission, and never a claim rendered from referents that no longer
    exist."""
    return f"{count} enrichment claim{'' if count == 1 else 's'} stale, not shown."


def _claim_lines(claim: Claim) -> list[str]:
    """One claim as markdown. Each kind renders as what it is — a component
    with its members, prose with its citations, a mermaid fence with its
    elision statement, an assessment with its grounding — and every one of
    them reads as an addition beside the machine text, never as part of it."""
    if isinstance(claim, ComponentClaim):
        return [
            f"**Component: {claim.name}**",
            "",
            claim.purpose,
            "",
            f"Members: {_ticked(claim.members)}",
        ]
    if isinstance(claim, SectionClaim):
        return [
            f"**{claim.title}**",
            "",
            *claim.body.split("\n"),
            "",
            f"Cites: {_ticked(claim.cites)}",
        ]
    if isinstance(claim, DiagramClaim):
        return [
            "```mermaid",
            *claim.mermaid.rstrip("\n").split("\n"),
            "```",
            "",
            f"Elides: {claim.elides}",
        ]
    return _verdict_lines(claim)


def _verdict_lines(claim: VerdictClaim) -> list[str]:
    """The verification seat's label (2K design §7, widened by 2N design §2).
    The question's own identity is repeated on the line because a verdict
    does not always land directly under its question — one anchored
    `end-of-document`, or one whose row the section did not render, would
    otherwise name nothing. A config-shaped question prints its own columns
    (`key`, `source`, `environment`) the same way; `kind` is common to both
    shapes and always printed in the parenthetical that follows."""
    question = claim.question
    if isinstance(question, ConfigQuestionRef):
        identity = " ".join(
            part for part in (question.key, question.source, question.environment) if part
        )
    else:
        identity = " ".join(
            part for part in (question.protocol, question.method, question.path) if part
        )
    label = f"**LLM assessment** for `{identity}` ({question.kind}): {claim.assessment}"
    if claim.assessment == UNANSWERED:
        return [f"{label} — searched: {claim.searched}"]
    return [f"{label} — because {claim.because}"]


def _ticked(values: Sequence[str]) -> str:
    """A claim's list of identifiers or paths, comma-joined and typeset as
    code — they are names to look up, not prose."""
    return ", ".join(f"`{value}`" for value in values)
