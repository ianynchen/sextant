"""Reads the arguments a call writes."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.value_index import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.engines.single_call.catalog_words import (
    DESCRIPTOR,
    LAMBDA_ARG,
    LAMBDA_STEPS,
    METHOD_CASE,
)
from sextant.application.resolve.shapes.arguments import arg_at
from sextant.application.resolve.shapes.call_facts import CallFacts, linked_constructor
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.domain.symbols import (
    bare_descriptor,
    descriptor_parameter_types,
    member_name,
    returned_type,
)


def lambda_arguments(
    method: dict[str, Any],
    arguments: list[dict[str, Any]],
    bare_callers: dict[str, set[str]],
    by_caller: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """The destination and payload read from inside a builder lambda, and the
    SYMBOL of the frame they belong to.

    `sqsTemplate.send(to -> to.queue("shipments-lambda").payload(event))` derived
    an outbound SQS row with NO destination until W57 — `path` NULL,
    `resolution: unresolved` — and the queue name was a string literal sitting in
    the lambda's own synthetic method the whole time.

    **This is reading, not guessing**, which is the objection the earlier
    behaviour was written against — the fixture's own comment called the empty row
    "an honest unresolved row, not a fabricated `shipments-lambda` path". The
    lambda is ONE argument of ONE call and the fact stream names the synthetic
    method it compiled to, so there is no ambiguity about whose builder this is.

    **Three conjuncts keep it reading, and W57's review found the first version
    carried only one of them.** A site in the body is read when its OWNER is one
    the step declares, its NAME is the step's, and its receiver is a value the
    body itself produced. Name alone was not enough: measured on the shipped
    catalog, a body containing `metricsRecorder.queue("internal-metrics")` beside
    `to.payload(event)` published `internal-metrics` as an SQS queue at
    `resolved`, and so did a `queue(...)` on a receiver handed in from outside.
    `chain_captures._captures_of_body` — the precedent these docstrings cite — gates on
    all three, and this now matches it.

    **One hop, and no chain walking.** Unlike `fluent`, this does not link sites
    by `result → receiver` into a chain: a `single_call` row reads declared
    POSITIONS off named methods, and that is what happens here, one step per name.
    A lambda reached from inside a lambda is not followed, for the same reason
    `fluent` stops at one hop — each hop is a place the argument could belong to
    something else.

    **Two sites matching one step is LAST-WINS, and that is a decision.** A
    builder's own semantics are last-wins for straight-line code, which is what a
    lambda body almost always is. A body that sets a destination in both arms of a
    branch would publish the second arm as fact; that shape is not in any corpus
    here and the honest alternative — refusing both — would lose the ordinary case
    to protect against one nobody has seen. Stated rather than left to be found.

    Returns `(None, None, None)` for anything it cannot read: an argument that is
    not a lambda, a body the facts do not carry (the method compiled into a
    container this scan never saw), a bare name two callers share, or a body
    naming none of the declared steps. The row then derives exactly what it
    derived before the key existed, which is an honest unresolved row.
    """
    argument = arg_at(arguments, method[LAMBDA_ARG])
    if argument is None or argument.get("kind") != "lambda":
        return None, None, None
    symbol = argument.get("symbol")
    if symbol is None:
        return None, None, None
    # A call argument's `symbol` carries no module coordinates and `call_sites.caller`
    # does (D00 §5a), so the join is on the bare descriptor — the detail
    # `chain_captures._captures_of_body` records as the one that costs a cycle if missed. Where
    # two full callers share a bare name the body is NOT read: a merged frame would let
    # another module's literal answer for this one.
    callers = bare_callers.get(bare_descriptor(str(symbol)), set())
    if len(callers) != 1:
        return None, None, None
    caller = next(iter(callers))
    sites = by_caller.get(caller, [])
    steps = {str(step["method"]): step for step in method[LAMBDA_STEPS]}
    # Every value this body made, and the ONE it was handed. The builder a lambda
    # configures is its own PARAMETER — `to` in `to -> to.queue(…)` — so the first
    # call on it has a receiver the body never produced, and a rule admitting only
    # produced receivers would reject exactly the call that carries the
    # destination. A rule admitting any unproduced receiver would be no rule at
    # all, so: at most ONE unproduced receiver is the seed, and two mean two
    # builders in one body, which this does not guess between.
    produced = {site["result"] for site in sites if site["result"] is not None}
    owned = [
        site
        for site in sites
        if (step := steps.get(str(site["name"]))) is not None
        and str(site["owner"]) in step["owners"]
    ]
    seeds = {
        site["receiver"]
        for site in owned
        if site["receiver"] is not None and site["receiver"] not in produced
    }
    if len(seeds) > 1:
        return None, None, None
    reachable = produced | seeds
    url_argument: dict[str, Any] | None = None
    body_argument: dict[str, Any] | None = None
    for site in owned:
        step = steps[str(site["name"])]
        if site["receiver"] is not None and site["receiver"] not in reachable:
            continue
        if "channel_arg" in step:
            url_argument = first_written(site["arguments"], step["channel_arg"])
        if "body_arg" in step:
            body_argument = arg_at(site["arguments"], step["body_arg"])
    return url_argument, body_argument, caller


def wrappers_of(
    catalog: Catalog,
) -> tuple[dict[str, int], dict[str, list[tuple[str | None, int, int | str]]]]:
    """The two wrapper lookups, read from the HOISTED identity table rather than from the
    raw `call_wrappers` / `record_wrappers` keys (Task 8 step 2b).

    **Why it has to move before Task 10 and not with it.** Task 10 deletes those keys and
    makes the loader refuse them, and its own Step 4 asserts that no row moves — which
    only holds if the reader already gets the same answer from somewhere else. Read from
    `matches`, both lookups would come back empty the moment the keys went, and every row
    the wrapper path publishes would vanish: movement in the direction §8 says a reader
    cannot detect. MEASURED by disabling this function: 8 endpoint rows and 1 shape row on
    `orders-service` depend on it.

    **The ROLES are what tell the two kinds apart**, so nothing has to remember which key
    an entry came from. `_constructor_identities` hoists one entry per declared
    `<name>_ctor_arg`, each carrying its role, so a constructor with BOTH a `channel` and
    a `payload` role is what `record_wrappers` declared, and one carrying `payload` alone
    is what `call_wrappers` did. That is the same distinction the two keys drew, recovered
    from the data rather than from its declaration site.

    Grouped by `(owner, descriptor)` in the table's own order, because the consuming rule
    is first-match-wins on the descriptor (CP-34): one type declares several constructors
    that disagree about where the payload is, and an entry declaring no descriptor matches
    any. `dict` preserves insertion order and the hoist preserves declaration order, so
    two runs over one catalog build one list (NFR-1).
    """
    grouped: dict[tuple[str, str | None], dict[str, int | str]] = {}
    for entry in catalog.value_model:
        role = entry.get("role")  # the key `_constructor_identities` hoists it under
        owner = entry.get("owner")
        if role is None or owner is None or entry.get("method") != "<init>":
            continue
        grouped.setdefault((str(owner), entry.get("descriptor")), {})[str(role)] = entry["arg"]
    call_wrappers: dict[str, int] = {}
    records: dict[str, list[tuple[str | None, int, int | str]]] = {}
    for (owner, descriptor), roles in grouped.items():
        channel, payload = roles.get("channel"), roles.get("payload")
        if payload is None:
            continue
        if channel is None:
            # A payload with no channel beside it is `call_wrappers`' shape, keyed by type
            # alone as that lookup always has been — it declares no descriptor. An INT
            # only: `call_wrappers`' own grammar is a position, and the `last` rule belongs
            # to `record_wrappers`' descriptor discrimination, which always declares a
            # channel beside it and so cannot reach this arm.
            if isinstance(payload, int):
                call_wrappers.setdefault(owner, payload)
        elif isinstance(channel, int):
            records.setdefault(owner, []).append((descriptor, channel, payload))
    return call_wrappers, records


def _conforms(got: str, want: str, conformance: list[dict[str, Any]]) -> bool:
    """Whether a value of type `got` may stand where `want` is declared.

    Equality first, then the declared conformance table, walked TRANSITIVELY so a chain
    (`List` -> `Collection` via whatever the platform puts between them) is one fact per
    link rather than one per pair. Nothing is inferred: a pair neither equal nor reachable
    through declared links is refused, and `tests/architecture` fails on any pair the
    table cannot decide, so a refusal here is a table that needs an entry and never a
    silent miss.
    """
    if got == want:
        return True
    # The table declares dotted names (a catalog author's spelling); both sides here are
    # SCIP symbols. Converted at the edge, once per call, so the comparison never
    # straddles two spellings (§0a).
    links = [
        (catalog_symbol(entry["subtype"]), catalog_symbol(entry["supertype"]))
        for entry in conformance
    ]
    reach = {got}
    frontier = [got]
    while frontier:
        current = frontier.pop()
        for subtype, supertype in links:
            if subtype == current and supertype not in reach:
                if supertype == want:
                    return True
                reach.add(supertype)
                frontier.append(supertype)
    return False


def written_slot(site: Mapping[str, Any], reference: Any) -> int | None:
    """The written argument a catalog's `*_arg` reference names at `site`, the index the walk's
    slots are keyed by (`value_index.argument_slot`: a position counts positional arguments, a
    keyword form is read by name), or None where the call writes none or an unpacked value may
    be it."""
    if reference is None:
        return None
    arguments = site["arguments"] or []
    written = _first_written_reference(arguments, reference, argument_slot)
    if written is None:
        return None
    slot = argument_slot(arguments, written)
    return None if slot is None or slot == UNPACKED_SLOT else slot


def producer_conforms(
    argument: dict[str, Any] | None,
    method: dict[str, Any],
    caller_sites: "Sequence[dict[str, Any]]",
    catalog: Catalog,
) -> bool:
    """Whether the call that produced this argument could have produced a value of the
    type the row declares at its destination position (§8.1's language rule).

    Both types are compared as SCIP symbols: `descriptor_parameter_types` answers in
    dotted form and `returned_type` in symbol form, so the declared type and the table's
    own entries are converted once rather than compared across two spellings.

    True wherever the question does not arise — no argument, no `source` naming a
    producing call, no declared `descriptor` to read a parameter type from, no producing
    site in this caller, or a producer whose descriptor returns nothing readable.
    **That default is deliberate and it is §8's direction**: refusing on absent evidence
    would exclude a destination on inference and leave no row for a reader to notice,
    where allowing it leaves the walk to answer exactly as it did before this gate.
    """
    if not isinstance(argument, dict):
        return True
    source = argument.get("source")
    descriptor = method.get("descriptor")
    slot = method.get("url_arg", method.get("channel_arg"))
    if source is None or not descriptor or slot is None:
        return True
    declared = descriptor_parameter_types(str(descriptor))
    # `slot` is compared with the DESCRIPTOR's parameter positions, not with a written
    # argument: a positional reference is that position on the JVM, whose arguments are
    # positional slot for slot. A keyword form names no position in a descriptor, so it
    # refuses nothing here.
    if not isinstance(slot, int) or slot >= len(declared):
        return True
    producer = next(
        (site for site in caller_sites if site.get("result") == source),
        None,
    )
    if producer is None or not producer.get(DESCRIPTOR):
        return True
    returned = returned_type(str(producer[DESCRIPTOR]))
    if returned is None:
        return True
    return _conforms(returned, catalog_symbol(declared[slot]), catalog.type_model)


def record_arguments(
    record: dict[str, Any] | None,
    record_wrapper_args: dict[str, list[tuple[str | None, int, int | str]]],
    facts: CallFacts,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """A `record_arg` row's channel and payload arguments (D02 §2's
    `record_wrappers`, Task 7): the record argument's own linked
    constructor — the same one-hop `contracts.linked_constructor` already
    gives `call_wrappers` — read at the catalog's declared
    `channel_ctor_arg`/`payload_ctor_arg` positions, `"last"` meaning the
    constructor's own final argument. Returns the two raw argument dicts,
    fed straight back into `url_of`/`argument_descriptor` exactly as a
    direct `url_arg`/`body_arg` row's own arguments are — the record path
    invents no second resolution rule.

    `(None, None)` wherever the chain breaks: the record itself was not
    captured as a constructed `instance`, its type names no
    `record_wrappers` entry, or no `<init>` call site in this same caller
    links to it. Each of these is I1's declared-capture failure, not a
    crash — the caller derives the row regardless, `resolution:
    unresolved`.

    The payload position is also None whenever it resolves to the SAME ctor
    slot `channel_ctor_arg` already claims — a 1-arg linked constructor with
    `channel_ctor_arg: 0` and `payload_ctor_arg: "last"` is exactly this
    collision (Task 7 review, MAJOR). Reporting the topic string back as
    the payload would be silently wrong rather than an honest capture
    failure; the channel argument itself is untouched by this guard, so
    `path` still carries whatever it read (I1: only the declared payload
    capture failed).

    **The entry is chosen AFTER the constructor is found, by descriptor** (CP-34): a type
    declares several constructors and they need not agree about where the payload is, so
    the catalog may declare one entry per overload. First match wins, and an entry
    declaring no `descriptor` matches any — the rule `_matching_row` and `linked_channels`
    already use. A linked constructor no entry matches is the same honest `(None, None)`
    as a type naming no entry at all: an overload nobody measured derives nothing rather
    than being read through a rule written for a different one."""
    if record is None or record.get("kind") != "instance" or record.get("symbol") is None:
        return None, None
    symbol = str(record["symbol"])
    entries = record_wrapper_args.get(symbol)
    if not entries:
        return None, None
    constructor = linked_constructor(symbol, record.get("source"), facts)
    if constructor is None:
        return None, None
    wrapper = next(
        (
            entry
            for entry in entries
            if entry[0] is None or entry[0] == str(constructor.get("descriptor"))
        ),
        None,
    )
    if wrapper is None:
        return None, None
    _, channel_ctor_arg, payload_ctor_arg = wrapper
    ctor_arguments = constructor.get("arguments") or []
    channel_argument = arg_at(ctor_arguments, channel_ctor_arg)
    if isinstance(payload_ctor_arg, int):
        payload_index: int | None = payload_ctor_arg
    else:
        payload_index = len(ctor_arguments) - 1 if ctor_arguments else None
    if payload_index is None or payload_index == channel_ctor_arg:
        payload_argument = None
    else:
        payload_argument = arg_at(ctor_arguments, payload_index)
    return channel_argument, payload_argument


def verb_from_answer(answer: Any, case: Any = None) -> str | None:
    """The verb a walked binding holds at the `method_arg` slot: an `enum` constant the
    walk carried as a `symbol` literal (`org/springframework/http/HttpMethod#POST.` reads
    as `POST`, exactly as `verb_declared_at` reads the same symbol off a call-site argument), or a
    string literal written as the row's `method_case` says. None for anything else — a verb
    the walk could not reach stays NULL, as it always has."""
    if answer is None or answer.kind != "literal":
        return None
    if answer.literal_kind == "string":
        return _cased(str(answer.value), case)
    if answer.literal_kind != "symbol":
        return None
    return member_name(str(answer.value))


def _cased(verb: str, case: Any) -> str:
    """A verb the code states as text, as the library sends it (`method_case`)."""
    return verb.upper() if case == "upper" else verb


def verb_declared_at(method: dict[str, Any], arguments: list[dict[str, Any]]) -> str | None:
    """D02 §2's two ways a `methods` row states the verb: `http_method` is a
    literal the catalog already knows (`postForObject` is always a POST, so
    the catalog states it once); `method_arg` is a position the call site
    carries instead (`exchange`'s verb is its own `HttpMethod` argument, an
    `enum`-kind entry) — the tail of the constant's symbol, after `#` and its
    trailing `.` (checkpoint-verified against the real emitted grammar:
    `org/springframework/http/HttpMethod#POST.` reads as `POST`).

    None where the declared `method_arg` slot holds anything else — a verb
    passed in as a parameter, the compiler's `unresolved`. The caller keeps
    the row with `method` NULL and `resolution: unresolved` (I2)."""
    literal = method.get("http_method")
    if literal is not None:
        return str(literal)
    arg = arg_at(arguments, method.get("method_arg"))
    if arg is not None and arg.get("kind") == "string" and isinstance(arg.get("value"), str):
        # A verb the code states as text (plan 3 ruling R10), as the library sends it.
        return _cased(str(arg["value"]), method.get(METHOD_CASE))
    if arg is None or arg.get("kind") != "enum" or not arg.get("symbol"):
        return None
    return member_name(str(arg["symbol"]))


def _first_written_reference(arguments: list[dict[str, Any]], slots: Any, read: Any) -> Any:
    """The first reference of a LIST of slots the call writes, in the library's own precedence
    (plan 3 ruling R11; `channel_arg` takes the same list, ruled 2026-12-02), or a single
    reference as it stands. `read` says what written means (`arg_at`, `argument_slot`)."""
    if not isinstance(slots, list):
        return slots
    return next((slot for slot in slots if read(arguments, slot) is not None), None)


def first_written(arguments: list[dict[str, Any]], slots: Any) -> dict[str, Any] | None:
    """The argument the first written slot names, or None where the call writes none."""
    return arg_at(arguments, _first_written_reference(arguments, slots, arg_at))


def body_of(arguments: list[dict[str, Any]], declared: Any) -> tuple[dict[str, Any] | None, bool]:
    """The body a row's `body_arg` reads, and whether the call declares one (ruling I1's
    `declared`).

    A position (the JVM's form) is declared whenever the row names it. A keyword form, or a
    LIST of them in the library's own precedence (plan 3 ruling R11: requests sends `files`,
    else `data`, else `json`), names arguments a call may leave out: the first the call
    writes is the body, and a call writing none of them sends NO body — it is not a body the
    reader failed to read, so the row is not marked down for it."""
    if declared is None:
        return None, False
    if isinstance(declared, list):
        found = first_written(arguments, declared)
        return found, found is not None
    found = arg_at(arguments, declared)
    if isinstance(declared, dict) and found is None:
        return None, False
    return found, True
