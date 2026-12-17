"""Decides which rule claims a call."""

from dataclasses import replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.effective_calls import effective_call_sites
from sextant.application.resolve.engines.combinator.model import (
    IDENTITY_POISON,
    Continuation,
    Route,
    Scope,
    TreeContext,
)
from sextant.application.resolve.shapes.arguments import arg_at
from sextant.application.resolve.shapes.inbound_routes import path_join_of
from sextant.application.resolve.shapes.member_values import member_table
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.domain.paths import serves_urls
from sextant.domain.symbols import bare_descriptor, descriptor_parameter_types

# The dispatch form of a call that has no receiver (D00 §5's `invoke_kind`): the
# one form the origin check of spec §12 word 1 has nothing to read on.
_STATIC = "static"


def context_of(workspace: Workspace, catalog: Catalog) -> TreeContext:
    matches = catalog.matches
    raw_entries = matches.get("entries", [])
    entries = tuple(
        {**entry, "owner": catalog_symbol(entry["owner"])}
        for entry in raw_entries
        if "body_arg" not in entry
    )
    body_entries = tuple(
        {**entry, "owner": catalog_symbol(entry["owner"])}
        for entry in raw_entries
        if "body_arg" in entry
    )
    vocabulary = matches.get("vocabulary", {})
    media_values = vocabulary.get("media_values", {})
    composers: dict[tuple[str, str], str] = {}
    for role, declared in vocabulary.get("composers", {}).items():
        for rule in declared:
            composers[(catalog_symbol(rule["owner"]), rule["method"])] = role
    chain_composers: dict[tuple[str, str], str] = {}
    for role, declared in vocabulary.get("chain_composers", {}).items():
        for rule in declared:
            chain_composers[(catalog_symbol(rule["owner"]), rule["method"])] = role
    # Parsed once, as every other call-site engine does, for the same reason:
    # `call_sites` hands back `arguments` decoded (`_DECODED_COLUMNS`), and every
    # fold (`routes.py`, `constraints.py`) reads that list.
    call_sites: list[dict[str, Any]] = effective_call_sites(workspace)
    by_caller: dict[str, list[dict[str, Any]]] = {}
    for site in call_sites:
        by_caller.setdefault(str(site["caller"]), []).append(site)
    # A body-linked entry's own `lambda` argument names its body BARE (D00
    # §5a), while a `call_sites` row's `caller` carries the module coordinates,
    # so the jump joins on the bare form — the same key `method_symbols` below
    # is built on, for the same reason. One module is scanned at a time today;
    # two modules declaring the identical bare descriptor collide here, and
    # `setdefault` makes the first read win rather than the last, so the answer
    # does not depend on which module the loader happened to reach second
    # (NFR-1, Task 7's own first-writer precedent).
    by_bare_caller: dict[str, list[dict[str, Any]]] = {}
    for caller, sites in by_caller.items():
        by_bare_caller.setdefault(bare_descriptor(caller), sites)
    method_symbols: dict[str, str] = {}
    for row in workspace.query("method_symbols"):
        method_symbols.setdefault(bare_descriptor(str(row["symbol"])), str(row["symbol"]))
    verbs = _rules_of(vocabulary.get("verbs", []))
    prefixes = _rules_of(vocabulary.get("prefixes", []))
    origins = _rules_of(matches.get("origins", []))
    request_requirements = _rules_of(vocabulary.get("request_requirement", []))
    context = TreeContext(
        entries=entries,
        body_entries=body_entries,
        verbs=verbs,
        prefixes=prefixes,
        verb_names=frozenset((rule["owner"], rule["method"]) for rule in verbs),
        prefix_names=frozenset((rule["owner"], rule["method"]) for rule in prefixes),
        media=_by_owner_method(vocabulary.get("media", [])),
        # A LIST or a scalar (§3.1): the enum carrying the wire values may be
        # reachable under more than one name. `media_owners` plural for the same
        # reason as every other widened owner — a stale `==` must not compile.
        media_owners=(
            catalog_symbols(media_values["owner"], f"{catalog.source}: media_values.owner")
            if "owner" in media_values
            else None
        ),
        media_values=dict(media_values.get("values", {})),
        media_getters=member_table(media_values.get("getters", {})),
        verb_getters=member_table(vocabulary.get("verb_values", {}).get("getters", {})),
        verb_fields=member_table(vocabulary.get("verb_values", {}).get("fields", {})),
        all_methods=tuple(str(verb) for verb in matches.get("all_methods", [])),
        request_requirements=request_requirements,
        requirement_names=frozenset(
            (rule["owner"], rule["method"]) for rule in request_requirements
        ),
        composers=composers,
        chain_composers=chain_composers,
        negators=frozenset(
            (catalog_symbol(rule["owner"]), rule["method"])
            for rule in vocabulary.get("negators", [])
        ),
        continuations=_continuations_of(matches.get("continuations", [])),
        origins=origins,
        origin_names=frozenset((rule["owner"], rule["method"]) for rule in origins),
        path_join=path_join_of(catalog),
        serves_urls=serves_urls(catalog.protocol, catalog.direction),
        continuation_handlers=frozenset(
            entry["handler_arg"] for entry in entries if "handler_arg" in entry
        ),
        by_caller=by_caller,
        by_bare_caller=by_bare_caller,
        method_symbols=method_symbols,
        linked_bodies=frozenset(),
        deep_chains=[],
    )
    # Read off the call sites the catalog claims, so the matchers above decide
    # which calls link a body — the same matchers the fold jumps through.
    return replace(context, linked_bodies=_linked_bodies(call_sites, context))


def _linked_bodies(call_sites: list[dict[str, Any]], context: TreeContext) -> frozenset[str]:
    """The bare symbol of every `lambda`-kind argument at a linking position: a
    body-linked entry's `body_arg`, a prefix rule's `body_arg`, a nest-shaped
    continuation's `subtree_arg`. Only a LINKING call names a body; a lambda
    handed to a method the catalog does not claim is a method like any other,
    and the root scan reaches it as before."""
    bodies: set[str] = set()
    for site in call_sites:
        positions: list[int] = []
        entry = matching_body_entry(site, context)
        if entry is not None:
            positions.append(entry["body_arg"])
        if (str(site["owner"]), str(site["name"])) in context.prefix_names:
            rule = matching_rule(site, context.prefixes)
            if rule is not None and "body_arg" in rule:
                positions.append(rule["body_arg"])
        continuation = matching_continuation(site, context)
        if continuation is not None and continuation.subtree_arg is not None:
            positions.append(continuation.subtree_arg)
        for position in positions:
            argument = arg_at(site["arguments"], position)
            if argument is not None and argument.get("kind") == "lambda":
                symbol = argument.get("symbol")
                if symbol is not None:
                    bodies.add(str(symbol))
    return frozenset(bodies)


def _continuations_of(declared: list[Any]) -> tuple[Continuation, ...]:
    """`continuations`' two forms, normalized to one: a plain method name is
    the owner-free continuation, a mapping carries the same `name` plus
    whichever of `owner`/`path_arg`/`subtree_arg`/`pass_through` the catalog
    declared. Only ever called on entries `validate_matches` already passed."""
    return tuple(
        Continuation(name=entry, owner=None, path_arg=None, subtree_arg=None, pass_through=False)
        if isinstance(entry, str)
        else Continuation(
            name=entry["name"],
            owner=catalog_symbol(entry["owner"]) if "owner" in entry else None,
            path_arg=entry.get("path_arg"),
            subtree_arg=entry.get("subtree_arg"),
            pass_through=bool(entry.get("pass_through", False)),
            request_requirement=entry.get("request_requirement"),
        )
        for entry in declared
    )


def _by_owner_method(rules: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(catalog_symbol(rule["owner"]), rule["method"]): rule for rule in rules}


def _rules_of(rules: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """A list, not a dict keyed on (owner, name) — the shape `single_call` moved to
    for the same reason (its `methods` block, Task 6): a dict lets a second rule for
    the same name silently overwrite the first, and a builder declares four `GET`s."""
    return tuple({**rule, "owner": catalog_symbol(rule["owner"])} for rule in rules)


def matching_rule(site: dict[str, Any], rules: tuple[dict[str, Any], ...]) -> dict[str, Any] | None:
    """The one rule that accepts this call: owner and name equal, `arity` equal where
    the rule declares one, and every position in `arg_types` carrying that type in
    the call's own erased descriptor. Positions a rule does not type are unconstrained.
    At most one rule can accept a call — `_validate_overloads` refused any catalog
    where two could — so the first found is the only one."""
    owner, name = str(site["owner"]), str(site["name"])
    arguments = site["arguments"]
    types: tuple[str, ...] | None = None
    for rule in rules:
        if rule["owner"] != owner or rule["method"] != name:
            continue
        if rule.get("arity") not in (None, len(arguments)):
            continue
        wanted: dict[int, str] = rule.get("arg_types") or {}
        if wanted:
            if types is None:
                types = descriptor_parameter_types(str(site["descriptor"]))
            if any(
                position >= len(types) or types[position] != typed
                for position, typed in wanted.items()
            ):
                continue
        return rule
    return None


def scope_of(sites: list[dict[str, Any]], context: TreeContext) -> Scope:
    by_result: dict[int, dict[str, Any]] = {}
    consumed: list[int] = []
    for site in sites:
        result = site["result"]
        if result is not None:
            by_result.setdefault(result, site)
        # Only a call the catalog's own vocabulary claims can consume a
        # routing value. A value merely *observed* by something else — logged,
        # compared, handed to a `requireNonNull` the compiler inserted beside
        # every bound method reference (2E checkpoint (1a), ruling 5) — is not
        # part of anyone's tree, and counting it would silence the root that
        # produced it.
        if not claimed(site, context):
            continue
        consumed.extend(
            int(argument["source"])
            for argument in site["arguments"]
            if argument.get("source") is not None
        )
        receiver = site["receiver"]
        # A composer's or continuation's receiver IS the expression it
        # extends, so that expression is not a tree of its own either.
        if receiver is not None and _extends_a_receiver(site, context):
            consumed.append(int(receiver))
    return Scope(
        context=context,
        sites=tuple(sites),
        by_result=by_result,
        consumed=frozenset(consumed),
    )


def claimed(site: dict[str, Any], context: TreeContext) -> bool:
    """Whether any declared rule claims this call at all — including an
    owner-free continuation, which never roots but is genuinely part of the
    tree it extends, so the routing value it takes as its receiver is really
    consumed; and a declared origin, which declares nothing and is never a
    root, but is the head of a chain and so part of that chain's tree."""
    key = (str(site["owner"]), str(site["name"]))
    return (
        key in context.verb_names
        or key in context.prefix_names
        or key in context.media
        or key in context.requirement_names
        or key in context.composers
        or key in context.chain_composers
        or key in context.negators
        or key in context.origin_names
        or matching_entry(site, context) is not None
        or matching_body_entry(site, context) is not None
        or matching_continuation(site, context) is not None
    )


def _extends_a_receiver(site: dict[str, Any], context: TreeContext) -> bool:
    """Whether this call's receiver is the expression it extends — a composer,
    a continuation, or a verb/prefix rule declaring `extends_receiver` (a
    builder verb, spec §4). The receiver of such a call is consumed by it, so
    the call producing that receiver is not a tree of its own: without this,
    every verb of a builder body would root beside the chain that already
    folds it, and derive its route a second time. A chain-form composer, a
    negator and a terminal all extend the receiver chain they are written on
    (spec §12 word 4) — the terminal folds that whole chain as its route, and
    the calls before it must not be reached as trees of their own."""
    key = (str(site["owner"]), str(site["name"]))
    if (
        key in context.composers
        or key in context.chain_composers
        or key in context.negators
        or matching_continuation(site, context) is not None
    ):
        return True
    if key in context.verb_names:
        rule = matching_rule(site, context.verbs)
    elif key in context.prefix_names:
        rule = matching_rule(site, context.prefixes)
    else:
        return False
    return rule is not None and bool(rule.get("extends_receiver") or rule.get("terminal"))


def matching_continuation(site: dict[str, Any], context: TreeContext) -> Continuation | None:
    """The one declared continuation matching this call, or None — `fluent`'s
    own `matching_step` rule verbatim: the name must match, and an entry's
    `owner`, where it declares one, narrows it to that type.
    `validate_matches` already refused a catalog where two entries could match
    the same call, so at most one ever applies."""
    name = str(site["name"])
    return next(
        (
            continuation
            for continuation in context.continuations
            if continuation.name == name and continuation.owner in (None, site["owner"])
        ),
        None,
    )


def is_root_candidate(site: dict[str, Any], scope: Scope) -> bool:
    """Whether this call could start a tree: an entry of either shape, an
    OWNER-DECLARING continuation (which roots the chain it ends —
    `route(...).and(...)` is rooted at the `and`, since the `route` is consumed
    as its receiver), or a receiver-extending verb whose receiver a call in
    THIS method produced — the statement form of a builder (spec §4 as ruled):
    the builder is mutable and every method returns it, so `b.GET("/a", h);
    b.POST("/b", h); return b.build();` leaves each verb's own result consumed
    by nothing, and each roots and derives its route where before only
    `build()` rooted and derived nothing. In the chained form every
    intermediate verb's result IS consumed, so the root scan skips it and
    `build()` alone roots, unchanged. A receiver-extending PREFIX (the
    builder's `path`/`nest`) is a candidate on the same terms.

    A vocabulary call inside a BODY is deliberately NOT a candidate. That is
    the whole of checkpoint F4: bodies hold nothing but vocabulary calls, and
    treating a method as a root because it merely contains one derives every
    nested route a second time, unprefixed. A body's chain sits on the body's
    own parameter: its head carries `receiver_parameter` and no producing
    call — and a body chains its verbs too (`b.GET(…).DELETE(…)`, the second
    verb's receiver a call in the same method), so the test is on the chain's
    HEAD, not on the verb's own receiver. `_body_routes` alone folds them.
    That head test covers the verbs and prefixes a body's builder parameter
    carries; a body holding a chain of its OWN (a Supplier body's `route()…
    build()`, an `add(router)` on the body's parameter) passes it, and `run`
    is what keeps such a body out of the root scan altogether
    (`linked_bodies`).

    Nor is an owner-free continuation. Matching a bare method name against
    every owner is `fluent`'s steps discipline — right for REACHING a step
    inside a chain that is already known to be this catalog's, wrong for
    deciding a chain is this catalog's in the first place. A lone `and` on some
    unrelated type would otherwise be rooted and derive a row for a router
    nobody wrote.
    """
    context = scope.context
    continuation = matching_continuation(site, context)
    return (
        matching_entry(site, context) is not None
        or matching_body_entry(site, context) is not None
        or (continuation is not None and continuation.owner is not None)
        or _is_statement_verb_or_prefix(site, scope)
    )


def _is_statement_verb_or_prefix(site: dict[str, Any], scope: Scope) -> bool:
    """A receiver-extending verb OR prefix rule accepting this call — a builder's
    `path`/`nest` are prefixes and are written as statements exactly as its verbs
    are — whose receiver a call in this same method produced (never itself), and
    whose chain does not begin on one of this method's own parameters: that
    head is a builder body's, and the body walk folds it (checkpoint F4)."""
    key = (str(site["owner"]), str(site["name"]))
    if key in scope.context.verb_names:
        rule = matching_rule(site, scope.context.verbs)
    elif key in scope.context.prefix_names:
        rule = matching_rule(site, scope.context.prefixes)
    else:
        return False
    if rule is None or not rule.get("extends_receiver"):
        return False
    extended = producing_site(site["receiver"], scope, exclude=site)
    return extended is not None and _chain_head(extended, scope).get("receiver_parameter") is None


def _chain_head(site: dict[str, Any], scope: Scope) -> dict[str, Any]:
    """The first call of the receiver chain `site` ends — the one whose receiver
    no call in this method produced."""
    while (previous := producing_site(site["receiver"], scope, exclude=site)) is not None:
        site = previous
    return site


def matching_entry(site: dict[str, Any], context: TreeContext) -> dict[str, Any] | None:
    return next(
        (
            entry
            for entry in context.entries
            if site["owner"] == entry["owner"] and site["name"] in entry["methods"]
        ),
        None,
    )


def matching_body_entry(site: dict[str, Any], context: TreeContext) -> dict[str, Any] | None:
    """The one body-linked entry accepting this call — owner, name, and `arity`/
    `arg_types` where the entry declares them, through the same matcher a verb or a
    prefix rule goes through (spec §3). Two overloads of one name linking their body
    at different positions were the case owner-and-name alone got wrong: the first
    entry claimed both, and the other overload's body was read at a position it does
    not have. `_linked_bodies` asks this same question, so a body linked by either
    overload stays out of the root scan."""
    return matching_rule(site, context.body_entries)


def falls_to_media(site: dict[str, Any], context: TreeContext) -> bool:
    """Whether a call on a name BOTH a verb rule and a media rule read is the media
    rule's to fold (spec 2026-09-21 §7a): the verb rules accept none of its overloads.
    `accept(MediaType, Function1)` declares a route and is a verb rule at arity 2;
    `accept(MediaType...)` is the predicate factory the media rule reads, arity 1 —
    and without this the factory would meet the G-13 poison instead of the media
    rule, on every route it guards. Only a name the media vocabulary reads falls
    through; on any other name an unaccepted overload is still the one unresolved
    row spec §3 demands."""
    key = (str(site["owner"]), str(site["name"]))
    return key in context.media and matching_rule(site, context.verbs) is None


def declares_a_route(rule: dict[str, Any]) -> bool:
    """Whether a verb rule declares a whole route on its own — it names where
    the handler sits, or says there is none — rather than a bare predicate."""
    return "handler_arg" in rule or rule.get("handler") == "none"


def is_the_origin(argument: dict[str, Any], scope: Scope) -> bool:
    """Whether this argument IS the body's origin parameter — the one test
    `receiver_argument_is_the_origin` makes, on an argument a helper call
    hands on rather than one a rule named."""
    return bool(
        argument.get("kind") == "parameter" and argument.get("value") == scope.origin_parameter
    )


def head_on_the_origin(site: dict[str, Any], scope: Scope) -> Route:
    """Spec §12 word 1, on the HEAD of a chain — the call whose receiver no call
    in this method produced. The body's chain starts on the lambda's own
    parameter, and the rule said which one (`Scope.origin_parameter`): a head
    on that parameter is clean, and the empty route returned folds into
    anything as nothing; any other head — a field, another parameter, a value
    the extractor could not follow — is not the origin, and the identity
    poison returned says so wherever the caller folds it. A body linked
    without the word has no origin to check against and keeps the permissive
    reading. A STATIC call has no receiver at all, so there is nothing to hold
    to the origin; the static form names its route through `receiver_arg`
    instead (word 2)."""
    origin = scope.origin_parameter
    if origin is None or site["invoke_kind"] == _STATIC:
        return Route()
    if site["receiver"] is None and site.get("receiver_parameter") == origin:
        return Route()
    return Route(poisons=IDENTITY_POISON)


def chain_head_on_the_origin(site: dict[str, Any], scope: Scope) -> Route:
    """`head_on_the_origin` for a call that EXTENDS its receiver: the head is
    the first call of the chain this one ends (`_chain_head`, which follows
    receivers through pass-throughs and verbs alike), and the answer is folded
    into every route the chain yields — a verb's own, the chain's, a nested
    body's under this prefix — because all of them are registered on whatever
    that head sits on (spec §13 case 6). Only inside a body whose rule named
    the origin: at root level there is no origin, the empty route is returned,
    and the §4b rule — an unread head costs the routes to its LEFT as one row,
    the rest derive — stands exactly as it was."""
    if scope.origin_parameter is None:
        return Route()
    return head_on_the_origin(_chain_head(site, scope), scope)


def receiver_argument_is_the_origin(
    site: dict[str, Any], rule: dict[str, Any], scope: Scope
) -> bool:
    """`receiver_arg` (spec §12 word 2): the argument at that position must be
    the enclosing body's origin parameter — the extension receiver the framework
    handed the block — or the route is not under this body's prefix at all."""
    if "receiver_arg" not in rule:
        return True
    argument = arg_at(site["arguments"], rule["receiver_arg"])
    return (
        argument is not None
        and argument.get("kind") == "parameter"
        and scope.origin_parameter is not None
        and argument.get("value") == scope.origin_parameter
    )


def producing_site(
    value_id: Any, scope: Scope, exclude: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The call in this same method whose `result` is `value_id` (D00 §5's ids
    are meaningless across methods). `exclude` keeps a call that reports its
    own receiver back as its result from folding into itself — the same
    self-link guard `fluent`'s walk keeps."""
    if value_id is None:
        return None
    site = scope.by_result.get(int(value_id))
    return None if site is exclude else site
