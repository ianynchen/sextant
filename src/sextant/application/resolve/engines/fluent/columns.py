"""Reads the columns one reading of a chain gives every row it derives."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import Any, NamedTuple

from sextant.application.resolve.engines.fluent.addresses import (
    composed_address,
    expression_destinations,
)
from sextant.application.resolve.engines.fluent.answering import answering_symbol
from sextant.application.resolve.engines.fluent.context import (
    REFUSED_RESPONSE,
    DeriveContext,
    Judged,
    Response,
)
from sextant.application.resolve.engines.fluent.handlers import handler_paths_of
from sextant.application.resolve.engines.fluent.parts import ADDRESS_FIELDS, SERVES, URL_IS
from sextant.application.resolve.engines.fluent.request_flow import any_method_doubted
from sextant.application.resolve.engines.fluent.responses import (
    class_named,
    handler_response,
    response_descriptor,
)
from sextant.application.resolve.engines.fluent.side_rows import registered_at
from sextant.application.resolve.engines.fluent.urls import url_arguments_of, url_writes_of
from sextant.application.resolve.engines.fluent.verbs import (
    captured_verb,
    narrowed_verbs,
    root_verb,
    unread_verbs,
    walked_verbs,
)
from sextant.application.resolve.shapes.arguments import (
    address_read,
    capture_resolved,
    channels_of,
    string_value,
    walked_channels,
)
from sextant.application.resolve.shapes.call_urls import UNREADABLE_HOST
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_words import LINK_SENDER, NARROWED_BY
from sextant.application.resolve.shapes.inbound_routes import (
    INVALID_RESPONSE_TYPE,
    NO_METHODS,
    UNREAD_PREFIX,
    WordFallback,
    fallback_word,
    file_refusal,
    media_columns,
)
from sextant.application.resolve.shapes.mount_places import ROOT, Prefix
from sextant.application.resolve.shapes.payload_rooting import argument_descriptor
from sextant.application.resolve.shapes.route_expression import URL_IS_EXPRESSION
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import bare_descriptor

# One destination of a chain: its peer, its path and the word its address was read at.
_Destination = tuple[str | None, str | None, str]
# The writes under a test each value was read through (`Path.written_under`), one entry per path.
_Writes = dict[Any, tuple[tuple[tuple[str, str], ...], ...]]


class _ChainVerbs(NamedTuple):
    """The verbs of one reading of a chain (`_read_verbs`), with the end their reading
    narrowed."""

    end: ChainEnd
    declared_verb: Any
    verb_writes: _Writes
    verbs: list[str | None]
    verbless: bool
    through: tuple[str, ...]
    doubt: tuple[str, str, int | None] | None
    method_kind: str | None


@dataclass(frozen=True)
class ChainColumns:
    """What one reading of a chain gives every row it derives (`derive_captured`): the
    columns read once for the chain, with the end, verbs and verbless word the reading
    narrowed."""

    end: ChainEnd
    verbs: list[str | None]
    verbless: bool
    verb_writes: _Writes
    url_writes: _Writes
    through: tuple[str, ...]
    doubt: tuple[str, str, int | None] | None
    method_kind: str | None
    declared_path_kind: str | None
    serving: bool
    body_argument: Any
    destinations: Sequence[_Destination]
    expression_kinds: dict[_Destination, str]
    request_shape: str | None
    response_shape: str | None
    response: Response
    from_handler: bool
    link_after_handler: bool
    handler: str | None
    link: str | None
    consumes: str | None
    produces: str | None
    refused_verb: str | None
    prefixes: tuple[Prefix, ...]


def read_columns(
    end: ChainEnd,
    captures: dict[str, Any],
    context: "DeriveContext",
    direction: str,
    answering: "Judged | None",
    last_handler: str | None,
    reads_link: bool,
) -> ChainColumns | None:
    """The columns of one reading of the chain's captures; None where the framework refuses the
    registration, the refusal filed."""
    chain_verbs = _read_verbs(end, captures, context, direction, answering)
    # What the address is (`url_is`): a pattern is published verbatim and linked by nothing.
    path_kind = URL_IS.get(str(captures.get("url_is")))
    # Per destination below: a route expression decides each one's own.
    declared_path_kind = path_kind
    # `disable()` without a later `enable()`, or `remove()`: the framework serves nothing.
    serving = captures.get(SERVES, True) is True
    body_argument = captures.get("body")
    response_argument = captures.get("response")
    destinations, url_writes, expression_kinds = _read_destinations(
        captures, context, direction, last_handler
    )
    request_shape, response_shape, response, from_handler = _read_shapes(
        captures, context, direction, answering, body_argument, response_argument
    )
    # Spec 2026-09-21 §3c: the consumer, on an inbound row alone — an outbound
    # registration hands its messages to nobody in this module. Where the
    # chain's link sits AFTER a handler (finding 3), the row's handler is
    # THAT handler — the wire's consumer — not whatever a later `handle`
    # after the link captured, which reads the channel instead. A handler
    # that followed a link (`READS_LINK`) is that channel's reader and not
    # the wire's consumer whether or not the link could be read (residual
    # fix): an unreadable link before it leaves the row's handler NULL rather
    # than crediting the wire with a consumer the framework subscribed
    # elsewhere.
    link_after_handler = LINK_SENDER in captures
    handler = (
        (
            answering_symbol(captures[LINK_SENDER], context)
            if link_after_handler
            else None
            if reads_link
            else last_handler
        )
        if direction == "inbound"
        else None
    )
    # §3b: the channel this registration feeds, where the chain read its name.
    # Poisoned, unresolved or a bean the fold could not name all read None: a
    # channel we cannot name is not a channel we can bind, and the chain then
    # keeps its own row with `handler` NULL.
    link = string_value(captures.get("channel_link"))
    # The media a served route declares; an outbound row serves nothing, so it carries none.
    consumes, produces = media_columns(captures) if direction == "inbound" else (None, None)
    # DR-6: a registration the framework raises on derives no row, and is filed once per
    # address it names: a verb list written empty (N8, ruling R1), or a response type the
    # framework cannot build (N9).
    refused = (
        NO_METHODS
        if chain_verbs.declared_verb == ()
        else INVALID_RESPONSE_TYPE
        if response is REFUSED_RESPONSE
        else None
    )
    if refused is not None:
        if direction == "inbound" and context.refusals is not None:
            for verb, (_, path, _) in product(chain_verbs.verbs or [None], destinations):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=chain_verbs.method_kind,
                    path=path,
                    reason=refused,
                    caller=context.caller,
                    handler=handler,
                )
        return None
    # Vert.x throws at `route("bad")`, before any `method(…)` on the route runs: a refused path
    # is ONE refusal, under the verb the root named, however many verbs the chain went on to
    # add (`file_refusal` keeps one row per address).
    refused_verb = root_verb(chain_verbs.end, context) if context.words.refuses_unrooted else None
    # Spec §3c: every prefix the route's router is served under, one row each; the root alone
    # where no mount received it. Read by the router reader of a module that mounts nothing
    # too, for the router each prefix places the route on (`settle`).
    prefixes: tuple[Prefix, ...] = (ROOT,)
    if context.prefixes is not None and direction == "inbound":
        prefixes = context.prefixes
    elif context.routers is not None and direction == "inbound" and chain_verbs.end.root:
        prefixes = context.routers.of_route(chain_verbs.end.root, chain_verbs.end.path)
    return ChainColumns(
        end=chain_verbs.end,
        verbs=chain_verbs.verbs,
        verbless=chain_verbs.verbless,
        verb_writes=chain_verbs.verb_writes,
        url_writes=url_writes,
        through=chain_verbs.through,
        doubt=chain_verbs.doubt,
        method_kind=chain_verbs.method_kind,
        declared_path_kind=declared_path_kind,
        serving=serving,
        body_argument=body_argument,
        destinations=destinations,
        expression_kinds=expression_kinds,
        request_shape=request_shape,
        response_shape=response_shape,
        response=response,
        from_handler=from_handler,
        link_after_handler=link_after_handler,
        handler=handler,
        link=link,
        consumes=consumes,
        produces=produces,
        refused_verb=refused_verb,
        prefixes=prefixes,
    )


def _read_verbs(
    end: ChainEnd,
    captures: dict[str, Any],
    context: "DeriveContext",
    direction: str,
    answering: "Judged | None",
) -> _ChainVerbs:
    """The verbs of one reading of the chain, with the end their reading narrowed: the verb as
    declared, the writes each walked verb was read under, the verbs, whether the chain is
    verbless, the module wrappers the request runs through, the doubt of an any-method row and
    its `method_kind`."""
    # A verb the catalog spelled as a literal is that literal; one it spelled
    # as `argN` (`A-C2`) is whatever the matched call's own argument reads as a
    # string, and None where nothing could read it — the honest gap, not the
    # root's default.
    declared_verb = captures.get("http_method")
    # A verb list the call does not write as literals (N8): read through the value walk.
    # The writes under a test each walked verb was read through (`Path.written_under`), one
    # entry per path that read it: the verb's rows are served where those tests hold.
    verb_writes: dict[Any, tuple[tuple[tuple[str, str], ...], ...]] = {}
    if unread_verbs(declared_verb):
        declared_verb, verb_writes = walked_verbs(declared_verb, context)
    # Several verbs accumulated on one chain (`repeats`) are one row each (Vert.x spec §3f:
    # `method(GET).method(DELETE)` serves both), in call order, a repeated verb once. One
    # nobody could read is a row of its own, `unresolved` with `method` NULL, so the list
    # never claims to be complete.
    verbs = list(
        dict.fromkeys(
            captured_verb(each, context)
            for each in (declared_verb if isinstance(declared_verb, tuple) else (declared_verb,))
        )
    )
    # A chain whose root (and every step it folded through) never captured
    # `http_method` is verbless by declaration — mirroring single_call's D02
    # §2 `verbless` row (a topic has no verb, precondition commit, 2E-prep
    # Task 11): SQS's `SendMessageRequest.builder()` chain never seeds one.
    # `"http_method" not in captures` is what tells "no root ever declared
    # one" apart from a read failure, and since `A-C2` the two are genuinely
    # different answers: a verb read off an argument CAN fail to resolve, and
    # the row below is then `unresolved` with `method` NULL rather than
    # carrying whichever literal an earlier step happened to seed.
    verbless = "http_method" not in captures
    # The handler value's paths, read once for the readers below.
    handler_paths = (
        handler_paths_of(captures.get("handler"), context) if direction == "inbound" else ()
    )
    # The module wrappers a request runs through before the handler (`Path.ran_through`): each
    # starts work at the row's address as a recipe the framework runs first does, so its own
    # calls are on the route's trace (OI-534).
    through = tuple(dict.fromkeys(body for _, path in handler_paths for body in path.ran_through()))
    # A verbless route whose handler passed a decorator the catalog's `annotations` state the
    # methods of serves exactly those methods, one row each.
    narrowed, unsure = (
        narrowed_verbs(captures.get("handler"), context, handler_paths)
        if verbless and NARROWED_BY in captures and direction == "inbound"
        else (None, False)
    )
    if narrowed is not None:
        verbs, verbless = list(narrowed), False
    if unsure:
        end = replace(end, inexact=True)
    # A row serving any method says the endpoint answers every method (design 2026-11-23 §4d):
    # where the code a request to it runs through gives a reason to doubt that, the row is no
    # surer than `partial`.
    doubt = (
        any_method_doubted(
            captures.get("handler"), answering, context, handler_paths, registered_at(end)
        )
        if verbless and direction == "inbound" and context.request_flow is not None
        else None
    )
    if doubt is not None:
        end = replace(end, inexact=True)
    # A verbless route of a framework that serves it for every verb says so on the row
    # (`method_kind`, Vert.x spec §3a), never by the NULL method alone, which reads as "nobody
    # read the verb".
    method_kind = context.words.verbless_serves if verbless and direction == "inbound" else None
    return _ChainVerbs(
        end=end,
        declared_verb=declared_verb,
        verb_writes=verb_writes,
        verbs=verbs,
        verbless=verbless,
        through=through,
        doubt=doubt,
        method_kind=method_kind,
    )


def _qualified_fallback(context: "DeriveContext") -> WordFallback | None:
    declared = context.words.path_fallback
    rule = None if declared is None else declared.catalog
    return rule if rule is not None and rule.qualified else None


def _read_destinations(
    captures: dict[str, Any], context: "DeriveContext", direction: str, handler: str | None
) -> tuple[Sequence[_Destination], _Writes, dict[_Destination, str]]:
    """The destinations of one reading of the chain, with the writes each address was read
    under and the path kind a route expression gives each of its destinations."""
    url_writes: dict[Any, tuple[tuple[tuple[str, str], ...], ...]] = {}
    # A chain's own identity comes from EITHER an address capture — `url`
    # (CP-2's peer/path split, `aws-sqs-sdk.yml`'s absolute queue URL) and
    # 2F's `base`, composed into one address by `composed_address` — OR a
    # `channel` capture (Task 12: an opaque destination, never split into a
    # peer — D02 §2's `fluent` style, the same rule `single_call`'s own
    # `channel_arg` keeps) — `_validate_url_channel_exclusivity` refuses a catalog whose
    # roots/steps declare both ANYWHERE (checked over their union, not per
    # entry — fix round 1), so at most one is ever folded in here.
    # `channel`'s own ladder mirrors
    # `single_call`/`interface_implementation`'s: try the literal argument
    # first (`channel_of`), and only fall back to the declared
    # `channel_via` linked call when the literal itself did not resolve —
    # `Publisher.newBuilder(String, ...)` genuinely has a same-arity
    # `TopicName` overload, so the literal read is tried even where
    # `channel_via` is declared. `linked_channels` may answer several
    # destinations (`all_strings`); a bare `url`/no-`channel` chain always
    # collapses to the same one-tuple list `single_call`'s own non-ladder
    # case builds by hand.
    destinations: Sequence[tuple[str | None, str | None, str]]
    # `channels_of`, not `channel_of` (spec 2026-09-21 §3c): a varargs
    # destination — the container's `setQueueNames("q1", "q2")`, one `array`
    # argument (9.15) — is one row per element; a slot that is not an array
    # reads exactly as it always did, one tuple, so the ladder below still
    # runs only where that one literal did not resolve.
    if "channel" in captures:
        channel_argument = address_read(captures.get("channel"), context)
        literal = channels_of(channel_argument)
        channel_via_forms = captures.get("channel_via") or []
        if literal[0][2] != "resolved" and channel_via_forms:
            # **The backward walk, in place of this engine's own one-hop follow** (spec
            # §2b, Task 9). `linked_channels` followed ONE `source` to a call whose owner
            # and method a declared form named; `resolve_site` answers the same position
            # with no cap, and the hoisted identity table says which argument of the
            # producer IS the value. The ladder's order is untouched: the literal read runs
            # first and this answers only where it did not resolve, which is also what
            # keeps `address_read`'s field rung above working — a field-fed address is
            # already a string by the time it gets here, so this never runs for one.
            #
            # **The position comes from `captured_at`**, because a capture folds up out of
            # a chain and loses its site, and the walk names a position by
            # `(caller, ordinal, slot)` — the ordinal being what bounds the `escapes`
            # window (`core._used_at`). Resolving in the wrong method would read a
            # same-numbered value of another method and fabricate; `test_fluent_
            # registrations.py`'s negative half pins exactly that.
            destinations = (
                walked_channels(channel_argument, context, channel_via_forms, context.path)
                or literal
            )
        else:
            destinations = literal
    elif (
        context.words.pathless_serves is not None
        and direction == "inbound"
        and not any(field in captures for field in ADDRESS_FIELDS)
    ):
        # A route that never named a path serves every path, in the framework's own spelling
        # (`pathless_serves`), read in full: the framework stores no path, and that is exact.
        destinations = [(None, context.words.pathless_serves, str(Resolution.RESOLVED))]
    elif (
        (rule := _qualified_fallback(context)) is not None
        and captures.get("url") is None
        and handler is not None
    ):
        # A registration that writes no name has the framework's default one (D2).
        word = fallback_word(rule, bare_descriptor(handler))
        destinations = [(None, word, str(Resolution.RESOLVED))]
    else:
        # One per url argument, and per path the client's defaults are read on (rule 4): a
        # destination two paths give alike is one.
        url_arguments = url_arguments_of(captures, context) if "url" in captures else [None]
        # An address read as one of several (a joined text over a name with two writes) is
        # served where the write it was read through runs (`Path.written_under`), as a verb.
        written = url_writes_of(captures, context) if len(url_arguments) > 1 else {}
        destinations = []
        for url_argument in url_arguments:
            for peer, path, resolution in composed_address(captures, context, url_argument):
                # A leading piece of a served path that was not read is no host: it is the
                # hole of a prefix not read (ruled 2026-11-28).
                if direction == "inbound" and path and path.startswith(UNREADABLE_HOST):
                    path = UNREAD_PREFIX + path.removeprefix(UNREADABLE_HOST)
                destinations.append((peer, path, resolution))
                under = written.get(str((url_argument or {}).get("value")))
                if under:
                    url_writes[destinations[-1]] = under
        destinations = list(dict.fromkeys(destinations))
    # A route expression's destinations are the paths its reads give (`url_is: expression`).
    expression_kinds: dict[tuple[str | None, str | None, str], str] = {}
    if captures.get("url_is") == URL_IS_EXPRESSION:
        destinations, expression_kinds = expression_destinations(destinations)
    return destinations, url_writes, expression_kinds


def _read_shapes(
    captures: dict[str, Any],
    context: "DeriveContext",
    direction: str,
    answering: "Judged | None",
    body_argument: Any,
    response_argument: Any,
) -> tuple[str | None, str | None, Response, bool]:
    """The request and response shapes of one reading of the chain: the request's, the
    response's, the response as read and whether it was read from the handler."""
    # Computed once, outside the destinations loop — the same
    # `single_call` reasoning: neither depends on peer/path/resolution, and
    # `argument_descriptor` appends to the shared `referenced` accumulator,
    # so calling it once per row rather than once per destination keeps
    # that list from carrying the same shape root once per channel.
    request_shape = argument_descriptor(body_argument, context.facts, context.carrier_rules)
    # A response type the call names through a module name (`response_model=Out`, `Out` imported
    # from another file) is the class that name holds, read through the value walk.
    response_argument = class_named(response_argument, context)
    response_shape = response_descriptor(
        response_argument, captures.get("response_is"), context.facts, context.carrier_rules
    )
    from_handler = False
    # Checkpoint ruling I1: a declared response capture that was not read drops the row.
    response = Response(
        response_shape,
        capture_resolved("response" in captures, response_argument, response_shape),
    )
    # N9: a response capture that writes nothing is read from the handler instead.
    if (
        context.response_fallback is not None
        and "response" in captures
        and response_argument is None
        and direction == "inbound"
    ):
        response = handler_response(answering, context.response_fallback, context)
        response_shape = response.shape
        from_handler = True
    return request_shape, response_shape, response, from_handler
