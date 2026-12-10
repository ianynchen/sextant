"""single_call engine for endpoint derivation (D02 §2's `single_call` style).

One call carries the whole outbound declaration — a `RestTemplate.postForObject`,
a `.exchange` — so this pass reads `call_sites` directly rather than joining
annotation facts: it matches each site against the catalog's declared
`methods` by name, resolves the verb (a literal or an `enum` argument's own
symbol), splits the url argument into peer and path (CP-2) — or, for a
`channel_arg` destination, keeps it whole and peerless — and resolves the
request/response descriptors from the call's own arguments through
`shapes.arguments.argument_descriptor` (D02 §2h). Framework knowledge — the
owner type, which argument is which, the PTR/call-wrapper rules — arrives as
catalog data; this module never names a framework.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from typing import Any, cast

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import dispatch_of
from sextant.application.resolve.effective_calls import (
    bound_positions,
    branched_positions,
    effective_call_sites,
    open_positions,
)
from sextant.application.resolve.shapes.arguments import (
    QUERY_KIND,
    CallFacts,
    CarrierRules,
    FieldFacts,
    _arg_at,
    _bare_reference,
    _capture_resolved,
    _linked_constructor,
    address_argument,
    argument_descriptor,
    call_site_index,
    carries_expression,
    channel_of,
    channel_of_answer,
    channels_of,
    declared_parameters_of,
    field_facts,
    parameter_index,
    peer_of,
    query_entries,
    supertypes_of,
    url_of,
    url_of_answer,
    valid_via_arity,
    with_authority,
)
from sextant.application.resolve.shapes.client_base import (
    CLIENT_IS_RECEIVER,
    against_client_base,
    client_base_of,
    request_url_of,
)
from sextant.application.resolve.shapes.contracts import _payload_descriptor
from sextant.application.resolve.shapes.expansion import _enum_symbols, _rules_of
from sextant.application.resolve.shapes.mounts import weaker
from sextant.application.resolve.shapes.rooting import (
    _catalog_symbol,
    catalog_symbols,
    names_a_type,
)
from sextant.application.resolve.value_index import UNPACKED_SLOT, ValueIndex, argument_slot
from sextant.application.resolve.value_walk.index_build import cached_value_index
from sextant.application.resolve.value_walk.terms import RECEIVER
from sextant.application.resolve.values import resolve_site
from sextant.domain.closed_sets import Direction, Resolution
from sextant.domain.paths import canonical_http_path, serves_urls
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import (
    bare_descriptor,
    descriptor_parameter_types,
    member_name,
    owner_of,
    parameter_types,
    returned_type,
)

# The redactor every ORIGIN writer of `endpoint_metadata` holds, built as
# `engines/fluent.py`, `resolve/endpoint_attributes.py` and `resolve/request_requirements.py`
# build theirs: the built-ins alone, because no redactor reaches a resolve engine from the
# composition root (`OI-71`).
#
# `schema.sql`'s `value` column states the invariant — a metadata value is masked AT THE
# ORIGIN, because nothing downstream masks one and `endpoint_metadata` is exported whole.
# This engine became a fourth origin with `OI-151`'s query parameters and had no redactor;
# `test_every_origin_writing_endpoint_metadata_holds_a_redactor` is what said so, and it said
# so because the first draft built the row in a shared helper, which would have satisfied
# that rule for nobody.
_REDACTOR = Redactor.from_rules()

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

_DIRECTIONS = sorted(member.value for member in Direction)

# 2I design §4, form 1's catalog key — spelled once because the run loop tests
# for it, normalizes it and reads it.
_IDENTITY = "path_from_argument_type"

# The keys form 1 may carry, split by whether the rule means anything without
# them. `arg` is the position handed over, `annotation` the type-level
# annotation carrying the identity, `name_from` the attribute holding the
# name; `qualifier_from` and `format` are the optional PAIR that scopes it.
_IDENTITY_REQUIRED = frozenset({"arg", "annotation", "name_from"})
_IDENTITY_OPTIONAL = frozenset({"qualifier_from", "format"})

# How a scope composes with the name it qualifies (2I design §2, word 1's own
# closed vocabulary, restated for the rule that reads a scope off a TYPE's
# annotation rather than off a declaration's). One word today, and the same
# word: `{scope}name`, one bracketed token with no separator equivalent.
_IDENTITY_FORMATS = frozenset({"qname"})

# 2I design §4, form 2's catalog key and its two required parts.
_DEFAULT_ADDRESS = "default_address"
_DEFAULT_ADDRESS_KEYS = frozenset({"method", "arg"})

# 2O Task 7's PAIRED destination (D02 §2's single_call style). Some protocols
# name a destination with TWO values at the call, neither of which is the
# identity on its own — AMQP's wire identity is the exchange AND the routing
# key, and a row publishing either alone names a different destination from
# the one the call reaches. `address_arg_2` is the second capture's position,
# declared on the row beside `channel_arg`; `address_separator` is the single
# character the framework's own rendering of the pair puts between them, and
# it is CATALOG data rather than row data because how a protocol spells its
# composite identity is a property of the protocol, not of one overload.
_ADDRESS_ARG_2 = "address_arg_2"
# `OI-74` (W57). A row whose whole send is handed over as ONE builder lambda:
# the argument at `lambda_arg` is that lambda, and `lambda_steps` names the
# methods called INSIDE it and which of their arguments carry what.
_LAMBDA_ARG = "lambda_arg"
_LAMBDA_STEPS = "lambda_steps"
# Spec 2026-10-26 §3g item 4. The positions of a call's OTHER address parts — a scheme, a
# host, a port — beside the one `url_arg`/`channel_arg` reads: Ktor's `webSocket(method, host,
# port, path)` and `sse(scheme, host, port, path)` (CP-54 row 28, 32). Where any of them is
# given, the address is assembled from parts, which no shipped rule does, so the part read is
# kept and never taken for the whole address. A `null` at a part is the part not given.
_ADDRESS_PARTS = "address_parts"
# What a call sets on its request's URL before its address is read (spec 2026-10-26 §3g item
# 2): read by `shapes.client_base.request_url_of`, meaningful only beside `client_base`.
_REQUEST_URL = "request_url"
# How the library writes a verb its call is handed as text (`request("get", url)`, plan 3
# ruling R10): `upper`, the one case rule measured (requests and httpx upper-case it, probe
# `requests_httpx_rules.md` "Verb case"). A row reading a text verb with no rule reads it as
# written.
_METHOD_CASE = "method_case"
_METHOD_CASES = ("upper",)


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


def _lambda_arguments(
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
    `chains._captures_of_body` — the precedent these docstrings cite — gates on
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
    argument = _arg_at(arguments, method[_LAMBDA_ARG])
    if argument is None or argument.get("kind") != "lambda":
        return None, None, None
    symbol = argument.get("symbol")
    if symbol is None:
        return None, None, None
    # A call argument's `symbol` carries no module coordinates and `call_sites.caller`
    # does (D00 §5a), so the join is on the bare descriptor — the detail
    # `chains._captures_of_body` records as the one that costs a cycle if missed. Where
    # two full callers share a bare name the body is NOT read: a merged frame would let
    # another module's literal answer for this one.
    callers = bare_callers.get(bare_descriptor(str(symbol)), set())
    if len(callers) != 1:
        return None, None, None
    caller = next(iter(callers))
    sites = by_caller.get(caller, [])
    steps = {str(step["method"]): step for step in method[_LAMBDA_STEPS]}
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
            url_argument = _first_written(site["arguments"], step["channel_arg"])
        if "body_arg" in step:
            body_argument = _arg_at(site["arguments"], step["body_arg"])
    return url_argument, body_argument, caller


_ADDRESS_SEPARATOR = "address_separator"

# 2O Task 7 review, Critical 1: the OVERLOAD DISCRIMINATOR. `name` + `arity`
# cannot tell `convertAndSend(String routingKey, Object message)` from
# `convertAndSend(Object message, MessagePostProcessor after)` — both are
# `convertAndSend` at arity 2 on the same owner — so a row declaring an
# address position read the SECOND call's payload as its destination. The
# call site already carries the one value that separates them, the target's
# own erased JVM descriptor (`storage/duckdb/schema.sql:243`, projected onto
# every `call_sites` row), and a row declaring `descriptor` is matched on it
# exactly.
_DESCRIPTOR = "descriptor"


def run(workspace: Workspace, catalog: Catalog) -> None:
    """Derives one endpoint row per matching call site, via `call_endpoints`
    — a parameterised insert-if-absent on the same wire identity every other
    style uses (D02 §5). `caller` is the calling method symbol, unless the
    matched row's own `direction` is `inbound`, in which case it lands in
    `handler` instead (D02 §2); `peer` is NULL unless the row declares
    `url_arg` and that argument is itself an absolute URL (CP-2) — a
    `channel_arg` destination is never split, so its `peer` is always NULL;
    `method` is NULL where the verb itself
    could not be read (I2) or the row is verbless by declaration; `protocol`
    is the catalog's own declared field, exactly as `annotation_driven`
    forwards it, and `direction` is the catalog's own declared field unless
    the matched row overrides it."""
    matches = catalog.matches
    # A catalog may name ONE library under several names (§3.1): `JmsTemplate`
    # and the `JmsOperations` interface a codebase more often declares its field
    # as, or a type under its old package. A scalar stays valid and every shipped
    # catalog still writes one, so this is a widening rather than a migration.
    owners = catalog_symbols(matches["owner"], f"{catalog.source}: matches.owner")
    # A list, not a dict-by-name (Task 6): `arity` lets two rows share a
    # `name` — `send(topic, payload)` and `send(topic, key, payload)` — and a
    # dict keyed by name would let the second overwrite the first.
    # `_matching_method` scans it per call site instead.
    methods = list(matches["methods"])
    _validate_methods(methods, catalog)
    # Spec 2026-10-26 §3g item 2: the client's base, read by the one reader `fluent` reads it
    # through, and None for every catalog declaring no `client_base` — whose rows are then
    # exactly what they were.
    client_base = client_base_of(matches, catalog.source)
    _refuse_options_rung(client_base, catalog)
    _validate_client_rows(methods, client_base, catalog)
    # Read once per run, beside `_validate_methods`, because it is checked
    # against the rows: a separator with no paired row, or a paired row with
    # no separator, is a file that cannot be honoured either way.
    address_separator = _address_separator(matches, methods, catalog)
    # `channel_via`'s declared `owner`s converted to the SCIP symbol form
    # once, at run start, rather than once per matched call site — the
    # `record_wrapper_args` precedent below, and the same binding-seam
    # discipline `call_wrappers`/`record_wrappers` keep. A copied row, never
    # the catalog's own dict: `matches` is the loaded file, and a normalizing
    # pass must not rewrite it in place.
    methods = [
        {**row, "channel_via": _channel_via_forms(row)} if "channel_via" in row else row
        for row in methods
    ]
    # 2I design §4, form 1: the identity rule's declared annotation converted
    # to the SCIP symbol form once, at run start — the `channel_via` treatment
    # above, and the same binding-seam discipline.
    methods = [
        {
            **row,
            _IDENTITY: {
                **row[_IDENTITY],
                # A LIST or a scalar (§3.1). `annotations` plural, so a consumer
                # still doing a single dict lookup fails rather than looking up a
                # tuple and finding nothing. This key is NOT one of F2 §3.1's
                # twenty-one — the design's list missed it, the same way it missed
                # `matches.steps[].owner` — and it is the one the javax/jakarta
                # SOAP gap needed: `spring-ws-template.yml` reads the operation
                # off `@XmlRootElement`, which moved packages, and a codebase on
                # the old spelling got a SOAP endpoint with no operation on it
                # (W11, `scripts/probes/w11_javax_jakarta.md` finding 3).
                "annotations": catalog_symbols(
                    row[_IDENTITY]["annotation"],
                    f"{catalog.source}: {_IDENTITY}.annotation",
                ),
            },
        }
        if _IDENTITY in row
        else row
        for row in methods
    ]
    # `lambda_steps[].owner` converted to the SCIP symbol form once, at run start — the
    # `channel_via` treatment above and the same binding-seam discipline. A step comparing
    # a dotted FQN against a call site's slash-and-hash symbol would match NOTHING,
    # silently, which is what D02 §1's conversion rule exists against. Copied rows, never
    # the catalog's own dicts: `matches` is the loaded file.
    methods = [
        {
            **row,
            _LAMBDA_STEPS: [
                {
                    **step,
                    "owners": catalog_symbols(
                        step["owner"],
                        f"{catalog.source}: {row['name']}.{_LAMBDA_STEPS}[].owner",
                    ),
                }
                for step in row[_LAMBDA_STEPS]
            ],
        }
        if _LAMBDA_STEPS in row
        else row
        for row in methods
    ]
    # 2I design §4, form 2: how this client type is CONFIGURED with the
    # address its address-less calls use. Catalog-level rather than per-row
    # because it describes the owner, not one of its methods.
    default_address = _default_address(matches, catalog)
    # **Validated on the RAW key, read from the HOISTED table** (Task 8 step 2b, user
    # ruling 2026-10-16). The engine's own validator is a second line of defence that only
    # a hand-built catalog ever reaches — the loader refuses a malformed wrapper block on
    # hoist — so it keeps reading the declaration, and Task 10 retires the two together.
    _validate_record_wrappers(list(matches.get("record_wrappers", [])), catalog)
    call_wrappers, record_wrapper_args = _wrappers_of(catalog)
    carrier_rules = CarrierRules(
        rules=_rules_of(catalog),
        enums=_enum_symbols(workspace),
        type_carriers=tuple(_catalog_symbol(t) for t in matches.get("type_carriers", [])),
        call_wrappers=call_wrappers,
    )
    supertypes = supertypes_of(workspace)
    # Read once per run, the same `_rules_of`/`_enum_symbols` precedent (2F
    # design §4) — None for a catalog declaring no `field_sources` block, in
    # which case no address argument ever consults the field ladder.
    field_sources = field_facts(workspace, catalog)
    # `OI-77`. Read once per run beside `field_sources`, and separately from it: a catalog
    # with no `field_sources` block gets `None` above, and a payload handed through from
    # the caller's signature has nothing to do with the field ladder.
    caller_parameters = workspace.once(declared_parameters_of)
    # `arguments` arrives decoded, once per load, from the workspace
    # (`_DECODED_COLUMNS`): both the matching loop below and the `call_wrappers`
    # one-hop (over a *different* call site's own arguments,
    # `contracts._linked_constructor`) read the list, never the text.
    call_sites: list[dict[str, Any]] = effective_call_sites(workspace)
    # Indexed once per load, not once per catalog (`Workspace.once`, `CallSiteIndex`).
    index = workspace.once(call_site_index)
    by_caller = index.by_caller
    # A SECOND index, keyed by BARE descriptor, for `lambda_arg` (`OI-74`, W57).
    # `call_sites.caller` carries the module coordinates a fact writes (D00 §5a)
    # and a `lambda` argument's `symbol` does not — a call argument never repeats
    # them — so a lookup on the raw strings misses every time, silently. That is
    # the detail `chains._captures_of_body` records as the one that costs a cycle
    # if missed, and it costs the same cycle here.
    # Bare descriptor -> the FULL caller symbols that reduce to it. A set of
    # names, not a merged site list: two callers differing only in module
    # coordinates would otherwise have their BODIES merged, and a literal from
    # the wrong module could win by position. Where the bare name is ambiguous
    # the body is not read at all — an unresolved row is the honest answer and a
    # merged frame is not (W57 review).
    bare_callers = index.bare_callers
    # Both read once per run, the `field_facts`/`_rules_of` precedent, and
    # both empty-and-inert for every catalog declaring neither word.
    identity_facts = (
        _identity_facts(workspace) if any(_IDENTITY in row for row in methods) else None
    )

    # A list, not a set: the order call sites reach a shape decides the
    # order shape rows are written (NFR-1) — the same discipline
    # derive_endpoint_shapes keeps for its own `referenced` accumulator.
    referenced: list[str] = []
    configured_addresses = _configured_addresses(
        owners, default_address, call_sites, by_caller, field_sources, supertypes
    )
    rows: list[dict[str, Any]] = []
    # `endpoint_metadata` entries this engine mints, written AFTER the endpoints below
    # for `fluent`'s stated reason: an entry names the endpoint it belongs to by that
    # row's own columns, so the row has to exist for the pair to mean anything to a
    # reader joining them. This engine had no metadata of its own until `OI-151`.
    metadata: list[dict[str, Any]] = []
    # Only a row whose identity is known dedups here: two calls whose paths
    # nobody could read carry nothing to compare, and SQL's `NULL = NULL` is
    # unknown rather than true, so each stays its own row (D02 §2's
    # unresolved-is-an-answer). The key is the identity columns, never the
    # `resolution` column — a row can be `unresolved` because some OTHER
    # declared capture failed (I1) and still dedup on the path it did read.
    seen: dict[tuple[str, str, str, str, str | None, str | None], dict[str, Any]] = {}
    # The sites on this catalog's owners, in `call_sites`' own order — the order
    # the rows are written in (NFR-1) — rather than a test of every site against
    # the owners. Deduplicated: a catalog naming one owner twice visits a site once.
    #
    # A call made THROUGH a type that inherits the method names that type, not the owner
    # (javac writes the class the call is made through): such a call runs the owner's method
    # where no type the module declares answers it first (`Dispatch.heirs`, JVMS 5.4.3.3), so
    # its sites are read too, by method name.
    dispatch = workspace.once(dispatch_of)
    inherited = {
        (heir, name)
        for owner in owners
        for name in dict.fromkeys(str(method["name"]) for method in methods)
        for heir in dispatch.heirs(owner, name)
    }
    # A call whose facts name no owner and whose receiver binding names one of this catalog's
    # (plan 3 ruling R9, `bound_positions`) is read as a call on that owner:
    # `self.session.post(…)` on a field the scanner wrote no type for. Each catalog reads the
    # site on its own owner (B1); two of one catalog's owners read it once, on the first.
    bound = bound_positions(workspace)
    bound_owner: dict[int, str] = {}
    for owner in dict.fromkeys((*owners, *sorted({heir for heir, _ in inherited}))):
        for position in bound.get(owner, ()):
            bound_owner.setdefault(position, owner)
    # A site one of whose paths names no owner: the row is not known on every path (B1). One
    # path that names several owners runs one of them, not known which (ruling R16).
    unowned_paths = open_positions(workspace) if bound_owner else frozenset()
    branched_paths = branched_positions(workspace) if bound_owner else frozenset()
    positions = sorted(
        chain(
            chain.from_iterable(
                index.positions_by_owner.get(owner, [])
                for owner in dict.fromkeys((*owners, *sorted({heir for heir, _ in inherited})))
            ),
            bound_owner,
        )
    )
    # The walk's index, built on the FIRST `channel_via` row that reaches it and not
    # before (Task 7's own measurement): building it eagerly charges every module that
    # declares none of the framework — 0.16s on `mall-admin` — and most catalogs on most
    # modules never take that branch. Named `values` because `index` here is already the
    # call-site index this engine has always had.
    values: ValueIndex | None = None
    for position in positions:
        site = call_sites[position]
        if position in bound_owner:
            site = {**site, "owner": bound_owner[position]}
        if site["owner"] not in owners and (site["owner"], site["name"]) not in inherited:
            continue
        arguments = site["arguments"]
        method = _matching_method(methods, site["name"], site[_DESCRIPTOR], arguments)
        if method is None:
            continue
        # A row declaring neither `http_method` nor `method_arg` is verbless
        # by declaration (D02 §2) — a topic has no verb. Its `verb` reads
        # None too (`_verb_of` finds neither key), but that must not read as
        # I2's "the verb could not be captured": `verbless` tells the two
        # apart wherever `verb is not None` alone would otherwise stand in
        # for "a verb was declared and read".
        verbless = "http_method" not in method and "method_arg" not in method
        # NULL rather than dropped (I2): a call site matching the catalog's
        # own `owner` and `methods` IS an outbound call, and a verb the
        # scanner could not read — an `HttpMethod` arriving as a parameter
        # rather than as an enum constant — is one capture failing, exactly
        # like an unreadable url. Dropping the row would make "this method
        # calls something over HTTP" disappear on the strength of the one
        # column nobody could fill; `method` NULL on an `unresolved` row
        # says it instead (D02 §2's unresolved-is-an-answer).
        verb = _verb_of(method, arguments)
        caller = str(site["caller"])
        facts = CallFacts(
            supertypes=supertypes,
            caller_call_sites=by_caller.get(caller, []),
            referenced=referenced,
            caller_parameters=caller_parameters.get(caller, ()),
        )
        if "record_arg" in method:
            # `record_arg` names an argument whose *linked constructor*
            # carries both identity and payload (D02 §2, Task 7) —
            # `send(ProducerRecord)`'s one argument is the record, not the
            # topic or the value. `_validate_methods` already refused a row
            # declaring `record_arg` alongside `url_arg`/`channel_arg`/
            # `body_arg`/`response_arg`, so this is the row's only source
            # for both.
            record = _arg_at(arguments, method["record_arg"])
            url_argument, body_argument = _record_arguments(record, record_wrapper_args, facts)
            # `record_arg` is always a declared position (the row is only
            # reached here because it has one) — always True, the same
            # sentinel a `body_arg` row's own presence check collapses to.
            body_declared = True
        else:
            # `channel_arg` is `url_arg`'s alias for a destination-shaped
            # identity (D02 §2) — `_validate_methods` already refused a row
            # declaring both, so at most one of the two is ever present
            # here.
            url_argument = _first_written(
                arguments, method.get("url_arg", method.get("channel_arg"))
            )
            body_argument, body_declared = _body_of(arguments, method.get("body_arg"))
            if _LAMBDA_ARG in method:
                # THE DESTINATION IS INSIDE THE ARGUMENT (`OI-74`, W57).
                # `sqsTemplate.send(to -> to.queue("shipments-lambda").payload(event))`
                # hands the whole send over as one builder lambda, so every
                # position this row could name at the call site is the lambda
                # itself. The queue name is a string literal in the synthetic
                # method that lambda compiled to, and the fact stream records it
                # there under the symbol the argument names.
                lambda_url, lambda_body, lambda_caller = _lambda_arguments(
                    method, arguments, bare_callers, by_caller
                )
                if lambda_url is not None:
                    url_argument = lambda_url
                if lambda_body is not None:
                    body_argument = lambda_body
                body_declared = body_declared or any(
                    "body_arg" in step for step in method[_LAMBDA_STEPS]
                )
                # AND THE FRAME MOVES WITH THEM (W57 review, Critical 1). Every
                # value these arguments refer to — a `parameter` INDEX, a `source`
                # VALUE ID — is scoped to the SYNTHETIC METHOD and not to the
                # method that wrote the lambda. Read against the enclosing
                # caller's frame, `parameter` 0 resolved to the ENCLOSING method's
                # first parameter, and the send published a payload contract it
                # never carries at `resolved`. The two frames line up only by
                # luck: javac makes captured locals the synthetic method's LEADING
                # parameters, so the fixture's own case agrees and a method with
                # one unrelated parameter in front does not.
                #
                # Swapping the frame WHOLESALE is sound because a `lambda_arg` row
                # reads nothing at the call site at all: `_validate_methods`
                # refuses it beside every outer position, so no argument left here
                # belongs to the enclosing frame.
                if lambda_caller is not None:
                    facts = CallFacts(
                        supertypes=supertypes,
                        caller_call_sites=by_caller.get(lambda_caller, []),
                        referenced=referenced,
                        caller_parameters=caller_parameters.get(lambda_caller, ()),
                    )
        # 2I design §4, form 2: a row that names no address position at all
        # takes the one this client type was CONFIGURED with — the address is
        # a property of the receiver, set once, and the call carrying none is
        # not a call without an address. Only where the catalog declares the
        # word AND the row names no position of its own: a declared position
        # is the call's own answer and always wins.
        configured = default_address is not None and not (
            {"url_arg", "channel_arg", "record_arg", _LAMBDA_ARG} & method.keys()
        )
        if configured:
            declaring = _declaring_type(caller)
            url_argument = None if declaring is None else configured_addresses.get(declaring)
        address_declared = configured or bool(
            {"url_arg", "channel_arg", _LAMBDA_ARG} & method.keys()
        )
        # `channel_arg` aliases `url_arg` in the grammar but not in the
        # READER (final review, IMPORTANT): a destination is an opaque
        # expression, never a URL to split. SQS's canonical destination is a
        # whole queue URL, and `url_of` would turn it into a fabricated peer
        # plus a truncated path. `_validate_methods` already refused a row
        # naming both, so this test is unambiguous.
        #
        # `channel_via` (Task 7) reads the destination off the call that
        # PRODUCED the argument instead of the argument's own position —
        # `session.createProducer(session.createQueue("raw-audit"))`'s topic
        # lives on `createQueue`'s own argument, never `createProducer`'s —
        # and it may read several channel identities off that one linked
        # call (`all_strings`). `linked_channels` always returns a list, so
        # this collapses to the same one-tuple list the non-`channel_via`
        # case builds by hand.
        #
        # The ladder is a LADDER, not an either/or (2E-prep Task 12 fix
        # round 1, unifying this with `interface_implementation`'s own
        # ladder, D02 §2's own new `channel_via` paragraph): a
        # `channel_via`-declared row still tries the
        # literal read FIRST, through the SAME reader (`channel_of`/`url_of`)
        # the non-`channel_via` branch below uses — some APIs genuinely
        # overload a destination-taking method with both a literal-string
        # and a linked-instance form — and only falls back to the linked
        # call when the literal itself did not resolve. Fixture-neutral for
        # every catalog shipped so far: `jakarta-jms.yml`/`kafka-consumer.yml`'s
        # own `channel_arg` positions are never themselves string literals
        # (a `Queue`/`Collection` instance, always linked), so the ladder's
        # first rung never fires there and every frozen row is unchanged.
        #
        # An address argument the scanner read as a FIELD (D00 §5, 2F) climbs
        # the field ladder first (`address_argument`, 2F design §4): where the
        # catalog's own `field_sources` block lets it name the configuration
        # expression behind that field, the argument is replaced by that
        # expression as a string literal, and every rung below — the literal
        # read, `channel_via`, CP-2's split — behaves exactly as it does for a
        # url written at the call site. Where it cannot, the argument is
        # untouched and this is the pre-2F path unchanged.
        url_argument = address_argument(url_argument, field_sources, facts, caller)
        destinations: Sequence[tuple[str | None, str | None, str]]
        # **The verb per destination, where the walk answered it** (spec 2026-10-21 merged
        # values, measured on `apollo-portal`): the wrapper's `exchange(parseHost + path,
        # method, …)` takes its VERB as a parameter too, and `_verb_of` reads the argument
        # verbatim, so 51 of its 61 walked rows carried a path and no verb. The walk resolves
        # every slot of a site per binding, so the verb's answer is already in the same
        # binding as the path's — read from there, it is the enum literal the wrapper's own
        # `post()`/`put()`/`delete()` handed in, on the same calling path as the path. None
        # here means the loop below mints `(verb, destination)` pairs as it always has.
        walked_pairs: list[tuple[str | None, tuple[str | None, str | None, str]]] | None = None
        # Whether each walked pair's path was read inexactly (rule 9), in `walked_pairs`' order.
        walked_inexact: list[bool] = []
        read_destination = channel_of if _channel_declared(method) else url_of
        # 2I design §4, form 1: THE IDENTITY IS NOT AT THE CALL. Some
        # protocols name the operation on the payload rather than in the
        # address — the declared type of the argument the call hands over
        # carries it, on an annotation this catalog names. Where a row asks
        # for that, the address stops being an identity and becomes the peer
        # alone (`peer_of`), and the `path` it would have filled is the
        # identity's to fill instead. The two captures are independent: an
        # unreadable address still leaves the operation named, and an
        # unreadable operation still leaves the peer.
        identity_type: str | None = None
        if _IDENTITY in method:
            peer, address_resolution = peer_of(url_argument)
            path, identity_type = _argument_type_identity(
                arguments, method[_IDENTITY], caller, identity_facts
            )
            resolved = path is not None and (
                not address_declared or address_resolution == "resolved"
            )
            destinations = [(peer, path, "resolved" if resolved else "unresolved")]
        elif _ADDRESS_ARG_2 in method:
            # THE PAIRED DESTINATION. `_validate_methods` already refused this
            # row alongside `url_arg`, `record_arg` and `channel_via`, so the
            # first half is always `channel_arg`'s verbatim read and the
            # second is read the same way — a routing key is an opaque
            # destination fragment exactly as an exchange is, and CP-2's
            # peer/path split has nothing to say about either.
            destinations = [
                _paired_destination(
                    read_destination(url_argument),
                    address_argument(
                        _arg_at(arguments, method[_ADDRESS_ARG_2]), field_sources, facts, caller
                    ),
                    str(address_separator),
                )
            ]
        elif "channel_via" in method:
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
            # resolve — which is also what preserves the 2F field ladder above: where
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
            # `channel_of_answer` and not `read_destination`: `_validate_methods` already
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
            # Checked BEFORE the walk and not inside it: `resolve/values.py` names no
            # language by architecture test, and type conformance is language knowledge. The
            # immediate producer is the only one that matters — it is what hands the value
            # to the declared slot — so one look at the argument's own `source` settles it
            # and the walk needs no new parameter.
            literal = read_destination(url_argument)
            # `_validate_methods` already refuses `channel_via` on a row declaring neither
            # position, so the slot is always there; narrowed rather than cast so the
            # guarantee stays checkable if that validator ever changes.
            declared_slot = method.get("url_arg", method.get("channel_arg"))
            # The written argument the catalog's reference names (`argument_slot`), which is
            # what the walk's slots are keyed by: a position counts positional arguments.
            channel_slot = _written_slot(site, declared_slot)
            if literal[2] == "resolved" or not method["channel_via"]:
                destinations = [literal]
            elif not _producer_conforms(url_argument, method, facts.caller_call_sites, catalog):
                destinations = [(None, None, "unresolved")]
            else:
                if values is None:
                    # Shared across the whole resolve (`cached_value_index`), not built
                    # per catalog. See the note in `interface_implementation`.
                    values = cached_value_index(
                        workspace,
                        catalog.not_hand_offs,
                        catalog.hand_off_effects,
                        catalog.bean_models,
                        catalog.value_annotations,
                        returns_arguments=catalog.returns_arguments,
                    )
                destinations = list(
                    dict.fromkeys(
                        channel_of_answer(
                            None if channel_slot is None else binding.slots.get(channel_slot)
                        )
                        for binding in resolve_site(workspace, site, values, catalog.value_model)
                    )
                ) or [(None, None, "unresolved")]
        else:
            # A `channel_arg` slot may hold a whole ARRAY of destinations —
            # `addHandler(handler, String... paths)` registers one handler at
            # several dispatch paths in one call — and since extractor
            # capability 9.15 that array carries its own `elements` (2O Task
            # 13). `channels_of` reads them, one destination tuple per
            # registered path, and answers `channel_of`'s single verbatim
            # tuple for every slot that is not an array; the loop below
            # already mints one row per tuple.
            #
            # `url_arg` deliberately does NOT get the same treatment: an
            # address is one URL per call in every catalog shipped, no
            # `url_arg` position is varargs, and CP-2's peer/path split has no
            # meaning applied element-wise to an array nobody has measured.
            destinations = (
                channels_of(url_argument)
                if _channel_declared(method)
                else [read_destination(url_argument)]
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
            # config-fed field with its expression above, so neither reaches here.
            #
            # **Read from the row's OWN declared position**, re-read here rather than
            # taken from `url_argument`: that variable may have travelled — a
            # `lambda_arg` row's address lives in a synthetic method whose frame is not
            # this `site`'s, and a `default_address` row's came off the receiver's
            # configuration. Walking `site` for either would resolve a slot of the wrong
            # call. A `concat` is never a `field`, so the 2F ladder above cannot have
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
            declared_url = method.get("url_arg", method.get("channel_arg"))
            url_slot = _written_slot(site, declared_url)
            assembled_kinds = (_CONCAT, _FIELD)
            if (
                url_slot is not None
                # **The address must be at THIS site's declared position**, and the two
                # exclusions are what makes that true rather than assumed. A `lambda_arg`
                # row's address lives in a synthetic method whose frame is not this
                # `site`'s (W57's Critical, one layer out), and a `default_address` row's
                # came off the receiver's configuration rather than any argument. Walking
                # `site` for either resolves a slot of the wrong call.
                and _LAMBDA_ARG not in method
                and not configured
                and isinstance(url_argument, dict)
                and (
                    url_argument.get("kind") in assembled_kinds
                    # **A merge a test chose between** (design 2026-12-03 §4c.1): the walk
                    # reads each candidate on its own path, where its test holds.
                    or (
                        url_argument.get("kind") == _MERGE
                        and any(
                            candidate.get("guards") is not None
                            for candidate in url_argument.get("candidates") or ()
                        )
                    )
                    # **A call's result is a value the walk can state** (R17): the argument
                    # names the call that made it (`source`), as a `concat` names its pieces.
                    or (
                        url_argument.get("kind") == _UNRESOLVED
                        and url_argument.get("source") is not None
                    )
                )
            ):
                if values is None:
                    values = cached_value_index(
                        workspace,
                        catalog.not_hand_offs,
                        catalog.hand_off_effects,
                        catalog.bean_models,
                        catalog.value_annotations,
                        returns_arguments=catalog.returns_arguments,
                    )
                # One tuple per DISTINCT destination, as the `channel_via` branch above:
                # several paths routinely agree about this slot (§1c), and 64 callers
                # handing in 64 paths are 64 destinations while two paths reading the same
                # path are one. Rows stay distinct per caller downstream — `caller` is in
                # the dedup key (F5 §6.1, W27's fix).
                # `channel_of_answer` for a channel row and `url_of_answer` for a url one
                # — the same split `read_destination` makes above, and for the same reason:
                # a destination is an opaque identity kept whole, never a URL to split.
                read_answer = channel_of_answer if _channel_declared(method) else url_of_answer
                method_slot = method.get("method_arg")
                # **Whether either slot the row reads is one of several branches** (ruling 7):
                # a `narrowed` verb or path makes the row `narrowed`, decided per binding
                # because `with_authority` below re-derives the resolution from the text.
                verb_slot = None if verb is not None else _written_slot(site, method_slot)
                walked = list(
                    dict.fromkeys(
                        (
                            verb
                            if verb_slot is None
                            else _verb_from_answer(
                                binding.slots.get(verb_slot), method.get(_METHOD_CASE)
                            ),
                            read_answer(binding.slots.get(url_slot)),
                            _is_narrowed(binding.slots.get(url_slot))
                            or (
                                verb_slot is not None and _is_narrowed(binding.slots.get(verb_slot))
                            ),
                            _inexact_but_whole(binding.slots.get(url_slot), read_answer),
                        )
                        for binding in resolve_site(workspace, site, values, ())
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
                                    str(site["caller"]),
                                    workspace,
                                    values,
                                    catalog.value_model or (),
                                    inexact,
                                ),
                                narrowed,
                            ),
                        )
                        for row_verb, found, narrowed, inexact in answered
                    ]
                    walked_inexact = [inexact for *_, inexact in answered]
                    # **A candidate of a merge a test chose is a path of its own** (design
                    # 2026-12-03 §4c.1; "enumerable is exact"): where the walk reads no address
                    # for one, its row is the one the literal read gives, beside the others,
                    # never dropped for them (`if url is None: url = DEFAULT`, `url` from
                    # configuration).
                    if url_argument.get("kind") == _MERGE:
                        unread = [
                            (row_verb, destination)
                            for row_verb in dict.fromkeys(
                                row_verb for row_verb, found, _, _ in walked if found[1] is None
                            )
                            for destination in destinations
                        ]
                        walked_pairs += unread
                        walked_inexact += [False] * len(unread)
                    destinations = [destination for _, destination in walked_pairs]
        response_argument = _arg_at(arguments, method.get("response_arg"))
        # `direction` on a row overrides the catalog's own declared
        # direction (D02 §2) — Pub/Sub's `subscribe` is inbound even inside
        # an otherwise outbound file.
        row_direction = method.get("direction", catalog.direction)
        # An inbound row's deriving method is the consumer, not the caller
        # (D02 §2): it lands in `handler`, and `caller` stays NULL — the
        # same handler/caller split `derive_endpoints.sql` keeps for the
        # annotation-driven styles, applied here per row rather than per
        # catalog.
        inbound = row_direction == "inbound"
        # Computed once, outside the destinations loop: neither depends on
        # `peer`/`path`/`url_resolution`, and `argument_descriptor` appends
        # to the shared `referenced` accumulator (deduped downstream,
        # `contracts.py`'s own `list(dict.fromkeys(...))`), so calling it
        # once per row rather than once per destination tuple keeps that
        # list from carrying the same shape root once per topic.
        request_shape = argument_descriptor(body_argument, facts, carrier_rules)
        # The identity rule already resolved the DECLARED type of the argument
        # handed over, so the payload is known even though the argument itself
        # is a bare `parameter` naming no value (`_UNREAD_KINDS`). Describing
        # it here rather than declaring `body_arg` beside the rule is what
        # keeps the row `resolved`: a declared `body_arg` over a parameter is
        # a capture that failed (I1), and it would fail on exactly the rows
        # whose payload this pass DID read.
        if request_shape is None and identity_type is not None:
            request_shape = _payload_descriptor(
                _bare_reference(identity_type),
                carrier_rules.rules,
                carrier_rules.enums,
                referenced,
                carrier_rules.rules.wrappers,
            )
        response_shape = argument_descriptor(response_argument, facts, carrier_rules)
        # One row per destination tuple (the same multi-topic precedent
        # `annotation_driven._derive_replies` already keeps for a listener's
        # declared reply destinations) — every row shares the same verb/body
        # /response captures; only the destination itself varies.
        minted = (
            walked_pairs
            if walked_pairs is not None
            else [(verb, destination) for destination in destinations]
        )
        # **A relative address joins the client's base** (spec 2026-10-26 §3g item 2), and an
        # address one of several parts is kept unjoined (item 4). Only for a catalog declaring
        # either, so every other row is minted exactly as before.
        if client_base is not None or _ADDRESS_PARTS in method:
            if values is None and client_base is not None:
                values = cached_value_index(
                    workspace,
                    catalog.not_hand_offs,
                    catalog.hand_off_effects,
                    catalog.bean_models,
                    catalog.value_annotations,
                    returns_arguments=catalog.returns_arguments,
                )
            minted = [
                (
                    row_verb,
                    _sent_to(destination, site, method, client_base, workspace, values, inexact),
                )
                for (row_verb, destination), inexact in zip(
                    minted, walked_inexact or [False] * len(minted), strict=True
                )
            ]
        for row_verb, (peer, path, url_resolution) in minted:
            # 2O design §8: identity is the URL the framework serves, so the
            # path is canonicalized HERE — before the dedup key below is built
            # from it, and before the row is written. `domain/paths.py` states
            # the rule, what it refuses to touch (a whole address, a
            # placeholder-bearing composition), and why the gate is INBOUND
            # `http` alone (ruling R8).
            #
            # `row_direction`, never `catalog.direction`: a `methods` row may
            # override its catalog's direction (above, and live vocabulary —
            # `jakarta-jms.yml` declares both in one file, `spring-pubsub.yml`
            # makes `subscribe` inbound inside an outbound catalog), and the
            # direction this row is WRITTEN with is the one R8 rules on. The
            # column below and the dedup key both read `row_direction`; a gate
            # reading anything else would answer about a different row than
            # the one being minted.
            if path is not None and serves_urls(catalog.protocol, row_direction):
                path = canonical_http_path(path)
            # **The query string is not part of the address** (`OI-151`), off HERE: after the
            # canonicaliser and before the dedup key, which is built from the path and must be
            # built from the one the row publishes. `fluent` makes the same call at the same
            # point in its own loop, through the same function — `OI-144`'s lesson about two
            # engines and one piece of evidence.
            path, query = query_entries(path)
            # Checkpoint ruling I1: any DECLARED capture that failed to
            # resolve drops the *row's* resolution, even when the url itself
            # read fine — `path` still carries the known template regardless
            # (it is the url's own answer, untouched by a body/response
            # capture's own failure), but a resolved row promises every
            # declared capture was read, not only the url. `path` stays
            # NULL-safe: this only ever narrows resolution from `resolved`
            # to `unresolved`, never the other way. A `record_arg` row's own
            # payload is exactly as "declared" as a `body_arg` row's
            # (`body_declared` stands in for either), so a linked
            # constructor whose payload slot could not be read narrows this
            # row's resolution the same way.
            captures_read = (
                (row_verb is not None or verbless)
                # The descriptors are what these captures PRODUCED, and passing them is
                # what stops a row claiming a read failure over a column that was read
                # (`OI-77`, W43's review).
                and _capture_resolved(body_declared, body_argument, request_shape)
                and _capture_resolved(
                    method.get("response_arg") is not None, response_argument, response_shape
                )
            )
            # **THE ROW CARRIES THE ADDRESS'S OWN WORD** (spec 2026-10-18 §5), where it
            # used to recompute `resolved`/`unresolved` from it. The two agree on both
            # words the readers answered before, and the pass-through is what lets `url_of`
            # add a third: `partial`, for an address the walk assembled and read part of —
            # `{}/services/admin`. `resolved` would promise the whole address and
            # `unresolved` denies the half that WAS read, which is what made real paths
            # invisible.
            #
            # I1's rule is untouched and is the other half of the condition: every declared
            # capture must still have read, so `partial` is a statement about the ADDRESS
            # and never a licence for an unread body.
            resolution = (
                url_resolution
                if captures_read and url_resolution != str(Resolution.UNRESOLVED)
                else str(Resolution.UNRESOLVED)
            )
            if position in unowned_paths:
                resolution = weaker(resolution, str(Resolution.PARTIAL))
            elif position in branched_paths:
                resolution = weaker(resolution, str(Resolution.NARROWED))
            # Only a *whole* resolved wire identity dedups, so an unreadable
            # verb keeps each row its own for the same reason an unreadable
            # url does: `NULL = NULL` is unknown in the table this batch is
            # inserted into, and two calls whose verbs nobody could read are
            # not known to be the same call. A verbless row dedups on
            # `(protocol, row_direction, path)` alone — there is no method to
            # distinguish them by — hence `verb or ""` rather than `verb`:
            # every shipped HTTP row declares `http_method` or `method_arg`,
            # so `verbless` is always False and `verb` is never None
            # wherever this key is built for them, making `verb or ""` equal
            # to `verb` and this change a no-op for those catalogs; likewise
            # no shipped row declares its own `direction`, so `row_direction`
            # is always `catalog.direction` there too.
            row = {
                "protocol": catalog.protocol,
                "direction": row_direction,
                "method": row_verb,
                "path": path,
                "handler": caller if inbound else None,
                "caller": None if inbound else caller,
                "peer": peer,
                "handler_signature": None,
                "resolution": resolution,
                "evidence": "compiler",
                "catalog_id": catalog.id,
                "request_shape": request_shape,
                "response_shape": response_shape,
                "consumes": None,
                "produces": None,
                "path_kind": None,
                "method_kind": None,
            }
            if path is not None and (verb is not None or verbless):
                # F5 §6.1 rule 1 (W27 fix): `caller` and `peer` are IN the key. Without
                # them `seen` spans the whole module, so a second caller reaching one
                # path was dropped outright — measured on a two-caller probe, two hosts
                # (`alpha.internal`, `bravo.internal`) and one path derived ONE row with
                # `bravo` gone: no row, no peer, no gap, no question. That is the RC-5
                # defect W27 removed from the inbound/outbound merge, in this engine, and
                # with a worse failure mode — the merge at least carried the caller onto
                # the surviving row.
                #
                # "Collapse only within one caller, where both sides are observable"
                # (§6.1): one method calling one target twice is still one row, because
                # the caller and the peer are equal there.
                key = (catalog.protocol, row_direction, row_verb or "", path, caller, peer)
                if key in seen:
                    # One identity read on several paths: the strongest word stands. An exact
                    # path proves the value; a path read on routes not told apart (or less)
                    # approximates the same value and adds nothing.
                    kept = seen[key]
                    if weaker(kept["resolution"], resolution) != resolution:
                        # The stronger row's CONTENTS, so its word never sits over columns the
                        # other site left unread; the kept row keeps its place in the output.
                        kept.clear()
                        kept.update(row)
                    continue
            # Below the dedup `continue`: a row the key already saw writes no second copy
            # of its own query parameters either. **Masked HERE, where the value is read**,
            # which is `schema.sql`'s invariant and the reason `query_entries` hands back
            # pairs rather than rows — `?access_token=sk-live-…` is an ordinary way to write
            # an outbound call, the redactor keys on the parameter's own name, and this table
            # is exported whole.
            for name, value in query:
                metadata.append(
                    {
                        "protocol": catalog.protocol,
                        "direction": row_direction,
                        "method": row_verb,
                        "path": path,
                        "caller": caller,
                        "kind": QUERY_KIND,
                        "name": name,
                        "value": None if value is None else _REDACTOR.redact_value(name, value),
                        # An unread value is `unresolved` and not a missing entry: *this call
                        # sends a `petId` parameter whose value we could not read* is a
                        # different statement from *it sends none*, which is the distinction
                        # the trust columns exist for (`fluent._metadata_row`).
                        "resolution": str(
                            Resolution.UNRESOLVED if value is None else Resolution.RESOLVED
                        ),
                        "evidence": "compiler",
                        # An entry a call SENDS enforces nothing (spec 2026-09-19 §5a), and
                        # the key is present because a row missing a declared struct key takes
                        # the per-value retry route the pipeline test forbids.
                        "requirement": None,
                    }
                )
            rows.append(row)
            if path is not None and (verb is not None or verbless):
                seen[key] = row

    workspace.derive("call_endpoints", rows=rows)
    # After the endpoints, never before, and empty writes nothing — `fluent`'s rule and
    # `record_open_questions`' discipline. The RESET is the pipeline's, once per resolve:
    # several passes write this table and a reset owned by any one of them would erase
    # whichever ran first.
    if metadata:
        workspace.derive("endpoint_metadata_insert", rows=metadata)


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

    Only an address read in full and naming no peer moves — `fluent._against_client_base`'s
    rule, and the decision is the same shared one (`shapes.client_base.against_client_base`):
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


def _refuse_options_rung(declared: Mapping[str, Any] | None, catalog: Catalog) -> None:
    """Refuses an options-object `client_base` (`setters`, `fill_authority`), whatever its
    `client_arg`: this style reads a block ladder's base and joins it with
    `against_client_base`, and its call has no chain whose root a client could be the receiver
    of. A block ladder naming `client_arg: receiver` is already refused by `client_base_of`,
    which reads a block ladder's client at an argument index only."""
    if declared is None:
        return
    if "setters" in declared:
        raise CatalogError(
            f"loading catalog {catalog.source}: `client_base` is an options-object rung or "
            f"names `client_arg: {CLIENT_IS_RECEIVER}`, which only the `fluent` style reads "
            f"(D02 §2); a `single_call` client base is a block ladder at an argument index"
        )


def _validate_client_rows(rows: list[dict[str, Any]], declared: Any, catalog: Catalog) -> None:
    """Refuses a broken `request_url` or `address_parts` before any call site is matched, the
    `_validate_methods` discipline: `request_url` through the client base's own reader, which
    also refuses it on a catalog with no base to join; `address_parts` as a non-empty list of
    argument positions."""
    for row in rows:
        where = f"loading catalog {catalog.source}: `{row['name']}`"
        request_url_of(row, declared, where)
        case = row.get(_METHOD_CASE)
        if case is not None and (case not in _METHOD_CASES or "method_arg" not in row):
            raise CatalogError(
                f"{where} declares `{_METHOD_CASE}: {case!r}`, which is one of "
                f"{list(_METHOD_CASES)} beside a `method_arg` (D02 §2's single_call style)"
            )
        parts = row.get(_ADDRESS_PARTS)
        if parts is not None and not (
            isinstance(parts, list)
            and parts
            and all(isinstance(p, int) and not isinstance(p, bool) and p >= 0 for p in parts)
        ):
            raise CatalogError(
                f"{where} declares `{_ADDRESS_PARTS}: {parts!r}`, which is a non-empty list of "
                f"argument positions (D02 §2's single_call style)"
            )


def _matching_method(
    rows: list[dict[str, Any]], name: str, descriptor: Any, arguments: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The one `methods` row matching a call site's own name, argument count
    (D02 §2's `arity`) and, where any candidate row declares one, the target's
    own JVM `descriptor` — first match wins. A row without `arity` matches
    every overload, which is what kept the 2C catalogs parsing unchanged when
    the key arrived. *No shipped catalog relies on that any more: every
    `matches.methods` row declares both `arity` and `descriptor` — 96 declared
    descriptors across the 14 catalogs that declare any, recounted by F2 §4.1's own
    collision sweep (this said "75 rows across the 55 shipped catalogs", which was
    stale in the count and wrong in the denominator: descriptors have never appeared
    in more than a quarter of the catalogs), and
    `tests/architecture/test_catalog_descriptor_coverage.py` is the ratchet that
    keeps it so. This sentence claimed the opposite until the 2O documentation
    sweep (`A-Mi13`). The ratchet reaches this grammar only; the other
    call-matching grammars are `A-Mi19`.* The permissive branch stays because a
    hand-built catalog in a test may still omit the key; a catalog that needs to
    tell `send(topic, payload)` from `send(topic, key, payload)` apart writes
    one row per arity instead, and
    this is the scan that replaces the old dict-by-name (`:40` before Task 6),
    which could only ever keep one row per name.

    **Arity alone cannot separate same-arity overloads, and where it cannot,
    an unmatched call derives NOTHING** (2O Task 7 review, Critical 1).
    `RabbitTemplate.convertAndSend` overloads at arity 2 as both
    `(String routingKey, Object message)` and `(Object message,
    MessagePostProcessor after)`; first-match-wins on name+arity handed the
    second call's PAYLOAD to a row declaring `channel_arg: 0`, publishing a
    message body as a destination at `resolved`/`compiler`. So once ANY
    candidate row for this name and arity declares `descriptor`, that arity is
    CLAIMED: a call whose own descriptor matches none of them falls through to
    no row at all rather than to a descriptor-less sibling, because falling
    through is exactly the fabrication the key exists to stop. The cost is a
    stated under-report — the unclaimed overloads derive nothing where they
    used to derive an `unresolved` row — which is §8's honest direction and a
    `docs/COVERAGE.md` boundary, not a silent miss.

    `descriptor`'s PARAMETER PORTION is compared against the call's own
    `target.descriptor` (`storage/duckdb/schema.sql:243`), which is the ERASED
    JVM descriptor: it discriminates the declared parameter types of an
    overload, never the payload's own type (`_IdentityFacts` below reads the
    caller's signature for that, and says why). *This said "compared verbatim"
    until F2 §4.1 — the return type is in the descriptor and is NOT part of
    method identity (JLS 8.4.2), and comparing it tied every row to a library
    version by accident.*"""
    candidates = [
        row for row in rows if row["name"] == name and row.get("arity") in (None, len(arguments))
    ]
    # PARAMETER TYPES only, not the whole descriptor (F2 §4.1, JLS 8.4.2). A method is
    # identified by its name and parameter types; the return type is in the JVM
    # descriptor and is not part of the signature. Comparing whole descriptors made
    # every row version-dependent by accident — a library changing a return type changes
    # nothing in its callers' source and the descriptor entirely, which is why every
    # Spring Kafka 2.x producer derived NOTHING: ten rows here declare
    # `CompletableFuture`, the 3.x return, and 2.x returns `ListenableFuture`.
    #
    # Measured before the change, over all 96 declared descriptors in the 14 catalogs
    # that declare any: dropping the return type creates **zero** collisions — no two
    # rows share a catalog, owner, name and parameter list while differing only in what
    # they return. A covariant-return bridge does put two such methods in one class
    # file, but call sites are disambiguated by OWNER, which is already part of this
    # match, and both are semantically one method because the bridge delegates.
    wanted = parameter_types(str(descriptor)) if descriptor is not None else None
    for row in candidates:
        if _DESCRIPTOR in row and parameter_types(str(row[_DESCRIPTOR])) == wanted:
            return row
    if any(_DESCRIPTOR in row for row in candidates):
        return None
    return candidates[0] if candidates else None


def _validate_methods(rows: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `methods` row before any call site is matched — the
    `chains._validate_steps` precedent: an unchecked value does not stay in
    the file (`ports/catalogs.py`'s own discipline), so this runs once, at
    `run` start, over every declared row, rather than lazily on whichever
    row a call site happens to reach first.

    `url_arg` and `channel_arg` name the same capture (D02 §2); a row
    declaring both is a broken catalog, not two pieces of evidence. A row's
    own `direction`, where declared, still has to be one of D00's closed
    Direction values — the catalog-level `direction` is checked at load time
    (`yaml_source.py`'s `_closed`), but a row's override lives inside
    `matches`, opaque to that loader-level check, so it is checked here
    instead. `record_arg` (Task 7) IS the channel+payload source — a row
    declaring it alongside `url_arg`/`channel_arg`/`body_arg`/`response_arg`
    is contradictory evidence, not a richer row. `channel_via` (Task 7's
    linked-call follow) says HOW to read an instance already named by
    `channel_arg` — it is not itself a position, so a row declaring it
    without one is missing the position it describes; each declared form
    must be `{owner, method, arg: int|"all_strings"}`, the same shape
    discipline `record_wrappers` entries keep.

    `channel_via` alongside `url_arg` is refused too (final review, minor
    10): `linked_channels` reads a linked call's own argument through
    `channel_of` — verbatim, `peer` unconditionally NULL — which is
    `channel_arg`'s reader, while `url_arg` asks for CP-2's peer/path split.
    A row declaring both asks for one destination to be read two
    incompatible ways depending on which rung of the ladder answered, and
    the ladder's own fallback would silently drop the split the row asked
    for. No shipped catalog declares the pair; this refuses the file rather
    than letting the contradiction pick a reader at derive time."""
    for row in rows:
        if (
            isinstance(row.get("channel_arg"), list)
            and {"channel_via", _ADDRESS_ARG_2, _ADDRESS_PARTS} & row.keys()
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares a LIST "
                f"`channel_arg` beside `channel_via`, `{_ADDRESS_ARG_2}` or `{_ADDRESS_PARTS}` "
                f"— the list reads one destination from the first slot the call writes, and "
                f"the other three read it from a linked call, pair a second one, or read the "
                f"text at one position (D02 §2, ruled 2026-12-02)"
            )
        if "url_arg" in row and "channel_arg" in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares both "
                f"`url_arg` and `channel_arg` — they name the same capture (D02 §2's "
                f"single_call style)"
            )
        # `lambda_arg`/`lambda_steps` (`OI-74`, W57) are one declaration in two
        # halves: WHICH argument is the builder lambda, and WHAT to read inside
        # it. Either alone is a row that says it reads a destination somewhere and
        # never names the place, which derives an unresolved row while LOOKING
        # like it declares an address — the shape `address_declared` would then
        # count as declared and the reader would never fill.
        if (_LAMBDA_ARG in row) != (_LAMBDA_STEPS in row):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_LAMBDA_ARG}` without `{_LAMBDA_STEPS}` or the reverse — one names the "
                f"argument that IS the builder lambda and the other what to read inside it, "
                f"and a row carrying only one of them names no readable position at all "
                f"(D02 §2, `OI-74`)"
            )
        # The lambda IS the whole call, so nothing is left at the call site for an
        # outer position to name — and the engine relies on that: it swaps the whole
        # resolution FRAME to the lambda's, which would silently misresolve any
        # argument still belonging to the enclosing method (W57 review, Critical 1).
        outer = {
            "url_arg",
            "channel_arg",
            "body_arg",
            "record_arg",
            "response_arg",
            "channel_via",
            _ADDRESS_ARG_2,
        } & row.keys()
        if _LAMBDA_ARG in row and outer:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_LAMBDA_ARG}` beside {sorted(outer)} — a builder lambda IS the whole "
                f"call, so every position is read inside it, and the values inside belong "
                f"to a different frame from the ones outside (D02 §2, `OI-74`)"
            )
        if _LAMBDA_STEPS in row and not row[_LAMBDA_STEPS]:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares an EMPTY "
                f"`{_LAMBDA_STEPS}` — the row then says it reads a position inside the "
                f"lambda and names none, which is the shape the paired-key refusal above "
                f"exists to prevent (D02 §2, `OI-74`)"
            )
        for step in row.get(_LAMBDA_STEPS, ()):
            if "owner" not in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: a `{_LAMBDA_STEPS}` entry on "
                    f"`{row['name']}` names no `owner` — a step matched on NAME alone "
                    f"reads any call in the body that happens to share it, on any type, "
                    f"which publishes an unrelated literal as this row's destination "
                    f"(D02 §2, `OI-74`; W57 review)"
                )
            if "method" not in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: a `{_LAMBDA_STEPS}` entry on "
                    f"`{row['name']}` names no `method` — a step is matched by the name of "
                    f"the builder method called inside the lambda, and one without a name "
                    f"matches every call in the body (D02 §2, `OI-74`)"
                )
            if not {"channel_arg", "body_arg"} & step.keys():
                raise CatalogError(
                    f"loading catalog {catalog.source}: the `{_LAMBDA_STEPS}` entry "
                    f"`{step['method']}` on `{row['name']}` declares neither `channel_arg` "
                    f"nor `body_arg` — a step that reads nothing is a name with no consumer "
                    f"(D02 §2, `OI-74`)"
                )
            if "url_arg" in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: the `{_LAMBDA_STEPS}` entry "
                    f"`{step['method']}` on `{row['name']}` declares `url_arg` — a "
                    f"destination read inside a builder lambda is an opaque CHANNEL, kept "
                    f"whole, and CP-2's peer/path split has nothing to say about it. Use "
                    f"`channel_arg` (D02 §2, `OI-74`)"
                )
        if "channel_via" in row and "channel_arg" not in row and "url_arg" not in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares `channel_via` "
                f"without `channel_arg`/`url_arg` — `channel_via` says how to read an "
                f"instance already named by one of those, never a destination position on "
                f"its own (D02 §2's single_call style)"
            )
        if "channel_via" in row and "url_arg" in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares `channel_via` "
                f"together with `url_arg` — `channel_via` pairs with `channel_arg`'s "
                f"verbatim destination reader, and `url_arg`'s CP-2 peer/path splitter "
                f"cannot be mixed with it on one row (D02 §2's single_call style)"
            )
        for entry in _channel_via_entries(row):
            valid = (
                isinstance(entry, dict)
                and isinstance(entry.get("owner"), str)
                and isinstance(entry.get("method"), str)
                and (entry.get("arg") == "all_strings" or isinstance(entry.get("arg"), int))
                and valid_via_arity(entry)
            )
            if not valid:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares a "
                    f"`channel_via` entry that must be `{{owner, method, "
                    f'arg: int|"all_strings", arity?: int, class_arg?: int}}`, got {entry!r}'
                )
        if _ADDRESS_ARG_2 in row:
            # The second half of a PAIR, so it means nothing without the
            # first. Read as "no pair", a stray `address_arg_2` would publish
            # the exchange alone as the whole identity — a destination the
            # broker does not route to, at `resolved` where nothing downstream
            # can tell it from an observation.
            if "channel_arg" not in row:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`{_ADDRESS_ARG_2}` without `channel_arg` — it names the SECOND half of a "
                    f"composite destination, never a position on its own (D02 §2's single_call "
                    f"style)"
                )
            # `url_arg` asks for CP-2's peer/path split and `channel_via` for a
            # linked-call read; neither has an answer for half of a pair, so a
            # row declaring either with this one states two incompatible
            # readers for one destination. Refused rather than resolved by a
            # precedence nobody wrote down — the `channel_via`/`url_arg`
            # precedent above, for the same reason.
            paired_conflicts = [key for key in ("url_arg", "channel_via") if key in row]
            if paired_conflicts:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`{_ADDRESS_ARG_2}` together with {', '.join(paired_conflicts)} — a paired "
                    f"destination is read verbatim on both halves, and neither of those readers "
                    f"can answer for half of one (D02 §2's single_call style)"
                )
        if _DESCRIPTOR in row and not (
            isinstance(row[_DESCRIPTOR], str)
            and row[_DESCRIPTOR].startswith("(")
            # `)` as well as `(` since F2 §4.1: the match now PARSES the parameter
            # portion out, so a value with no `)` raises where it used to merely fail
            # to match — and it would raise from `domain/symbols.py`, naming neither
            # the catalog nor the row. A load-time refusal names both.
            and ")" in row[_DESCRIPTOR]
        ):
            # Checked rather than trusted, because the failure is INVISIBLE:
            # a `descriptor` that no call site can ever equal claims its arity
            # all the same (`_matching_method` above), so the whole overload
            # set silently derives nothing. A target descriptor always opens
            # its parameter list with `(`, which is the cheapest check that
            # separates a real one from a source-level signature someone wrote
            # from memory.
            #
            # The MESSAGE names no language, deliberately (ARCHITECTURE §10,
            # and `test_jvm_names_stay_in_the_jvm_extractor` enforces it on
            # string literals): `descriptor` is whatever the extractor for the
            # module's own language records at `target.descriptor`, and this
            # engine may not assume which one that is.
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_DESCRIPTOR}: {row[_DESCRIPTOR]!r}`, which is not a method "
                f"descriptor — its parameter portion is compared against a call site's own "
                f"`target.descriptor`, so it must be spelled the way the extractor "
                f"records one, opening with `(` (D02 §2's single_call style)"
            )
        if "record_arg" in row:
            conflicts = [
                key
                for key in ("url_arg", "channel_arg", _ADDRESS_ARG_2, "body_arg", "response_arg")
                if key in row
            ]
            if conflicts:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`record_arg` together with {', '.join(conflicts)} — the record IS "
                    f"the channel+payload source (D02 §2's `record_arg`)"
                )
        _validate_identity(row, catalog)
        direction = row.get("direction")
        if direction is not None and direction not in _DIRECTIONS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`direction: {direction}`, which is not one of {', '.join(_DIRECTIONS)} "
                f"— D00's closed sets are closed (NFR-5)"
            )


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


def _default_address(matches: dict[str, Any], catalog: Catalog) -> dict[str, Any] | None:
    """Form 2's declaration, refused at run start where its shape cannot be
    honoured — the `_validate_methods` discipline. A block naming no method,
    or naming a position that is not one, would silently resolve every
    address-less call to nothing, which is indistinguishable from the catalog
    never declaring the word at all."""
    declared = matches.get(_DEFAULT_ADDRESS)
    if declared is None:
        return None
    valid = (
        isinstance(declared, dict)
        and set(declared) == _DEFAULT_ADDRESS_KEYS
        and isinstance(declared.get("method"), str)
        and isinstance(declared.get("arg"), int)
        and not isinstance(declared.get("arg"), bool)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_DEFAULT_ADDRESS}` must be "
            f"`{{method: str, arg: int}}`, got {declared!r} (2I design §4)"
        )
    return dict(declared)


def _address_separator(
    matches: dict[str, Any], methods: list[dict[str, Any]], catalog: Catalog
) -> str | None:
    """The character joining the two halves of a PAIRED destination, checked
    against the rows that need it — the `_validate_methods` discipline, and
    the same stakes `annotation_driven.py::_validate_naming` names for
    `path_separator`.

    Declared with no row naming `address_arg_2` is a key this catalog never
    reads, refused rather than ignored: a file whose author believed they had
    asked for a composite identity would otherwise get the first half alone,
    with nothing saying so. Declared as anything but exactly one STRING
    character is refused for `path_separator`'s reason — a YAML int or bool
    coerces to text and would join two halves with a character nobody wrote,
    composing a destination the broker does not route to.
    """
    declared = matches.get(_ADDRESS_SEPARATOR)
    if not any(_ADDRESS_ARG_2 in row for row in methods):
        if declared is not None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS_SEPARATOR}: {declared!r}` is "
                f"declared with no `methods` row naming `{_ADDRESS_ARG_2}` — it describes how a "
                f"composite destination composes, and this catalog reads none (D02 §2's "
                f"single_call style)"
            )
        return None
    if not isinstance(declared, str) or len(declared) != 1:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS_SEPARATOR}: {declared!r}` is not a "
            f"single character — what joins the two halves of a composite destination is catalog "
            f"data, and a value that isn't exactly one character would compose a destination "
            f"nothing routes to (D02 §2's single_call style)"
        )
    return declared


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


def _validate_identity(row: dict[str, Any], catalog: Catalog) -> None:
    """Refuses a form 1 rule whose shape the resolution cannot honour — the
    `_validate_methods` discipline, and the same stakes `annotation_driven.py::
    _validate_naming` names: every check here catches a file that would derive
    a quietly WRONG identity rather than fail, and a wrong one is published at
    `resolved`/`compiler` where nothing downstream can tell it from an
    observation.

    A missing or misspelled key would leave the rule reading NULL and naming
    nothing, which is indistinguishable from a catalog that never asked. An
    unrecognised `format` would fall through to the bare name, silently
    dropping the scope the file asked for. And a `format` without a
    `qualifier_from` — or the reverse — states half a composition: the two
    are declared together or not at all, exactly as `qualifier_format` and
    `qualifier_from` are on the annotation-driven side."""
    rule = row.get(_IDENTITY)
    if rule is None:
        return
    if "record_arg" in row:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` "
            f"together with `record_arg` — the record IS the payload source, so the two "
            f"name one capture twice (D02 §2's single_call style)"
        )
    if "body_arg" in row:
        # The same collision as `record_arg`, and it became reachable with `OI-77`
        # (W44's review). The identity rule resolves the payload from the argument's
        # DECLARED TYPE, and the run loop falls back to it whenever `body_arg` read
        # nothing — so a row declaring both would hand that fallback descriptor to
        # `_capture_resolved` and answer `resolved` over a body capture that genuinely
        # failed. No shipped catalog declares the pair; refusing it at load is what
        # keeps that true, rather than a comment asking the next author to know.
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` "
            f"together with `body_arg` — the identity rule already resolves the payload "
            f"from the argument's declared type, so the two name one capture twice and "
            f"the row would report a failed body capture as resolved (D02 §2)"
        )
    keys = set(rule) if isinstance(rule, dict) else set()
    valid = (
        isinstance(rule, dict)
        and _IDENTITY_REQUIRED <= keys <= (_IDENTITY_REQUIRED | _IDENTITY_OPTIONAL)
        and isinstance(rule.get("arg"), int)
        and not isinstance(rule.get("arg"), bool)
        and names_a_type(rule.get("annotation"))
        and isinstance(rule.get("name_from"), str)
        and isinstance(rule.get("qualifier_from", ""), str)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` that "
            f"must name `arg` (int), `annotation` (a type or a list of them) and "
            f"`name_from`, optionally "
            f"`qualifier_from` and `format`, got {rule!r} (2I design §4)"
        )
    fmt = rule.get("format")
    if ("qualifier_from" in rule) != ("format" in rule):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares one of "
            f"`qualifier_from`/`format` on `{_IDENTITY}` without the other — a scope and "
            f"how it composes are one declaration (2I design §4)"
        )
    if fmt is not None and fmt not in _IDENTITY_FORMATS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares "
            f"`{_IDENTITY}.format: {fmt}`, which is not one of "
            f"{', '.join(sorted(_IDENTITY_FORMATS))} (2I design §4)"
        )


def _wrappers_of(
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
        (_catalog_symbol(entry["subtype"]), _catalog_symbol(entry["supertype"]))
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


def _written_slot(site: Mapping[str, Any], reference: Any) -> int | None:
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


def _producer_conforms(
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
    if producer is None or not producer.get(_DESCRIPTOR):
        return True
    returned = returned_type(str(producer[_DESCRIPTOR]))
    if returned is None:
        return True
    return _conforms(returned, _catalog_symbol(declared[slot]), catalog.type_model)


def _channel_via_entries(method: dict[str, Any]) -> list[Any]:
    """`channel_via`'s `{owner, method, arg}` | `[{...}, ...]` grammar,
    normalized to a list without touching the entries themselves — shared by
    `_validate_methods` (which must not crash reading `owner`/`method` off a
    malformed entry) and `_channel_via_forms` below (which converts each
    `owner` once a row is already known-valid)."""
    via = method.get("channel_via")
    if via is None:
        return []
    return via if isinstance(via, list) else [via]


def _channel_via_forms(method: dict[str, Any]) -> list[dict[str, Any]]:
    """Task 7's `channel_via` entries, each declared `owner` converted to
    the SCIP symbol form once. Only ever called on a row `_validate_methods`
    already passed, from the `methods` normalization at `run` start."""
    return [
        {
            "owner": _catalog_symbol(entry["owner"]),
            "method": entry["method"],
            "arg": entry["arg"],
            **({"arity": entry["arity"]} if "arity" in entry else {}),
        }
        for entry in _channel_via_entries(method)
    ]


def _validate_record_wrappers(rows: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `record_wrappers` block before any call site is
    matched — the same `_validate_methods` discipline, applied to the
    catalog-level block a `record_arg` row's lookup depends on. Each entry
    must be `{type, channel_ctor_arg, payload_ctor_arg, descriptor?}`: `type` a
    string, `channel_ctor_arg` an int, `payload_ctor_arg` either an int or the
    literal string `"last"` (the constructor's own final argument), and
    `descriptor` — optional — the JVM descriptor of the one overload this entry
    is about — anything else is a broken catalog, never a silent no-op once a
    call site reaches it.

    `descriptor` exists because `"last"` is a claim about a type's WHOLE
    constructor set and one measured set disagrees with it (CP-34): two of
    `ProducerRecord`'s six put `Iterable<Header>` last, so `"last"` read the
    headers as the payload there. Arity cannot separate those two from the
    correct ones — two five-argument overloads answer differently — so the
    discriminator is the descriptor."""
    for wrapper in rows:
        payload_ctor_arg = wrapper.get("payload_ctor_arg")
        descriptor = wrapper.get("descriptor")
        valid = (
            isinstance(wrapper.get("type"), str)
            and isinstance(wrapper.get("channel_ctor_arg"), int)
            and (isinstance(payload_ctor_arg, int) or payload_ctor_arg == "last")
            and (descriptor is None or (isinstance(descriptor, str) and ")" in descriptor))
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: a `record_wrappers` entry must be "
                f'`{{type, channel_ctor_arg: int, payload_ctor_arg: int|"last", '
                f"descriptor?: str}}`, got {wrapper!r}"
            )


def _record_arguments(
    record: dict[str, Any] | None,
    record_wrapper_args: dict[str, list[tuple[str | None, int, int | str]]],
    facts: CallFacts,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """A `record_arg` row's channel and payload arguments (D02 §2's
    `record_wrappers`, Task 7): the record argument's own linked
    constructor — the same one-hop `contracts._linked_constructor` already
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
    constructor = _linked_constructor(symbol, record.get("source"), facts)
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
    channel_argument = _arg_at(ctor_arguments, channel_ctor_arg)
    if isinstance(payload_ctor_arg, int):
        payload_index: int | None = payload_ctor_arg
    else:
        payload_index = len(ctor_arguments) - 1 if ctor_arguments else None
    if payload_index is None or payload_index == channel_ctor_arg:
        payload_argument = None
    else:
        payload_argument = _arg_at(ctor_arguments, payload_index)
    return channel_argument, payload_argument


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


def _verb_from_answer(answer: Any, case: Any = None) -> str | None:
    """The verb a walked binding holds at the `method_arg` slot: an `enum` constant the
    walk carried as a `symbol` literal (`org/springframework/http/HttpMethod#POST.` reads
    as `POST`, exactly as `_verb_of` reads the same symbol off a call-site argument), or a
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


def _verb_of(method: dict[str, Any], arguments: list[dict[str, Any]]) -> str | None:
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
    arg = _arg_at(arguments, method.get("method_arg"))
    if arg is not None and arg.get("kind") == "string" and isinstance(arg.get("value"), str):
        # A verb the code states as text (plan 3 ruling R10), as the library sends it.
        return _cased(str(arg["value"]), method.get(_METHOD_CASE))
    if arg is None or arg.get("kind") != "enum" or not arg.get("symbol"):
        return None
    return member_name(str(arg["symbol"]))


def _first_written_reference(arguments: list[dict[str, Any]], slots: Any, read: Any) -> Any:
    """The first reference of a LIST of slots the call writes, in the library's own precedence
    (plan 3 ruling R11; `channel_arg` takes the same list, ruled 2026-12-02), or a single
    reference as it stands. `read` says what written means (`_arg_at`, `argument_slot`)."""
    if not isinstance(slots, list):
        return slots
    return next((slot for slot in slots if read(arguments, slot) is not None), None)


def _first_written(arguments: list[dict[str, Any]], slots: Any) -> dict[str, Any] | None:
    """The argument the first written slot names, or None where the call writes none."""
    return _arg_at(arguments, _first_written_reference(arguments, slots, _arg_at))


def _body_of(arguments: list[dict[str, Any]], declared: Any) -> tuple[dict[str, Any] | None, bool]:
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
        found = _first_written(arguments, declared)
        return found, found is not None
    found = _arg_at(arguments, declared)
    if isinstance(declared, dict) and found is None:
        return None, False
    return found, True
