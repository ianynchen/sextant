"""Runs one fluent catalog over the module."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.dispatch import dispatch_of
from sextant.application.resolve.engines.fluent.answering import _judge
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
from sextant.application.resolve.engines.fluent.context import (
    _Candidate,
    _DeriveContext,
    _Judged,
    _Kept,
)
from sextant.application.resolve.engines.fluent.entry_points import _run_entry_points
from sextant.application.resolve.engines.fluent.fan_out import _derive
from sextant.application.resolve.engines.fluent.parts import PUBLISHED_PARTS
from sextant.application.resolve.engines.fluent.request_flow import _request_flow
from sextant.application.resolve.engines.fluent.route_order import _settle
from sextant.application.resolve.engines.fluent.routers import (
    _mounts,
    _router_reader,
    _unread_router,
)
from sextant.application.resolve.engines.fluent.urls import _chooses_under_tests
from sextant.application.resolve.engines.fluent.verbs import _root_method_kind, _root_verb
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
    CallFacts,
    CarrierRules,
    bound_call_site_index,
    declared_parameters_of,
    field_facts,
    supertypes_of,
)
from sextant.application.resolve.shapes.chains import (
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
    file_refusal,
    not_read_rows,
    refusal_rows,
    validated_verbless_serves,
)
from sextant.application.resolve.shapes.mounts import (
    Mount,
    MountReader,
    mount_rules_of,
    unread_prefix_rows,
    with_heirs,
)
from sextant.application.resolve.shapes.pass_through import pass_through_of, unread_rows
from sextant.application.resolve.shapes.rooting import _catalog_symbol
from sextant.application.resolve.values import Tests, cached_value_index
from sextant.domain.closed_sets import RootKind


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
