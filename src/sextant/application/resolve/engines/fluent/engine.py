"""Runs one fluent catalog over the module."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from itertools import product
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import dispatch_of
from sextant.application.resolve.engines.fluent.addresses import (
    _composed_address,
    _composed_field,
    _expression_destinations,
    _with_request_options,
)
from sextant.application.resolve.engines.fluent.answering import (
    _answering,
    _answering_symbol,
    _judge,
)
from sextant.application.resolve.engines.fluent.catalog_words import (
    _class_dispatch,
    _path_prefix,
    _pathless_serves,
    _refuses_unrooted_path,
    _response_fallback_of,
    _validate_options_capture,
    _validate_route_captures,
    _validate_url_channel_exclusivity,
    _validated_direction,
    _verb_fields,
)
from sextant.application.resolve.engines.fluent.class_views import _class_view, _with_tail
from sextant.application.resolve.engines.fluent.context import (
    _REFUSED_RESPONSE,
    _Candidate,
    _DeriveContext,
    _Judged,
    _Kept,
    _Response,
)
from sextant.application.resolve.engines.fluent.entry_points import _run_entry_points
from sextant.application.resolve.engines.fluent.handlers import _handler_paths
from sextant.application.resolve.engines.fluent.parameters import _row_parameters
from sextant.application.resolve.engines.fluent.parts import (
    _ADDRESS_FIELDS,
    _OPTIONS,
    _ORDER,
    _SERVES,
    _URL_IS,
    PATH_TAIL,
    PUBLISHED_PARTS,
)
from sextant.application.resolve.engines.fluent.request_flow import (
    _any_method_doubted,
    _request_flow,
    _wrapper_methods,
)
from sextant.application.resolve.engines.fluent.responses import (
    _class_named,
    _handler_response,
    _response_descriptor,
)
from sextant.application.resolve.engines.fluent.route_order import _order_of, _placed, _settle
from sextant.application.resolve.engines.fluent.routers import (
    _mounts,
    _router_reader,
    _unread_router,
)
from sextant.application.resolve.engines.fluent.side_rows import (
    _edge,
    _existence,
    _host_entries,
    _metadata_row,
    _recipe_roots,
    _registered,
    _registered_at,
)
from sextant.application.resolve.engines.fluent.urls import (
    _chooses_under_tests,
    _class_paths,
    _url_arguments,
    _url_writes,
)
from sextant.application.resolve.engines.fluent.verbs import (
    _narrowed_verbs,
    _root_method_kind,
    _root_verb,
    _unread_verbs,
    _verb_of,
    _walked_verbs,
)
from sextant.application.resolve.open_questions import record_open_questions
from sextant.application.resolve.registration_conditions import (
    Conditions,
    Existence,
    conditions_of,
    environments_of,
    existence_rows,
    settings_reads_of,
)
from sextant.application.resolve.request_requirements import parameter_rules
from sextant.application.resolve.shapes.arguments import (
    _CAPTURED_AT,
    _UNREADABLE_HOST,
    QUERY_KIND,
    CallFacts,
    CarrierRules,
    _address_read,
    _capture_resolved,
    _string_value,
    _walked_channels,
    argument_descriptor,
    bound_call_site_index,
    channels_of,
    declared_parameters_of,
    field_facts,
    query_entries,
    supertypes_of,
)
from sextant.application.resolve.shapes.chains import (
    _COLLECTED,
    _COMPOSE,
    _DIRECTION,
    _LINK_SENDER,
    _READS_LINK,
    CLASS_PATH,
    HANDLER_THROUGH,
    NARROWED_BY,
    ChainEnd,
    _declared_entries,
    _method_symbols,
    _resolves_beans,
    _site_key,
    chain_ends,
)
from sextant.application.resolve.shapes.client_base import CLIENT_IS_RECEIVER, client_base_of
from sextant.application.resolve.shapes.expansion import _enum_symbols, _rules_of, model_fields
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EMPTY_PATH,
    INVALID_RESPONSE_TYPE,
    NO_METHODS,
    SINGLE_SLASH,
    UNREAD_PREFIX,
    UNROOTED_PATH,
    file_not_read,
    file_refusal,
    is_unrooted,
    media_columns,
    not_read_rows,
    refusal_rows,
    validated_verbless_serves,
)
from sextant.application.resolve.shapes.mounts import (
    ROOT,
    Mount,
    MountReader,
    Prefix,
    file_unread_prefix,
    mount_rules_of,
    unread_prefix_rows,
    weaker,
    with_heirs,
)
from sextant.application.resolve.shapes.pass_through import (
    ANSWERS,
    UNREADABLE,
    file_unread,
    pass_through_of,
    unread_rows,
)
from sextant.application.resolve.shapes.rooting import _catalog_symbol
from sextant.application.resolve.shapes.route_expression import URL_IS_EXPRESSION
from sextant.application.resolve.values import (
    NON_ENUMERABLE,
    Path,
    Tests,
    cached_value_index,
    resolve_positions_on_paths,
)
from sextant.domain.closed_sets import PATH_KIND_PATTERN, Resolution, RootKind
from sextant.domain.paths import canonical_http_path, serves_urls

# The `read_by` end of the channel edge (spec 2026-09-21 §3b). The names the channel
# index already holds under it are read for the bean fold's name rung by
# `beans.known_channels`.
_READ_BY = "read_by"
# The edge's third role (§3b's reserved slot), and its first writer (fix round
# 1, finding 3): a `channel_link` captured AFTER a handler is that handler's
# OUTPUT channel, not the wire's feed.
_SENDS_TO = "sends_to"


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
