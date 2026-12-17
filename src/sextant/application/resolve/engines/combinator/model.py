"""Holds the records the walk passes around."""

from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.engines.combinator.words import CombinatorWords

# The two endpoint columns a failed read can poison. Both are wire identity,
# so poisoning either drops the row's own `resolution` (checkpoint ruling I1,
# shared with `single_call`/`fluent`) — unlike the media columns, which are
# carried data and go NULL on their own without touching resolution.
METHOD = "method"
PATH = "path"
IDENTITY_POISON = (METHOD, PATH)

# The address of a route that constrains no path at all — the framework's
# any-path pattern, which is what a catch-all serves (spec §7 case 3).
ANY_PATH = "/**"

# How many helper calls deep a walk follows before it stops and asks (§4a): a bound,
# not a budget — the frameworks' own documented structures nest three or four deep,
# and a chain this long is where a walk that never returns is stopped. Exhausting it
# files a `routing_depth` question and never a row (A2).
HELPER_DEPTH = 16
ROUTING_DEPTH = "routing_depth"


@dataclass(frozen=True)
class Route:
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
    requirements: tuple["Requirement", ...] = ()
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
class Requirement:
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
class TreeContext:
    """Everything every tree in the run shares — the catalog's own words,
    the sets of names built from its rules once for the run, plus the two
    cross-method indexes (bodies by their bare caller descriptor, method
    symbols by their bare descriptor) a fold reaches for."""

    words: CombinatorWords
    # Every (owner, name) any verb or prefix rule names — what makes a call CLAIMED
    # even when no overload rule accepts it (spec §3's G-13 guard) — and the same of the
    # requirement predicates and of the origins.
    verb_names: frozenset[tuple[str, str]]
    prefix_names: frozenset[tuple[str, str]]
    requirement_names: frozenset[tuple[str, str]]
    origin_names: frozenset[tuple[str, str]]
    # The handler positions a PLAIN continuation reads. A plain continuation is
    # the same declaration shape as an argument-rooted entry, only reached
    # through a chain rather than written on its own, so it reuses those
    # entries' declared positions rather than needing a second declaration of
    # the same fact. A continuation that carries no argument at any of them — a
    # router-composing `and(other)` — simply reads no handler. A nest-shaped
    # continuation never consults these at all: its second argument is a whole
    # router, and skipping it as a handler slot would drop that router's routes
    # on the floor while emitting a handler-less row in their place.
    continuation_handlers: frozenset[Any]
    by_caller: dict[str, list[dict[str, Any]]]
    by_bare_caller: dict[str, list[dict[str, Any]]]
    method_symbols: dict[str, str]
    # The bare symbol of every method some LINKING call names as its body — a
    # body-linked entry's or a prefix rule's `body_arg`, a nest-shaped
    # continuation's `subtree_arg`. The root scan skips these methods whole: a
    # body is folded exactly once, by whichever root reaches the call that
    # links it, and is never scanned for roots of its own. The chain-head test
    # in `is_root_candidate` protects only receiver-extending verbs and
    # prefixes; a Supplier body holds a whole chain whose `build()` — an
    # owner-declaring continuation — nothing in the body consumes, and an
    # `add(router)` inside a Consumer body is the same shape. Both rooted and
    # derived their route a second time, bare, with the lambda as `caller`
    # (A1 final review, I-1).
    linked_bodies: frozenset[str]
    # The helper chains the run gave up on — one `{callee, caller, depth}` per chain past
    # `HELPER_DEPTH` (spec 2026-09-19 §4a) — the one mutable thing here, because a chain
    # is found where the walk gives up and the ONE `routing_depth` row they become is
    # written by `run`, after the rows. Shared by every tree in the run, which is what
    # this context is.
    deep_chains: list[dict[str, Any]]


@dataclass(frozen=True)
class Scope:
    """One method's own routing calls. Value ids are meaningless across
    methods (D00 §5), so `by_result` and `consumed` are rebuilt per method —
    including for each body a body-linked entry jumps into, which is a method
    in its own right."""

    context: TreeContext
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
    # `HELPER_DEPTH` the walk asks instead of following.
    follow_all: bool = False
    visited: frozenset[tuple[str, int | None]] = frozenset()
    depth: int = 0


def merged_route(left: Route, right: Route) -> Route:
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
    (`prefix_constraints`, `_verbs_at`) or from an identity poison that poisons `path`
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
            poisons = tuple(poison for poison in poisons if poison != METHOD)
        elif other is not None and other != registered:
            poisons = _union(poisons, (METHOD,))
    elif METHOD in poisons or (
        left.verb is not None and right.verb is not None and left.verb != right.verb
    ):
        verb = None
        poisons = _union(poisons, (METHOD,))
    else:
        verb = left.verb if left.verb is not None else right.verb
    return Route(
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
    left: tuple[Requirement, ...], right: tuple[Requirement, ...]
) -> tuple[Requirement, ...]:
    """Distinct, in declaration order — outermost scope first, as `path_parts` are —
    rather than sorted: a requirement has no natural order between its columns, and
    the order the selectors were written in is the one a reader can check against
    the source (NFR-1 holds because the fold's order is the source's)."""
    appended = list(left)
    for requirement in right:
        if requirement not in appended:
            appended.append(requirement)
    return tuple(appended)
