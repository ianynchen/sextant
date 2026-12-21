"""`## Outbound endpoints`: the table, and a detail block where a row has something to add."""

from collections.abc import Sequence

from sextant.domain.closed_sets import Anchor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.condition_words import bean_conditions, condition_entries
from sextant.egress.render.detail_items import (
    attributed_inbound,
    detail_header,
    format_of,
    library_origins,
    via_entry,
)
from sextant.egress.render.document_model import (
    Block,
    MachineDetail,
    MachineHeading,
    MachineParagraph,
    MachineTable,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.section import Built, Document, Section
from sextant.egress.render.wire_cells import handler_fallback, peer_cell, wire_identity

_HEADERS = ("Endpoint", "Peer", "Caller", "Format", "Resolution")


def build(document: Document) -> Built:
    """`after-endpoint-table` is where this section ends: after BOTH tables and their detail
    blocks. The document's endpoint listing is one thing to a reader — a claim about "the
    endpoints" that landed between the inbound and outbound halves would read as a claim about
    the inbound ones alone."""
    outbound = [
        e for e in document.rows["endpoints"] if str(e["direction"]) in ("outbound", "both")
    ]
    blocks: list[Block] = [MachineHeading(2, "Outbound endpoints")]
    if outbound:
        blocks += [_table(outbound, document), *_details(outbound, document)]
    else:
        # A real statement rather than a stand-in for "not implemented" (NFR-7).
        blocks.append(MachineParagraph(runs_of("None found.")))
    return Built(tuple(blocks), places=((Anchor.AFTER_ENDPOINT_TABLE, len(blocks)),))


def _table(outbound: Sequence[dict[str, object]], document: Document) -> MachineTable:
    lines = []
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
        lines.append(
            (
                code_run(wire_identity(endpoint, document.redactor)),
                text_run(peer_cell(endpoint, document.redactor)),
                caller_cell,
                text_run(format_of(endpoint)),
                text_run(str(endpoint["resolution"])),
            )
        )
    return MachineTable(_HEADERS, tuple(lines))


def _details(outbound: Sequence[dict[str, object]], document: Document) -> list[MachineDetail]:
    """The outbound half has no request/response detail to hang under, so
    this is its whole detail block — written only where there is
    something to say, which is the same rule the inbound one keeps.

    Once per identity, never once per section: a `both` row is listed in
    BOTH tables (it is one wire this module exposes and calls), so an
    attribution the inbound section stated must not be stated again here. The
    same attribution twice reads as two findings."""
    beans = document.kept(bean_conditions)
    attributed = set(attributed_inbound(document))
    details = []
    for endpoint in outbound:
        identity = wire_identity(endpoint, document.redactor)
        via = (
            None if identity in attributed else via_entry(endpoint, document.kept(library_origins))
        )
        conditions = condition_entries(endpoint.get("caller"), beans, endpoint.get("served_by"))
        if via is not None or conditions:
            # One convention with inbound (fix round 1, MEDIUM 1): the
            # identity, then the caller's own full symbol — the same
            # unshortened form the Caller column already carries (2M
            # §5c never touches that column, only the inbound Handler
            # one), not a second spelling invented for this line alone.
            caller_symbol = code_run(bare_descriptor(str(endpoint["caller"])))
            header = detail_header(identity, caller_symbol)
            details.append(MachineDetail((header, *([] if via is None else [via]), *conditions)))
            if via is not None:
                attributed.add(identity)
    return details


SECTION = Section(
    "outbound endpoints",
    reads=("bean_conditions", "bean_presence", "endpoints", "library_symbols", "symbol_beans"),
    build=build,
)
