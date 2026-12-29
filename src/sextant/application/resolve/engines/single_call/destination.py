"""Decides where a matched call sends its payload."""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any, cast

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import EACH_ARGUMENT, ON_RECEIVER
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.single_call.arguments import (
    producer_conforms,
    verb_from_answer,
    written_slot,
)
from sextant.application.resolve.engines.single_call.context import (
    Destinations,
    IdentityFacts,
    Matched,
    SingleCallRun,
)
from sextant.application.resolve.engines.single_call.words import (
    DefaultAddress,
    MethodRow,
    TypeIdentity,
)
from sextant.application.resolve.shapes.arguments import (
    Written,
    arg_at,
    array_elements,
    carries_expression,
    channel_of,
    channel_of_answer,
    channels_of,
    peer_of,
)
from sextant.application.resolve.shapes.call_facts import (
    PARAMETER_KIND,
    CallFacts,
    FieldFacts,
    parameter_index,
)
from sextant.application.resolve.shapes.call_urls import url_of, url_of_answer, with_authority
from sextant.application.resolve.shapes.client_base import against_client_base
from sextant.application.resolve.shapes.client_base_key import CLIENT_IS_RECEIVER, ClientBase
from sextant.application.resolve.shapes.field_ladder import address_argument
from sextant.application.resolve.shapes.mount_places import weaker
from sextant.application.resolve.values import RECEIVER, resolve_site, shared_index
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import bare_descriptor, owner_of

# D00 §5's argument kind for a string the code ASSEMBLES — javac's
# `makeConcatWithConstants` recipe, read by the extractor into `pieces` and a
# template. `fluent` spells it once too; the two are the same word from the same
# extractor capability.
_CONCAT = "concat"

# D00 §5's argument kind for a value read out of a named mutable location, which the walk
# calls a BINDING and §5a is careful not to name after one language's word for it. Its value
# is reached by the sixth edge.
_FIELD = "field"
_UNRESOLVED = "unresolved"
# D00 §5's argument kind for a value with several producers; one whose candidates carry the
# Python tests they are chosen under (`candidates[].guards`) is read by the walk per candidate.
_MERGE = "merge"


def _channel_declared(method: MethodRow) -> bool:
    """Whether this row's destination is a CHANNEL — an opaque identity kept
    whole — rather than a URL for CP-2's peer/path split.

    Asks the `lambda_steps` too, because a row reading its destination inside a
    lambda declares `channel_arg` on the STEP and not on itself. Reading it with
    `url_of` instead would turn an SQS queue name into a fabricated peer plus a
    truncated path, which is the mistake the alias exists to prevent.
    """
    return method.channel_arg is not None or any(
        step.channel_arg is not None for step in method.lambda_steps
    )


_NO_ADDRESS = (None, None, str(Resolution.UNRESOLVED))
# `partial` is a text with a host read in part (`http://h:80{path}`), never an empty one.
_EMPTY_TEXTS = (
    (None, "", str(Resolution.RESOLVED)),
    (None, "", str(Resolution.NARROWED)),
)


def sent_to(
    destination: tuple[str | None, str | None, str],
    site: dict[str, Any],
    method: MethodRow,
    declared: ClientBase | None,
    resolve: Resolve,
    inexact: bool = False,
) -> tuple[str | None, str | None, str]:
    """Where a call whose catalog declares `client_base` sends `destination`, the address
    its own position states (spec 2026-10-26 §3g items 2 and 4).

    Only an address read in full and naming no peer moves —
    `fluent.addresses._against_client_base`'s rule, and the decision is the same shared one
    (`shapes.client_base.against_client_base`):
    an absolute address is the whole address, a relative one joins the base of the client at
    `client_arg` — stamped where it was read, as the reader asks — under the row's
    `request_url`, and where no base is read or the join declines, the address is a path and
    not the URL called, kept at `unresolved`. A `partial` or `unresolved` address already
    says it was not read in full.

    **An address given in parts is never joined or assembled** (item 4): where any of the
    row's `address_parts` is given, Ktor sends to the host it is handed (CP-54 row 109), and
    no shipped rule puts a scheme, host, port and path together. The part read stays, at
    `unresolved`.

    **And a parts row's address is a PATH, never an address**: Ktor hands it to
    `setEncodedPath` and does not parse it (CP-54 rows 124-134), so it is read as the text
    the code states — `sse(path = "https://e/s")` is not an absolute URL, `//x/y` not an
    authority — and joined as segments (`against_client_base`'s `path_only`). A parts path
    the code does not state as text is never the whole address either: what was read of it
    stays, `unresolved`.

    The joined URL keeps the row's shape: whole in `path` for a `channel_arg` row (a
    WebSocket's), split into peer and path by CP-2 for a `url_arg` row (an SSE stream's)."""
    peer, path, resolution = destination
    arguments = site["arguments"] or []
    parts = method.address_parts
    path_only = parts is not None
    if parts is not None:
        # The text at the row's own position, never `destination`, which CP-2 may already
        # have split as if it were an address.
        stated = arg_at(arguments, method.address_arg)
        if not (
            isinstance(stated, dict)
            and stated.get("kind") == "string"
            and isinstance(stated.get("value"), str)
        ):
            if resolution != str(Resolution.RESOLVED):
                return destination
            return None, path, str(Resolution.UNRESOLVED)
        path = str(stated["value"])
        if carries_expression(path):
            return destination
        if any(_given(arg_at(arguments, position)) for position in parts):
            return None, path, str(Resolution.UNRESOLVED)
    elif (
        peer is not None
        or path is None
        # An address the walk read INEXACTLY (rule 9) that an exact read would have called
        # `resolved` (`_inexact_but_whole`) is joined, staying `partial`.
        or resolution
        not in (
            str(Resolution.RESOLVED),
            str(Resolution.PARTIAL) if inexact else None,
        )
        or carries_expression(path)
    ):
        return destination
    if declared is None:
        return destination if not path_only else (None, path, resolution)
    client: dict[str, Any] | None
    if declared.client_arg == CLIENT_IS_RECEIVER:
        # The client is the call's receiver (`client.get("/x")`); a call made on no value (a
        # module function) has no client, so a relative address it states joins nothing.
        client = (
            None
            if site.get("invoke_kind") == "static"
            else {"captured_at": (site["caller"], site["ordinal"], RECEIVER)}
        )
    else:
        slot = int(declared.client_arg)
        argument = arg_at(arguments, slot)
        client = (
            None
            if argument is None
            else {**argument, "captured_at": (site["caller"], site["ordinal"], slot)}
        )
    address, resolution = against_client_base(
        resolve,
        shared_index(resolve),
        client,
        declared,
        path,
        method.request_url,
        path_only,
    )
    if resolution == str(Resolution.RESOLVED) and not _channel_declared(method):
        peer, path, resolution = url_of({"kind": "string", "value": address})
    else:
        peer, path = None, address
    return peer, path, weaker(resolution, str(Resolution.PARTIAL)) if inexact else resolution


def _given(argument: dict[str, Any] | None) -> bool:
    """An address part the call hands over: present, and not the `null` a defaulted or
    explicitly absent part compiles to."""
    return argument is not None and argument.get("kind") != "null"


def identity_facts_of(workspace: Workspace) -> IdentityFacts:
    signatures: dict[str, dict[str, Any]] = {}
    for row in workspace.query("method_declarations"):
        signatures[str(row["symbol"])] = cast(dict[str, Any], row["signature"] or {})
    annotations: dict[tuple[str, str], dict[str, Any]] = {}
    for row in workspace.query("annotations"):
        # First use wins, in the query's own (target, annotation) order: a
        # target cannot carry one annotation twice, so this is a total key and
        # the `setdefault` only guards against a duplicated fact.
        annotations.setdefault(
            (bare_descriptor(str(row["target"])), str(row["annotation"])),
            json.loads(str(row["args"] or "{}")) or {},
        )
    return IdentityFacts(signatures=signatures, annotations=annotations)


def _argument_type_identity(
    arguments: list[dict[str, Any]],
    rule: TypeIdentity,
    caller: str,
    facts: IdentityFacts | None,
) -> tuple[str | None, str | None]:
    """Form 1's whole resolution: the wire identity a call's payload argument
    names, and the declared type it named it through.

    Four steps, each of which may honestly answer nothing:

    1. the argument at the declared position must be a BARE parameter
       reference (`parameter_index`) — a merged or computed value names no
       single declared type, and the checkpoint's own ruling is that this
       narrowness is the soundness rule;
    2. the caller's own declared signature gives that parameter's type;
    3. that type's own catalog-named annotation gives the name, and — where
       the rule asks for one — the scope;
    4. the two compose in the declared format.

    The type is returned even when the identity is not — but only once the
    catalog's own annotation has been FOUND on it. That is what makes the type
    a payload rather than merely the thing at a declared position: an
    annotated type whose attributes are absent is a payload nobody named, and
    describing its shape while leaving the operation unresolved is the honest
    pair. A type carrying no such annotation at all is not evidence of a
    payload, and the row describes nothing rather than describing whatever
    happened to sit there.

    NO DEFAULTS ARE SYNTHESISED FOR AN ABSENT ATTRIBUTE, and that is a
    decision rather than an omission (DR-6, and the checkpoint's item 5).
    A framework whose annotation defaults the name to something derived from
    the type, or the scope to whatever the surrounding schema declares, is
    stating that default somewhere these facts do not reach — the schema is
    not in the class file, and an attribute left at its default is simply
    absent from the bytecode (item 4). Deriving a plausible one would publish
    an operation nobody serves at `resolved`/`compiler`; the honest answer is
    an unresolved identity, and it is the answer this returns."""
    if facts is None:
        return None, None
    index = parameter_index(arg_at(arguments, rule.arg))
    if index is None:
        return None, None
    parameters = facts.signatures.get(caller, {}).get("parameters") or []
    if index >= len(parameters):
        return None, None
    # The DESCRIPTOR's symbol: this looks annotations up ON the named type, and a
    # type variable names no type. `<T extends OrderEvent> handle(T)` resolves
    # through `OrderEvent` — its erasure, a real type carrying real annotations —
    # where `T` resolves through nothing.
    symbol = parameters[index].get("erased_symbol") or (parameters[index].get("type") or {}).get(
        "symbol"
    )
    if not symbol:
        return None, None
    payload_type = bare_descriptor(str(symbol))
    # FIRST match, not a merge: a list is several spellings of ONE annotation
    # (§3.1), and merging two would invent a declaration nobody made.
    #
    # "At most one is ever written" is the ordinary case, not an invariant — a
    # half-migrated Boot 2-to-3 module can legally carry both
    # `@jakarta.xml.bind.annotation.XmlRootElement` and its `javax` spelling on
    # one type, with different `name`s. This takes the one the catalog lists
    # first, so the answer is deterministic and the catalog's order decides it.
    # Deliberate rather than accidental: the alternative is refusing the type
    # outright, which loses a readable operation over a shape that is itself a
    # migration artefact.
    args = next(
        (
            found
            for name in rule.annotations
            if (found := facts.annotations.get((payload_type, name))) is not None
        ),
        None,
    )
    if args is None:
        return None, None
    name = _attribute(args, rule.name_from)
    if name is None:
        return None, payload_type
    if rule.qualifier_from is None:
        return name, payload_type
    qualifier = _attribute(args, rule.qualifier_from)
    if qualifier is None:
        return None, payload_type
    return _composed(rule.format, qualifier, name), payload_type


def _composed(declared: str | None, qualifier: str, name: str) -> str | None:
    """The scope and the name joined in the DECLARED format — branching on the
    word rather than assuming today's only one, the same shape
    `derive_endpoints.sql` gives `$qualifier_format`.

    `_validate_identity` already refused any word outside `_IDENTITY_FORMATS`,
    so the fallthrough is unreachable today; it returns None rather than
    composing anyway, so a second word added to the set but not here derives no
    identity instead of silently deriving a `qname` one — an unresolved
    operation rather than a wrong address."""
    if declared == "qname":
        return "{" + qualifier + "}" + name
    return None


def _attribute(args: dict[str, Any], name: str) -> str | None:
    """One annotation attribute, read scalar-or-array — the Python mirror of
    `derive_endpoints.sql`'s own `coalesce(a.args -> n ->> 0, a.args ->> n)`,
    so a framework that arrays an attribute needs no second rule here either.
    None where the attribute is absent, which is the only shape a defaulted
    one can take (checkpoint item 4)."""
    value = args.get(name)
    if isinstance(value, list):
        return str(value[0]) if value else None
    return None if value is None else str(value)


def declaring_type(caller: str) -> str | None:
    """The type whose body makes a call — the scope form 2's lookup is
    confined to. None for a free function, which declares nothing to
    configure."""
    return owner_of(bare_descriptor(caller))


def configured_addresses_of(
    owners: tuple[str, ...],
    setup: DefaultAddress | None,
    call_sites: list[dict[str, Any]],
    by_caller: dict[str, list[dict[str, Any]]],
    field_sources: FieldFacts | None,
    supertypes: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any] | None]:
    """Form 2's answer for every type that configures one of these clients:
    the address argument its own calls to the declared setup method hand over,
    read through the field ladder exactly as an address written at a call site
    is.

    CONFINED TO THE DECLARING TYPE, and that boundary is the whole soundness
    argument. The facts carry no link from a call's receiver to the field
    holding it — a receiver is a value id, meaningless outside its own method
    (D00 §5) — so nothing can prove that THIS call's client is the one THAT
    setup call configured. What can be said is narrower and true: the type
    that makes the call also holds the client and configures it in its own
    body. A client configured in one class and used from another is outside
    this, honestly, and reads `unresolved`.

    AMBIGUITY REFUSES. A type whose setup calls hand over two different
    addresses, or one the ladder could not read at all, resolves to None — two
    candidate addresses are not an address, and picking either would publish a
    peer the code does not state. Empty for a catalog declaring no form 2."""
    if setup is None:
        return {}
    candidates: dict[str, set[str | None]] = {}
    for site in call_sites:
        if site["owner"] not in owners or site["name"] != setup.method:
            continue
        caller = str(site["caller"])
        declaring = declaring_type(caller)
        if declaring is None:
            continue
        # `referenced` is EMPTY here rather than the run's own accumulator: the
        # field ladder roots no payload, so nothing is ever appended, and
        # threading the shared list in would suggest this pass contributes to
        # shape order when it does not.
        facts = CallFacts(
            supertypes=supertypes, caller_call_sites=by_caller.get(caller, []), referenced=[]
        )
        argument = address_argument(
            arg_at(site["arguments"], setup.arg), field_sources, facts, caller
        )
        value = (
            str(argument["value"])
            if argument is not None
            and argument.get("kind") == "string"
            and isinstance(argument.get("value"), str)
            else None
        )
        candidates.setdefault(declaring, set()).add(value)
    return {
        declaring: (
            {"kind": "string", "value": next(iter(values))}
            if len(values) == 1 and None not in values
            else None
        )
        for declaring, values in candidates.items()
    }


def _paired_destination(
    head: tuple[str | None, str | None, str],
    tail_argument: dict[str, Any] | None,
    separator: str,
) -> tuple[str | None, str | None, str]:
    """One destination from the TWO captures a composite identity needs.

    Both halves must read, or the row is `unresolved` with no path at all —
    and that is the rule rather than a conservatism. Half of a composite
    identity is not a partial answer, it is a DIFFERENT destination: an
    exchange published without its routing key names everything bound to that
    exchange, and a routing key published without its exchange names whatever
    the default exchange routes it to. Either would be a confidently-wrong
    address at `resolved`/`compiler`, which is the one failure D02 §2's
    unresolved-is-an-answer exists to prevent.

    An EMPTY first half is the composite's own degenerate spelling, and the
    identity is then the second half alone — the framework mirroring §8.1
    rule 1 asks for, rather than the approximation `'' + separator + tail`
    would be. This holds as long as the protocols reaching here treat an empty
    first half as "the default routing", which AMQP's default exchange does;
    a protocol whose empty first half means something else needs its own rule
    here rather than this one widened.

    `peer` is unconditionally NULL, `channel_of`'s contract: a destination
    fragment is an opaque expression the broker resolves, never a URL with an
    authority to split off.
    """
    _, first, first_resolution = head
    _, second, second_resolution = channel_of(tail_argument)
    if first_resolution != "resolved" or second_resolution != "resolved":
        return None, None, "unresolved"
    if first == "":
        return None, second, "resolved"
    return None, f"{first}{separator}{second}", "resolved"


def _inexact_but_whole(answer: Any, read_answer: Any) -> bool:
    """Whether a walked url answer is inexact (rule 9) and would be `resolved` were it exact: a
    relative path whose every hole is a named one. The decision is the answer's own, never the
    path text's: an unread authority (`http://{host}/x`) leaves a clean path and an anonymous
    hole or `<host>` marker is no relative path, and none of those is joined to a client base."""
    return (
        answer is not None
        and bool(answer.inexact)
        and read_answer(replace(answer, inexact=False))[2] == str(Resolution.RESOLVED)
    )


def _is_narrowed(answer: Any) -> bool:
    """Whether a walked slot is one of several literals on a branch (ruling 7)."""
    return answer is not None and bool(answer.narrowed)


def _narrowed_if(
    address: tuple[str | None, str | None, str], narrowed: bool
) -> tuple[str | None, str | None, str]:
    """`address` at `narrowed` where its binding read a branch and it would otherwise say
    `resolved` (ruling 7): two verbs or two paths of which one runs are not THE row. A
    weaker word (`partial`, `unresolved`) already says less and stands."""
    peer, path, resolution = address
    if narrowed and resolution == str(Resolution.RESOLVED):
        return peer, path, str(Resolution.NARROWED)
    return address


def destinations_of(per_run: SingleCallRun, matched: Matched) -> Destinations:
    """Where the call `matched` sends its payload, read by the form of address its catalog
    row declares."""
    read_destination = channel_of if _channel_declared(matched.method) else url_of
    # 2I design §4, form 1: THE IDENTITY IS NOT AT THE CALL. Some
    # protocols name the operation on the payload rather than in the
    # address — the declared type of the argument the call hands over
    # carries it, on an annotation this catalog names. Where a row asks
    # for that, the address stops being an identity and becomes the peer
    # alone (`peer_of`), and the `path` it would have filled is the
    # identity's to fill instead. The two captures are independent: an
    # unreadable address still leaves the operation named, and an
    # unreadable operation still leaves the peer.
    identity = matched.method.path_from_argument_type
    second = matched.method.address_arg_2
    if identity is not None:
        return _identity_destinations(per_run, matched, identity)
    elif second is not None:
        return _paired_destinations(per_run, matched, second, read_destination)
    elif matched.method.channel_via is not None:
        return _channel_via_destinations(per_run, matched, read_destination)
    elif matched.method.address_arg == EACH_ARGUMENT:
        return _each_argument_destinations(per_run, matched, read_destination)
    else:
        return _declared_destinations(per_run, matched, read_destination)


def _identity_destinations(
    per_run: SingleCallRun, matched: Matched, identity: TypeIdentity
) -> Destinations:
    """Form 1: the peer from the address, and the path from the identity the declared type of
    the argument handed over carries."""
    peer, address_resolution = peer_of(matched.url_argument)
    path, identity_type = _argument_type_identity(
        matched.arguments, identity, matched.caller, per_run.identity_facts
    )
    resolved = path is not None and (
        not matched.address_declared or address_resolution == "resolved"
    )
    destinations = [(peer, path, "resolved" if resolved else "unresolved")]
    return Destinations(destinations, identity_type=identity_type)


def _paired_destinations(
    per_run: SingleCallRun,
    matched: Matched,
    second: Written,
    read_destination: Callable[[dict[str, Any] | None], tuple[str | None, str | None, str]],
) -> Destinations:
    """The paired destination: two values at the call, joined by the catalog's separator."""
    # THE PAIRED DESTINATION. `validate_methods` already refused this
    # row alongside `url_arg`, `record_arg` and `channel_via`, so the
    # first half is always `channel_arg`'s verbatim read and the
    # second is read the same way — a routing key is an opaque
    # destination fragment exactly as an exchange is, and CP-2's
    # peer/path split has nothing to say about either.
    destinations = [
        _paired_destination(
            read_destination(matched.url_argument),
            address_argument(
                arg_at(matched.arguments, second.reference),
                per_run.field_sources,
                matched.facts,
                matched.caller,
            ),
            str(per_run.words.address_separator),
        )
    ]
    return Destinations(destinations)


def _channel_via_destinations(
    per_run: SingleCallRun,
    matched: Matched,
    read_destination: Callable[[dict[str, Any] | None], tuple[str | None, str | None, str]],
) -> Destinations:
    """A `channel_via` row's destinations: the literal read first, then the backward walk."""
    # **The backward walk, in place of this engine's own `channel_of`-then-
    # `linked_channels`** (spec §2b, Task 8). The ladder it replaces was two rungs,
    # each capped at one hop: the literal at the declared position, then ONE
    # `source` link back to a `channel_via`-named call. `resolve_site` answers the
    # same position with no cap and no direction named per catalog, and where the
    # value came from a producer whose result is opaque, the identity table the
    # loader hoisted (`catalog.value_model`, §2) says which of that producer's
    # arguments IS the value — the same two statements `channel_via` welded
    # together (§0b), with the distance half now the walk's and the meaning half
    # still catalog data.
    #
    # **THE LADDER STAYS A LADDER.** The literal read runs FIRST, through the same
    # reader every other branch uses, and the walk answers only where it did not
    # resolve — which is also what preserves the 2F field ladder (`engine._matched`): where
    # `address_argument` replaced this argument with a configuration expression,
    # that expression resolves HERE and the walk is never consulted, exactly as
    # before. Fixture-neutral for every catalog shipped so far, for the reason the
    # ladder comment gives: these `channel_arg` positions are never themselves
    # string literals.
    #
    # **One tuple per distinct destination, not one per path** (§1c, and Task 7's
    # own wording). Several paths are several bindings by design — several callers,
    # several returns of a callee read through — and they routinely AGREE about
    # this one slot while differing elsewhere. Two paths that both read `raw-t1`
    # are one destination; keeping them apart would mint a second row for a
    # subscription declared once, and two paths that both read NOTHING would mint
    # two unresolved rows where this ladder minted one. Order is the walk's own,
    # which is deterministic (NFR-1), and `dict.fromkeys` keeps it.
    #
    # `channel_of_answer` and not `read_destination`: `validate_methods` already
    # refuses `channel_via` beside `url_arg`, so a `channel_via` row is
    # channel-only by construction and the url reader can never be the right one
    # here. There is deliberately no `url_of_answer` to reach for.
    # **The type gate, and it is what makes the SHARED identity table safe.**
    # `channel_via` used to be read per ROW, so a row could only follow producers
    # it declared. The hoisted table is per SOURCE, so without a gate
    # `subscribe(Pattern)` — which declares only `Pattern.compile` — would reach
    # the sibling row's `List.of` entry and publish two topic names it cannot
    # carry. That is a wrong address at `resolved`, the one failure spec §7 says
    # this work risks.
    #
    # The gate is the discriminator the LANGUAGE ITSELF uses rather than one invented
    # here (§8.1 rule 5): this row's `descriptor` declares the type it accepts at
    # the destination position, the producing call declares what it returns, and a
    # producer whose return type cannot stand there did not produce this value.
    # `catalog.type_model` carries the conformance facts a repository cannot read
    # for itself, each measured by `javap`.
    #
    # Checked BEFORE the walk and not inside it: `resolve/values/` names no
    # language by architecture test, and type conformance is language knowledge. The
    # immediate producer is the only one that matters — it is what hands the value
    # to the declared slot — so one look at the argument's own `source` settles it
    # and the walk needs no new parameter.
    literal = read_destination(matched.url_argument)
    # `validate_methods` already refuses `channel_via` on a row declaring neither
    # position, so the slot is always there; narrowed rather than cast so the
    # guarantee stays checkable if that validator ever changes.
    declared_slot = matched.method.address_arg
    # The written argument the catalog's reference names (`argument_slot`), which is
    # what the walk's slots are keyed by: a position counts positional arguments.
    # A row whose object IS the destination (a queue made by its name) reads the object the
    # call is made on, which the walk answers as it answers an argument.
    channel_slot: int | str | None = (
        RECEIVER if declared_slot == ON_RECEIVER else written_slot(matched.site, declared_slot)
    )
    if literal[2] == "resolved" or not matched.method.channel_via:
        destinations = [literal]
    elif not producer_conforms(
        matched.url_argument, matched.method, matched.facts.caller_call_sites, per_run.catalog
    ):
        destinations = [(None, None, "unresolved")]
    else:
        values = per_run.value_index()
        destinations = list(
            dict.fromkeys(
                channel_of_answer(None if channel_slot is None else binding.slots.get(channel_slot))
                for binding in resolve_site(values, matched.site, per_run.catalog.value_model)
            )
        ) or [(None, None, "unresolved")]
    return Destinations(destinations)


def _each_argument_destinations(
    per_run: SingleCallRun,
    matched: Matched,
    read_destination: Callable[[dict[str, Any] | None], tuple[str | None, str | None, str]],
) -> Destinations:
    """The destinations of a call each of whose arguments written by place is one
    (`Reader("a", "b")`; the role of a varargs `subscribe("a", "b")`), each read as the one
    argument of a row that names its position. None for a call that names none."""
    placed = [one for one in matched.arguments if one.get("keyword") in (None, "*")]
    pairs: list[tuple[str | None, tuple[str | None, str | None, str]]] = []
    for position in range(len(placed)):
        argument = arg_at(matched.arguments, position)
        if array_elements(argument) == []:
            continue
        found = _declared_destinations(
            per_run,
            replace(
                matched,
                method=replace(matched.method, channel_arg=Written(position)),
                url_argument=address_argument(
                    argument, per_run.field_sources, matched.facts, matched.caller
                ),
            ),
            read_destination,
        )
        pairs += found.walked_pairs or [(matched.verb, one) for one in found.destinations]
    pairs = list(dict.fromkeys(pairs))
    return Destinations([destination for _, destination in pairs], pairs)


def _declared_destinations(
    per_run: SingleCallRun,
    matched: Matched,
    read_destination: Callable[[dict[str, Any] | None], tuple[str | None, str | None, str]],
) -> Destinations:
    """The destinations at the row's own declared position, and the walk's answer where the
    argument there is assembled, held in a binding or a call's result."""
    # A `channel_arg` slot may hold a whole ARRAY of destinations —
    # `addHandler(handler, String... paths)` registers one handler at
    # several dispatch paths in one call — and since extractor
    # capability 9.15 that array carries its own `elements` (2O Task
    # 13). `channels_of` reads them, one destination tuple per
    # registered path, and answers `channel_of`'s single verbatim
    # tuple for every slot that is not an array; `engine._write_rows`
    # already mints one row per tuple.
    #
    # `url_arg` deliberately does NOT get the same treatment: an
    # address is one URL per call in every catalog shipped, no
    # `url_arg` position is varargs, and CP-2's peer/path split has no
    # meaning applied element-wise to an array nobody has measured.
    destinations = (
        channels_of(matched.url_argument)
        if _channel_declared(matched.method)
        else [read_destination(matched.url_argument)]
    )
    # **AN ASSEMBLED ADDRESS IS THE CATALOG'S OWN POSITION, SO IT NEEDS NO
    # DECLARATION** (spec 2026-10-18 §2, `OI-143`). Every branch above consults the
    # walk only where the row declares a hop — `channel_via` — and that gate is
    # right for a hop and wrong for a join: `channel_via` says the value lives on
    # some OTHER call's argument, which a catalog must say because a hop moves the
    # value to a position the row never named. A `concat` is neither. The catalog
    # already named THIS position and the operands are the concat site's own
    # arguments, so there is nothing left for a declaration to permit. **A call's
    # result at the named position is read the same way** (rulings R17, R19, plan 3):
    # the walk follows its `source` to the producing call, which an identity entry or
    # a read body states or does not, and it answers `unresolved` where neither does.
    # Url and channel rows alike; `test_call_result_arguments` pins both.
    #
    # **This was found and fixed in `fluent` on 2026-10-17 and never carried here**,
    # which is the whole of `OI-143`: `apolloconfig/apollo` funnels 64 calls into
    # `restTemplate.exchange(parseHost(service) + path, …)` — a `single_call` row —
    # and published 8 addressless rows where 64 carry a real path.
    #
    # **With NO identity entries**, exactly as `fluent` asks: an `identified_by`
    # entry says what a value STANDS FOR while a join renders text as an ADDRESS,
    # and the two part company (`String.valueOf(x)` is `x.toString()`, so a
    # destination whose identity is `"orders"` renders as a vendor debug string —
    # `OI-142`). An empty table holds this arm to text the code states.
    #
    # **The literal read stays first**, so this can only ADD an answer: a `concat`
    # is never a `string`, and the 2F field ladder has already replaced a
    # config-fed field with its expression (`engine._matched`), so neither reaches here.
    #
    # **Read from the row's OWN declared position**, re-read here rather than
    # taken from `url_argument`: that variable may have travelled — a
    # `lambda_arg` row's address lives in a synthetic method whose frame is not
    # this `site`'s, and a `default_address` row's came off the receiver's
    # configuration. Walking `site` for either would resolve a slot of the wrong
    # call. A `concat` is never a `field`, so the 2F ladder (`engine._matched`) cannot have
    # replaced it, and this re-read is the same argument the literal read saw.
    # **AND THE SAME ARGUMENT FOR A VALUE HELD IN A BINDING** (spec
    # 2026-10-18-the-sixth-edge-design.md): a `field` argument is not a hop either.
    # The catalog named this position, the value was written into that binding
    # somewhere in this module, and the walk's sixth edge is what reaches it — so a
    # row declaring `channel_arg`/`url_arg` and no `channel_via` consults the walk
    # for a field read exactly as it does for a concat. Without this the edge
    # changes nothing a reader sees: `kafkaTemplate.send(topic, payload)` publishes
    # no destination however well the walk can answer, because nothing asks it.
    #
    # **The 2F ladder still answers first**, and that ordering is what keeps every
    # shipped row still: where `address_argument` replaced the field with its
    # configuration expression, `url_argument` is a `string` here and neither this
    # arm nor the concat one is reached.
    declared_url = matched.method.address_arg
    url_slot = written_slot(matched.site, declared_url)
    # **And a parameter, which each caller fills, and a list with a member that is no text**
    # (approved 2026-12-28, item 5): the walk reads each caller's value and each member.
    assembled_kinds = (_CONCAT, _FIELD, PARAMETER_KIND)
    if (
        url_slot is not None
        # **The address must be at THIS site's declared position**, and the two
        # exclusions are what makes that true rather than assumed. A `lambda_arg`
        # row's address lives in a synthetic method whose frame is not this
        # `site`'s (W57's Critical, one layer out), and a `default_address` row's
        # came off the receiver's configuration rather than any argument. Walking
        # `site` for either resolves a slot of the wrong call.
        and not matched.method.lambda_steps
        and not matched.configured
        and isinstance(matched.url_argument, dict)
        and (
            matched.url_argument.get("kind") in assembled_kinds
            or any(
                element.get("kind") != "string"
                for element in array_elements(matched.url_argument) or ()
            )
            # **A merge a test chose between** (design 2026-12-03 §4c.1): the walk
            # reads each candidate on its own path, where its test holds.
            or (
                matched.url_argument.get("kind") == _MERGE
                and any(
                    candidate.get("guards") is not None
                    for candidate in matched.url_argument.get("candidates") or ()
                )
            )
            # **A call's result is a value the walk can state** (R17): the argument
            # names the call that made it (`source`), as a `concat` names its pieces.
            or (
                matched.url_argument.get("kind") == _UNRESOLVED
                and matched.url_argument.get("source") is not None
            )
        )
    ):
        return _walked_destinations(per_run, matched, destinations, url_slot, matched.url_argument)
    return Destinations(destinations)


def _walked_destinations(
    per_run: SingleCallRun,
    matched: Matched,
    destinations: Sequence[tuple[str | None, str | None, str]],
    url_slot: int,
    url_argument: dict[str, Any],
) -> Destinations:
    """The walk's answer for the address at `url_slot`, with the verb per path, where it reads
    one; else `destinations` as the literal read gave them. `url_argument` is
    `matched.url_argument` as the caller's `isinstance` check narrowed it, not a second value."""
    values = per_run.value_index()
    # One tuple per DISTINCT destination, as the `channel_via` branch above:
    # several paths routinely agree about this slot (§1c), and 64 callers
    # handing in 64 paths are 64 destinations while two paths reading the same
    # path are one. Rows stay distinct per caller downstream — `caller` is in
    # the dedup key (F5 §6.1, W27's fix).
    # `channel_of_answer` for a channel row and `url_of_answer` for a url one
    # — the same split `read_destination` makes above, and for the same reason:
    # a destination is an opaque identity kept whole, never a URL to split.
    read_answer = channel_of_answer if _channel_declared(matched.method) else url_of_answer
    method_slot = matched.method.method_arg
    # **Whether either slot the row reads is one of several branches** (ruling 7):
    # a `narrowed` verb or path makes the row `narrowed`, decided per binding
    # because `with_authority` below re-derives the resolution from the text.
    verb_slot = None if matched.verb is not None else written_slot(matched.site, method_slot)
    walked = list(
        dict.fromkeys(
            (
                matched.verb
                if verb_slot is None
                else verb_from_answer(binding.slots.get(verb_slot), matched.method.method_case),
                read_answer(binding.slots.get(url_slot)),
                _is_narrowed(binding.slots.get(url_slot))
                or (verb_slot is not None and _is_narrowed(binding.slots.get(verb_slot))),
                _inexact_but_whole(binding.slots.get(url_slot), read_answer),
            )
            for binding in resolve_site(values, matched.site, ())
        )
    )
    # The walk may never take an answer away. Where it reached nothing the
    # literal read above stands, which for a `concat` is the addressless row
    # this engine has always derived.
    answered = [
        (row_verb, found, narrowed, inexact)
        for row_verb, found, narrowed, inexact in walked
        if found[1] is not None
    ]
    if answered:
        # **The PEER is its own question** (`OI-138` cause 3). The walk above is
        # handed NO identities on purpose, so an address assembled from an object
        # answers the text the code states and nothing an identity claims. Who is
        # CALLED is asked separately, of the first operand alone, and only an
        # answer that yields an authority is taken — the user's ruling of
        # 2026-10-17, "peer and path from separate evidence".
        walked_pairs = [
            (
                row_verb,
                _narrowed_if(
                    with_authority(
                        found,
                        url_argument,
                        str(matched.site["caller"]),
                        values,
                        per_run.catalog.value_model or (),
                        inexact,
                    ),
                    narrowed,
                ),
            )
            for row_verb, found, narrowed, inexact in answered
        ]
        if per_run.words.client_base is None and not _channel_declared(matched.method):
            # An empty text with no base to join is no address (`return ""` for "no URL").
            walked_pairs = [
                (row_verb, _NO_ADDRESS if found in _EMPTY_TEXTS else found)
                for row_verb, found in walked_pairs
            ]
        walked_inexact = [inexact for *_, inexact in answered]
        # **Each path is a row of its own** (design 2026-12-03 §4c.1; "enumerable is
        # exact"): where the walk reads no address for one, its row is the one the literal
        # read gives, beside the others, never dropped for them (`if url is None:
        # url = DEFAULT`, `url` from configuration).
        unread = [
            (row_verb, destination)
            for row_verb in dict.fromkeys(
                row_verb for row_verb, found, _, _ in walked if found[1] is None
            )
            for destination in destinations
            # A list's literal read names its written members too, which the walk answered.
            if destination[1] is None
        ]
        walked_pairs += unread
        walked_inexact += [False] * len(unread)
        destinations = [destination for _, destination in walked_pairs]
        return Destinations(destinations, walked_pairs, walked_inexact)
    return Destinations(destinations)
