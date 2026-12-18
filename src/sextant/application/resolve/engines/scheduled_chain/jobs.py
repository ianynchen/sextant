"""Follows the walk from one argument to job identities."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.beans import Unresolved, injected_bean
from sextant.application.resolve.base.value_index import LITERAL, STRING, SYMBOL, Answer
from sextant.application.resolve.engines.scheduled_chain.model import (
    GROUP,
    NAME,
    UNREAD_ENDS,
    Context,
)
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.call_facts import declared_parameters_of
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_match import site_key
from sextant.application.resolve.values import (
    PRODUCER,
    Path,
    producer_paths,
    resolve_positions,
)
from sextant.domain.symbols import method_descriptor


def trigger_paths(
    consumer: Mapping[str, Any], slot: int, end: ChainEnd, context: Context
) -> list[Path]:
    """The paths by which the value walk from `consumer`'s argument at `slot` reaches
    `end`'s own `build()`: a pairing call joins the trigger it is handed in its trigger
    argument, on each such path."""
    if end.terminal is None:
        return []
    terminal = site_key(end.terminal)
    return [
        path
        for producer, path in producer_paths(
            context.index,
            consumer,
            slot,
            replace(PRODUCER, declared=context.built, past_accessors=context.dispatch.ancestors),
        )
        if (producer.caller, producer.ordinal) == terminal
    ]


def built_jobs(
    site: Mapping[str, Any], slot: int, context: Context
) -> list[tuple[ChainEnd | None, Path]]:
    """The job chains whose `build()` the value walk from `site`'s argument at `slot`
    reaches, in this method or across returns and parameters, each with its path.

    An accessor on the built detail is let past (`past_accessors`): RuoYi's
    `jobDetail.getJobDataMap().put(KEY, job)` does not change which `build()` made it.
    `trigger_paths` asks the same question of the trigger and walks the same way.

    **A path the walk answers `escapes` is a job on that path that cannot be read: `None`**
    (the user's ruling of 2026-11-02, rule 4's own row with an unknown part), so the pairing
    still gives that path its row, naming no job, rather than losing it."""
    ends = {site_key(job.terminal): job for job in context.job_ends if job.terminal}
    found: list[tuple[ChainEnd | None, Path]] = []
    for producer, path in producer_paths(
        context.index,
        site,
        slot,
        replace(PRODUCER, declared=context.built, past_accessors=context.dispatch.ancestors),
    ):
        if producer.reason in UNREAD_ENDS:
            found.append((None, path))
        elif (
            producer.caller is not None
            and producer.ordinal is not None
            and (producer.caller, producer.ordinal) in ends
        ):
            found.append((ends[(producer.caller, producer.ordinal)], path))
    return found


def injected_jobs(site: Mapping[str, Any], slot: int, context: Context) -> list[ChainEnd]:
    """The job chain a `@Bean` method's own parameter is injected with (Controller ruling
    R2): Spring calls a factory method with the bean it picks for each parameter, by the
    bean model's rungs (`beans.injected_bean`), and the job is the chain that bean's own
    method builds and returns. None for an argument that is not a parameter, or a method
    that declares no bean — nothing injects it."""
    arguments = site["arguments"] or []
    argument = arguments[slot] if slot < len(arguments) else None
    caller = str(site["caller"])
    beans = context.beans
    if (
        beans is None
        or not isinstance(argument, Mapping)
        or argument.get("kind") != "parameter"
        or not isinstance(argument.get("value"), int)
        or beans.bean_called(caller) is None
    ):
        return []
    bean = injected_bean(
        beans,
        caller,
        context.workspace.once(declared_parameters_of).get(caller, ()),
        int(argument["value"]),
        context.catalog.bean_model,
    )
    if isinstance(bean, Unresolved) or bean.method is None:
        return []
    returned = {
        entry.get("source") for _, entry in context.index.returned.values.get(bean.method, ())
    }
    return [
        job
        for job in context.job_ends
        if job.caller == bean.method
        and job.terminal is not None
        and job.terminal["result"] in returned
    ]


def built_keys(
    site: Mapping[str, Any], slot: int, context: Context
) -> list[tuple[str | None, Path]]:
    """The keys a `JobKey` argument is built from, each with the path the walk took to it:
    the value walk to the catalog's `job_key` call that made it, and that call's name and
    group as constants on that path. A key handed into a helper by several callers is one
    key per caller, and the path keeps each with its own caller's other arguments. A path the
    walk answers `escapes` is a key it cannot read, `None`: its row stays, naming no job
    (the user's ruling of 2026-11-02)."""
    declared = frozenset(
        (owner, builder.method)
        for builder in context.rules.key_builders
        for owner in builder.owners
    )
    keys: list[tuple[str | None, Path]] = []
    for producer, path in producer_paths(
        context.index, site, slot, replace(PRODUCER, declared=declared)
    ):
        if producer.reason in UNREAD_ENDS:
            keys.append((None, path))
            continue
        if producer.caller is None or producer.ordinal is None or producer.identity is None:
            continue
        built = context.index.calls.sites[(producer.caller, producer.ordinal)]
        for builder in context.rules.key_builders:
            if producer.identity[0] not in builder.owners or producer.identity[1] != builder.method:
                continue
            group = builder.group
            arity = len(built["arguments"] or [])
            key = _key_at(
                (built, builder.name) if builder.name < arity else None,
                (built, group) if group is not None and group < arity else None,
                context,
                within=path,
            )
            if key is not None:
                keys.append((key, path))
    return keys


def job_class_of(answer: Answer | None) -> tuple[str | None, bool]:
    """`(class, narrowed)` for one answer for the job root's class argument — a class
    literal by its bare type; None for anything else."""
    if (
        answer is not None
        and answer.kind == LITERAL
        and answer.literal_kind == SYMBOL
        and not answer.inexact
    ):
        return str(answer.value), answer.narrowed
    return None, False


def job_handler_of(job_class: str, context: Context) -> str | None:
    """The body Quartz runs for an instance of `job_class` (§3c, DR-6): the entry method's
    body by the JVM's own dispatch rule; where that is in a jar, the method the catalog
    says that jar type's template calls on the subclass, resolved the same way; else
    None. The module-prefixed symbol of the one body read, as every handler is spelled."""
    dispatch = context.dispatch
    method = context.rules.entry
    declaring, _ = dispatch.resolve(job_class, method.name, method.descriptor)
    if declaring is None:
        template = context.rules.templates.get(
            dispatch.boundary(job_class, method.name, method.descriptor) or ""
        )
        if template is None:
            return None
        method = template
        declaring, _ = dispatch.resolve(job_class, method.name, method.descriptor)
        if declaring is None:
            return None
    bodies = dispatch.bodies.get(method_descriptor(declaring, method.name, method.descriptor), [])
    return bodies[0] if len(bodies) == 1 else None


def captured_key(
    name: Mapping[str, Any] | None, group: Mapping[str, Any] | None, context: Context
) -> str | None:
    """The key two captures name, `group.name` (`_key_at`)."""
    return _key_at(position_of(name, context), position_of(group, context), context)


def captured_keys(
    name: Mapping[str, Any] | None,
    group: Mapping[str, Any] | None,
    context: Context,
    within: Path | None = None,
) -> set[str]:
    """Every key two captures name on some path (`_keys_at`), within `within` where given."""
    return _keys_at(position_of(name, context), position_of(group, context), context, within)


def _key_at(
    name: tuple[Mapping[str, Any], int] | None,
    group: tuple[Mapping[str, Any], int] | None,
    context: Context,
    within: Path | None = None,
) -> str | None:
    """`group.name` where the walk reads both as one string each, on every path (within
    `within`, where given); a key with no group is in the default group (Quartz's `Key`,
    CP-55 rows 10-18). NULL for no name, or a key read at runtime."""
    names = _keys_at(name, group, context, within)
    return names.pop() if len(names) == 1 else None


def _keys_at(
    name: tuple[Mapping[str, Any], int] | None,
    group: tuple[Mapping[str, Any], int] | None,
    context: Context,
    within: Path | None = None,
) -> set[str]:
    """Each `group.name` the walk reads as one string each on some path (within `within`,
    where given): one where every path agrees, several where they differ, none for no name
    or a key read at runtime."""
    if name is None:
        return set()
    positions = {NAME: name}
    if group is not None:
        positions[GROUP] = group
    return {
        key
        for answers in resolve_positions(context.index, positions, within=within)
        if (key := key_of(answers, context)) is not None
    }


def key_of(answers: Mapping[str, Answer], context: Context) -> str | None:
    """`group.name` on one path, where it reads both as one string each; a name with no
    group is in the default group. NULL for no name, or a key read at runtime."""
    if NAME not in answers:
        return None
    name = _constant(answers[NAME])
    group = _constant(answers[GROUP]) if GROUP in answers else context.default_group
    return None if name is None or group is None else f"{group}.{name}"


def position_of(
    argument: Mapping[str, Any] | None, context: Context
) -> tuple[Mapping[str, Any], int] | None:
    """The `(site, slot)` a capture was read at (`chain_captures.captured_at`), or None for a
    capture the chain does not carry, or one at a position its call does not have."""
    if not isinstance(argument, Mapping) or CAPTURED_AT not in argument:
        return None
    caller, ordinal, slot = argument[CAPTURED_AT]
    site = context.index.calls.sites.get((str(caller), int(str(ordinal))))
    return None if site is None else (site, int(slot))


def _constant(answer: Answer | None) -> str | None:
    """A string the code states, exactly: one literal, not one of several candidates and not
    a value derived from one."""
    if (
        answer is None
        or answer.kind != LITERAL
        or answer.literal_kind != STRING
        or answer.inexact
        or answer.narrowed
    ):
        return None
    return str(answer.value)
