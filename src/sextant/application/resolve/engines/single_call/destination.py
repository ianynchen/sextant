"""Decides where a matched call sends its payload."""

import json
from dataclasses import dataclass, replace
from typing import Any, cast

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.engines.single_call.catalog_words import (
    _ADDRESS_PARTS,
    _LAMBDA_STEPS,
)
from sextant.application.resolve.shapes.arguments import (
    CallFacts,
    FieldFacts,
    _arg_at,
    address_argument,
    carries_expression,
    channel_of,
    parameter_index,
    url_of,
)
from sextant.application.resolve.shapes.client_base import CLIENT_IS_RECEIVER, against_client_base
from sextant.application.resolve.shapes.mounts import weaker
from sextant.application.resolve.value_index import ValueIndex
from sextant.application.resolve.values import RECEIVER
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import bare_descriptor, owner_of

# What a call sets on its request's URL before its address is read (spec 2026-10-26 §3g item
# 2): read by `shapes.client_base.request_url_of`, meaningful only beside `client_base`.
_REQUEST_URL = "request_url"


def _channel_declared(method: dict[str, Any]) -> bool:
    """Whether this row's destination is a CHANNEL — an opaque identity kept
    whole — rather than a URL for CP-2's peer/path split.

    Asks the `lambda_steps` too, because a row reading its destination inside a
    lambda declares `channel_arg` on the STEP and not on itself. Reading it with
    `url_of` instead would turn an SQS queue name into a fabricated peer plus a
    truncated path, which is the mistake the alias exists to prevent.
    """
    return "channel_arg" in method or any(
        "channel_arg" in step for step in method.get(_LAMBDA_STEPS, ())
    )


def _sent_to(
    destination: tuple[str | None, str | None, str],
    site: dict[str, Any],
    method: dict[str, Any],
    declared: Any,
    workspace: Workspace,
    values: ValueIndex | None,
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
    path_only = _ADDRESS_PARTS in method
    if path_only:
        # The text at the row's own position, never `destination`, which CP-2 may already
        # have split as if it were an address.
        stated = _arg_at(arguments, method.get("url_arg", method.get("channel_arg")))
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
        if any(_given(_arg_at(arguments, position)) for position in method[_ADDRESS_PARTS]):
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
    if declared["client_arg"] == CLIENT_IS_RECEIVER:
        # The client is the call's receiver (`client.get("/x")`); a call made on no value (a
        # module function) has no client, so a relative address it states joins nothing.
        client = (
            None
            if site.get("invoke_kind") == "static"
            else {"captured_at": (site["caller"], site["ordinal"], RECEIVER)}
        )
    else:
        slot = int(declared["client_arg"])
        argument = _arg_at(arguments, slot)
        client = (
            None
            if argument is None
            else {**argument, "captured_at": (site["caller"], site["ordinal"], slot)}
        )
    address, resolution = against_client_base(
        workspace, values, client, declared, path, method.get(_REQUEST_URL), path_only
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


@dataclass(frozen=True)
class _IdentityFacts:
    """What form 1's join reads, both loaded once per run rather than once per
    call site (the `field_facts` precedent).

    - `signatures` — every declared method's own signature, keyed by the FULL
      symbol, which is what a call site's `caller` holds. The declared type of
      the argument handed over lives here and nowhere else: the call's own
      `target.descriptor` is the ERASED one every such API declares
      (`(Ljava/lang/Object;)…`), so it names no payload at all.
    - `annotations` — every annotation's arguments, keyed by its target's BARE
      descriptor and its own fqn, because a signature's type reference carries
      no module coordinates while an annotation target does (D00 §5a).
    """

    signatures: dict[str, dict[str, Any]]
    annotations: dict[tuple[str, str], dict[str, Any]]


def _identity_facts(workspace: Workspace) -> _IdentityFacts:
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
    return _IdentityFacts(signatures=signatures, annotations=annotations)


def _argument_type_identity(
    arguments: list[dict[str, Any]],
    rule: dict[str, Any],
    caller: str,
    facts: _IdentityFacts | None,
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
    index = parameter_index(_arg_at(arguments, rule["arg"]))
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
            for name in rule["annotations"]
            if (found := facts.annotations.get((payload_type, name))) is not None
        ),
        None,
    )
    if args is None:
        return None, None
    name = _attribute(args, str(rule["name_from"]))
    if name is None:
        return None, payload_type
    if "qualifier_from" not in rule:
        return name, payload_type
    qualifier = _attribute(args, str(rule["qualifier_from"]))
    if qualifier is None:
        return None, payload_type
    return _composed(str(rule["format"]), qualifier, name), payload_type


def _composed(declared: str, qualifier: str, name: str) -> str | None:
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


def _declaring_type(caller: str) -> str | None:
    """The type whose body makes a call — the scope form 2's lookup is
    confined to. None for a free function, which declares nothing to
    configure."""
    return owner_of(bare_descriptor(caller))


def _configured_addresses(
    owners: tuple[str, ...],
    setup: dict[str, Any] | None,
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
        if site["owner"] not in owners or site["name"] != setup["method"]:
            continue
        caller = str(site["caller"])
        declaring = _declaring_type(caller)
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
            _arg_at(site["arguments"], setup["arg"]), field_sources, facts, caller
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
