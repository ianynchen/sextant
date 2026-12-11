"""Holds the records the walk passes around."""

from dataclasses import dataclass
from typing import Any

# The two endpoint columns a failed read can poison. Both are wire identity,
# so poisoning either drops the row's own `resolution` (checkpoint ruling I1,
# shared with `single_call`/`fluent`) — unlike the media columns, which are
# carried data and go NULL on their own without touching resolution.
_METHOD = "method"
_PATH = "path"
_IDENTITY_POISON = (_METHOD, _PATH)

# The address of a route that constrains no path at all — the framework's
# any-path pattern, which is what a catch-all serves (spec §7 case 3).
_ANY_PATH = "/**"

# `follow_calls`' one value (spec 2026-09-19 §4a): a body-linking rule declaring it
# follows every module-local call in the body it links, origin or none. Named so a
# misspelling is refused at load rather than read as absent — which would leave the
# thread-local builder's helpers silently unfollowed, the outcome the word prevents.
_FOLLOW_ALL = "all"
# `verb: none` (spec 2026-10-26 §3g item 5): a verb rule whose route carries NO verb — a
# WebSocket route — as opposed to `verb: null`, a rule that names none of its own and takes
# what its predicate or scope supplies. Named so the two are never confused in the fold.
_NO_VERB = "none"
# How many helper calls deep a walk follows before it stops and asks (§4a): a bound,
# not a budget — the frameworks' own documented structures nest three or four deep,
# and a chain this long is where a walk that never returns is stopped. Exhausting it
# files a `routing_depth` question and never a row (A2).
_HELPER_DEPTH = 16
_ROUTING_DEPTH = "routing_depth"


@dataclass(frozen=True)
class _Route:
    """One route, or one partially folded constraint set on the way to one —
    the same shape either way, because a fold is exactly the merging of
    constraint sets until a handler is attached.

    `path_parts` are concatenated verbatim, outermost prefix first: the
    catalog's own declared literals, never re-punctuated, so a router whose
    prefixes do not start with a separator reads back exactly as written.
    `consumes`/`produces` are sorted, distinct tuples. `poisons` names the
    identity columns whose read failed — a non-empty `poisons` is what makes
    the row unresolved.
    """

    verb: str | None = None
    path_parts: tuple[str, ...] = ()
    consumes: tuple[str, ...] = ()
    produces: tuple[str, ...] = ()
    handler: str | None = None
    poisons: tuple[str, ...] = ()
    # What the routing tree demands of a request before this route serves it (spec
    # 2026-09-19 §4d): a header, query parameter or cookie a selector or predicate names.
    # Inherited down scopes as a path prefix is, in declaration order and distinct, and
    # written per emitted row to the `route_requirements` stash (`run`) — never part of
    # the route's identity, so two routes differing only here are still one address.
    requirements: tuple["_Requirement", ...] = ()
    # The protocol the declaring verb rule names (spec 2026-10-26 §3b), None for the
    # catalog's own: a WebSocket or SSE route folds through the same prefixes as an HTTP
    # one and differs from it in this column of its row alone.
    protocol: str | None = None
    # A route from a `verb: none` rule: its rows carry no verb, so a scope's verb is never
    # merged into it and `all_methods` never fans it out.
    verbless: bool = False
    # The verb the framework registers a VERBLESS route under, where it registers one (the
    # rule's `registered_verb`): what the route agrees or disagrees with a scope's verb by
    # (`_verbs_disagree`), never a column of its row. None: a verbless route no scope's
    # verb can disagree with.
    registered_verb: str | None = None


@dataclass(frozen=True)
class _Requirement:
    """One request requirement a route carries (spec 2026-09-19 §4d, §5a): what the
    FRAMEWORK'S ROUTING TREE enforces, never what a handler does with the value. `kind`
    is `header`/`query`/`cookie`/`param`; `requirement` is `required` (the tree refuses a
    request without it), `optional` (it serves one without it) or `absent`; `name` and
    `value` are the literals the declaring call was handed, `name` NULL and the row
    `unresolved` where the name was not a literal — "this route demands a header it does
    not name" is a different statement from "demands none" (§5a). `evidence` is the
    D00 §4 value every metadata row this system writes carries (`compiler`)."""

    kind: str
    name: str | None
    value: str | None
    requirement: str
    resolution: str
    evidence: str


@dataclass(frozen=True)
class _Continuation:
    """One declared continuation. `owner` is None for the owner-free form,
    which matches any owner and never roots (see the module docstring's
    Rooting note). `path_arg`/`subtree_arg` are both set or both None: together
    they make the continuation nest-shaped — it folds the router at
    `subtree_arg` under the prefix at `path_arg`, instead of reading a
    predicate and a handler. `pass_through` is the third shape: the chain
    carried on and no argument read at all (spec §4b), which never combines
    with the nest-shaped pair."""

    name: str
    owner: str | None
    path_arg: int | None
    subtree_arg: int | None
    pass_through: bool
    # A pass-through that READS one thing after all — not a route, a REQUIREMENT (spec
    # 2026-09-19 §5c): a header/query/cookie predicate that narrows who is served and
    # says so on the row's metadata. The declared `{kind, name_arg, value_arg?,
    # requirement}` mapping, folded where the chain is folded as constraints
    # (`_chained_constraints`); None on every other continuation.
    request_requirement: dict[str, Any] | None = None


@dataclass(frozen=True)
class _TreeContext:
    """Everything every tree in the run shares — the catalog's own vocabulary,
    already converted to the symbol forms the facts are keyed on, plus the two
    cross-method indexes (bodies by their bare caller descriptor, method
    symbols by their bare descriptor) a fold reaches for."""

    entries: tuple[dict[str, Any], ...]
    body_entries: tuple[dict[str, Any], ...]
    verbs: tuple[dict[str, Any], ...]
    prefixes: tuple[dict[str, Any], ...]
    # Every (owner, name) any verb or prefix rule names — what makes a call CLAIMED
    # even when no overload rule accepts it (spec §3's G-13 guard).
    verb_names: frozenset[tuple[str, str]]
    prefix_names: frozenset[tuple[str, str]]
    media: dict[tuple[str, str], dict[str, Any]]
    media_owners: tuple[str, ...] | None
    media_values: dict[str, str]
    # The GETTER forms of the two value tables (spec 2026-09-19 §4b): a constant read
    # through a getter on a companion or nested object reaches a call site as the RESULT
    # of a call — `{kind: unresolved, source: <the getter's result>}`, never an `enum` —
    # so the value is keyed on the getter call's own `(owner, name)`, which
    # `_producing_site` reaches through `source`. `media_values.getters` and
    # `verb_values.getters`, owners converted as every rule owner is.
    media_getters: dict[tuple[str, str], str]
    verb_getters: dict[tuple[str, str], str]
    # The STATIC-FIELD form of the verb table (spec 2026-10-26 §3a): Ktor 3.x compiles
    # `HttpMethod.Get` to a `getstatic`, so the verb arrives as a `field`-kind argument
    # carrying the field's symbol, keyed on its `(owner, field name)`.
    # `verb_values.fields`, converted as the getters are.
    verb_fields: dict[tuple[str, str], str]
    # `matches.all_methods` (spec 2026-09-19 §4c): the verbs a RESOLVED route that read no
    # verb at all fans out to, one row each — the framework's own default-methods list,
    # measured. Empty where the catalog declares none, and such a route then publishes
    # `method` NULL, resolved, exactly as before the word existed.
    all_methods: tuple[str, ...]
    # `vocabulary.request_requirement` (spec 2026-09-19 §5c): the predicate factories
    # that contribute a request requirement and nothing else — the same rule shape a
    # verb takes (`arity`/`arg_types` tell overloads apart), matched by
    # `_matching_rule`; `requirement_names` is the claimed set, as `verb_names` is.
    request_requirements: tuple[dict[str, Any], ...]
    requirement_names: frozenset[tuple[str, str]]
    composers: dict[tuple[str, str], str]
    # The chain-form composers and the negators (spec §12 words 3–4): `and()`/`or()`
    # written on the RECEIVER chain a terminal folds, keyed exactly as `composers`
    # are, and the calls whose presence anywhere in that chain makes the route
    # unreadable — `not(fn)`, `negate()`.
    chain_composers: dict[tuple[str, str], str]
    negators: frozenset[tuple[str, str]]
    continuations: tuple[_Continuation, ...]
    # The rules a chain may START at without poisoning (spec §4b) — the argument-
    # less builder factory, and nothing else either shipped catalog names. Rules,
    # not names: the factory shares its name with the two-argument route form, and
    # `arity: 0` is what tells them apart (spec §3). `origin_names` is the claimed
    # set, as `verb_names` is for verbs.
    origins: tuple[dict[str, Any], ...]
    origin_names: frozenset[tuple[str, str]]
    # `matches.path_join`: None for verbatim concatenation, `leading_slash` for the
    # framework-side normalisation `_literal_path` applies to every literal read.
    path_join: str | None
    # Whether the catalog's addresses are URLs this module SERVES (`serves_urls`,
    # ruling R8) — what decides whether a terminal route that read no path is the
    # any-path pattern or an unreadable address (`_terminal_routes`).
    serves_urls: bool
    # The handler positions a PLAIN continuation reads. A plain continuation is
    # the same declaration shape as an argument-rooted entry, only reached
    # through a chain rather than written on its own, so it reuses those
    # entries' declared positions rather than needing a second declaration of
    # the same fact. A continuation that carries no argument at any of them — a
    # router-composing `and(other)` — simply reads no handler. A nest-shaped
    # continuation never consults these at all: its second argument is a whole
    # router, and skipping it as a handler slot would drop that router's routes
    # on the floor while emitting a handler-less row in their place.
    continuation_handlers: frozenset[int]
    by_caller: dict[str, list[dict[str, Any]]]
    by_bare_caller: dict[str, list[dict[str, Any]]]
    method_symbols: dict[str, str]
    # The bare symbol of every method some LINKING call names as its body — a
    # body-linked entry's or a prefix rule's `body_arg`, a nest-shaped
    # continuation's `subtree_arg`. The root scan skips these methods whole: a
    # body is folded exactly once, by whichever root reaches the call that
    # links it, and is never scanned for roots of its own. The chain-head test
    # in `_is_root_candidate` protects only receiver-extending verbs and
    # prefixes; a Supplier body holds a whole chain whose `build()` — an
    # owner-declaring continuation — nothing in the body consumes, and an
    # `add(router)` inside a Consumer body is the same shape. Both rooted and
    # derived their route a second time, bare, with the lambda as `caller`
    # (A1 final review, I-1).
    linked_bodies: frozenset[str]
    # The helper chains the run gave up on — one `{callee, caller, depth}` per chain past
    # `_HELPER_DEPTH` (spec 2026-09-19 §4a) — the one mutable thing here, because a chain
    # is found where the walk gives up and the ONE `routing_depth` row they become is
    # written by `run`, after the rows. Shared by every tree in the run, which is what
    # this context is.
    deep_chains: list[dict[str, Any]]


@dataclass(frozen=True)
class _Scope:
    """One method's own routing calls. Value ids are meaningless across
    methods (D00 §5), so `by_result` and `consumed` are rebuilt per method —
    including for each body a body-linked entry jumps into, which is a method
    in its own right."""

    context: _TreeContext
    sites: tuple[dict[str, Any], ...]
    by_result: dict[int, dict[str, Any]]
    consumed: frozenset[int]
    # Which of this method's parameters a route-declaring call must sit on — set
    # only for a BODY whose linking rule declares `origin_param`, resolved through
    # `captures + k` (spec §10, §12 word 1). None everywhere else: a root method
    # has no origin, and a body linked without the word keeps the permissive
    # reading, where a null receiver is taken to be the body's own parameter.
    origin_parameter: int | None = None
    # The containing method of the tree's ROOT — every row's `caller`, and the evidence
    # a `routing_depth` question names. Set by `run` and carried into every body and
    # helper the tree reaches.
    caller: str | None = None
    # Spec 2026-09-19 §4a's three words for helper following. `follow_all`: the linking
    # rule declared `follow_calls: all`, so a body with NO origin follows module-local
    # calls too (`_helper_routes`). `visited`: the `(callee, origin index)` pairs on the
    # path from the root to here, so a helper calling itself — or two calling each other
    # — is entered once. `depth`: how many helper calls deep this scope is; at
    # `_HELPER_DEPTH` the walk asks instead of following.
    follow_all: bool = False
    visited: frozenset[tuple[str, int | None]] = frozenset()
    depth: int = 0


def _merged(left: _Route, right: _Route) -> _Route:
    """Two constraint sets folded into one, `left` outermost: paths
    concatenate in declaration order, media unions, and the first handler
    declared wins.

    Two DIFFERENT verbs poison the verb rather than picking one. A request
    carries exactly one verb, so two of them inside a single `and` chain is a
    constraint no route can satisfy — reporting either would be a guess
    presented as fact, and reporting the row's identity as fully known would
    be worse. Two EQUAL verbs are that one verb (spec §4 as ruled): a
    handler-less `resource(GET("/favicon.ico"), r)` folds its rule's `GET`
    against the predicate's, and `GET` and `GET` is `GET`. (`or` never reaches
    here: its branches stay separate routes, which is precisely how two verbs
    on one path are expressed.)

    A VERBLESS route (`verb: none`, spec 2026-10-26 §3b) keeps `method` NULL: the
    other side's verb is never its own. Where the framework registers it under a verb
    (`registered_verb`), that verb meets the other side's exactly as a route's own
    would — a different one, or one poisoned unreadable, poisons `method`, as the
    same merge of two verbs does. Registered under none, nothing the other side
    carries can disagree with it, and an unreadable verb there is not its poison. The
    other columns fold as they always do.

    That last rule rests on one assumption, true of every caller today: a `method` poison
    on the side a verbless route meets comes from a SCOPE's verb that could not be read
    (`_prefix_constraints`, `_verbs_at`) or from an identity poison that poisons `path`
    as well, so dropping `method` never makes a row resolved whose own read failed. A
    future word that poisons `method` alone for another reason would have to be kept
    apart here.
    """
    poisons = _union(left.poisons, right.poisons)
    verbless = left.verbless or right.verbless
    registered = left.registered_verb if left.registered_verb is not None else right.registered_verb
    if verbless:
        verb = None
        other = right.verb if left.verbless else left.verb
        if registered is None:
            poisons = tuple(poison for poison in poisons if poison != _METHOD)
        elif other is not None and other != registered:
            poisons = _union(poisons, (_METHOD,))
    elif _METHOD in poisons or (
        left.verb is not None and right.verb is not None and left.verb != right.verb
    ):
        verb = None
        poisons = _union(poisons, (_METHOD,))
    else:
        verb = left.verb if left.verb is not None else right.verb
    return _Route(
        verb=verb,
        path_parts=left.path_parts + right.path_parts,
        consumes=_union(left.consumes, right.consumes),
        produces=_union(left.produces, right.produces),
        handler=left.handler if left.handler is not None else right.handler,
        poisons=poisons,
        requirements=_appended(left.requirements, right.requirements),
        protocol=left.protocol if left.protocol is not None else right.protocol,
        verbless=verbless,
        registered_verb=registered,
    )


def _union(left: tuple[str, ...], right: tuple[str, ...]) -> tuple[str, ...]:
    """Sorted and distinct — a tuple rather than a set, so every value the fold
    carries has one order and one order only (NFR-1)."""
    return tuple(sorted(set(left) | set(right)))


def _appended(
    left: tuple[_Requirement, ...], right: tuple[_Requirement, ...]
) -> tuple[_Requirement, ...]:
    """Distinct, in declaration order — outermost scope first, as `path_parts` are —
    rather than sorted: a requirement has no natural order between its columns, and
    the order the selectors were written in is the one a reader can check against
    the source (NFR-1 holds because the fold's order is the source's)."""
    appended = list(left)
    for requirement in right:
        if requirement not in appended:
            appended.append(requirement)
    return tuple(appended)
