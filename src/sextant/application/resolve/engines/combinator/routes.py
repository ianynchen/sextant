"""Walks the routes one call declares."""

import json
from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.engines.combinator.constraints import (
    argument_constraints,
    chained_constraints,
    constraints_of,
    is_pass_through,
    prefix_constraints,
    verb_constraints,
)
from sextant.application.resolve.engines.combinator.context import (
    chain_head_on_the_origin,
    claimed,
    declares_a_route,
    falls_to_media,
    head_on_the_origin,
    is_the_origin,
    matching_body_entry,
    matching_continuation,
    matching_entry,
    matching_rule,
    producing_site,
    scope_of,
)
from sextant.application.resolve.engines.combinator.model import (
    ANY_PATH,
    FOLLOW_ALL,
    HELPER_DEPTH,
    IDENTITY_POISON,
    PATH,
    ROUTING_DEPTH,
    Continuation,
    Route,
    Scope,
    TreeContext,
    merged_route,
)
from sextant.application.resolve.shapes.arguments import _arg_at
from sextant.domain.symbols import bare_descriptor, method_descriptor


def routes_of(site: dict[str, Any], scope: Scope) -> list[Route]:
    """The routes this call DECLARES — empty for a call that only contributes
    constraints (a bare prefix, a media predicate, a composer), which are
    folded by `constraints_of` where they are reached instead.

    Dispatch order is significance order, not convenience: a prefix rule wins
    over an entry rule because one call is routinely both (a `nest` that both
    starts a tree and prefixes the subtree it holds), and an owner-qualified
    composer wins over an owner-free continuation because the same method name
    genuinely plays both roles on two different types.
    """
    context = scope.context
    key = (str(site["owner"]), str(site["name"]))
    if key in context.prefix_names:
        prefix = matching_rule(site, context.prefixes)
        if prefix is None:
            return [Route(poisons=IDENTITY_POISON)]
        return _nested_routes(site, prefix, scope)
    if key in context.verb_names and not falls_to_media(site, context):
        verb = matching_rule(site, context.verbs)
        if verb is None:
            # Spec §3, the G-13 guard: the vocabulary names this call and no overload
            # rule accepts it. One row that says so, never silence — silence is the
            # one outcome this engine's doctrine forbids, and reading positions off a
            # sibling overload is the wrong row it forbids next.
            return [Route(poisons=IDENTITY_POISON)]
        if verb.get("terminal"):
            return _terminal_routes(site, verb, scope)
        # The declaring forms carry a handler position — or `handler: none`, a
        # route served with no handler method (spec §6); a bare predicate factory
        # becomes a route only once some entry attaches a handler to it.
        return _verb_routes(site, verb, scope) if declares_a_route(verb) else []
    if key in context.media or key in context.requirement_names:
        # A media call — or a requirement predicate (spec 2026-09-19 §5c), held to the same
        # guard for the same reason — is a constraint contributor: it declares no route, and
        # reaching it here (unconsumed) is nothing to report. UNLESS it was handed a handler: a
        # `lambda`-kind argument on a call whose rule reads media values is the
        # route-declaring overload of that name (a builder DSL's `accept(MediaType,
        # Function1)`, measured on both routing stacks), and a declared route absent
        # with nothing saying so is spec §3's forbidden outcome. One unresolved row, no
        # handler — the handler position is not one this rule declares. A catalog that
        # DOES declare it — a verb rule on that overload, `media_arg` beside
        # `handler_arg` (spec 2026-09-21 §7a, `dsl-media-route`) — never reaches this
        # arm: the verb branch above accepted the call. The arm stays for every media
        # name no such rule reads.
        if _carries_a_handler(site):
            return [Route(poisons=IDENTITY_POISON)]
        return []
    if key in context.composers:
        # A composer is excluded from that check on evidence: no measured `and`/`or`
        # overload on any owner carries a handler (each takes two predicates, or a
        # predicate and a path string), so a `lambda`-kind operand on one is a
        # predicate, not a handler, and poisoning it would invent a route.
        return []
    if key in context.chain_composers or key in context.negators:
        # A chain-form composer or a negator declares nothing here: the route it
        # takes part in is emitted by the chain's terminal, which folds it there
        # (`chained_constraints`).
        return []
    entry = matching_entry(site, context)
    if entry is not None:
        # `validate_matches` already refused an argument-rooted entry without
        # one, so the key is always there.
        return _declared_routes(
            site, frozenset({entry["handler_arg"]}), scope, extends_receiver=False
        )
    body_entry = matching_body_entry(site, context)
    if body_entry is not None:
        return _body_routes(
            _arg_at(site["arguments"], body_entry["body_arg"]),
            scope,
            origin_param=body_entry.get("origin_param"),
            follow_all=body_entry.get("follow_calls") == FOLLOW_ALL,
        )
    continuation = matching_continuation(site, context)
    if continuation is not None:
        if continuation.pass_through:
            # Declared to carry the chain and read nothing: its arguments are
            # filters, attributes, error handlers — never a route (spec §4b, §5).
            return _chained_routes(site, scope)
        if continuation.subtree_arg is not None:
            return _nest_continuation_routes(site, continuation, scope)
        return _declared_routes(site, context.continuation_handlers, scope, extends_receiver=True)
    return []


def _carries_a_handler(site: dict[str, Any]) -> bool:
    """Whether any argument of this call is a `lambda`-kind one — a handler, on a call
    whose rule has no handler position to read it at."""
    return any(argument.get("kind") == "lambda" for argument in site["arguments"])


def _declared_routes(
    site: dict[str, Any],
    handler_positions: frozenset[int],
    scope: Scope,
    *,
    extends_receiver: bool,
) -> list[Route]:
    """One entry's or continuation's own routes: the chain it extends (a
    continuation only), plus one route per branch of every argument that is
    not a handler position.

    An argument whose producing call already declares routes contributes those
    routes unchanged — that is a router composed into another router, and it
    keeps its own handlers. One that declares only constraints becomes THIS
    call's route, with this call's handler attached. One that names nothing
    readable is the spec §1c case that must never vanish: a single unresolved
    row.
    """
    arguments = site["arguments"]
    handler = handler_of(arguments, handler_positions, scope.context.method_symbols)
    routes: list[Route] = []
    if extends_receiver:
        routes.extend(_chained_routes(site, scope))
    for position, argument in enumerate(arguments):
        if position in handler_positions:
            continue
        for branch in _argument_routes(argument, scope):
            routes.append(
                branch if branch.handler is not None else replace(_served(branch), handler=handler)
            )
    if extends_receiver:
        head = chain_head_on_the_origin(site, scope)
        routes = [merged_route(head, route) for route in routes]
    return routes


def _nest_continuation_routes(
    site: dict[str, Any], continuation: Continuation, scope: Scope
) -> list[Route]:
    """The nest-shaped continuation: the routes of the chain it extends, PLUS
    the routes of the whole router at its `subtree_arg`, each carrying the
    prefix at its `path_arg`.

    The prefix lands on the SUBTREE's routes only — the chain to its left is
    already complete and was never inside this nest. A plain continuation's
    argument fold cannot serve here: it would read the second argument as a
    handler slot (skipping it entirely) and the first as this call's own
    predicate, which drops every route the subtree declares and emits a
    handler-less row where they should have been.
    """
    arguments = site["arguments"]
    routes = list(_chained_routes(site, scope))
    subtree = _subtree_routes(_arg_at(arguments, continuation.subtree_arg), scope)
    prefixes = argument_constraints(_arg_at(arguments, continuation.path_arg), scope, (PATH,))
    routes.extend(merged_route(prefix, route) for prefix in prefixes for route in subtree)
    head = chain_head_on_the_origin(site, scope)
    return [merged_route(head, route) for route in routes]


def _chained_routes(site: dict[str, Any], scope: Scope) -> list[Route]:
    """The routes of the chain a continuation or a receiver-extending verb
    carries on. A receiver naming no routing call this method can see — its
    producing call is in another method, or is not a routing call at all — is
    one honest unresolved row rather than a silently shorter route set; a call
    with no receiver at all extends nothing and says nothing here — a builder
    body's verbs sit on the body's own parameter, which is exactly this case,
    and whether that parameter IS the declared origin is the extending
    caller's question (`chain_head_on_the_origin`, spec §12 word 1), asked of
    every route the chain yields rather than answered as one row beside them;
    and a receiver produced by a DECLARED ORIGIN contributes nothing and poisons
    nothing — that is the difference between "the chain starts here" and "I
    could not read the receiver", which nothing could draw until a builder made
    every chain start somewhere (spec §4b). A pass-through in between is
    stepped THROUGH before deciding: it contributes nothing by definition, so
    its own empty route set must never read as an unread receiver —
    `route().filter(f).GET(…)` starts at the origin, clean."""
    if site["receiver"] is None:
        return []
    extended = producing_site(site["receiver"], scope, exclude=site)
    while extended is not None and is_pass_through(extended, scope.context):
        if extended["receiver"] is None:
            return []
        extended = producing_site(extended["receiver"], scope, exclude=extended)
    if extended is not None and matching_rule(extended, scope.context.origins) is not None:
        return []
    chained = routes_of(extended, scope) if extended is not None else []
    return chained or [Route(poisons=IDENTITY_POISON)]


def _subtree_routes(argument: dict[str, Any] | None, scope: Scope) -> list[Route]:
    """The router one argument holds, by whichever of the two links it carries
    — the same recursion the entry-shaped `nest` makes. A `lambda`-kind
    argument names a method whose body holds the routes; anything else is an
    expression in this same method, reached through its `source`."""
    if argument is not None and argument.get("kind") == "lambda":
        return _body_routes(argument, scope)
    return _argument_routes(argument, scope)


def _nested_routes(site: dict[str, Any], rule: dict[str, Any], scope: Scope) -> list[Route]:
    """A prefix rule's routes: its own contribution pushed onto every route of
    the subtree it holds — an argument (`subtree_arg`) where the subtree is an
    expression in this same method, a linked body (`body_arg`) where it is a
    block the compiler moved into a method of its own. A prefix holding neither
    declares no route at all; it is a constraint, folded where some predicate
    argument reaches it. A prefix declaring `extends_receiver` (a builder's
    `path`/`nest`, spec §5) carries the chain on as well, and the chain's routes
    come first: they were complete before this prefix and were never under it.

    Inside a body the builder is the body's own parameter, so its verbs carry
    no receiver this method can see; their chain contributes nothing (never a
    poison), and the body's routes fold cleanly under this prefix — unless the
    body's rule named its origin parameter and this prefix's chain does not
    start there, in which case every route it yields is poisoned (spec §12
    word 1, §13 case 6). A prefix that does NOT extend its receiver is its own
    chain's head, and is held to the same check.
    """
    arguments = site["arguments"]
    if "subtree_arg" in rule:
        subtree = _argument_routes(_arg_at(arguments, rule["subtree_arg"]), scope)
    elif "body_arg" in rule:
        subtree = _body_routes(
            _arg_at(arguments, rule["body_arg"]),
            scope,
            origin_param=rule.get("origin_param"),
            follow_all=rule.get("follow_calls") == FOLLOW_ALL,
        )
    else:
        return []
    routes = list(_chained_routes(site, scope)) if rule.get("extends_receiver") else []
    prefixes = prefix_constraints(site, rule, scope)
    # A subtree route whose OWN verb disagrees with the verb the prefix sets — `method(Post)
    # { get("/x") { } }` — is dropped here, before `merged_route` could poison it (spec
    # 2026-09-19 §4b, A2). The framework registers that node and can never dispatch it:
    # its method selector compares the request's method to its own and returns the
    # failure constant on a mismatch (CP-24 row 7, `HttpMethodRouteSelector.evaluate`),
    # so every request one selector passes the other refuses. A row of either verb would
    # be an endpoint that is not on the wire and an unresolved row a phantom — silence is
    # the honest answer, stated on the catalog. A prefix whose verb could NOT be read
    # (poisoned) sets none, so nothing is dropped and the poison lands as it should.
    routes.extend(
        merged_route(prefix, route)
        for prefix in prefixes
        for route in subtree
        if not _verbs_disagree(prefix, route)
    )
    head = (
        chain_head_on_the_origin(site, scope)
        if rule.get("extends_receiver")
        else head_on_the_origin(site, scope)
    )
    return [merged_route(head, route) for route in routes]


def _verbs_disagree(prefix: Route, route: Route) -> bool:
    """Whether a prefix sets one verb and the route beneath it carries another — the
    subtree the framework can never dispatch (`_nested_routes`). A verbless route is
    compared by the verb the framework registers it under (`registered_verb`), and one
    registered under none disagrees with nothing."""
    own = route.registered_verb if route.verbless else route.verb
    return prefix.verb is not None and own is not None and prefix.verb != own


def _body_routes(
    argument: dict[str, Any] | None,
    scope: Scope,
    *,
    origin_param: int | None = None,
    follow_all: bool = False,
) -> list[Route]:
    """The routes declared by the method a `lambda`-kind argument names — the
    jump a body-linked entry and a body-linked prefix both make (checkpoint
    (1b): both arities carry the body's method symbol exactly, so no heuristic
    is involved).

    Inside that body every claimed, unconsumed call is folded: the body is a
    sequence of route declarations rather than an expression, so there is no
    single root to start from. A body the facts do not carry — the block
    compiled into a container this scan never saw — is one unresolved row.

    `origin_param` is the linking rule's word for which of the lambda's own
    parameters the routes sit on (spec §12 word 1). The body method's parameter
    is `captures + k` — the metafactory lays captured values out first, then
    the interface's parameters (spec §10) — and `captures` is read off THIS
    linking argument, never guessed. A fact written before the extractor
    carried `captures` cannot be resolved that way, so the body keeps the
    permissive reading exactly as a rule declaring nothing does.

    `follow_all` is the linking rule's `follow_calls: all` (spec 2026-09-19
    §4a), and the caller's `visited`/`depth` carry in unchanged: a linked body
    is a block written inside the enclosing method, not a call deeper.
    """
    if argument is None or argument.get("kind") != "lambda":
        return [Route(poisons=IDENTITY_POISON)]
    symbol = argument.get("symbol")
    sites = scope.context.by_bare_caller.get(str(symbol)) if symbol is not None else None
    if not sites:
        return [Route(poisons=IDENTITY_POISON)]
    body = replace(
        scope_of(sites, scope.context),
        caller=scope.caller,
        follow_all=follow_all,
        visited=scope.visited,
        depth=scope.depth,
    )
    if origin_param is not None and argument.get("captures") is not None:
        body = replace(body, origin_parameter=int(argument["captures"]) + origin_param)
    return _walked(body)


def _walked(body: Scope) -> list[Route]:
    """One body's routes: every unconsumed call folded in source order, and every
    call no catalog word claims offered to `_helper_routes`, which follows it or
    declines."""
    routes: list[Route] = []
    for site in body.sites:
        result = site["result"]
        if result is not None and result in body.consumed:
            continue
        routes.extend(routes_of(site, body))
        if not claimed(site, body.context):
            routes.extend(_helper_routes(site, body))
    return routes


def _helper_routes(site: dict[str, Any], scope: Scope) -> list[Route]:
    """Spec 2026-09-19 §4a: a module-local call reached inside a routing body is
    followed when the body's origin flows into it as an argument — the parameter
    at that position is the callee's origin — and, for a body whose linking rule
    declared `follow_calls: all`, whenever the callee has a body at all. The
    caller's accumulated scope is the caller's to fold: the routes come back
    here and land under whatever prefix reached this body, exactly as a nested
    block's do. Guards only, no semantics: a visited set keyed on `(callee,
    origin)`, and `HELPER_DEPTH`, whose exhaustion files one `routing_depth`
    question and NO row (A2 — a row would claim an address nobody read).

    Declined, each on its own conjunct: a callee that is not module-local, or
    has no call sites of its own (an interface or abstract method has no body;
    following "an implementation" is dispatch, A10); a call the origin does not
    reach as an argument — including a member call ON the origin, where the
    origin is the callee's receiver and not one of its parameters, a mapping
    this walk does not guess at; an origin-less body whose rule did not opt in
    (A1). Silence in every case, as a verb on another builder is today."""
    context = scope.context
    callee = context.method_symbols.get(
        method_descriptor(str(site["owner"]), str(site["name"]), str(site["descriptor"]))
    )
    if callee is None:
        return []
    sites = context.by_bare_caller.get(bare_descriptor(callee))
    if not sites:
        return []
    origin: int | None = None
    if scope.origin_parameter is not None:
        origin = next(
            (
                position
                for position, argument in enumerate(site["arguments"])
                if is_the_origin(argument, scope)
            ),
            None,
        )
        if origin is None:
            return []
    elif not scope.follow_all:
        return []
    key = (bare_descriptor(callee), origin)
    if key in scope.visited:
        return []
    if scope.depth >= HELPER_DEPTH:
        _ask_routing_depth(callee, scope)
        return []
    body = replace(
        scope_of(sites, context),
        origin_parameter=origin,
        caller=scope.caller,
        follow_all=scope.follow_all,
        visited=scope.visited | {key},
        depth=scope.depth + 1,
    )
    return _walked(body)


def _ask_routing_depth(callee: str, scope: Scope) -> None:
    """One candidate for the run's `routing_depth` question (spec 2026-09-19 §4a): the
    first unread callee, the entry's caller — where a reader opens the file — and the
    bound that stopped the walk. Recorded once per (caller, callee): two branches of one
    tree giving up on the same helper are one chain."""
    candidate = {"callee": callee, "caller": scope.caller, "depth": HELPER_DEPTH}
    if candidate not in scope.context.deep_chains:
        scope.context.deep_chains.append(candidate)


def routing_depth_rows(context: TreeContext, catalog: Catalog) -> list[dict[str, Any]]:
    """The run's `routing_depth` question: ONE row, or none. An `open_questions` row is
    identified by `(protocol, method, path, question)` (`open_question_identity`), and
    this row's method and path are NULL on purpose — both genuinely unread, the verb may
    be on any route or none — so every deep chain of the run shares one identity. Two
    rows there would render as two lines a verdict cannot tell apart, the defect
    `service_identity._merged` was written for; so, as there, every chain is one
    candidate of one row, sorted (NFR-1), and the evidence names every caller that gave
    up."""
    if not context.deep_chains:
        return []
    ordered = sorted(
        context.deep_chains, key=lambda c: json.dumps(c, sort_keys=True, separators=(",", ":"))
    )
    return [
        {
            "protocol": catalog.protocol,
            "method": None,
            "path": None,
            "question": ROUTING_DEPTH,
            "candidates": json.dumps(ordered, sort_keys=True, separators=(",", ":")),
            "evidence": "; and ".join(sorted({str(c["caller"]) for c in ordered})),
        }
    ]


def _verb_routes(site: dict[str, Any], rule: dict[str, Any], scope: Scope) -> list[Route]:
    """A route-declaring verb's routes: its own constraints with its handler
    attached — NULL for `handler: none`, a route served with no handler method
    (spec §6) — and, when the rule extends its receiver, the routes of the
    chain to its left in front of them: a builder verb declares its own route
    AND carries the chain onward, so the routes to its left are as much its
    tree as its own (spec §4)."""
    handler = (
        None
        if rule.get("handler") == "none"
        else handler_of(
            site["arguments"], frozenset({rule["handler_arg"]}), scope.context.method_symbols
        )
    )
    own = [
        replace(_served(constraint), handler=handler)
        for constraint in verb_constraints(site, rule, scope)
    ]
    if rule.get("extends_receiver"):
        # The chain's routes and this verb's own are all registered on whatever the
        # chain's HEAD sits on: where the body's rule named the origin parameter and
        # the head is not it, every one of them is a route on another builder (spec
        # §13 case 6), so the poison lands on each — never one row beside them.
        head = chain_head_on_the_origin(site, scope)
        return [merged_route(head, route) for route in (*_chained_routes(site, scope), *own)]
    # A verb that carries no chain is its own chain's head: a DSL's `GET("/x") { }`
    # registers on whatever it was called on, so where the body's rule named the
    # origin parameter, the verb must sit on it (spec §12 word 1) — and where it
    # does not, its OWN row is the wrong one, so the poison lands on it.
    head = head_on_the_origin(site, scope)
    return [merged_route(head, route) for route in own]


def _terminal_routes(site: dict[str, Any], rule: dict[str, Any], scope: Scope) -> list[Route]:
    """A terminal's routes (spec §12 word 4): its receiver chain folded as
    constraints, one branch per `or()` the chain opened, each merged with the
    terminal's own — the verb, path or predicate positions its rule declares,
    or, for a rule declaring none, nothing at all. The handler is the rule's
    answer exactly as a verb's is: the argument at `handler_arg`, or NULL for
    `handler: none`. A route that folded no path part is a catch-all ONLY where
    the catalog's addresses are URLs this module serves: the any-path pattern
    is what a served route with no path constraint is (spec §7 case 3), applied
    once, after the merge, so the chain's `path` and the terminal's own are
    one address before the pattern is considered. An outbound catalog serves
    nothing, so a route that read no path there has no address to publish and
    the path is poisoned instead. No shipped outbound combinator catalog
    exists; the branch is pinned hand-built so the gate is stated rather than
    assumed."""
    handler = (
        None
        if rule.get("handler") == "none"
        else handler_of(
            site["arguments"], frozenset({rule["handler_arg"]}), scope.context.method_symbols
        )
    )
    routes = [
        merged_route(branch, own)
        for branch in chained_constraints(site, scope)
        for own in verb_constraints(site, rule, scope)
    ]
    if scope.context.serves_urls:
        routes = [_served(route) for route in routes]
    else:
        routes = [
            route if route.path_parts else merged_route(route, Route(poisons=(PATH,)))
            for route in routes
        ]
    return [replace(route, handler=handler) for route in routes]


def _served(route: Route) -> Route:
    """A route that is about to become a row and folded NO path part without
    its path being poisoned is a catch-all — a verb with only a handler, a
    media-only predicate — and it serves EVERY path: the framework's any-path
    pattern is its address (spec §7 case 3 as ruled). Contributed HERE, by the
    route that read no path, so a prefix over it composes as `/api/**` rather
    than `/api` — `merged_route` puts the prefix in front of whatever the route
    carries, and by the time `_path_of` runs the prefix is already folded in.
    Anything with a path part, or a poisoned path, is returned as it is."""
    if route.path_parts or PATH in route.poisons:
        return route
    return replace(route, path_parts=(ANY_PATH,))


def _argument_routes(argument: dict[str, Any] | None, scope: Scope) -> list[Route]:
    """A routing-position argument's own routes — or, where its producing call
    declares only constraints, those constraints, for the caller to attach its
    handler to. Nothing readable at all poisons the whole identity: this is
    the cross-method `RouterFunction` reference (the walk is per-method by
    design, checkpoint (1a) shows the facts would support following it), and
    spec §1c requires one unresolved row for it rather than silence."""
    if argument is None:
        return [Route(poisons=IDENTITY_POISON)]
    producing = producing_site(argument.get("source"), scope)
    if producing is not None:
        folded = routes_of(producing, scope) or constraints_of(producing, scope)
        if folded:
            return folded
    return [Route(poisons=IDENTITY_POISON)]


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
        argument = _arg_at(arguments, position)
        if argument is None or argument.get("kind") != "lambda":
            continue
        symbol = argument.get("symbol")
        found = method_symbols.get(str(symbol)) if symbol is not None else None
        if found is not None:
            return found
    return None
