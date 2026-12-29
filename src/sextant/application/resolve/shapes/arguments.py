"""Reads one call-site argument's value.

The channel, address and string reads stay here. The other shared answers live beside it:
the URL parts in `call_urls.py`, the per-load call and field facts in `call_facts.py`, the
field ladder in `field_ladder.py`, and call-payload rooting (D02 §2h) in
`payload_rooting.py`.

`single_call` (Task 9) and `fluent` (Task 11) both derive an endpoint from
a captured call-site argument rather than from a handler's declared
signature, and both need the very same answers. Shared here and in the
modules above rather than duplicated per style — and, since it depends on
nothing in Catalog orchestration, born in its own module rather than riding
along inside `contracts.py` (2E-prep design §1e).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sextant.application.resolve.base.argument_slots import (
    UNPACKED_DETAIL,
    UNPACKED_SLOT,
    argument_slot,
)
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    LITERAL,
    STRING,
    Answer,
    ValueIndex,
)
from sextant.application.resolve.shapes.call_facts import (
    CallFacts,
    FieldFacts,
    linked_constructor,
)
from sextant.application.resolve.shapes.call_urls import holes
from sextant.application.resolve.shapes.field_ladder import address_argument
from sextant.application.resolve.values import (
    Path,
    resolve_positions,
    resolve_site,
)
from sextant.domain.config_keys import carries_expression

# `carries_expression` is defined in `domain/config_keys.py` (values/ reads it too, and this
# module imports values); it is re-exported here so its callers keep this import.
__all__ = ["carries_expression"]


@dataclass(frozen=True)
class Written:
    """A position a catalog writes: an argument reference (`argument_slots.argument_slot`), or None
    where the key stands with no value (`url_arg:`, `path_arg:`). That is not an absent key: the
    catalog says that the call has an address, so no configured one is read and no route is a
    catch-all for want of one, and names no argument that holds it, so the address is unread."""

    reference: Any


def written_at(block: Mapping[str, Any], key: str) -> Written | None:
    return Written(block[key]) if key in block else None


def arg_at(arguments: list[dict[str, Any]], index: Any) -> dict[str, Any] | None:
    """The argument at a call site's declared position, or None where the
    caller names no position at all (`body_arg`/`response_arg` are optional)
    or the real call site carries fewer arguments than the catalog expects —
    the varargs slot on `getForObject`/`exchange` is exactly this case (Task
    7 checkpoint): declared positions still read correctly, and the excess
    trailing argument is simply never addressed. Shared verbatim between
    `single_call` (a `methods` row's positional slot) and `fluent` (a step's
    own `argN` capture) — both read the same D00 §5 argument list the same
    way.

    `index` is a catalog's argument reference (design 2026-11-06-reading-decorators §3a):
    a position, which counts the positional arguments only, or a keyword form
    (`argument_slots.argument_slot`). Where an unpacked `*`/`**` value may be the argument, the
    answer is an `unresolved` argument with no `source`, which every reader reads as
    `not_readable`, its `detail` saying why."""
    if index is None:
        return None
    slot = argument_slot(arguments, index)
    if slot == UNPACKED_SLOT:
        return {"kind": "unresolved", "detail": UNPACKED_DETAIL}
    return None if slot is None else arguments[slot]


def handler_of(
    arguments: list[dict[str, Any]],
    positions: frozenset[int],
    method_symbols: dict[str, str],
) -> str | None:
    """The handler symbol at the first declared position that yields one.

    A `lambda`-kind argument names its target BARE — a bound method reference
    names the real method, an inline block names the synthetic body the
    compiler emitted for it (D00 §5a) — so the name is JOINED to the method
    symbols the facts carry and the module-prefixed symbol found there is
    written verbatim; a handler that joined to no symbol fact would be a column
    nothing else in the graph could follow. Anything else — an argument of
    another kind (an adapted function object arrives as an `instance` of a
    generated class, which is a type and not a method), a name no scanned
    document declares, no argument at that position at all — reads NULL. The
    route still derives; only its handler is unread, and never invented.
    """
    for position in sorted(positions):
        argument = arg_at(arguments, position)
        if argument is None or argument.get("kind") != "lambda":
            continue
        symbol = argument.get("symbol")
        found = method_symbols.get(str(symbol)) if symbol is not None else None
        if found is not None:
            return found
    return None


def capture_resolved(
    declared: bool, argument: dict[str, Any] | None, resolved_to: str | None = None
) -> bool:
    """Whether a DECLARED capture (checkpoint ruling I1) read something the
    scanner could resolve.

    A capture nothing ever declares — `put` names no `response_arg`, a chain
    that never reaches a step naming `response` — never fails: it never
    claimed a payload, so its absence is a genuine no-body/no-response, not a
    read failure. A declared capture with nothing at that position, or whose
    own kind is the compiler's `unresolved` (D00 §5: "anything else... a
    first-class honest answer, never an omission"), fails — and per I1, that
    drops the *row's* own `resolution`, even though the payload *column*
    itself stays NULL either way: NULL alone cannot say which case it was, so
    the row is what disambiguates "no payload" from "could not read it" (D01
    §3, amended).

    `declared` is each engine's own form of the same question: `single_call`
    asks whether its `methods` row named a position at all (`body_arg` is
    optional); `fluent` asks whether the chain ever reached a step naming
    the capture (a chain declares one by *reaching* it, not by a positional
    slot) — both collapse to this one bool before reaching here.

    `field` (D00 §5, 2F) counts as unread here exactly as `unresolved` does
    (Task 6 checkpoint F-2): a field argument names the field, never the
    value behind it, and only the ladder below can turn one into an answer.
    Where the ladder fires, the engine has already replaced the argument
    with the string literal its expression names, so a resolved field never
    reaches this test as a `field` at all; where it does not, a payload
    column would stay NULL on a row still claiming `resolved` — the one
    thing D01 §3's amended disambiguation exists to prevent.

    **`resolved_to` is what the capture actually produced, and it is the whole
    of the exception** (W43's review, after `OI-77`). The paragraph above
    turns on "the payload column stays NULL either way, so the ROW is the only
    place to disambiguate". Once a body capture read from a `parameter` fills
    that column with a real descriptor, the premise is gone: the column says
    what was read, and a row still answering `unresolved` claims a read
    failure that did not happen. The estate proved it inconsistent in one
    fixture — `spring-ws-template` reads a parameter payload through
    `path_from_argument_type` and answers `resolved`, while every other
    outbound catalog answered `unresolved` for the identical fact.

    An ADDRESS capture is untouched — and by a different mechanism, which is worth
    saying because the obvious guess is wrong. This function has four callers and
    every one of them is a body or a response; no address capture ever reaches it.
    A destination read from a parameter is `unresolved` because `url_of` and
    `channel_of` resolve only a `kind: "string"` argument, which is a rule of their
    own. `_UNREAD_KINDS` is consulted here and nowhere else, so it is now, in fact,
    a set about body and response captures."""
    if not declared:
        return True
    if resolved_to is not None:
        return True
    return argument is not None and argument.get("kind") not in _UNREAD_KINDS


# The D00 §5 argument kinds that name no value a capture could have read:
# `concat` joins them (W4): it carries a TEMPLATE with a hole, not a
# value, so a capture cannot read one. Leaving it out let a body argument
# built by concatenation flip a row to `resolved` over a NULL payload —
# which is the exact thing `capture_resolved` exists to prevent. Every
# kind added before it carried this rule explicitly in D00: an engine
# that does not consult the kind treats it as it always treated
# `unresolved`.
# the compiler's own honest read failure, a field read whose value lives
# wherever the field was assigned (2F design §4's ladder is the only thing
# that can answer it), and a parameter, whose value lives in whatever called
# this method (2G). `parameter` joined this set the day the kind existed: it
# is the same fact `unresolved` used to state less precisely.
#
# **Read only by `capture_resolved`, and therefore only about BODY and RESPONSE
# captures.** An address capture never consults this set: `url_of`/`channel_of`
# resolve a `kind: "string"` argument and nothing else, which is their own rule.
# A body capture reading a parameter no longer fails, and that is not a change to
# this set either — it is `capture_resolved`'s `resolved_to`, which asks what the
# capture PRODUCED rather than what kind it read.
_UNREAD_KINDS = ("unresolved", "field", "parameter", "concat")


def channel_of(argument: dict[str, Any] | None) -> tuple[None, str | None, str]:
    """`url_of`'s counterpart for a DESTINATION capture (D02 §2's
    `channel_arg`) — a topic, a queue, a subscription. The grammar makes
    `channel_arg` an alias of `url_arg`, but the reader must not be shared:
    a destination is an opaque expression the broker resolves, not a URL
    with an authority to split off. SQS's canonical destination is a full
    queue URL (`https://sqs.us-east-1.amazonaws.com/123456789012/my-queue`),
    and `url_of` would split it into a fabricated `peer` plus a truncated
    `path` — recording a destination that could never be sent to, and
    asserting a peer no messaging fact ever carried. So the whole literal is
    the `path`, verbatim, and `peer` is unconditionally None (D02 §3:
    messaging peers stay NULL).

    Anything the scanner could not read as a string literal is the same
    honest answer `url_of` gives: path NULL, `unresolved` — the call was
    made, only its destination is unread."""
    if (
        argument is not None
        and argument.get("kind") == "string"
        and isinstance(argument.get("value"), str)
    ):
        return None, str(argument["value"]), "resolved"
    return None, None, "unresolved"


def channel_of_answer(answer: "Answer | None") -> tuple[None, str | None, str]:
    """`channel_of`, for a slot the backward value walk answered (spec 2026-09-22 §1b,
    Task 7's migration). Same tuple, same `peer` rule, same honest `unresolved`.

    **A `string` literal is a destination, and so is a value the deployment sets, read by its
    key** (`${orders.topic}`, `${ENV}-orders`; approved 2026-12-28, D3): published whole, as
    `url_of_answer` publishes an address read so and as a listener's own `${key}` is. The
    refusals are the point:

    * a `symbol` literal is a DECLARATION reference (`literal_kind`'s fourth member, ruled
      T-3), and writing `com/acme/OrderWorker#` into `path` publishes a symbol as an
      address — a fabrication at `resolved`, which is the one failure spec §7 says this
      whole work risks. The walk carries the symbol precisely so a consumer can tell;
      this is the consumer telling.
    * an `expression` with a hole (`${ENV}-{x}`, `orders-{}`) is a template carried unfilled
      (§1b, §6 as amended). A broker resolves a destination it is GIVEN; a template is not
      one, and filling a hole is what §8.2 forbids.
    * `absent` — the code stating there is no value — is not a destination either. It is
      a resolved ANSWER and it stays distinguishable in the walk's own vocabulary; what
      it is not is a channel anything can be addressed on.

    `int` and `bool` literals are refused by the same clause and need no argument of their
    own: `channel_of` has always read a destination as a string and nothing else.

    A slot the walk answered nothing for at all — a position the site does not have, which
    is what a catalog naming an argument past the call's own arity reads as — is `None`
    here and the same one-tuple unresolved answer.
    """
    if answer is None or not _names_a_channel(answer):
        return None, None, "unresolved"
    # An INEXACT answer is refused by the same clause a template is (spec 2026-10-21
    # merged values, §3b): a broker resolves a destination it is GIVEN, and a topic name
    # some call may have re-rendered is not one.
    if answer.inexact:
        return None, None, "unresolved"
    # A NARROWED answer is one of several names, the set complete: each is a row of its own at
    # `narrowed`, as `url_of_answer` publishes an address (approved 2026-12-28: a queue a
    # branch chose gives one row for each).
    return None, str(answer.value), "narrowed" if answer.narrowed else "resolved"


def _names_a_channel(answer: Answer) -> bool:
    """Whether `answer` is a whole name: a text, or the key of a value the deployment sets."""
    if answer.kind == EXPRESSION:
        text = str(answer.value)
        return carries_expression(text) and not holes(text)
    return answer.kind == LITERAL and answer.literal_kind == STRING


def array_elements(argument: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """The element arguments an `array`-kind slot carries (extractor
    capability 9.15's `elements`), or None for every other argument — the
    signal "this slot is not an array, read it as itself".

    ONE argument that happens to be an array, never N positional ones: the
    extractor deliberately does not unpack a varargs array, because unpacking
    would renumber every slot after it and make the call's own arity
    unreadable (`domain/facts.py`'s `array` kind). So the reading has to
    happen here, at the consumer, and this is the one place that decides a
    slot is one.

    **The `array` kind is the whole conjunct, and it is load-bearing.** An
    array the extractor could not read end to end never reaches this kind at
    all — it stays a bare `unresolved` (9.15's five rejection rules), so an
    `elements` list is always the array's COMPLETE contents and never a
    partial one. Reading `elements` off anything else would be reading a
    completeness claim the extractor did not make; an argument that is not an
    `array` therefore reads as itself, which is exactly what it is. The empty
    list is a real answer here rather than a missing one — a zero-length
    varargs call is a call — and stays distinct from the None above.
    """
    if argument is None or argument.get("kind") != "array":
        return None
    elements = argument.get("elements")
    return elements if isinstance(elements, list) else []


def expanded_arguments(arguments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`arguments` with every `array` slot replaced, in place, by its own
    elements — the shape a reader that wants VALUES rather than SLOTS needs.

    One level only, and that is the extractor's own bound rather than a
    choice made here: 9.15 never expands a nested array's elements, so an
    element that is itself an `array` carries no `elements` of its own and
    reads as the unreadable value it is.
    """
    expanded: list[dict[str, Any]] = []
    for argument in arguments:
        elements = array_elements(argument)
        expanded.extend([argument] if elements is None else elements)
    return expanded


def channels_of(argument: dict[str, Any] | None) -> list[tuple[None, str | None, str]]:
    """`channel_of` over a slot that may hold a whole ARRAY of destinations
    (2O Task 13) — a varargs registration call, where one argument names
    several destinations at once.

    `WebSocketHandlerRegistry.addHandler(handler, String... paths)` is the
    shipped case: the paths collapse into ONE `array` argument for a
    single-path call as much as for a multi-path one (measured, descriptor
    sweep R6, spring-websocket 6.1.6), so `channel_of` alone — which resolves
    a `string` kind and nothing else — answered `unresolved` for every call
    anyone could write. Each registered path is its own destination and so
    its own row, the way each `urlPatterns` entry already is.

    A slot that is NOT an array reads exactly as it did before: one tuple,
    `channel_of`'s own verbatim answer. An array reads through
    `all_string_channels`, so the partially-readable case degrades the same
    way `all_strings`' does — one tuple per readable element, plus one
    trailing unresolved tuple where any element could not be read, never one
    per failure.
    """
    elements = array_elements(argument)
    if elements is None:
        return [channel_of(argument)]
    return all_string_channels(elements)


def peer_of(argument: dict[str, Any] | None) -> tuple[str | None, str]:
    """`url_of`'s counterpart for an address that is NOT the wire identity.

    Some protocols name the operation somewhere other than the address: the
    identity is read off the payload or the declaration, and the address the
    call was sent to says only WHICH deployment answered it. For those, the
    address contributes exactly one column — `peer`, D01 §3's "outbound target
    hint … that the system tier later resolves against `participants`" — and
    the `path` it would otherwise have carried belongs to the identity
    instead.

    WHOLE, never split, and for `channel_of`'s reason restated: an address
    fed from configuration arrives as a `${...}` expression, which CP-2's
    split cannot touch at all (the authority half of an expression is not an
    authority), so splitting would answer one of the two shapes and silently
    drop the other. Whole also keeps two deployments on one host apart, which
    is the distinction a peer exists to draw. `resolved_peers` already reads a
    placeholder out of `peer` exactly as it does out of `path`, so an
    expression recorded here still resolves per environment.

    Anything the scanner could not read as a string literal is the same
    honest answer every other reader here gives: peer NULL, `unresolved`."""
    if (
        argument is not None
        and argument.get("kind") == "string"
        and isinstance(argument.get("value"), str)
    ):
        return str(argument["value"]), "resolved"
    return None, "unresolved"


def linked_channels(
    argument: dict[str, Any] | None,
    facts: CallFacts,
    forms: list[dict[str, Any]],
) -> list[tuple[None, str | None, str]]:
    """D02 §2h's `channel_via` (Task 7): some destinations are never a
    literal at the consuming call's own argument position at all —
    `session.createProducer(session.createQueue("raw-audit"))`'s `Queue`
    argument is itself another call's return value, and the topic lives on
    THAT call's own argument. Checkpoint-verified against the real fixture:
    the scanner's `unresolved` kind — never `instance` — is what a
    static/interface factory's return value reaches its consumer as (only a
    `NEW` names a concrete type; `MethodInsnNode` producers never do), so
    this follows `source` alone, regardless of the argument's own `kind`.

    `forms` are the catalog's declared `channel_via` entries — `{owner,
    method, arg}`, tried in turn; the first whose `owner`+`method` reach the
    argument's actual linked call site (`linked_constructor`'s generalised
    join, by owner symbol and method name rather than always `<init>`) wins
    — "matches at most one form", since a linked call is exactly one method
    and at most one form's owner+method can ever join it.

    `peer` is always None (`channel_of`'s own rule: a destination is opaque,
    never split into peer/path). `arg` an int reads that one position off
    the linked call's own arguments, verbatim, through `channel_of`. `arg`
    `"all_strings"` reads EVERY positional argument of the linked call as
    its own channel tuple — `List.of(a, b)` with <=10 elements binds
    FIXED-ARITY overloads (checkpoint ruling), so each element is its own
    literal argument, never an array to enumerate — one resolved tuple per
    string-kind element, plus one trailing `(None, None, "unresolved")`
    tuple if any element failed to resolve as a string. A genuinely varargs
    factory (`Arrays.asList`) hands over ONE array slot instead, and since
    extractor capability 9.15 that slot carries its own `elements`, which
    `all_string_channels` reads as those positional arguments — so the two
    spellings answer alike. *This paragraph used to end "the scanner never
    unpacks an array argument into its elements, so a varargs factory's own
    single unresolved argument reads as zero resolved elements plus this one
    trailing tuple". That was true until 9.15 and is what 2O Task 13
    changed; an array the extractor still cannot read end to end never
    reaches the `array` kind, and degrades exactly as that sentence said.*

    A form may also name an `arity` (A2 Task 8 fix round 1): the linked
    call must then carry exactly that many arguments. Owner and method alone
    cannot tell overloads apart, and the platform's URI type declares a
    one-string constructor beside four multi-argument ones whose argument 0
    is the SCHEME — without the arity a `url_via` form on `<init>` read
    `https` as an address. A form declaring none matches every overload, as
    before.

    An unlinked argument (no `source` at all), one whose source names no
    real call site, or a linked call none of the declared forms' owner+name
    (and arity, where declared) reaches, all give the same one-tuple honest
    answer `channel_of` gives an unreadable destination: peer/path both
    None, `unresolved`.

    An ARRAY argument walks its elements (Task 6 fix round 1, 2026-09-21):
    `setQueues(new Queue("a"), new Queue("b"))` is one varargs slot (9.15)
    whose elements each carry their own constructor's `source` while the
    array carries none — so the ladder runs per element, one destination
    each through the same forms, and an element no form reaches is its own
    `unresolved` tuple (never the whole array given up on, never one failure
    hiding a readable sibling).

    `argument` must be one that was never lifted out of a lambda body (no `caller` stamp,
    `sites_of`): its `source` is looked up among `facts.caller_call_sites` alone."""
    elements = array_elements(argument)
    if elements is not None:
        return [tuple_ for element in elements for tuple_ in linked_channels(element, facts, forms)]
    source = argument.get("source") if argument is not None else None
    if source is None:
        return [(None, None, "unresolved")]
    for form in forms:
        site = linked_constructor(
            form["owner"],
            source,
            facts,
            form["method"],
            arity=form.get("arity"),
            descriptor=form.get("descriptor"),
        )
        if site is not None:
            return _read_channels(site, form["arg"])
    return [(None, None, "unresolved")]


def valid_via_arity(form: object) -> bool:
    """Whether a via form's optional `arity` is well-formed: absent, or an
    int — the linked call's argument count `linked_constructor` compares.
    One helper for the three engines that validate a `channel_via`/`url_via`
    form (`single_call`, `interface_implementation`, `fluent`), because the
    rule is the reader's, not any engine's, and three copies of it would
    drift the day the reader's changes."""
    return not isinstance(form, dict) or "arity" not in form or isinstance(form["arity"], int)


def _read_channels(site: dict[str, Any], arg: int | str) -> list[tuple[None, str | None, str]]:
    """The channel-shaped tuples a linked call site's own arguments read as
    (`channel_via`): a declared int position, verbatim through `channel_of`,
    or every string-kind positional argument at once (`"all_strings"`)."""
    site_arguments = site.get("arguments") or []
    if isinstance(arg, int):
        # `channels_of`, not `channel_of`: the declared position may be a
        # VARARGS slot — `ContainerProperties(String... topics)`, one `array`
        # argument (9.15), one destination per element (spec 2026-09-21 §3c) —
        # and a slot that is not an array reads exactly as it always did.
        return channels_of(arg_at(site_arguments, arg))
    return all_string_channels(site_arguments)


def all_string_channels(
    arguments: list[dict[str, Any]],
) -> list[tuple[None, str | None, str]]:
    """`all_strings`: one resolved tuple per string-kind positional
    argument, in call order, plus one trailing unresolved tuple if any
    positional argument failed to resolve as a string — never one unresolved
    tuple per failed element (D02 §2's unresolved-is-an-answer stays one
    honest fact, not a guess at how many elements were behind it) — and
    never zero rows for a call with no arguments at all, the same
    never-silently-drop-the-row discipline every other capture here keeps.

    A VARARGS call reads its one array slot's elements as those positional
    arguments (2O Task 13, `expanded_arguments`). `Arrays.asList("t1",
    "t2")` is a genuine varargs call — one `anewarray` argument in bytecode,
    disassembled from a real probe, never several positional ones — so
    before extractor capability 9.15 it contributed a single unreadable slot
    and this reader answered one trailing unresolved tuple for the whole
    call. `List.of` with <=10 elements binds a FIXED-ARITY overload and has
    always arrived as positional literals, so it is untouched by the
    expansion: the two spellings of one topic list now answer alike.

    Positional means written without a keyword (design 2026-11-06-reading-decorators §3a): a
    keyword argument (`help="…"`) is no element of the list, and a `*` value is one that
    cannot be read. A JVM argument has no keyword, so every one is positional, as before."""
    entries = expanded_arguments(
        [argument for argument in arguments if argument.get("keyword") in (None, "*")]
    )
    resolved: list[tuple[None, str | None, str]] = [
        (None, str(entry["value"]), "resolved")
        for entry in entries
        if entry.get("kind") == "string" and isinstance(entry.get("value"), str)
    ]
    if resolved and len(resolved) == len(entries):
        return resolved
    return [*resolved, (None, None, "unresolved")]


# Where a capture was read — `(caller, ordinal, slot)`, stamped by `captured_at`, which
# says why the walk needs all three. Spelled with no `\x00` prefix because unlike
# `CONTINUE` below it is not a pseudo-field of `captures`: it rides on one ARGUMENT, in
# the same namespace as the scanner's own keys, which is why the name is unmistakable.
CAPTURED_AT = "captured_at"


class _Reads(Protocol):
    """What reading one captured argument needs — the walk's own context on the bean hop
    (`_literal_of`), and the chain consumer's when it reads an end's captures. Read-only:
    both are frozen dataclasses."""

    @property
    def facts(self) -> CallFacts: ...

    @property
    def field_sources(self) -> FieldFacts | None: ...

    @property
    def values(self) -> "ValueIndex | None": ...


def address_read(argument: dict[str, Any] | None, context: _Reads) -> dict[str, Any] | None:
    """One address-position argument as it should be READ (2F design §4): a
    `field`-kind argument — or a getter's own result — that the field ladder
    can name a configuration expression for is replaced by that expression as
    a string literal BEFORE any existing resolution path sees it, so an
    imperatively-fed address behaves downstream exactly as a written one. The
    caller handed to the ladder's parameter rung is the one the argument
    carries (`own_method`) — the method whose signature the index is an
    index into — never the chain's, which a lambda body's capture is not."""
    if isinstance(argument, dict) and argument.get("kind") == "array":
        # A varargs slot is one `array` argument (9.15), one destination per
        # element (spec 2026-09-21 §3c) — and each element is an address in
        # its own right, so each takes the ladder: `inboundAdapter(cf,
        # this.valueQueue)` is a field-fed queue exactly as `uri(this.url)`
        # is a field-fed address. The array itself names no expression, so
        # before this every varargs registration fed from configuration read
        # `unresolved` element by element.
        return {
            **argument,
            "elements": [
                address_read(element, context) for element in argument.get("elements") or []
            ],
        }
    caller = argument.get("caller") if isinstance(argument, dict) else None
    return address_argument(argument, context.field_sources, context.facts, caller)


def walked_channels(
    argument: dict[str, Any] | None,
    context: _Reads,
    forms: Sequence[dict[str, Any]] = (),
    within: Path | None = None,
) -> Sequence[tuple[str | None, str | None, str]] | None:
    """One channel capture's destinations, resolved by the backward walk (Task 9).

    `None` where the walk cannot be asked rather than where it answers nothing, and the
    difference is the whole contract: a caller must be able to fall back to the literal
    read it already has. So `None` means this catalog declares no hop (no index was built),
    or the capture carries no `captured_at` provenance, or the site it names is not one
    this workspace holds. An empty answer from the walk itself is NOT `None` — it is an
    answer, and `resolve_site` returning no binding means no path answered, which the
    caller publishes as one unresolved tuple exactly as the old ladder did.

    **One tuple per distinct destination, not one per path** (§1c), the same reasoning
    `single_call` and `interface_implementation` state: several paths routinely agree about
    this one slot, and keeping them apart would mint a second row for one registration.

    `within` is `walked_with`'s.
    """
    # The provenance, the index and the site are all checked by `walked_with`, which
    # does the walk; what is decided HERE is only which identities it may consult.
    if not isinstance(argument, dict):
        return None
    # **The identities are THIS ROW's declared producers, not the whole table**, and that
    # is load-bearing rather than cautious. `linked_channels` followed a `source` only to a
    # call whose owner AND method a declared form named; handed `catalog.value_model`
    # instead, the walk follows any producer ANY catalog declared, and a row then publishes
    # a destination its own form never reached. Two shipped guards say so —
    # `fluent.url-via-follows-only-a-declared-call` SURVIVED its mutation, and
    # `test_an_element_no_declared_form_reaches_is_unresolved_on_its_own` failed — so this
    # is measured rather than argued.
    #
    # `single_call` could take the shared table because Task 8 gave it a TYPE GATE: its
    # rows declare a descriptor, so a producer whose return type cannot be the declared
    # parameter type is refused. `fluent`'s rows here carry no descriptor (22 of its 29 hop
    # rows do not), so that gate cannot govern them and the row's own declaration is what
    # remains. §1e is the reading: the walk answers what a value is, the catalog says which
    # producer means the destination.
    # `descriptor` and `arity` travel too, and dropping them was a real regression caught
    # by `test_a_sibling_constructor_with_a_string_at_the_same_position_is_not_the_topic`:
    # a form's descriptor is what tells one overload from its siblings, so an entry without
    # it matches an overload whose argument 0 is something else entirely.
    identities = [
        {
            "owner": form["owner"],
            "method": form["method"],
            "arg": form["arg"],
            **({"descriptor": form["descriptor"]} if "descriptor" in form else {}),
            **({"arity": form["arity"]} if "arity" in form else {}),
        }
        for form in forms
        if isinstance(form, dict) and {"owner", "method", "arg"} <= set(form)
    ]
    if not identities:
        return None
    return walked_with(argument, context.values, identities, within=within)


def walked_with(
    argument: dict[str, Any],
    values: "ValueIndex | None",
    identities: Sequence[dict[str, Any]],
    reader: "Callable[[Answer | None], tuple[str | None, str | None, str]]" = channel_of_answer,
    branches: bool = True,
    within: Path | None = None,
) -> Sequence[tuple[str | None, str | None, str]] | None:
    """`walked_channels`' walk, with the identity list decided by the caller.

    `reader` turns one answer into `(peer, address, resolution)`. A CHANNEL is read with
    `channel_of_answer`, which refuses a template — a broker needs a whole destination — and
    an HTTP address with `url_of_answer`, which publishes the half it read (`OI-144`). The
    default keeps every existing caller reading channels, which is what they all are.

    Split out so that **an EMPTY list is reachable deliberately**, which is not the same
    thing as the refusal above it. That refusal exists because handing the walk
    `catalog.value_model` would let a row publish a destination its own form never
    reached, and two shipped guards measure it. An empty list has the OPPOSITE effect: no
    `identified_by` entry is consulted at all, so the walk can only answer values it
    reaches over plain value edges and can never conclude "this producer MEANS the
    destination". That is why the assembled-address caller may ask without declaring a
    hop.

    `branches` is `resolve_site`'s: False reads a branch between literals as the walk did
    before ruling 7.

    `within` is the path a chain walked back across methods took (`chain_context.ChainEnd.path`,
    ruling 5, spec 2026-10-30): the argument is read as a further step of that path
    (`resolve_positions`), so a helper's parameter is the argument at the call the chain
    came through, never every caller the helper has. None reads every path, as before.
    """
    if values is None:
        return None
    captured = argument.get(CAPTURED_AT)
    if captured is None:
        return None
    caller, ordinal, slot = captured
    site = values.calls.sites.get((str(caller), int(str(ordinal))))
    if site is None:
        return None
    if within is not None:
        answers = [
            answered.get("value")
            for answered in resolve_positions(
                values,
                {"value": (site, slot)},
                identities,
                within,
                branches,
            )
        ]
    else:
        answers = [
            binding.slots.get(slot) for binding in resolve_site(values, site, identities, branches)
        ]
    walked = list(dict.fromkeys(reader(answer) for answer in answers))
    return walked or [(None, None, "unresolved")]


def string_value(argument: dict[str, Any] | None) -> str | None:
    """A captured argument's own string literal, or None for anything else —
    `url_of`'s own test, needed on its own here because composition works on
    the two halves' TEXT before either is read as an address. "Anything
    else" includes the catalog's own literal spellings (`none`, `{bean_via:
    …}`) and both poisons, none of which is a `string` argument."""
    if (
        isinstance(argument, dict)
        and argument.get("kind") == "string"
        and isinstance(argument.get("value"), str)
    ):
        return str(argument["value"])
    return None
