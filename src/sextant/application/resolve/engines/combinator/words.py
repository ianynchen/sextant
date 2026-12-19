"""Reads what a `combinator` catalog says (D02 §2): the record the engine runs on, or the
refusal of a catalog whose words cannot be honoured (`word_checks.py`). The package docstring
says what each word means for a route."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.engines.combinator.word_checks import (
    FOLLOW_ALL,
    NO_HANDLER,
    NO_VERB,
    validate_rules,
)
from sextant.application.resolve.shapes.arguments import Written, written_at
from sextant.application.resolve.shapes.inbound_routes import path_join_of
from sextant.application.resolve.shapes.member_values import member_table
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.domain.paths import serves_urls


@dataclass(frozen=True)
class RequirementRule:
    """A declared `request_requirement` (spec 2026-09-19 §4b, §5c): what one call demands of a
    request. `model.Requirement` is the same demand with the call's own literals in it."""

    kind: str
    name_arg: int
    # None: the call states no value.
    value_arg: int | None
    requirement: str


@dataclass(frozen=True)
class MediaRead:
    """Which media column a call fills, `consumes` or `produces`, and from which argument."""

    fills: str
    # None: every argument the call carries, as a `media` rule reads its call.
    arg: Written | None


@dataclass(frozen=True)
class Entry:
    """An argument-rooted entry: a call that takes a predicate and a handler."""

    owner: str
    # As written: a name alone (`methods: route`) is matched as a part of that text, and
    # `tuple(...)` would make letters of it and lose its routes.
    methods: Sequence[str]
    handler_arg: Any


@dataclass(frozen=True)
class Rule:
    """One call the catalog names by owner and method, and what it means there. One record for a
    verb, a prefix, a body-linked entry, an origin and a requirement predicate: one matcher finds
    all five (`context.matching_rule`). On a verb, a prefix or an entry that cannot read it,
    `word_checks.py` refuses some words (`receiver_arg`, `origin_param`, `verb_arg`, `media_arg`,
    `request_requirement`, `protocol`, `registered_verb`, `terminal`, `follow_calls`); any other
    is kept here and not read."""

    owner: str
    method: str
    # What tells overloads of one name apart (spec §3): None accepts every arity, and a position
    # `arg_types` does not name is unconstrained.
    arity: int | None
    arg_types: Mapping[int, str]
    # None: the rule names no verb of its own, and its predicate or its scope supplies one.
    verb: str | None
    # `verb: none`: the route's rows carry no verb, whatever its scope says.
    verbless: bool
    # The verb the framework registers a VERBLESS route under, where it registers one.
    registered_verb: str | None
    # The position of a verb the call hands over.
    verb_arg: int | None
    # None: the catalog's own.
    protocol: str | None
    # The path the rule states itself, for a call that carries no argument for it.
    path: str | None
    path_arg: Written | None
    predicate_arg: Written | None
    media: MediaRead | None
    request_requirement: RequirementRule | None
    # The argument that must be the enclosing body's origin (spec §12 word 2).
    receiver_arg: int | None
    # The call carries on the chain it is written on (a builder's verb or prefix).
    extends_receiver: bool
    # The call ends a chain of predicates, and its route is that chain folded (spec §12 word 4).
    terminal: bool
    handler_arg: Written | None
    # `handler: none`: a route served with no handler method (spec §6).
    handler_less: bool
    # The routes under a prefix: an expression in the same method, or a linked body.
    subtree_arg: Written | None
    body_arg: Written | None
    # Which parameter of the linked body its routes sit on (spec §12 word 1).
    origin_param: int | None
    # `follow_calls: all` (spec 2026-09-19 §4a).
    follow_all: bool

    @property
    def declares_a_route(self) -> bool:
        """Whether a verb rule declares a whole route on its own — it names where
        the handler sits, or says there is none — rather than a bare predicate."""
        return self.handler_arg is not None or self.handler_less


@dataclass(frozen=True)
class Continuation:
    """One declared continuation. `owner` is None for the owner-free form,
    which matches any owner and never roots (see the package docstring's
    Rooting note). `path_arg`/`subtree_arg` are both set or both None: together
    they make the continuation nest-shaped — it folds the router at
    `subtree_arg` under the prefix at `path_arg`, instead of reading a
    predicate and a handler. `pass_through` is the third shape: the chain
    carried on and no argument read at all (spec §4b), which never combines
    with the nest-shaped pair."""

    name: str
    owner: str | None
    path_arg: Any
    subtree_arg: Any
    pass_through: bool
    # A pass-through that READS one thing after all — not a route, a REQUIREMENT (spec
    # 2026-09-19 §5c): a header/query/cookie predicate that narrows who is served and
    # says so on the row's metadata, folded where the chain is folded as constraints
    # (`chained_constraints`); None on every other continuation.
    request_requirement: RequirementRule | None


@dataclass(frozen=True)
class CombinatorWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write,
    and a mapping keyed on `(owner, name)` is keyed as the facts key a call."""

    entries: tuple[Entry, ...]
    body_entries: tuple[Rule, ...]
    # Lists, not dicts keyed on (owner, name) — the shape `single_call` moved to for the same
    # reason (its `methods` block, Task 6): a dict lets a second rule for the same name silently
    # overwrite the first, and a builder declares four `GET`s.
    verbs: tuple[Rule, ...]
    prefixes: tuple[Rule, ...]
    # The rules a chain may START at without poisoning (spec §4b) — the argument-
    # less builder factory, and nothing else either shipped catalog names. Rules,
    # not names: the factory shares its name with the two-argument route form, and
    # `arity: 0` is what tells them apart (spec §3).
    origins: tuple[Rule, ...]
    continuations: tuple[Continuation, ...]
    # Two rules of one (owner, name) are one key, and the last is kept; `composers` too.
    media: Mapping[tuple[str, str], MediaRead]
    # A LIST or a scalar (§3.1): the enum carrying the wire values may be
    # reachable under more than one name. `media_owners` plural for the same
    # reason as every other widened owner — a stale `==` must not compile.
    media_owners: tuple[str, ...] | None
    # A member's name to its wire value.
    media_values: Mapping[str, str]
    # The GETTER forms of the two value tables (spec 2026-09-19 §4b): a constant read
    # through a getter on a companion or nested object reaches a call site as the RESULT
    # of a call — `{kind: unresolved, source: <the getter's result>}`, never an `enum` —
    # so the value is keyed on the getter call's own `(owner, name)`, which
    # `producing_site` reaches through `source`. `media_values.getters` and
    # `verb_values.getters`, owners converted as every rule owner is.
    media_getters: Mapping[tuple[str, str], str]
    verb_getters: Mapping[tuple[str, str], str]
    # The STATIC-FIELD form of the verb table (spec 2026-10-26 §3a): Ktor 3.x compiles
    # `HttpMethod.Get` to a `getstatic`, so the verb arrives as a `field`-kind argument
    # carrying the field's symbol, keyed on its `(owner, field name)`.
    # `verb_values.fields`, converted as the getters are.
    verb_fields: Mapping[tuple[str, str], str]
    # `matches.all_methods` (spec 2026-09-19 §4c): the verbs a RESOLVED route that read no
    # verb at all fans out to, one row each — the framework's own default-methods list,
    # measured. Empty where the catalog declares none, and such a route then publishes
    # `method` NULL, resolved, exactly as before the word existed.
    all_methods: tuple[str, ...]
    # `vocabulary.request_requirement` (spec 2026-09-19 §5c): the predicate factories
    # that contribute a request requirement and nothing else — the same rule shape a
    # verb takes (`arity`/`arg_types` tell overloads apart).
    request_requirements: tuple[Rule, ...]
    # To the role, `and` or `or`.
    composers: Mapping[tuple[str, str], str]
    # The chain-form composers and the negators (spec §12 words 3–4): `and()`/`or()`
    # written on the RECEIVER chain a terminal folds, keyed exactly as `composers`
    # are, and the calls whose presence anywhere in that chain makes the route
    # unreadable — `not(fn)`, `negate()`.
    chain_composers: Mapping[tuple[str, str], str]
    negators: frozenset[tuple[str, str]]
    # `matches.path_join`: None for verbatim concatenation, `leading_slash` for the
    # framework-side normalisation `_literal_path` applies to every literal read.
    path_join: str | None
    # Whether the catalog's addresses are URLs this module SERVES (its protocol and direction,
    # ruling R8) — what decides whether a terminal route that read no path is the
    # any-path pattern or an unreadable address (`_terminal_routes`).
    serves_urls: bool


def words_of(catalog: Catalog) -> CombinatorWords:
    matches = catalog.matches
    entries = matches.get("entries", [])
    vocabulary = matches.get("vocabulary", {})
    continuations = matches.get("continuations", [])
    origins = matches.get("origins", [])
    validate_rules(entries, vocabulary, continuations, origins, matches.get("all_methods"), catalog)
    media_values = vocabulary.get("media_values", {})
    verb_values = vocabulary.get("verb_values", {})
    return CombinatorWords(
        entries=tuple(
            Entry(catalog_symbol(entry["owner"]), entry["methods"], entry["handler_arg"])
            for entry in entries
            if "body_arg" not in entry
        ),
        body_entries=tuple(_rule(entry) for entry in entries if "body_arg" in entry),
        verbs=_rules(vocabulary.get("verbs", [])),
        prefixes=_rules(vocabulary.get("prefixes", [])),
        origins=tuple(_rule(_call(origin)) for origin in origins),
        continuations=tuple(_continuation(entry) for entry in continuations),
        media={_key(rule): _media(rule) for rule in vocabulary.get("media", [])},
        media_owners=(
            catalog_symbols(media_values["owner"], f"{catalog.source}: media_values.owner")
            if "owner" in media_values
            else None
        ),
        media_values=dict(media_values.get("values", {})),
        media_getters=member_table(media_values.get("getters", {})),
        verb_getters=member_table(verb_values.get("getters", {})),
        verb_fields=member_table(verb_values.get("fields", {})),
        all_methods=tuple(str(verb) for verb in matches.get("all_methods", [])),
        # The rule states its requirement in its own keys, beside the call's.
        request_requirements=tuple(
            _rule({**_call(rule), "request_requirement": rule})
            for rule in vocabulary.get("request_requirement", [])
        ),
        composers=_roles(vocabulary.get("composers", {})),
        chain_composers=_roles(vocabulary.get("chain_composers", {})),
        negators=frozenset(_key(rule) for rule in vocabulary.get("negators", [])),
        # No combinator word or catalog declares `mount`.
        path_join=path_join_of(catalog, mounts=False),
        serves_urls=serves_urls(catalog.protocol, catalog.direction),
    )


def _key(rule: dict[str, Any]) -> tuple[str, str]:
    return catalog_symbol(rule["owner"]), rule["method"]


def _roles(declared: dict[str, list[dict[str, Any]]]) -> dict[tuple[str, str], str]:
    return {_key(rule): role for role, rules in declared.items() for rule in rules}


def _rules(declared: list[dict[str, Any]]) -> tuple[Rule, ...]:
    return tuple(_rule(rule) for rule in declared)


def _call(rule: dict[str, Any]) -> dict[str, Any]:
    """The keys that say which call a rule names, for a role that reads no other of `Rule`'s."""
    return {key: rule[key] for key in ("owner", "method", "arity", "arg_types") if key in rule}


def _rule(rule: dict[str, Any]) -> Rule:
    owner, method = _key(rule)
    verb = rule.get("verb")
    return Rule(
        owner=owner,
        method=method,
        arity=rule.get("arity"),
        arg_types=rule.get("arg_types") or {},
        verb=None if verb is None or verb == NO_VERB else str(verb),
        verbless=verb == NO_VERB,
        registered_verb=rule.get("registered_verb"),
        verb_arg=rule.get("verb_arg"),
        protocol=rule.get("protocol"),
        path=str(rule["path"]) if "path" in rule else None,
        path_arg=written_at(rule, "path_arg"),
        predicate_arg=written_at(rule, "predicate_arg"),
        media=_media(rule) if "media_arg" in rule else None,
        request_requirement=(
            _requirement(rule["request_requirement"]) if "request_requirement" in rule else None
        ),
        receiver_arg=rule.get("receiver_arg"),
        extends_receiver=bool(rule.get("extends_receiver")),
        terminal=bool(rule.get("terminal")),
        handler_arg=written_at(rule, "handler_arg"),
        handler_less=rule.get("handler") == NO_HANDLER,
        subtree_arg=written_at(rule, "subtree_arg"),
        body_arg=written_at(rule, "body_arg"),
        origin_param=rule.get("origin_param"),
        follow_all=rule.get("follow_calls") == FOLLOW_ALL,
    )


def _media(rule: dict[str, Any]) -> MediaRead:
    return MediaRead(fills=rule["fills"], arg=written_at(rule, "media_arg"))


def _requirement(declared: dict[str, Any]) -> RequirementRule:
    return RequirementRule(
        kind=declared["kind"],
        name_arg=declared["name_arg"],
        value_arg=declared.get("value_arg"),
        requirement=declared["requirement"],
    )


def _continuation(declared: Any) -> Continuation:
    """`continuations`' two forms, normalized to one: a plain method name is
    the owner-free continuation, a mapping carries the same `name` plus
    whichever of the other words the catalog declared."""
    entry: dict[str, Any] = {"name": declared} if isinstance(declared, str) else declared
    return Continuation(
        name=entry["name"],
        owner=catalog_symbol(entry["owner"]) if "owner" in entry else None,
        path_arg=entry.get("path_arg"),
        subtree_arg=entry.get("subtree_arg"),
        pass_through=bool(entry.get("pass_through", False)),
        request_requirement=(
            _requirement(entry["request_requirement"]) if "request_requirement" in entry else None
        ),
    )
