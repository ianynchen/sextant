"""Defines the typed values an assembled document is made of."""

from dataclasses import dataclass

from sextant.domain.enrichment import Claim, Provenance

type Run = tuple[str, str]
"""One inline span of machine text: `("code", content)` for a backtick-quoted
identifier, path or key, `("text", content)` for everything else, or
`("shaperef", name)` for a named shape's display name where it is CITED
rather than declared — a `### Shapes` entry's own table lives once, under
its own heading, and every other place that shape is mentioned carries this
instead of a second copy (2M design §5c). The render modules' builders know
which is which — every code span they ever wrote was wrapped in backticks by
hand, and every citation is built through `_shape_ref` alone — so a `Run`
never has to be guessed at after the fact by an HTML emitter that would
otherwise have to decide what a backtick means on its own (2M design §5b).
`html.py` turns a `shaperef` run into an in-page link to the `### Shapes`
entry of the same name; every other serializer treats it as plain text,
since naming the shape is all a reader needs where linking is not
possible."""


def runs_of(markdown: str) -> tuple[Run, ...]:
    """`markdown` split into alternating text/code runs on backtick-delimited
    spans — the inverse of how every machine string of the document is built.

    **Total: round-trips for ANY input, balanced or not** (fix round 2). A
    balanced (EVEN) backtick count is the common case — every code span this
    renderer ever opened, it closed — and splits cleanly into alternating
    text/code parts. An UNBALANCED (odd) count leaves one backtick with no
    partner, which `str.split` turns into one EXTRA part (an even part
    count); merging that trailing pair back into one text part, with the
    backtick that used to separate them put back in literally, undoes
    exactly that one bad cut. Everything before it still alternates
    text/code normally, so this is a single, local repair rather than a
    second parse — `_runs_to_markdown(runs_of("a`b")) == "a`b"` now, not the
    `` a`b` `` a spurious reconstructed closing backtick used to produce.

    Kept EVEN for an empty code span (`` `` ``, two adjacent backticks): `if
    part or i % 2` — never `if part` alone, which would silently drop an
    empty *code* run (odd index) along with every genuinely empty text run
    (even index) and, for `` a``b ``, reconstruct as `ab` — two backticks lost
    outright, not merely misplaced. Dropping an EMPTY text run is always
    safe: an empty string contributes nothing to `_runs_to_markdown` whether
    kept or dropped."""
    parts = markdown.split("`")
    if len(parts) % 2 == 0:
        parts = [*parts[:-2], f"{parts[-2]}`{parts[-1]}"]
    return tuple(
        ("code" if i % 2 else "text", part) for i, part in enumerate(parts) if part or i % 2
    )


def text_run(content: str) -> tuple[Run, ...]:
    """A single run of plain text — for a value this renderer never wraps in
    backticks (a resolution enum, a media type, a peer address), so splitting
    it for embedded backticks would be answering a question that was never
    asked."""
    return (("text", content),)


def code_run(content: str) -> tuple[Run, ...]:
    """A single run of code — for a value that is ALWAYS a whole code span on
    its own (a wire identity, a bare descriptor), never text mixed with one."""
    return (("code", content),)


@dataclass(frozen=True)
class MachineHeading:
    """A `#`-to-`###` heading, as the level and its plain text — never runs,
    since every heading this renderer writes is a literal title with no code
    span in it."""

    level: int
    text: str


# The markdown marker each heading level opens with, INCLUDING its trailing
# space — a lookup table rather than repeating a single hash-mark literal by
# `level`, which would put that one bare character on its own between quotes
# in this file and trip `test_symbol_grammar_confinement.py`'s check for
# SCIP-symbol-splitting parses outside its one seam (`domain/symbols.py`).
# Markdown's heading marker is a different grammar entirely; the table
# sidesteps the false match rather than asking that check to tell the two
# apart.
HEADING_MARKERS = {1: "# ", 2: "## ", 3: "### "}


# The only levels a `MachineHeading` may carry — this dict's own keys, so
# there is exactly one place that decides the bound rather than two that
# could drift. Exported (no leading underscore) so `html._heading_html`
# checks the SAME bound instead of trusting `<h{level}>` to accept anything:
# a level outside it fails identically in both serializers rather than one
# `KeyError`-ing here and the other silently emitting a tag markdown has no
# heading for.
HEADING_LEVELS = tuple(HEADING_MARKERS)


@dataclass(frozen=True)
class MachineParagraph:
    """One line of machine prose, as runs."""

    runs: tuple[Run, ...]


@dataclass(frozen=True)
class MachineList:
    """A run of `-` bullets with no blank line between them — one list, one
    section. An item that must sit beside its OWN placement anchor (an open
    question a verdict answers) is instead its own single-item `MachineList`,
    which is what lets the section give a place beside it (`section.Built.places`)."""

    items: tuple[tuple[Run, ...], ...]


@dataclass(frozen=True)
class MachineTable:
    """A markdown table: plain-text headers (never code — a column name is
    never a value to look up) and rows of cells, each cell its own runs."""

    headers: tuple[str, ...]
    rows: tuple[tuple[tuple[Run, ...], ...], ...]


@dataclass(frozen=True)
class DetailEntry:
    """One line of a `MachineDetail` — a title, and EITHER an inline body OR
    a nested table, never both (the shape `descriptor_entry`/`via_entry`
    already builds one of). `table is None and body is None` is the bare
    title of the block's own header line (`- `{identity}``), which has
    neither."""

    title: tuple[Run, ...]
    body: tuple[Run, ...] | None
    table: MachineTable | None

    def __post_init__(self) -> None:
        # Enforced, not merely documented above: a builder that ever passed
        # both would hand both serializers a shape neither actually renders
        # (markdown's `if entry.table is not None` branch would silently
        # swallow a body it also carried) — a hard error here, the same
        # stance `ClaimRedactionError`/the html emitter's "no rendering
        # rule" refusals already take, beats a table quietly winning.
        if self.body is not None and self.table is not None:
            raise ValueError(
                f"a DetailEntry carries EITHER a body OR a table, never both: {self!r}"
            )


@dataclass(frozen=True)
class MachineDetail:
    """One endpoint's nested detail block — the two-level list markdown
    already wrote (`- `{identity}`` then indented `Via:`/`Request:`/
    `Response:` lines), typed rather than carried as opaque text (2M design
    §5b, adversarial review C2). `entries[0]` is always the block's own
    header (a bare title, no body or table); every entry after it is one
    nested line, indented one level in markdown and rendered as its own
    `<dt>`/`<dd>` pair in HTML.

    A `MachineTable` entry serializes as a real nested `<table>` rather than
    the indented markdown block scanned back apart — the whole point of
    typing this instead of leaving it as `MachineSection` lines.

    `anchor` names the HTML `id` this block's header is addressed by — set
    only for a `### Shapes` entry, which a `shaperef` run elsewhere in the
    document links to (`shape_anchor_id`, 2M design §5c); `None` for every
    ordinary endpoint block, which nothing points at. Markdown ignores it —
    an in-page id is an HTML-only concept — so this is the one field the two
    serializers do not both read from every block."""

    entries: tuple[DetailEntry, ...]
    anchor: str | None = None


@dataclass(frozen=True)
class MachineSection:
    """A run of machine-derived PROSE, as markdown lines — verbatim, in
    order. The escape hatch left behind by the 2M §5b typed-section refactor:
    `assemble_module_document` no longer builds one (every region it used to
    emit as opaque lines is now one of the typed kinds above), but the type —
    and `markdown_document`/`html_document`'s support for it — stays, for
    machine text a future region has no typed shape for yet rather than one
    this renderer would otherwise have to invent a shape for on the spot.

    The one exception is a diagram, which is `MachineDiagram` below: a fence
    buried in these lines would be a fence the HTML emitter could only find by
    scanning markdown.
    """

    lines: tuple[str, ...]


@dataclass(frozen=True)
class MachineDiagram:
    """A machine-derived mermaid diagram, as its SOURCE rather than as a fenced
    block inside `MachineSection.lines`.

    This renderer builds the fence itself, so it already knows where the
    diagram starts and ends; handing a serializer the source is free, and
    handing it three opaque lines instead would force the HTML emitter to scan
    markdown for ```` ```mermaid ```` to find the thing it has to wrap in a
    pan-zoom container. With this, EVERY diagram in the assembled document —
    this one and an overlay's `DiagramClaim` — reaches a serializer as data.

    The markdown emitter re-fences it byte for byte, which is what the golden
    document pins.

    `elides` is what this diagram leaves out, in the machine's own words, or
    `None` for one that leaves nothing out. It is `DiagramClaim.elides`' rule
    applied to the machine half — *"a simplified diagram that does not say it
    is simplified is a diagram that lies about the system's size"* — and it
    reaches both serializers exactly as the claim's does: markdown writes an
    `Elides:` line under the fence, HTML passes it to `_diagram_html`'s
    caption. `None` renders nothing at all, which is why `## Structure`'s
    class diagram is byte-identical to what it was before this field existed:
    that diagram draws every contract type there is.
    """

    mermaid: str
    elides: str | None = None


@dataclass(frozen=True)
class EnrichmentSection:
    """The overlay claims placed at one position, with the provenance of the
    run that produced them. Typed rather than pre-rendered: this is the half
    the HTML emitter styles differently — a badge, a pan-zoomable diagram
    container — so it must reach a serializer as claims, not as prose it would
    have to take apart again.

    The claims are already REDACTED (`assemble_module_document`), so every
    serializer inherits that without having to remember to ask.
    """

    provenance: Provenance
    claims: tuple[Claim, ...]


@dataclass(frozen=True)
class StaleNoticeSection:
    """The count of claims excluded because their referents no longer exist
    (2K design §6). Visible, never silent: a claim quietly dropped is a
    document that looks complete and is not (NFR-7). The overlay file keeps
    the claim — only this render leaves it out.
    """

    provenance: Provenance
    count: int


type Block = (
    MachineHeading
    | MachineParagraph
    | MachineList
    | MachineTable
    | MachineDetail
    | MachineSection
    | MachineDiagram
    | EnrichmentSection
    | StaleNoticeSection
)
type AssembledDocument = tuple[Block, ...]


# Never a bare blank cell, the `_MEDIA_NONE_RECORDED` precedent: an empty cell
# reads as a formatting slip, while an em dash reads as "nothing recorded",
# which is what a NULL in either table means.
NONE_RECORDED = "—"
