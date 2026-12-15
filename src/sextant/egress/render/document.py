"""The module architecture document (M07). Adds no information: every row
comes from `report`, and every omission — the call graph, a Maven POM the
detector could not read correctly, a payload type nothing could expand, or a
catalog skipped by capability gating — is named rather than silently absent
(NFR-7).

**Two serializers, one assembly (2K design §6/§6b).**
`assemble_module_document` produces the `AssembledDocument` — a list of typed
sections — and `markdown_document` writes it out as `architecture.md`. The
HTML emitter consumes the SAME list. Nothing downstream parses the finished
markdown to find out where a claim went: placement is decided once, here, and
a second serializer that had to re-derive it would eventually disagree.

**Add-only.** An overlay's claims are INTERLEAVED at their anchors; machine
text is never rewritten, reordered or replaced. The machine half of the
document is emitted verbatim in the order it was built, and the only bytes an
overlay can add outside its own block are the blank lines that keep a
blockquote from swallowing the line after it. With no overlay the output is
byte-identical to what this renderer produced before any of this existed.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import ValidationError

from sextant.application.ports.detector import ModuleModel

# The walk's own answer, carried in as data (2Q `G4`/`I3`). `egress` reads a
# report and renders it; the composition root calls `traces_of` and hands the
# result here, exactly as it already hands `shape_fields` and `open_questions`
# — this module never reaches for a workspace, which is the import-linter
# contract "Egress is read-only" in one line.
from sextant.application.query.trace import Trace
from sextant.application.resolve.pipeline import ResolveReport
from sextant.domain.closed_sets import Anchor
from sextant.domain.enrichment import (
    UNANSWERED,
    Claim,
    ComponentClaim,
    ConfigQuestionRef,
    DiagramClaim,
    EnrichmentOverlay,
    Provenance,
    SectionClaim,
    VerdictClaim,
    open_question_identity,
)
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.condition_words import (
    _bean_conditions,
    _condition_entries,
    _existence_entries,
    _shared_root_condition,
)
from sextant.egress.render.contract_shapes import (
    _cited_named_shapes,
    _contract_nodes,
    _descriptor_entry,
    _disambiguated_shape_names,
    _fields_by_shape,
    _shape_anchor_id,
    _shape_fields_table,
    _streaming_entry,
)
from sextant.egress.render.coverage_items import (
    _config_coverage_items,
    _type_header_items,
    _understanding_items,
    _unresolved_derivation_items,
)
from sextant.egress.render.detail_items import (
    _MEDIA_LEGEND,
    _candidate_line,
    _detail_header,
    _fails_with_entry,
    _format,
    _library_gap_item,
    _media,
    _throws_by_root,
    _via_entry,
)
from sextant.egress.render.diagrams import class_diagram
from sextant.egress.render.document_gaps import _GAPS
from sextant.egress.render.document_model import (
    _HEADING_MARKERS,
    AssembledDocument,
    DetailEntry,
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
    _code,
    _runs,
    _text,
)
from sextant.egress.render.error_sections import _error_handler_sections
from sextant.egress.render.metadata import KNOWN_GAPS, known_gaps_of
from sextant.egress.render.schedule_sections import _scheduled_work_sections
from sextant.egress.render.trace_candidates import _candidate_sites
from sextant.egress.render.trace_tables import _trace_sections
from sextant.egress.render.wire_cells import (
    _handler_cell,
    _handler_fallback,
    _handler_identity,
    _peer_cell,
    _question_identity,
    _wire_identity,
)

# Redaction is DEFAULT-ON at this exit (2K design §1): a caller that names no
# redactor still gets the built-in set, so the failure mode of forgetting to
# wire one is a masked document, never a leaked one. The composition root
# passes the module's own redactor, widened by its `.sextant.yml`.
_DEFAULT_REDACTOR = Redactor.from_rules()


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


def _runs_to_markdown(runs: Sequence[Run]) -> str:
    """The exact inverse of `_runs` over the two kinds `_runs` can ever
    produce: a code run is rewrapped in backticks, a text run passes through
    unchanged, and the two concatenate back into the original markdown. A
    `shaperef` run — never one `_runs` itself produces, only `_shape_ref` —
    renders as its bare name: markdown has no in-page link to give it, so
    NAMING the shape is the whole of what this serializer owes a reader
    (2M design §5c; `html.py`'s own emitter is what turns the same run into
    a link)."""
    return "".join(f"`{content}`" if kind == "code" else content for kind, content in runs)


def render_module_document(
    module: ModuleModel,
    report: ResolveReport,
    commit: str,
    uncovered: tuple[str, ...] = (),
    shape_fields: Sequence[dict[str, object]] = (),
    type_hierarchy: Sequence[dict[str, object]] = (),
    resolved_config: Sequence[dict[str, object]] = (),
    open_questions: Sequence[dict[str, object]] = (),
    library_symbols: Sequence[dict[str, object]] = (),
    libraries_not_scanned: tuple[str, ...] = (),
    redactor: Redactor = _DEFAULT_REDACTOR,
    overlay: EnrichmentOverlay | None = None,
    stale: frozenset[int] = frozenset(),
    traces: Sequence[Trace] = (),
    reachable_throws: Sequence[dict[str, object]] = (),
) -> str:
    """`architecture.md` — the markdown serialization of the assembled
    document. Kept as its own entry point because it is what every caller of
    this renderer has always asked for; the assembly it composes is
    `assemble_module_document`, and the HTML emitter serializes that same
    list rather than re-reading these bytes."""
    return markdown_document(
        assemble_module_document(
            module,
            report,
            commit,
            uncovered,
            shape_fields=shape_fields,
            type_hierarchy=type_hierarchy,
            resolved_config=resolved_config,
            open_questions=open_questions,
            library_symbols=library_symbols,
            libraries_not_scanned=libraries_not_scanned,
            redactor=redactor,
            overlay=overlay,
            stale=stale,
            traces=traces,
            reachable_throws=reachable_throws,
        )
    )


def assemble_module_document(
    module: ModuleModel,
    report: ResolveReport,
    commit: str,
    uncovered: tuple[str, ...] = (),
    shape_fields: Sequence[dict[str, object]] = (),
    type_hierarchy: Sequence[dict[str, object]] = (),
    resolved_config: Sequence[dict[str, object]] = (),
    open_questions: Sequence[dict[str, object]] = (),
    library_symbols: Sequence[dict[str, object]] = (),
    # Carried in rather than read off `module`, unlike `libraries_not_resolved`:
    # resolution is a property of the module the detector described, while a
    # scan failing is something that happened during one analysis of it.
    libraries_not_scanned: tuple[str, ...] = (),
    # The render EXIT's redactor (2K design §1). Defaulted rather than
    # required so redaction is on for every caller, including one written
    # before this existed — see `_DEFAULT_REDACTOR`.
    redactor: Redactor = _DEFAULT_REDACTOR,
    # The overlay, already schema-validated, or `None` for the ordinary module
    # with no enrichment at all — which assembles to one machine section and
    # therefore to exactly the document this renderer produced before 2K.
    overlay: EnrichmentOverlay | None = None,
    # The positions in `overlay.claims` whose referents no longer exist
    # (`application/enrich/stale_claims`). Excluded from the document and
    # counted in a visible notice; the overlay file keeps them. Indices rather
    # than claims because the overlay is a list written wholesale, and a
    # position is what locates one in the file a reader would go and look at.
    stale: frozenset[int] = frozenset(),
    # One walk per row of `roots`, already performed by
    # `application/query/trace.py` and handed in by the composition root.
    # Carried like every other table this renderer shows and NOT re-derived
    # here: `egress` reads and renders, and a renderer reaching for a
    # workspace to walk a graph is derivation hiding in presentation — the
    # thing the "Egress is read-only" import contract exists to forbid. Empty
    # for a module that exposes nothing and schedules nothing, which renders
    # `None found.` the way the two non-wire sections above it do.
    traces: Sequence[Trace] = (),
    # `G-74`'s own join, carried in the same way: `storage/duckdb/derived_queries.py`'s
    # `reachable_throws` query joins `reachability` to `call_sites` at the composition
    # root, and this renders the answer rather than re-deriving it — one row per (root,
    # caller, ordinal), `target` the thrown type or NULL for an unread rethrow (`G-52`).
    reachable_throws: Sequence[dict[str, object]] = (),
) -> AssembledDocument:
    """Adds no information. Every row comes from the graph, and every omission
    is stated (M07). Rendering the same report twice is byte-identical
    (NFR-1): nothing here reads a clock, and endpoint and shape order is
    whatever the graph query already fixed.

    The two columns that can carry an address — `path`, through
    `_wire_identity`, and `peer` — pass `redactor` on their way into a line.
    One thing here renders a configuration VALUE: a property condition's
    evidence quotes the value each environment's configuration sets (spec
    2026-10-23-deployment-set-conditions §3b), stated on a bean's conditions
    line and a trace's candidate lines — so both read their evidence through
    `_masked_evidence`, which masks each quoted value by its key under this
    redactor (`redact_condition_evidence`). Otherwise the module document names
    the expression a row carries and the KEYS pass 2 could not resolve, never
    the values behind them, so the resolved-config exposure this redactor
    closes is the export exit's (`storage/duckdb/bundle_export.py`)."""
    fields_by_shape = _fields_by_shape(shape_fields)
    origin_by_symbol = {str(row["symbol"]): str(row["origin"]) for row in library_symbols}
    throws_by_root = _throws_by_root(reachable_throws)
    # Wire identities already carrying a library attribution, so the outbound
    # section does not repeat one the inbound section stated (a `both` row is
    # listed in both).
    attributed: set[str] = set()

    # Typed sections, built at the sites that already know the structure (2M
    # design §5b) — the flat line list this used to be is gone, and with it
    # the need to lift a diagram back out of one: `MachineDiagram` is
    # appended directly where the fence used to be spliced in.
    sections: list[Section] = [
        MachineHeading(1, module.module_id),
        MachineParagraph(_runs(f"Generated from commit `{commit}`.")),
        MachineHeading(2, "Coverage"),
    ]
    coverage_items = [
        _runs(f"Documents analysed: {report.coverage.get('documents', 0)}"),
        _runs(f"Partial documents: {report.coverage.get('partial_documents', 0)}"),
        _runs(f"Facts loaded: {report.facts_loaded}"),
    ]
    coverage_items += _type_header_items(report.coverage, module)
    coverage_items += _understanding_items(report.coverage)
    coverage_items += _config_coverage_items(resolved_config, redactor, report.config_existence)
    coverage_items += _unresolved_derivation_items(report.endpoints)
    # Per-environment peer AUTHORITIES — one substituted address per
    # environment for a resolved outbound row — are the system-scope
    # document's material (M06 stitcher, M07 system scope): this module
    # document names the expression a row carries (`path`/`peer`), never the
    # per-environment values `resolved_peers` joins them against.
    coverage_items.append(
        _runs(
            "Per-environment peer resolution is the system architecture "
            "document's material, not repeated per module here."
        )
    )
    sections.append(MachineList(tuple(coverage_items)))
    # `beside-open-question`'s config placement (2N design §2): a config
    # verdict answers one of the "Configuration key unresolved" lines just
    # written above, so it lands right after the Coverage listing that
    # carries them — the whole listing, not a per-row index, since the brief
    # prints those rows as one listing rather than one section apiece the way
    # `## Open questions` does.
    config_end = len(sections)

    sections.append(MachineHeading(2, "Structure"))
    if report.shapes:
        nodes, edges = _contract_nodes(report.shapes, shape_fields, type_hierarchy)
        mermaid = class_diagram(nodes, edges).rstrip("\n")
        sections.append(MachineDiagram(mermaid))
    else:
        sections.append(MachineParagraph(_runs("None derived.")))
    # `after-component-overview` (2K design §6). `## Structure` IS this
    # document's component overview: the contract class diagram is the only
    # place it draws the module's own types as a whole. An anchor is a
    # position, so it is recorded here — where the section ends — rather than
    # searched for afterwards in text that would then have to be parsed.
    structure_end = len(sections)

    # Read once, by every section below that states where a derived row exists.
    beans = _bean_conditions(report, redactor)
    # Where each registered row exists, by the row (OI-368), read once.
    existence: dict[object, list[Mapping[str, object]]] = {}
    for row in report.endpoint_existence:
        existence.setdefault(row["row_id"], []).append(row)
    sections.append(MachineHeading(2, "Inbound endpoints"))
    inbound = [e for e in report.endpoints if str(e["direction"]) in ("inbound", "both")]
    if inbound:
        # Two passes (fix round 1, MEDIUM 2): a citation needs the shape's
        # FINAL display name, and two different shapes sharing one simple
        # name can only be told apart once every shape this section will
        # cite is already known — a citation built inline, endpoint by
        # endpoint, could not yet know a same-named collision two endpoints
        # later was coming. `_cited_named_shapes` is pass one, over ALL of
        # `inbound`; `shape_names` is the disambiguated registry both the
        # per-endpoint citations and `### Shapes` itself read from pass two.
        cited_shapes = _cited_named_shapes(inbound, fields_by_shape)
        shape_names = _disambiguated_shape_names(cited_shapes)

        headers = ("Endpoint", "Handler", "Media", "Format", "Resolution")
        rows = []
        for endpoint in inbound:
            media = f"{_media(endpoint.get('consumes'))} → {_media(endpoint.get('produces'))}"
            rows.append(
                (
                    _code(_wire_identity(endpoint, redactor)),
                    _handler_cell(endpoint),
                    _text(media),
                    _text(_format(endpoint)),
                    _text(str(endpoint["resolution"])),
                )
            )
        sections.append(MachineTable(headers, tuple(rows)))
        sections.append(MachineParagraph(_runs(_MEDIA_LEGEND)))
        # Every inbound endpoint now gets a detail block, not only the ones
        # with a `Via`/`Request`/`Response` line to hang under it (2M design
        # §5c, adversarial review C3): the full symbol the Handler column no
        # longer spells out lives here instead, and with one block per row in
        # table order, correlating a block back to its row needs no shared
        # identity between them.
        # One block comes before them where rows share a condition (ruled 2026-11-25, Q3).
        shared, besides = _shared_root_condition(inbound, existence)
        if shared is not None:
            said = (
                f"{len(besides)} endpoints have one condition in common: each endpoint below, "
                "with the conditions of its own block, unless its block says the common "
                "condition does not apply"
            )
            first = existence[next(iter(besides))]
            route = min(int(str(row["route"])) for row in first)
            common = [
                row
                for row in first
                if str(row["expression"]) == shared and int(str(row["route"])) == route
            ]
            sections.append(
                MachineDetail(
                    (
                        DetailEntry(_text(said), None, None),
                        *_existence_entries(common, redactor),
                    )
                )
            )
        for endpoint in inbound:
            request = _descriptor_entry(
                "Request", endpoint.get("request_shape"), fields_by_shape, shape_names
            )
            response = _descriptor_entry(
                "Response", endpoint.get("response_shape"), fields_by_shape, shape_names
            )
            streaming = _streaming_entry(endpoint.get("response_shape"))
            via = _via_entry(endpoint, origin_by_symbol)
            fails_with = _fails_with_entry(endpoint, throws_by_root)
            conditions = _condition_entries(
                endpoint.get("handler"), beans, endpoint.get("served_by")
            )
            row_id = endpoint.get("row_id")
            if row_id in besides:
                conditions += _existence_entries(besides[row_id], redactor, existence[row_id])
            elif shared is not None:
                # The row's own block says all of its conditions, the shared one where it
                # has it on some of the ways it is registered.
                own = existence.get(row_id, [])
                said = "does not apply; its own conditions follow" if own else "does not apply"
                conditions.append(DetailEntry(_text("Common condition"), _runs(said), None))
                conditions += _existence_entries(own, redactor)
            else:
                conditions += _existence_entries(existence.get(row_id, []), redactor)
            entries = [
                entry
                for entry in (via, request, response, streaming, fails_with, *conditions)
                if entry is not None
            ]
            identity = _wire_identity(endpoint, redactor)
            header = _detail_header(identity, _handler_identity(endpoint))
            sections.append(MachineDetail((header, *entries)))
            if via is not None:
                attributed.add(identity)
        if cited_shapes:
            sections.append(MachineHeading(3, "Shapes"))
            for shape_id, shape_rows in cited_shapes.items():
                name = shape_names[shape_id]
                shape_header = DetailEntry(_code(name), None, None)
                fields_entry = DetailEntry(_text("Fields"), None, _shape_fields_table(shape_rows))
                sections.append(
                    MachineDetail((shape_header, fields_entry), anchor=_shape_anchor_id(name))
                )
    else:
        sections.append(MachineParagraph(_runs("None found.")))

    # An empty section is now a real statement rather than a stand-in for
    # "not implemented" — outbound derivation exists (NFR-7).
    sections.append(MachineHeading(2, "Outbound endpoints"))
    outbound = [e for e in report.endpoints if str(e["direction"]) in ("outbound", "both")]
    if outbound:
        headers = ("Endpoint", "Peer", "Caller", "Format", "Resolution")
        rows = []
        for endpoint in outbound:
            # `_handler_fallback`'s discriminator, applied to the column that did not
            # have it: a NULL on a RESOLVED row is evidence with no symbol to give, not
            # a symbol the analysis failed to read. A route declared in CONFIGURATION
            # names no code at all — nothing was lost, there was never a symbol — and
            # this column printed `str(None)` for it: the literal word `None` in a
            # published document
            # (`OI-140`). The inbound Handler column has drawn this distinction since 2H;
            # the outbound Caller column simply never used it.
            caller_value = endpoint.get("caller")
            caller_cell = (
                _code(bare_descriptor(str(caller_value)))
                if caller_value is not None
                else _text(_handler_fallback(endpoint))
            )
            rows.append(
                (
                    _code(_wire_identity(endpoint, redactor)),
                    _text(_peer_cell(endpoint, redactor)),
                    caller_cell,
                    _text(_format(endpoint)),
                    _text(str(endpoint["resolution"])),
                )
            )
        sections.append(MachineTable(headers, tuple(rows)))
        # The outbound half has no request/response detail to hang under, so
        # this is its whole detail block — written only where there is
        # something to say, which is the same rule the inbound one keeps.
        #
        # Once per identity, never once per section: a `both` row is listed in
        # BOTH tables (it is one wire this module exposes and calls), so an
        # attribution already stated above must not be stated again here. The
        # same attribution twice reads as two findings.
        for endpoint in outbound:
            identity = _wire_identity(endpoint, redactor)
            via = None if identity in attributed else _via_entry(endpoint, origin_by_symbol)
            conditions = _condition_entries(
                endpoint.get("caller"), beans, endpoint.get("served_by")
            )
            if via is not None or conditions:
                # One convention with inbound (fix round 1, MEDIUM 1): the
                # identity, then the caller's own full symbol — the same
                # unshortened form the Caller column already carries (2M
                # §5c never touches that column, only the inbound Handler
                # one), not a second spelling invented for this line alone.
                caller_symbol = _code(bare_descriptor(str(endpoint["caller"])))
                header = _detail_header(identity, caller_symbol)
                entries = [entry for entry in (via, *conditions) if entry is not None]
                sections.append(MachineDetail((header, *entries)))
                if via is not None:
                    attributed.add(identity)
    else:
        sections.append(MachineParagraph(_runs("None found.")))
    # `after-endpoint-table`: after BOTH tables and their detail blocks. The
    # document's endpoint listing is one thing to a reader — a claim about "the
    # endpoints" that landed between the inbound and outbound halves would read
    # as a claim about the inbound ones alone.
    endpoints_end = len(sections)

    # The two NON-WIRE sections (2O design §4), below the endpoint tables and
    # above the ledger: they are module SURFACE, like the tables, and not a
    # hand-off inbox like the questions.
    #
    # **Both render unconditionally, "None found." included**, which is the
    # endpoint tables' rule rather than the `Open questions` one below. The
    # difference is what an absent section would mean. An empty inbox is not a
    # finding; "this service runs no background work" and "this service
    # declares no error contract" both ARE — and a section that simply
    # disappears leaves a reader unable to tell that answer from a Sextant that
    # never looked, which is the silent under-report FR-17 exists to prevent.
    # The cost is two short sections in every document, which is the cheap
    # side of that trade.
    sections.append(MachineHeading(2, "Scheduled work"))
    sections.extend(
        _scheduled_work_sections(report.scheduled_work, report.resolved_schedules, beans, redactor)
    )
    sections.append(MachineHeading(2, "Error handling"))
    sections.extend(_error_handler_sections(report.error_handlers, beans))

    # BELOW both non-wire sections, and for the reason they sit where they do:
    # a trace starts from a ROOT, and a root is an inbound endpoint OR a
    # scheduled job (2Q `I1`/`I3`). Placing this under `## Inbound endpoints`
    # would say the scheduled traces are endpoint traces; placing it under
    # `## Scheduled work` would say the reverse. It goes after both, where it
    # is a claim about everything above it.
    #
    # Unconditional, `None found.` included — the `Scheduled work`/`Error
    # handling` rule rather than the `Open questions` one. "Nothing in this
    # module starts any work" is a finding; a section that disappears leaves a
    # reader unable to tell it from a Sextant that never walked (FR-17).
    sections.append(MachineHeading(2, "Traces"))
    sections.extend(_trace_sections(traces, redactor, _candidate_sites(report, redactor)))

    # Rendered only when the ledger holds rows (2G design §8): a run with
    # nothing to ask leaves the section absent, the `## Catalogs skipped`
    # precedent below rather than the NFR-7 "looked and found nothing" one —
    # this is a hand-off inbox for 2K, and an empty inbox is not a finding.
    beside_question: list[tuple[tuple[str | None, ...], int]] = []
    if open_questions:
        sections.append(MachineHeading(2, "Open questions"))
        for row in open_questions:
            question = str(row["question"])
            candidates = redactor.redact_candidates(json.loads(str(row["candidates"])))
            rendered = "; ".join(_candidate_line(question, c) for c in candidates)
            item = _runs(f"`{_question_identity(row, redactor)}` — {question}: {rendered}")
            # One question, one single-item `MachineList`: a `beside-open-
            # question` verdict has to land right after THIS question and no
            # other, so the question needs its own section index to anchor
            # on — a shared list covering every question would only ever let
            # a claim land after the last one.
            sections.append(MachineList((item,)))
            # `beside-open-question`, per question: a verdict renders under the
            # very line it answers. Keyed on the row's own values, NOT on the
            # rendered line — matching on presentation would make placement
            # depend on how a line happens to be formatted. The key is the
            # SHARED `open_question_identity`, the very function validation
            # matches a verdict on (2K final review, F3): keying on the RAW
            # `path` here while validation canonicalized the redacted one meant
            # a verdict on a question whose path changes under redaction
            # validated cleanly and then rendered at `questions_end` instead of
            # beside its question.
            beside_question.append((open_question_identity(row, redactor), len(sections)))
    # Where a `beside-open-question` claim goes when no single question owns
    # it: after the last question, or — with no section at all — where the
    # section would have been. Only a verdict names a question; every other
    # kind anchored here is a claim about the open questions as a group.
    questions_end = beside_question[-1][1] if beside_question else endpoints_end

    sections.append(MachineHeading(2, "Known gaps"))
    # The sentences of the gaps that are true of this module, by the key each one pairs
    # with in `KNOWN_GAPS` (Android outbound Task 7).
    stated = set(known_gaps_of(module))
    gap_items = [_runs(gap) for key, gap in zip(KNOWN_GAPS, _GAPS, strict=True) if key in stated]
    # Named one by one, because a compiled source nothing read is the one gap
    # a reader can act on: it says which part of the module this document is
    # silent about (FR-17, M03).
    gap_items += [
        _runs(f"Not read, so nothing above accounts for it: `{source}`.") for source in uncovered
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
        _runs(
            f"Not expanded, so the shapes referring to it are open: `{symbol}`. "
            "Its fields arrive when the module that compiles it is built alongside this "
            "one, or — for a type from a dependency outside the build — when "
            "`extract_libraries` names that dependency in `.sextant.yml`."
        )
        for symbol in report.unexpanded_types
    ]
    # Named one by one for the same reason again: a library this module asked
    # to extract and nobody could read is the difference between "nothing is
    # called through it" and "nobody looked" (FR-17, M02). Both lists carry
    # `<coordinate>: <reason>`, and the reason is the point — it says what to
    # go and do, which a bare coordinate never could.
    gap_items += [
        _library_gap_item("Not resolved", entry) for entry in module.libraries_not_resolved
    ]
    gap_items += [_library_gap_item("Not scanned", entry) for entry in libraries_not_scanned]
    sections.append(MachineList(tuple(gap_items)))

    if report.skipped_catalogs:
        sections.append(MachineHeading(2, "Catalogs skipped"))
        skipped_items = [
            _runs(f"`{skipped.catalog_id}` requires {', '.join(skipped.missing_capabilities)}")
            for skipped in report.skipped_catalogs
        ]
        sections.append(MachineList(tuple(skipped_items)))

    return _interleave(
        tuple(sections),
        _Anchors(
            structure_end,
            endpoints_end,
            tuple(beside_question),
            questions_end,
            config_end,
            len(sections),
        ),
        overlay,
        stale,
        redactor,
    )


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
    single-item `MachineList` per question (`_Anchors`'s own docstring: a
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
        return (*lines, f"{_HEADING_MARKERS[section.level]}{section.text}", "")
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
