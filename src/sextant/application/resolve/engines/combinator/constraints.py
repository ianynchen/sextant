"""Folds what one call contributes to a route."""

from dataclasses import replace
from typing import Any

from sextant.application.resolve.engines.combinator.context import (
    _falls_to_media,
    _head_on_the_origin,
    _matching_continuation,
    _matching_rule,
    _producing_site,
    _receiver_argument_is_the_origin,
)
from sextant.application.resolve.engines.combinator.model import (
    _IDENTITY_POISON,
    _METHOD,
    _NO_VERB,
    _PATH,
    _merged,
    _Requirement,
    _Route,
    _Scope,
    _TreeContext,
)
from sextant.application.resolve.shapes.arguments import (
    _arg_at,
    _array_elements,
    _expanded_arguments,
)
from sextant.application.resolve.shapes.inbound_routes import join_prefix
from sextant.application.resolve.shapes.member_values import static_field_value
from sextant.domain.symbols import bare_descriptor, member_name, owner_of


def _is_pass_through(site: dict[str, Any], context: _TreeContext) -> bool:
    continuation = _matching_continuation(site, context)
    return continuation is not None and continuation.pass_through


def _requirement_constraint(site: dict[str, Any], context: _TreeContext) -> _Route:
    """What a pass-through contributes to the chain it is folded into: the requirement
    its continuation declares, filled from this call's literals, or the empty route for
    a pass-through declaring none. Only ever called on a pass-through."""
    continuation = _matching_continuation(site, context)
    if continuation is None or continuation.request_requirement is None:
        return _Route()
    return _Route(requirements=(_requirement_of(site, continuation.request_requirement),))


def _constraints_of(site: dict[str, Any], scope: _Scope) -> list[_Route]:
    """The constraint branches this call contributes to whatever route reaches
    it — one branch normally, several where an `or` fans the route out."""
    context = scope.context
    key = (str(site["owner"]), str(site["name"]))
    if key in context.verb_names and not _falls_to_media(site, context):
        verb = _matching_rule(site, context.verbs)
        return _verb_constraints(site, verb, scope) if verb else [_Route(poisons=_IDENTITY_POISON)]
    if key in context.prefix_names:
        prefix = _matching_rule(site, context.prefixes)
        if prefix is None:
            return [_Route(poisons=_IDENTITY_POISON)]
        return _prefix_constraints(site, prefix, scope)
    media = context.media.get(key)
    if media is not None:
        return [_media_constraints(site, media, scope)]
    if key in context.requirement_names:
        # Spec 2026-09-19 §5c: a predicate factory that demands a header, query
        # parameter or cookie constrains WHO is served and nothing about the address —
        # its whole contribution is one requirement on the route that reaches it. An
        # overload no rule accepts is the G-13 row, as a verb's is.
        rule = _matching_rule(site, context.request_requirements)
        if rule is None:
            return [_Route(poisons=_IDENTITY_POISON)]
        return [_Route(requirements=(_requirement_of(site, rule),))]
    composer = context.composers.get(key)
    if composer is not None:
        return _composed_constraints(site, composer, scope)
    return []


def _prefix_constraints(site: dict[str, Any], rule: dict[str, Any], scope: _Scope) -> list[_Route]:
    """What a prefix rule contributes, from whichever positions it declares (spec
    2026-09-19 §4b): a literal path at `path_arg`, or the constraints of the predicate
    at `predicate_arg` — a path prefix or a media guard alike, whatever the predicate's
    producing call folds in; a verb at `verb_arg`, read as a verb rule reads its own
    (an unreadable one poisons `method` alone); a media constraint at `media_arg`,
    filling whichever column `fills` names, one value or a vararg of them; and a
    `request_requirement` the call's own literals fill. A rule declaring several folds
    them into one contribution, one declaring none contributes the empty route — a
    pure scope, whose routes fold through unchanged. A rule naming a `receiver_arg`
    reads nothing unless that argument is the origin."""
    if not _receiver_argument_is_the_origin(site, rule, scope):
        return [_Route(poisons=_IDENTITY_POISON)]
    arguments = site["arguments"]
    branches = [_Route()]
    if "path_arg" in rule or "predicate_arg" in rule:
        position = rule["path_arg"] if "path_arg" in rule else rule["predicate_arg"]
        branches = _argument_constraints(_arg_at(arguments, position), scope, (_PATH,))
    if "verb_arg" in rule:
        verbs = _verbs_at(_arg_at(arguments, rule["verb_arg"]), scope)
        read = [_Route(verb=verb) for verb in verbs] or [_Route(poisons=(_METHOD,))]
        branches = [_merged(branch, verb) for branch in branches for verb in read]
    if "media_arg" in rule:
        media = _media_constraints(site, rule, scope)
        branches = [_merged(branch, media) for branch in branches]
    if "request_requirement" in rule:
        required = _Route(requirements=(_requirement_of(site, rule["request_requirement"]),))
        branches = [_merged(branch, required) for branch in branches]
    return branches


def _requirement_of(site: dict[str, Any], declared: dict[str, Any]) -> _Requirement:
    """One declared `request_requirement` — `{kind, name_arg, value_arg?, requirement}`
    — filled from the call's own arguments (spec 2026-09-19 §4b, §5c). The name is the
    string literal at `name_arg`, or NULL with the row `unresolved`: the requirement
    exists and is recorded, its name is what could not be read. The value is the
    literal at `value_arg`, or NULL — for a `value_arg` the call does not carry (the
    one-argument overload of a name one continuation rule covers, or a rule declaring
    none), AND for one it carries as anything but a literal: a predicate, a variable.
    The row stays RESOLVED either way (fix round 1, spec §5c's "NULL for the Predicate
    form"): the NAME is what the requirement is keyed on and it was read; the value
    column says "name required, value unread", the same statement the Predicate
    overloads make by construction, and the Gateway's `query(name, predicate)` and the
    router's `queryParam(name, predicate)` must not read two ways for one fact.
    `evidence` is the D00 §4 value every metadata row carries."""
    arguments = site["arguments"]
    name = _string_literal(_arg_at(arguments, declared["name_arg"]))
    value: str | None = None
    if "value_arg" in declared:
        value = _string_literal(_arg_at(arguments, declared["value_arg"]))
    return _Requirement(
        kind=str(declared["kind"]),
        name=name,
        value=value,
        requirement=str(declared["requirement"]),
        resolution="resolved" if name is not None else "unresolved",
        evidence="compiler",
    )


def _string_literal(argument: dict[str, Any] | None) -> str | None:
    """The string literal one argument carries, or None for anything else."""
    if (
        argument is not None
        and argument.get("kind") == "string"
        and isinstance(argument.get("value"), str)
    ):
        return str(argument["value"])
    return None


def _chained_constraints(site: dict[str, Any], scope: _Scope) -> list[_Route]:
    """The receiver chain `site` ends, folded as one route's constraints (spec
    §12 word 4), walked from its head: every branch starts empty; a rule's
    constraints merge into each branch; a chain-form `or()` makes the NEXT
    contribution a branch of its own — the framework composes left to right,
    so `a.or().b.and().c` is `(a or b) and c` — and `and()` is the merge that
    was happening anyway; a pass-through contributes nothing, and where it is
    the alternative an `or()` opened it is a branch constraining nothing (a
    `host`-only alternative serves every path); an `or()` followed by nothing
    but the terminal opened no alternative at all; a negator
    poisons every branch, since what a negated predicate serves is not
    readable from the negation (word 3); and a call the vocabulary does not
    know, or one that contributes nothing, poisons too — what it constrains is
    exactly what could not be read.

    The head is held to the same rule every chain in a body is: a declared
    origin starts the fold clean and is not folded itself; anything else is
    the first call ON the origin — its verdict is `_head_on_the_origin`'s, so a
    body whose rule named its origin parameter is checked against it and one
    that did not keeps the permissive reading — but a head whose receiver some
    call this method cannot see produced is unread, and poisons (spec §13 case
    6): one row, never a resolved route attributed to a receiver nobody read.
    A chain of nothing but the terminal — `r.uri(x)` — folds to one empty
    branch, which `_terminal_routes` serves as the catch-all it is."""
    chain: list[dict[str, Any]] = []
    current = _producing_site(site["receiver"], scope, exclude=site)
    while current is not None:
        chain.append(current)
        current = _producing_site(current["receiver"], scope, exclude=current)
    chain.reverse()
    context = scope.context
    head = chain[0] if chain else site
    if chain and _matching_rule(head, context.origins) is not None:
        chain = chain[1:]
    elif head["receiver"] is not None or _head_on_the_origin(head, scope).poisons:
        return [_Route(poisons=_IDENTITY_POISON)]
    branches = [_Route()]
    opening = False
    for call in chain:
        key = (str(call["owner"]), str(call["name"]))
        if key in context.negators:
            return [_Route(poisons=_IDENTITY_POISON)]
        if _is_pass_through(call, context):
            # The alternative an `or()` opened may BE the pass-through — `a.or().host(h)`
            # — and a predicate the walk reads as nothing is a branch constraining
            # nothing, which serves every path; leaving it pending would drop the
            # catch-all half of the route. A pass-through declaring a
            # `request_requirement` (spec 2026-09-19 §5c) constrains the path exactly as
            # little, and carries its requirement onto every branch it is folded into —
            # or onto the branch it opens.
            contributed = [_requirement_constraint(call, context)]
            if opening:
                branches = [*branches, *contributed]
                opening = False
            else:
                branches = [_merged(branch, c) for branch in branches for c in contributed]
            continue
        composer = context.chain_composers.get(key)
        if composer is not None:
            if composer == "or":
                opening = True
            continue
        contributed = _constraints_of(call, scope)
        if not contributed:
            return [_Route(poisons=_IDENTITY_POISON)]
        if opening:
            branches = [*branches, *contributed]
            opening = False
        else:
            branches = [_merged(branch, c) for branch in branches for c in contributed]
    return branches


def _verb_constraints(site: dict[str, Any], rule: dict[str, Any], scope: _Scope) -> list[_Route]:
    """The verb, merged with whatever its declared positions contribute: a literal path
    at `path_arg`, a predicate's own constraints at `predicate_arg`, both, or neither —
    a verb naming no position at all is a catch-all, and it is RESOLVED: nothing was
    poisoned, the author wrote the route open (spec §7 case 3). A rule may instead
    state its path ITSELF, `path: ""` — a literal contribution the call carries no
    argument for, which is how a framework whose path-less overload registers the
    enclosing prefix plus the empty string is told apart from a catch-all: the route
    read a path, the empty one, so `_served` leaves it alone and the prefix folds in
    front of nothing (A2 Task 3). A rule whose `verb` is null names no verb of its
    own — the builder's `route(predicate, handler)` — and the predicate supplies one,
    or none; `method` then reads NULL without being poisoned. A rule naming
    `verb_arg` instead reads its verb OFF THE CALL (spec §12 word 5): the argument
    there is an enum member, whose name is the verb; a string literal, the verb
    exactly as written — the framework this word was measured on compares the
    string case-sensitively and otherwise keeps it as handed, so a spelling this
    engine changed would be one the framework never matches; or an array of
    those, a vararg, one branch per element. Anything else there — a variable, an
    array holding one, an empty array — poisons `method` alone. A rule declaring
    `verb: none` is VERBLESS — a WebSocket route — carrying the `registered_verb` it
    declares, if any; one declaring `protocol` stamps it on every branch (spec
    2026-10-26 §3b) — the unresolved one a receiver off the origin yields included: a
    WebSocket route registered on another `Route` is still a WebSocket route."""
    if not _receiver_argument_is_the_origin(site, rule, scope):
        return [_Route(poisons=_IDENTITY_POISON, protocol=rule.get("protocol"))]
    arguments = site["arguments"]
    if "verb_arg" in rule:
        verbs = _verbs_at(_arg_at(arguments, rule["verb_arg"]), scope)
        branches = [_Route(verb=verb) for verb in verbs] or [_Route(poisons=(_METHOD,))]
    elif rule.get("verb") == _NO_VERB:
        registered = rule.get("registered_verb")
        branches = [
            _Route(verbless=True, registered_verb=None if registered is None else str(registered))
        ]
    else:
        verb = rule.get("verb")
        branches = [_Route(verb=None if verb is None else str(verb))]
    if "protocol" in rule:
        branches = [replace(branch, protocol=str(rule["protocol"])) for branch in branches]
    if "path" in rule:
        branches = [_merged(branch, _Route(path_parts=(str(rule["path"]),))) for branch in branches]
    if "path_arg" in rule:
        paths = _argument_constraints(_arg_at(arguments, rule["path_arg"]), scope, (_PATH,))
        branches = [_merged(branch, path) for branch in branches for path in paths]
    if "predicate_arg" in rule:
        predicates = _argument_constraints(
            _arg_at(arguments, rule["predicate_arg"]), scope, (_PATH,)
        )
        branches = [_merged(branch, predicate) for branch in branches for predicate in predicates]
    if "media_arg" in rule:
        # Spec 2026-09-21 §7a: a verb rule may read a media constraint off one of its
        # own positions, as a prefix does (`_prefix_constraints`) — the route declared
        # under a media guard alone, `accept(MediaType, handler)`, whose media IS the
        # route's own constraint and whose path is the served any-path pattern.
        media = _media_constraints(site, rule, scope)
        branches = [_merged(branch, media) for branch in branches]
    return branches


def _verbs_at(argument: dict[str, Any] | None, scope: _Scope) -> list[str]:
    """The verbs one `verb_arg` argument names, in the order written — empty for
    anything that is not an enum member, a string literal, a constant the catalog's
    `verb_values` tables name — as a getter's result (`getters`) or a static field
    (`fields`) — or an array of those. A getter the
    table does not name reads as nothing, and the caller poisons `method`: the verb was
    written and is unreadable, which is an unresolved row and not a phantom."""
    elements = _array_elements(argument)
    if elements is not None:
        verbs = [_verbs_at(element, scope) for element in elements]
        return [verb for each in verbs for verb in each] if all(verbs) else []
    if argument is None:
        return []
    if argument.get("kind") == "string" and isinstance(argument.get("value"), str):
        return [str(argument["value"])]
    # The declared field table before an enum constant's own name: `HttpMethod.Get` is an
    # `enum`-kind argument (a static field typed as its own owner, D00 §5), and its name
    # `Get` is not the verb `GET` the table says it is.
    field_verb = static_field_value(argument, scope.context.verb_fields)
    if field_verb is not None:
        return [field_verb]
    if argument.get("kind") == "enum" and argument.get("symbol") is not None:
        # A member of an owner the field table declares, but not one it lists, is a verb
        # the table does not know (D02 §2): poisoned, as `fluent` reads it, never its own
        # member name.
        owner = owner_of(bare_descriptor(str(argument["symbol"])))
        if any(declared == owner for declared, _ in scope.context.verb_fields):
            return []
        return [member_name(str(argument["symbol"]))]
    verb = _getter_value(argument, scope, scope.context.verb_getters)
    return [] if verb is None else [verb]


def _getter_value(
    argument: dict[str, Any], scope: _Scope, getters: dict[tuple[str, str], str]
) -> str | None:
    """A constant read through a GETTER (spec 2026-09-19 §4b): the argument is the result
    of a call — its `kind` neither `string` nor `enum`, its `source` the value id the
    getter produced — and the call `_producing_site` reaches is looked up by its own
    `(owner, name)` in the declared table. Anything else, and any getter the table does
    not name, reads as nothing: one measured member at a time, never a name guessed to
    be its value. One dict read per argument (GUIDELINES §8.7)."""
    if argument.get("kind") in ("string", "enum") or argument.get("source") is None:
        return None
    producing = _producing_site(argument["source"], scope)
    if producing is None:
        return None
    return getters.get((str(producing["owner"]), str(producing["name"])))


def _media_constraints(site: dict[str, Any], rule: dict[str, Any], scope: _Scope) -> _Route:
    """A media predicate's contribution: every argument the catalog can read as
    a wire value, sorted and distinct.

    An argument nobody can read contributes nothing, and that is the whole of
    its effect — the media column goes NULL while the row's own resolution is
    untouched. The route's identity is its verb and path, both fully known;
    calling the row unresolved because a `produces` list could not be read
    would misreport a known endpoint as an unknown one (2E checkpoint F1's
    ruling).

    Every media predicate a framework declares is VARARGS
    (`accept(MediaType...)`), so the constants arrive as one `array` slot
    rather than as one argument each, and `_expanded_arguments` reads that
    slot's own `elements` (2O Task 13, on extractor capability 9.15). *The
    sentence that stood here — "vararg constants in particular reach the
    facts with no symbol at all, which is exactly this case" — described the
    pre-9.15 fact and was why every predicate-derived media column came back
    NULL.* It still describes a vararg array the extractor cannot read end to
    end, which stays an unreadable slot and still contributes nothing.

    A `media` rule reads every argument the call carries; a PREFIX rule declaring
    `media_arg` (spec 2026-09-19 §4b — a selector block whose other arguments are
    the receiver and the body) reads that one position, a single value or a
    vararg slot alike.
    """
    arguments = site["arguments"]
    if "media_arg" in rule:
        declared = _arg_at(arguments, rule["media_arg"])
        arguments = [] if declared is None else [declared]
    values: list[str] = []
    for argument in _expanded_arguments(arguments):
        value = _media_value(argument, scope)
        if value is not None and value not in values:
            values.append(value)
    read = tuple(sorted(values))
    if rule["fills"] == "consumes":
        return _Route(consumes=read)
    return _Route(produces=read)


def _media_value(argument: dict[str, Any], scope: _Scope) -> str | None:
    """One media argument as a wire value: an enum constant translated through
    the catalog's declared member-name table, a string literal taken verbatim
    (some frameworks spell their media types inline), or the result of a getter
    the catalog's `media_values.getters` table names (spec 2026-09-19 §4b).
    Anything else — including an enum whose member, or a getter whose name, the
    catalog never declared — reads as nothing."""
    context = scope.context
    kind = argument.get("kind")
    if kind == "string" and isinstance(argument.get("value"), str):
        return str(argument["value"])
    if kind != "enum":
        return _getter_value(argument, scope, context.media_getters)
    symbol = argument.get("symbol")
    if symbol is None:
        return None
    symbol = str(symbol)
    if context.media_owners is not None and owner_of(symbol) not in context.media_owners:
        return None
    return context.media_values.get(member_name(symbol))


def _composed_constraints(site: dict[str, Any], composer: str, scope: _Scope) -> list[_Route]:
    """`and` merges its operands' constraints into one; `or` keeps them as
    alternatives, which the fold above turns into one route per branch — over
    ANY predicate kind, verbs and paths and media alike (spec §1a's
    `all_methods` precedent)."""
    groups: list[list[_Route]] = []
    # A composer written as a static call takes every operand as an argument
    # and has no receiver to read; one written as a method on the expression
    # it extends carries its left operand there.
    if site["receiver"] is not None:
        groups.append(
            _operand_constraints(_producing_site(site["receiver"], scope, exclude=site), scope)
        )
    groups.extend(
        _operand_constraints(_producing_site(argument.get("source"), scope), scope)
        for argument in site["arguments"]
    )
    if not groups:
        return [_Route(poisons=_IDENTITY_POISON)]
    if composer == "or":
        return [branch for group in groups for branch in group]
    merged = groups[0]
    for group in groups[1:]:
        merged = [_merged(left, right) for left in merged for right in group]
    return merged


def _operand_constraints(site: dict[str, Any] | None, scope: _Scope) -> list[_Route]:
    branches = _constraints_of(site, scope) if site is not None else []
    return branches or [_Route(poisons=_IDENTITY_POISON)]


def _argument_constraints(
    argument: dict[str, Any] | None, scope: _Scope, poisons: tuple[str, ...]
) -> list[_Route]:
    """A path/predicate-position argument's own constraints: a string literal
    is the path itself, an ARRAY of string literals — a vararg, `path("/a",
    "/b")` — is one branch per element (spec §12 word 4), each read through the
    same join a single literal is, a linked argument is whatever its producing
    call contributes, and anything else — an array holding a non-literal, or
    holding nothing — poisons only what this position was supposed to fill."""
    if argument is None:
        return [_Route(poisons=poisons)]
    if argument.get("kind") == "string" and isinstance(argument.get("value"), str):
        return [_Route(path_parts=(_literal_path(str(argument["value"]), scope.context),))]
    elements = _array_elements(argument)
    if elements is not None:
        if elements and all(
            element.get("kind") == "string" and isinstance(element.get("value"), str)
            for element in elements
        ):
            return [
                _Route(path_parts=(_literal_path(str(element["value"]), scope.context),))
                for element in elements
            ]
        return [_Route(poisons=poisons)]
    producing = _producing_site(argument.get("source"), scope)
    if producing is not None:
        branches = _constraints_of(producing, scope)
        if branches:
            return branches
    return [_Route(poisons=poisons)]


def _literal_path(literal: str, context: _TreeContext) -> str:
    """One literal path segment as the framework will join it (`join_prefix`, shared with
    `fluent`): the catalog's `path_join` applied, or the literal untouched when none is
    declared. Every literal the fold reads for a path position passes through here."""
    return join_prefix(None, literal, context.path_join)
