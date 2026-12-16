"""The module architecture document (M07). Adds no information: every row
comes from `report`, and every omission — the call graph, a Maven POM the
detector could not read correctly, a payload type nothing could expand, or a
catalog skipped by capability gating — is named rather than silently absent
(NFR-7).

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

import json
from collections.abc import Mapping, Sequence

from sextant.application.ports.detector import ModuleModel

# The walk's own answer, carried in as data (2Q `G4`/`I3`). `egress` reads a
# report and renders it; the composition root calls `traces_of` and hands the
# result here, exactly as it already hands `shape_fields` and `open_questions`
# — this module never reaches for a workspace, which is the import-linter
# contract "Egress is read-only" in one line.
from sextant.application.query.trace import Trace
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.domain.enrichment import EnrichmentOverlay, open_question_identity
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.claim_interleave import Anchors, interleave
from sextant.egress.render.condition_words import (
    bean_conditions,
    condition_entries,
    existence_entries,
    shared_root_condition,
)
from sextant.egress.render.contract_shapes import (
    cited_named_shapes,
    contract_nodes,
    descriptor_entry,
    disambiguated_shape_names,
    group_fields_by_shape,
    shape_anchor_id,
    shape_fields_table,
    streaming_entry,
)
from sextant.egress.render.coverage_items import (
    config_coverage_items,
    type_header_items,
    understanding_items,
    unresolved_derivation_items,
)
from sextant.egress.render.detail_items import (
    MEDIA_LEGEND,
    candidate_line,
    detail_header,
    fails_with_entry,
    format_of,
    group_throws_by_root,
    library_gap_item,
    media_of,
    via_entry,
)
from sextant.egress.render.diagrams import class_diagram
from sextant.egress.render.document_gaps import GAPS
from sextant.egress.render.document_model import (
    AssembledDocument,
    DetailEntry,
    MachineDetail,
    MachineDiagram,
    MachineHeading,
    MachineList,
    MachineParagraph,
    MachineTable,
    Section,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.error_sections import error_handler_sections
from sextant.egress.render.markdown_lines import markdown_document
from sextant.egress.render.metadata import KNOWN_GAPS, known_gaps_of
from sextant.egress.render.schedule_sections import scheduled_work_sections
from sextant.egress.render.trace_candidates import candidate_sites
from sextant.egress.render.trace_tables import trace_sections
from sextant.egress.render.wire_cells import (
    handler_cell,
    handler_fallback,
    handler_identity,
    peer_cell,
    question_identity,
    wire_identity,
)

# Redaction is DEFAULT-ON at this exit (2K design §1): a caller that names no
# redactor still gets the built-in set, so the failure mode of forgetting to
# wire one is a masked document, never a leaked one. The composition root
# passes the module's own redactor, widened by its `.sextant.yml`.
_DEFAULT_REDACTOR = Redactor.from_rules()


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
    fields_by_shape = group_fields_by_shape(shape_fields)
    origin_by_symbol = {str(row["symbol"]): str(row["origin"]) for row in library_symbols}
    throws_by_root = group_throws_by_root(reachable_throws)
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
        MachineParagraph(runs_of(f"Generated from commit `{commit}`.")),
        MachineHeading(2, "Coverage"),
    ]
    coverage_items = [
        runs_of(f"Documents analysed: {report.coverage.get('documents', 0)}"),
        runs_of(f"Partial documents: {report.coverage.get('partial_documents', 0)}"),
        runs_of(f"Facts loaded: {report.facts_loaded}"),
    ]
    coverage_items += type_header_items(report.coverage, module)
    coverage_items += understanding_items(report.coverage)
    coverage_items += config_coverage_items(resolved_config, redactor, report.config_existence)
    coverage_items += unresolved_derivation_items(report.endpoints)
    # Per-environment peer AUTHORITIES — one substituted address per
    # environment for a resolved outbound row — are the system-scope
    # document's material (M06 stitcher, M07 system scope): this module
    # document names the expression a row carries (`path`/`peer`), never the
    # per-environment values `resolved_peers` joins them against.
    coverage_items.append(
        runs_of(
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
        nodes, edges = contract_nodes(report.shapes, shape_fields, type_hierarchy)
        mermaid = class_diagram(nodes, edges).rstrip("\n")
        sections.append(MachineDiagram(mermaid))
    else:
        sections.append(MachineParagraph(runs_of("None derived.")))
    # `after-component-overview` (2K design §6). `## Structure` IS this
    # document's component overview: the contract class diagram is the only
    # place it draws the module's own types as a whole. An anchor is a
    # position, so it is recorded here — where the section ends — rather than
    # searched for afterwards in text that would then have to be parsed.
    structure_end = len(sections)

    # Read once, by every section below that states where a derived row exists.
    beans = bean_conditions(report, redactor)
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
        # later was coming. `cited_named_shapes` is pass one, over ALL of
        # `inbound`; `shape_names` is the disambiguated registry both the
        # per-endpoint citations and `### Shapes` itself read from pass two.
        cited_shapes = cited_named_shapes(inbound, fields_by_shape)
        shape_names = disambiguated_shape_names(cited_shapes)

        headers = ("Endpoint", "Handler", "Media", "Format", "Resolution")
        rows = []
        for endpoint in inbound:
            media = f"{media_of(endpoint.get('consumes'))} → {media_of(endpoint.get('produces'))}"
            rows.append(
                (
                    code_run(wire_identity(endpoint, redactor)),
                    handler_cell(endpoint),
                    text_run(media),
                    text_run(format_of(endpoint)),
                    text_run(str(endpoint["resolution"])),
                )
            )
        sections.append(MachineTable(headers, tuple(rows)))
        sections.append(MachineParagraph(runs_of(MEDIA_LEGEND)))
        # Every inbound endpoint now gets a detail block, not only the ones
        # with a `Via`/`Request`/`Response` line to hang under it (2M design
        # §5c, adversarial review C3): the full symbol the Handler column no
        # longer spells out lives here instead, and with one block per row in
        # table order, correlating a block back to its row needs no shared
        # identity between them.
        # One block comes before them where rows share a condition (ruled 2026-11-25, Q3).
        shared, besides = shared_root_condition(inbound, existence)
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
                        DetailEntry(text_run(said), None, None),
                        *existence_entries(common, redactor),
                    )
                )
            )
        for endpoint in inbound:
            request = descriptor_entry(
                "Request", endpoint.get("request_shape"), fields_by_shape, shape_names
            )
            response = descriptor_entry(
                "Response", endpoint.get("response_shape"), fields_by_shape, shape_names
            )
            streaming = streaming_entry(endpoint.get("response_shape"))
            via = via_entry(endpoint, origin_by_symbol)
            fails_with = fails_with_entry(endpoint, throws_by_root)
            conditions = condition_entries(
                endpoint.get("handler"), beans, endpoint.get("served_by")
            )
            row_id = endpoint.get("row_id")
            if row_id in besides:
                conditions += existence_entries(besides[row_id], redactor, existence[row_id])
            elif shared is not None:
                # The row's own block says all of its conditions, the shared one where it
                # has it on some of the ways it is registered.
                own = existence.get(row_id, [])
                said = "does not apply; its own conditions follow" if own else "does not apply"
                conditions.append(DetailEntry(text_run("Common condition"), runs_of(said), None))
                conditions += existence_entries(own, redactor)
            else:
                conditions += existence_entries(existence.get(row_id, []), redactor)
            entries = [
                entry
                for entry in (via, request, response, streaming, fails_with, *conditions)
                if entry is not None
            ]
            identity = wire_identity(endpoint, redactor)
            header = detail_header(identity, handler_identity(endpoint))
            sections.append(MachineDetail((header, *entries)))
            if via is not None:
                attributed.add(identity)
        if cited_shapes:
            sections.append(MachineHeading(3, "Shapes"))
            for shape_id, shape_rows in cited_shapes.items():
                name = shape_names[shape_id]
                shape_header = DetailEntry(code_run(name), None, None)
                fields_entry = DetailEntry(text_run("Fields"), None, shape_fields_table(shape_rows))
                sections.append(
                    MachineDetail((shape_header, fields_entry), anchor=shape_anchor_id(name))
                )
    else:
        sections.append(MachineParagraph(runs_of("None found.")))

    # An empty section is now a real statement rather than a stand-in for
    # "not implemented" — outbound derivation exists (NFR-7).
    sections.append(MachineHeading(2, "Outbound endpoints"))
    outbound = [e for e in report.endpoints if str(e["direction"]) in ("outbound", "both")]
    if outbound:
        headers = ("Endpoint", "Peer", "Caller", "Format", "Resolution")
        rows = []
        for endpoint in outbound:
            # `handler_fallback`'s discriminator, applied to the column that did not
            # have it: a NULL on a RESOLVED row is evidence with no symbol to give, not
            # a symbol the analysis failed to read. A route declared in CONFIGURATION
            # names no code at all — nothing was lost, there was never a symbol — and
            # this column printed `str(None)` for it: the literal word `None` in a
            # published document
            # (`OI-140`). The inbound Handler column has drawn this distinction since 2H;
            # the outbound Caller column simply never used it.
            caller_value = endpoint.get("caller")
            caller_cell = (
                code_run(bare_descriptor(str(caller_value)))
                if caller_value is not None
                else text_run(handler_fallback(endpoint))
            )
            rows.append(
                (
                    code_run(wire_identity(endpoint, redactor)),
                    text_run(peer_cell(endpoint, redactor)),
                    caller_cell,
                    text_run(format_of(endpoint)),
                    text_run(str(endpoint["resolution"])),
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
            identity = wire_identity(endpoint, redactor)
            via = None if identity in attributed else via_entry(endpoint, origin_by_symbol)
            conditions = condition_entries(endpoint.get("caller"), beans, endpoint.get("served_by"))
            if via is not None or conditions:
                # One convention with inbound (fix round 1, MEDIUM 1): the
                # identity, then the caller's own full symbol — the same
                # unshortened form the Caller column already carries (2M
                # §5c never touches that column, only the inbound Handler
                # one), not a second spelling invented for this line alone.
                caller_symbol = code_run(bare_descriptor(str(endpoint["caller"])))
                header = detail_header(identity, caller_symbol)
                entries = [entry for entry in (via, *conditions) if entry is not None]
                sections.append(MachineDetail((header, *entries)))
                if via is not None:
                    attributed.add(identity)
    else:
        sections.append(MachineParagraph(runs_of("None found.")))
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
        scheduled_work_sections(report.scheduled_work, report.resolved_schedules, beans, redactor)
    )
    sections.append(MachineHeading(2, "Error handling"))
    sections.extend(error_handler_sections(report.error_handlers, beans))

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
    sections.extend(trace_sections(traces, redactor, candidate_sites(report, redactor)))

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
            rendered = "; ".join(candidate_line(question, c) for c in candidates)
            item = runs_of(f"`{question_identity(row, redactor)}` — {question}: {rendered}")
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
    gap_items = [runs_of(gap) for key, gap in zip(KNOWN_GAPS, GAPS, strict=True) if key in stated]
    # Named one by one, because a compiled source nothing read is the one gap
    # a reader can act on: it says which part of the module this document is
    # silent about (FR-17, M03).
    gap_items += [
        runs_of(f"Not read, so nothing above accounts for it: `{source}`.") for source in uncovered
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
        for symbol in report.unexpanded_types
    ]
    # Named one by one for the same reason again: a library this module asked
    # to extract and nobody could read is the difference between "nothing is
    # called through it" and "nobody looked" (FR-17, M02). Both lists carry
    # `<coordinate>: <reason>`, and the reason is the point — it says what to
    # go and do, which a bare coordinate never could.
    gap_items += [
        library_gap_item("Not resolved", entry) for entry in module.libraries_not_resolved
    ]
    gap_items += [library_gap_item("Not scanned", entry) for entry in libraries_not_scanned]
    sections.append(MachineList(tuple(gap_items)))

    if report.skipped_catalogs:
        sections.append(MachineHeading(2, "Catalogs skipped"))
        skipped_items = [
            runs_of(f"`{skipped.catalog_id}` requires {', '.join(skipped.missing_capabilities)}")
            for skipped in report.skipped_catalogs
        ]
        sections.append(MachineList(tuple(skipped_items)))

    return interleave(
        tuple(sections),
        Anchors(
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
