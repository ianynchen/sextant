"""Refuses a `combinator` catalog whose words the engine cannot honour. `words.py` reads the
blocks and hands them here; the record it builds is of a catalog that passed."""

from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.inbound_routes import MEDIA_FIELDS
from sextant.application.resolve.shapes.member_values import names_members
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.domain.closed_sets import Protocol

# `follow_calls`' one value (spec 2026-09-19 §4a): a body-linking rule declaring it
# follows every module-local call in the body it links, origin or none. Named so a
# misspelling is refused at load rather than read as absent — which would leave the
# thread-local builder's helpers silently unfollowed, the outcome the word prevents.
FOLLOW_ALL = "all"
# `verb: none` (spec 2026-10-26 §3g item 5): a verb rule whose route carries NO verb — a
# WebSocket route — as opposed to `verb: null`, a rule that names none of its own and takes
# what its predicate or scope supplies. Named so the two are never confused in the fold.
NO_VERB = "none"
# `handler: none` (spec §6): a route served with no handler method, a static resource.
NO_HANDLER = "none"

# `MEDIA_FIELDS`, the two roles a `media` rule may fill, is validated at load rather than
# discovered at derive time: a typo silently mislabels every media value a catalog reads
# (`ports/catalogs.py`'s own discipline). It is `inbound_routes`'.
# The values a verb rule's `protocol` may name (spec 2026-10-26 §3b) — D00's closed set,
# checked at load for the reason `MEDIA_FIELDS` is: a misspelt protocol files every row
# the rule derives under a word nothing links.
_PROTOCOLS = frozenset(member.value for member in Protocol)

# A `request_requirement`'s two closed sets (spec 2026-09-19 §5a): what KIND of thing a
# route demands, and what the framework enforces about it. Validated at load for the
# reason `MEDIA_FIELDS` is — a misspelt kind would file a header under a word nothing
# downstream reads.
_REQUIREMENT_KINDS = ("header", "query", "cookie", "param")
_REQUIREMENT_LEVELS = ("required", "optional", "absent")


def validate_rules(
    entries: list[dict[str, Any]],
    vocabulary: dict[str, Any],
    continuations: list[Any],
    origins: list[Any],
    all_methods: Any,
    catalog: Catalog,
) -> None:
    """Refuses a broken catalog before any call site is matched (the
    `single_call.word_checks.validate_methods`/`interface_implementation.words_of`
    precedent): an entry that is neither of the two declared shapes, and a
    media rule filling a column that does not exist, are both broken files
    rather than degraded runs — the second especially, since a typo there
    would silently file every value it reads under the wrong column.

    `continuations` is checked hardest, because it is the one block where two
    declarations can silently claim the same call: the same method name is
    routinely a composer on one type and a chain continuation on another, and
    only an `owner` tells them apart.
    (`path_join` is checked by its owner, `inbound_routes.path_join_of`.)"""
    _validate_continuations(continuations, vocabulary, catalog)
    # Every mapping-shaped rule the words below could be written on, so a word on a
    # rule that cannot read it — `origin_param` on a verb, `receiver_arg` or
    # `verb_arg` or `terminal` on an entry or a continuation — is refused rather
    # than silently ignored.
    placed: list[tuple[str, dict[str, Any]]] = [
        *(("entries", rule) for rule in entries),
        *(("verbs", rule) for rule in vocabulary.get("verbs", [])),
        *(("prefixes", rule) for rule in vocabulary.get("prefixes", [])),
        *(("continuations", rule) for rule in continuations if isinstance(rule, dict)),
    ]
    for role, rule in placed:
        name = rule.get("method", rule.get("methods", rule.get("name")))
        _validate_positions(role, rule, name, catalog)
        _validate_contributions(role, rule, name, catalog)
        _validate_route_words(role, rule, name, catalog)
    _validate_requirement_rules(vocabulary.get("request_requirement", []), catalog)
    named = _validate_readings(vocabulary, catalog)
    _validate_verbs(vocabulary, named, catalog)
    _validate_all_methods(all_methods, catalog)
    _validate_value_tables(vocabulary, catalog)
    for origin in origins:
        # An origin names an owner and a method, or it names nothing a receiver could match.
        if not isinstance(origin, dict) or "owner" not in origin or "method" not in origin:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `origins` item is "
                f"`{{owner, method}}`, got {origin!r} (D02 §2's `combinator` style)"
            )
    # Last, once every rule is known to have the shape it reads.
    _validate_overloads(entries, vocabulary, origins, catalog)
    for entry in entries:
        argument_rooted = "methods" in entry and "handler_arg" in entry
        body_linked = "method" in entry and "body_arg" in entry
        if "owner" not in entry or argument_rooted == body_linked:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `entries` item is either "
                f"`{{owner, methods, handler_arg}}` or `{{owner, method, body_arg}}`, "
                f"got {entry!r} (D02 §2's `combinator` style)"
            )
    for rule in vocabulary.get("media", []):
        if rule.get("fills") not in MEDIA_FIELDS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
                f"`fills: {rule.get('fills')!r}` — a media rule fills `consumes` or "
                f"`produces` (D02 §2's `combinator` style)"
            )


def _validate_positions(role: str, rule: dict[str, Any], name: Any, catalog: Catalog) -> None:
    """The words that name a position of the call. `origin_param` names a parameter of a
    BODY, so it sits only on a rule that links one (`body_arg`); `receiver_arg` names an
    argument position, so where the rule declares an `arity` it lies inside
    it — a position the call cannot carry would poison every row (spec §12).
    `verb_arg` is held to the same shape, on a verb or a prefix, and is that
    rule's ONE answer for its verb — beside `verb` it is two."""
    receiver_arg = rule.get("receiver_arg")
    if "receiver_arg" in rule and (
        role not in ("verbs", "prefixes")
        or not isinstance(receiver_arg, int)
        or receiver_arg < 0
        or (rule.get("arity") is not None and receiver_arg >= rule["arity"])
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`receiver_arg: {receiver_arg!r}` — a position from 0 below the rule's "
            f"arity {rule.get('arity')}, on a verb or a prefix (D02 §2's `combinator` "
            f"style)"
        )
    if "origin_param" in rule and (
        "body_arg" not in rule
        or role not in ("entries", "prefixes")
        or not isinstance(rule["origin_param"], int)
        or rule["origin_param"] < 0
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`origin_param: {rule.get('origin_param')!r}` — a parameter index of "
            f"the body a `body_arg` links, so it sits only beside one, on an entry or "
            f"a prefix (D02 §2's `combinator` style)"
        )
    verb_arg = rule.get("verb_arg")
    if "verb_arg" in rule and (
        role not in ("verbs", "prefixes") or "verb" in rule or not _position_inside(verb_arg, rule)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`verb_arg: {verb_arg!r}` — a position from 0 below the rule's arity "
            f"{rule.get('arity')}, on a verb rule declaring no `verb` of its own or on "
            f"a prefix (D02 §2's `combinator` style)"
        )


def _validate_contributions(role: str, rule: dict[str, Any], name: Any, catalog: Catalog) -> None:
    """What a rule adds to its routes beside a path and a verb: a media column, or a demand
    on the request."""
    # Spec 2026-09-19 §4b: a prefix may set a media column from one of its positions;
    # spec 2026-09-21 §7a: so may a verb — the route declared under a media guard
    # alone. `media_arg` and `fills` come together — one names where, the other which
    # column — and only on those two; a `media` rule reads every argument and names
    # no position.
    if ("media_arg" in rule or (role in ("verbs", "prefixes") and "fills" in rule)) and (
        role not in ("verbs", "prefixes")
        or not _position_inside(rule.get("media_arg"), rule)
        or rule.get("fills") not in MEDIA_FIELDS
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`media_arg: {rule.get('media_arg')!r}` / `fills: {rule.get('fills')!r}` — "
            f"together, on a verb or a prefix, a position from 0 below the rule's arity "
            f"{rule.get('arity')} filling `consumes` or `produces` (D02 §2's "
            f"`combinator` style)"
        )
    # Spec 2026-09-19 §4b/§5c: a prefix, or a pass-through continuation, may declare
    # the request requirement its call states — `{kind, name_arg, value_arg?,
    # requirement}`, both closed sets, both positions inside the rule's arity.
    if "request_requirement" in rule:
        if role not in ("prefixes", "continuations") or (
            role == "continuations" and not rule.get("pass_through")
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{name}` declares "
                f"`request_requirement` — a word for a prefix or a `pass_through` "
                f"continuation (D02 §2's `combinator` style)"
            )
        _validate_requirement(rule["request_requirement"], rule, name, catalog)


def _validate_route_words(role: str, rule: dict[str, Any], name: Any, catalog: Catalog) -> None:
    """The words that say what route a rule registers, or how the body it links is walked.
    `follow_calls` names what a BODY's walk follows, so it sits only on a rule that links one,
    and its one value is `all` — misspelt and read as absent, the thread-local
    builder's helpers would go silently unfollowed."""
    # Spec 2026-10-26 §3b: a verb rule may name the protocol its rows carry. Only a
    # verb rule registers a route of its own; a prefix, an entry or a continuation
    # scopes or carries routes and has no row to stamp.
    if "protocol" in rule and (role != "verbs" or rule["protocol"] not in _PROTOCOLS):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`protocol: {rule.get('protocol')!r}` — one of {sorted(_PROTOCOLS)}, on a "
            f"verb rule alone (D02 §2's `combinator` style)"
        )
    # `registered_verb` names the verb a VERBLESS route is registered under — so it sits
    # only beside `verb: none`, an upper-case verb word as `all_methods`' members are.
    registered = rule.get("registered_verb")
    if "registered_verb" in rule and (
        role != "verbs"
        or rule.get("verb") != NO_VERB
        or not isinstance(registered, str)
        or not registered.isupper()
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`registered_verb: {registered!r}` — an upper-case verb, on a verb rule "
            f"declaring `verb: {NO_VERB}` (D02 §2's `combinator` style)"
        )
    if "terminal" in rule and role != "verbs":
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares `terminal` — a "
            f"word for a verb rule alone (D02 §2's `combinator` style)"
        )
    if "follow_calls" in rule and (
        "body_arg" not in rule
        or role not in ("entries", "prefixes")
        or rule["follow_calls"] != FOLLOW_ALL
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares "
            f"`follow_calls: {rule.get('follow_calls')!r}` — the only value is "
            f"`{FOLLOW_ALL}`, on a rule that links a body (`body_arg`), an entry or a "
            f"prefix (D02 §2's `combinator` style)"
        )


def _validate_requirement_rules(rules: list[Any], catalog: Catalog) -> None:
    """Spec 2026-09-19 §5c: a `request_requirement` vocabulary rule is a constraint
    contributor of the verb-rule shape, and says which requirement it contributes."""
    for rule in rules:
        if not isinstance(rule, dict) or "owner" not in rule or "method" not in rule:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `request_requirement` rule is "
                f"`{{owner, method, kind, name_arg, value_arg?, requirement}}`, got {rule!r} "
                f"(D02 §2's `combinator` style)"
            )
        _validate_requirement(rule, rule, rule["method"], catalog)


def _validate_readings(vocabulary: dict[str, Any], catalog: Catalog) -> dict[tuple[str, str], str]:
    """Every (owner, method) the vocabulary names, to the first role that names it. A
    chain-form composer or a negator on one a verb, prefix, media or argument-composer rule
    already names is two readings of one call, decided by dispatch order rather than by the
    catalog — refused, as a composer sharing a continuation's name is."""
    named: dict[tuple[str, str], str] = {}
    for role in ("verbs", "prefixes", "media", "request_requirement"):
        for rule in vocabulary.get(role, []):
            named.setdefault((catalog_symbol(rule["owner"]), rule["method"]), role)
    for declared in vocabulary.get("composers", {}).values():
        for rule in declared:
            named.setdefault((catalog_symbol(rule["owner"]), rule["method"]), "composers")
    for role, rules in (
        *(
            ("chain_composers", declared)
            for declared in vocabulary.get("chain_composers", {}).values()
        ),
        ("negators", vocabulary.get("negators", [])),
    ):
        for rule in rules:
            key = (catalog_symbol(rule["owner"]), rule["method"])
            if key in named:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{rule['method']}` on "
                    f"`{rule['owner']}` is declared under `{role}` and under `{named[key]}` "
                    f"— two readings of one call (D02 §2's `combinator` style)"
                )
            named[key] = role
    return named


def _validate_verbs(
    vocabulary: dict[str, Any], named: dict[tuple[str, str], str], catalog: Catalog
) -> None:
    media_names = {
        (catalog_symbol(rule["owner"]), rule["method"]) for rule in vocabulary.get("media", [])
    }
    for rule in vocabulary.get("verbs", []):
        key = (catalog_symbol(rule["owner"]), rule["method"])
        # Spec 2026-09-21 §7a: a verb rule on a name a `media` rule also reads is one
        # OVERLOAD of that name (the handler-taking form), and the media rule reads the
        # others; a call falls to the media rule only when no verb rule accepts it
        # (`falls_to_media`). A verb rule with no `arity` accepts every call of the name,
        # so the media rule would never be reached — every route under that guard reading
        # its media column NULL, silently. Refused so the split is stated.
        if key in media_names and rule.get("arity") is None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{rule.get('method')}` on "
                f"`{rule['owner']}` is a verb rule and a `media` rule, and the verb rule "
                f"declares no `arity` — the verb rule reads one overload, the media rule "
                f"the rest, and only an arity tells them apart (D02 §2's `combinator` "
                f"style)"
            )
        # A verb rule answers for its verb — `verb` (null included: the predicate
        # supplies one), or `verb_arg` — unless it is a TERMINAL (spec 2026-09-19 §4c):
        # a verb-less terminal takes the scope's verb, or fans out through
        # `all_methods`, so the missing key is its answer. On any other verb rule a
        # missing key is a rule that forgot to say, read today as `verb: null`; refused
        # so it is said.
        if not rule.get("terminal") and "verb" not in rule and "verb_arg" not in rule:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{rule.get('method')}` declares neither "
                f"`verb` nor `verb_arg` — only a `terminal` may leave its verb to the scope "
                f"(D02 §2's `combinator` style)"
            )
        if rule.get("terminal"):
            _validate_terminal(rule, named.get(key), catalog)
        _validate_handler(rule, catalog)


def _validate_terminal(rule: dict[str, Any], read_as: str | None, catalog: Catalog) -> None:
    """`terminal` sits on a verb rule that says where its handler is or that there is none: it
    declares a whole route, and folds its chain as constraints where a builder
    verb carries routes on — `extends_receiver` beside it is two readings of one
    call. `read_as` is the role that names its call: a terminal on a prefix's or
    a media rule's name is the same collision `_validate_readings` refuses, from the verb
    side."""
    if not _declares_a_route(rule):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
            f"`terminal` without `handler_arg` or `handler: none` — a terminal "
            f"declares a whole route (D02 §2's `combinator` style)"
        )
    if rule.get("extends_receiver"):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
            f"`terminal` beside `extends_receiver` — a terminal folds its chain as "
            f"constraints, a builder verb carries its routes on; one call is not "
            f"both (D02 §2's `combinator` style)"
        )
    if read_as not in (None, "verbs"):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` on "
            f"`{rule['owner']}` is a terminal and a `prefixes` or `media` rule — two "
            f"readings of one call (D02 §2's `combinator` style)"
        )


def _validate_handler(rule: dict[str, Any], catalog: Catalog) -> None:
    """A verb rule says where its handler sits OR that there is none — both is
    two answers, and `extends_receiver` on a rule saying neither is a builder
    verb that declares no route, which is a continuation misfiled."""
    handler_less = rule.get("handler") == NO_HANDLER
    if "handler" in rule and not handler_less:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
            f"`handler: {rule.get('handler')!r}` — the only value is `none`, a route "
            f"served with no handler method (D02 §2's `combinator` style)"
        )
    if handler_less and "handler_arg" in rule:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` declares both "
            f"`handler_arg` and `handler: none` (D02 §2's `combinator` style)"
        )
    if rule.get("extends_receiver") and not _declares_a_route(rule):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
            f"`extends_receiver` without `handler_arg` or `handler: none` — a verb "
            f"that carries a chain declares a route of its own (D02 §2's `combinator` "
            f"style)"
        )


def _declares_a_route(rule: dict[str, Any]) -> bool:
    return "handler_arg" in rule or rule.get("handler") == NO_HANDLER


def _validate_all_methods(all_methods: Any, catalog: Catalog) -> None:
    """Spec 2026-09-19 §4c: `all_methods` is the framework's own default-methods list, as
    the annotation style already spells it — a non-empty list of upper-case tokens."""
    if all_methods is not None and (
        not isinstance(all_methods, list)
        or not all_methods
        or not all(isinstance(verb, str) and verb.isupper() for verb in all_methods)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `all_methods: {all_methods!r}` — a non-empty "
            f"list of upper-case verbs (D02 §2's `combinator` style)"
        )


def _validate_value_tables(vocabulary: dict[str, Any], catalog: Catalog) -> None:
    """Spec 2026-09-19 §4b: the getter form of the two value tables. `verb_values` holds
    `getters` and, since spec 2026-10-26 §3a, `fields` — a verb constant is never an enum
    member on the frameworks measured; `media_values.getters` sits beside `owner`/`values`.
    Every key is `<owner>#<member>`."""
    verb_values = vocabulary.get("verb_values", {})
    if not isinstance(verb_values, dict) or set(verb_values) - {"getters", "fields"}:
        raise CatalogError(
            f"loading catalog {catalog.source}: `verb_values` holds `getters` and `fields` "
            f"alone, got {verb_values!r} (D02 §2's `combinator` style)"
        )
    for table, declared in (
        ("verb_values.getters", verb_values.get("getters", {})),
        ("verb_values.fields", verb_values.get("fields", {})),
        ("media_values.getters", vocabulary.get("media_values", {}).get("getters", {})),
    ):
        if not names_members(declared):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{table}` is a mapping of "
                f"`<owner>#<member>` to a value, got {declared!r} (D02 §2's `combinator` "
                f"style)"
            )


def _position_inside(position: Any, rule: dict[str, Any]) -> bool:
    """Whether a declared argument position is one the rule's call can carry: an int
    from 0, below the rule's `arity` where it declares one — the `receiver_arg` rule,
    shared by every position word (spec §12)."""
    return (
        isinstance(position, int)
        and position >= 0
        and (rule.get("arity") is None or position < rule["arity"])
    )


def _validate_requirement(declared: Any, rule: dict[str, Any], name: Any, catalog: Catalog) -> None:
    """One `request_requirement` — as a prefix's or continuation's mapping, or as a
    vocabulary rule of its own: `kind` and `requirement` from their closed sets,
    `name_arg` and the optional `value_arg` positions the rule's call can carry."""
    if (
        not isinstance(declared, dict)
        or declared.get("kind") not in _REQUIREMENT_KINDS
        or declared.get("requirement") not in _REQUIREMENT_LEVELS
        or not _position_inside(declared.get("name_arg"), rule)
        or ("value_arg" in declared and not _position_inside(declared["value_arg"], rule))
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{name}` declares `request_requirement: "
            f"{declared!r}` — `{{kind, name_arg, value_arg?, requirement}}`, `kind` one of "
            f"{list(_REQUIREMENT_KINDS)}, `requirement` one of {list(_REQUIREMENT_LEVELS)}, "
            f"positions from 0 below the rule's arity {rule.get('arity')} (D02 §2's "
            f"`combinator` style)"
        )


def _validate_overloads(
    entries: list[dict[str, Any]],
    vocabulary: dict[str, Any],
    origins: list[dict[str, Any]],
    catalog: Catalog,
) -> None:
    """Spec §3c: never file order. Two rules that could both accept one call are
    refused here, naming both. Two rules sharing owner, method and arity are
    distinguishable only if some position BOTH of them type carries a different type
    in each — a call has one type per position, so then at most one can match. A rule
    with no `arity` accepts every arity and so collides with every other rule of its
    name; `arg_types` without `arity`, or a typed position at or beyond the arity, is a
    rule that cannot mean what it says. `origins` are rules of the same shape and are
    held to the same two checks."""
    roles = {
        "verbs": vocabulary.get("verbs", []),
        "prefixes": vocabulary.get("prefixes", []),
        # Requirement predicates too (spec 2026-09-19 §5c): `queryParam(String, String)`
        # and `queryParam(String, Predicate)` share a name and an arity, and only
        # `arg_types` tells them apart.
        "request_requirement": vocabulary.get("request_requirement", []),
        # Origins are matched by the same rule, so the same two checks bind them: the
        # argument-less factory is told from the route of the same name by `arity`.
        "origins": origins,
        # Body-linked entries too (A2 Task 7): `route(String, Function)` and
        # `route(Function)` on one owner link their body at 1 and at 0, and only
        # `arity` tells them apart. Argument-rooted entries carry a `methods` list and
        # no per-call positions to get wrong, so they stay outside this check. An entry
        # missing `owner` or `method` is the shape check's below to refuse, not a
        # `KeyError` here.
        "entries": [entry for entry in entries if {"body_arg", "owner", "method"} <= entry.keys()],
    }
    for role, declared in roles.items():
        rules = list(declared)
        for rule in rules:
            typed = rule.get("arg_types") or {}
            arity = rule.get("arity")
            if typed and arity is None:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{rule.get('method')}` declares "
                    f"`arg_types` without `arity` (D02 §2's `combinator` style)"
                )
            for position in typed:
                if not isinstance(position, int) or arity is not None and position >= arity:
                    raise CatalogError(
                        f"loading catalog {catalog.source}: `{rule.get('method')}` types "
                        f"position {position} but declares arity {arity} "
                        f"(D02 §2's `combinator` style)"
                    )
        for index, left in enumerate(rules):
            for right in rules[index + 1 :]:
                # Compared in the symbol form `matching_rule` compares — two spellings
                # of one owner are one owner to the matcher, so they are one here.
                if (catalog_symbol(left["owner"]), left["method"]) != (
                    catalog_symbol(right["owner"]),
                    right["method"],
                ):
                    continue
                if (
                    None not in (left.get("arity"), right.get("arity"))
                    and left["arity"] != right["arity"]
                ):
                    continue
                shared = set(left.get("arg_types") or {}) & set(right.get("arg_types") or {})
                if any(left["arg_types"][p] != right["arg_types"][p] for p in shared):
                    continue
                raise CatalogError(
                    f"loading catalog {catalog.source}: two `{role}` rules for "
                    f"`{left['method']}` at arity {left.get('arity')} could both accept one "
                    f"call — {left.get('arg_types') or {}} and {right.get('arg_types') or {}} "
                    f"type no shared position differently; a rule must type enough "
                    f"positions to be unambiguous (spec §3c)"
                )


def _validate_continuations(
    continuations: list[Any], vocabulary: dict[str, Any], catalog: Catalog
) -> None:
    """Refuses a `continuations` block that cannot be read unambiguously.

    Three ways it can be broken, all of them silent otherwise:

    - an entry that is neither a plain name nor a mapping carrying one, or a
      mapping declaring only half of the `path_arg`/`subtree_arg` pair — a
      nest-shaped continuation needs both, and half of it would fold as the
      plain shape and drop the subtree — or declaring that pair beside
      `pass_through`, which reads nothing and so cannot fold a subtree;
    - two entries sharing a name with no `owner` telling them apart — silent
      last-wins would hide exactly the bug the check exists for
      (`chain_entries._validate_steps`, same rule for the same reason);
    - a name that is ALSO a declared composer method — an argument composer,
      a chain-form one, or a negator — on the same owner, or on any owner
      where the continuation declares none. Those two roles fold a call
      completely differently — one merges constraints, the other merges route
      sets — and dispatch order, not the catalog, would decide which won. The one shape deliberately allowed is the same name declared for
      BOTH roles on two DIFFERENT owners, which is the frozen reality this
      style was built for (checkpoint (1a): a predicate type and a router type
      each declare `and`), and there the owners make the reading exact.
    """
    composer_owners: dict[str, list[str]] = {}
    for role in (
        *vocabulary.get("composers", {}).values(),
        *vocabulary.get("chain_composers", {}).values(),
        vocabulary.get("negators", []),
    ):
        for rule in role:
            composer_owners.setdefault(rule["method"], []).append(catalog_symbol(rule["owner"]))
    by_name: dict[str, list[str | None]] = {}
    name: str
    owner: str | None
    positions: tuple[str, ...]
    for entry in continuations:
        if isinstance(entry, str):
            name, owner, positions = entry, None, ()
        elif isinstance(entry, dict) and isinstance(entry.get("name"), str):
            name = entry["name"]
            owner = catalog_symbol(entry["owner"]) if "owner" in entry else None
            positions = tuple(key for key in ("path_arg", "subtree_arg") if key in entry)
        else:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `continuations` item is either a "
                f"method name or `{{name, owner?, path_arg?, subtree_arg?, pass_through?, request_requirement?}}`, "
                f"got {entry!r} (D02 §2's `combinator` style)"
            )
        if len(positions) == 1:
            raise CatalogError(
                f"loading catalog {catalog.source}: continuation `{name}` declares "
                f"`{positions[0]}` alone — the nest-shaped continuation needs `path_arg` "
                f"and `subtree_arg` together (D02 §2's `combinator` style)"
            )
        if positions and isinstance(entry, dict) and entry.get("pass_through"):
            raise CatalogError(
                f"loading catalog {catalog.source}: continuation `{name}` declares "
                f"`pass_through` beside `path_arg`/`subtree_arg` — a pass-through reads "
                f"no argument (D02 §2's `combinator` style)"
            )
        if name in composer_owners and (owner is None or owner in composer_owners[name]):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{name}` is declared as both a composer "
                f"and a continuation with no `owner` telling the two apart — the two roles "
                f"fold a call differently (D02 §2's `combinator` style)"
            )
        by_name.setdefault(name, []).append(owner)
    for name, owners in by_name.items():
        if len(owners) > 1 and (None in owners or len(set(owners)) != len(owners)):
            raise CatalogError(
                f"loading catalog {catalog.source}: continuations named `{name}` need "
                f"distinct `owner`s to tell them apart (D02 §2's `combinator` style)"
            )
