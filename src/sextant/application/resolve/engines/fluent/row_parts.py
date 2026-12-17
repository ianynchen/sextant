"""Reads what one row of a chain publishes beside its address."""

from dataclasses import dataclass
from typing import Any, NamedTuple

from sextant.application.resolve.engines.fluent.columns import ChainColumns
from sextant.application.resolve.engines.fluent.context import DeriveContext, Judged, RowAddress
from sextant.application.resolve.engines.fluent.parameters import row_parameters
from sextant.application.resolve.engines.fluent.side_rows import host_entries, metadata_row
from sextant.application.resolve.rules.registration_conditions import Existence
from sextant.application.resolve.shapes.arguments import capture_resolved
from sextant.application.resolve.shapes.call_urls import QUERY_KIND
from sextant.application.resolve.shapes.chain_words import COLLECTED
from sextant.application.resolve.shapes.inbound_routes import file_refusal
from sextant.application.resolve.shapes.pass_through import UNREADABLE
from sextant.domain.closed_sets import Resolution


@dataclass(frozen=True)
class RowReads:
    """What the chain of one row was read as, beside the row's address."""

    columns: ChainColumns
    captures: dict[str, Any]
    # The handler that answers the request. A chain in which none does gives no row.
    answering: Judged
    # The handler the chain's captures name, on an outbound row too.
    last_handler: str | None
    # The channel the chain's handler reads (`rows.derive_captured`).
    read: str | None
    # The channel a channel-sourced chain starts on.
    source: str | None
    # Where the calls that make the row run (OI-368). None: under no test.
    alternatives: Existence | None


class RowParts(NamedTuple):
    """What one row publishes beside its address (`row_parts`)."""

    request_shape: str | None
    # The recipes the handler's parameters run, written as `roots` rows (N11).
    recipes: tuple[str, ...]
    resolution: str
    # The resolution before the handler's own doubt, each dispatch body's starting word.
    read_resolution: str
    # Held back for `settle`.
    ranked: bool
    entries: list[dict[str, Any]]


def row_parts(reads: RowReads, address: RowAddress, context: "DeriveContext") -> RowParts | None:
    """What one row publishes beside its address: its request shape, the recipes its handler's
    parameters run, its resolution, that resolution before the handler's own doubt, whether it
    is held back for `settle`, and its metadata entries. None where the handler's parameters
    refuse the route, the refusal filed."""
    columns, captures = reads.columns, reads.captures
    direction, verb, path = address.direction, address.verb, address.path
    # Checkpoint ruling I1, folded in from single_call: a capture that
    # WAS reached but which the scanner could not read drops the row's
    # resolution; a capture never reached at all is simply not part of
    # this chain's declaration and cannot fail it. Presence of the key
    # is what separates the two — a reached step always writes its
    # declared field, even when the slot it addresses is empty (I4), so
    # `None` under a key that exists is a read failure while an absent
    # key is no claim at all. `verb is not None or verbless` is
    # single_call's own rule (`verb_declared_at` callers): the missing verb
    # narrows a verbless row's resolution only when a verb was declared
    # but unreadable, never when none was ever declared at all — "this
    # method calls something over a channel" stays true and useful on
    # its own.
    # **THE ROW CARRIES THE ADDRESS'S OWN WORD**, which is `single_call`'s rule
    # verbatim (`engines/single_call/engine.py`, spec 2026-10-18 §5) and the other half of
    # `OI-144`. Recomputing `resolved`/`unresolved` from it threw away the third word
    # the address reader can answer: `partial`, for an address the walk assembled and
    # read part of. Measured on `fixtures/orders-fluentaddress`: the path reached this
    # line as `<host>/owners` with `partial` beside it, and the row published the path
    # at `unresolved` — denying the half that WAS read, one engine disagreeing with the
    # other about one piece of evidence.
    #
    # I1's rule is untouched and is the other half of the condition: every declared
    # capture must still have read, so `partial` is a statement about the ADDRESS and
    # never a licence for an unread body.
    # What the handler's parameters demand of a request on THIS row's path (N3, N4), and the
    # body among them: read per row, since a path variable a prefix adds is the path's.
    row_request_shape = columns.request_shape
    parameter_entries: list[dict[str, Any]] = []
    recipes: tuple[str, ...] = ()
    if (
        context.words.parameters is not None
        and direction == "inbound"
        and columns.handler is not None
    ):
        refused_by, row_request_shape, parameter_entries, recipes = row_parameters(
            columns.handler,
            verb,
            path,
            address.resolution,
            context.words.parameters,
            context,
            captures.get("dependencies"),
            address.prefix,
        )
        # A refused route is never published, whether or not this run files questions.
        if refused_by is not None:
            if context.refusals is not None:
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=columns.method_kind,
                    path=path,
                    reason=refused_by,
                    caller=context.caller,
                    handler=columns.handler,
                )
            return None
    captures_read = (
        (verb is not None or columns.verbless)
        # What the captures PRODUCED, the `single_call` change one engine along
        # (`OI-77`, W43's review): a body capture that filled its column did not fail.
        and capture_resolved("body" in captures, columns.body_argument, columns.request_shape)
        and columns.response.read
    )
    resolution = (
        address.resolution
        if captures_read and address.resolution != str(Resolution.UNRESOLVED)
        else str(Resolution.UNRESOLVED)
    )
    # N9: a response read from the handler that names no one type leaves the row's address
    # read and its response not, so the row is no surer than `partial`.
    if not columns.response.whole and resolution == str(Resolution.RESOLVED):
        resolution = str(Resolution.PARTIAL)
    # A handler not readable here (spec §3b): its identity is read, whether it passes the
    # request on is decided in code this analysis does not read, so the row is `partial`
    # and a `handler_pass_through` question names that code.
    # A chain the walk back reached on an inexact path (spec 2026-11-02 rule 9, review 3
    # re-review M-B) is kept, never surer than `partial`.
    if columns.end.inexact and resolution == str(Resolution.RESOLVED):
        resolution = str(Resolution.PARTIAL)
    read_resolution = resolution
    unreadable = reads.answering.outcome == UNREADABLE
    if unreadable and resolution == str(Resolution.RESOLVED):
        resolution = str(Resolution.PARTIAL)
    # An inbound row of a catalog declaring `passes_on` is held back (`settle`): which of
    # the routes on its verb and path answers is decided once every chain is read, and the
    # dedup key (`identities.kept_row`) is applied there, among the routes that answer.
    ranked = (
        context.candidates is not None
        and direction == "inbound"
        and path is not None
        and (verb is not None or columns.verbless)
    )
    # Through `metadata_row` like every other entry this engine writes, so the value is
    # masked by the same redactor on the same rule — a query parameter named
    # `access_token` is exactly the shape that matters.
    entries = [
        *(
            metadata_row(entry, context, direction, verb, path)
            for entry in captures.get(COLLECTED) or ()
        ),
        *(
            metadata_row(
                {
                    "kind": QUERY_KIND,
                    "name": {"kind": "string", "value": name},
                    "value": None if value is None else {"kind": "string", "value": value},
                },
                context,
                direction,
                verb,
                path,
            )
            for name, value in address.query
        ),
        *parameter_entries,
        *host_entries(address.prefix, context, direction, verb, path, columns.handler),
    ]
    return RowParts(
        request_shape=row_request_shape,
        recipes=recipes,
        resolution=resolution,
        read_resolution=read_resolution,
        ranked=ranked,
        entries=entries,
    )
