"""Reads what a `scheduled_chain` catalog says (D02 §2): the record the engine runs on, or the
refusal of a malformed one."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.scheduled_chain.model import (
    RESOLVED,
    JobRules,
    KeyBuilder,
    LiteralExpression,
    Method,
    Pairing,
    Schedule,
)
from sextant.application.resolve.shapes.call_words import FieldSources, field_sources_of
from sextant.application.resolve.shapes.chain_entries import (
    NO_CHAIN,
    ChainWords,
    JoinFilter,
    chain_words,
    check_chain_names,
    checked,
    roots_of,
    steps_of,
    terminals_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.domain.symbols import method_type_descriptor, type_descriptor

_KINDS = "kinds"
_LITERAL_EXPRESSION = "literal_expression"
_DEFAULT_GROUP = "default_group"
_DEFAULT_SCHEDULE = "default_schedule"
# The job keys (spec §3c), each its own catalog key.
_JOB_ROOT = "job_root"
_JOB_IDENTITY_STEP = "job_identity_step"
_FOR_JOB = "for_job"
_JOB_KEY = "job_key"
_PAIRING = "pairing"
_ENTRY_METHOD = "entry_method"
_SUPERTYPE_DISPATCH = "supertype_dispatch"
_ARG = re.compile(r"^arg(\d+)$")


@dataclass(frozen=True)
class ScheduledChainWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write."""

    # The chain that builds a trigger, and the chain that builds a job (`_walks`).
    chain: ChainWords
    job_chain: ChainWords
    job_rules: JobRules
    # The builder a schedule's chain starts on -> the kind word a row carries.
    kinds: Mapping[str, str]
    literal_expression: LiteralExpression
    # The group a key written without one is in.
    default_group: str
    # The schedule a trigger handed none runs on, as a row writes it.
    default_schedule: Schedule
    # Which annotations carry the configured value a field holds (`shapes/field_ladder.py`).
    # None: no field is read.
    field_sources: FieldSources | None


def words_of(catalog: Catalog) -> ScheduledChainWords | None:
    """None for a catalog of in-process dispatch: no engine runs it
    (`declared_catalogs._reads_by_a_later_pass`), and the pass that reads its chain asks for
    `chain_words` itself, so the words of a job and a schedule are not demanded of it."""
    if catalog.dispatch is not None and "key" in catalog.dispatch:
        return None
    check_chain_names(catalog)
    kinds, literal, default_group, default_schedule = _schedule_words(catalog)
    rules = _job_rules(catalog)
    chain, job_chain = _walks(catalog, rules.pairing)
    return ScheduledChainWords(
        chain=chain,
        job_chain=job_chain,
        job_rules=rules,
        kinds=kinds,
        literal_expression=literal,
        default_group=default_group,
        default_schedule=default_schedule,
        field_sources=field_sources_of(catalog),
    )


def _walks(catalog: Catalog, pairings: tuple[Pairing, ...]) -> tuple[ChainWords, ChainWords]:
    """The catalog's two chains as the chain walk reads them, each checked: the trigger chain,
    whose steps gain the `for_job` overloads and whose terminal gains the pairing calls as an
    execute-join (`terminal_via_argument`), so each end lists the calls that pair its trigger;
    and the job chain, from `job_root` with `job_identity_step`, ending where the trigger chain
    ends. Both are the catalog's own words, rearranged for the one walk every builder
    catalog uses — nothing here walks a chain. `_job_rules` checked the blocks read here."""
    matches = catalog.matches
    root = matches[_JOB_ROOT]
    words = chain_words(catalog, matches[_FOR_JOB])
    join = JoinFilter(
        owners=tuple(sorted({owner for pairing in pairings for owner in pairing.owners})),
        methods=tuple(sorted({pairing.method for pairing in pairings})),
    )
    plain = words.terminals.bare
    paired = {**words.terminals.via_argument, **dict.fromkeys(plain, join)}
    trigger = replace(words, terminals=replace(words.terminals, via_argument=paired))
    job = replace(
        NO_CHAIN,
        roots=roots_of([{"owner": root["owner"], "method": root["method"]}], catalog),
        steps=steps_of([matches[_JOB_IDENTITY_STEP]], catalog),
        terminals=terminals_of(plain, catalog),
    )
    return trigger, checked(job, catalog)


def _schedule_words(
    catalog: Catalog,
) -> tuple[dict[str, str], LiteralExpression, str, Schedule]:
    """`kinds`, `literal_expression`, `default_group` and `default_schedule`, refused when
    malformed — each reaches a published column, where a typo is indistinguishable from an
    observation (the `scheduled_work.words_of` precedent). The chain's own keys are the
    walk's to check (`_walks`)."""
    matches = catalog.matches
    kinds = matches.get(_KINDS)
    if not (
        isinstance(kinds, dict)
        and kinds
        and all(isinstance(owner, str) and isinstance(kind, str) for owner, kind in kinds.items())
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_KINDS}` must be a non-empty mapping of "
            f"`builder type: kind word`, got {kinds!r} (D02 §2's `scheduled_chain` style)"
        )
    owned = {
        symbol: str(kind)
        for owner, kind in kinds.items()
        for symbol in catalog_symbols(owner, f"{catalog.source}: {_KINDS}")
    }
    literal = matches.get(_LITERAL_EXPRESSION)
    if not (
        isinstance(literal, dict)
        and isinstance(literal.get("method"), str)
        and isinstance(literal.get("arg"), int)
        and not isinstance(literal.get("arg"), bool)
        and literal["arg"] >= 0
        and (literal.get("descriptor") is None or isinstance(literal.get("descriptor"), str))
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_LITERAL_EXPRESSION}` must be "
            f"`{{owner, method, arg, descriptor?}}` with `arg` an argument index, got "
            f"{literal!r} (D02 §2's `scheduled_chain` style)"
        )
    default_group = matches.get(_DEFAULT_GROUP)
    if not isinstance(default_group, str) or not default_group:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_DEFAULT_GROUP}` must name the group a key "
            f"written without one is in, got {default_group!r} (D02 §2's `scheduled_chain` "
            f"style)"
        )
    default = matches.get(_DEFAULT_SCHEDULE)
    default_owners = (
        catalog_symbols(default.get("owner"), f"{catalog.source}: {_DEFAULT_SCHEDULE}.owner")
        if isinstance(default, dict)
        else ()
    )
    if not (
        isinstance(default, dict)
        and isinstance(default.get("method"), str)
        and len(default_owners) == 1
        and default_owners[0] in owned
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_DEFAULT_SCHEDULE}` must be `{{owner, "
            f"method}}`, the static factory the framework builds a trigger's schedule with "
            f"where none is handed to it, its owner one of `{_KINDS}`, got {default!r} (D02 "
            f"§2's `scheduled_chain` style)"
        )
    return (
        owned,
        LiteralExpression(
            owners=catalog_symbols(
                literal.get("owner"), f"{catalog.source}: {_LITERAL_EXPRESSION}.owner"
            ),
            method=literal["method"],
            descriptor=literal.get("descriptor"),
            arg=literal["arg"],
        ),
        default_group,
        # Written as the chain it stands for, a root with no argument (ruling 4).
        Schedule(owned[default_owners[0]], f"{default['method']}()", RESOLVED),
    )


def _job_rules(catalog: Catalog) -> JobRules:
    """The job keys (spec §3c), refused when malformed, on the same terms as
    `_schedule_words`: each decides which job a published row names, where a typo would read
    as an observation. The `for_job` and `job_identity_step` entries are chain-walk steps,
    checked as every step is (`_walks`)."""
    matches = catalog.matches
    where = f"loading catalog {catalog.source}"
    root = matches.get(_JOB_ROOT)
    if not (
        isinstance(root, dict)
        and isinstance(root.get("owner"), str | list)
        and isinstance(root.get("method"), str)
        and _slot(root.get("class_arg")) is not None
    ):
        raise CatalogError(
            f"{where}: `{_JOB_ROOT}` must be `{{owner, method, class_arg: argN}}`, got "
            f"{root!r} (D02 §2's `scheduled_chain` style)"
        )
    identity = matches.get(_JOB_IDENTITY_STEP)
    for_job = matches.get(_FOR_JOB)
    if not isinstance(identity, dict) or not (
        isinstance(for_job, list) and all(isinstance(step, dict) for step in for_job)
    ):
        raise CatalogError(
            f"{where}: `{_JOB_IDENTITY_STEP}` must be one chain step and `{_FOR_JOB}` a list "
            f"of them, got {identity!r} and {for_job!r} (D02 §2's `scheduled_chain` style)"
        )
    return JobRules(
        class_arg=int(str(_slot(root["class_arg"]))),
        key_builders=tuple(_key_builder(entry, where) for entry in _list(matches, _JOB_KEY, where)),
        pairing=tuple(_pairing(entry, where) for entry in _list(matches, _PAIRING, where)),
        entry=_method(matches.get(_ENTRY_METHOD), f"{where}: `{_ENTRY_METHOD}`"),
        templates={
            type_descriptor(str(entry["supertype"])): _method(
                entry.get("calls"), f"{where}: `{_SUPERTYPE_DISPATCH}[].calls`"
            )
            for entry in _list(matches, _SUPERTYPE_DISPATCH, where)
            if _named_type(entry.get("supertype"), f"{where}: `{_SUPERTYPE_DISPATCH}`")
        },
    )


def _slot(value: Any) -> int | None:
    """`argN`'s N, or None for anything else."""
    match = _ARG.match(value) if isinstance(value, str) else None
    return int(match.group(1)) if match else None


def _list(matches: Mapping[str, Any], key: str, where: str) -> list[dict[str, Any]]:
    entries = matches.get(key)
    if not (isinstance(entries, list) and entries and all(isinstance(e, dict) for e in entries)):
        raise CatalogError(
            f"{where}: `{key}` must be a non-empty list of mappings, got {entries!r} (D02 §2's "
            f"`scheduled_chain` style)"
        )
    return entries


def _named_type(value: Any, where: str) -> bool:
    if not isinstance(value, str) or not value:
        raise CatalogError(f"{where}: `supertype` must be one dotted type name, got {value!r}")
    return True


def _method(declared: Any, where: str) -> Method:
    """`{name, parameters, returns}` — `jakarta-servlet.yml`'s `{name, parameters}` method
    selector, with the return type the JVM's resolution also matches on — as the name and
    JVM descriptor `dispatch.py` resolves."""
    if not (
        isinstance(declared, dict)
        and isinstance(declared.get("name"), str)
        and isinstance(declared.get("parameters"), list)
        and all(isinstance(parameter, str) for parameter in declared["parameters"])
        and isinstance(declared.get("returns"), str)
    ):
        raise CatalogError(
            f"{where} must be `{{name, parameters: [dotted types], returns: dotted type}}`, "
            f"got {declared!r} (D02 §2's `scheduled_chain` style)"
        )
    return Method(
        name=declared["name"],
        descriptor=method_type_descriptor(declared["parameters"], declared["returns"]),
    )


def _pairing(entry: dict[str, Any], where: str) -> Pairing:
    job, trigger = _slot(entry.get("job")), _slot(entry.get("trigger"))
    if not (
        isinstance(entry.get("method"), str)
        and isinstance(entry.get("descriptor"), str)
        and job is not None
        and trigger is not None
    ):
        raise CatalogError(
            f"{where}: a `{_PAIRING}` entry must be `{{owner, method, descriptor, job: argN, "
            f"trigger: argN}}`, got {entry!r} (D02 §2's `scheduled_chain` style)"
        )
    return Pairing(
        owners=catalog_symbols(entry.get("owner"), f"{where}: {_PAIRING}[].owner"),
        method=entry["method"],
        descriptor=entry["descriptor"],
        job=job,
        trigger=trigger,
    )


def _key_builder(entry: dict[str, Any], where: str) -> KeyBuilder:
    name = _slot(entry.get("name"))
    group = _slot(entry.get("group")) if "group" in entry else None
    if (
        not isinstance(entry.get("method"), str)
        or name is None
        or ("group" in entry and group is None)
    ):
        raise CatalogError(
            f"{where}: a `{_JOB_KEY}` entry must be `{{owner, method, name: argN, group?: "
            f"argN}}`, got {entry!r} (D02 §2's `scheduled_chain` style)"
        )
    return KeyBuilder(
        owners=catalog_symbols(entry.get("owner"), f"{where}: {_JOB_KEY}[].owner"),
        method=entry["method"],
        name=name,
        group=group,
    )
