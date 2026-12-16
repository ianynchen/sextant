"""Decides per environment whether each bean-presence condition is met."""

import json
from typing import Any

from sextant.application.resolve.rules.active_profiles import COMPOSITION
from sextant.application.resolve.rules.condition_evidence import (
    condition_expression_of,
    strings,
    verdict_of,
)
from sextant.application.resolve.rules.condition_types import (
    FACTORY,
    FAILS,
    HOLDS,
    PRESENCE,
    PROFILE,
    UNRESOLVED,
    ActiveProfiles,
    ConditionModel,
    Presence,
    Registration,
)
from sextant.domain.symbols import bare_descriptor

# Every bean-presence verdict's resolution and reason (spec §2c, decision 2 as ruled): the
# search sees the definitions registered so far (CP-44 row 3), and this pass sees only the
# module's own — a library, or the order the container reads the module in, may differ.
PARTIAL = "partial"
ON_MODULE_BEANS = (
    "decided from this module's beans only; a library or the processing order may differ"
)
# An open verdict says it is open, and why, before the competitor list names who left it so.
_NOT_DECIDED = "not decided from this module's beans"
_COMPETITOR_OPEN = "a competing bean's own existence here is open"
# The separator between a presence verdict's reason and its competitor list (JSON), so a
# machine splits the evidence once and the documents word the list.
COMPETITORS = "; competitors: "
# CP-44 row 1: with no type, name or annotation the type is deduced from a factory method's
# return type, and anywhere else `validate` refuses the use.
_NO_CRITERION = (
    "names no type, name or annotation, which the container refuses outside a factory method"
)
_TYPE_VARIABLE = "the factory method returns a type variable, so the type checked is not known"


def presence_key(holder: str, model: ConditionModel, args: dict[str, Any]) -> tuple[str, str, str]:
    return holder, model.annotation, json.dumps(args, sort_keys=True)


def _listed(members: dict[str, Any], attrs: str, args: dict[str, Any]) -> list[str]:
    """Every value the use gives under any attribute `members[attrs]` names, once, sorted."""
    return sorted(
        {value for attr in members.get(attrs, ()) for value in strings(args.get(str(attr)))}
    )


# A criterion's state against the competitors that match it: one exists there (`_MET`), none
# does or could (`_UNMET`), or which is not known (`UNRESOLVED`); None while a competitor's
# own verdict is still being decided.
_MET = "met"
_UNMET = "unmet"


def presence_verdicts(
    registrations: list[Registration],
    ancestors: dict[str, list[str]],
    config: dict[str, dict[str, str | None]],
    environments: list[str],
    active: dict[str, ActiveProfiles],
    default_environment: str,
    reading: str,
) -> dict[tuple[str, str, str], Presence]:
    """Every bean-presence condition the module's bean definitions carry, judged per
    environment from those definitions alone (spec §2c, decision 2; CP-44 rows 1-3).

    A condition's CRITERIA are each type of `type_attrs` (one set, row 2), each name of
    `name_attrs` and each annotation of `annotation_attrs` — or, with none of them on a
    factory method, the method's declared return type (row 1). Its COMPETITORS are the
    module's other bean definitions that register a DIFFERENT class (ruled at review: the
    condition asks whether ANOTHER bean of the type exists; OR across one class's own routes
    is `bean_presence`'s): one matches a type when the type it is matched by is that type or
    a subtype (`type_hierarchy`), a name when its bean name is that name, an annotation when
    its type carries it. A condition on a class is judged before that class's own factory
    methods are read (row 4), so they are no competitor of it. A competitor EXISTS in an
    environment where every condition on it holds — its own presence conditions too — so the
    verdicts are decided together, in memory, in rounds until nothing changes:

    * `missing` (`isAnyMatched`) fails where some criterion has a competitor that exists,
      holds where no criterion has one that exists or could, and is `unresolved` otherwise;
    * `present` (`isAllMatched`) holds where every criterion has a competitor that exists,
      fails where some criterion has none that exists or could, `unresolved` otherwise.

    Conditions still undecided when nothing changes wait on each other through their
    competitors. Each closed loop of them (one waiting on nothing outside itself) is settled
    by its shape: a loop of `present` conditions alone FAILS — the first the container reads
    finds the others not yet registered (row 3), so no order lets one in — and is decided
    with the model's `present_cycle_reason`; a loop holding a `missing` one keeps whichever
    is read first, so it is `unresolved` with `order_reason`. Then the rounds resume.

    Every decided verdict is `partial`, with the stated reason; every verdict's evidence ends
    with `COMPETITORS` and a sorted JSON list of the competitors that decided it or left it
    open, each `{bean, via, holds}` and a `note` where its conditions name a profile no
    environment of the module is. Cost: one pass over the definitions per condition to find
    its competitors, then rounds over (condition, environment) pairs — no table read."""
    by_symbol = {registration.symbol: registration for registration in registrations}
    closure: dict[str, frozenset[str]] = {}

    def supertypes(bare: str) -> frozenset[str]:
        if bare not in closure:
            seen: set[str] = set()
            pending = [bare]
            while pending:
                current = pending.pop()
                if current not in seen:
                    seen.add(current)
                    pending.extend(ancestors.get(current, ()))
            closure[bare] = frozenset(seen)
        return closure[bare]

    # Each (definition, environment)'s verdict on the conditions this phase does not judge,
    # and the profiles its conditions name that no environment of the module is.
    base: dict[str, dict[str, str]] = {}
    unseen: dict[str, list[str]] = {}
    for registration in registrations:
        unjudged: dict[str, str] = {}
        others = [
            (found, *condition_expression_of(found, args))
            for _, found, args in registration.conditions
            if found.kind != PRESENCE
        ]
        for environment in environments:
            states = [
                verdict_of(
                    found,
                    kind,
                    expression,
                    environment,
                    config.get(environment, {}),
                    active[environment],
                    default_environment,
                    reading,
                )[0]
                for found, kind, expression in others
            ]
            unjudged[environment] = (
                FAILS
                if FAILS in states
                else HOLDS
                if all(state == HOLDS for state in states)
                else UNRESOLVED
            )
        base[registration.symbol] = unjudged
        unseen[registration.symbol] = sorted(
            {
                name
                for _, kind, expression in others
                if kind == PROFILE
                for raw in expression["expressions"]
                if not any(char in COMPOSITION for char in str(raw))
                and (name := str(raw).strip().lstrip("!").strip())
                and name not in environments
                # A profile active, or possibly active, somewhere is no missing environment.
                and not any(
                    name in found.known or name in found.unknown or found.otherwise
                    for found in active.values()
                )
            }
        )

    expressions: dict[tuple[str, str, str], dict[str, Any]] = {}
    modes: dict[tuple[str, str, str], str] = {}
    criteria: dict[tuple[str, str, str], list[list[tuple[str, bool]]]] = {}
    reasons: dict[tuple[str, str, str], str] = {}
    # The model's wording for a closed loop, per shape (see above; CP-44 row 3).
    loop_reasons: dict[tuple[str, str, str], tuple[str, str]] = {}
    held: dict[str, list[tuple[str, str, str]]] = {}
    for registration in registrations:
        for holder, found, args in registration.conditions:
            if found.kind != PRESENCE:
                continue
            key = presence_key(holder, found, args)
            held.setdefault(registration.symbol, []).append(key)
            if key in expressions:
                continue
            members = found.members
            types = [bare_descriptor(v) for v in _listed(members, "type_attrs", args)]
            names = _listed(members, "name_attrs", args)
            annotations = [bare_descriptor(v) for v in _listed(members, "annotation_attrs", args)]
            if not (types or names or annotations):
                factory = by_symbol.get(holder)
                if factory is None or factory.route != FACTORY:
                    reasons[key] = _NO_CRITERION
                elif factory.registered is None:
                    reasons[key] = _TYPE_VARIABLE
                else:
                    types = [factory.registered]
            modes[key] = str(members["mode"])
            expressions[key] = {
                "annotation": found.annotation,
                "mode": modes[key],
                "types": types,
                "names": names,
                "annotations": annotations,
            }
            loop_reasons[key] = (
                str(members["order_reason"]),
                str(members["present_cycle_reason"]),
            )
            # The definitions the condition is on — the holder itself, or a class and its
            # own factory methods — and the classes they register.
            own = [other for other in registrations if holder in (other.symbol, other.owner)]
            same = frozenset().union(*(other.beans for other in own))
            competitors = [
                other
                for other in registrations
                if holder not in (other.symbol, other.owner) and not (other.beans & same)
            ]
            criteria[key] = [
                *(
                    [
                        (other.symbol, True)
                        for other in competitors
                        if other.registered is not None and wanted in supertypes(other.registered)
                    ]
                    for wanted in types
                ),
                *(
                    [
                        (other.symbol, other.name is not None)
                        for other in competitors
                        if other.name is None or other.name == wanted
                    ]
                    for wanted in names
                ),
                *(
                    [(other.symbol, True) for other in competitors if wanted in other.annotations]
                    for wanted in annotations
                ),
            ]

    verdict: dict[tuple[str, str, str], dict[str, str | None]] = {
        key: {environment: UNRESOLVED if key in reasons else None for environment in environments}
        for key in expressions
    }
    # (condition, environment) pairs a closed loop settled, and which wording it took.
    looped: dict[tuple[tuple[str, str, str], str], str] = {}

    def exists(symbol: str, environment: str) -> str | None:
        states: list[str | None] = [base[symbol][environment]]
        states.extend(verdict[key][environment] for key in held.get(symbol, ()))
        if FAILS in states:
            return FAILS
        if None in states:
            return None
        return HOLDS if all(state == HOLDS for state in states) else UNRESOLVED

    def judge(key: tuple[str, str, str], environment: str, absent: bool = False) -> str | None:
        """The verdict where it is decided, None while a competitor is; `absent` reads every
        undecided competitor as not registered — a closed loop's own members, as the first
        one the container reads sees them."""
        states: list[str | None] = []
        for matches in criteria[key]:
            found = [(exists(symbol, environment), sure) for symbol, sure in matches]
            if absent:
                found = [(FAILS if state is None else state, sure) for state, sure in found]
            if any(state == HOLDS and sure for state, sure in found):
                states.append(_MET)
            elif all(state == FAILS for state, _ in found):
                states.append(_UNMET)
            elif any(state is None for state, _ in found):
                states.append(None)
            else:
                states.append(UNRESOLVED)
        decisive, needed = (_MET, _UNMET) if modes[key] == "missing" else (_UNMET, _MET)
        if decisive in states:
            return FAILS
        if all(state == needed for state in states):
            return HOLDS
        return None if None in states else UNRESOLVED

    def waits_on(key: tuple[str, str, str], environment: str) -> set[tuple[str, str, str]]:
        return {
            other
            for matches in criteria[key]
            for symbol, _ in matches
            if exists(symbol, environment) is None
            for other in held.get(symbol, ())
            if verdict[other][environment] is None
        }

    def closed_loops(environment: str, waiting: list[tuple[str, str, str]]) -> list[list[Any]]:
        """The loops among `waiting` that wait on nothing outside themselves."""
        reach: dict[tuple[str, str, str], set[tuple[str, str, str]]] = {}
        for start in waiting:
            seen = {start}
            frontier = [start]
            while frontier:
                for other in waits_on(frontier.pop(), environment):
                    if other not in seen:
                        seen.add(other)
                        frontier.append(other)
            reach[start] = seen
        loops: list[list[Any]] = []
        for start in waiting:
            loop = {other for other in reach[start] if start in reach[other]}
            if loop == reach[start] and sorted(loop) not in loops:
                loops.append(sorted(loop))
        return loops

    pending = sorted(
        (key, environment)
        for key, per_environment in verdict.items()
        for environment, state in per_environment.items()
        if state is None
    )
    while pending:
        decided = []
        for key, environment in pending:
            state = judge(key, environment)
            if state is not None:
                verdict[key][environment] = state
                decided.append((key, environment))
        if not decided:
            for environment in environments:
                waiting = [key for key, at in pending if at == environment]
                for loop in closed_loops(environment, waiting):
                    if all(modes[key] == "present" for key in loop):
                        settled = {key: judge(key, environment, absent=True) for key in loop}
                        for key, state in settled.items():
                            verdict[key][environment] = state or UNRESOLVED
                            if state == FAILS:
                                looped[(key, environment)] = loop_reasons[key][1]
                    else:
                        for key in loop:
                            verdict[key][environment] = UNRESOLVED
                            looped[(key, environment)] = loop_reasons[key][0]
                    decided.extend((key, environment) for key in loop)
        done = set(decided)
        pending = [item for item in pending if item not in done]

    def deciders(key: tuple[str, str, str], environment: str) -> list[dict[str, str | None]]:
        """The competitors that decided the verdict — those that exist where one existing
        decides it, every one matched where none existing decides it — or left it open."""
        final = verdict[key][environment]
        mode = modes[key]
        chosen: set[str] = set()
        for matches in criteria[key]:
            found = [(symbol, sure, exists(symbol, environment)) for symbol, sure in matches]
            present = [symbol for symbol, sure, state in found if state == HOLDS and sure]
            if final == UNRESOLVED:
                chosen.update(symbol for symbol, _, state in found if state != FAILS)
            elif (mode, final) in (("missing", FAILS), ("present", HOLDS)):
                chosen.update(present)
            elif mode == "missing" or not present:
                chosen.update(symbol for symbol, _, _ in found)
        entries: list[dict[str, str | None]] = []
        for symbol in chosen:
            other = by_symbol[symbol]
            state = exists(symbol, environment) or UNRESOLVED
            for bean in sorted(other.beans) or [other.registered or symbol]:
                entry: dict[str, str | None] = {
                    "bean": bean,
                    "via": symbol if other.route == FACTORY else None,
                    "holds": state,
                }
                notes = [
                    f"profile `{name}` is named but this module has no `{name}` environment"
                    for name in unseen[symbol]
                ]
                if notes:
                    entry["note"] = "; ".join(notes)
                entries.append(entry)
        return sorted(entries, key=lambda entry: (entry["bean"] or "", entry["via"] or ""))

    judged: dict[tuple[str, str, str], Presence] = {}
    for key, per_environment in verdict.items():
        stated: dict[str, tuple[str, str, str]] = {}
        for environment, final in per_environment.items():
            listed = COMPETITORS + json.dumps(deciders(key, environment), sort_keys=True)
            loop_reason = looped.get((key, environment))
            if final in (HOLDS, FAILS):
                reason = ON_MODULE_BEANS + (f"; {loop_reason}" if loop_reason else "")
                stated[environment] = (str(final), PARTIAL, reason + listed)
                continue
            reason = reasons.get(key) or loop_reason or _COMPETITOR_OPEN
            stated[environment] = (UNRESOLVED, UNRESOLVED, f"{_NOT_DECIDED}: {reason}{listed}")
        judged[key] = Presence(expression=expressions[key], verdicts=stated)
    return judged
