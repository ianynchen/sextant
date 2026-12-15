"""Spells a wire address, a peer or a handler as a table cell."""

from urllib.parse import urlsplit

from sextant.application.resolve.shapes.call_urls import UNREADABLE_HOST
from sextant.domain.closed_sets import ANY_METHOD, PATH_KIND_PATTERN, Protocol
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor, method_name, owner_of
from sextant.egress.render.document_model import Run, _code, _text
from sextant.egress.render.viewmodel import simple_name

# The protocols whose verb is not an HTTP method, so the protocol name is
# itself part of the identity a reader needs (D06, 2H design §1): `graphql
# query orders` names an operation, while a bare `query orders` names nothing
# in particular — `query` is not a word that implies its own protocol the way
# `GET` does. `sse` is qualified for the mirror-image reason (2H design §6):
# its verb IS an HTTP method, because an SSE stream is a route a client GETs,
# and a bare `GET /events/stream` therefore reads as an ordinary REST route
# and loses the one thing the reclassification established. HTTP and gRPC
# read correctly without the prefix, which is also what every pin written
# before this expects.
_PROTOCOL_QUALIFIED = frozenset({"graphql", "sse"})

# D00 §4 closed-set protocol names whose wire identity has no verb: a Kafka
# topic, a JMS destination, an SQS queue or a Pub/Sub topic is addressed, not
# called, so there is no method to render beside the path. SOAP belongs here
# too (spec §1, 2I Task 4 fix round 1, ruled) — an operation is addressed by
# its payload root or its SOAPAction URI, never a verb, the same 2D messaging
# shape as a Kafka topic. It sat in the verbed half from 2H (when no catalog
# owned the protocol, so the misclassification rendered nothing) through 2I
# Task 2's own live rows, which is what let every SOAP row render a phantom
# `(unresolved)` verb nobody ever failed to read.
#
# Derived from D00's closed set by SUBTRACTING the verbed protocols, rather
# than hand-listing the verbless ones. Two sets naming halves of one closed
# set drift; one set and a subtraction cannot. Which half to hand-list is
# then the question of what an UNLISTED new protocol should default to, and
# verbless is the honest default: it renders `protocol path`, while the other
# way round renders `(unresolved) path` — a verb reported as unread when the
# protocol was never going to have one. The verbed half is also the stable
# half: growth in D00's set is broker families, not new request-response
# verbs.
#
# The qualified set is UNIONED in rather than repeated, so "every qualified
# protocol is a verbed one" is structural. Stating it twice is what let `sse`
# be added to one list and silently fall out of the other — a GET route
# reclassified into the verbless half renders `sse /events/stream` and drops
# the verb it does have.
# `temporal` joins verbed rather than qualified: its `method` carries the row's
# operation kind (`workflow`/`signal`/`query`/`update`/`activity`), the same
# role GraphQL's `query`/`mutation` play in this column.
_VERBED_PROTOCOLS = frozenset({"http", "grpc", "temporal"}) | _PROTOCOL_QUALIFIED
_VERBLESS_PROTOCOLS = frozenset(p.value for p in Protocol) - _VERBED_PROTOCOLS

# The verbed protocols whose rows may legitimately carry NO verb. A GraphQL
# resolver is addressed by `Type.field` alone — it implements a field, it does
# not answer an operation — so its NULL method is an absence rather than a
# verb the analysis failed to read. Its own set, deliberately not
# `_PROTOCOL_QUALIFIED` reused: an SSE row is qualified and its verb is still
# an HTTP method, so a NULL there genuinely is unread and must render as such.
_VERB_OPTIONAL_PROTOCOLS = frozenset({"graphql"})


def _wire_identity(endpoint: dict[str, object], redactor: Redactor) -> str:
    """One `endpoints`-shaped row's wire identity, through `_wire_address`.

    Kept as the row-shaped entry point every caller in this file has always
    used, so the three columns are named once here rather than at each call
    site; `## Traces` reads the same three off a `RootIdentity` instead and
    calls `_wire_address` directly (2Q close, defect 1). Both spellings of one
    address therefore come out of one function — two would be two answers to
    "what is this endpoint called" in one document.
    """
    return _wire_address(
        endpoint["protocol"],
        endpoint["method"],
        endpoint["path"],
        redactor,
        any_method=endpoint.get("method_kind") == ANY_METHOD,
        pattern=endpoint.get("path_kind") == PATH_KIND_PATTERN,
    )


# The ledger questions whose NULL verb is an ABSENCE rather than a verb the
# analysis could not read. A `routing_conflict` between two verbless
# `@RequestMapping`s is refused at EVERY verb, and `routing_conflicts._verbs_of`
# files it once with no verb rather than eight times — so NULL there is how one
# row says "all of them", and `_wire_address`'s `(unresolved)` would report a
# verb as unread that was read perfectly well. The same distinction
# `_VERB_OPTIONAL_PROTOCOLS` draws for a GraphQL resolver, drawn on the question
# instead of the protocol because an `http` row is verbed for every other one.
_ANY_VERB_QUESTIONS = frozenset({"routing_conflict"})


def _question_identity(row: dict[str, object], redactor: Redactor) -> str:
    """One `open_questions` row's wire identity — `_wire_identity`'s reading,
    markers included, except for the questions above, whose absent verb renders
    as `any`."""
    any_method = row.get("method_kind") == ANY_METHOD or (
        row["method"] is None and str(row["question"]) in _ANY_VERB_QUESTIONS
    )
    return _wire_address(
        row["protocol"],
        row["method"],
        row["path"],
        redactor,
        any_method=any_method,
        pattern=row.get("path_kind") == PATH_KIND_PATTERN,
    )


def _wire_address(
    protocol_value: object,
    method_value: object,
    path_value: object,
    redactor: Redactor,
    *,
    any_method: bool = False,
    pattern: bool = False,
) -> str:
    """A wire identity as one string. A protocol in `_VERBLESS_PROTOCOLS`
    defines no verb, so it renders `protocol path` with no method at all;
    every other protocol renders `method path`, prefixed by the protocol where
    its verb does not imply one. Any half of any shape may be NULL, and
    `(unresolved)` stays the marker for an identity the analysis could not
    read — never a bare `None`.

    `path` is one of the two columns that can carry a whole address (D01 §3,
    2I's ruling that an expression lands in it unsplit), so it passes the
    redactor: `https://user:pass@host/x` renders with its userinfo stripped,
    and a repo value pattern masks whatever else it names. A `${...}`
    expression passes through whole — it is a reference to a value, not the
    value.

    `any_method` and `pattern` are the row's own `method_kind` and `path_kind` (Vert.x spec
    §3a), which an `endpoints` row carries and `roots` and `open_questions` carry from it: a
    row serving every verb renders `any`, the
    word `_question_identity` already uses, never the `(unresolved)` its NULL method would
    otherwise print; a path the framework matches as a regular expression is followed by
    `(pattern)`, so it never reads as a URL someone could call."""
    protocol = "" if protocol_value is None else str(protocol_value)
    rendered_path = "(unresolved)" if path_value is None else redactor.redact_text(str(path_value))
    if pattern and path_value is not None:
        rendered_path = f"{rendered_path} (pattern)"
    # NO protocol at all — the address alone, with no verb and no prefix
    # (OI-1). Only an `open_questions` row reaches this: an `endpoints` row
    # always carries one (`resolve/endpoints.py` refuses a catalog that mints
    # rows and declares none), while a question filed by a catalog with no
    # wire identity of its own carries the empty string its catalog declared.
    # Without this arm such a row falls through to the verbed branch and
    # renders `(unresolved) ordersIn` — a verb reported as unread, which is
    # the exact failure `_VERBLESS_PROTOCOLS`'s own comment above names, about
    # a row whose protocol was never going to have one either.
    if not protocol:
        return rendered_path
    if protocol in _VERBLESS_PROTOCOLS:
        return f"{protocol} {rendered_path}"
    method = ANY_METHOD if method_value is None and any_method else method_value
    # A verbed protocol whose row carries no verb *by design*
    # (`_VERB_OPTIONAL_PROTOCOLS`, above): rendering `(unresolved)` there
    # would report a gap that does not exist. Every other verbed protocol —
    # HTTP and the SSE routes reclassified out of it alike — has a method it
    # was supposed to read, so a NULL genuinely is unread.
    if method is None and protocol in _VERB_OPTIONAL_PROTOCOLS:
        return f"{protocol} {rendered_path}"
    rendered_method = "(unresolved)" if method is None else str(method)
    prefix = f"{protocol} " if protocol in _PROTOCOL_QUALIFIED else ""
    return f"{prefix}{rendered_method} {rendered_path}"


def _peer_cell(endpoint: dict[str, object], redactor: Redactor) -> str:
    """The Peer column, and the distinction it did not draw.

    **Nothing ever tries and fails to read a peer.** A peer appears only when the
    address it came from was ABSOLUTE and `split_url` had an authority to separate
    off; every other row has none because its address names none — a Kafka topic, a
    JMS queue, a relative path, a routing destination kept whole (D02 §3: messaging
    peers stay NULL, deliberately). So `unresolved` on those rows reported a failure
    that never happened, on every messaging row in the estate (`OI-140`).

    The discriminator is the row's own two columns, the same shape
    `_handler_fallback` uses: a NULL peer beside a READ path is an address with no
    peer in it, while a NULL peer beside a NULL path is an address nobody could read
    at all — and only there is the peer genuinely unknown.

    `none recorded` is the house phrase for "this evidence carried no such symbol",
    kept rather than a bespoke word for this column: the claim is about what the
    evidence held, never that the callee does not exist.

    **Some rows did try** (Android outbound spec M8), and say so, because `none recorded`
    would read as "the call names no server" (`_server_address_not_read`).
    """
    peer = endpoint.get("peer")
    if peer is not None:
        return redactor.redact_text(str(peer))
    if endpoint.get("path") is None:
        return "unresolved"
    if _server_address_not_read(endpoint):
        return "server address not read"
    return "none recorded"


def _server_address_not_read(endpoint: dict[str, object]) -> bool:
    """Whether a `partial` HTTP row with a read path and no peer is `partial` BECAUSE its
    server address was not read — said only where the row's own evidence shows that reason,
    never for every `partial` row (review fix round 1, Important 3: a path with an unread
    piece behind a configured base is `partial` for the piece, not the server):

    - the path starts with the unread-host marker (`<host>`, `url_of`): the call's own
      address has a server part, and that part was not read;
    - the row is an annotation-declared client with a relative path: it names the type that
      serves it (`served_by`, written only by the annotation derivation; a call row has
      none), and its path is the declaration's text read whole, so its `partial` cannot be
      an unread piece of the path. For any annotation-declared client catalog, a relative
      path with no peer leaves the server where the client is made, and `partial` says that
      place was looked at and not read (`made_by` is the one word that looks today)."""
    if endpoint.get("protocol") != "http" or endpoint.get("resolution") != "partial":
        return False
    path = str(endpoint.get("path"))
    if path.startswith(UNREADABLE_HOST):
        return True
    declared = endpoint.get("served_by") is not None
    return declared and not urlsplit(path).scheme and not path.startswith("//")


def _short_handler(descriptor: str) -> str:
    """`descriptor` (a BARE descriptor, `bare_descriptor`'s own output) as the
    human spelling a reader recognizes at a glance: the owning type's simple
    name and the method name, joined by `#` — `UserResource#deleteUser` for
    `io/github/jhipster/sample/web/rest/UserResource#deleteUser(sig_4a71b976).`
    — never the package path, the `sig_` disambiguator, or the trailing `.`
    (2M design §5c, the JHipster field run's own example). A descriptor with
    no owner (a free function) has no `#` to join around, so it renders as
    its own bare simple name alone.

    Deliberately lossy: two overloads sharing a name now spell identically
    here (the ruled consequence spec §5c states outright), which is exactly
    why the FULL descriptor — `sig_` hash included — moves to the endpoint's
    detail block instead of being deleted (`_handler_identity`, below)."""
    owner = owner_of(descriptor)
    method = method_name(descriptor)
    if owner is None:
        return simple_name(method)
    return f"{simple_name(owner)}#{method}"


def _handler_symbol(endpoint: dict[str, object]) -> str | None:
    """The Handler column's underlying symbol — the owner's BARE descriptor,
    package and `sig_` hash included — or `None` where there is no code to
    report at all. `_handler_fallback` is the two different things a `None`
    here can mean; this function only ever answers "is there a symbol."""
    handler = endpoint.get("handler")
    return None if handler is None else bare_descriptor(str(handler))


def _handler_fallback(endpoint: dict[str, object]) -> str:
    """One of the two different things a NULL `handler` can mean, for a row
    `_handler_symbol` answered `None` for.

    Until 2H every inbound row with no handler was a row whose address could
    not be read either, so one word covered both. `schema_operations` (2H
    design §3) makes the second case real: a schema declares an operation
    outright — `resolution` is `resolved`, the identity is complete — and
    names no code at all, because a schema never does and the wiring that
    would is explicitly not read (COVERAGE). Printing `unresolved` there would
    report a gap that does not exist, the same mistake `_wire_identity`
    already refuses to make for a GraphQL resolver's NULL verb.

    `none recorded` rather than `none`: the claim is about what this evidence
    carries, never that the service implements nothing — that would be a
    statement about code this analysis deliberately did not read. The
    discriminator is the row's own two columns, not its protocol or catalog: a
    row that names neither a handler nor a caller and still resolved its
    address is one whose evidence had no symbol to give.
    """
    if endpoint.get("caller") is None and endpoint.get("resolution") == "resolved":
        return "none recorded"
    return "unresolved"


def _handler_cell(endpoint: dict[str, object]) -> tuple[Run, ...]:
    """The Handler column itself: the HUMAN spelling of the symbol, as a code
    run, or the fallback text where there is none — never the machine
    identity `io/github/.../UserResource#deleteUser(sig_4a71b976).` used to
    print verbatim (2M design §5c). The full identity is not lost, only
    moved: `_handler_identity` renders it in the endpoint's own detail block,
    which every endpoint now gets."""
    symbol = _handler_symbol(endpoint)
    if symbol is not None:
        return _code(_short_handler(symbol))
    return _text(_handler_fallback(endpoint))


def _handler_identity(endpoint: dict[str, object]) -> tuple[Run, ...]:
    """The full identity that used to be the Handler column's whole content —
    package path, `sig_` hash and all — now the SYMBOL half of the endpoint's
    own detail header (`_detail_header`, fix round 1 MEDIUM 1): moved, not
    deleted, and still the one place two same-named overloads read as the
    two different methods they are. Where there is no symbol, the same
    fallback text the column itself would have shown stands in — there is
    nothing to move for a row that had no symbol to begin with."""
    symbol = _handler_symbol(endpoint)
    if symbol is not None:
        return _code(symbol)
    return _text(_handler_fallback(endpoint))
