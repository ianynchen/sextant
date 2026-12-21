"""Builds the detail entries of one endpoint."""

import json
from collections.abc import Sequence
from typing import cast

from sextant.egress.render.document_model import DetailEntry, Run, code_run, runs_of, text_run
from sextant.egress.render.section import Document
from sextant.egress.render.viewmodel import simple_name
from sextant.egress.render.wire_cells import wire_identity


def detail_header(identity: str, symbol_or_fallback: tuple[Run, ...]) -> DetailEntry:
    """A detail block's own header line: the wire identity, then the full
    symbol (or its fallback text) that used to be a table column's whole
    content, joined by ` — ` — ONE convention regardless of direction (fix
    round 1, MEDIUM 1: a two-conventions split, where an inbound header
    carried the symbol alone and an outbound one carried the identity alone,
    left three handler-less rows reading the indistinguishable `- unresolved`
    three times over, naming no endpoint at all). The identity says WHICH
    endpoint the block documents; the symbol is what moved out of the table.
    `entries[0]` stays a bare title — no body or table — matching every
    other detail header."""
    return DetailEntry(code_run(identity) + text_run(" — ") + symbol_or_fallback, None, None)


_MEDIA_NONE_RECORDED = "—"  # em dash — never a bare blank cell.

# The legend printed once, directly under an inbound table that carries a
# Media column: the glyph is self-explanatory only once, not on every row it
# appears in (2M design §5c).
MEDIA_LEGEND = f"Media reads `consumes → produces`; `{_MEDIA_NONE_RECORDED}` means none recorded."


def media_of(value: object) -> str:
    """One side of the Media column: the JSON list's comma-joined members, or
    the em dash `—` when the side is NULL — never a bare blank cell, so
    a row with both sides NULL still says so rather than reading as an
    omission. `—` rather than a bare hyphen (2M design §5c, the JHipster
    field run): one glyph, one meaning, spelled out once in `MEDIA_LEGEND`
    rather than read as a stray dash a table cell just happens to contain."""
    if value is None:
        return _MEDIA_NONE_RECORDED
    return ", ".join(json.loads(str(value)))


def format_of(endpoint: dict[str, object]) -> str:
    """The Format column beside Media: `protobuf` at `resolved`, `protobuf
    (assumed)` at anything else, `unresolved` where the ladder left `format`
    NULL.

    `format_resolution` is the authority on trust (`tables/endpoints.py`'s own comment),
    and this column is the ONLY place a reader sees it — the rendered
    document carries no separate trust column. So `resolved` is the only
    marker that ever prints unhedged; every other non-NULL marker hedges,
    including `narrowed` and a value schema-valid but off today's live
    surface like `partial`. It also covered the case where a row carries a
    non-NULL format beside an `unresolved` marker — which `merge_endpoints.sql`
    produced by taking the weaker of two halves' markers until W27 deleted it
    (F5 §6.1), and which nothing writes today. Printing that plain would make an
    unresolved-trust value typographically identical to a resolved one,
    which is exactly what "an assumed format must never look observed" (2G
    design §5) forbids (task 8 review round 1)."""
    value = endpoint.get("format")
    if value is None:
        return "unresolved"
    if endpoint.get("format_resolution") != "resolved":
        return f"{value} (assumed)"
    return str(value)


def via_entry(endpoint: dict[str, object], origin_by_symbol: dict[str, str]) -> DetailEntry | None:
    """The `Via:` detail entry for a row an extracted LIBRARY contributed, or
    `None` at all for the ordinary case.

    A library-contributed row is otherwise indistinguishable from one the
    module's own code declares — same table, same columns, same resolution —
    and the difference matters to a reader: the operation is real, but nothing
    in this repository declares it, so the place to go and look is the
    library's.

    **Keyed on the SURVIVING evidence, which is the handler wherever there is
    one.** A merged `both` row keeps the handler's own declaration and carries
    the caller onto it (D02 §3), so a path this module HANDLES is locally
    declared even where the client that calls it came out of a jar — marking it
    would attribute this module's own endpoint to a library. Only where there
    is no handler at all is the caller the deriving side. A row naming neither
    is a row nothing can attribute, and it is left unmarked rather than guessed
    at.
    """
    deriving = endpoint.get("handler") or endpoint.get("caller")
    origin = None if deriving is None else origin_by_symbol.get(str(deriving))
    return None if origin is None else DetailEntry(text_run("Via"), code_run(origin), None)


def library_origins(document: Document) -> dict[str, str]:
    """The library each symbol of an extracted library came from."""
    return {str(row["symbol"]): str(row["origin"]) for row in document.rows["library_symbols"]}


def inbound_rows(document: Document) -> list[dict[str, object]]:
    return [e for e in document.rows["endpoints"] if str(e["direction"]) in ("inbound", "both")]


def attributed_inbound(document: Document) -> frozenset[str]:
    """The wire identities the inbound section states a library attribution for, so the outbound
    section does not repeat one (a `both` row is listed in both)."""
    origins = document.kept(library_origins)
    return frozenset(
        wire_identity(endpoint, document.redactor)
        for endpoint in inbound_rows(document)
        if via_entry(endpoint, origins) is not None
    )


def _declared_throws(endpoint: dict[str, object]) -> list[str]:
    """The handler's own DECLARED exceptions (JVMS 4.7.5, `Signature.throws`), read off
    the same `handler_signature` JSON `contracts.py`/`protocol_hint.py` already parse for
    the Request/Response lines — never a second query for what one row already carries.
    Empty wherever the row has no signature at all: a schema-declared operation, an
    outbound-only row, or a handler this pass never named."""
    raw = endpoint.get("handler_signature")
    if raw is None:
        return []
    return [str(symbol) for symbol in json.loads(str(raw)).get("throws", [])]


def group_throws_by_root(rows: Sequence[dict[str, object]]) -> dict[str, tuple[str | None, ...]]:
    """`reachable_throws` (`G-74`), grouped by the root it was walked from — the shape
    `group_fields_by_shape`/`origin_by_symbol` already group their own rows into before a
    per-endpoint loop reads them. A NULL `target` is kept, once per row: it is a real
    reachable throw whose type this pass could not read (`G-52`'s rethrow case), not an
    absence to drop."""
    by_root: dict[str, list[str | None]] = {}
    for row in rows:
        by_root.setdefault(str(row["root"]), []).append(cast(str | None, row.get("target")))
    return {root: tuple(targets) for root, targets in by_root.items()}


def fails_with_entry(
    endpoint: dict[str, object], throws_by_root: dict[str, tuple[str | None, ...]]
) -> DetailEntry | None:
    """The `Fails with:` detail line (`G-74`): what the handler DECLARES (`Signature.
    throws`) beside what it is OBSERVED to throw — a reachable `invoke_kind: throw` call
    site (`G-52`'s own fact, joined to the handler here by `reachable_throws`). Declared
    first, each half sorted on its own (NFR-1) — the two halves answer different
    questions and merging them would read as one claim rather than two.

    `None` where both halves are empty: "declares nothing and none of its reachable calls
    throw" is not a claim this renderer makes, the same restraint `via_entry` already
    keeps for a row with no library to name.

    An unread throw target (a rethrow whose type lives in the try-catch table this pass
    does not read) renders the same words `_call_cell` already settled on for it
    (`bfece6f`) — `(type unread)` — collapsed to ONE mention however many unread rethrows
    are reachable: every one of them says the identical "some type, not read", and
    repeating a non-fact is not evidence."""
    declared = sorted(simple_name(symbol) for symbol in _declared_throws(endpoint))
    handler = endpoint.get("handler")
    observed = throws_by_root.get(str(handler), ()) if handler is not None else ()
    named = sorted({simple_name(target) for target in observed if target is not None})
    unread = any(target is None for target in observed)
    if not declared and not named and not unread:
        return None
    parts = [f"`{name}` (declared)" for name in declared]
    parts += [f"`{name}` (thrown)" for name in named]
    if unread:
        parts.append("(type unread) (thrown)")
    return DetailEntry(text_run("Fails with"), runs_of(", ".join(parts)), None)


def library_gap_item(what: str, entry: str) -> tuple[Run, ...]:
    """One unreachable library, as the runs of `<what>, so nothing above
    accounts for it: library `<coordinate>` — <reason>.` (minus the bullet's
    own leading `- `, which `MachineList` supplies).

    The producer writes `<coordinate>: <reason>` — the shape `uncovered`
    already uses — and only the coordinate is set in code here: a reason is a
    sentence for a person to read, and typesetting a sentence as an identifier
    is how a document teaches its reader to skip it. An entry with no reason at
    all still renders, as the coordinate alone.
    """
    coordinate, _, reason = entry.partition(": ")
    tail = f" — {reason}" if reason else ""
    return runs_of(f"{what}, so nothing above accounts for it: library `{coordinate}`{tail}.")


# Why the framework refuses a registration (`refused_registration`), one phrase per
# `inbound_routes` reason word, read by `candidate_line`.
_REFUSAL_PHRASES = {
    "unrooted_path": "refuses a path that is empty or lacks a leading `/`",
    "exact_mount_path": "refuses to mount a router on a path with no trailing wildcard",
    "pattern_mount_path": "refuses to mount a router on a regular expression path",
    "wildcard_mount_point": "refuses a mount point that ends in the wildcard it adds",
    "no_methods": "refuses a route given an empty list of methods",
    "invalid_response_type": "refuses a response type that unites a response class with others",
    "trailing_slash": "refuses a path prefix that ends in `/`",
    "empty_path": "refuses a route whose prefix and path are both empty",
    "marked_twice": "refuses a handler parameter marked both in its annotation and its default",
    "path_variable_marked": "refuses a path variable marked as another kind of parameter",
    "path_variable_default": "refuses a path variable given a default",
}
# What the refusal does to the application, per reason word where it is not the route's own
# loss: a framework that raises when the route is registered (at import) stops the application
# starting at all.
_RAISES_AT_IMPORT = (
    "raising when the route is registered, at import, so the application does not start"
)
_REFUSAL_CONSEQUENCES = {
    "no_methods": _RAISES_AT_IMPORT,
    "invalid_response_type": _RAISES_AT_IMPORT,
    "trailing_slash": _RAISES_AT_IMPORT,
    "empty_path": _RAISES_AT_IMPORT,
    "marked_twice": _RAISES_AT_IMPORT,
    "path_variable_marked": _RAISES_AT_IMPORT,
    "path_variable_default": _RAISES_AT_IMPORT,
}
_SERVES_NOTHING = "so it serves nothing for it"


def candidate_line(question: str, candidate: dict[str, object]) -> str:
    """One open question's candidate, in the same prose the writing pass
    already puts in its own `evidence` trail (`resolve/passes/format.py`,
    `resolve/shapes/parse_binding.py`, `resolve/passes/service_identity.py`'s three
    engines) — so the fact reads the same way in the trail and in this list.
    Each kind's candidates carry different keys (2G design §6, 2O design §0),
    so this switches on `question` rather than guessing a common shape out of
    the JSON — the same discipline `open_questions.py`'s own docstring asks
    of "the renderer"."""
    if question == "format_conflict":
        return f"{candidate['format']} from {candidate['seen_in']} ({candidate['why']})"
    if question == "payload_binding":
        return (
            f"{candidate['payload_type']} in {candidate['seen_in']} "
            f"via {candidate['why']} at {candidate['hops']} hop(s)"
        )
    if question == "service_identity":
        # All three writers (`resolve/engines/supertype_derived/`,
        # `injected_client/engine.py`, `annotation_driven/corroboration.py`'s `gaps`) file the same
        # two keys — the flagged class and why its identity did not resolve —
        # verified against each engine's own `candidates` line rather than
        # trusting `open_questions.py`'s comment (2O design §1b).
        return f"{candidate['class']}: {candidate['reason']}"
    if question == "channel_destination":
        # 2O §5: the channel name and the handler symbol
        # `spring-integration.yml` flags, verified against the writer's own
        # `candidates` line (`resolve/engines/config_join/engine.py`). *This comment
        # said "Task 9, not yet shipped" until the 2O documentation sweep
        # (`A-Mi23`); Task 9 shipped the writer and left the arm's comment
        # describing the day before.*
        #
        # A wired channel's question (spec 2026-10-24 §3c) also carries `reason`: its
        # connector is known and its address was not read, and why — two spellings
        # disagreeing, a list-valued attribute — is the part a reader acts on.
        line = f"{candidate['channel']} → {candidate['handler']}"
        return f"{line} ({candidate['reason']})" if candidate.get("reason") else line
    if question == "environment_divergence":
        # 2O §2b: the config key and its per-environment values, filed by
        # `derived_resource.engine.gaps` where
        # `spring.data.rest.base-path` differs between environments — shipped
        # in Task 6, which this comment said it was waiting for until the 2O
        # documentation sweep (`A-Mi23`). Sorted so two runs compose the
        # identical sentence (NFR-1), the same discipline
        # `supertype_derived.engine._reason` already keeps for its own composed text.
        per_environment = ", ".join(
            f"{env}={value}"
            for env, value in sorted(cast(dict[str, object], candidate["values"]).items())
        )
        return f"{candidate['key']}: {per_environment}"
    if question == "binder_protocol":
        # F2 §3.4: the binding and the configured binder name
        # `spring-cloud-stream.yml` could not map to a protocol, filed by
        # `resolve/engines/config_join/`'s `gaps` and verified against that
        # writer's own `candidates` line.
        #
        # A wired channel's candidate (spec 2026-10-24 §3c) carries its own `reason`,
        # because "maps to no protocol" is false for one of its cases: two connectors on
        # the classpath each map to one, and neither was chosen.
        if candidate.get("reason"):
            return f"{candidate['binding']}: {candidate['reason']}"
        return f"{candidate['binding']}: binder `{candidate['binder']}` maps to no protocol"
    if question == "unselected_binding":
        # F2 §3.4: one candidate the cardinality rule declined to choose between,
        # and the configuration key that would say which binds. Filed by
        # `resolve/engines/config_join/`'s `gaps`, and verified against that
        # writer's own `candidates` line.
        return f"{candidate['candidate']} (set `{candidate['selected_by']}` to choose)"
    if question == "registration_activation":
        # `OI-64`: a registration whose framework needs a later ACTIVATION call,
        # built and handed back rather than started here. Filed by
        # `resolve/engines/interface_implementation/engine.py`, and verified against that
        # writer's own `candidates` line.
        #
        # The sentence names the enclosing method because that is where a reader has
        # to look: the question is not "is this subscription real" but "does anyone
        # call the thing this method returns, and start it". Without the method there
        # is nothing to open.
        return (
            f"{candidate['registration']} in {candidate['enclosing']} is returned, not "
            f"activated — nothing here calls {candidate['activated_by']}"
        )
    if question == "handler_protocol":
        # F2 §3.6: the class, the annotation two frameworks share, and the wire
        # ONE of them would publish it on — filed by
        # `resolve/engines/annotation_driven/corroboration.py`'s `gaps` where the build settles
        # neither library. Verified against that writer's own `candidates` line.
        #
        # The protocol is what makes a candidate answerable (§3.6 review, finding
        # 3). Both catalogs ask about one class, `service_identity._merged` folds
        # them into a single question, and its candidates are then one line per
        # wire — without the protocol they rendered as the same sentence twice
        # and a verdict could only ever anchor to the first.
        #
        # The wire leads, because the candidates render joined on one line and it
        # is the only part that differs between them.
        return f"`{candidate['protocol']}` — {candidate['class']} carries {candidate['annotation']}"
    if question == "self_exchange":
        # F5 §6.1 (W27): one side of a wire identity this module both serves and calls,
        # filed by `resolve/passes/self_exchange.py` and verified against that writer's own
        # `candidates` line.
        #
        # The ADDRESS is what makes a candidate answerable, and it is the whole reason
        # these rows stopped being merged: the fixture's SOAP pair shares a payload
        # QName while the call goes to `${soap.billing.uri}`, and a reader cannot see
        # that in a sentence that names only the symbols. A called side with no resolved
        # address says so rather than reading as one that reaches nowhere.
        # A schema-first row names no method at all — its operation is declared by a
        # `.wsdl` or a `.proto` — so the symbol may legitimately be absent on either
        # side, and saying so beats a sentence that trails off.
        symbol = candidate["symbol"] or "no method here"
        if candidate["side"] == "served":
            return f"served here by {symbol}"
        return f"called by {symbol} at {candidate.get('peer') or 'no resolved address'}"
    if question == "routing_conflict":
        # F5 §6.1 (W28): one handler claiming an address another handler also claims,
        # filed by `resolve/passes/routing_conflicts.py` and verified against that writer's own
        # `candidates` line. The candidates render joined on one line, and the handler is
        # the only thing that differs between them.
        return f"{candidate['handler']}"
    if question == "routing_depth":
        # Spec 2026-09-19 §4a (A2): a routing body's helper chain the combinator engine
        # stopped following at its depth bound, filed by
        # `resolve/engines/combinator/routes.py::routing_depth_rows` and verified against that
        # writer's own `candidates` line — one row per run, one candidate per chain, the
        # bound carried on the candidate so this arm states what the engine did rather
        # than repeating its constant. The sentence names the entry's caller because
        # that is where a reader has to open the file, and the first unread callee
        # because that is where the walk stopped.
        return (
            f"a routing helper chain deeper than {candidate['depth']} calls from "
            f"{candidate['caller']} was not followed; its first unread callee is "
            f"{candidate['callee']}"
        )
    if question == "web_stack":
        # Ruling 3 of the 2026-10-30 object-identity design: one stack the module might run
        # on and the configured prefix keys its entries would have applied, filed by
        # `resolve/passes/prefix_questions.py::ask_web_stack` and verified against that writer's own
        # `candidates` line. The keys are the part a reader acts on — they are what the
        # published paths are missing if the answer is this stack.
        keys = ", ".join(f"`{key}`" for key in cast(list[str], candidate["keys"]))
        return f"on the {candidate['stack']} stack, {keys} would prefix the rows"
    if question == "prefix_not_measured":
        # Ruling 3: a configured prefix key the server model declares only for versions the
        # module does not run, filed by `resolve/passes/prefix_questions.py::ask_prefix_not_measured`
        # and verified against that writer's own `candidates` line. The sentence states both
        # versions because the gap between them is the whole question.
        running = ", ".join(cast(list[str], candidate["module_versions"])) or "an unread version"
        ranges = " or ".join(cast(list[str], candidate["declared_for"]))
        return (
            f"`{candidate['key']}` is configured but not applied: it is declared for "
            f"{candidate['framework']} {ranges}, and the module runs {running}"
        )
    if question == "refused_registration":
        # DR-6: a declaration the framework raises on, filed by
        # `resolve/shapes/inbound_routes.py::file_refusal` and verified against that
        # writer's own `candidates` line. The row's own path is the address as written, so
        # the sentence names the registering method and the handler, which are what a
        # reader opens, and says the reason the framework refuses it.
        handler = candidate["handler"] or "no handler read"
        reason = str(candidate["reason"])
        consequence = _REFUSAL_CONSEQUENCES.get(reason, _SERVES_NOTHING)
        return (
            f"registered by {candidate['caller']} ({handler}); the framework "
            f"{_REFUSAL_PHRASES[reason]}, {consequence}"
        )
    if question == "handler_pass_through":
        # Vert.x spec §3b: an inbound row whose handler is not readable here, filed by
        # `resolve/shapes/pass_through.py::file_unread` and verified against that writer's
        # own `candidates` line. Each `unread` entry carries its own reason and its own
        # detail, made where the answer is made: where the context went unfollowed, what
        # built the handler object, or the handler method with no body.
        handler = candidate["handler"] or "a handler object"
        reasons = ", and ".join(
            f"{entry['reason']}: {entry['detail']}"
            for entry in cast(list[dict[str, str]], candidate["unread"])
        )
        return (
            f"{handler} (registered by {candidate['caller']}) — {reasons}, so whether it "
            f"passes the request on is not known"
        )
    if question == "mount_prefix":
        # Vert.x spec §3c: a row served under a mount whose path was not read whole, filed by
        # `resolve/shapes/mount_questions.py::file_unread_prefix` and verified against that writer's
        # own `candidates` line: the mount call, the argument its prefix is read at, and
        # what that argument read as.
        return (
            f"registered by {candidate['caller']}; the mount at {candidate['mount']} (call "
            f"{candidate['mount_ordinal']}) reads its prefix from argument "
            f"{candidate['argument']} of call {candidate['at_ordinal']} in {candidate['at']}, "
            f"which reads as {candidate['read']}, so the prefix is not known"
        )
    if question == "not_read":
        # Ruled 2026-11-25 (R4): a row one of whose columns was not read whole, filed by
        # `resolve/shapes/inbound_routes.py::file_not_read` and verified against that
        # writer's own `candidates` line: the column, the walk's reason, and the code that
        # decides it, which is what a reader opens.
        call = "" if candidate["ordinal"] is None else f" (call {candidate['ordinal']})"
        return (
            f"registered by {candidate['caller']}; the {candidate['column']} is not read "
            f"({candidate['reason']}) at {candidate['at']}{call}"
        )
    # `open_questions.py`'s QUESTIONS is a closed set enforced at WRITE time
    # (`record_open_questions` raises on anything outside it) — this arm list
    # is the matching enforcement at RENDER time. The two are independent
    # code paths, so this holds only as long as every kind added to QUESTIONS
    # ships its arm here in the same change; reaching this line means that
    # discipline slipped and the two sets have diverged (NFR-5).
    raise ValueError(f"open question `{question!r}` has no rendering rule")
