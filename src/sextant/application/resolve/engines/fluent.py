"""fluent engine for endpoint derivation (D02 §2's `fluent` style).

No single call carries the declaration here — the request is assembled
across several calls on a builder, so the derivation is a walk over one
caller's own `call_sites` (`shapes/chains.py`, which documents the walk:
roots, steps, terminals, the backward prefix). This engine turns each
executable chain's end the walk yields into its endpoint row — one endpoint
per path that ever reached a terminal; a chain that never reaches a terminal
derives nothing (D02 §4's "the true answer").

Shares `argument_descriptor`, `url_of` and `supertypes_of` verbatim with
`single_call` (`shapes.arguments`) — the same D00 §5 argument grammar,
resolved here off a captured step argument rather than a `methods` row's
positional slot.
"""

import itertools
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import Any, cast

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import Dispatch, dispatch_of
from sextant.application.resolve.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.open_questions import record_open_questions
from sextant.application.resolve.parameter_markers import (
    parameter_markers,
    producing_calls,
    recipe_sites,
)
from sextant.application.resolve.registration_conditions import (
    Conditions,
    Conjunction,
    Existence,
    Site,
    conditions_of,
    environments_of,
    existence_rows,
    settings_reads_of,
)
from sextant.application.resolve.request_requirements import (
    ParameterReading,
    ParameterRules,
    body_field_requirement,
    method_reads,
    parameter_rules,
    read_dependant,
    read_parameters,
    request_param_calls,
    request_param_rows,
)
from sextant.application.resolve.shapes.arguments import (
    _CAPTURED_AT,
    _HOLE,
    _UNREADABLE_HOST,
    QUERY_KIND,
    TYPE_FORM,
    CallFacts,
    CarrierRules,
    FieldFacts,
    _address_read,
    _arg_at,
    _capture_resolved,
    _holes,
    _string_value,
    _walked_channels,
    _walked_with,
    argument_descriptor,
    bound_call_site_index,
    carries_expression,
    channels_of,
    declared_parameters_of,
    field_facts,
    query_entries,
    split_url,
    supertypes_of,
    type_form_reference,
    url_of,
    with_authority,
)
from sextant.application.resolve.shapes.chains import (
    _ARG_REFERENCE,
    _COLLECTED,
    _COMPOSE,
    _DIRECTION,
    _EXECUTED_BY,
    _LINK_SENDER,
    _READS_LINK,
    _UNRESOLVED_ARGUMENT,
    CLASS_PATH,
    HANDLER_THROUGH,
    NARROWED_BY,
    VERBS_TO_READ,
    ChainEnd,
    HandlerClass,
    _captured_at,
    _declared_entries,
    _listed_verbs,
    _matching_root,
    _method_symbols,
    _resolve_captures,
    _resolves_beans,
    _site_key,
    _valid_verb_list,
    chain_ends,
    class_field,
    configuring_calls,
    respell_verb,
)
from sextant.application.resolve.shapes.class_paths import class_label_rules, class_path
from sextant.application.resolve.shapes.client_base import (
    CLIENT_IS_RECEIVER,
    FILL_AUTHORITY,
    against_client_base,
    client_base_of,
    client_defaults,
    options_parts,
)
from sextant.application.resolve.shapes.contracts import (
    _body_type,
    _path_variables,
    body_calls_of,
    is_scalar,
    payload_descriptor,
)
from sextant.application.resolve.shapes.expansion import (
    ModelFields,
    _enum_symbols,
    _rules_of,
    model_fields,
)
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EMPTY_PATH,
    INVALID_RESPONSE_TYPE,
    NO_METHODS,
    SINGLE_SLASH,
    UNREAD_PREFIX,
    UNROOTED_PATH,
    WORDS,
    fallback_word,
    file_not_read,
    file_refusal,
    is_unrooted,
    join_prefix,
    media_columns,
    not_read_rows,
    refusal_rows,
    validated_verbless_serves,
    validated_word_fallback,
)
from sextant.application.resolve.shapes.member_values import (
    member_table,
    names_members,
    static_field_value,
)
from sextant.application.resolve.shapes.mounts import (
    ANY_ROUTER,
    CHAIN_RESULT,
    ROOT,
    UNREAD_PROGRAM,
    Mount,
    MountPath,
    MountReader,
    MountRule,
    MountRules,
    Place,
    Prefix,
    file_unread_prefix,
    mount_rules_of,
    mounts_a_router,
    programs_of,
    router_producers,
    same_router,
    unread_prefix_rows,
    weaker,
    with_heirs,
)
from sextant.application.resolve.shapes.pass_through import (
    ANSWERS,
    PASSES_ON,
    UNREADABLE,
    Handler,
    HandlerReader,
    PassThroughRule,
    exact_methods,
    file_unread,
    handler_outcomes,
    pass_through_of,
    unread_rows,
)
from sextant.application.resolve.shapes.rooting import (
    _catalog_symbol,
    catalog_symbols,
    router_object_of,
)
from sextant.application.resolve.shapes.route_expression import URL_IS_EXPRESSION, paths_of
from sextant.application.resolve.value_index import (
    ABSENT,
    EXPRESSION,
    INT,
    LITERAL,
    STRING,
    SYMBOL,
    UNPACKED_SLOT,
    Answer,
    ValueIndex,
    argument_slot,
)
from sextant.application.resolve.value_walk.index_build import cached_value_index
from sextant.application.resolve.value_walk.paths import Path
from sextant.application.resolve.value_walk.recipes import recipe_bodies
from sextant.application.resolve.value_walk.rows import (
    argument_reference,
    called_function,
    held_at_end,
)
from sextant.application.resolve.value_walk.terms import (
    CLASS_BODY,
    EXTERNAL,
    NO_WRITER,
    NON_ENUMERABLE,
    NOT_READABLE,
    RECEIVER,
    Producer,
)
from sextant.application.resolve.values import (
    Tests,
    decorators_passed,
    producer_paths,
    resolve_positions,
    resolve_positions_on_paths,
    undecorated_maker,
)
from sextant.application.resolve.written_types import bound_owner
from sextant.domain.closed_sets import (
    PATH_KIND_PATTERN,
    Direction,
    Evidence,
    Resolution,
    RootKind,
)
from sextant.domain.paths import canonical_http_path, serves_urls
from sextant.domain.redaction import REDACTED, Redactor
from sextant.domain.symbols import (
    ANY_TYPE,
    PY_SIGNATURE,
    UNION_TYPE,
    bare_descriptor,
    field_type,
    member_name,
    method_descriptor,
    method_name,
    names_a_type,
    owner_of,
)

# D00 §5's kind for an address the code ASSEMBLES. Spelled here because `_url_arguments`
# treats it as the catalog's own declared position rather than as a hop - see there.
_CONCAT = "concat"
# D00 §5's kind for a value the method was HANDED: by a caller, or by the site that created
# the lambda whose captured value it is. Read in `_url_arguments` by the same no-identity walk.
_PARAMETER = "parameter"
# D00 §5's kind for a value with several producers; one whose candidates carry the Python tests
# they are chosen under (`candidates[].guards`) is read by the same walk, per candidate.
_MERGE = "merge"

# The `read_by` end of the channel edge (spec 2026-09-21 §3b). The names the channel
# index already holds under it are read for the bean fold's name rung by
# `beans.known_channels`.
_READ_BY = "read_by"
# The edge's third role (§3b's reserved slot), and its first writer (fix round
# 1, finding 3): a `channel_link` captured AFTER a handler is that handler's
# OUTPUT channel, not the wire's feed.
_SENDS_TO = "sends_to"

_DIRECTIONS = sorted(member.value for member in Direction)

# F5 §6.2 (W29): the BUILT-IN rule set, used where a metadata value is read.
#
# The built-ins are the credential names — `authorization`, `token`, `secret`, `apikey`,
# `credential`, `password`, `passphrase`, `privatekey` — and the design's own position is
# that they are "exactly this table's shape", so nothing needed adding.
#
# **A module's own `.sextant.yml` `redact:` additions do NOT widen this** (`OI-71`), and
# that is a real limit rather than a decision: those additions reach the export's redactor
# through the composition root, and no redactor reaches a resolve engine. Threading one
# would widen all thirteen engines' signature for one engine's need. The direction of the
# gap is the safe one only because the built-ins already cover credential-named headers;
# a repository adding a pattern for a header name of its own gets no masking from it.
_REDACTOR = Redactor.from_rules()

# The captures that are parts of one address (2F design §4's base
# composition; `host` and `port`, Vert.x spec §3d) — `channel`'s alternative, and what
# `_validate_url_channel_exclusivity` weighs against it as a group.
_ADDRESS_FIELDS = ("base", "url", "host", "port", "options")
# The capture naming an options object a request is made FROM (Vert.x's `request(m,
# RequestOptions)`, spec §3d): read by the catalog's `client_base` setters, as the client's
# own options are, into the request's own parts.
_OPTIONS = "options"
# The parts of an options object that name a request's address, and the capture each fills
# where the chain captured none of its own.
_OPTION_CAPTURES = {"uri": "url", "host": "host", "port": "port"}

# A root's literal word saying where its chain is sent is not read here (`destination: unread`):
# the framework sends the request to an address the code hands it apart from the URL, so the
# row has no peer (Vert.x's `SocketAddress` forms, CP-56 rows 325-326).
_DESTINATION = "destination"
_UNREAD_DESTINATION = "unread"
# What a captured address IS (`url_is`, Vert.x spec §3a), a literal capture beside `url`, last
# wins: a regular expression the framework matches (`pattern`, the row's `path_kind`), or an
# address (`address`, the default), which a later step declares to undo an earlier pattern.
# A route expression (`expression`, D02) is read by its structural reads (`paths_of`) per
# destination: its exact paths are addresses, anything else the text as a pattern.
_URL_IS = {PATH_KIND_PATTERN: PATH_KIND_PATTERN, "address": None, URL_IS_EXPRESSION: None}
# A literal capture saying whether the chain serves at all (`serves`, Vert.x spec §3a): a
# step declaring `serves: false` (`disable()`) makes the chain derive nothing until a later
# step declares `serves: true`. A `poisons: [serves]` step ends it for good.
_SERVES = "serves"
# Which of several routes on one verb and path is tried first (Vert.x spec §3b): `order: argN`
# reads the literal order a route was given, `order: last` says it goes after every other.
_ORDER = "order"
_LAST = "last"
# An order the chain set that could not be read: it orders against nothing.
_UNREAD_ORDER = "unread"


# The capture names this engine's rows SHOW (the user's ruling of 2026-11-03, option A: a call on
# a branch that sets none of them is no split for the several-splits rule, `chain_ends`). Each is
# read into a column of `endpoints` or `endpoint_metadata` in `_derive`: the verb (`method`), the
# address (`path`, `peer`, `path_kind`, from the url, its parts, the options object a client was
# built from and the channel a messaging chain names), the payloads (`request_shape`,
# `response_shape`), the handler and its media (`consumes`, `produces`), whether and in which order
# the chain derives a row at all (`serves`, `order`), what a `collects` step gathers
# (`collected`, the metadata), and the recipes a route runs before its handler (`dependencies`,
# their parameters the metadata, plan 2026-11-08 N6). A column added to the row adds its
# capture here.
PUBLISHED_PARTS = frozenset(
    {
        "http_method",
        "url",
        "url_is",
        "base",
        "host",
        "port",
        "destination",
        "options",
        "channel",
        "channel_link",
        "channel_source",
        "routing_key",
        "exchange",
        "body",
        "response",
        "response_is",
        "handler",
        "consumes",
        "produces",
        "serves",
        "order",
        "collected",
        "dependencies",
    }
)
# The capture names a fluent step may carry that are no part of a row (review 3 re-review 2,
# m-3: every capture a step sets is in one set or the other, `tests/architecture/
# test_published_parts_are_complete.py`). Each says why:
# The capture key of the path parts a class row adds below the registered path.
PATH_TAIL = "\x00path_tail"
UNPUBLISHED_PARTS = frozenset(
    {
        # The ladder a `url` capture is read through where its argument is a call
        # (`chains._VIA_KEYS`): an instruction for reading the `url` part, which the same entry
        # captures, never a value of its own.
        "url_via",
        # The same ladder for the `channel` part.
        "channel_via",
        # The catalog's `supertype` beside a step's `handler` capture: an instruction for
        # reading the `handler` part as a class, never a value of its own.
        HANDLER_THROUGH,
        # The template a class in the `url` position is read by (`_class_paths`): an
        # instruction for reading the `url` part, never a value of its own.
        CLASS_PATH,
        # The path parts a class row adds below the registered path (`_with_tail`): a part of
        # the row's `url`, never a value of its own.
        PATH_TAIL,
    }
)


def run(workspace: Workspace, catalog: Catalog) -> None:
    """Derives one endpoint row per chain reaching a terminal, via the same
    `call_endpoints` insert-if-absent every style uses (D02 §5). `caller` is
    the calling method symbol; `handler` and `peer` follow the same rule
    `single_call` does — NULL unless the captured url is itself absolute
    (CP-2) — and `direction`/`protocol` are the catalog's own declared
    fields.

    A registration chain (spec 2026-09-21 §4) differs in three ways, each an
    optional word no request catalog spells: a root may carry its own
    `direction:`, an INBOUND chain's row carries the `handler` it captured,
    and a chain that captured a `channel_link` writes a `channel_bindings`
    `fed_by` edge — INSTEAD of a row when inbound (the join pass mints the
    row from the edge, so a linked adapter is never counted twice), beside
    its row when outbound (§3b: so the question is not asked).

    Since 2026-09-21 (Task 6) the field ladder's parameter rung answers in this
    engine as it does in `single_call`: an address handed in as the calling
    method's own `@Value` parameter — `uri(url)`, `new Adapter(ops, subscription)`
    — derives its `${…}` expression where it derived `unresolved`, and so does
    each element of a varargs slot. Every shipped fluent catalog sees it; it is
    more resolution in the direction the ladder already took, never a new claim
    (`_own_method`, `_address_read`).

    The walk is `shapes.chains.chain_ends`, which validates and reads the chain's own
    keys; this engine checks its own words first — a root's `direction:`, the
    `url`/`channel` exclusivity, `verb_values`, `client_base` — and derives from each
    end the walk yields."""
    matches = catalog.matches
    roots, bean_roots, steps = _declared_entries(catalog, workspace.once(dispatch_of))
    for root in matches.get("roots", []):
        _validated_direction(root, catalog)
    _validate_url_channel_exclusivity([*roots, *bean_roots], steps, catalog)
    verb_fields = _verb_fields(matches, catalog)
    refuses_unrooted = _refuses_unrooted_path(matches, catalog)
    verbless_serves = validated_verbless_serves(matches, catalog.source, "fluent")
    pathless_serves = _pathless_serves(matches, catalog)
    path_prefix = _path_prefix(matches, catalog)
    class_dispatch = _class_dispatch(matches, catalog, [*roots, *steps])
    _validate_route_captures([*roots, *bean_roots, *steps], catalog)
    pass_through = pass_through_of(matches, catalog.source)
    mount_rules = mount_rules_of(matches, catalog.source, words=catalog.root_kind is not None)
    # A subclass that inherits a mount or a router constructor is called through its own name
    # and runs the declared owner's, as a root's heirs do (`chains._with_heirs`).
    if mount_rules is not None and catalog.root_kind is None:
        mount_rules = with_heirs(mount_rules, workspace.once(dispatch_of))
    carrier_rules = CarrierRules(
        rules=_rules_of(catalog),
        enums=_enum_symbols(workspace),
        type_carriers=tuple(_catalog_symbol(t) for t in matches.get("type_carriers", [])),
        call_wrappers={
            _catalog_symbol(wrapper["type"]): wrapper["payload_ctor_arg"]
            for wrapper in matches.get("call_wrappers", [])
        },
    )
    supertypes = workspace.once(supertypes_of)
    # Read once per run, the same `_rules_of`/`_enum_symbols` precedent —
    # None for a catalog declaring no `field_sources` block, which is exactly
    # what keeps such a catalog's rows what they were before 2F.
    field_sources = field_facts(workspace, catalog)
    by_caller = bound_call_site_index(workspace).by_caller
    # The method symbols a `handler` capture joins a lambda's bare body name to
    # (spec 2026-09-21 §3c), read where the walk reads them (`chain_ends`) and
    # shared with it through `Workspace.once`.
    method_symbols: dict[str, str] = {}
    if _resolves_beans(roots, bean_roots, steps) or any(
        "handler" in entry["captures"] for entry in (*roots, *steps)
    ):
        method_symbols = workspace.once(_method_symbols)
    # A list, not a set — NFR-1, the same reason single_call's own
    # `referenced` accumulator is one.
    referenced: list[str] = []
    walk_index = cached_value_index(
        workspace,
        catalog.not_hand_offs,
        catalog.hand_off_effects,
        catalog.bean_models,
        catalog.value_annotations,
        returns_arguments=catalog.returns_arguments,
    )
    client_base = client_base_of(matches, catalog.source)
    _validate_options_capture([*roots, *bean_roots, *steps], client_base, catalog)
    response_fallback = _response_fallback_of(matches, catalog, workspace)
    if catalog.root_kind is not None:
        _run_entry_points(
            workspace,
            catalog,
            matches,
            mount_rules,
            walk_index,
            refuses_unrooted,
            method_symbols,
            roots,
        )
        return
    if "path_fallback" in matches or any("path_fallback" in root for root in matches["roots"]):
        raise CatalogError(
            f"loading catalog {catalog.source}: `path_fallback` names a chain's word from its "
            f"handler, which only a `root_kind: entry_point` catalog reads"
        )
    # Checked here, at the run's start, so a broken entry is refused whether or not a row reads it.
    parameters = parameter_rules(catalog) if catalog.direction == "inbound" else None
    rows: list[dict[str, Any]] = []
    # Spec 2026-09-21 §3b: the `fed_by` edges the chains wrote, one per chain
    # that captured a readable `channel_link` — accumulated across every
    # caller and inserted once, the `rows`/`metadata` discipline.
    bindings: list[dict[str, Any]] = []
    # Only a row whose identity is known dedups here, exactly as
    # single_call: two chains whose paths nobody could read carry nothing to
    # compare, so each stays its own row — the key is the identity columns,
    # never the `resolution` column. Required by
    # derive_call_endpoints.sql's own contract — it only guards against what
    # is already in the table, not against duplicates arriving in the same
    # `$rows` batch.
    seen: dict[tuple[str, str, str, str, str | None, str | None, str | None], _Kept] = {}
    # The rows `seen` does not hold, by the call each came from (`_derive_captured`): the
    # paths of one chain are one row.
    exact: dict[tuple[Any, ...], _Kept] = {}
    # F5 §6.2 (W29). Accumulated across every caller and inserted once, the `rows`
    # discipline: a per-caller insert would be one statement per method in the module.
    caller_parameters = workspace.once(declared_parameters_of)
    metadata: list[dict[str, Any]] = []
    # The recipes a route's framework runs before its handler, one `roots` row each at the
    # route's address (plan 2026-11-08 N11), and the recipe calls each `dependencies=` written
    # on a route, a router or an include names, read once per place and path.
    recipe_roots: dict[tuple[str, str | None, str | None, str | None, str | None, str | None], None]
    recipe_roots = {}
    dependency_calls: dict[Any, tuple[Mapping[str, Any], ...]] = {}
    # DR-6: the declarations the framework would raise on, accumulated across every caller
    # and filed once, the `rows`/`metadata` discipline.
    refusals: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
    # Spec §3b: which handler on a chain answers, judged once for every handler the chains
    # name, before any row is derived — the chains are read whole first, because each
    # handler's outcome is one backward walk per `passes_on` call over the whole module.
    ends: Iterable[ChainEnd] = chain_ends(workspace, catalog, PUBLISHED_PARTS)
    judged: dict[Any, _Judged] | None = None
    candidates: list[_Candidate] | None = None
    unread: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
    # Spec §3c: the mounts are found among the chain ends too, before any route's prefix is
    # read.
    read_whole: list[ChainEnd] = []
    if pass_through is not None or mount_rules is not None:
        read_whole = list(ends)
        ends = read_whole
    if pass_through is not None:
        judged = _judge(read_whole, pass_through, walk_index, method_symbols, workspace)
        candidates = []
    mounts: MountReader | None = None
    mounted: dict[tuple[str, int], Mount] = {}
    ways: dict[int, int] = {}
    # Why a row's path holds `<prefix>` (`mount_prefix`), filed once the rows are settled.
    unread_prefixes: dict[tuple[str, str | None, str], dict[str, Any]] = {}
    # Why a row's method or path was not read (`not_read`), filed for the rows the run keeps.
    not_read: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
    if mount_rules is not None:
        mounts, mounted, ways = _mounts(
            read_whole, mount_rules, walk_index, workspace, refuses_unrooted, catalog
        )
    # Which router each held-back route is made on (`_settle`): the mount reader's own reads
    # where the module mounts, one with no mounts where it does not.
    routers = mounts
    if routers is None and candidates is not None and mount_rules is not None:
        routers = _router_reader(walk_index, workspace, mount_rules, [], refuses_unrooted, catalog)
    # A model marked as a set of request parameters is read by the shape model (R25), once.
    models = None if parameters is None else model_fields(workspace, catalog)
    # OI-368: the tests the module's calls run under, read once per resolve; an inbound row
    # whose registering calls all run under one exists "not evaluated".
    conditions: Conditions | None = None
    registrations: list[tuple[dict[str, Any], Existence]] = []
    if catalog.direction == "inbound":
        # A test on a value the code fixes is decided on the row's path (ruling R2).
        conditions = conditions_of(workspace, Tests(walk_index) if walk_index is not None else None)
        # Nothing to state where no call runs under a test, unless the routes of a root are
        # served under the root setting's own condition (`MountReader`, ruling R3).
        if (
            not conditions.guards
            and (mount_rules is None or mount_rules.root_setting is None)
            and not (walk_index is not None and _chooses_under_tests(walk_index.sites.values()))
        ):
            conditions = None
    # §4d of design 2026-11-23: read once per run, for the any-method rows it may doubt.
    request_flow = (
        _request_flow(walk_index, catalog, workspace)
        if catalog.direction == "inbound" and verbless_serves is not None
        else None
    )
    context: _DeriveContext | None = None
    for end in ends:
        # Ends arrive caller by caller, so the caller's own facts are built once per
        # caller, as the walk builds its own.
        if context is None or context.caller != end.caller:
            context = _DeriveContext(
                workspace=workspace,
                values=walk_index,
                caller=end.caller,
                catalog=catalog,
                facts=CallFacts(
                    supertypes=supertypes,
                    caller_call_sites=by_caller[end.caller],
                    referenced=referenced,
                    # `OI-77`, the same fix `single_call` takes: a body handed straight
                    # through from the caller's own signature names its type there and
                    # nowhere else.
                    caller_parameters=caller_parameters.get(end.caller, ()),
                    sites_by_caller=by_caller,
                    parameters_by_caller=caller_parameters,
                ),
                carrier_rules=carrier_rules,
                field_sources=field_sources,
                rows=rows,
                seen=seen,
                exact=exact,
                metadata=metadata,
                method_symbols=method_symbols,
                bindings=bindings,
                verb_fields=verb_fields,
                client_base=client_base,
                refuses_unrooted=refuses_unrooted,
                refusals=refusals,
                roots=roots,
                verbless_serves=verbless_serves,
                pathless_serves=pathless_serves,
                path_prefix=path_prefix,
                class_dispatch=class_dispatch,
                judged=judged,
                candidates=candidates,
                unread=unread,
                mounts=mounts,
                routers=routers,
                unread_prefixes=unread_prefixes,
                not_read=not_read,
                response_fallback=response_fallback,
                parameter_rules=parameters,
                recipe_roots=recipe_roots,
                dependency_calls=dependency_calls,
                model_fields=models,
                conditions=conditions,
                registrations=registrations,
                request_flow=request_flow,
            )
        # A mount's chain (spec §3c) is not a route: what Vert.x refuses of it is recorded,
        # and it derives a row only where it was given a handler as well.
        mount = mounted.get(_site_key(end.terminal)) if end.terminal is not None else None
        if mount is not None and mounts is not None:
            # This end's own way to the mount call: a refusal is filed for the way it was read
            # on, under that way's root verb.
            for way, path, reason in mounts.refusals(mount):
                if way != ways.get(id(end)):
                    continue
                file_refusal(
                    refusals,
                    protocol=catalog.protocol,
                    method=_root_verb(end, context),
                    method_kind=_root_method_kind(end, context),
                    path=path,
                    reason=reason,
                    caller=end.caller,
                    handler=None,
                )
            # A mount that is a route root too holds its router where a route holds its
            # handler: the capture names the router, never a handler.
            if "handler" not in end.captures or mount.rule.registers:
                continue
        elif mount_rules is not None and _unread_router(end, mount_rules, walk_index):
            # A call that may be a mount whose router argument reads as no value at all: a
            # route or a mount, which is not read, so the row is no surer than `partial`
            # (design 2026-11-23 §9b).
            end = replace(end, inexact=True)
        # A chain walked back across methods is read on the path it took (ruling 5), and a
        # client sitting at the root's receiver is read off that root.
        held = context
        if end.path is not None:
            held = replace(held, path=end.path)
        if client_base is not None and client_base["client_arg"] == CLIENT_IS_RECEIVER:
            held = replace(held, root=end.root)
        _derive(end, held)

    if candidates is not None:
        _settle(candidates, rows, metadata, unread)
    # A mount made by a call of its own (`prefix_arg`) is no chain: its refusals are filed
    # here, under no verb, as the route the framework builds for it names none.
    if mounts is not None:
        for mount in mounted.values():
            if not mount.rule.by_call:
                continue
            for _, path, reason in mounts.refusals(mount):
                file_refusal(
                    refusals,
                    protocol=catalog.protocol,
                    method=None,
                    method_kind=verbless_serves,
                    path=path,
                    reason=reason,
                    caller=str(mount.site["caller"]),
                    handler=None,
                )
        # A router construction whose held prefix the framework refuses (`router_holds`):
        # filed the same way, under no verb.
        for site, path, reason in mounts.held_refusals():
            file_refusal(
                refusals,
                protocol=catalog.protocol,
                method=None,
                method_kind=verbless_serves,
                path=path,
                reason=reason,
                caller=str(site["caller"]),
                handler=None,
            )
    workspace.derive("call_endpoints", rows=rows)
    if registrations:
        # After the rows, never before: each entry is bound to its row's `row_id` as it is
        # written (`insert_endpoint_existence.sql`), the `endpoint_metadata` discipline.
        existence = existence_rows(
            registrations,
            environments_of(workspace),
            settings_reads_of(workspace, catalog),
            conditions,
        )
        if existence:
            workspace.derive("endpoint_existence_insert", rows=existence)
    if recipe_roots:
        # Written beside the endpoint rows, and kept by `record_roots` as the entry points are.
        workspace.derive(
            "roots_insert",
            rows=[
                {
                    "handler": handler,
                    "root_kind": str(RootKind.INBOUND_ENDPOINT),
                    "protocol": protocol,
                    "method": method,
                    "path": path,
                    "method_kind": method_kind,
                    "path_kind": path_kind,
                }
                for handler, protocol, method, path, method_kind, path_kind in sorted(
                    recipe_roots,
                    key=lambda key: tuple((part is not None, part or "") for part in key),
                )
            ],
        )
    if bindings:
        workspace.derive("channel_bindings_insert", rows=bindings)
    # After the endpoints, never before: an entry names the endpoint it belongs to by that
    # row's own columns, so the row has to exist for the pair to mean anything to a reader
    # joining them. The RESET is the pipeline's, once per resolve, for the
    # `open_questions` reason — several catalogs write this table and a reset owned by any
    # one of them would erase whichever ran first.
    if metadata:
        workspace.derive("endpoint_metadata_insert", rows=metadata)
    # The ledger's reset is the pipeline's, for the `open_questions` reason above. A question
    # about a registration written in a library body the header document holds goes with the
    # row `drop_borrowed_endpoints.sql` drops (F4 §5.2), by the same key, its `caller`.
    borrowed = {str(row["symbol"]) for row in workspace.query("header_symbols")}
    record_open_questions(
        workspace,
        [
            *refusal_rows(_own_candidates(refusals, borrowed)),
            *unread_rows(_own_candidates(unread, borrowed)),
            *unread_prefix_rows(_own_candidates(unread_prefixes, borrowed), rows),
            *not_read_rows(_own_candidates(not_read, borrowed), rows),
        ],
    )


def _own_candidates[K](
    questions: Mapping[K, dict[str, Any]], borrowed: set[str]
) -> dict[K, dict[str, Any]]:
    """Each question with only the candidates whose `caller` is not in `borrowed` (a library
    body's); a question left with none is no question of this module's."""
    kept: dict[K, dict[str, Any]] = {}
    for key, question in questions.items():
        own = [one for one in question["candidates"] if str(one["caller"]) not in borrowed]
        if own:
            kept[key] = {**question, "candidates": own}
    return kept


@dataclass(frozen=True)
class _EntryPoints:
    """What a `root_kind: entry_point` catalog's chains read beside the walk (design
    2026-11-06-reading-decorators §3c, §4): the catalog's `path_fallback` and each root's
    own, the method symbols a handler's bare name joins to, and the programs the module's
    build names (`programs_of`)."""

    fallback: dict[str, Any] | None
    # `(owners, method, fallback)` of each root entry declaring a `path_fallback` of its own.
    root_fallbacks: tuple[tuple[tuple[str, ...], str, dict[str, Any]], ...]
    method_symbols: Mapping[str, str]
    programs: Mapping[tuple[str, int], str]

    def fallback_of(self, root: Mapping[str, Any]) -> dict[str, Any] | None:
        """The `path_fallback` of the first root entry the call `root` matches, where that
        entry declares one, else the catalog's."""
        for owners, method, fallback in self.root_fallbacks:
            if root.get("owner") in owners and root.get("name") == method:
                return fallback
        return self.fallback


def _run_entry_points(
    workspace: Workspace,
    catalog: Catalog,
    matches: Mapping[str, Any],
    mount_rules: MountRules | None,
    index: ValueIndex,
    refuses_unrooted: bool,
    method_symbols: Mapping[str, str],
    registrations: Sequence[dict[str, Any]],
) -> None:
    """A `root_kind: entry_point` catalog (design 2026-11-06-reading-decorators §5): each
    chain that reaches its terminal is a program entry point, one `roots` row per command
    path that reaches its handler, `protocol`, `method` and the two markers NULL; and each
    decorator its handler passed that a `request_params` entry names is one
    `endpoint_metadata` row against it (`caller` the handler, `row_id` NULL: there is no
    `endpoints` row).

    - **The handler** is the terminal's `handler` capture, followed back with the producer
      walk as a call of it would be (`functions`): through each decorator a value model
      states hands the function back (`result_returns`), into module code, and to the
      function. Where no path names a function (a library decorator no value model states),
      the command's row keeps its path with `handler` NULL: it is registered, and which code
      runs is not read. It gets no parameter rows.
    - **The words**: the root's `url` capture, else the handler's name respelled by
      `path_fallback`; behind each group mount's word (`router_arg: chain_result`), joined
      by one space; the outermost router's word is the program's name (`MountReader`).
    - **The rows are this engine's own**, written to `roots` beside the two kinds
      `record_roots` derives, which keeps them (`roots.record_roots`)."""
    where = f"loading catalog {catalog.source}"
    entry_points = _EntryPoints(
        fallback=validated_word_fallback(matches.get("path_fallback"), where),
        root_fallbacks=tuple(
            (
                catalog_symbols(root.get("owner"), f"{where}: roots[].owner"),
                str(root["method"]),
                fallback,
            )
            for root in matches["roots"]
            if (fallback := validated_word_fallback(root.get("path_fallback"), where)) is not None
        ),
        method_symbols=method_symbols,
        programs=programs_of(workspace, index),
    )
    params = request_param_calls(catalog)
    # Each handler's own parameter names (`request_param_rows`): a string a parameter
    # decorator writes that is one of them names the parameter, not an input anyone types.
    declared = workspace.once(declared_parameters_of)

    def parameter_names(handler: str) -> frozenset[str] | None:
        """The handler's parameter names; None where it takes `**kwargs`, which may receive
        any name, so no string can be told to be a parameter's rather than a spelling."""
        parameters = declared.get(handler, ())
        if any(parameter.get("kind") == "var_keyword" for parameter in parameters):
            return None
        return frozenset(
            str(parameter["name"]) for parameter in parameters if parameter.get("name") is not None
        )

    ends = list(chain_ends(workspace, catalog, PUBLISHED_PARTS))
    mounts: MountReader | None = None
    mounted: dict[tuple[str, int], Mount] = {}
    if mount_rules is not None:
        mounts, mounted, _ = _mounts(
            ends, mount_rules, index, workspace, refuses_unrooted, catalog, entry_points
        )
    roots: dict[tuple[str | None, str | None], None] = {}
    metadata: list[dict[str, Any]] = []
    borrowed = {str(row["symbol"]) for row in workspace.query("header_symbols")}
    for end in ends:
        terminal = end.terminal
        if terminal is None or _site_key(end.root) in mounted or _site_key(terminal) in mounted:
            # A group's chain makes the router its commands are mounted on: no row of its own.
            continue
        # A chain end is a command only where its root is a declared registration, matched as
        # the walk matches one (`_matching_root`: a subclass's call is its base's, as a
        # `class MyGroup(click.Group)`'s `command` is). The walk also hands back ends with no
        # declared root (a `__call__` walked back to nothing), which register nothing.
        if _matching_root(dict(end.root), list(registrations)) is None:
            continue
        # F4 §5.2 (W24): a registration written in a library body the header document holds
        # (`Group.command`'s own code) is the library's; a root row has no caller for
        # `drop_borrowed_endpoints.sql` to key on, so it is left out here.
        if str(end.root["caller"]) in borrowed:
            continue
        captured = end.captures.get("handler")
        at = captured.get(_CAPTURED_AT) if isinstance(captured, dict) else None
        site = index.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        if site is None or at is None:
            continue
        handlers = _entry_handlers(index, site, int(at[2]), entry_points.method_symbols)
        if not handlers:
            # The walk ended at a library decorator no value model states (`pass_context`,
            # `with_appcontext`): the command is registered, and which function runs is not
            # read. Its row keeps its path with no handler, and no parameter row, since no
            # decorator can be linked to a function nothing names.
            for path in _entry_paths(end, None, mounts, entry_points, workspace, index):
                roots.setdefault((None, path))
            continue
        decorators = decorators_passed(index, site, int(at[2]))
        for handler in handlers:
            for path in _entry_paths(end, handler, mounts, entry_points, workspace, index):
                roots.setdefault((handler, path))
                for maker in decorators:
                    row = index.sites[maker]
                    entry = params.get((str(row.get("owner")), str(row["name"])))
                    if entry is None:
                        continue
                    for kind, name, requirement, resolution in request_param_rows(
                        entry, list(row["arguments"] or []), parameter_names(handler)
                    ):
                        metadata.append(
                            {
                                "protocol": None,
                                "direction": "inbound",
                                "method": None,
                                "path": path,
                                "caller": handler,
                                "kind": kind,
                                "name": name,
                                "value": None,
                                "resolution": resolution,
                                "evidence": str(Evidence.DECLARED),
                                "requirement": requirement,
                            }
                        )
    rows = [
        {
            "handler": handler,
            "root_kind": str(RootKind.ENTRY_POINT),
            "protocol": None,
            "method": None,
            "path": path,
            "method_kind": None,
            "path_kind": None,
        }
        for handler, path in sorted(
            roots, key=lambda key: (key[0] is not None, key[0] or "", key[1] or "")
        )
    ]
    if rows:
        workspace.derive("roots_insert", rows=rows)
    if metadata:
        workspace.derive("endpoint_metadata_insert", rows=metadata)


@dataclass(frozen=True)
class _RequestFlow:
    """Per method and parameter: whether the method is read off it there, the module methods
    and parameters it is handed to, and whether it is handed to a value that is called and is
    no parameter of the method (`View.as_view()(request)`: another handler)."""

    # Each with the first call that does it (its ordinal), for the question that names it.
    reads: Mapping[tuple[str, int], int]
    hands: Mapping[tuple[str, int], tuple[tuple[str, int], ...]]
    calls: Mapping[tuple[str, int], int]
    # A read whose value is only compared with written texts (`call_site.compared_with`): a
    # doubt on a wrapper's side of the path alone (`_any_method_doubted`).
    compared: Mapping[tuple[str, int], int]
    # Every compared read of the method, by its body and ordinal, with the parameter it is
    # made on and the texts it is compared with (`_wrapper_methods`).
    texts: Mapping[tuple[str, int], tuple[int, tuple[str, ...]]]
    # The same for a read compared with one value that is no written text
    # (`call_site.compared_to`), with that value; and the parameters the method is read off in
    # any other way.
    named: Mapping[tuple[str, int], tuple[int, Mapping[str, Any]]]
    plain: frozenset[tuple[str, int]]


def _request_flow(
    index: ValueIndex, catalog: Catalog, workspace: Workspace
) -> "_RequestFlow | None":
    """`_RequestFlow` for one run; None where the catalog declares no `kind: method` read. A
    read of the method is a call the catalog's `request_reads` names with `kind: method`, made
    on a parameter with no argument: on the type the entry names or a type below it, or on a
    value whose class the facts do not name. A parameter is handed on along the index's own
    binding of arguments to parameters (`ValueIndex.callers`), turned round; a call OF a value
    the method was given (`f(request)` in a wrapper) is not followed: what it runs is the
    path's own."""
    named = method_reads(catalog)
    if not named:
        return None
    dispatch = workspace.once(dispatch_of)
    names = {name for _, name in named}
    reads: dict[tuple[str, int], int] = {}
    # A read whose value is only compared with written texts (`request.method == "POST"`,
    # `call_site.compared_with`), and the parameters a body hands to a value it calls.
    compared: dict[tuple[str, int], int] = {}
    handed: set[tuple[str, int]] = set()
    texts: dict[tuple[str, int], tuple[int, tuple[str, ...]]] = {}
    valued: dict[tuple[str, int], tuple[int, Mapping[str, Any]]] = {}
    plain: set[tuple[str, int]] = set()
    calls: dict[tuple[str, int], int] = {}
    hands: dict[tuple[str, int], list[tuple[str, int]]] = {}
    for (method, ordinal), site in sorted(index.sites.items()):
        on = site.get("receiver_parameter")
        owner = site.get("owner")
        if (
            on is not None
            and site["name"] in names
            and not site["arguments"]
            and (
                owner is None
                or _below(
                    str(owner), [type_ for type_, name in named if name == site["name"]], dispatch
                )
            )
        ):
            (compared if site.get("compared_with") else reads).setdefault(
                (method, int(str(on))), ordinal
            )
            written = site.get("compared_with")
            other = site.get("compared_to")
            if written:
                texts[(method, ordinal)] = (
                    int(str(on)),
                    tuple(json.loads(written) if isinstance(written, str) else written),
                )
            elif other:
                valued[(method, ordinal)] = (
                    int(str(on)),
                    json.loads(other) if isinstance(other, str) else other,
                )
            else:
                plain.add((method, int(str(on))))
        if site["name"] == "__call__":
            handed.update(
                (method, int(str(argument["value"])))
                for argument in site["arguments"] or ()
                if argument.get("kind") == "parameter" and argument.get("value") is not None
            )
        given = (site["arguments"] or [None])[0]
        if (
            site["name"] == "__call__"
            and on is None
            and given is not None
            and given.get("kind") == "parameter"
            and given.get("value") is not None
        ):
            calls.setdefault((method, int(str(given["value"]))), ordinal)
    for (callee, position), callers in index.callers.items():
        for caller, ordinal, slot in callers:
            made = index.sites.get((caller, ordinal)) or {}
            if made.get("name") == "__call__" and made.get("receiver_parameter") is not None:
                continue
            arguments = made.get("arguments") or []
            entry = arguments[slot] if 0 <= slot < len(arguments) else None
            if (
                entry is not None
                and entry.get("kind") == "parameter"
                and entry.get("value") is not None
            ):
                hands.setdefault((caller, int(str(entry["value"]))), []).append((callee, position))
    # A comparison of the method with written texts only picks what the body does: the body
    # runs for every method, so it is no doubt (approved 2026-12-01, option A). In a body
    # that hands the request to a value it calls (a wrapper: `if request.method != "POST":
    # return ...; return f(request)`), the test may decide whether the handler runs at all:
    # there the read is a doubt, as before.
    for key in sorted(handed & set(compared)):
        reads.setdefault(key, compared.pop(key))
    return _RequestFlow(
        reads,
        {key: tuple(value) for key, value in hands.items()},
        calls,
        compared,
        texts,
        valued,
        frozenset(plain),
    )


def _wrapper_methods(
    captures: Mapping[str, Any], context: "_DeriveContext"
) -> tuple[str, tuple[str, ...]] | None:
    """The module wrapper a request to this route runs through that hands it to the handler
    for some methods only, and those methods (approved 2026-12-01, decisions 2 and 3 of the
    method test, option A): every call in the wrapper's body that hands its request on (a call
    of a value with the request as an argument) runs under a test of the request's method
    against written texts (`guards[].compares`, `compared_with`), `if request.method !=
    "POST": return ...; return f(request)`, or against a value the walk reads as written texts
    on the handler's path (`compared_to`: `request.method in methods`, each decorator call's
    own list). A test that holds where the method is one of its texts allows those; one that
    holds where it is not removes them. None where no wrapper on the path has such a test,
    where two have, where another wrapper on the path may refuse a method in a way not read
    (`_let_through`), where the handler value's paths differ, or where the tests allow no
    method that is written (a test that only removes one: `if request.method == "OPTIONS":
    return ...`)."""
    flow, index = context.request_flow, context.values
    if flow is None or index is None or not (flow.texts or flow.named):
        return None
    found: set[tuple[str, tuple[str, ...]] | None] = set()
    for _, path in _handler_paths(captures.get("handler"), context):
        if context.path is not None and path.joined(context.path) is None:
            continue
        let = {
            body: _let_through(body, flow, context, path)
            for body in dict.fromkeys(path.ran_through())
        }
        narrowing = [(body, allowed) for body, allowed in let.items() if isinstance(allowed, tuple)]
        found.add(narrowing[0] if len(narrowing) == 1 and None not in let.values() else None)
    return next(iter(found)) if len(found) == 1 else None


# `_let_through`: the body hands its request on for every method.
_EVERY_METHOD = "every method"


def _reads_below(body: str, flow: _RequestFlow) -> bool:
    """Whether module code `body` hands its request (parameter 0) to reads the method."""
    pending = list(flow.hands.get((body, 0), ()))
    seen: set[tuple[str, int]] = set()
    while pending:
        at = pending.pop()
        if at in seen:
            continue
        seen.add(at)
        if (
            at in flow.reads
            or at in flow.calls
            or at in flow.compared
            or any(method == at[0] and read[0] == at[1] for (method, _), read in flow.texts.items())
        ):
            return True
        pending.extend(flow.hands.get(at, ()))
    return False


def _let_through(
    body: str, flow: _RequestFlow, context: "_DeriveContext", path: Path
) -> tuple[str, ...] | str | None:
    """`_wrapper_methods` for one wrapper body: the methods under which it hands its request
    (parameter 0) on, the same for every call that does; `_EVERY_METHOD` where no test of the
    method is on any of them (the wrapper refuses none); None where that is not read: no such
    call is seen, a test of two parts reads the method, a compared value is not read as
    written texts, a test only removes methods, or no test names a method and the body reads
    the method in another way (stored, passed, in a helper)."""
    index = context.values
    assert index is not None
    # A read of the method that no test on a hand-over names (stored, passed, made in a
    # helper) may decide a refusal not read here: the wrapper then refuses "no method" for
    # certain no more. Beside a test that names the methods let through, it is what the
    # refusing arm does with the method (zulip's `err_method = request.method`).
    unsure = (body, 0) in flow.plain or (body, 0) in flow.calls or _reads_below(body, flow)
    tested = any(
        method == body and read[0] == 0
        for held in (flow.texts, flow.named)
        for (method, _), read in held.items()
    )
    allowed: set[tuple[str, ...] | str] = set()
    for (method, _), site in index.sites.items():
        if method != body or site["name"] != "__call__":
            continue
        if not any(
            argument.get("kind") == "parameter" and argument.get("value") == 0
            for argument in site["arguments"] or ()
        ):
            continue
        written = site.get("guards")
        guards = json.loads(written) if isinstance(written, str) else written or ()
        positive: list[str] | None = None
        removed: set[str] = set()
        for guard in guards:
            key = (body, int(guard["compares"])) if "compares" in guard else None
            read = flow.texts.get(key) if key is not None else None
            value = flow.named.get(key) if key is not None else None
            if key is not None and guard.get("member") is None and tested:
                # A test of several parts on this hand-over, in a body that compares the
                # method: the scanner names one of the parts, so the method may be another.
                return None
            if (read or value or (1,))[0] != 0:
                continue
            texts = read[1] if read is not None else _compared_texts(body, value, context, path)
            if texts is None:
                return None
            if guard["holds"] == guard["member"]:
                positive = [
                    text for text in (texts if positive is None else positive) if text in texts
                ]
            else:
                removed.update(texts)
        if positive is None:
            if removed or unsure:
                return None
            allowed.add(_EVERY_METHOD)
        else:
            allowed.add(tuple(text for text in positive if text not in removed))
    return next(iter(allowed)) if len(allowed) == 1 and () not in allowed else None


def _compared_texts(
    body: str, value: tuple[int, Mapping[str, Any]] | None, context: "_DeriveContext", path: Path
) -> tuple[str, ...] | None:
    """The written texts the value a read in `body` is compared with holds
    (`call_site.compared_to`), read by the value walk on `path`, the path the walk took to the
    handler: each decorator call's own list. None where any of it is not read as a text."""
    if value is None or context.workspace is None or context.values is None:
        return None
    texts: list[str] = []
    for _, answers in resolve_positions_on_paths(
        context.workspace,
        {"value": (held_at_end(body, value[1]), 0)},
        context.values,
        within=path,
    ):
        answer = answers["value"]
        if answer.kind != LITERAL or answer.literal_kind != STRING or answer.inexact:
            return None
        texts.append(str(answer.value))
    return tuple(dict.fromkeys(texts)) or None


def _any_method_doubted(
    handler: Any,
    judged: "_Judged | None",
    context: "_DeriveContext",
    paths: Sequence[tuple[Producer, Path]],
    registered: tuple[str, int],
) -> tuple[str, str, int | None] | None:
    """The reason the code a request to this any-method row runs through gives to doubt that
    every method is answered, with the code that gives it (`not_read`'s `reason`, `at` and
    `ordinal`: the registration at `registered`, a body, or the call in a body that reads the
    method), or None where it gives none (design 2026-11-23 §4d): the row names no handler; the
    handler's body was not read (a library's); or the handler, or a module wrapper the walk ran
    through to reach it, reads the method off the request it received, in its own body or in
    module code it hands that request to, as far as the module's code goes, or hands the
    request to another handler. A request handed to a library function is no reason. `paths`
    are the handler value's (`_handler_paths`)."""
    flow, index = context.request_flow, context.values
    if flow is None or index is None:
        return None
    if judged is None or judged.symbol is None:
        return NOT_READABLE, registered[0], registered[1]
    if context.method_symbols.get(bare_descriptor(judged.symbol)) != judged.symbol:
        return EXTERNAL, judged.symbol, None
    through = list(dict.fromkeys(body for _, path in paths for body in path.ran_through()))
    # The request is each body's parameter 0. A wrapper's test of the method may decide
    # whether the handler runs at all, in its own body or in a helper it hands the request
    # to (`if not is_post(request): return ...`), so there a read that is only compared is a
    # doubt too; in the handler's own code it only picks what the handler does.
    for roots, kinds in (
        (through, (flow.reads, flow.calls, flow.compared)),
        ([judged.symbol], (flow.reads, flow.calls)),
    ):
        pending = [(body, 0) for body in roots]
        seen: set[tuple[str, int]] = set()
        while pending:
            at_body = pending.pop()
            if at_body in seen:
                continue
            seen.add(at_body)
            for kind in kinds:
                if at_body in kind:
                    return NOT_READABLE, at_body[0], kind[at_body]
            pending.extend(flow.hands.get(at_body, ()))
    return None


def _handler_paths(handler: Any, context: "_DeriveContext") -> tuple[tuple[Producer, Path], ...]:
    """Every path of a handler argument, read as a call of it is (`producer_paths(...,
    functions=True)`); none where the argument names no site the walk can be asked about."""
    argument = handler[0] if isinstance(handler, tuple) and handler else handler
    at = argument.get(_CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    site = None if at is None or index is None else index.sites.get((str(at[0]), int(str(at[1]))))
    if site is None or at is None or index is None:
        return ()
    return producer_paths(index, site, int(at[2]), frozenset(), functions=True)


def _entry_handlers(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    method_symbols: Mapping[str, str],
    within: Path | None = None,
    unread: list[str] | None = None,
    through: list[str] | None = None,
) -> tuple[str, ...]:
    """The function each path of the handler argument at `site`'s `slot` reaches, as a call of
    it would (`producer_paths(..., functions=True)`), joined to its full method symbol; in
    path order, each once. Only the paths agreeing with `within`, where one is given: the
    handler one call hands a factory, read on that call (M-1). The reason of each path that
    reached no function is added to `unread`, and the module wrappers it ran through
    (`Path.ran_through`) to `through`, where one is given."""
    found: list[str] = []
    for producer, path in producer_paths(index, site, slot, frozenset(), functions=True):
        if within is not None and path.joined(within) is None:
            continue
        body = (
            None
            if producer.ended_at is None
            else called_function(producer.ended_at) or _called_object(index, producer.ended_at)
        )
        symbol = None if body is None else method_symbols.get(body)
        if symbol is not None and symbol not in found:
            found.append(symbol)
        elif symbol is None and unread is not None:
            unread.append(str(producer.reason or NOT_READABLE))
            if through is not None:
                through.extend(path.ran_through())
    return tuple(found)


def _called_object(index: ValueIndex, answer: Answer) -> str | None:
    """The body a call of an OBJECT runs (design 2026-11-23 §4d, OI-539): its class's
    `__call__`, the first in the class's lookup order (`Dispatch.order_through_headers`), a
    library base's whose body was read too, bare. None for anything else, a class among them,
    and where the order meets a type whose methods were not read before it finds one."""
    dispatch = index.dispatch
    owner = bound_owner(answer)
    if owner is None or answer.class_object or dispatch is None:
        return None
    for type_ in dispatch.order_through_headers(owner)[0]:
        body = method_descriptor(type_, "__call__", PY_SIGNATURE)
        if body in dispatch.declared:
            return body
        if type_ not in dispatch.scanned and not dispatch.declared_names.get(type_):
            return None
    return None


def _entry_paths(
    end: ChainEnd,
    handler: str | None,
    mounts: MountReader | None,
    entry_points: _EntryPoints,
    workspace: Workspace,
    index: ValueIndex,
) -> tuple[str | None, ...]:
    """Every command path `end` registers `handler` at: its own word (the `url` capture, else
    `path_fallback` over the handler's name) behind each prefix its router is served under,
    words joined by one space, the outermost word the program's name. NULL where the
    command's own word was not read."""
    words = _own_words(end, handler, entry_points, workspace, index)
    prefixes = mounts.of_route(end.root, end.path) if mounts is not None else (ROOT,)
    terminal = end.terminal
    program = (
        None if terminal is None else entry_points.programs.get(_site_key(terminal), UNREAD_PROGRAM)
    )
    found: list[str | None] = []
    for prefix in prefixes:
        for word in words:
            path: str | None
            if word is None:
                path = None
            elif prefix.text is not None:
                path = join_prefix(prefix.text, word, WORDS)
            elif mounts is not None and any(place[-1][0] for place in prefix.places):
                path = mounts.outermost(prefix, word)
            elif _made_on_something(end.root):
                # Registered ON an object the router walk could not pin to a call (a group a
                # subclass's constructor made): there is a router, and which program it is
                # cannot be read, so the command's word stays behind the hole.
                path = join_prefix(UNREAD_PROGRAM, word, WORDS)
            else:
                # No router: the command is the program, started by its installed name.
                path = program
            if path not in found:
                found.append(path)
    return tuple(found)


def _made_on_something(site: Mapping[str, Any]) -> bool:
    """Whether a call is made on a receiver at all (D00 §5: a value id, a field or a
    parameter), rather than on nothing, as a module function is called."""
    return any(
        site.get(key) is not None for key in ("receiver", "receiver_field", "receiver_parameter")
    )


def _own_words(
    end: ChainEnd,
    handler: str | None,
    entry_points: _EntryPoints,
    workspace: Workspace,
    index: ValueIndex,
) -> tuple[str | None, ...]:
    """A command's own word(s): each string the root's `url` capture reads on the chain's
    path, or, where the root writes no argument for it, the handler's name as the
    `path_fallback` respells it; None where neither gives a word."""
    url = end.captures.get("url")
    if url is None:
        fallback = entry_points.fallback_of(end.root)
        # A word from the handler's name needs a handler: an unread one names no word.
        if fallback is None or handler is None:
            return (None,)
        return (fallback_word(fallback, method_name(bare_descriptor(handler))),)
    at = url.get(_CAPTURED_AT) if isinstance(url, dict) else None
    site = index.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return (None,)
    words: list[str | None] = []
    for answers in resolve_positions(
        workspace, {"url": (site, int(at[2]))}, index, within=end.path
    ):
        answer = answers["url"]
        word = (
            str(answer.value)
            if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact
            else None
        )
        if word not in words:
            words.append(word)
    return tuple(words) or (None,)


def _fallback_word(end: ChainEnd, entry_points: _EntryPoints) -> str | None:
    """A mount chain's own word from its handler's name (`path_fallback`), or None where its
    handler is not a function this module names or no fallback is declared."""
    fallback = entry_points.fallback_of(end.root)
    handler = _handler_symbol(end.captures.get("handler"), dict(entry_points.method_symbols))
    if fallback is None or handler is None:
        return None
    return fallback_word(fallback, method_name(bare_descriptor(handler)))


@dataclass(frozen=True)
class _DeriveContext:
    """Everything deriving one caller's chain ends shares — the endpoint half of what the
    walk's own context held before the walk moved to `shapes/chains.py`."""

    caller: str
    catalog: Catalog
    facts: CallFacts
    carrier_rules: CarrierRules
    field_sources: FieldFacts | None
    rows: list[dict[str, Any]]
    seen: dict[tuple[str, str, str, str, str | None, str | None, str | None], "_Kept"]
    # The rows of no identity `seen` holds, by the call each came from (`_derive_captured`).
    exact: dict[tuple[Any, ...], "_Kept"]
    # F5 §6.2 (W29). One entry per metadata item the chains carried — a header, a query
    # parameter — already redacted. Separate from `rows` because it is per ENTRY and a
    # chain may carry any number, which is why D01 gives it a side table rather than
    # columns.
    metadata: list[dict[str, Any]]
    # Spec 2026-09-21 §3c: the module's method symbols by bare descriptor, what a
    # captured `handler` lambda's body name is joined to — empty for a catalog declaring
    # no `handler` capture, which never reads it.
    method_symbols: dict[str, str]
    # §3b: the `fed_by` edges this run's chains wrote, one per chain that captured a
    # readable `channel_link`; inserted once by `run`, the `rows` discipline.
    bindings: list[dict[str, Any]]
    # Spec 2026-10-26 §3a: the static fields that name a verb (`verb_values.fields`),
    # keyed on `(owner, field name)` — what an `http_method: argN` capture reads when
    # its argument is a static field (`enum`- or `field`-kind, D00 §5). Empty for a
    # catalog declaring none.
    verb_fields: dict[tuple[str, str], str]
    # Spec 2026-10-26 §3c: where the executing CLIENT's base address is set
    # (`matches.client_base`, read by `shapes.client_base.client_base_of`) — a relative address is
    # relative to it. None for every catalog not declaring it, whose relative address reads
    # as it always has.
    client_base: Mapping[str, Any] | None = None
    # DR-6 (Vert.x spec §3a). `matches.refuses_unrooted_path`: the framework THROWS on a
    # served path that is empty or has no leading `/`, where another repairs it, so a
    # resolved path of that shape is filed in `refusals` and derives no row. False for
    # every catalog not declaring it, whose paths are repaired as they always were.
    refuses_unrooted: bool = False
    refusals: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # The catalog's roots, so a refusal is filed under the verb its ROOT named
    # (`_root_verb`): the framework throws when the route is made, before any later step.
    roots: Sequence[dict[str, Any]] = ()
    # Vert.x spec §3a. `matches.verbless_serves`: what a chain that never captured a verb
    # serves — `any` (`ANY_METHOD`) for a framework whose route with no verb answers every
    # verb, written on the row as `method_kind` beside its NULL method. None for every
    # catalog not declaring it, whose verbless row says nothing about verbs.
    verbless_serves: str | None = None
    # `matches.pathless_serves`: the path a chain that never captured an address serves, in
    # the framework's own spelling (`/*`). None for every catalog not declaring it, whose
    # address-less chain reads as an unread address.
    pathless_serves: str | None = None
    # `matches.path_prefix` (the `annotation_driven` word, plan 2026-11-22 Task 2): a literal
    # in front of every inbound address, outermost mount prefix included, joined by the
    # catalog's `path_join`. None for every catalog not declaring it.
    path_prefix: str | None = None
    # `matches.dispatch` and `matches.bypassed_by` (the `supertype_dispatch` words, plan
    # 2026-11-22 Task 5), for a root whose handler is a class below the catalog's `supertype`
    # (`HANDLER_THROUGH`). None for every catalog declaring none.
    class_dispatch: "_ClassDispatch | None" = None
    # The workspace and the walk's index, for the hop ladders (Task 9), shared with the
    # walk (`index_build.cached_value_index`).
    workspace: "Workspace | None" = None
    values: "ValueIndex | None" = None
    # The path the end being derived was walked back across methods by (`ChainEnd.path`,
    # ruling 5, spec 2026-10-30): its captures are read on that path alone, so each caller
    # of a shared helper reads its own arguments. None for a chain walked from its root.
    path: Path | None = None
    # The end is being derived for one caller's values (`_callers_of_url`): not split again.
    per_caller: bool = False
    # Vert.x spec §3b, for a catalog declaring `passes_on`: each handler argument's outcome
    # (`_judge`), the inbound rows held back until every chain is read so that the routes on
    # one verb and path are ordered (`_settle`), and the `handler_pass_through` questions of
    # the rows whose handler is not readable here. None, None and None for every other
    # catalog, whose rows are written as they are derived, the first handler answering.
    judged: "dict[Any, _Judged] | None" = None
    candidates: "list[_Candidate] | None" = None
    unread: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # Vert.x spec §3c, for a catalog declaring `mount`: the prefixes each route's router is
    # served under (`shapes.mounts`). None for every other catalog, and for a module with no
    # mount, whose routes serve at their root as read.
    mounts: MountReader | None = None
    # Which router a held-back route is made on and through which mounts it is served
    # (`Prefix.places`), for `_settle`: the mount reader where there is one, one reading
    # routers alone otherwise. None for a catalog declaring no `mount`, whose routes are
    # ordered as if on one router.
    routers: MountReader | None = None
    unread_prefixes: dict[tuple[str, str | None, str], dict[str, Any]] | None = None
    # Why a row's method or path was not read (`not_read`, ruled 2026-11-25), filed for the
    # rows the run keeps. None for a caller that files none.
    not_read: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # The root call of the end being derived (`ChainEnd.root`), for a `client_base` whose client
    # is that call's receiver (`client_arg: receiver`, Vert.x spec §3d). None otherwise.
    root: Mapping[str, Any] | None = None
    # `matches.response_fallback` (N9): where an inbound chain's `response` capture writes no
    # argument, the response is read from the handler. None for every catalog not declaring
    # it, whose unwritten response capture reads as unread, as it always has.
    response_fallback: "_ResponseFallback | None" = None
    # The prefixes the end being derived serves under, read once (`_derive`); None until then.
    prefixes: tuple[Prefix, ...] | None = None
    # `matches.request_params` on an inbound catalog whose entries name the marker calls a
    # handler's parameters carry (plan 2026-11-08-python-fastapi-inbound N3, N4), read on each
    # row with the request body (`_row_parameters`). None for every other catalog.
    parameter_rules: ParameterRules | None = None
    # The recipes the rows' framework runs before their handlers (`_row_parameters`), as
    # `roots` rows to write (N11), and the recipe calls a `dependencies=` position names,
    # read once (`_dependency_calls`). None for a catalog that reads no parameters.
    recipe_roots: (
        dict[tuple[str, str | None, str | None, str | None, str | None, str | None], None] | None
    ) = None
    dependency_calls: dict[Any, tuple[Mapping[str, Any], ...]] | None = None
    # A model's fields as its shape model names them, for a model marked as a set of request
    # parameters (R25, `expansion.ModelFields`). None where the catalog reads no parameters or
    # its shape model reads no names off calls.
    model_fields: "ModelFields | None" = None
    # OI-368: where the calls that register a row run (`registration_conditions`), and each
    # inbound row with the alternatives of the calls that made it, written to
    # `endpoint_existence` once the rows are. None where no call of the module is under a test.
    conditions: Conditions | None = None
    registrations: list[tuple[dict[str, Any], Existence]] | None = None
    # Where a request flows in the module's code, read once per run (`_request_flow`), for an
    # inbound catalog declaring a `kind: method` read; None for every other catalog, whose
    # any-method rows nothing doubts.
    request_flow: "_RequestFlow | None" = None


def _derive(end: ChainEnd, context: "_DeriveContext") -> None:
    """One chain's row (or, for an inbound chain that linked a channel, its
    `fed_by` edge instead — the join pass mints the row).

    A registration chain's `handler` (spec 2026-09-21 §3c) is the consumer it
    captured, written on an INBOUND row only: a `lambda` argument's body,
    joined to its full method symbol; NULL for the literal `none` (a
    `discard` step — the true answer), for a poisoned capture (a `divert`
    before it — §5), for an argument of any other kind (a bean handler, the
    bean fold's word), and for a chain that never reached a handler step.
    **The handler never moves the row's resolution**: the row's identity is
    the wire (`protocol`, `path`), which the chain read or did not, and a
    known wire whose consumer is unread is a resolved row with `handler`
    NULL — not an unresolved row, which would say the WIRE was unread.
    `evidence` is a closed set, so the reason stays in the walk, not the
    row.

    **Each prefix is read on its own call** (M-1): where the route's prefixes were reached on
    several paths — a factory building a router per call, included per call — the route is
    derived once per path, its captures (path, verbs, handler) read on that path alone and
    with that path's prefixes, so one call's prefix never pairs with another call's capture."""
    if (
        context.prefixes is None
        and context.routers is not None
        and end.root
        and end.captures.get(_DIRECTION, context.catalog.direction) == "inbound"
    ):
        prefixes = context.routers.of_route(end.root, end.path)
        for path, served in _per_call(prefixes, context.path):
            _derive(end, replace(context, path=path, prefixes=served))
        return
    if not context.per_caller:
        callers = _callers_of_url(end.captures, context)
        if callers:
            for path in callers:
                _derive(end, replace(context, path=path, per_caller=True))
            return
    captures = dict(end.captures)
    if CLASS_PATH in captures:
        # A registration made on no object that writes a keyword may name the object it is
        # made on (`register(Model, site=other)`): which one is not read, so no row is surer
        # than `partial`.
        named = (
            end.root is not None
            and end.root.get("receiver") is None
            and end.root.get("receiver_field") is None
            and any(argument.get("keyword") for argument in end.root["arguments"] or ())
        )
        for filled, exact in _class_paths(captures, context):
            _derive_captured(
                end if exact and not named else replace(end, inexact=True), filled, context
            )
        return
    if _COMPOSE in captures:
        composed_field, halves, join = captures[_COMPOSE]
        captures = {**captures, composed_field: _composed_field(halves, join, captures, context)}
    if _OPTIONS not in captures:
        _derive_captured(end, captures, context)
        return
    # A request made from an options object (spec 2026-11-02 rule 4): one reading per path the
    # object is read on, each its own row, never one merged answer. An inexact path is no surer
    # than `partial`, as a chain the walk back reached inexactly is.
    for filled, exact in _with_request_options(captures, context):
        _derive_captured(end if exact else replace(end, inexact=True), filled, context)


def _derive_captured(
    end: ChainEnd,
    captures: dict[str, Any],
    context: "_DeriveContext",
    answered: "_Judged | None" = None,
) -> None:
    """`_derive`'s row for one reading of the chain's captures; `answered`, the handler where
    the captures were read for one method of a class (`_class_view`)."""
    # Spec 2026-09-21 §4: the root's own direction where it declared one,
    # the catalog's otherwise — read once, because every column and key
    # below that names a direction names this one.
    direction = captures.get(_DIRECTION, context.catalog.direction)
    # A handler that is a class below the catalog's `supertype` (`HANDLER_THROUGH`): one row per
    # method of the class's dispatch table.
    view = (
        _class_view(captures, context)
        if HANDLER_THROUGH in captures and direction == "inbound" and answered is None
        else None
    )
    if isinstance(view, list):
        # A registration that names one method of the class's table (`add_get('/x', View)`)
        # serves that method's row alone. A method text the table has no row for narrows
        # nothing (aiohttp's `*`, every method).
        written = captures.get("http_method")
        named = (
            _verb_of(written, context)
            if written is not None and not isinstance(written, tuple)
            else None
        )
        if named is not None and any(f.get("http_method") == named.upper() for f, _, _ in view):
            view = [each for each in view if each[0].get("http_method") == named.upper()]
        for filled, handled, inexact in view:
            _derive_captured(
                replace(end, inexact=True) if inexact else end, filled, context, handled
            )
        return
    # A module wrapper that hands the request to the handler for some methods only: one row
    # for each of those methods, the handler's; and one any-method row naming the wrapper,
    # which answers the other methods itself, in a way not read (`_wrapper_methods`).
    wrapped = (
        _wrapper_methods(captures, context)
        if answered is None
        and view is None
        and direction == "inbound"
        and "http_method" not in captures
        and context.verbless_serves is not None
        and not (
            NARROWED_BY in captures
            and _narrowed_verbs(
                captures.get("handler"),
                captures[NARROWED_BY],
                context,
                _handler_paths(captures.get("handler"), context),
            )[0]
            is not None
        )
        else None
    )
    if wrapped is not None:
        for method in wrapped[1]:
            _derive_captured(end, {**captures, "http_method": method}, context)
        _derive_captured(
            replace(end, inexact=True), captures, context, _Judged(wrapped[0], ANSWERS)
        )
        return
    # The consumer the chain captured, whatever the direction (read on the row
    # for an inbound one alone, below); and — fix round 1, finding 4 — a
    # channel-sourced chain (`from("ch")…`, spec §5), whose row is decided by
    # what it captured: a WIRE (a sink's `topic`, a composed exchange/routing
    # key) makes it the OUTBOUND row, `caller` the flow method, with an
    # outbound `fed_by` for the source channel (§3b: the channel's wire end
    # is known, so the question is not asked); a handler and no wire makes it
    # the source channel's READER — `read_by`, no row (§5: "a channel-sourced
    # flow with an inline handler is a channel consumer, not a wire"); neither
    # says nothing about any wire (a bridge, `from("a").channel("b")` — the
    # stated boundary). A source whose name could not be read consumes an
    # unknown channel: its wire still derives (no edge to write), its handler
    # reads nothing nameable. A handler folded AFTER a link the chain holds
    # (`from("a").channel("b").handle(h)`, `_READS_LINK`) reads the LINKED
    # channel, M4's rule under `channel_source` too: the framework subscribes
    # `h` to `b`, and `a → b` is the bridge the boundary states — so the edge
    # is `read_by(b, h)` and nothing is written for the source. A link before
    # the handler that could not be read (`channel(<spec>)`, residual fix)
    # is the same bridge to a channel nobody can name: nothing is written,
    # and never `read_by(a, h)` in its place. A link AFTER the handler
    # (`_LINK_SENDER`) is that handler's output, `sends_to`, the wire
    # branch's own edge written here too.
    # Spec §3b: the chain's handlers run in order until one does not pass the request on; that
    # one names the row. None where every one passes on: middleware, no row.
    answering = (
        answered
        if answered is not None
        else view
        if view is not None
        else _answering(captures.get("handler"), context)
    )
    last_handler = answering.symbol if answering is not None else None
    reads_link = _READS_LINK in captures
    read = _string_value(captures[_READS_LINK]) if reads_link else None
    sourced = "channel_source" in captures
    source = _string_value(captures.get("channel_source")) if sourced else None
    if sourced:
        if "channel" in captures:
            direction = "outbound"
        else:
            if not reads_link:
                read = source
            if read is not None and last_handler is not None:
                context.bindings.append(
                    _edge(_READ_BY, read, last_handler, context, "inbound", protocol=None)
                )
            sender = (
                _answering_symbol(captures[_LINK_SENDER], context)
                if _LINK_SENDER in captures
                else None
            )
            sent = _string_value(captures.get("channel_link"))
            if sent is not None and sender is not None:
                context.bindings.append(_edge(_SENDS_TO, sent, sender, context, "inbound"))
            return
    # A verb the catalog spelled as a literal is that literal; one it spelled
    # as `argN` (`A-C2`) is whatever the matched call's own argument reads as a
    # string, and None where nothing could read it — the honest gap, not the
    # root's default.
    declared_verb = captures.get("http_method")
    # A verb list the call does not write as literals (N8): read through the value walk.
    # The writes under a test each walked verb was read through (`Path.written_under`), one
    # entry per path that read it: the verb's rows are served where those tests hold.
    verb_writes: dict[Any, tuple[tuple[tuple[str, str], ...], ...]] = {}
    url_writes: dict[Any, tuple[tuple[tuple[str, str], ...], ...]] = {}
    if _unread_verbs(declared_verb):
        declared_verb, verb_writes = _walked_verbs(declared_verb, context)
    # Several verbs accumulated on one chain (`repeats`) are one row each (Vert.x spec §3f:
    # `method(GET).method(DELETE)` serves both), in call order, a repeated verb once. One
    # nobody could read is a row of its own, `unresolved` with `method` NULL, so the list
    # never claims to be complete.
    verbs = list(
        dict.fromkeys(
            _verb_of(each, context)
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
        _handler_paths(captures.get("handler"), context) if direction == "inbound" else ()
    )
    # The module wrappers a request runs through before the handler (`Path.ran_through`): each
    # starts work at the row's address as a recipe the framework runs first does, so its own
    # calls are on the route's trace (OI-534).
    through = tuple(dict.fromkeys(body for _, path in handler_paths for body in path.ran_through()))
    # A verbless route whose handler passed a decorator the catalog's `annotations` state the
    # methods of serves exactly those methods, one row each.
    narrowed, unsure = (
        _narrowed_verbs(captures.get("handler"), captures[NARROWED_BY], context, handler_paths)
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
        _any_method_doubted(
            captures.get("handler"), answering, context, handler_paths, _registered_at(end)
        )
        if verbless and direction == "inbound" and context.request_flow is not None
        else None
    )
    if doubt is not None:
        end = replace(end, inexact=True)
    # A verbless route of a framework that serves it for every verb says so on the row
    # (`method_kind`, Vert.x spec §3a), never by the NULL method alone, which reads as "nobody
    # read the verb".
    method_kind = context.verbless_serves if verbless and direction == "inbound" else None
    # What the address is (`url_is`): a pattern is published verbatim and linked by nothing.
    path_kind = _URL_IS.get(str(captures.get("url_is")))
    # Per destination below: a route expression decides each one's own.
    declared_path_kind = path_kind
    # `disable()` without a later `enable()`, or `remove()`: the framework serves nothing.
    serving = captures.get(_SERVES, True) is True
    body_argument = captures.get("body")
    response_argument = captures.get("response")
    # A chain's own identity comes from EITHER an address capture — `url`
    # (CP-2's peer/path split, `aws-sqs-sdk.yml`'s absolute queue URL) and
    # 2F's `base`, composed into one address by `_composed_address` — OR a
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
        channel_argument = _address_read(captures.get("channel"), context)
        literal = channels_of(channel_argument)
        channel_via_forms = captures.get("channel_via") or []
        if literal[0][2] != "resolved" and channel_via_forms:
            # **The backward walk, in place of this engine's own one-hop follow** (spec
            # §2b, Task 9). `linked_channels` followed ONE `source` to a call whose owner
            # and method a declared form named; `resolve_site` answers the same position
            # with no cap, and the hoisted identity table says which argument of the
            # producer IS the value. The ladder's order is untouched: the literal read runs
            # first and this answers only where it did not resolve, which is also what
            # keeps `_address_read`'s field rung above working — a field-fed address is
            # already a string by the time it gets here, so this never runs for one.
            #
            # **The position comes from `_captured_at`**, because a capture folds up out of
            # a chain and loses its site, and the walk names a position by
            # `(caller, ordinal, slot)` — the ordinal being what bounds the `escapes`
            # window (`core._used_at`). Resolving in the wrong method would read a
            # same-numbered value of another method and fabricate; `test_fluent_
            # registrations.py`'s negative half pins exactly that.
            destinations = (
                _walked_channels(channel_argument, context, channel_via_forms, context.path)
                or literal
            )
        else:
            destinations = literal
    elif (
        context.pathless_serves is not None
        and direction == "inbound"
        and not any(field in captures for field in _ADDRESS_FIELDS)
    ):
        # A route that never named a path serves every path, in the framework's own spelling
        # (`pathless_serves`), read in full: the framework stores no path, and that is exact.
        destinations = [(None, context.pathless_serves, str(Resolution.RESOLVED))]
    else:
        # One per url argument, and per path the client's defaults are read on (rule 4): a
        # destination two paths give alike is one.
        url_arguments = _url_arguments(captures, context) if "url" in captures else [None]
        # An address read as one of several (a joined text over a name with two writes) is
        # served where the write it was read through runs (`Path.written_under`), as a verb.
        written = _url_writes(captures, context) if len(url_arguments) > 1 else {}
        destinations = []
        for url_argument in url_arguments:
            for peer, path, resolution in _composed_address(captures, context, url_argument):
                # A leading piece of a served path that was not read is no host: it is the
                # hole of a prefix not read (ruled 2026-11-28).
                if direction == "inbound" and path and path.startswith(_UNREADABLE_HOST):
                    path = UNREAD_PREFIX + path.removeprefix(_UNREADABLE_HOST)
                destinations.append((peer, path, resolution))
                under = written.get(str((url_argument or {}).get("value")))
                if under:
                    url_writes[destinations[-1]] = under
        destinations = list(dict.fromkeys(destinations))
    # A route expression's destinations are the paths its reads give (`url_is: expression`).
    expression_kinds: dict[tuple[str | None, str | None, str], str] = {}
    if captures.get("url_is") == URL_IS_EXPRESSION:
        destinations, expression_kinds = _expression_destinations(destinations)
    # Computed once, outside the destinations loop — the same
    # `single_call` reasoning: neither depends on peer/path/resolution, and
    # `argument_descriptor` appends to the shared `referenced` accumulator,
    # so calling it once per row rather than once per destination keeps
    # that list from carrying the same shape root once per channel.
    request_shape = argument_descriptor(body_argument, context.facts, context.carrier_rules)
    # A response type the call names through a module name (`response_model=Out`, `Out` imported
    # from another file) is the class that name holds, read through the value walk.
    response_argument = _class_named(response_argument, context)
    response_shape = _response_descriptor(
        response_argument, captures.get("response_is"), context.facts, context.carrier_rules
    )
    from_handler = False
    # Checkpoint ruling I1: a declared response capture that was not read drops the row.
    response = _Response(
        response_shape,
        _capture_resolved("response" in captures, response_argument, response_shape),
    )
    # N9: a response capture that writes nothing is read from the handler instead.
    if (
        context.response_fallback is not None
        and "response" in captures
        and response_argument is None
        and direction == "inbound"
    ):
        response = _handler_response(answering, context.response_fallback, context)
        response_shape = response.shape
        from_handler = True
    # Spec 2026-09-21 §3c: the consumer, on an inbound row alone — an outbound
    # registration hands its messages to nobody in this module. Where the
    # chain's link sits AFTER a handler (finding 3), the row's handler is
    # THAT handler — the wire's consumer — not whatever a later `handle`
    # after the link captured, which reads the channel instead. A handler
    # that followed a link (`_READS_LINK`) is that channel's reader and not
    # the wire's consumer whether or not the link could be read (residual
    # fix): an unreadable link before it leaves the row's handler NULL rather
    # than crediting the wire with a consumer the framework subscribed
    # elsewhere.
    link_after_handler = _LINK_SENDER in captures
    handler = (
        (
            _answering_symbol(captures[_LINK_SENDER], context)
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
    link = _string_value(captures.get("channel_link"))
    # The media a served route declares; an outbound row serves nothing, so it carries none.
    consumes, produces = media_columns(captures) if direction == "inbound" else (None, None)
    # DR-6: a registration the framework raises on derives no row, and is filed once per
    # address it names: a verb list written empty (N8, ruling R1), or a response type the
    # framework cannot build (N9).
    refused = (
        NO_METHODS
        if declared_verb == ()
        else INVALID_RESPONSE_TYPE
        if response is _REFUSED_RESPONSE
        else None
    )
    if refused is not None:
        if direction == "inbound" and context.refusals is not None:
            for verb, (_, path, _) in product(verbs or [None], destinations):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=method_kind,
                    path=path,
                    reason=refused,
                    caller=context.caller,
                    handler=handler,
                )
        return
    # Vert.x throws at `route("bad")`, before any `method(…)` on the route runs: a refused path
    # is ONE refusal, under the verb the root named, however many verbs the chain went on to
    # add (`file_refusal` keeps one row per address).
    refused_verb = _root_verb(end, context) if context.refuses_unrooted else None
    # Spec §3c: every prefix the route's router is served under, one row each; the root alone
    # where no mount received it. Read by the router reader of a module that mounts nothing
    # too, for the router each prefix places the route on (`_settle`).
    prefixes: tuple[Prefix, ...] = (ROOT,)
    if context.prefixes is not None and direction == "inbound":
        prefixes = context.prefixes
    elif context.routers is not None and direction == "inbound" and end.root:
        prefixes = context.routers.of_route(end.root, end.path)
    # OI-368: where the calls making the row run, per prefix (the includes and mounts it is
    # served through), read once per prefix.
    existing: dict[tuple[int, Any], Existence | None] = {}
    for verb, (peer, path, url_resolution), prefix in product(verbs, destinations, prefixes):
        path_kind = expression_kinds.get((peer, path, url_resolution), declared_path_kind)
        # An address nobody read takes no prefix: one row for it, not one per prefix.
        if path is None and prefix is not prefixes[0]:
            continue
        under = tuple(
            dict.fromkeys(
                (*one, *other)
                for one in verb_writes.get(verb, ((),))
                for other in url_writes.get((peer, path, url_resolution), ((),))
            )
        )
        if (id(prefix), under) not in existing:
            existing[(id(prefix), under)] = _existence(end, prefix, direction, context, under)
        alternatives = existing[(id(prefix), under)]
        # A test decided false on every path the row's calls run on: they register nothing
        # (ruling R2 of 2026-11-25), as calls under `if False:` do.
        if alternatives is not None and not alternatives.tied:
            continue
        # 2O design §8, folded in from single_call: identity is the URL the
        # framework serves, canonicalized before the dedup key below is built
        # from it (`domain/paths.py`). Inert for every fluent catalog shipped
        # today, all of which are outbound — R8's exclusion, stated here
        # rather than left implicit, because a future inbound fluent catalog
        # would need it and would otherwise have to rediscover it.
        if path is not None and serves_urls(context.catalog.protocol, direction):
            # DR-6: a path the framework refuses is recorded and never reaches the
            # canonicaliser, whose leading-slash repair would serve an address the
            # framework does not. The framework looks at the first character alone, so a
            # partly read path is refused too where that character was read (`"bad" + id`);
            # one whose first piece is unread (`prefix + "/x"`) is undecided and keeps
            # today's behaviour (`inbound_routes.is_unrooted`).
            if (
                context.refuses_unrooted
                and direction == "inbound"
                and context.refusals is not None
                and url_resolution in (str(Resolution.RESOLVED), str(Resolution.PARTIAL))
                # A pattern is never checked: Vert.x skips `checkPath` for a regex route.
                and path_kind != PATH_KIND_PATTERN
                # A join that supplies the slash (`single_slash`) roots a path behind a prefix.
                and not (
                    prefix.text is not None
                    and context.catalog.matches.get("path_join") == SINGLE_SLASH
                )
                and is_unrooted(path, url_resolution == str(Resolution.RESOLVED))
            ):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=refused_verb,
                    method_kind=_root_method_kind(end, context),
                    path=path,
                    reason=UNROOTED_PATH,
                    caller=context.caller,
                    handler=handler,
                )
                continue
            # A framework joining by plain concatenation serves the path as written
            # (`path_join: concatenate`, ruling R23; `single_slash`, D02): nothing is cleaned.
            if context.catalog.matches.get("path_join") not in (CONCATENATE, SINGLE_SLASH):
                path = canonical_http_path(path, path_kind)
        # A route the framework does not serve derives nothing — below a refusal, which the
        # framework raises when the route is made, before any `disable()` could run.
        if not serving:
            continue
        # Every handler passes the request on (spec §3b): middleware serves nothing of its own.
        # Below a refusal too, which the framework raises before any handler runs.
        if answering is None:
            continue
        # **The query string is not part of the address** (`OI-151`), and it comes off HERE —
        # after the canonicaliser and before the dedup key below, which is built from the
        # path and must be built from the one the row publishes. `single_call` makes the same
        # call at the same point in its own loop; one function answers for both, which is
        # `OI-144`'s lesson about two engines and one piece of evidence.
        # A pattern's `?` is a quantifier, not a query string: it keeps every character.
        path, query = (path, ()) if path_kind == PATH_KIND_PATTERN else query_entries(path)
        # The mount's prefix goes in front of the address the route itself named and the
        # framework accepted (spec §3c), at the weaker of the two words.
        if path is not None and PATH_TAIL in captures:
            path = _with_tail(path, *captures[PATH_TAIL])
        if context.mounts is not None and path is not None:
            # A route expression's own text behind a prefix drops its leading `^`, as the
            # framework's route text does (probe: `_join_route('a/', '^in$')` is `a/in$`).
            if prefix.text and (peer, path, url_resolution) in expression_kinds:
                path = path.removeprefix("^")
            path = context.mounts.joined(prefix, path, path_kind == PATH_KIND_PATTERN)
            # A mount with an empty prefix of a route whose path below it is empty too is one
            # the framework refuses (`empty_path`, plan 2026-11-08 N7): no row, the refusal
            # filed. Decided only on a route path read whole.
            if (
                context.refusals is not None
                and url_resolution == str(Resolution.RESOLVED)
                and any(not path[offset:] for offset in prefix.empty_after)
            ):
                file_refusal(
                    context.refusals,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=method_kind,
                    path=path,
                    reason=EMPTY_PATH,
                    caller=context.caller,
                    handler=handler,
                )
                continue
            url_resolution = weaker(url_resolution, prefix.resolution)
            # A prefix not read whole says where it was not read (`mount_prefix`), filed for
            # the rows the run keeps, by the path the row publishes (`path_prefix` included).
            if prefix.unread and context.unread_prefixes is not None:
                file_unread_prefix(
                    context.unread_prefixes,
                    protocol=context.catalog.protocol,
                    method=verb,
                    method_kind=method_kind,
                    path=(
                        path
                        if context.path_prefix is None
                        or direction != "inbound"
                        or path_kind == PATH_KIND_PATTERN
                        else context.path_prefix + path
                    ),
                    path_kind=path_kind,
                    prefix=prefix,
                    caller=context.caller,
                )
        # The catalog's own literal goes in front of everything, mounts included; a pattern
        # is published verbatim (`url_is: pattern`).
        if (
            context.path_prefix is not None
            and path is not None
            and direction == "inbound"
            and path_kind != PATH_KIND_PATTERN
        ):
            path = context.path_prefix + path
        # Checkpoint ruling I1, folded in from single_call: a capture that
        # WAS reached but which the scanner could not read drops the row's
        # resolution; a capture never reached at all is simply not part of
        # this chain's declaration and cannot fail it. Presence of the key
        # is what separates the two — a reached step always writes its
        # declared field, even when the slot it addresses is empty (I4), so
        # `None` under a key that exists is a read failure while an absent
        # key is no claim at all. `verb is not None or verbless` is
        # single_call's own rule (`_verb_of` callers): the missing verb
        # narrows a verbless row's resolution only when a verb was declared
        # but unreadable, never when none was ever declared at all — "this
        # method calls something over a channel" stays true and useful on
        # its own.
        # **THE ROW CARRIES THE ADDRESS'S OWN WORD**, which is `single_call`'s rule
        # verbatim (`engines/single_call.py`, spec 2026-10-18 §5) and the other half of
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
        row_request_shape = request_shape
        parameter_entries: list[dict[str, Any]] = []
        recipes: tuple[str, ...] = ()
        if context.parameter_rules is not None and direction == "inbound" and handler is not None:
            refused_by, row_request_shape, parameter_entries, recipes = _row_parameters(
                handler,
                verb,
                path,
                url_resolution,
                context.parameter_rules,
                context,
                captures.get("dependencies"),
                prefix,
            )
            # A refused route is never published, whether or not this run files questions.
            if refused_by is not None:
                if context.refusals is not None:
                    file_refusal(
                        context.refusals,
                        protocol=context.catalog.protocol,
                        method=verb,
                        method_kind=method_kind,
                        path=path,
                        reason=refused_by,
                        caller=context.caller,
                        handler=handler,
                    )
                continue
        captures_read = (
            (verb is not None or verbless)
            # What the captures PRODUCED, the `single_call` change one engine along
            # (`OI-77`, W43's review): a body capture that filled its column did not fail.
            and _capture_resolved("body" in captures, body_argument, request_shape)
            and response.read
        )
        resolution = (
            url_resolution
            if captures_read and url_resolution != str(Resolution.UNRESOLVED)
            else str(Resolution.UNRESOLVED)
        )
        # N9: a response read from the handler that names no one type leaves the row's address
        # read and its response not, so the row is no surer than `partial`.
        if not response.whole and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        # A handler not readable here (spec §3b): its identity is read, whether it passes the
        # request on is decided in code this analysis does not read, so the row is `partial`
        # and a `handler_pass_through` question names that code.
        # A chain the walk back reached on an inexact path (spec 2026-11-02 rule 9, review 3
        # re-review M-B) is kept, never surer than `partial`.
        if end.inexact and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        read_resolution = resolution
        unreadable = answering.outcome == UNREADABLE
        if unreadable and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        # An inbound row of a catalog declaring `passes_on` is held back (`_settle`): which of
        # the routes on its verb and path answers is decided once every chain is read, and the
        # dedup key below is applied there, among the routes that answer.
        ranked = (
            context.candidates is not None
            and direction == "inbound"
            and path is not None
            and (verb is not None or verbless)
        )
        # Through `_metadata_row` like every other entry this engine writes, so the value is
        # masked by the same redactor on the same rule — a query parameter named
        # `access_token` is exactly the shape that matters.
        entries = [
            *(
                _metadata_row(entry, context, direction, verb, path)
                for entry in captures.get(_COLLECTED) or ()
            ),
            *(
                _metadata_row(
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
                for name, value in query
            ),
            *parameter_entries,
            *_host_entries(prefix, context, direction, verb, path, handler),
        ]
        kept: _Kept | None = None
        if path is not None and (verb is not None or verbless) and not ranked:
            # `verb or ""` — single_call's own dedup key (`_matching_method`'s
            # caller): a verbless row has no method to distinguish it by, so
            # every verbless resolved identity collapses to `(protocol,
            # direction, "", path)`, deduping on `(protocol, direction, path)`
            # alone exactly as the brief requires; a verbed row's own `verb` is
            # always a non-empty string, so this is unchanged for every shipped
            # fluent catalog (okhttp/webclient/restclient), none of which is
            # verbless.
            #
            # **`caller` and `peer` ARE in the key** (F5 §6.1 rule 1, W27 fix), and this
            # comment used to say the opposite — "outbound producer rows collapse across
            # callers on wire identity alone". They should not. Measured on a two-caller
            # probe: two hosts and one path derived ONE row with the second caller gone —
            # no row, no peer, no gap, no question. That is RC-5, comparing identity
            # without `peer`, which W27 removed from the inbound/outbound merge and left
            # standing here.
            #
            # "Collapse only within one caller, where both sides are observable" (§6.1):
            # one method calling one target twice is still one row, because caller and
            # peer are equal there.
            #
            # **An INBOUND row is keyed on what it serves instead**: `(protocol, verb,
            # path, handler)`, with no `caller` and no `peer`. The method that registered a
            # route is not part of the route's wire identity, so the same route answered by
            # the same handler, registered from two methods, is one consumer registered
            # twice; the same handler on two routes, or two handlers on one route, stay two
            # rows. A NULL handler is a valid part: two handler-less registrations of one
            # route are one row. The outbound key is unchanged.
            inbound = direction == "inbound"
            key = (
                context.catalog.protocol,
                direction,
                verb or "",
                path,
                None if inbound else context.caller,
                None if inbound else peer,
                handler if inbound else None,
            )
            # **Rule 4 for rows of one identity** (review 3 re-review 2, m-2). Every column this
            # row publishes beside its identity, with its metadata: two chains equal in all of
            # it are one request, and the row keeps the more exact resolution of the two; two
            # that differ in any of it are two requests the table cannot hold apart (one row
            # per identity, its metadata keyed to it), so the one row is true of neither alone
            # and no surer than `partial`.
            published = (
                handler,
                row_request_shape,
                response_shape,
                consumes,
                produces,
                path_kind,
                method_kind,
                entries,
            )
            seen = context.seen.get(key)
            _recipe_roots(context, (*recipes, *through), verb, path, method_kind, path_kind)
            if seen is not None:
                seen.merged(published, resolution)
                _registered(context, seen.rows, alternatives)
                continue
            kept = _Kept(published)
            context.seen[key] = kept
        elif not ranked:
            # **One call gives one row** (ruled by the user 2026-11-05). A row the key above
            # does not hold (no path, or a verb not read) is not merged with another call's row
            # that reads the same: two requests whose address is not read are two rows. The
            # paths of ONE chain (rule 9) are one request, so the key is the call itself (its
            # root, its terminal, the call that sends it) with what identifies a row (verb,
            # path, caller, peer) and the channels its edges name, so no edge is dropped.
            # Paths that differ only in a published part (a body, a header) are one `partial`
            # row, the rule for rows of one identity above (round 4, ruled by the user
            # 2026-11-03); a verb or an address read on a branch stays a row of its own.
            one_call = (
                _site_key(end.root) if end.root else None,
                None if end.terminal is None else _site_key(end.terminal),
                None if end.sent_at is None else _site_key(end.sent_at),
                context.catalog.protocol,
                direction,
                verb,
                path,
                context.caller,
                peer,
                source,
                link,
                read,
            )
            published = (
                handler,
                row_request_shape,
                response_shape,
                consumes,
                produces,
                path_kind,
                method_kind,
                entries,
            )
            seen = context.exact.get(one_call)
            _recipe_roots(context, (*recipes, *through), verb, path, method_kind, path_kind)
            if seen is not None:
                seen.merged(published, resolution)
                _registered(context, seen.rows, alternatives)
                continue
            kept = _Kept(published)
            context.exact[one_call] = kept
        metadata: list[dict[str, Any]] = [] if ranked else context.metadata
        # Below the dedup `continue` on purpose: a row the key already saw writes no second
        # copy of its own metadata either.
        metadata.extend(entries)
        if source is not None:
            # Finding 4: the channel-sourced chain reached a wire — the source
            # channel's wire end is this row, an outbound `fed_by`.
            context.bindings.append(
                _edge("fed_by", source, context.caller, context, direction, path, resolution)
            )
        # Spec 2026-09-21 §5, §0b A4: a handler folded AFTER the link —
        # `.channel("x").handle(h)` — is a READER of the linked channel, the
        # same edge a handler's own annotation writes; the join pass then
        # mints the row naming the feeder and that reader, beside any other
        # reader of the channel. The channel is the one the handler FOLLOWED
        # (`_READS_LINK`), not the chain's last link, which a `.channel("y")`
        # after the handler overwrote (`OI-115`'s shape). Only a handler the
        # chain could name and a link it could read: an unread handler is no
        # reader, and an unreadable link is a channel nobody can name.
        if direction == "inbound" and read is not None and last_handler is not None:
            context.bindings.append(
                _edge(_READ_BY, read, last_handler, context, direction, protocol=None)
            )
        if link is not None and direction == "inbound" and link_after_handler:
            # Finding 3: a link AFTER the handler is the handler's OUTPUT channel
            # — `sends_to`, and the row derives with that handler: the wire's
            # consumer is known, and what it hands on is a separate edge.
            if handler is not None:
                context.bindings.append(_edge(_SENDS_TO, link, handler, context, direction))
        elif link is not None:
            # Spec 2026-09-21 §3b: the `fed_by` edge — the wire this chain read,
            # the constructing method, the registration's direction. An inbound
            # chain writes the edge INSTEAD of its row (the plan's ruling: the
            # join pass owns rows for linked registrations, so a linked adapter
            # is never counted twice — and `call_endpoints`' guard would refuse
            # the minted row, handler and all, behind a chain row with the same
            # identity); an outbound one writes both, its edge existing so that
            # `config_join.gaps` stops asking who feeds the channel. The row's
            # own `resolution` travels with it: the edge stands in for the row.
            context.bindings.append(
                _edge("fed_by", link, context.caller, context, direction, path, resolution)
            )
            if direction == "inbound":
                continue
        row = {
            "protocol": context.catalog.protocol,
            "direction": direction,
            # Not `str(verb)`: a verbless chain's `verb` is genuinely None
            # (no root ever declared `http_method`), and `str(None)` would
            # write the literal text "None" into a column NULL is supposed
            # to mean "no verb" — single_call's own `method: verb` (never
            # stringified) is the same answer for the same reason.
            "method": verb,
            "path": path,
            "handler": handler,
            "caller": context.caller,
            "peer": peer,
            "handler_signature": None,
            "resolution": resolution,
            "evidence": "compiler",
            "catalog_id": context.catalog.id,
            "request_shape": row_request_shape,
            "response_shape": response_shape,
            "consumes": consumes,
            "produces": produces,
            "path_kind": path_kind if path is not None else None,
            "method_kind": method_kind,
        }
        # A column not read says why where nothing on the row does (`not_read`, ruled
        # 2026-11-25): the doubt of an any-method row, and a path not read of a registration
        # in a loop, whose values no rule lists.
        if direction == "inbound" and context.not_read is not None:
            if doubt is not None and verb is None:
                file_not_read(
                    context.not_read,
                    row,
                    column="method",
                    reason=doubt[0],
                    at=doubt[1],
                    ordinal=doubt[2],
                )
            at = _registered_at(end)
            if (
                path is None
                and context.values is not None
                and (context.values.sites.get(at) or {}).get("loop_group") is not None
            ):
                file_not_read(
                    context.not_read,
                    row,
                    column="path",
                    reason=NON_ENUMERABLE,
                    at=at[0],
                    ordinal=at[1],
                )
        # Dispatch that can run several bodies (`_Judged.alternatives`) is the narrowed case
        # several handlers on one route already are: one row per answering body, each judged
        # on its own, `narrowed` among them (`_settle`). The route's metadata goes with the
        # first, since every one is the same registration.
        variants = answering.alternatives or (answering,)
        for position, variant in enumerate(variants):
            variant_row = row
            if len(variants) > 1:
                variant_resolution = read_resolution
                if variant.outcome == UNREADABLE and variant_resolution == str(Resolution.RESOLVED):
                    variant_resolution = str(Resolution.PARTIAL)
                variant_row = {**row, "handler": variant.symbol, "resolution": variant_resolution}
                if from_handler and context.response_fallback is not None:
                    # A response read from the handler is each body's own.
                    own = _handler_response(variant, context.response_fallback, context)
                    variant_row["response_shape"] = own.shape
                    if not own.whole and variant_resolution == str(Resolution.RESOLVED):
                        variant_row["resolution"] = str(Resolution.PARTIAL)
            variant_unread = variant.unread if variant.outcome == UNREADABLE else None
            _registered(context, [variant_row], alternatives)
            if ranked and context.candidates is not None:
                context.candidates.append(
                    _Candidate(
                        row=variant_row,
                        metadata=metadata if position == 0 else [],
                        registered=_registered_at(end),
                        unread=variant_unread,
                        places=_placed(
                            prefix, _registered_at(end), _order_of(captures.get(_ORDER))
                        ),
                    )
                )
                continue
            if len(variants) > 1 and variant_row["resolution"] == str(Resolution.RESOLVED):
                variant_row = {**variant_row, "resolution": str(Resolution.NARROWED)}
            context.rows.append(variant_row)
            if kept is not None:
                kept.rows.append(variant_row)
            if variant_unread is not None and context.unread is not None:
                file_unread(context.unread, variant_row, variant_unread)


def _existence(
    end: ChainEnd,
    prefix: Prefix,
    direction: str,
    context: "_DeriveContext",
    through: tuple[tuple[tuple[str, str], ...], ...] = ((),),
) -> Existence | None:
    """Where the calls making an inbound row run (OI-368, `registration_conditions`): every
    include or mount on one serving place of `prefix`, outermost first, then the route's root
    and terminal calls — OR-ed across the places. Each place is read in the calling context
    the row was derived in: the calls its own path and its routers' paths chose (review Major
    1), and the paths its prefix's words were read on (re-review R1-1). A place whose router
    was reached on a path that disagrees with the row's is not one the row was served
    through. `through` holds the writes under a test another value of the row was read
    through (a verb list), one entry per path that read it: each is one more way the row is
    served. None for an outbound row, and where no call of the module is
    under a test."""
    if context.conditions is None or direction != "inbound":
        return None
    own = [_site_key(site) for site in (end.root, end.terminal) if site]
    walked = context.path or end.path
    found: set[Conjunction] = set()
    untied: set[Conjunction] = set()
    places = prefix.places or (ANY_ROUTER,)
    read = False
    for place in places:
        paths = [router[1] for router, _ in place if router is not None]
        joined = walked
        for path in paths:
            joined = path if joined is None else joined.joined(path)
            if joined is None:
                break
        if paths and joined is None:
            continue
        mounts = [at[0] for _, at in place if at is not None]
        # The calls that gave the prefix its words count too (re-review R1-1): a helper called
        # with two prefix values is two calls, each its own row's.
        contexts = [joined]
        if prefix.chosen_on:
            contexts = [
                on if joined is None else joined.joined(on)
                for on in sorted(prefix.chosen_on, key=repr)
            ]
            contexts = [one for one in contexts if one is not None]
        for context_path in contexts:
            chosen = context_path.calls_into() if context_path is not None else {}
            # A write under a test the row's lists were read through (`field_write.guards`,
            # ruling R1 of 2026-11-25) is one more thing its registration ran through.
            writes = context_path.written_under() if context_path is not None else ()
            for more in through:
                sites: list[Site] = [*mounts, *writes, *more, *own]
                read = True
                found |= context.conditions.of_sites(sites, chosen, on=context_path)
                untied |= context.conditions.of_sites(sites, chosen, untied=True, on=context_path)
    if not read:
        # Every place disagreed with the row's path: read them in no calling context.
        for place in places:
            mounts = [at[0] for _, at in place if at is not None]
            for more in through:
                found |= context.conditions.of_sites([*mounts, *more, *own])
                untied |= context.conditions.of_sites([*mounts, *more, *own], untied=True)
    return Existence(frozenset(found), frozenset(untied), tuple(own))


def _registered(
    context: "_DeriveContext", rows: Iterable[dict[str, Any]], existence: Existence | None
) -> None:
    """Each of `rows` made by calls that run where `existence` says (`_existence`)."""
    if existence is None or context.registrations is None:
        return
    context.registrations.extend((row, existence) for row in rows)


def _root_verb(end: ChainEnd, context: "_DeriveContext") -> str | None:
    """The verb the chain's ROOT call named — `get("bad")`'s GET, `route(PUT, "bad")`'s PUT —
    or None for a root naming none (`route("bad")`), read as the root walk read it."""
    root = _matching_root(dict(end.root), context.roots) if end.root else None
    if root is None or "http_method" not in root["captures"]:
        return None
    captured = _resolve_captures({"http_method": root["captures"]["http_method"]}, dict(end.root))
    verb = captured["http_method"]
    # A verb list (N8) names the root's verb only where it holds exactly one.
    if isinstance(verb, tuple):
        verb = verb[0] if len(verb) == 1 else None
    return _verb_of(verb, context)


def _root_method_kind(end: ChainEnd, context: "_DeriveContext") -> str | None:
    """`_root_verb`'s marker (Vert.x spec §3a): `verbless_serves` for a root that names no verb
    (`route("bad")` answers every verb), None for one that names a verb, read or not, and for
    a root the catalog's roots do not match, whose verb nobody read."""
    root = _matching_root(dict(end.root), context.roots) if end.root else None
    if root is None or "http_method" in root["captures"]:
        return None
    return context.verbless_serves


def _verb_of(argument: Any, context: "_DeriveContext") -> str | None:
    """One verb a chain captured: a literal the catalog spelled is that literal; one read off
    an argument (`A-C2`) is the string it reads as, or the static field `verb_values` names,
    and None where nothing could read it — the honest gap, not the root's default."""
    if isinstance(argument, str):
        return argument
    return _string_value(argument) or static_field_value(argument, context.verb_fields)


class _Kept:
    """The row(s) one identity published (`_derive`'s dedup key), with what the first chain to
    reach it published beside the key: a later chain of the same identity changes their
    resolution, never adds a row (review 3 re-review 2, m-2)."""

    def __init__(self, published: tuple[Any, ...]) -> None:
        self.published = published
        self.differs = False
        self.rows: list[dict[str, Any]] = []

    def merged(self, published: tuple[Any, ...], resolution: str) -> None:
        """Another chain of this identity: equal in every published column, a row keeps the
        more exact resolution of the two (a row one of several handlers answers stays
        `narrowed`); different in any, every row is no surer than `partial`."""
        if published != self.published:
            self.differs = True
        for row in self.rows:
            if self.differs:
                row["resolution"] = weaker(row["resolution"], str(Resolution.PARTIAL))
            elif (
                row["resolution"] != str(Resolution.NARROWED)
                and weaker(resolution, row["resolution"]) == row["resolution"]
            ):
                row["resolution"] = resolution


@dataclass(frozen=True)
class _Judged:
    """One handler argument's outcome (Vert.x spec §3b) and the handler a row names for it:
    the method the framework runs, or None for an object nothing in the module runs."""

    symbol: str | None
    outcome: str
    # Why an `unreadable` handler is, `(reason, detail)` each (`pass_through.Unread`), for
    # its question.
    unread: tuple[tuple[str, str], ...] = ()
    # Where dispatch can run several bodies and none passes on: each answering body, judged
    # on its own. One row each, `narrowed` (`_settle`) — the case several handlers on one
    # route already are. Empty where one body runs.
    alternatives: tuple["_Judged", ...] = ()


@dataclass(frozen=True)
class _Candidate:
    """An inbound row held back until every chain is read (`_settle`), with what orders it
    against the other routes on its verb and path."""

    row: dict[str, Any]
    metadata: list[dict[str, Any]]
    # The root call that made the route, `(method, ordinal)`: Vert.x numbers its routes as
    # they are made, so within one method the ordinal order IS the registration order.
    registered: tuple[str, int]
    unread: tuple[tuple[str, str], ...] | None
    # Where the route stands (`Place`): each router it is served from, outermost first, with
    # the mount route's place there, and its own `(registered, order)` last. Vert.x orders
    # routes within one router only (`OI-263`), and a mounted router's at its mount route.
    places: frozenset[Place] = frozenset({ANY_ROUTER})


def _judge(
    ends: Sequence[ChainEnd],
    rule: PassThroughRule,
    index: ValueIndex,
    method_symbols: dict[str, str],
    workspace: Workspace,
) -> dict[Any, _Judged]:
    """Every handler argument the chains name, judged once (Vert.x spec §3b): what it runs
    (`HandlerReader`, one producer read per argument that is not a lambda, and its declared
    static type where that read reaches no construction) and then whether that passes the
    request on (`handler_outcomes`, one backward walk per `passes_on` call)."""
    arguments: dict[Any, dict[str, Any]] = {}
    for end in ends:
        captured = end.captures.get("handler")
        for argument in captured if isinstance(captured, tuple) else (captured,):
            if isinstance(argument, dict):
                arguments.setdefault(_handler_key(argument), argument)
    # A module with the framework on its classpath and no route reads nothing more.
    if not arguments:
        return {}
    reader = HandlerReader(
        index,
        rule,
        method_symbols,
        workspace.once(declared_parameters_of),
        lambda: workspace.once(_field_types),
        workspace.once(dispatch_of),
        workspace.once(exact_methods),
    )
    read = {
        key: reader.of(argument, argument.get(_CAPTURED_AT)) for key, argument in arguments.items()
    }
    contexts = {symbol: handler.context for handler in read.values() for symbol in handler.symbols}
    outcomes, unread = handler_outcomes(index, rule.calls, contexts)
    return {key: _judged_of(handler, outcomes, unread) for key, handler in read.items()}


def _mounts(
    ends: Sequence[ChainEnd],
    rules: MountRules,
    index: ValueIndex,
    workspace: Workspace,
    refuses_unrooted: bool,
    catalog: Catalog,
    entry_points: "_EntryPoints | None" = None,
) -> tuple[MountReader | None, dict[tuple[str, int], Mount], dict[int, int]]:
    """The module's mounts (Vert.x spec §3c), by the mount call's site, the reader of the
    prefixes they give, and which way to its mount each mount chain end is (by `id`, for
    filing its refusals); None and nothing where the module mounts nothing, so its routes
    read nothing more.

    A `prefix_from: receiver_path` mount is a chain end whose terminal is the mount call: its
    path is the route's own `url` capture, read at the position the capture carries, and the
    router it mounts on is its root's receiver. A mount call in a helper walked back to each
    caller's route is one chain end per caller, and each is a way of its own (`MountPath`),
    read on its own path. A `prefix_arg` mount is a call of its own, found in one pass over
    the sites."""
    found: dict[tuple[str, int], tuple[MountRule, Mapping[str, Any], list[MountPath]]] = {}
    ways: dict[int, int] = {}
    for end in ends:
        terminal = end.terminal
        # A `chain_result` mount is matched on the chain's ROOT, and the router it mounts is
        # what the chain's terminal returns (design 2026-11-06-reading-decorators §4).
        rule = next(
            (
                rule
                for rule in rules.mounts
                if not rule.by_call
                and terminal is not None
                and rule.matches(end.root if rule.router_arg == CHAIN_RESULT else terminal)
            ),
            None,
        )
        if rule is None or terminal is None:
            continue
        mounted_by = end.root if rule.router_arg == CHAIN_RESULT else terminal
        url = end.captures.get("url")
        at = url.get(_CAPTURED_AT) if isinstance(url, dict) else None
        read = index.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        # The mount's own word from its handler, where its route writes none
        # (`path_fallback`, design §3c): the argument is absent, not unread.
        named = (
            _fallback_word(end, entry_points)
            if entry_points is not None and "url" in end.captures and url is None
            else None
        )
        way = MountPath(
            end.root or None,
            None if read is None or at is None else (read, int(at[2])),
            pattern=_URL_IS.get(str(end.captures.get("url_is"))) == PATH_KIND_PATTERN,
            within=end.path,
            unread="url" in end.captures and read is None and named is None,
            order=_order_of(end.captures.get(_ORDER)),
            made=terminal if rule.router_arg == CHAIN_RESULT else None,
            named=named,
        )
        paths = found.setdefault(_site_key(mounted_by), (rule, mounted_by, []))[2]
        if way not in paths:
            paths.append(way)
        ways[id(end)] = paths.index(way)
    # A router argument is a router where it reaches a registration, or the construction of a
    # router object (`include(router.urls)`).
    stops = frozenset(
        (owner, rule.method) for rule in rules.mounts if rule.registers for owner in rule.owners
    ) | {
        call
        for call in router_producers(
            index, rules.router_types, workspace.once(dispatch_of).ancestors
        )
        if call[1] == "<init>"
    }
    # A mount call on another file's variable (`from app.notes import api`, `api.init_app(app)`)
    # has the owner the binding gave it, as a chain's root has (`bound_call_site_index`).
    owners = _bound_owners(workspace)
    for site in index.sites.values():
        bound = owners.get(_site_key(site))
        owned = site if bound is None else {**site, "owner": bound}
        for rule in rules.mounts:
            if (
                rule.by_call
                and rule.matches(owned)
                and (
                    not rule.registers
                    or mounts_a_router(index, site, rule, stops, rules.router_object)
                )
                # A call that names no parent mounts nothing (`Api()`, `parent_arg`).
                and (
                    rule.parent_arg is None
                    or argument_slot(site["arguments"] or [], rule.parent_arg) is not None
                )
            ):
                slot = (
                    None
                    if rule.prefix_arg is None
                    else argument_slot(site["arguments"] or [], rule.prefix_arg)
                )
                read_at = None if slot is None or slot == UNPACKED_SLOT else (site, slot)
                # The host a `host_arg` mount serves on, read as the prefix is (OI-368); an
                # argument not written, or one that may be in an unpacked value, is no host
                # read: `_hosted` answers it `unresolved`.
                host_slot = (
                    None
                    if rule.host_arg is None
                    else argument_slot(site["arguments"] or [], rule.host_arg)
                )
                host_at = (
                    (site, host_slot)
                    if host_slot is not None and host_slot != UNPACKED_SLOT
                    else ((site, -1) if rule.host_arg is not None else None)
                )
                # A prefix argument the call does not write is the parameter's default, the
                # empty prefix: the router mounts at the parent's root. One that may be in an
                # unpacked value is not read.
                found.setdefault(
                    _site_key(site),
                    (
                        rule,
                        site,
                        [
                            MountPath(
                                site,
                                read_at,
                                unread=slot == UNPACKED_SLOT,
                                host=host_at,
                                parent_arg=rule.parent_arg,
                            )
                        ],
                    ),
                )
    # A catalog whose routers hold a prefix of their own (`router_holds`) reads it even where
    # the module mounts nothing; so does one whose routes are made on nothing, whose router is
    # the list holding them (ruling R8: a list no reader can place is behind `<prefix>`).
    made_on_nothing = entry_points is None and any(
        end.root and end.root.get("invoke_kind") == "static" for end in ends
    )
    # And one whose routers are placed by the lists a root setting names: a router object no
    # list holds is behind the hole too.
    if not found and not rules.holds and not made_on_nothing and rules.root_setting is None:
        return None, {}, {}
    mounts = {key: Mount(rule, site, tuple(paths)) for key, (rule, site, paths) in found.items()}
    reader = _router_reader(
        index,
        workspace,
        rules,
        list(mounts.values()),
        refuses_unrooted,
        catalog,
        None if entry_points is None else entry_points.programs,
        owners,
    )
    return reader, mounts, ways


def _bound_owners(workspace: Workspace) -> dict[tuple[str, int], str]:
    """The one owner the binding gave each call whose facts name none (`settled_owners`), by
    the call's site."""
    sites = effective_call_sites(workspace)
    return {
        _site_key(sites[position]): owner for position, owner in settled_owners(workspace).items()
    }


def _unread_router(end: ChainEnd, rules: MountRules, index: ValueIndex) -> bool:
    """Whether `end` is a route made by a call that may be a mount (`MountRule.registers`,
    not one here: `mounts_a_router`) whose router argument the walk reads as no value on any
    path (`include(router.urls)` on an object no code here builds, `include(lib.urls())`): it
    reaches no function, as a call of it would, and no path ends at a library call a value
    model states hands on what it wraps (`login_required(view)`, judged by the handler reader,
    `_walked_handler`)."""
    terminal = end.terminal
    rule = next(
        (
            rule
            for rule in rules.mounts
            if rule.registers and terminal is not None and rule.matches(terminal)
        ),
        None,
    )
    if rule is None or terminal is None:
        return False
    slot = argument_slot(terminal["arguments"] or [], rule.router_arg)
    if slot is None or slot == UNPACKED_SLOT:
        return False
    for producer, _ in producer_paths(index, terminal, slot, frozenset(), functions=True):
        if producer.ended_at is not None:
            return False
        if producer.reason != EXTERNAL:
            continue
        made = producer.made_by
        site = None if made is None else index.sites.get(made)
        if made is None or site is None or _handed_back(index, made[0], site) is not None:
            return False
    return True


def _router_reader(
    index: ValueIndex,
    workspace: Workspace,
    rules: MountRules,
    mounts: Sequence[Mount],
    refuses_unrooted: bool,
    catalog: Catalog,
    programs: Mapping[tuple[str, int], str] | None = None,
    owners: Mapping[tuple[str, int], str] | None = None,
) -> MountReader:
    """The reader of which router a route is made on and what serves it, over `mounts`."""
    configuring = configuring_calls(catalog, index.sites.values())
    dispatch = workspace.once(dispatch_of)
    declared = router_producers(index, rules.router_types, dispatch.ancestors, configuring)
    return MountReader(
        workspace,
        index,
        rules,
        declared,
        mounts,
        refuses_unrooted,
        configuring,
        programs,
        dispatch if rules.holds else None,
        owners,
    )


def _judged_of(
    handler: Handler,
    outcomes: Mapping[str, str],
    unread: Mapping[str, tuple[tuple[str, str], ...]],
) -> _Judged:
    """One handler argument's outcome from its methods' (`handler_outcomes`): it passes on if
    any of them does, is not readable here if any is (a method with no body among them
    included), and answers otherwise. Where dispatch can run several bodies, each is judged
    on its own as an alternative, with its own reasons alone."""
    if handler.outcome is not None:
        return _Judged(None, handler.outcome, (handler.unread,) if handler.unread else ())
    found = {outcomes[symbol] for symbol in handler.symbols}
    names = {entry for symbol in handler.symbols for entry in unread.get(symbol, ())}
    # A handler method with no body among them (`HandlerReader._runs`) is not readable here
    # unless another of them passes on.
    if handler.unread is not None:
        found.add(UNREADABLE)
        names.add(handler.unread)
    alternatives: tuple[_Judged, ...] = ()
    if len(handler.alternatives) > 1:
        # The no-body reason belongs to the method that has no body, never to an alternative
        # whose own body was read.
        bodiless = handler.bodiless
        alternatives = tuple(
            _Judged(
                symbol,
                UNREADABLE if symbol == bodiless else outcomes[symbol],
                tuple(
                    sorted(
                        {
                            *unread.get(symbol, ()),
                            *((handler.unread,) if symbol == bodiless and handler.unread else ()),
                        }
                    )
                ),
            )
            for symbol in handler.alternatives
        )
    return _Judged(
        handler.symbols[0],
        next(o for o in (PASSES_ON, UNREADABLE, ANSWERS) if o in found),
        tuple(sorted(names)),
        alternatives,
    )


def _field_types(workspace: Workspace) -> dict[str, str]:
    """Each field's declared type, by bare field descriptor — the `Workspace.once` builder the
    pass-through reader asks only where a handler comes from a field."""
    found: dict[str, str] = {}
    for row in workspace.query("fields"):
        returns = row.get("returns")
        declared = json.loads(returns) if isinstance(returns, str) else returns
        if isinstance(declared, dict) and declared.get("symbol"):
            found[bare_descriptor(str(row["symbol"]))] = str(declared["symbol"])
    return found


def _handler_key(argument: dict[str, Any]) -> tuple[Any, ...]:
    """A handler argument's identity: what it names and the site and slot it was read at."""
    return (argument.get("kind"), str(argument.get("symbol")), argument.get(_CAPTURED_AT))


def _answering(captured: Any, context: "_DeriveContext") -> _Judged | None:
    """The handler a chain's row names (Vert.x spec §3b): the first of its handlers, in call
    order, that does not pass the request on, or None where every one does. A catalog
    declaring no `passes_on` has none that passes on, so its first handler answers."""
    arguments = captured if isinstance(captured, tuple) else (captured,)
    if context.judged is None:
        first = arguments[0] if arguments else None
        walked = _walked_handler(first, context)
        if walked is not None:
            return walked
        return _Judged(_handler_symbol(first, context.method_symbols), ANSWERS)
    for argument in arguments:
        judged = context.judged.get(_handler_key(argument)) if isinstance(argument, dict) else None
        if judged is None:
            return _Judged(_handler_symbol(argument, context.method_symbols), ANSWERS)
        if judged.outcome != PASSES_ON:
            return judged
    return None


def _answering_symbol(captured: Any, context: "_DeriveContext") -> str | None:
    answering = _answering(captured, context)
    return answering.symbol if answering is not None else None


def _registered_at(end: ChainEnd) -> tuple[str, int]:
    root = end.root
    return (str(root["caller"]), int(str(root["ordinal"]))) if root else (end.caller, -1)


def _order_of(captured: Any) -> int | str | None:
    """The order a chain set (`order: argN` or `order: last`, last call wins): a literal
    integer, `last`, None where none was set, or `_UNREAD_ORDER` where the argument is not a
    literal."""
    if captured is None:
        return None
    if captured == _LAST:
        return _LAST
    if isinstance(captured, dict) and isinstance(captured.get("value"), int):
        return int(captured["value"])
    return _UNREAD_ORDER


def _placed(
    prefix: Prefix, registered: tuple[str, int], order: int | str | None
) -> frozenset[Place]:
    """Where a route stands (`_Candidate.places`): the places its prefix was reached on, or a
    router nothing names, each ending with the route's own registration and order."""
    return frozenset(
        (*place[:-1], (place[-1][0], (registered, order)))
        for place in prefix.places or (ANY_ROUTER,)
    )


def _runs_before(first: _Candidate, then: _Candidate) -> bool:
    """Whether Vert.x certainly tries `first` before `then` (spec §3b): wherever either
    stands, the other stands on a router it meets, and every meeting tries `first` first
    (`_meets`). A router orders its own routes alone; a route on a router the other is not
    certainly on is in no known order against it."""
    met = [[_meets(one, other) for other in then.places] for one in first.places]
    return (
        all(any(meeting is not None for meeting in row) for row in met)
        and all(any(meeting is not None for meeting in column) for column in zip(*met))
        and all(meeting is not False for row in met for meeting in row)
    )


def _meets(first: Place, then: Place) -> bool | None:
    """Where two routes' places meet, whether `first` is certainly tried there before `then`;
    None where they never do — two routers made by two calls. A route served through a mount
    competes with the parent's own routes at the mount route's place, so they meet on the
    outermost router both are served from, and through one mount route on the next."""
    for (router, at), (other, other_at) in zip(first, then):
        if router is not None and other is not None and not same_router(router, other):
            return None
        if at != other_at:
            return at is not None and other_at is not None and _tried_before(at, other_at)
    return False


def _tried_before(
    first: tuple[tuple[str, int], int | str | None], then: tuple[tuple[str, int], int | str | None]
) -> bool:
    """Whether one router certainly tries the route at `first` before the one at `then`, each
    `(registered, order)`. Routes run by order; a route's own order is the router's count when
    it was made, so two routes nobody ordered are in root-call order within one method and in
    no known order across two. A literal `order(int)` orders against another literal, `last()`
    puts a route after every route not last, and equal orders fall back to registration. A
    route with an unread order, or one ordered against an unordered one, is in no known
    order."""
    (registered, order), (then_registered, then_order) = first, then
    if _UNREAD_ORDER in (order, then_order):
        return False
    if (order == _LAST) != (then_order == _LAST):
        return then_order == _LAST
    if isinstance(order, int) and isinstance(then_order, int) and order != then_order:
        return order < then_order
    if (order is None) != (then_order is None):
        return False
    return registered[0] == then_registered[0] and registered[1] < then_registered[1]


def _settle(
    candidates: list[_Candidate],
    rows: list[dict[str, Any]],
    metadata: list[dict[str, Any]],
    unread: dict[tuple[str, str | None, str | None], dict[str, Any]],
) -> None:
    """The held-back inbound rows that answer (Vert.x spec §3b), written once every chain is
    read. Routes on one verb and path are one wire identity, tried in order: a route some
    other route certainly precedes never runs, since the one before it answers. Of those
    left, one handler is one row (Task 6's key, `resolved`); several handlers are each a row,
    `narrowed` — one of them answers, the code does not say which. Only where they can be on
    one router (`_may_share_router`): each router answers its own requests, so two routers'
    routes on one verb and path are each their router's answer (`OI-263`)."""
    groups: dict[tuple[Any, ...], list[_Candidate]] = {}
    for candidate in candidates:
        row = candidate.row
        groups.setdefault((row["protocol"], row["method"] or "", row["path"]), []).append(candidate)
    for group in groups.values():
        # One handler is one row; two handler objects nothing names (handler NULL) are two
        # registrations, each with its own reason, never merged on the NULL.
        standing = [
            candidate
            for candidate in group
            if not any(_runs_before(other, candidate) for other in group if other is not candidate)
        ]
        kept: dict[Any, _Candidate] = {}
        rivalled: set[Any] = set()
        for candidate in standing:
            key = _row_key(candidate)
            kept.setdefault(key, candidate)
            if any(
                _row_key(other) != key and _may_share_router(other, candidate) for other in standing
            ):
                rivalled.add(key)
        for key, candidate in kept.items():
            row = candidate.row
            if key in rivalled and row["resolution"] == str(Resolution.RESOLVED):
                row = {**row, "resolution": str(Resolution.NARROWED)}
            rows.append(row)
            metadata.extend(candidate.metadata)
            if candidate.unread is not None:
                file_unread(unread, row, candidate.unread)


def _row_key(candidate: _Candidate) -> Any:
    """`_settle`'s row key: the handler, or the registration for a handler nothing names."""
    handler = candidate.row["handler"]
    return handler if handler is not None else candidate.registered


def _may_share_router(first: _Candidate, then: _Candidate) -> bool:
    """Whether two routes can meet on one router (`_meets`): unless every place of each is on
    routers made by other calls than the other's."""
    return any(_meets(one, other) is not None for one in first.places for other in then.places)


def _edge(
    role: str,
    channel: str,
    symbol: str,
    context: _DeriveContext,
    direction: str,
    destination: str | None = None,
    resolution: str = "resolved",
    *,
    protocol: str | None = "",
) -> dict[str, Any]:
    """One `channel_bindings` row (spec 2026-09-21 §3b): `fed_by` carries the
    wire (this catalog's protocol, the destination, the row's own resolution
    — the edge stands in for the row); `read_by` carries the reader and
    nothing about the wire (`protocol=None`, no destination — a reader knows
    only the channel's name); `sends_to` the sender under this catalog's
    protocol, the wire it hands on being the sender's own concern (no
    destination)."""
    return {
        "channel": channel,
        "role": role,
        "symbol": symbol,
        "protocol": context.catalog.protocol if protocol == "" else protocol,
        "direction": direction,
        "destination": destination,
        "catalog_id": context.catalog.id,
        "resolution": resolution,
    }


def _metadata_row(
    entry: dict[str, Any],
    context: "_DeriveContext",
    direction: str,
    verb: str | None,
    path: str | None,
) -> dict[str, Any]:
    """One `endpoint_metadata` row, keyed to the endpoint this chain just derived and
    **redacted here, where the value is read** (F5 §6.2, W29).

    Nothing in this system reads a metadata value — no pass substitutes one into an
    address the way `resolved_config.value` is substituted into a peer — so masking at the
    origin costs no analysis and there is no export query to add for THIS column. A
    compiled-in `Authorization: Bearer …` is realistic and the bundle is the trust
    boundary.

    **It is not the only place the value is written down**, and saying so here was wrong
    until `redact_json` gained its paired rule. The same literal is a `call_site` fact,
    and therefore also `call_sites.arguments` and `raw_facts.payload`; measured on this
    repo's own fixture, `Bearer sk-live-fixture-secret` shipped verbatim in two
    `graph/*.parquet` files of a bundle whose `endpoint_metadata` said `«redacted»`. The
    mask that closes it is the export exit's, keyed on the same name by the same rule —
    so the two agree because they ask the same redactor the same question, not because
    this row is the only copy.

    The redactor keys on the entry's own NAME, which is exactly the shape it was built for
    (`redact_value(key, value)`): `BUILTIN_KEY_PATTERNS` already holds `authorization`,
    `token`, `secret`, `apikey`, `credential`, `password`, `passphrase` and `privatekey`.

    A value that is not a literal — a variable, a field, a method result — resolves to
    None and the row is `unresolved`. That is the distinction the trust columns exist for:
    *this call sends an `Authorization` header whose value we could not read* is a
    materially different statement from *this call sends no such header*, and a table
    that recorded only readable values could not tell them apart.
    """
    name = _string_value(entry["name"]) if entry["name"] is not None else None
    literal = _string_value(entry["value"])
    return {
        "protocol": context.catalog.protocol,
        "direction": direction,
        "method": verb,
        "path": path,
        "caller": context.caller,
        "kind": entry["kind"],
        "name": name,
        # A value whose NAME could not be read is masked WHOLE. The rule keys on the
        # name, so an unread name is an unanswerable question — and `redact_value("")`
        # answers it "not a secret", which is the one direction this module refuses to
        # guess in: a header assembled from a constant field is exactly where a
        # compiled-in credential hides. No live instance on the fixture or the corpora
        # (zero rows carry a value with no name), so this closes a hole rather than
        # changing an answer.
        "value": None
        if literal is None
        else (REDACTED if name is None else _REDACTOR.redact_value(name, literal)),
        "resolution": "resolved" if literal is not None else "unresolved",
        "evidence": "compiler",
        # An entry a call SENDS has no requirement (spec 2026-09-19 §5a) — stated on the
        # row, because a row missing a declared struct key takes the statement's
        # per-value retry route (`workspace.derive`), which the pipeline test forbids.
        "requirement": None,
    }


def _host_entries(
    prefix: Prefix,
    context: "_DeriveContext",
    direction: str,
    verb: str | None,
    path: str | None,
    handler: str | None,
) -> list[dict[str, Any]]:
    """The `host` entry of a row served through a mount with a host (`host_arg`, OI-368): kind
    `host`, named for the header it matches, as vertx-web's `virtualHost` writes one, valued
    with the host the walk read and that read's own word. Its `caller` is the row's handler,
    as on every inbound entry, so the entry is bound to its row."""
    if prefix.host is None:
        return []
    text, resolution = prefix.host
    row = _metadata_row(
        {
            "kind": "host",
            "name": {"kind": "string", "value": "Host"},
            "value": None if text is None else {"kind": "string", "value": text},
        },
        context,
        direction,
        verb,
        path,
    )
    return [{**row, "caller": handler, "resolution": resolution}]


def _row_parameters(
    handler: str,
    verb: str | None,
    path: str | None,
    address: str,
    rules: ParameterRules,
    context: "_DeriveContext",
    dependencies: Any = None,
    prefix: Prefix = ROOT,
) -> tuple[str | None, str | None, list[dict[str, Any]], tuple[str, ...]]:
    """What the handler's parameters demand of a request on one row (plan
    2026-11-08-python-fastapi-inbound N3, N4): the reason the framework refuses the registration
    (None where it does not), the request body's descriptor, and one `endpoint_metadata` entry
    per request parameter (`request_requirements.read_parameters`), `caller` the handler as on
    every inbound entry. The body is the parameter the catalog's `request_body` rule picks with
    each parameter's marker call and kind beside its signature (`contracts._body_parameter`).
    A handler whose parameters were not read demands nothing that can be said.

    **The recipes the framework runs first** (N5, N6), last: each a handler parameter's marker
    names, and each the row's `dependencies=` name (the route's own, `dependencies`, and every
    router's and include's it is served through, `MountReader.dependencies_of` on `prefix`).
    Their own parameters join the row's, recursively (`request_requirements.read_dependant`),
    and the bodies that run are returned for the row's `roots` (N11)."""
    workspace, index = context.workspace, context.values
    if workspace is None or index is None:
        return None, None, [], ()
    declared = workspace.once(declared_parameters_of)
    parameters = declared.get(handler)
    if parameters is None:
        return None, None, [], ()
    markers = parameter_markers(index)
    carrier = context.carrier_rules
    dispatch = workspace.once(dispatch_of)

    def kind_of(reference: Mapping[str, Any]) -> bool | None:
        return is_scalar(
            reference,
            carrier.rules.known_types,
            carrier.enums,
            lambda symbol: symbol in dispatch.scanned or symbol in dispatch.headers,
        )

    variables = _path_variables(frozenset() if path is None else frozenset({path}))
    models = None if context.model_fields is None else context.model_fields.of
    reading = read_parameters(
        rules,
        parameters,
        lambda position: markers.get((handler, position), ()),
        variables,
        kind_of,
        weaker(str(Resolution.RESOLVED), address),
        models,
    )
    if reading.refused is not None:
        return reading.refused, None, [], ()
    recipe_calls = index.recipes.calls
    rows = list(reading.rows)
    recipes: tuple[str, ...] = ()
    if recipe_calls:
        calls: list[tuple[Mapping[str, Any], tuple[str, int] | None]] = [
            (site, (handler, position))
            for position in range(len(parameters))
            for site in recipe_sites(markers.get((handler, position), ()), recipe_calls)
        ]
        calls.extend((site, None) for site in _dependency_calls(dependencies, prefix, context))
        dependant = read_dependant(
            rules,
            calls,
            lambda call, parameter: recipe_bodies(index, call, parameter),
            declared.get,
            lambda method, position: markers.get((method, position), ()),
            lambda found: recipe_sites(found, recipe_calls),
            variables,
            kind_of,
            weaker(str(Resolution.RESOLVED), address),
            models,
        )
        rows.extend(row for row in dependant.rows if row not in reading.rows)
        recipes = dependant.recipes
    every: list[tuple[int, dict[str, Any]]] = []
    body = _body_type(
        {"parameters": list(parameters)},
        context.catalog,
        owner=handler,
        paths=frozenset() if path is None else frozenset({path}),
        index={},
        members={},
        calls=reading.calls,
        scalars={
            position: kind_of(parameter["type"]) for position, parameter in enumerate(parameters)
        },
        every=every,
    )
    declared_body = context.catalog.matches.get("request_body") or {}
    shape: str | None
    if len(every) > 1 or (
        len(every) == 1 and _embeds_one(every[0][0], every[0][1], reading, declared_body, context)
    ):
        shape = _embedded_body(every, reading, declared_body, context)
    else:
        shape = payload_descriptor(
            body, carrier.rules, carrier.enums, context.facts.referenced, carrier.rules.wrappers
        )
    entries = [
        {
            "protocol": context.catalog.protocol,
            "direction": "inbound",
            "method": verb,
            "path": path,
            "caller": handler,
            "kind": kind,
            "name": name,
            "value": None,
            "resolution": resolution,
            "evidence": str(Evidence.DECLARED),
            "requirement": requirement,
        }
        for kind, name, requirement, resolution in rows
    ]
    return None, shape, entries, recipes


def _dependency_calls(
    dependencies: Any, prefix: Prefix, context: "_DeriveContext"
) -> tuple[Mapping[str, Any], ...]:
    """The recipe calls the `dependencies=` a row runs name (N6): the route's own captured
    argument, read on the row's path, then every router's and include's it is served through
    (`MountReader.dependencies_of`), each element of a list its own call, each position read
    once per path (`_DeriveContext.dependency_calls`)."""
    index = context.values
    if index is None:
        return ()
    positions: list[tuple[Mapping[str, Any], int, Path | None]] = []
    at = dependencies.get(_CAPTURED_AT) if isinstance(dependencies, dict) else None
    site = None if at is None else index.sites.get((str(at[0]), int(str(at[1]))))
    if site is not None and at is not None:
        positions.append((site, int(at[2]), context.path))
    reader = context.mounts or context.routers
    if reader is not None:
        positions.extend(reader.dependencies_of(prefix))
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    cache = context.dependency_calls if context.dependency_calls is not None else {}
    for written, slot, path in positions:
        key = (str(written["caller"]), int(str(written["ordinal"])), slot, path)
        if key not in cache:
            cache[key] = tuple(
                call
                for call in producing_calls(index, written, slot, within=path)
                if (str(call.get("owner")), str(call["name"])) in index.recipes.calls
            )
        for call in cache[key]:
            found.setdefault((str(call["caller"]), int(str(call["ordinal"]))), call)
    return tuple(found.values())


def _recipe_roots(
    context: "_DeriveContext",
    recipes: Sequence[str],
    verb: str | None,
    path: str | None,
    method_kind: str | None,
    path_kind: str | None,
) -> None:
    """One `roots` row per recipe the row's framework runs before its handler (N11): at the
    row's own address, `inbound_endpoint`, so the trace from that address starts at each."""
    if context.recipe_roots is None:
        return
    for recipe in recipes:
        context.recipe_roots.setdefault(
            (
                recipe,
                context.catalog.protocol,
                verb,
                path,
                method_kind,
                path_kind if path is not None else None,
            )
        )


def _embeds_one(
    position: int,
    parameter: Mapping[str, Any],
    reading: ParameterReading,
    declared: Mapping[str, Any],
    context: "_DeriveContext",
) -> bool:
    """Whether the framework embeds its ONE body parameter in an object (FastAPI's
    `_should_embed_body_fields`): its marker writes `request_body.embed_arg` as the literal
    `True` (`Body(embed=True)`), or its marker is one of `embed_markers.calls` (`Form`, `File`)
    and its type is no subtype of an `embed_markers.unless_subtype_of` type (a model is read
    whole; a form field is a key of the form) by the module's type hierarchy."""
    marker = reading.marked.get(position)
    if marker is None:
        return False
    arguments = list(marker.site.get("arguments") or [])
    reference = declared.get("embed_arg")
    written = None if reference is None else _arg_at(arguments, reference)
    if written is not None and written.get("kind") == "boolean" and written.get("value") is True:
        return True
    markers = declared.get("embed_markers")
    if markers is None or (str(marker.site.get("owner")), str(marker.site["name"])) not in (
        body_calls_of(markers["calls"])
    ):
        return False
    if context.workspace is None:
        return False
    ancestors = context.workspace.once(dispatch_of).ancestors
    models = frozenset(_catalog_symbol(name) for name in markers["unless_subtype_of"])
    return not _subtype_of(str(parameter["type"].get("symbol")), models, ancestors)


def _embedded_body(
    every: list[tuple[int, dict[str, Any]]],
    reading: ParameterReading,
    declared: Mapping[str, Any],
    context: "_DeriveContext",
) -> str:
    """The body a framework assembles from its body parameters (FastAPI's
    `_should_embed_body_fields`: several, or one it embeds, `_embeds_one`): an object with one
    field per parameter, in declared order, named by the string its marker writes at
    `request_body.name_arg` (the alias; NULL where written as anything but a string) else by the
    parameter's own name, typed by the descriptor its type roots at (NULL for none), and
    required as `body_field_requirement` reads it."""
    carrier = context.carrier_rules
    fields: list[dict[str, Any]] = []
    for position, parameter in every:
        marker = reading.marked.get(position)
        written = (
            None
            if marker is None or declared.get("name_arg") is None
            else _arg_at(list(marker.site.get("arguments") or []), declared["name_arg"])
        )
        name = (
            str(parameter["name"])
            if written is None
            else (written.get("value") if written.get("kind") == "string" else None)
        )
        described = payload_descriptor(
            parameter["type"],
            carrier.rules,
            carrier.enums,
            context.facts.referenced,
            carrier.rules.wrappers,
        )
        fields.append(
            {
                "name": name,
                "required": body_field_requirement(declared, marker, parameter),
                "type": None if described is None else json.loads(described),
            }
        )
    return json.dumps(
        {"wire_type": "object", "wire_format": None, "nullable": False, "fields": fields},
        sort_keys=True,
        separators=(",", ":"),
    )


def _subtype_of(
    symbol: str, types: frozenset[str], ancestors: Mapping[str, Sequence[tuple[str, str, bool]]]
) -> bool:
    """Whether `symbol` is one of `types` or a subtype of one, by the module's type hierarchy
    (a type whose supertypes were not read is neither)."""
    seen: set[str] = set()
    pending = [symbol]
    while pending:
        current = pending.pop()
        if current in types:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(ancestor for ancestor, _, _ in ancestors.get(current, ()))
    return False


def _declares_a_hop(matches: dict[str, Any]) -> bool:
    """Whether this catalog names a `channel_via` or `url_via` anywhere in `matches`.

    Anywhere, because the keys are not at one depth — `url_via` sits on a root, a step and
    a terminal, `channel_via` on those and on a bean entry — and this is a precondition on
    building an index rather than a reader of the entries themselves, so it must not learn
    any style's shape to answer it. The same walk `yaml_source._hoisted` makes, for the
    same reason.
    """

    def walk(node: Any) -> bool:
        if isinstance(node, dict):
            if "channel_via" in node or "url_via" in node:
                return True
            return any(walk(value) for value in node.values())
        if isinstance(node, list):
            return any(walk(entry) for entry in node)
        return False

    return walk(matches)


def _one_assembled(
    assembled: "Sequence[tuple[str | None, str | None, str]]",
) -> dict[str, Any] | None:
    """The one address the assembled answers agree on, as an argument `url_of` reads — or
    None where there is none or several."""
    whole = {
        literal for _, literal, resolution in assembled if resolution == "resolved" and literal
    }
    # An inexact LITERAL is a whole text too: a different one from the exact text is a second
    # address (the SAME text stays resolved: the exact path proves it).
    inexact_texts = {
        literal
        for _, literal, resolution in assembled
        if resolution == "partial"
        and literal
        and not _holes(literal)
        and not carries_expression(literal)
    }
    if len(whole) == 1 and not inexact_texts - whole:
        return {"kind": "string", "value": whole.pop()}
    # A partly-known address, published as the EXPRESSION kind `url_of` reads: the
    # text is the template with its holes, and `url_of` decides peer and path from
    # it exactly as it does for `single_call`. Only where there is one — several
    # answers are several rows, which this engine's one-argument return cannot carry
    # (`OI-134`'s shape), so it leaves the capture as it was rather than choosing.
    partly = {
        literal
        for _, literal, resolution in assembled
        if resolution in ("partial", _INEXACT_TEMPLATE) and literal
    }
    if not whole and len(partly) == 1:
        text = partly.pop()
        # The SAME template read exactly on another path stays exact: that path proves it.
        read_exactly = any(
            literal == text and resolution == "partial" for _, literal, resolution in assembled
        )
        return _partly_read(text, inexact=not read_exactly)
    return None


# `_assembled_text`'s word for a TEMPLATE the walk read inexactly (rule 9, OI-498). Never
# published: the reader's tuple gives every template `partial`, which cannot say "and this
# one was read on routes not told apart", so this arm tells it apart the way it tells
# `NARROWED` apart, and `_partly_read` writes it onto the argument as the `inexact` flag
# `url_of` reads.
_INEXACT_TEMPLATE = "inexact-template"


def _partly_read(text: str, inexact: bool = False) -> dict[str, Any]:
    """A `partial` text as the argument `url_of` reads: a template with holes is an expression
    (`inexact` where the walk read it so, and no exact path read the same text); a text with
    none is a whole literal read inexactly, which `url_of` reads off the flag."""
    if _holes(text) or carries_expression(text):
        return {"kind": EXPRESSION, "value": text, **({"inexact": True} if inexact else {})}
    return {"kind": "string", "value": text, "inexact": True}


def _inexact_but_whole(url_argument: dict[str, Any] | None) -> bool:
    """Whether `url_argument` is an address read INEXACTLY whose exact reading would be
    `resolved` — `single_call._inexact_but_whole`'s rule, asked of this engine's argument. Only
    such an address may join the client base: one with an unread host or an anonymous hole
    would take a peer from a base the call does not use."""
    if not url_argument or not url_argument.get("inexact"):
        return False
    return url_of({**url_argument, "inexact": False})[2] == str(Resolution.RESOLVED)


def _assembled_text(answer: "Answer | None") -> tuple[str | None, str | None, str]:
    """One walk answer for an assembled ADDRESS, as `(None, text, resolution)` where the text
    is the template VERBATIM.

    **Not `url_of_answer`, and the difference is one of layer rather than of rule.** That
    function answers a finished ROW — peer and path, split, with an unread host already
    written `<host>` — and this arm has to hand `url_of` an ARGUMENT, which it then splits
    once. Passing the finished row back in split it twice: `<host>/owners` carries no hole,
    so the second pass read it as not-an-address and published nothing. Measured, and the
    reason this reader exists rather than reusing that one.

    The classification is `url_of`'s own, with no address knowledge of its own: a whole
    string literal is `resolved`, a template is `partial`, everything else is `unresolved`.
    """
    if answer is None:
        return None, None, str(Resolution.UNRESOLVED)
    # A NARROWED answer is one branch of several (ruling 7) and is never the one address
    # this arm hands on — whole or partly read, so it is told apart from both here.
    if answer.narrowed and (
        answer.kind == EXPRESSION or (answer.kind == LITERAL and answer.literal_kind == STRING)
    ):
        return None, str(answer.value), str(Resolution.NARROWED)
    if answer.kind == LITERAL and answer.literal_kind == STRING:
        # An INEXACT literal (rule 9) is a whole text read on routes not
        # told apart: `partial`, the word `url_of_answer` gives it.
        resolution = Resolution.PARTIAL if answer.inexact else Resolution.RESOLVED
        return None, str(answer.value), str(resolution)
    if answer.kind == EXPRESSION:
        # A template read inexactly is told apart from one read exactly (`_INEXACT_TEMPLATE`).
        return (
            None,
            str(answer.value),
            _INEXACT_TEMPLATE if answer.inexact else str(Resolution.PARTIAL),
        )
    return None, None, str(Resolution.UNRESOLVED)


def _expression_destinations(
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


def _composed_address(
    captures: dict[str, Any], context: _DeriveContext, url_argument: dict[str, Any] | None
) -> list[tuple[str | None, str | None, str]]:
    """One chain's peer/path/resolution from its `base` and `url` captures
    together (2F design §4's base composition), `url_argument` being one of
    the addresses `_url_arguments` reads the `url` capture as (None without one).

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
        if captures.get(_DESTINATION) == _UNREAD_DESTINATION:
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
    context: _DeriveContext,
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


def _stated_part(captures: dict[str, Any], field: str, context: _DeriveContext) -> str | None:
    """The text of a captured `host` or `port`, read as the `url` capture is: the literal at
    the call (a port is an integer literal, CP-56 row 317), the configuration expression the
    field ladder names (`_address_read`), and otherwise the backward walk the assembled `url`
    takes (`_url_arguments`), with no identity entries and within the chain's path, so a host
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
    context: _DeriveContext,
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


def _with_request_options(
    captures: dict[str, Any], context: _DeriveContext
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
        context.workspace, context.values, captures[_OPTIONS], context.client_base, context.path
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
                filled[_SERVES] = True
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
    context: _DeriveContext,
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
    # (`_composed_address`: `base + path`, the two concatenated as written, peer NULL; the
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


def _client_of(captures: dict[str, Any], context: _DeriveContext) -> dict[str, Any] | None:
    """The client the chain's request is issued on (spec 2026-10-26 §3c): the executing
    call's `client_base.client_arg` argument, stamped with where it was read — Ktor's
    `HttpStatement(builder, client)`. None for a catalog not declaring `client_base`, and
    for a chain the walk held no executing call for (`chains._hold_executing_call`: it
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


def _url_arguments(
    captures: dict[str, Any], context: _DeriveContext
) -> list[dict[str, Any] | None]:
    """The `url` capture as the address readers should see it (A2 Task 8, spec §12), one per
    address it may be (a parameter handed several values, below; one everywhere else):
    the captured argument itself, or — where that argument is not a string literal and
    the entry declared `url_via` — the string the linked call it names was handed, as a
    `string` argument, so `url_of` and the `base` composition read it exactly as a
    literal written at the capture.

    `url_via` is `channel_via`'s ladder applied to the `url` capture, verbatim: the JDK
    client's `uri(URI.create("https://…"))` reaches the step as `unresolved`+`source`,
    and the address lives on `URI.create`'s own argument, exactly as a JMS destination
    lives on `session.createQueue("q")`'s. Same order too — the literal argument first,
    the ladder only when the literal did not resolve — and the same `linked_channels`
    call, which follows `source` to a call site whose owner AND method a declared form
    names, and nothing else. A `field`-fed address is already a string expression by the
    time it gets here (`_address_read`), so the ladder never runs for it.

    A ladder that answers nothing — no `source`, a linked call no form names, a linked
    call whose own argument is not a literal (a `concat`) — leaves the captured argument
    as it was, so the row derives with `path` NULL at `unresolved` exactly as a direct
    read of that argument would: the ladder can only add an answer, never take one away.
    `arg` is one position (`_validate_channel_via_entries` refuses `all_strings` here):
    a URL is one string, where a topic list is several."""
    argument = _address_read(captures.get("url"), context)
    forms = captures.get("url_via") or []
    if _string_value(argument) is not None:
        return [argument]
    # **An ASSEMBLED address is not a hop, so it needs no `url_via`** (ruling 1,
    # 2026-10-17). `url_via` declares that the address lives on some OTHER call's
    # argument - `URI.create("...")` - and a catalog has to say so because following a
    # `source` to an undeclared producer is how a row publishes a destination its own
    # form never reached. A concat is neither: the catalog already pointed at THIS
    # position, and the operands are the concat site's own arguments in the same method
    # body. So the walk is asked with NO identity entries, which is what holds it to
    # plain value edges - it can join literals and it cannot conclude that a producer
    # means the destination.
    #
    # Same rule as the ladder below: one resolved answer is taken, anything else leaves
    # the capture as it was. The walk may ADD an answer and never take one away.
    #
    # **AND THE EMPTY LIST IS LOAD-BEARING FOR A SECOND REASON, found 2026-10-17.** An
    # `identified_by` entry says what a value STANDS FOR; a join publishes text as an
    # ADDRESS. Those are different claims, and they part company exactly where it matters:
    # `String.valueOf(x)` is `x.toString()` (read off the JDK's own bytecode), so for a
    # `URI` the identity and the text coincide while for a messaging destination whose
    # identity is `"orders"` the text is some vendor debug string. Joining an
    # identity-derived answer would therefore publish an address that never existed.
    # Consulting NO identity keeps this arm to text the code literally states, which is the
    # only thing a join may render. `OI-142` carries the finding and what it blocks.
    #
    # **A PARAMETER is the same position, one value edge further** (`OI-265`): the catalog
    # pointed at this slot and the method was handed the value, by a caller or by the site
    # that created the lambda that captured it. The same no-identity walk crosses that edge
    # and can only reach what the code states. Before this, `get(path)` in a helper, or on
    # a path local a lambda captured, published `path` NULL beside a handler that resolved
    # the same way. A parameter the walk does not read falls on to the `url_via` ladder.
    if isinstance(argument, dict) and (
        argument.get("kind") in (_CONCAT, _PARAMETER)
        # **A merge a test chose between** (design 2026-12-03 §4c.1), as `single_call` reads
        # one: each candidate is a value of its own path, read where its test holds.
        or (
            argument.get("kind") == _MERGE
            and any(
                candidate.get("guards") is not None
                for candidate in argument.get("candidates") or ()
            )
        )
    ):
        # **Read with the URL reader, which is the whole of `OI-144`.** This arm asked
        # `channel_of_answer` until 2026-10-19, and that reader refuses a template ON
        # PURPOSE: a broker resolves a destination it is GIVEN, and half of one is not a
        # destination. An HTTP address is the other case — `single_call` has published the
        # half it read since `OI-143` — and `url_of_answer` exists for exactly it.
        #
        # Measured, one address written once each way: `single_call` published
        # `<host>/owners` at `partial` while this arm published `path` NULL at `unresolved`.
        # Two engines, two answers about one piece of evidence, which is the disease the
        # shared walk was built to end (spec 2026-09-22 §0a).
        assembled = _walked_with(argument, context, (), reader=_assembled_text, within=context.path)
        # **An inbound row states the test an arm was chosen under** (ruling R18 (b)): where the
        # module's conditions are read, a text read through a test not decided is served under
        # that test (`_url_writes` names it, `_existence` records it), so it is that arm's
        # text exactly, not one of several (ruling R17's `narrowed`, for a row with no
        # condition).
        if (
            assembled is not None
            and context.conditions is not None
            and any(resolution == str(Resolution.NARROWED) for _, _, resolution in assembled)
        ):
            assembled = _stated_texts(captures, context) or assembled
        # **Every caller's value is part of the set** (final review I2, enumerable is exact):
        # a parameter handed `"/a"` by one caller and a value nobody reads by another is two
        # addresses, `"/a"` at `resolved` and one whose path is unread. Taking the literal
        # alone would publish it as the whole answer. A joined text over a name with two
        # writes is the same set (ruled 2026-11-28, OI-499).
        if assembled is not None:
            several = _each_callers_url(assembled, argument)
            if several is not None:
                return several
            address = _one_assembled(assembled)
            # **Several branch literals are several rows, and this engine carries ONE**
            # (`OI-134`). The walk may never take an answer away: before ruling 7 a branch
            # between literals was an unfilled hole, and the template it left — `/x{}` at
            # `partial` — is what this arm published. Read that again rather than nothing.
            if address is None and any(
                resolution == str(Resolution.NARROWED) for _, _, resolution in assembled
            ):
                unbranched = _walked_with(
                    argument,
                    context,
                    (),
                    reader=_assembled_text,
                    branches=False,
                    within=context.path,
                )
                address = None if unbranched is None else _one_assembled(unbranched)
            if address is not None:
                return [address]
        if argument.get("kind") == _CONCAT:
            return [argument]
    if not forms:
        return [argument]
    # **The backward walk, in place of the one-hop follow** (spec §2b, Task 9), reached
    # through the same `_captured_at` provenance the channel half uses. The order above is
    # untouched: a literal at the capture answers first, and a field-fed address is already
    # a string by the time it arrives (`_address_read`), so neither ever reaches here.
    walked = _walked_channels(argument, context, forms, context.path)
    if walked is None:
        return [argument]
    # **A URL is ONE string**, which is why `_validate_channel_via_entries` refuses
    # `all_strings` on `url_via` where `channel_via` allows it. The walk can legitimately
    # find SEVERAL — two callers handing different addresses into one chain is several
    # bindings by design (§1c) — where `linked_channels` could only ever answer one. Those
    # are not an address between them, and choosing one would fabricate the row's identity,
    # so the capture travels on unchanged and the row derives `path` NULL at `unresolved`.
    # That is the ladder's own rule stated in this function's docstring: it may ADD an
    # answer and never take one away.
    resolved = [
        literal for _, literal, resolution in walked if resolution == "resolved" and literal
    ]
    if len(resolved) != 1:
        return [argument]
    return [{"kind": "string", "value": resolved[0]}]


def _chooses_under_tests(sites: "Iterable[Mapping[str, Any]]") -> bool:
    """Whether a call argument of `sites` holds a value a Python test chose
    (D00 §5 `candidates[].guards`): a test its rows are named under (`Path.written_under`)."""

    def chosen(value: object) -> bool:
        if isinstance(value, list):
            return any(chosen(each) for each in value)
        if not isinstance(value, dict):
            return False
        if value.get("kind") == _MERGE and any(
            isinstance(candidate, dict) and candidate.get("guards") is not None
            for candidate in value.get("candidates") or ()
        ):
            return True
        return any(chosen(each) for each in value.values() if isinstance(each, (dict, list)))

    return any(chosen(site.get("arguments")) for site in sites)


def _stated_texts(
    captures: dict[str, Any], context: _DeriveContext
) -> list[tuple[str | None, str | None, str]] | None:
    """The `url` capture's texts as `_assembled_text` gives them, each answer read on a path
    that names the test it was chosen under (`Path.written_under`) taken as that arm's value
    exactly, not `narrowed` (ruling R18 (b): the row states the test as its condition). None
    where the capture names no site."""
    argument = _address_read(captures.get("url"), context)
    at = argument.get(_CAPTURED_AT) if isinstance(argument, dict) else None
    site = (
        None
        if at is None or context.values is None
        else context.values.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.workspace is None:
        return None
    return list(
        dict.fromkeys(
            _assembled_text(
                replace(answers["url"], narrowed=False)
                if answers["url"].narrowed and read.written_under()
                else answers["url"]
            )
            for read, answers in resolve_positions_on_paths(
                context.workspace, {"url": (site, at[2])}, context.values, within=context.path
            )
        )
    )


def _url_writes(
    captures: dict[str, Any], context: _DeriveContext
) -> dict[str, tuple[tuple[tuple[str, str], ...], ...]]:
    """The writes under a test each text of the `url` capture was read through, one entry per
    path that read it (`Path.written_under`), keyed by the text `_assembled_text` gives:
    `_walked_verbs`' record, for an address that is one of several."""
    argument = _address_read(captures.get("url"), context)
    at = argument.get(_CAPTURED_AT) if isinstance(argument, dict) else None
    site = (
        None
        if at is None or context.values is None
        else context.values.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.workspace is None:
        return {}
    under: dict[str, list[tuple[tuple[str, str], ...]]] = {}
    for read, answers in resolve_positions_on_paths(
        context.workspace, {"url": (site, at[2])}, context.values, within=context.path
    ):
        text = _assembled_text(answers["url"])[1]
        if text is not None:
            under.setdefault(text, []).append(read.written_under())
    return {text: tuple(dict.fromkeys(writes)) for text, writes in under.items()}


def _each_callers_url(
    assembled: "Sequence[tuple[str | None, str | None, str]]", argument: dict[str, Any]
) -> list[dict[str, Any] | None] | None:
    """A url parameter's addresses, one per value its callers hand it: each literal as a
    string, each template as the expression `url_of` reads, and the parameter itself, which
    `url_of` reads as unread, where some caller's value is not read. None where the callers
    agree on one address (`_one_assembled` answers then) or a value is one branch of several
    (`NARROWED`, which the caller below reads again unbranched)."""
    if any(resolution == str(Resolution.NARROWED) for _, _, resolution in assembled):
        return None
    found: list[dict[str, Any] | None] = []
    for _, literal, resolution in assembled:
        if resolution == str(Resolution.RESOLVED) and literal:
            found.append({"kind": "string", "value": literal})
        elif resolution in (str(Resolution.PARTIAL), _INEXACT_TEMPLATE) and literal:
            found.append(_partly_read(literal, inexact=resolution == _INEXACT_TEMPLATE))
        else:
            found.append(argument)
    distinct = list(
        {json.dumps(each, sort_keys=True, default=str): each for each in found}.values()
    )
    return distinct if len(distinct) > 1 else None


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


def _composed_field(
    halves: tuple[str, ...], join: str, captures: dict[str, Any], context: _DeriveContext
) -> Any:
    """Spec 2026-09-21 §4's `compose:` — the field's value as ONE string
    argument joined from its halves in declared order, each half read through
    the field ladder exactly as an address capture is (a half held in a
    `@Value` field is its `${…}` expression, and the composition carries it
    whole). A half never captured, or captured and unreadable, leaves the
    whole field unresolved (§0b A3: the framework fills an unset half from
    defaults the walk does not read, so half an address is no address) —
    `_composed_address`'s own rule for `base`+`url`, restated for a
    destination.

    An EMPTY first half is the composite's own degenerate spelling and the
    field is then the tail alone — `single_call._paired_destination`'s rule,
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


def _handler_symbol(argument: Any, method_symbols: dict[str, str]) -> str | None:
    """The full method symbol a captured `handler` names (spec 2026-09-21
    §3c), or None. Only a `lambda` argument is read here — a bound method
    reference names the real method, an inline block the synthetic body the
    compiler emitted for it (D00 §5a), and a class-compiled lambda already
    arrives as one through `effective_call_sites` — and only where its bare
    name joins to a symbol fact: a handler nothing else in the graph could
    follow is no handler. `combinator._handler_of`, restated for a capture
    rather than a position. Everything else reads None and moves nothing (the
    `_derive` docstring)."""
    if not isinstance(argument, dict) or argument.get("kind") != "lambda":
        return None
    symbol = argument.get("symbol")
    return method_symbols.get(str(symbol)) if symbol is not None else None


def _response_descriptor(
    argument: dict[str, Any] | None,
    response_is: str | None,
    facts: CallFacts,
    carrier_rules: CarrierRules,
) -> str | None:
    """`response_is: array` (a `bodyToFlux`-shaped step) wraps the argument's
    own descriptor in a collection envelope — the same `{wire_type: array,
    item: …}` grammar `_described` builds for a declared `List<T>` field —
    rather than describing `argument_descriptor`'s own (scalar) answer for
    the element type alone."""
    descriptor_json = argument_descriptor(argument, facts, carrier_rules)
    if descriptor_json is None or response_is != "array":
        return descriptor_json
    wrapped = {
        "wire_type": "array",
        "wire_format": "",
        "nullable": True,
        "item": json.loads(descriptor_json),
    }
    return json.dumps(wrapped, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class _Response:
    """What a row's response capture read: its descriptor (None for no response), whether the
    capture was read at all (`read`: checkpoint ruling I1, False drops the row to `unresolved`),
    and whether it named one type (`whole`: N9, False leaves the row no surer than `partial`)."""

    shape: str | None
    read: bool
    whole: bool = True


# A response type the framework refuses to build a response from (N9): the route is refused.
_REFUSED_RESPONSE = _Response(None, False)


@dataclass(frozen=True)
class _ResponseFallback:
    """`matches.response_fallback` (N9): the response of a route whose response capture writes
    nothing is read from the handler's return (`from: handler_return`). `none_types` are the
    types that are no response model, each with its subtypes; `ancestors` the module's type
    hierarchy they are looked up in, and `returns` each method's declared return type."""

    none_types: frozenset[str]
    ancestors: Mapping[str, Sequence[tuple[str, str, bool]]]
    returns: Mapping[str, Any]


# A construction's name at a call site (D00 §5).
_INIT = "<init>"
# `response_fallback.from`'s one word: the handler's own return.
_HANDLER_RETURN = "handler_return"


def _response_fallback_of(
    matches: Mapping[str, Any], catalog: Catalog, workspace: Workspace
) -> _ResponseFallback | None:
    """`matches.response_fallback`, checked (D02 §2's `fluent` style): `from: handler_return`
    and a non-empty `none_types` list of types, and nothing else. None where it is not
    declared. Anything else is a broken file, never read as absent."""
    declared = matches.get("response_fallback")
    if declared is None:
        return None
    none_types = declared.get("none_types") if isinstance(declared, dict) else None
    if (
        not isinstance(declared, dict)
        or set(declared) != {"from", "none_types"}
        or declared["from"] != _HANDLER_RETURN
        or not isinstance(none_types, list)
        or not none_types
        or not all(isinstance(each, str) and each for each in none_types)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `response_fallback` is `{{from: "
            f"{_HANDLER_RETURN}, none_types: [<type>, ...]}}`, got {declared!r} (D02 §2's "
            f"`fluent` style)"
        )
    return _ResponseFallback(
        none_types=frozenset(_catalog_symbol(each) for each in none_types),
        ancestors=workspace.once(dispatch_of).ancestors,
        returns=workspace.once(_declared_returns),
    )


def _declared_returns(workspace: Workspace) -> dict[str, Any]:
    """Each declared method's written return type (D00 §5a), by full symbol; None where the
    method writes none. The `Workspace.once` builder `_handler_response` reads."""
    return {
        str(row["symbol"]): cast(dict[str, Any], row["signature"] or {}).get("returns")
        for row in workspace.query("method_declarations")
    }


def _handler_response(
    answering: _Judged | None, fallback: _ResponseFallback, context: "_DeriveContext"
) -> _Response:
    """The response of a route whose response capture writes nothing (N9), from the handler:
    - its written return type: none for a `none_types` type or a subtype of one, refused for a
      union naming one beside other types, unread for a union or the unknown type (several
      types, or any), and otherwise the descriptor the type roots at (none for a type that
      reaches no wire: `None`, a generator's iterator);
    - with none written, the one type every value it returns is (`return_flow`'s values):
      unread where they are several types or one is not read.
    A handler that is not read reads no response."""
    handler = None if answering is None else answering.symbol
    if handler is None:
        return _Response(None, True, whole=False)
    written = fallback.returns.get(handler)
    if isinstance(written, dict):
        symbol = str(written.get("symbol"))
        if symbol == UNION_TYPE:
            members = [str(member.get("symbol")) for member in written.get("arguments") or ()]
            if any(_is_none_type(member, fallback) for member in members):
                return _REFUSED_RESPONSE
            return _Response(None, True, whole=False)
        if symbol == ANY_TYPE:
            return _Response(None, True, whole=False)
        if _is_none_type(symbol, fallback):
            return _Response(None, True)
        rules = context.carrier_rules
        return _Response(
            payload_descriptor(
                written, rules.rules, rules.enums, context.facts.referenced, rules.rules.wrappers
            ),
            True,
        )
    returned = () if context.values is None else context.values.returned_values.get(handler, ())
    typed = [_constructed(handler, entry, context.values) for _, entry in returned]
    # A returned value of a `none_types` class (a `RedirectResponse`) is no response model, as
    # the annotation of one is: every value one gives no response; some one and some another
    # name no one type.
    none = [
        entry.get("kind") == "instance" and _is_none_type(str(entry.get("symbol")), fallback)
        for entry in typed
    ]
    if none and all(none):
        return _Response(None, True)
    if any(none):
        return _Response(None, True, whole=False)
    shapes = {argument_descriptor(entry, context.facts, context.carrier_rules) for entry in typed}
    if len(shapes) != 1 or None in shapes:
        return _Response(None, True, whole=False)
    return _Response(shapes.pop(), True)


def _constructed(
    method: str, entry: Mapping[str, Any], index: "ValueIndex | None"
) -> dict[str, Any]:
    """A value `method` returns, as an `instance` of its class where a construction in the
    method made it (`<init>`, D00 §5), which is the value's type; the value as written
    otherwise."""
    source = entry.get("source")
    if index is None or entry.get("kind") != "unresolved" or source is None:
        return dict(entry)
    made = index.producers.get((method, int(str(source))))
    site = index.sites.get((method, min(made))) if made else None
    if site is None or site["name"] != _INIT or site.get("owner") is None:
        return dict(entry)
    return {**entry, "kind": "instance", "symbol": str(site["owner"])}


def _is_none_type(symbol: str, fallback: _ResponseFallback) -> bool:
    """Whether `symbol` is one of the `none_types` or a subtype of one, by the module's type
    hierarchy (a type whose supertypes were not read is neither)."""
    return _subtype_of(symbol, fallback.none_types, fallback.ancestors)


def _class_named(argument: Any, context: "_DeriveContext") -> Any:
    """A captured argument that is a module name (`field`) holding a class, as that class
    (`class`): the value walk reads the name on the chain's own path, and only where every
    path answers the same type is it that type. A value a call made, where it is a type form
    (`ListResource[Order]`, `list[Order]`), is the type it names, with its arguments (R24,
    `type_form_reference`). Every other argument is returned as it is."""
    if (
        isinstance(argument, dict)
        and argument.get("kind") == "unresolved"
        and argument.get("source") is not None
        and context.values is not None
    ):
        at = argument.get(_CAPTURED_AT)
        site = context.values.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        if site is None or at is None:
            return argument
        dispatch = context.workspace.once(dispatch_of) if context.workspace is not None else None
        known = context.carrier_rules.rules.known_types

        def is_class(symbol: str) -> bool:
            return (dispatch is not None and symbol in dispatch.scanned) or symbol in known

        reference = type_form_reference(
            context.values, site, int(at[2]), is_class, within=context.path
        )
        return (
            argument
            if reference is None
            else {**argument, "kind": TYPE_FORM, "reference": reference}
        )
    if (
        not isinstance(argument, dict)
        or argument.get("kind") != "field"
        or context.workspace is None
        or context.values is None
    ):
        return argument
    at = argument.get(_CAPTURED_AT)
    site = context.values.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return argument
    named = {
        answers["type"].value
        if answers["type"].kind == LITERAL and answers["type"].literal_kind == SYMBOL
        else None
        for answers in resolve_positions(
            context.workspace, {"type": (site, int(at[2]))}, context.values, within=context.path
        )
    }
    if len(named) != 1:
        return argument
    (symbol,) = named
    if symbol is None or not names_a_type(str(symbol)):
        return argument
    return {**argument, "kind": "class", "symbol": str(symbol)}


def _walked_handler(argument: Any, context: "_DeriveContext") -> "_Judged | None":
    """The function a handler argument that is not itself a function names (design
    2026-11-06-reading-decorators §3d): followed back as a call of it would be, through each
    decorator a value model states hands the function back and into module code, to each
    function a path reaches — one answering handler, or one alternative each. Where no path
    reaches a function because a library call no value model states made the value, the
    handler is not read here (`external`, the call named). The same where the argument is
    made through calls (`_decorator_stack`, a name a decorated `def` binds entered once) of
    which one no value model states, down to a function the module defines, whether that call
    is a decorator on the def or a wrapper the registration writes (ruling R13): `_blocked`,
    `external` or `not_readable`. None otherwise, and for an argument the walk cannot be asked
    about, which reads as it always has."""
    if not isinstance(argument, dict) or argument.get("kind") == "lambda" or context.values is None:
        return None
    at = argument.get(_CAPTURED_AT)
    site = context.values.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return None
    slot = int(at[2])
    unread: list[str] = []
    through: list[str] = []
    handlers = _entry_handlers(
        context.values, site, slot, context.method_symbols, context.path, unread, through
    )
    if not handlers and through:
        # A module wrapper hands the request on, and what it hands it to is not read: never the
        # wrapper (design 2026-11-23 §9a).
        return _Judged(
            None,
            UNREADABLE,
            (
                (
                    unread[0],
                    (
                        f"the handler is what the module wrapper {through[0]} hands the "
                        "request on to, which is not read"
                    ),
                ),
            ),
        )
    if handlers and unread:
        # One path names a function and another was not read: the handler is one of those
        # read, or one that was not. No function is named as the one that answers.
        return _Judged(
            None,
            UNREADABLE,
            (
                (
                    unread[0],
                    "the handler is read on one path ("
                    + ", ".join(handlers)
                    + ") and not on another",
                ),
            ),
        )
    handlers = handlers or (_bound_methods(argument, context))
    if handlers:
        alternatives = tuple(_Judged(symbol, ANSWERS) for symbol in handlers)
        return _Judged(handlers[0], ANSWERS, (), alternatives if len(handlers) > 1 else ())
    stack = _decorator_stack(context.values, str(at[0]), argument, context.method_symbols)
    # Only a value a library call made OF a function the module defines (a decorator applied to
    # it, a wrapper handed it): any other object a library builds is no function at all, and
    # its handler reads as it always has.
    if argument.get("kind") == "unresolved" and argument.get("source") is None:
        # A value the facts state nothing about (an attribute of a local object, `s.h`):
        # which function it is, is not read here.
        return _Judged(
            None,
            UNREADABLE,
            ((NOT_READABLE, "the handler is a value whose source the scanned facts do not state"),),
        )
    if argument.get("kind") == "field" and not _written(argument, context.values):
        return _Judged(
            None,
            UNREADABLE,
            (
                (
                    NOT_READABLE,
                    (
                        f"the handler is {argument.get('symbol')}, which nothing writes and no "
                        "class of its namespace defines as a method"
                    ),
                ),
            ),
        )
    made = undecorated_maker(context.values, site, slot)
    if made is None:
        return _blocked(stack, context)
    made_with, maker = made
    if maker.get("owner") is None or not any(
        argument.get("kind") == "lambda" for argument in made_with["arguments"] or ()
    ):
        return _blocked(stack, context)
    ended = {
        producer.reason
        for producer, _ in producer_paths(context.values, site, slot, frozenset(), functions=True)
    }
    if ended != {EXTERNAL}:
        return None
    return _Judged(
        None,
        UNREADABLE,
        (
            (
                EXTERNAL,
                (
                    f"the function is what the library call {maker['owner']}{maker['name']} "
                    "returns, which no value model states"
                ),
            ),
        ),
    )


@dataclass(frozen=True)
class _Stack:
    """The calls a handler argument was made through, outermost first (`_decorator_stack`),
    each with the method it is in; the first of them no value model states, None where every
    one is stated; and whether the walk ended at a function the module defines."""

    calls: tuple[tuple[str, Mapping[str, Any]], ...] = ()
    blocked: tuple[str, Mapping[str, Any]] | None = None
    reaches_function: bool = False


def _names_function(name: str, symbol: str) -> bool:
    """Whether the method `symbol` is the function a module name `name` (`pkg/m#f.`) names:
    the same owner and name, any signature."""
    return symbol.startswith(name.removesuffix(".") + "(")


def _decorator_stack(
    index: "ValueIndex", method: str, held: Mapping[str, Any], functions: Iterable[str]
) -> _Stack:
    """The calls between a handler argument and the function it names, read as decorators
    are applied: each call's first positional argument is what it wraps, stated or not. A name
    read on the way is entered once, where one written value binds it (a decorated `def`'s name
    holds what its decorators made), down to the def itself, which is the function only where
    it has the name's own owner and name. A name no value binds is the function `functions`
    (the module's methods) names, if any."""
    calls: list[tuple[str, Mapping[str, Any]]] = []
    blocked: tuple[str, Mapping[str, Any]] | None = None
    bound: str | None = None
    while True:
        kind = held.get("kind")
        symbol = held.get("symbol")
        if kind == "lambda":
            reaches = symbol is not None and (bound is None or _names_function(bound, str(symbol)))
            return _Stack(tuple(calls), blocked, reaches)
        if kind == "field" and bound is None and symbol is not None:
            writes = index.produced.get(str(symbol), ())
            if len(writes) != 1:
                reaches = not writes and any(_names_function(str(symbol), f) for f in functions)
                return _Stack(tuple(calls), blocked, reaches)
            bound = str(symbol)
            method, held = writes[0]
            continue
        source = held.get("source")
        made = index.producers.get((method, int(str(source)))) if source is not None else None
        row = index.sites.get((method, min(made))) if made else None
        if row is None:
            return _Stack(tuple(calls), blocked)
        position = _handed_back(index, method, row)
        if blocked is None and position is None:
            blocked = (method, row)
        calls.append((method, row))
        arguments = row["arguments"] or []
        slot = argument_slot(arguments, 0 if position is None else position)
        if slot is None or slot == UNPACKED_SLOT:
            return _Stack(tuple(calls), blocked)
        held = arguments[slot]


def _handed_back(index: "ValueIndex", method: str, row: Mapping[str, Any]) -> int | None:
    """The position of the argument a value model states `row` hands on (`returns_argument`),
    in the spelling the call is written in: a `__call__` whose receiver a `result_returns`
    call made, or a call stated `returns` or `result_calls` itself. None for any other call,
    a stated one written in the other spelling among them (`lru_cache(maxsize=8)`, stated for
    `lru_cache(f)`, makes a decorator nothing states). An entry of two uses is read by the
    spelling the call is written in (`ValueIndex.stated_of`)."""
    if row["name"] == "__call__":
        maker = _maker(index, method, row)
        stated = None if maker is None else index.stated_of(maker)
        return stated[1] if stated is not None and stated[0] == "result_returns" else None
    stated = index.stated_of(row)
    return stated[1] if stated is not None and stated[0] in ("returns", "result_calls") else None


def _maker(index: "ValueIndex", method: str, row: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The call in `method` that made what `row` is called on; None where none did."""
    receiver = row.get("receiver")
    made = index.producers.get((method, int(str(receiver)))) if receiver is not None else None
    return index.sites.get((method, min(made))) if made else None


def _blocked(stack: _Stack, context: "_DeriveContext") -> "_Judged | None":
    """The handler of a function the module defines, reached through a call no value model
    states (`_Stack.blocked`): which function runs is not read here, `external` where the
    call's body is not in the scanned code and `not_readable` where it is. None where nothing
    blocked the walk, or it reached no function the module defines (a spec object, a value of
    its own): that argument reads as it always has."""
    index = context.values
    if stack.blocked is None or not stack.reaches_function or index is None:
        return None
    method, row = stack.blocked
    call = row if row["name"] != "__call__" else (_maker(index, method, row) or row)
    outside = (method, int(str(row["ordinal"]))) not in index.reached
    return _Judged(
        None,
        UNREADABLE,
        (
            (
                EXTERNAL if outside else NOT_READABLE,
                (
                    f"the function is what the call {call.get('owner') or ''}{call['name']} "
                    "returns, which no value model states"
                ),
            ),
        ),
    )


@dataclass(frozen=True)
class _ClassDispatch:
    """`matches.dispatch` (`{name, method}`, a method of the class and the verb it serves) and
    `matches.bypassed_by` (`{name}`), read for a handler that is a class below `supertype`."""

    # `(name, method, item, path)`: no name is a route no method of the class answers (its row
    # names no handler); no method is a route that serves as the catalog's verbless row does;
    # `path` is a fixed part after the item part (approved 2026-11-30).
    verbs: tuple[tuple[str | None, str | None, bool, str | None], ...]
    bypassed: tuple[str, ...]
    # `item_segment`: the path part of one item, put after the registered path for a
    # `dispatch` entry or a `member_routes` row that serves an item (`item: true`); and
    # `path_suffix`, the text the framework puts after every path it builds. None where the
    # catalog declares neither: the registered path is the route's.
    item_segment: str | None = None
    path_suffix: str | None = None
    # `member_routes` (`{fqn, method_from, path_from, item_from}`): a decorator on a method of
    # the class that makes the method a route of its own below the registered path.
    members: tuple[Mapping[str, Any], ...] = ()
    # `changed_by` (`{name}`): a method that builds the routes of the class. Where a class of
    # the module defines one, the table is changed in a way not read: no row is surer than
    # `partial` (approved 2026-12-01).
    changed: tuple[str, ...] = ()


def _class_dispatch(
    matches: dict[str, Any], catalog: Catalog, roots: Sequence[dict[str, Any]]
) -> _ClassDispatch | None:
    """The dispatch table a root's class handler is read by: required where a root's handler
    is given through a call, and refused where none is (it would be read by nothing). Python
    has no overloads, so an entry names its method by name alone (no `parameters`)."""
    through = any(HANDLER_THROUGH in root["captures"] for root in roots)
    if not through:
        if "dispatch" in matches or "bypassed_by" in matches:
            raise CatalogError(
                f"loading catalog {catalog.source}: `dispatch` and `bypassed_by` are read for a "
                f"catalog that declares `supertype` (D02 §2's `fluent` style)"
            )
        return None
    verbs = matches.get("dispatch")
    bypassed = matches.get("bypassed_by")
    if not (
        isinstance(verbs, list)
        and verbs
        and all(
            isinstance(entry, dict)
            and entry
            and set(entry) <= {"name", "method", "item", "path"}
            and all(
                isinstance(entry[key], str) and entry[key]
                for key in ("name", "method", "path")
                if key in entry
            )
            and isinstance(entry.get("item", False), bool)
            for entry in verbs
        )
        and isinstance(bypassed, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"name"}
            and isinstance(entry["name"], str)
            and entry["name"]
            for entry in bypassed
        )
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: a catalog that declares `supertype` "
            f"needs `dispatch`, a non-empty list of `{{name?, method?, item?, path?}}`, and `bypassed_by`, a "
            f"list of `{{name}}` (D02 §2's `fluent` style)"
        )
    item_segment, path_suffix = matches.get("item_segment"), matches.get("path_suffix")
    members = matches.get("member_routes", [])
    changed = matches.get("changed_by", [])
    if not (
        isinstance(changed, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"name"}
            and isinstance(entry["name"], str)
            and entry["name"]
            for entry in changed
        )
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `changed_by` is a list of `{{name}}` "
            f"(D02 §2's `fluent` style)"
        )
    if not (
        all(part is None or isinstance(part, str) for part in (item_segment, path_suffix))
        and (item_segment or not any(entry.get("item") for entry in verbs))
        and (item_segment or path_suffix or not any("path" in entry for entry in verbs))
        and isinstance(members, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"fqn", "method_from", "path_from", "item_from"}
            and isinstance(entry["fqn"], str)
            and "." in entry["fqn"]
            and isinstance(entry["method_from"], dict)
            and _valid_verb_list(entry["method_from"])
            and all(
                isinstance(entry[key], dict) and argument_reference(entry[key], spelled=True)
                for key in ("path_from", "item_from")
            )
            for entry in members
        )
        and (item_segment or not members)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `item_segment` and `path_suffix` are texts, an "
            f"`item: true` entry needs `item_segment`, a `path` entry one of the two, and `member_routes` is a list of "
            f"`{{fqn, method_from: {{keyword, absent, case}}, path_from: {{keyword}}, "
            f"item_from: {{keyword}}}}` (D02 §2's `fluent` style)"
        )
    return _ClassDispatch(
        tuple(
            (entry.get("name"), entry.get("method"), bool(entry.get("item")), entry.get("path"))
            for entry in verbs
        ),
        tuple(entry["name"] for entry in bypassed),
        item_segment,
        path_suffix,
        tuple(
            {
                **entry,
                "owners": catalog_symbols(entry["fqn"].rpartition(".")[0], str(catalog.source)),
                "method": entry["fqn"].rpartition(".")[2],
            }
            for entry in members
        ),
        tuple(entry["name"] for entry in changed),
    )


def _with_tail(path: str, parts: tuple[str | None, ...], suffix: str) -> str:
    """A registered path with the parts a class row adds below it (`item_segment`, a member
    route's own part), joined by `/`, and the `path_suffix` after it. An empty path is left
    out of the join, and an empty join takes no suffix, as the framework builds it (probe:
    `register('', V)` serves `` and `<pk>/`)."""
    joined = "/".join(part for part in (path, *parts) if part)
    return joined + suffix if joined else joined


def _class_view(
    captures: dict[str, Any], context: "_DeriveContext"
) -> list[tuple[dict[str, Any], "_Judged | None", bool]] | _Judged | None:
    """A handler that is a class below the catalog's `supertype` (`HANDLER_THROUGH`): where the
    value walk reads the handler argument as such a class, the captures of each row the class
    serves (`_class_rows`), each no surer than `partial` where another path of the value names
    no such class. None where no path does: the handler reads as it always has."""
    rule = captures[HANDLER_THROUGH]
    argument = captures.get("handler")
    # A handler argument that is not written, where the catalog states the class the framework
    # then uses (the capture's `absent`): the call is the one the `url` was captured at.
    unwritten = argument is None and rule.absent is not None
    placed = captures.get("url") if unwritten else argument
    if not isinstance(placed, dict):
        return None
    at = placed.get(_CAPTURED_AT)
    index = context.values
    if at is None or index is None or context.workspace is None or context.class_dispatch is None:
        return None
    site = index.sites.get((str(at[0]), int(str(at[1]))))
    if site is None:
        return None
    dispatch = context.workspace.once(dispatch_of)
    members = context.workspace.once(_class_members)[0]
    # The handler value, read as a call of it is (Django calls the view): a class below the
    # catalog's `supertype` (`X.as_view()` is `X`, a value model's `returns_receiver`) answers
    # by its methods.
    owners: list[str] = []
    # The stated calls each class's paths passed (`Path.passed`: a helper's
    # `as_view(http_method_names=...)` changes the table as one in the registration does).
    passed: dict[str, list[tuple[str, int]]] = {}
    other = False
    paths = (
        [] if unwritten else producer_paths(index, site, int(at[2]), frozenset(), functions=True)
    )
    for producer, path in paths:
        if context.path is not None and path.joined(context.path) is None:
            continue
        held = producer.ended_at
        if held is not None and _view_class(held, rule.owners, dispatch, members):
            owners.append(str(held.value))
            # A class read `inexact` (a type not read may define `as_view`, OI-541) leaves
            # every row unsure, as a path that names no class does.
            other = other or held.inexact
            passed.setdefault(str(held.value), []).extend(path.passed())
        else:
            other = True
    if unwritten:
        assert rule.absent is not None
        return _owner_rows([rule.absent], {}, (), captures, rule, context, site, None, False)
    assert isinstance(argument, dict)
    stack = _decorator_stack(index, str(at[0]), argument, context.method_symbols)
    if not owners and stack.blocked is None and rule.absent is not None:
        # A handler that is written and is read as no class below the `supertype` (a class
        # whose library ancestors were not read): the rows of the stated class, none surer
        # than `partial`, since the methods the class itself defines are not known.
        return _owner_rows([rule.absent], {}, (), captures, rule, context, site, None, True)
    if not owners:
        # A call no value model states, applied to such a class (`own_wrapper(X.as_view())`):
        # which function runs is not read here, as for a function it is applied to.
        if stack.blocked is None:
            return None
        _, row = stack.blocked
        slot = argument_slot(row["arguments"] or [], 0)
        if (
            slot is None
            or slot == UNPACKED_SLOT
            or not any(
                _view_class(producer.ended_at, rule.owners, dispatch, members)
                for producer, _ in producer_paths(index, row, slot, frozenset(), functions=True)
            )
        ):
            return None
        return _blocked(replace(stack, reaches_function=True), context)
    narrowed, unsure = (
        _narrowed_verbs(argument, captures[NARROWED_BY], context, paths)
        if NARROWED_BY in captures
        else (None, False)
    )
    # The arguments of the calls the handler was made through (`as_view(http_method_names=...)`
    # changes the table: `_class_rows`).
    written = tuple(argument for _, row in stack.calls for argument in row["arguments"] or ())
    return _owner_rows(
        owners, passed, written, captures, rule, context, site, narrowed, other or unsure
    )


def _owner_rows(
    owners: Sequence[str],
    passed: Mapping[str, Sequence[tuple[str, int]]],
    written: tuple[Any, ...],
    captures: dict[str, Any],
    rule: HandlerClass,
    context: "_DeriveContext",
    site: Mapping[str, Any],
    narrowed: tuple[str | None, ...] | None,
    unsure: bool,
) -> list[tuple[dict[str, Any], "_Judged | None", bool]]:
    """`_class_view`'s rows for the classes `owners` the handler of the registration `site`
    was read as, `written` the arguments of the calls it was made through and `passed` those
    of the calls each class's paths passed; every row no surer than `partial` where `unsure`."""
    assert context.values is not None
    rows: list[tuple[dict[str, Any], _Judged | None, bool]] = []
    changed = _changed_router(site, context) or _configured_router(site, context)
    for owner in dict.fromkeys(owners):
        made = {
            "arguments": written
            + tuple(
                argument
                for call in dict.fromkeys(passed.get(owner, ()))
                if (named := context.values.sites.get(call)) is not None
                for argument in named["arguments"] or ()
            )
        }
        for filled, handled, inexact in _class_rows(
            owner, made, captures, rule.owners, context, narrowed, owner == rule.absent
        ):
            # A path of the handler value that names no class, or that allows other methods,
            # leaves every row unsure. So does a registration made on an object of a class the
            # module writes (`_changed_router`).
            rows.append((filled, handled, inexact or unsure or changed))
    return rows


def _class_paths(
    captures: dict[str, Any], context: "_DeriveContext"
) -> list[tuple[dict[str, Any], bool]]:
    """The captures of a root whose `url` argument is a class (`CLASS_PATH`), once per class
    the value walk reads there, the `url` the text the class stands for
    (`class_paths.class_path`); and whether that reading is exact: not where the label was not
    read (the path holds the hole) or another path of the value names no class. One reading
    with the `url` not read where no path names a class."""
    templates, case = captures[CLASS_PATH]
    base = {key: value for key, value in captures.items() if key != CLASS_PATH}
    argument = captures.get("url")
    at = argument.get(_CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    site = None if at is None or index is None else index.sites.get((str(at[0]), int(str(at[1]))))
    if site is None or index is None or context.workspace is None:
        return [({**base, "url": _UNRESOLVED_ARGUMENT}, True)]
    assert isinstance(argument, dict) and at is not None
    dispatch = context.workspace.once(dispatch_of)
    rules = class_label_rules(context.catalog.matches, context.catalog.source)
    owners = [owner for rule in rules for owner in rule.get("owners", ())]
    below = {
        owner: [type_ for type_ in dispatch.ancestors if _below(type_, [owner], dispatch)]
        for owner in owners
    }
    types: dict[str, bool] = {}
    other, unwritten = False, True
    for producer, path in producer_paths(index, site, int(at[2]), frozenset(), functions=True):
        if context.path is not None and path.joined(context.path) is None:
            continue
        held = producer.ended_at
        if (
            held is not None
            # An object stands for its class, as for a handler (`_view_class`).
            and (held.class_object or not held.declared)
            and held.kind == LITERAL
            and held.literal_kind == SYMBOL
            and names_a_type(str(held.value))
        ):
            types[str(held.value)] = types.get(str(held.value), False) or held.inexact
        else:
            other = True
            unwritten = unwritten and held is None and producer.reason == NO_WRITER
    # A name of a module that was not read (`from lib.models import User`: no write of it is
    # in the facts) is the class of that name in that module.
    named = field_type(str(argument.get("symbol"))) if argument.get("kind") == "field" else None
    if not types and unwritten and named is not None:
        types[named] = False
        other = False
    if not types:
        return [({**base, "url": _UNRESOLVED_ARGUMENT}, True)]
    read = []
    for template, type_, inexact in (
        (template, type_, inexact) for template in templates for type_, inexact in types.items()
    ):
        field = class_field(template)
        text, labelled = class_path(type_, template, case, rules, index.constants, below)
        labelled = labelled or "{label}" not in template
        if field is not None:
            # The path is a field of the class (`url = "/api/"`): one reading per value the
            # walk reads for it.
            for value, exact in _class_field_values(type_, field, site, context):
                read.append(
                    (
                        {
                            **base,
                            "url": _UNRESOLVED_ARGUMENT
                            if value is None
                            else {
                                "kind": "string",
                                "value": text.replace(f"{{field:{field}}}", value),
                                _CAPTURED_AT: at,
                            },
                        },
                        exact and labelled and not other and not inexact,
                    )
                )
            continue
        read.append(
            (
                # The place stays on the reading: a handler that is not written is read at
                # the call the `url` was captured at (`_class_view`).
                {**base, "url": {"kind": "string", "value": text, _CAPTURED_AT: at}},
                labelled and not other and not inexact,
            )
        )
    return read


def _class_field_values(
    type_: str, field: str, site: Mapping[str, Any], context: "_DeriveContext"
) -> list[tuple[str | None, bool]]:
    """The values of the field `field` of the class `type_`, each a text or None where it is
    not read, and whether it is exact. The first class in the lookup order that writes the
    field answers, by the writes of its own class body alone: a subclass's or a parent's write
    is another class's value. Each written value is resolved where it was written (a name
    that holds a text, `url = URL_API`, is followed). A write in a method (`self.url = ...` in
    `__init__`, a value per object) is not read here: one value not read. No value where every class was read and none writes the field, or the value is
    absent (`extra_urls = []`); one not read where a class not read may write it; every value
    no surer than `partial` where the order meets a type not read first."""
    assert context.workspace is not None and context.values is not None
    index = context.values
    order, unread = context.workspace.once(dispatch_of).order_through_headers(type_)
    for owner in order:
        symbol = f"{owner}{field}."
        # A value in the fact, or a call's result resolved in the frame that wrote it.
        written = (*index.constants.get(symbol, ()), *index.produced.get(symbol, ()))
        if not written and symbol not in index.writers:
            continue
        body = f"{owner}{CLASS_BODY}"
        if symbol in index.writers or any(
            writer is None or body not in str(writer) for writer, _ in written
        ):
            return [(None, False)]
        found: dict[str | None, bool] = {}
        for writer, entry in written:
            read = {"caller": str(writer), "ordinal": -1, "arguments": [dict(entry)]}
            for _, answers in resolve_positions_on_paths(
                context.workspace, {"value": (read, 0)}, index
            ):
                answer = answers["value"]
                if answer.kind == ABSENT or answer.null:
                    # No value (`extra_urls = []`, `url = None`): no path from this field.
                    continue
                # A text is exact; a text with a hole (an f-string) is kept with its hole.
                text = (
                    str(answer.value)
                    if answer.kind == EXPRESSION
                    or (answer.kind == LITERAL and answer.literal_kind == STRING)
                    else None
                )
                exact = (
                    answer.kind == LITERAL
                    and text is not None
                    and not answer.inexact
                    and unread is None
                )
                found[text] = found.get(text, True) and exact
        return list(found.items())
    # Every class read and none writes the field: the view has no path from it. A class not
    # read may write it.
    return [] if unread is None else [(None, False)]


def _changed_router(site: Mapping[str, Any], context: "_DeriveContext") -> bool:
    """Whether the registration `site` is made on an object of a class the module writes that
    defines a method of its own, there or in a class of the module it extends (`class
    R(DefaultRouter)` that overrides `get_lookup_regex`, or changes `self.routes` in its
    `__init__`): the class may change which routes a registration gives, in a way a catalog
    cannot state, so no row of it is surer than `partial` (ruled 2026-11-29; the role of
    `bypassed_by` for the object the routes are registered on)."""
    assert context.workspace is not None
    # The catalog's `router_object` whose name the module writes (`sites.site = OwnSite()`)
    # holds an object the module made: its registrations are no surer, by whichever call.
    # shortcut: any write counts, a plain object of the library class too; read the written
    # object's class when a project writes one that defines nothing.
    held = router_object_of(context.catalog.matches, context.catalog.source)
    index = context.values
    if (
        held is not None
        and index is not None
        and any(held[0] in written for written in (index.constants, index.writers, index.produced))
    ):
        return True
    owner = site.get("owner") or context.workspace.once(_bound_owners).get(_site_key(site))
    dispatch = context.workspace.once(dispatch_of)
    if owner is None or owner not in dispatch.scanned:
        return False
    members, _, fields = context.workspace.once(_class_members)
    # The class body itself is a method of the facts, and no method of the class. A field the
    # class body writes changes the object as a method does (`routes = [...]`).
    written = {type_ for type_, name in members if name != CLASS_BODY.rstrip("(")} | {
        owner_of(field) for field in fields
    }
    order, _ = dispatch.order_through_headers(str(owner))
    # Only the classes below the one the catalog declares the registration on: where the module
    # writes that class itself (Home Assistant's `HomeAssistantHTTP`), its methods are the
    # framework's own.
    declared = {
        symbol
        for root in context.catalog.matches.get("roots", ())
        for symbol in catalog_symbols(root.get("owner"), f"{context.catalog.source}: roots")
    }
    below = itertools.takewhile(lambda type_: type_ not in declared, order)
    return any(type_ in dispatch.scanned and type_ in written for type_ in below)


def _configured_router(site: Mapping[str, Any], context: "_DeriveContext") -> bool:
    """Whether the object the registration `site` is made on was built with an argument, for a
    catalog whose paths take a `path_suffix` the object holds (`SimpleRouter(trailing_slash=
    False)` serves `users`, not `users/`): the catalog states the default alone, so a
    construction that writes an argument gives rows no surer than `partial`."""
    table = context.class_dispatch
    if table is None or table.path_suffix is None or context.mounts is None:
        return False
    index = context.values
    assert index is not None
    return any(
        made is not None
        and made[0] == "call"
        and bool((index.sites.get((made[1], made[2])) or {}).get("arguments"))
        for made, _ in context.mounts.routers_of(site)
    )


def _view_class(
    held: Answer | None,
    owners: Sequence[str],
    dispatch: Dispatch,
    members: Mapping[tuple[str, str], str],
) -> bool:
    """Whether a value is a class below one of `owners`, or an object of such a class that
    defines no `__call__` in its lookup order (one that does is called, row "A handler that is
    an object"). Such an object answers as its class: a framework that makes the object itself
    (Home Assistant's `register_view`) or calls a class method on it (Flask-RESTful's
    `as_view`) serves the class's methods, and one that calls the object fails, so no program
    that runs registers one there (measured 2026-12-02: `scripts/probes/django_rules.md` "Class views",
    `scripts/probes/flask_rules.md` "Flask-RESTful", `scripts/probes/aiohttp_server_rules.md`)."""
    if (
        held is None
        or held.declared
        or held.kind != LITERAL
        or held.literal_kind != SYMBOL
        or not names_a_type(str(held.value))
        or not _below(str(held.value), owners, dispatch)
    ):
        return False
    if held.class_object:
        return True
    order, unread = dispatch.order_through_headers(str(held.value))
    return unread is None and not any((type_, "__call__") in members for type_ in order)


def _below(owner: str, owners: Sequence[str], dispatch: Dispatch) -> bool:
    """Whether the type `owner` is one of `owners` or has one among its read ancestors."""
    pending, seen = [owner], set()
    while pending:
        type_ = pending.pop()
        if type_ in owners:
            return True
        if type_ not in seen:
            seen.add(type_)
            pending.extend(str(ancestor) for ancestor, _, _ in dispatch.ancestors.get(type_, ()))
    return False


def _class_rows(
    owner: str,
    row: Mapping[str, Any],
    captures: dict[str, Any],
    framework: Sequence[str],
    context: "_DeriveContext",
    narrowed: tuple[str | None, ...] | None = None,
    stated: bool = False,
) -> list[tuple[dict[str, Any], _Judged | None, bool]]:
    """The rows the class `owner` serves through the call `row` (D02 §2's `fluent` style), each
    as its captures, its handler and whether it is no surer than `partial`. Each member is
    looked up in the class's lookup order (`Dispatch.order_through_headers`), on the types whose
    methods were read, the module's and the libraries' class bodies; one the `supertype`
    itself defines is the framework's own answer and never a row. A `bypassed_by` method the
    class's chain defines, down to the `supertype`'s own, replaces the dispatch unless it
    calls the method it overrides on its parent on some path (a `special` call of its name in
    its body, a module's or a library's alike; the servlet precedent): the first that does not
    is one row serving any method, that method the handler. One whose body was not read leaves
    the rows `partial`. An `annotations` call wrapping the registration narrows the rows
    (`_narrowed_rows`).
    Otherwise one row per `dispatch` method the class defines, that method the handler. Every
    row is `partial` where the order meets a type whose methods were not read (it may define
    more), where a bypass is a library's whose body was not read, or where the class writes a
    `bypassed_by` member as a value or the call passes one as a keyword (the table is changed
    in a way not read here), or where a class of the module on the chain defines a
    `changed_by` method (it builds the routes itself). A class read of no row past such a type
    is one row naming no method. A class of no method row whose bypass was not read is that bypass's any-method row,
    `partial`. `stated`: `owner` is the class the catalog names for a handler that is not
    written (the capture's `absent`), so the table is its own: every entry is a row, the
    handler named where the class's methods were read, and the class not read leaves no row
    unsure."""
    assert context.workspace is not None and context.class_dispatch is not None
    assert context.values is not None
    dispatch = context.workspace.once(dispatch_of)
    members, read, fields = context.workspace.once(_class_members)
    table = context.class_dispatch
    order, unread = dispatch.order_through_headers(owner)
    if unread is None:
        unread = next((type_ for type_ in order if type_ not in read), None)
    if unread is not None:
        # Past a type not read the order is not known: the read types' own order stands for
        # it, every row `partial`, since that type may define the members itself (OI-541).
        order = [type_ for type_ in dispatch.order_past_unread(owner) if type_ in read]
    inexact = (
        (unread is not None and unread not in framework and not stated)
        or any(
            name in {argument.get("keyword") for argument in row["arguments"] or ()}
            or any(f"{type_}{name}." in fields for type_ in order if type_ not in framework)
            for name in table.bypassed
        )
        or any(
            type_ in dispatch.scanned and (type_, name) in members
            for type_ in order
            for name in table.changed
        )
    )

    def defined(name: str) -> str | None:
        for type_ in order:
            if (type_, name) in members:
                return None if type_ in framework else members[(type_, name)]
        return None

    base = {
        key: value for key, value in captures.items() if key not in (HANDLER_THROUGH, NARROWED_BY)
    }
    # The first bypass whose body was not read: where the class serves no method row, it is
    # what runs, and may answer every method itself (OI-549).
    unread_bypass: str | None = None
    for name in table.bypassed:
        # Every override on the chain, in lookup order, down to the `supertype`'s own: each
        # one that hands the request back (`super().<name>(...)` on some path; what it answers
        # on another is the handler's own behaviour, as a pass-through decorator's) lets the
        # next one run; the first one read that does not is the one that answers.
        for type_ in order:
            if type_ in framework:
                break
            symbol = members.get((type_, name))
            if symbol is None:
                continue
            # A library class a module class extends has its bodies read too (ruling
            # 2026-11-23, option B): its method is then a declared one, read alike.
            if type_ in dispatch.scanned or bare_descriptor(symbol) in dispatch.declared:
                delegates = any(
                    site["invoke_kind"] == "special" and site["name"] == name
                    for site in context.facts.sites_by_caller.get(symbol, ())
                )
            else:
                inexact = True
                unread_bypass = unread_bypass or symbol
                continue
            if not delegates:
                return _narrowed_rows([(base, _Judged(symbol, ANSWERS), inexact)], narrowed)
    tailed = table.item_segment is not None or table.path_suffix is not None

    def tail(*parts: str | None) -> dict[str, Any]:
        """The path parts a row adds below the registered path (`_with_tail`)."""
        return {PATH_TAIL: (tuple(parts), table.path_suffix or "")} if tailed else {}

    rows: list[tuple[dict[str, Any], _Judged | None, bool]] = [
        (
            {
                **base,
                **({} if verb is None else {"http_method": verb}),
                **tail(table.item_segment if item else None, part),
            },
            _Judged(symbol, ANSWERS),
            inexact,
        )
        for name, verb, item, part in table.verbs
        for symbol in [None if name is None else defined(name)]
        if name is None or symbol is not None or stated
    ]
    for symbol, verbs, item_part, own, unsure in _member_routes(order, framework, members, context):
        rows.extend(
            (
                {
                    **base,
                    "http_method": verb,
                    **tail(table.item_segment if item_part else None, own),
                },
                _Judged(symbol, ANSWERS),
                inexact or unsure,
            )
            for verb in verbs
        )
    if not rows and unread is not None and unread not in framework:
        return _narrowed_rows([(base, _Judged(None, ANSWERS), True)], narrowed)
    if not rows and unread_bypass is not None:
        return _narrowed_rows([(base, _Judged(unread_bypass, ANSWERS), True)], narrowed)
    return _narrowed_rows(rows, narrowed)


def _member_routes(
    order: Sequence[str],
    framework: Sequence[str],
    members: Mapping[tuple[str, str], str],
    context: "_DeriveContext",
) -> list[tuple[str, tuple[str | None, ...], bool, str, bool]]:
    """The routes the methods of a class are by a `member_routes` decorator (`@action(detail=
    True, methods=['post'], url_path='set')` on a viewset method): for each name, the first
    type of the lookup order that defines it, where that method carries the decorator; as its
    symbol, its methods (`method_from`), whether it serves an item (`item_from`, a written
    `True` or `False`), its own path part (`path_from`, the method's name where the argument
    is not written), and whether a part was not read (the row is `partial`: its methods are
    then none, or its path part the hole)."""
    table = context.class_dispatch
    assert table is not None and context.workspace is not None
    if not table.members:
        return []
    decorated = context.workspace.once(_decorated_members)
    found: list[tuple[str, tuple[str | None, ...], bool, str, bool]] = []
    seen: set[str] = set()
    for type_ in order:
        if type_ in framework:
            continue
        for (owner, name), symbol in sorted(members.items()):
            if owner != type_ or name in seen:
                continue
            seen.add(name)
            for made in decorated.get(bare_descriptor(symbol), ()):
                entry = next(
                    (
                        one
                        for one in table.members
                        if one["method"] == made["name"] and made.get("owner") in one["owners"]
                    ),
                    None,
                )
                if entry is None:
                    continue
                listed = _listed_verbs(entry["method_from"], dict(made))
                verbs = listed if isinstance(listed, tuple) else (listed,)
                read = tuple(
                    dict.fromkeys(
                        _string_value(dict(verb)) if isinstance(verb, Mapping) else verb
                        for verb in verbs
                    )
                )
                item = _arg_at(made["arguments"], entry["item_from"])
                path = _arg_at(made["arguments"], entry["path_from"])
                # An empty `url_path` is the method's name too (the framework's `or`).
                own = (
                    name
                    if path is None
                    else (_string_value(path) if _string_value(path) != "" else name)
                )
                unsure = (
                    not read
                    or any(verb is None for verb in read)
                    or item is None
                    or item.get("kind") != "boolean"
                    or own is None
                )
                found.append(
                    (
                        symbol,
                        tuple(verb for verb in read if verb is not None) or (None,),
                        bool(item is not None and item.get("value")),
                        UNREAD_PREFIX if own is None else own,
                        unsure,
                    )
                )
    return found


def _decorated_function(
    site: Mapping[str, Any], by_result: Mapping[int, Mapping[str, Any]], depth: int = 0
) -> str | None:
    """The function a decorator call is applied to, bare: its first argument, or what the call
    that made that argument is applied to (a decorator below it), four deep at most."""
    first = argument_slot(site["arguments"] or [], 0)
    if first is None or first == UNPACKED_SLOT or depth > 4:
        return None
    argument = site["arguments"][first]
    if argument.get("kind") == "lambda" and argument.get("symbol"):
        return bare_descriptor(str(argument["symbol"]))
    below = (
        by_result.get(int(str(argument["source"]))) if argument.get("source") is not None else None
    )
    return None if below is None else _decorated_function(below, by_result, depth + 1)


def _decorated_members(workspace: "Workspace") -> dict[str, list[Mapping[str, Any]]]:
    """Each method a class body decorates, bare, with the calls that made its decorators
    (`@action(...)` is `action(...)` and a `__call__` of its result on the function, D00 §5):
    the makers of every `__call__` whose first argument is the function, or is what another
    call in the same body gives (a decorator below it in the stack, `@atomic` or
    `@schema(...)`: what it is applied to is its first argument). Read once per workspace."""
    sites = effective_call_sites(workspace)
    by_method: dict[str, dict[int, Mapping[str, Any]]] = {}
    for site in sites:
        by_method.setdefault(str(site["caller"]), {})[int(str(site["ordinal"]))] = site
    found: dict[str, list[Mapping[str, Any]]] = {}
    for method, own in by_method.items():
        if CLASS_BODY not in method:
            continue
        by_result = {
            int(str(made["result"])): made
            for made in own.values()
            if made.get("result") is not None
        }

        for call in own.values():
            maker = (
                by_result.get(int(str(call["receiver"])))
                if call.get("receiver") is not None
                else None
            )
            if call["name"] != "__call__" or maker is None:
                continue
            decorates = _decorated_function(call, by_result)
            if decorates is not None:
                found.setdefault(decorates, []).append(maker)
    return found


def _narrowed_rows(
    rows: list[tuple[dict[str, Any], _Judged | None, bool]], narrowed: tuple[str | None, ...] | None
) -> list[tuple[dict[str, Any], _Judged | None, bool]]:
    """A class's rows where a call `annotations` names wraps the registration (`_narrowed_verbs`):
    each verb row the narrowing allows, and an any-method row as one row per allowed method.
    Unchanged where no such call wraps it."""
    if narrowed is None:
        return rows
    kept: list[tuple[dict[str, Any], _Judged | None, bool]] = []
    for captures, handled, inexact in rows:
        if "http_method" not in captures:
            kept.extend(({**captures, "http_method": verb}, handled, inexact) for verb in narrowed)
        elif captures["http_method"] in narrowed or None in narrowed:
            kept.append(
                (
                    captures if None not in narrowed else {**captures, "http_method": None},
                    handled,
                    inexact,
                )
            )
    return kept


def _class_members(
    workspace: "Workspace",
) -> tuple[dict[tuple[str, str], str], frozenset[str], frozenset[str]]:
    """Each method whose body or header was read, by its bare type and name, as its full symbol
    (one of that name on that type alone); the types whose methods were read: the module's
    (`Dispatch.declared`) and the libraries' class bodies a header lists (`type_header_bodies`);
    and every field declared, bare. Read once per workspace."""
    dispatch = workspace.once(dispatch_of)
    symbols = workspace.once(_method_symbols)
    found: dict[tuple[str, str], str | None] = {}
    read: set[str] = set(dispatch.scanned)

    def add(type_: str, name: str, symbol: str) -> None:
        key = (type_, name)
        found[key] = symbol if found.get(key, symbol) == symbol else None

    for bare in dispatch.declared:
        type_ = owner_of(bare)
        if type_ is not None and bare in symbols:
            add(type_, method_name(bare), symbols[bare])
    for header in workspace.query("type_header_bodies"):
        full = str(header["symbol"])
        type_ = bare_descriptor(full)
        prefix = full[: len(full) - len(type_)]
        listed = header["methods"]
        listed = json.loads(listed) if isinstance(listed, str) else listed
        read.add(type_)
        for entry in listed if isinstance(listed, list) else ():
            name = str(entry["name"])
            # Python's one method descriptor: a header lists its methods by name alone.
            symbol = prefix + method_descriptor(type_, name, PY_SIGNATURE)
            add(type_, name, symbol)
    fields = frozenset(bare_descriptor(str(row["symbol"])) for row in workspace.query("fields"))
    return (
        {key: symbol for key, symbol in found.items() if symbol is not None},
        frozenset(read),
        fields,
    )


def _narrowed_verbs(
    handler: Any,
    narrowing: Sequence[Mapping[str, Any]],
    context: "_DeriveContext",
    paths: Sequence[tuple[Producer, Path]],
) -> tuple[tuple[str | None, ...] | None, bool]:
    """The methods a handler serves where it passed a call `annotations` names (D02 §2's
    `fluent` style), read on each path of the handler value (`paths`, `_handler_paths`): the
    stated calls the value walk passed through on that path (`Path.passed`), and on a path the
    walk read to no function, the calls written between the registration and the def as well
    (`_decorator_stack`), which the walk did not reach. On one path, each such call's methods,
    intersected where several apply (each allows a method or refuses it), in the order of the
    outermost; an unread method list is no method at all (one row, `unresolved`). None where no
    path passed such a call: the route stays as its root declared it.

    Where the paths give different methods (a decorator that applies `require_POST` on one
    branch only), every method of every path, or None, the any-method row, where a path passed
    no such call; and True: no row is surer than `partial`, as a path of a class view's handler
    value that names no class leaves every row unsure (`_class_view`)."""
    argument = handler[0] if isinstance(handler, tuple) and handler else handler
    at = argument.get(_CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    if at is None or index is None:
        return None, False
    written: list[tuple[str, int]] | None = None
    found: list[tuple[str | None, ...] | None] = []
    for producer, path in paths:
        if context.path is not None and path.joined(context.path) is None:
            continue
        calls = list(path.passed())
        if producer.ended_at is None:
            if written is None:
                stack = _decorator_stack(index, str(at[0]), argument, context.method_symbols)
                written = [
                    (method, int(str(named["ordinal"])))
                    for method, row in stack.calls
                    if (named := _maker(index, method, row) if row["name"] == "__call__" else row)
                    is not None
                ]
            calls.extend(written)
        sets: list[tuple[str | None, ...]] = []
        for call in dict.fromkeys(calls):
            named = index.sites.get(call)
            entry = (
                None
                if named is None
                else next(
                    (
                        one
                        for one in narrowing
                        if one["method"] == named["name"] and named.get("owner") in one["owners"]
                    ),
                    None,
                )
            )
            if entry is not None and named is not None:
                sets.append(_narrowing_verbs(entry["http_method"], named, context, path))
        found.append(
            None
            if not sets
            else (None,)
            if any(None in one for one in sets)
            else tuple(verb for verb in sets[0] if all(verb in one for one in sets[1:]))
        )
    distinct = list(dict.fromkeys(found))
    if len(distinct) <= 1:
        return (distinct[0] if distinct else None), False
    if None in distinct:
        return None, True
    return tuple(dict.fromkeys(verb for one in distinct if one is not None for verb in one)), True


def _narrowing_verbs(
    declared: Any, row: Mapping[str, Any], context: "_DeriveContext", path: Path
) -> tuple[str | None, ...]:
    """One `annotations` entry's methods on the call `row`: its literal verb or verbs, or the
    list its argument reference reads, as written (the list form's read, `_listed_verbs`), read
    on `path`, the path the walk took to the handler through that call."""
    if isinstance(declared, str):
        return (declared,)
    if isinstance(declared, list):
        return tuple(declared)
    listed = _listed_verbs(declared, dict(row))
    if _unread_verbs(listed):
        listed, _ = _walked_verbs(listed, replace(context, path=path))
    values = listed if isinstance(listed, tuple) else (listed,)
    return tuple(dict.fromkeys(_verb_of(each, context) for each in values)) or (None,)


def _written(argument: Mapping[str, Any], index: "ValueIndex") -> bool:
    """Whether anything in the module writes the binding a `field` argument reads."""
    symbol = str(argument.get("symbol"))
    return bool(
        index.writers.get(symbol) or index.constants.get(symbol) or index.produced.get(symbol)
    )


def _bound_methods(argument: Mapping[str, Any], context: "_DeriveContext") -> tuple[str, ...]:
    """The methods a `field` argument nothing writes names on its class (`self.endpoint`, a
    method read through its receiver's type, rulings R29 and R33): for the class and each of
    its subtypes, the first type of its lookup order defining a method of that name, each
    once. Empty for any other argument, and where no class of the namespace defines one."""
    if (
        argument.get("kind") != "field"
        or context.values is None
        or context.workspace is None
        or _written(argument, context.values)
    ):
        return ()
    symbol = str(argument.get("symbol"))
    owner, name = owner_of(symbol), member_name(symbol)
    if owner is None:
        return ()
    dispatch = context.workspace.once(dispatch_of)
    by_type: dict[str, list[str]] = {}
    for bare, full in context.method_symbols.items():
        if method_name(bare) == name and (declaring := owner_of(bare)) is not None:
            by_type.setdefault(declaring, []).append(full)
    found: list[str] = []
    for type_ in (owner, *dispatch.subtypes.get(owner, ())):
        for candidate in dispatch.lookup_order(type_):
            if candidate in by_type:
                found.extend(full for full in by_type[candidate] if full not in found)
                break
    return tuple(found)


def _unread_verbs(declared: Any) -> bool:
    """Whether an `http_method` capture is a verb list the call did not write as literals
    (`chains._listed_verbs`), which the value walk reads."""
    return isinstance(declared, dict) and VERBS_TO_READ in declared


def _walked_verbs(
    declared: Any, context: "_DeriveContext"
) -> tuple[Any, dict[Any, tuple[tuple[tuple[str, str], ...], ...]]]:
    """A verb list read through the value walk (N8, M1): one verb per value the walk reads
    (a module constant's elements, a parameter's arguments), respelled; the `absent` verb for
    an explicit `None`; no verb at all where every value is an empty list (a refusal); and an
    unread argument (no verb) for each value not read, beside the rest (one read through a
    callee the path entered on two calls is not read: the walk's rule,
    `resolve_positions_on_paths`). Beside the verbs, the writes under a test each was read through,
    one entry per path that read it (`Path.written_under`)."""
    case, absent = declared[VERBS_TO_READ]
    at = declared.get(_CAPTURED_AT)
    site = (
        None
        if at is None or context.values is None
        else context.values.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.workspace is None:
        return None, {}
    verbs: list[Any] = []
    under: dict[Any, list[tuple[tuple[str, str], ...]]] = {}
    for read, answers in resolve_positions_on_paths(
        context.workspace, {"verb": (site, int(at[2]))}, context.values, within=context.path
    ):
        answer = answers["verb"]
        if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact:
            verbs.append(respell_verb(str(answer.value), case))
        elif answer.kind == ABSENT and answer.null:
            verbs.append(absent)
        elif answer.kind == ABSENT:
            continue
        else:
            verbs.append(None)
        under.setdefault(verbs[-1], []).append(read.written_under())
    return tuple(dict.fromkeys(verbs)), {
        verb: tuple(dict.fromkeys(writes)) for verb, writes in under.items()
    }


def _callers_of_url(captures: Mapping[str, Any], context: "_DeriveContext") -> list[Path]:
    """The paths a registration in a helper is derived on, one per caller, where its `url` and
    its `handler` are both read at a position and the url is read through two calls or more
    (`def add(view, url): api.add_resource(view, url)`): each caller's url is read with that
    caller's handler, never with another's (M-1, as a prefix is). Each path holds the calls
    alone. Empty where the url is read on one call, so the end is derived as it stands."""
    url, handler = captures.get("url"), captures.get("handler")
    at = url.get(_CAPTURED_AT) if isinstance(url, dict) else None
    if (
        at is None
        or not isinstance(handler, dict)
        or handler.get(_CAPTURED_AT) is None
        or context.values is None
        or context.workspace is None
        or captures.get(_DIRECTION, context.catalog.direction) != "inbound"
    ):
        return []
    site = context.values.sites.get((str(at[0]), int(str(at[1]))))
    if site is None:
        return []
    found: dict[tuple[Any, ...], Path] = {}
    for read, _ in resolve_positions_on_paths(
        context.workspace, {"url": (site, at[2])}, context.values, within=context.path
    ):
        chosen = tuple(sorted(read.calls_into().items()))
        path: Path | None = context.path or Path()
        for callee, (caller, ordinal) in chosen:
            path = path.entering(callee, caller, ordinal) if path is not None else None
        if path is not None:
            found.setdefault(chosen, path)
    return list(found.values()) if len(found) > 1 else []


def _per_call(
    prefixes: tuple[Prefix, ...], within: Path | None
) -> list[tuple[Path | None, tuple[Prefix, ...]]]:
    """The paths a route is derived on, each with the prefixes served on it (`_derive`): one
    per distinct path the prefixes' routers were reached on (`Prefix.places`), where there are
    several; otherwise the one path the end was walked on, with every prefix. A prefix whose
    router was reached on no path of its own is served on every one."""
    paths: dict[Path, list[Prefix]] = {}
    anywhere: list[Prefix] = []
    for prefix in prefixes:
        reached = {router[1] for place in prefix.places if (router := place[-1][0]) is not None}
        if not reached:
            anywhere.append(prefix)
        for path in reached:
            paths.setdefault(path, []).append(prefix)
    if len(paths) < 2:
        return [(within, prefixes)]
    return [
        (path, (*served, *anywhere))
        for path, served in sorted(paths.items(), key=lambda item: repr(item[0]))
    ]


def _validate_url_channel_exclusivity(
    roots: list[dict[str, Any]], steps: list[dict[str, Any]], catalog: Catalog
) -> None:
    """Refuses a catalog whose `roots`/`steps`, TAKEN TOGETHER, declare both
    an address capture (`url`, or 2F's `base` half of one) and a `channel`
    capture anywhere — the two are
    different readings of the same identity position (D02 §2's `fluent` style, mirroring
    `single_call`'s own `url_arg`/`channel_arg` exclusivity), and `_derive`
    only ever reads one of the two (`"channel" in captures` wins outright,
    `url_of(captures.get("url"))` otherwise).

    Checked over the UNION of every entry's own captures, never per entry
    (fix round 1, mutation-proven): a chain's own `captures` dict is folded
    step by step as the walk proceeds (`_walk`'s own last-wins fold), so
    `channel` declared on one step and `url` declared on a DIFFERENT step
    in the SAME catalog still collide in that one running dict by the time
    `_derive` reads it — a per-entry-only check let exactly this load with
    no error at all, silently discarding whichever capture folded in
    first."""
    fields: set[str] = set()
    for entry in (*roots, *steps):
        fields.update(entry["captures"])
        # A composed field is written into the same running dict at derive
        # time (spec 2026-09-21 §4's `compose:`), so it is a declared capture
        # for this check exactly as a step's own would be.
        if entry.get("compose") is not None:
            fields.add(entry["compose"][0])
    address = sorted(field for field in _ADDRESS_FIELDS if field in fields)
    if address and "channel" in fields:
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog's roots/steps declare both "
            f"`{'`/`'.join(address)}` and `channel` captures — they are two different "
            f"readings of the same identity position (D02 §2's `fluent` style, mirroring "
            f"single_call's own `url_arg`/`channel_arg` exclusivity)"
        )


def _validated_direction(root: dict[str, Any], catalog: Catalog) -> str | None:
    """A root's own `direction:` (spec 2026-09-21 §4), checked against D00's
    closed set exactly as `single_call` checks a `methods` row's — or None for
    the root that declares none and keeps the catalog's."""
    direction = root.get("direction")
    if direction is not None and direction not in _DIRECTIONS:
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root['method']}` declares "
            f"`direction: {direction}`, which is not one of {', '.join(_DIRECTIONS)} "
            f"— D00's closed sets are closed (NFR-5)"
        )
    return None if direction is None else str(direction)


def _refuses_unrooted_path(matches: dict[str, Any], catalog: Catalog) -> bool:
    """`matches.refuses_unrooted_path` (DR-6): true for a framework that throws on a served
    path with no leading `/`, absent for one that repairs it. Anything but a boolean is a
    broken file (D02 §2's `fluent` style), never read as absent."""
    declared = matches.get("refuses_unrooted_path", False)
    if not isinstance(declared, bool):
        raise CatalogError(
            f"loading catalog {catalog.source}: `refuses_unrooted_path` is true or false, "
            f"got {declared!r} (D02 §2's `fluent` style)"
        )
    return declared


def _verb_fields(matches: dict[str, Any], catalog: Catalog) -> dict[tuple[str, str], str]:
    """`matches.verb_values.fields` as the table `static_field_value` reads (spec
    2026-10-26 §3a): the static fields that name a verb, `"<owner>#<field>": <verb>`, for a
    library whose builder is handed `HttpMethod.Put` as a `getstatic` and not a string.
    Empty for a catalog declaring none. A block holding anything but `fields`, or a key
    that is not one owner and one field, is a broken file (D02 §2's `fluent` style)."""
    declared = matches.get("verb_values", {})
    if not isinstance(declared, dict) or set(declared) - {"fields"}:
        raise CatalogError(
            f"loading catalog {catalog.source}: `verb_values` holds `fields` alone, got "
            f"{declared!r} (D02 §2's `fluent` style)"
        )
    fields = declared.get("fields", {})
    if not names_members(fields):
        raise CatalogError(
            f"loading catalog {catalog.source}: `verb_values.fields` is a mapping of "
            f"`<owner>#<field>` to a verb, got {fields!r} (D02 §2's `fluent` style)"
        )
    return member_table(fields)


def _pathless_serves(matches: dict[str, Any], catalog: Catalog) -> str | None:
    """`matches.pathless_serves` (Vert.x spec §3a): the path a route that names none serves,
    in the framework's own spelling (`/*`). Anything but a non-empty string is a broken file,
    never read as absent."""
    declared = matches.get("pathless_serves")
    if declared is not None and not (isinstance(declared, str) and declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: `pathless_serves` is a path, got {declared!r} "
            f"(D02 §2's `fluent` style)"
        )
    return declared


def _path_prefix(matches: dict[str, Any], catalog: Catalog) -> str | None:
    """`matches.path_prefix`: the literal every inbound address is served behind (Django's
    leading `/`). Only a `concatenate` join composes it as written: anything but a non-empty
    string, or a prefix under another join, is a broken file, never read as absent."""
    declared = matches.get("path_prefix")
    if declared is not None and not (
        isinstance(declared, str) and declared and matches.get("path_join") == CONCATENATE
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `path_prefix` is a non-empty string beside "
            f"`path_join: concatenate`, got {declared!r} (D02 §2's `fluent` style)"
        )
    return declared


def _validate_route_captures(entries: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a `url_is` capture outside its closed set and a `serves` capture that is not a
    boolean (Vert.x spec §3a): either would load, read as some other answer, and publish a
    route the framework does not serve, or none it does."""
    for entry in entries:
        captures = entry["captures"]
        if "url_is" in captures and captures["url_is"] not in _URL_IS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` captures "
                f"`url_is: {captures['url_is']!r}`, which is one of "
                f"{', '.join(sorted(_URL_IS))} (D02 §2's `fluent` style)"
            )
        if _ORDER in captures and not (
            captures[_ORDER] == _LAST or _ARG_REFERENCE.match(str(captures[_ORDER]))
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` captures "
                f"`order: {captures[_ORDER]!r}`, which reads `argN` or is `{_LAST}` (D02 §2's "
                f"`fluent` style)"
            )
        if _DESTINATION in captures and captures[_DESTINATION] != _UNREAD_DESTINATION:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` captures "
                f"`{_DESTINATION}: {captures[_DESTINATION]!r}`, which is only "
                f"`{_UNREAD_DESTINATION}` (D02 §2's `fluent` style)"
            )
        if _SERVES in captures and not isinstance(captures[_SERVES], bool):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` captures "
                f"`serves: {captures[_SERVES]!r}`, which is true or false (D02 §2's `fluent` "
                f"style)"
            )


def _validate_options_capture(
    entries: list[dict[str, Any]], client_base: Mapping[str, Any] | None, catalog: Catalog
) -> None:
    """Refuses an `options` capture in a catalog whose `client_base` declares no `setters`:
    the options object is read by them, and with none it would load and read nothing."""
    if client_base is not None and "setters" in client_base:
        return
    for entry in entries:
        if _OPTIONS in entry["captures"]:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` captures `options`, "
                f"which is read by the `setters` of an options-object `client_base` this "
                f"catalog does not declare (D02 §2's `fluent` style)"
            )
