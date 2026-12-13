"""Composes one address from the parts a chain states."""

from collections.abc import Sequence
from typing import Any

from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.engines.fluent.parts import (
    DESTINATION,
    OPTIONS,
    SERVES,
    UNREAD_DESTINATION,
)
from sextant.application.resolve.shapes.arguments import (
    _address_read,
    _arg_at,
    _string_value,
    _walked_with,
    carries_expression,
)
from sextant.application.resolve.shapes.call_urls import (
    _HOLE,
    _UNREADABLE_HOST,
    _holes,
    split_url,
    url_of,
    with_authority,
)
from sextant.application.resolve.shapes.chain_captures import _captured_at
from sextant.application.resolve.shapes.chain_words import _EXECUTED_BY, _UNRESOLVED_ARGUMENT
from sextant.application.resolve.shapes.client_base import against_client_base
from sextant.application.resolve.shapes.client_base_key import CLIENT_IS_RECEIVER
from sextant.application.resolve.shapes.client_options import client_defaults, options_parts
from sextant.application.resolve.shapes.mount_places import weaker
from sextant.application.resolve.shapes.route_expression import paths_of
from sextant.application.resolve.shapes.url_join import FILL_AUTHORITY
from sextant.application.resolve.value_index import EXPRESSION, INT, LITERAL, STRING, Answer
from sextant.application.resolve.values import RECEIVER
from sextant.domain.closed_sets import PATH_KIND_PATTERN, Resolution

# The parts of an options object that name a request's address, and the capture each fills
# where the chain captured none of its own.
_OPTION_CAPTURES = {"uri": "url", "host": "host", "port": "port"}


def _inexact_but_whole(url_argument: dict[str, Any] | None) -> bool:
    """Whether `url_argument` is an address read INEXACTLY whose exact reading would be
    `resolved` — `single_call.destination._inexact_but_whole`'s rule, asked of this engine's argument. Only
    such an address may join the client base: one with an unread host or an anonymous hole
    would take a peer from a base the call does not use."""
    if not url_argument or not url_argument.get("inexact"):
        return False
    return url_of({**url_argument, "inexact": False})[2] == str(Resolution.RESOLVED)


def expression_destinations(
    destinations: Sequence[tuple[str | None, str | None, str]],
) -> tuple[list[tuple[str | None, str | None, str]], dict[tuple[str | None, str | None, str], str]]:
    """Each destination whose path is a route expression read whole, as the paths its
    structural reads give (`paths_of`): exact, one destination per path at its own word; not
    exact, or not read whole, the text as written at `partial`, marked as a pattern (D02
    `url_is: expression`). With the marker of each destination that is a pattern."""
    found: list[tuple[str | None, str | None, str]] = []
    kinds: dict[tuple[str | None, str | None, str], str] = {}
    for peer, path, resolution in destinations:
        if path is None:
            found.append((peer, path, resolution))
            continue
        paths, exact = paths_of(path) if resolution == str(Resolution.RESOLVED) else ((), False)
        if exact:
            found.extend((peer, served, resolution) for served in paths)
            continue
        pattern = (peer, path, weaker(resolution, str(Resolution.PARTIAL)))
        kinds[pattern] = PATH_KIND_PATTERN
        found.append(pattern)
    return list(dict.fromkeys(found)), kinds


def composed_address(
    captures: dict[str, Any], context: DeriveContext, url_argument: dict[str, Any] | None
) -> list[tuple[str | None, str | None, str]]:
    """One chain's peer/path/resolution from its `base` and `url` captures
    together (2F design §4's base composition), `url_argument` being one of
    the addresses `url_arguments_of` reads the `url` capture as (None without one).

    A chain declaring no `base` at all is exactly what it was before 2F: the
    `url` capture alone, through `url_of` (which answers `unresolved` for a
    chain that never reached a url step either). A `base` that WAS captured
    and could not be read poisons the whole address — path NULL, `unresolved`
    — rather than reporting the path alone as if it were the address: a
    relative path presented as the row's whole identity would misstate the URL
    the module actually calls, which is the one thing an address column must
    never do. A url capture that was REACHED and could not be read is the same
    answer for the same reason — half an address is not an address — while a
    url capture never reached at all is no claim, and the base then stands
    alone as the whole address (spec §4's "a base with no url stands alone").

    The composed string is then read by `_address_of`, so a composed absolute
    literal splits by CP-2 exactly as a written one does and a composition
    carrying an expression stays whole.

    One answer, except where a client's defaults fill the address (`fill_authority`): one per
    path the defaults are read on (spec 2026-11-02 rule 4, `_with_client_defaults`)."""
    if "base" not in captures:
        if context.workspace is None or context.values is None:
            read = url_of(url_argument)
        else:
            # **The PEER is its own question** (`OI-138` cause 3): the join above is handed no
            # identities, so the path is text the code states, and who is CALLED is asked
            # separately of the first operand — the user's ruling of 2026-10-17, "peer and
            # path from separate evidence".
            captured = (_address_read(captures.get("url"), context) or {}).get("captured_at")
            read = with_authority(
                url_of(url_argument),
                _address_read(captures.get("url"), context),
                str(captured[0]) if captured else None,
                context.workspace,
                context.values,
                context.catalog.value_model or (),
                bool(url_argument and url_argument.get("inexact")),
            )
        # A chain whose destination the framework takes from somewhere this analysis does not
        # read (`destination: unread`, a root's word: Vert.x's `SocketAddress` forms, CP-56
        # rows 325-326) names no peer, whatever its URL's authority or a later host or port
        # step says, and no client base is joined to it. The path is the address's own.
        if captures.get(DESTINATION) == UNREAD_DESTINATION:
            return [(None, read[1], read[2])]
        if context.client_base is not None and context.client_base["join"] == FILL_AUTHORITY:
            found = []
            for filled, exact in _with_client_defaults(read, captures, context):
                peer, path, resolution = _with_stated_authority(
                    read, captures if filled is None else filled, context
                )
                # A default the request takes was set and not read, or is not known on this
                # path: WHO is called is not known — peer NULL, the path kept, `partial` (rule 4).
                if filled is None:
                    peer, resolution = None, weaker(resolution, str(Resolution.PARTIAL))
                # A path rule 9 cannot call exact is no surer than `partial`.
                if not exact:
                    resolution = weaker(resolution, str(Resolution.PARTIAL))
                found.append((peer, path, resolution))
            return found
        return [
            _against_client_base(
                _with_stated_authority(read, captures, context),
                captures,
                context,
                _inexact_but_whole(url_argument),
            )
        ]
    base = _string_value(_address_read(captures.get("base"), context))
    if base is None:
        return [(None, None, "unresolved")]
    if "url" not in captures:
        return [_address_of(base)]
    path = _string_value(url_argument)
    if path is None:
        return [(None, None, "unresolved")]
    peer, address, resolution = _address_of(base + path)
    # A url the walk read on routes not told apart (`_partly_read`) is no surer than `partial`.
    if url_argument is not None and url_argument.get("inexact"):
        resolution = weaker(resolution, str(Resolution.PARTIAL))
    return [(peer, address, resolution)]


def _with_stated_authority(
    address: tuple[str | None, str | None, str],
    captures: dict[str, Any],
    context: DeriveContext,
) -> tuple[str | None, str | None, str]:
    """`address` with the `host` and `port` the call states apart from its path composed into
    ONE peer (Vert.x spec §3d): `host`, or `host:port` where a port is stated — the authority
    CP-2 splits an absolute URL into, so `client.get(8080, "inventory", "/stock")` and
    `getAbs("http://inventory:8080/stock")` have one peer.

    Each part replaces that part of the authority the address already holds, and only that
    part: the framework applies a request's own host and port at send time over what an
    absolute URL parsed (Vert.x: CP-56 rows 129-130), so `getAbs("http://a:1/x").host("b")`
    goes to `b:1`. A port with no host stated and none in the address is no peer: the host is
    then a client default, and an unset default is never published (spec §2a).

    Each part is traced to its source as the `url` is (`_stated_part`). The parts are then
    the address the absolute form of the same call carries and are read by that form's reader,
    so the two forms publish one row: a host that is a configuration key gives the peer
    `getAbs("http://${search.host}:9200/q")` gives. A part captured and not read leaves WHO is called unread: peer NULL and the row
    `partial`, the path kept, because the path is evidence of its own (the user's ruling of
    2026-10-17, "peer and path from separate evidence").

    A path whose FIRST piece went unread was written `<host>` by `url_of`, which reads a
    leading hole as the authority. With the host stated, that piece is a piece of the path, so
    it is the hole the reader writes for an unread piece behind a known authority (`url_of`
    on `http://h/{}/x`), and the row stays `partial`."""
    if "host" not in captures and "port" not in captures:
        return address
    peer, path, resolution = address
    host, port = _authority_parts(peer)
    for field in ("host", "port"):
        if field not in captures:
            continue
        stated = _stated_part(captures, field, context)
        if stated is None:
            partly = weaker(resolution, str(Resolution.PARTIAL))
            return None, path, (partly if path is not None else resolution)
        host, port = (stated, port) if field == "host" else (host, stated)
    if host is None:
        return address
    if path is not None and path.startswith(_UNREADABLE_HOST):
        path = _HOLE + path.removeprefix(_UNREADABLE_HOST)
    # One peer per call, whichever form (coordinator ruling 2026-10-31): the parts are the
    # address the absolute form of the same call carries, scheme-relative, read by the reader
    # that reads that form (`url_of`), so the two publish the same row.
    authority = host if port is None else f"{host}:{port}"
    tail = path if path is not None and path.startswith("/") else ""
    stated_peer, _, _ = url_of({"kind": "string", "value": f"//{authority}{tail}"})
    return stated_peer, path, resolution


def _stated_part(captures: dict[str, Any], field: str, context: DeriveContext) -> str | None:
    """The text of a captured `host` or `port`, read as the `url` capture is: the literal at
    the call (a port is an integer literal, CP-56 row 317), the configuration expression the
    field ladder names (`_address_read`), and otherwise the backward walk the assembled `url`
    takes (`url_arguments_of`), with no identity entries and within the chain's path, so a host
    handed in as a parameter is the literal its callers pass. None where it was not read
    whole: no answer, several, or one with an unread hole."""
    argument = _address_read(captures.get(field), context)
    if not isinstance(argument, dict):
        return None
    read = _part_text(argument)
    if read is not None:
        return read
    walked = _walked_with(argument, context, (), reader=_part_answer, within=context.path)
    texts = {text for _, text, resolution in walked or () if resolution == "resolved" and text}
    return texts.pop() if len(texts) == 1 else None


def _part_text(argument: dict[str, Any]) -> str | None:
    """A `host` or `port` argument's own literal text: a string, or a port's integer."""
    value = argument.get("value")
    if argument.get("kind") == "int" and isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return _string_value(argument)


def _part_answer(answer: "Answer | None") -> tuple[str | None, str | None, str]:
    """One walk answer for a `host` or `port`, as `(None, text, resolution)`: a string or an
    integer literal is read; a configuration expression with no unread hole is the key it
    names; every other answer, a branch among several included, is not read."""
    if answer is None or answer.narrowed or answer.inexact:
        return None, None, str(Resolution.UNRESOLVED)
    if answer.kind == LITERAL and answer.literal_kind in (STRING, INT):
        return None, str(answer.value), str(Resolution.RESOLVED)
    if answer.kind == EXPRESSION and not _holes(str(answer.value)):
        return None, str(answer.value), str(Resolution.RESOLVED)
    return None, None, str(Resolution.UNRESOLVED)


def _authority_parts(peer: str | None) -> tuple[str | None, str | None]:
    """A peer as its host and port (`inventory:8080` → `inventory`, `8080`); a peer with no
    port is all host, and no peer is neither. A bracketed IPv6 host keeps its colons."""
    if peer is None:
        return None, None
    head, colon, tail = peer.rpartition(":")
    if colon and tail.isdigit() and head:
        return head, tail
    return peer, None


def _with_client_defaults(
    address: tuple[str | None, str | None, str],
    captures: dict[str, Any],
    context: DeriveContext,
) -> list[tuple[dict[str, Any] | None, bool]]:
    """`captures` with the client's default host and port filling the parts the request does
    not name — the `fill_authority` join, Vert.x's (CP-56 row group (e)): `x(uri)` takes both,
    `x(host, uri)` the port only, `x(port, host, uri)` neither, and a `host(…)` or `port(…)`
    step is the request's own and wins. An absolute address (`xAbs`, its authority read by the
    url reader) takes neither, and neither does an address whose path was not read and which
    names no host of its own, since nothing then says it was not absolute.

    **One reading per path** (spec 2026-11-02 rule 4), each `(captures, exact)`: the defaults
    are the client's options object's, read per path (`client_defaults`), never merged — two
    factories, one setting port 8080 and one setting none, are two readings. On a path a default
    is the text a setter was handed, the framework's own value where the path proves the part
    unset (`localhost`, 80; rule 5), or not known; a default the request takes that is not
    known is None in place of the captures, and that row keeps its path with no peer, `partial`
    (D02, final review I3), never the other part alone. The filled parts are then composed into
    one peer by `_with_stated_authority`, as a request's own parts are. `exact` is False where
    rule 9 makes the path inexact."""
    peer, path, _ = address
    if peer is not None or context.workspace is None:
        return [(captures, True)]
    # An unread path may have been absolute, unless the request names its own host: the
    # `x(host, uri)` form is never absolute, so its port is still the default.
    if path is None and "host" not in captures:
        return [(captures, True)]
    missing = [part for part in ("host", "port") if part not in captures]
    if not missing:
        return [(captures, True)]
    client = _client_of(captures, context)
    # A client the chain holds no executing call for is not reached: its defaults are unknown.
    if client is None:
        return [(None, True)]
    readings: list[tuple[dict[str, Any] | None, bool]] = []
    for defaults in client_defaults(
        context.workspace, context.values, client, context.client_base or {}, context.path
    ):
        texts = [defaults.parts.get(part) for part in missing]
        if any(text is None for text in texts):
            readings.append((None, defaults.exact))
            continue
        readings.append(
            (
                {
                    **captures,
                    **{part: _part_argument(str(text)) for part, text in zip(missing, texts)},
                },
                defaults.exact,
            )
        )
    return readings


def with_request_options(
    captures: dict[str, Any], context: DeriveContext
) -> list[tuple[dict[str, Any], bool]]:
    """`captures` with the options object a request is made from read into the request's own
    parts (Vert.x's `request(m, RequestOptions)`, spec §3d), ONE reading per path the object is
    read on (spec 2026-11-02 rule 4), each `(captures, exact)`: its `uri` the address, its
    `host` and `port` the request's own, each only where no step after the root captured that
    part (a step on the request runs later, so it wins). The object is read by the catalog's
    `client_base` setters, the reader of a client's own options. A part proven unset on a path is
    left to the client's defaults (CP-56 row 126); one set to a value not read here, or not known
    on that path (an object built from JSON, one the walk did not reach), is captured unread, so
    the row says who is called went unread. A read uri makes the chain a row (`serves`), where
    the root alone named no address, and so does a uri set and not read or not known: the row
    then carries the address reader's word for it."""
    if context.workspace is None or context.client_base is None:
        return [(captures, True)]
    readings: list[tuple[dict[str, Any], bool]] = []
    for each in options_parts(
        context.workspace, context.values, captures[OPTIONS], context.client_base, context.path
    ):
        filled = dict(captures)
        for part, field in _OPTION_CAPTURES.items():
            if part not in each.parts or field in captures:
                continue
            text = each.parts[part]
            filled[field] = _UNRESOLVED_ARGUMENT if text is None else _part_argument(text)
            if field == "url":
                # The object names an address whether or not it was read here: an unread one is
                # a row the address reader marks, never a request dropped.
                filled[SERVES] = True
        readings.append((filled, each.exact))
    return readings


def _part_argument(text: str) -> dict[str, Any]:
    """A part read off an options object as the argument a capture would hold: a port's
    digits as an `int`, everything else a string — what `_stated_part` and `url_of` read."""
    if text.isdigit():
        return {"kind": "int", "value": int(text)}
    return {"kind": "string", "value": text}


def _against_client_base(
    address: tuple[str | None, str | None, str],
    captures: dict[str, Any],
    context: DeriveContext,
    inexact: bool = False,
) -> tuple[str | None, str | None, str]:
    """`address` where the catalog says a relative address is relative to a base the
    executing CLIENT holds (`client_base`, spec 2026-10-26 §3c): Ktor joins
    `get("relative/path")` onto the client's `defaultRequest` base (CP-54 rows 51-56). A
    client with no declared base is not assumed to send to `http://localhost` (rows 50, 57):
    absence cannot be proven from the bytecode, so its relative call stays unresolved.

    The base is `shapes.client_base.client_base`'s, read off the client the chain was
    issued on (`_hold_client`), and the join is the catalog's rule; the joined URL is split
    by CP-2 as a written one is. Where the base cannot be read — the client's construction
    is not reached, or the code setting the base is not read — or the join declines, the
    address the code states is a PATH and not the URL called: it keeps the path, peer NULL,
    at `unresolved`. A configuration base is carried, not joined (below).

    Only a relative address read in full moves. An absolute one is the whole address (Ktor
    ignores the base for it, CP-54 row 55); a `${…}` expression is configuration that may be
    absolute, read where the configuration join reads it; and a `partial` or `unresolved`
    address already says it was not read in full. Every catalog not declaring the key
    keeps its relative address as it always has."""
    peer, path, resolution = address
    if (
        context.client_base is None
        or peer is not None
        or path is None
        # A relative text the walk read INEXACTLY (rule 9) is whole and is joined, staying `partial`.
        or resolution
        not in (str(Resolution.RESOLVED), str(Resolution.PARTIAL) if inexact else None)
        or carries_expression(path)
    ):
        return address
    client = _client_of(captures, context)
    # The decision is the shared one (`shapes.client_base.against_client_base`), which
    # `single_call`'s WebSocket and SSE rows make too. A configuration base (`${pricing.url}`)
    # comes back rendered exactly as a `base` capture fed by configuration is
    # (`composed_address`: `base + path`, the two concatenated as written, peer NULL; the
    # `${billing.url}/invoices` pins) — and `partial`, never joined.
    joined, resolution = against_client_base(
        context.workspace, context.values, client, context.client_base, path
    )
    if resolution != str(Resolution.RESOLVED):
        return None, joined, resolution
    peer, joined_path, joined_resolution = _address_of(joined)
    if inexact:
        joined_resolution = weaker(joined_resolution, str(Resolution.PARTIAL))
    return peer, joined_path, joined_resolution


def _client_of(captures: dict[str, Any], context: DeriveContext) -> dict[str, Any] | None:
    """The client the chain's request is issued on (spec 2026-10-26 §3c): the executing
    call's `client_base.client_arg` argument, stamped with where it was read — Ktor's
    `HttpStatement(builder, client)`. None for a catalog not declaring `client_base`, and
    for a chain the walk held no executing call for (`chain_joins._hold_executing_call`: it
    reached its terminal through no argument join, or through one with two executing
    calls, whose clients would be two)."""
    if context.client_base is None:
        return None
    if context.client_base["client_arg"] == CLIENT_IS_RECEIVER:
        # The client the root call is made ON (`client.get(…)`), read where the root reads it.
        root = context.root
        if root is None:
            return None
        return {"captured_at": (root["caller"], root["ordinal"], RECEIVER)}
    executing = captures.get(_EXECUTED_BY)
    if executing is None:
        return None
    slot = int(context.client_base["client_arg"])
    return _captured_at(_arg_at(executing["arguments"], slot), executing, slot)


def _address_of(composed: str) -> tuple[str | None, str | None, str]:
    """One composed address as peer/path/resolution. CP-2's split applies to
    the composed string exactly as it would to a literal at a url position —
    but only where the composition is splittable at all: an address carrying a
    placeholder anywhere keeps the WHOLE expression as `path` with `peer` NULL
    (2F design §4), checked BEFORE the split rather than after.

    Fix round 1: `url_of` alone got this wrong for a base that is an absolute
    literal with an expression INSIDE it (`https://${billing.host}` + `/x`).
    That matches CP-2's absolute-URL shape, so the split fired and wrote
    `${billing.host}` into `peer` — a fabricated authority, and one the
    per-environment join could then only resolve as a peer rather than as the
    address it is half of."""
    if carries_expression(composed):
        return None, composed, "resolved"
    peer, path = split_url(composed)
    return peer, path, "resolved"


def composed_field_of(
    halves: tuple[str, ...], join: str, captures: dict[str, Any], context: DeriveContext
) -> Any:
    """Spec 2026-09-21 §4's `compose:` — the field's value as ONE string
    argument joined from its halves in declared order, each half read through
    the field ladder exactly as an address capture is (a half held in a
    `@Value` field is its `${…}` expression, and the composition carries it
    whole). A half never captured, or captured and unreadable, leaves the
    whole field unresolved (§0b A3: the framework fills an unset half from
    defaults the walk does not read, so half an address is no address) —
    `composed_address`'s own rule for `base`+`url`, restated for a
    destination.

    An EMPTY first half is the composite's own degenerate spelling and the
    field is then the tail alone — `single_call.destination._paired_destination`'s rule,
    restated here for the same wire (§8.1 rule 1: an exchange name of `""` is
    AMQP's default exchange, and the routing key alone names the queue), so
    the DSL sink and the template publish the same address for the same
    call. As there, it holds while every protocol composing here reads an
    empty first half as "the default routing"; one that does not needs its
    own rule rather than this one widened."""
    parts = [_string_value(_address_read(captures.get(half), context)) for half in halves]
    if any(part is None for part in parts):
        return _UNRESOLVED_ARGUMENT
    if parts[0] == "":
        parts = parts[1:]
    return {"kind": "string", "value": join.join(str(part) for part in parts)}
