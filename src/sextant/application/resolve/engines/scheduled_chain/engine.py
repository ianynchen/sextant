"""Writes the rows of every trigger chain."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.beans import (
    bean_table,
)
from sextant.application.resolve.config import config_model_of, placeholder_rule
from sextant.application.resolve.dispatch import dispatch_of
from sextant.application.resolve.engines.scheduled_chain.catalog_words import (
    _job_rules,
    _validated,
    _walks,
)
from sextant.application.resolve.engines.scheduled_chain.jobs import (
    _built_jobs,
    _handler,
    _job_class,
    _key,
    _key_of,
    _keys,
    _position,
)
from sextant.application.resolve.engines.scheduled_chain.model import (
    _CLASS,
    _GROUP,
    _JOB_DETAIL,
    _NAME,
    _NARROWED,
    _PARTIAL,
    _RESOLVED,
    _UNREAD_ENDS,
    _UNRESOLVED,
    _VALUE,
    TriggerEntry,
    _Context,
    _Schedule,
)
from sextant.application.resolve.engines.scheduled_chain.pairing import (
    _bound_name,
    _pairings,
    _Refusal,
)
from sextant.application.resolve.engines.scheduled_chain.schedules import (
    _expression,
    _schedules,
    _source,
)
from sextant.application.resolve.shapes.arguments import (
    field_facts,
)
from sextant.application.resolve.shapes.chains import ChainEnd, chain_ends, configuring_calls
from sextant.application.resolve.values import (
    Path,
    cached_value_index,
    producer_paths,
    resolve_positions,
)
from sextant.domain.symbols import (
    bare_descriptor,
)


def run(workspace: Workspace, catalog: Catalog, catalogs: Sequence[Catalog] | None = None) -> None:
    """Every entry `entries` derives, appended to `scheduled_work` in the walk's order
    (NFR-1). The table is emptied once per resolve by the pipeline, never here: the
    annotation engine writes to it too."""
    rows = [entry.row for entry in entries(workspace, catalog, catalogs)]
    workspace.derive("scheduled_work_insert", rows=rows)


def entries(
    workspace: Workspace, catalog: Catalog, catalogs: Sequence[Catalog] | None = None
) -> list[TriggerEntry]:
    """One entry per chain end the walk yields, or one per distinct schedule where the walk
    finds several on separate paths (§1c's multiplicity: several paths are several values),
    and per distinct handler where the job is several classes.

    `catalogs` is every catalog of the resolve, for the config model's placeholder opener
    (`config_model_of`, the choice the annotation engine and `resolved_schedules` make);
    a caller handing one catalog gets that catalog's model."""
    kinds, literal, default_group, default_schedule = _validated(catalog)
    rules = _job_rules(catalog)
    trigger_walk, job_walk = _walks(catalog, rules)
    ends = list(chain_ends(workspace, trigger_walk, pairs_every_send=True))
    if not ends:
        # Most modules build no trigger: nothing below is read for them (GUIDELINES §8.7).
        return []
    opener = placeholder_rule(config_model_of(catalogs if catalogs is not None else [catalog]))[0][
        "open"
    ]
    index = cached_value_index(
        workspace,
        catalog.not_hand_offs,
        catalog.hand_off_effects,
        catalog.bean_models,
        catalog.value_annotations,
        returns_arguments=catalog.returns_arguments,
    )
    job_ends = list(chain_ends(workspace, job_walk, pairs_every_send=True))
    context = _Context(
        workspace=workspace,
        catalog=catalog,
        index=index,
        kinds=kinds,
        literal=literal,
        default_group=default_group,
        default_schedule=default_schedule,
        opener=opener,
        field_sources=field_facts(workspace, catalog),
        # Every call identity the module makes, for naming the call a walk to the
        # expression stopped at (`_source`); the kinds' owners, for the call that built a
        # schedule (`_schedules`). Both read off the index the resolve already built.
        every_call=frozenset((str(s["owner"]), str(s["name"])) for s in index.sites.values()),
        builder_calls=frozenset(
            (str(s["owner"]), str(s["name"])) for s in index.sites.values() if s["owner"] in kinds
        ),
        # The calls the catalog declares `returns_receiver: true` on either walk, which
        # configure the builder they are called on (ruling 4, spec 2026-10-30): the chain
        # reader gathers one made on the builder in a statement of its own (`_schedules`).
        configuring=configuring_calls(trigger_walk, index.sites.values())
        | configuring_calls(job_walk, index.sites.values()),
        rules=rules,
        job_ends=job_ends,
        # The `build()` calls the two walks ended at, by identity: where a walk from a
        # pairing call's argument stops, so it names the built value and never reads past.
        built=frozenset(
            (str(end.terminal["owner"]), str(end.terminal["name"]))
            for end in (*ends, *job_ends)
            if end.terminal is not None
        ),
        dispatch=dispatch_of(workspace),
        # The container's beans, read only where a trigger names its job by a `JobDetail`.
        # No channel names: they answer only a reference typed as a message channel, and
        # what this reads is a job.
        beans=(
            bean_table(workspace, catalog, frozenset())
            if any(_JOB_DETAIL in end.captures for end in ends)
            else None
        ),
    )
    by_key: dict[str, list[ChainEnd]] = {}
    for job in job_ends:
        key = _key(job.captures.get(_NAME), job.captures.get(_GROUP), context)
        if key is not None:
            by_key.setdefault(key, []).append(job)
    context = replace(context, jobs_by_key=by_key)
    return [entry for end in ends for entry in _entries_of(end, context)] + _unread_triggers(
        context
    )


@dataclass(frozen=True)
class _Found:
    """One path's row, before rows equal but for their resolution are one (`_entries_of`)."""

    name: str | None
    trigger: str | None
    expression: str | None
    resolution: str  # the expression's own
    source: str | None
    handler: str | None
    narrowed: bool
    # Every part above came from ONE binding of one read (`_on_paths`); False where they
    # were read apart (`_apart`), which is never `resolved`.
    tied: bool = True
    # The parts read apart that are NULL because the paths disagree on them, not because the
    # code states none (`_apart`), in the table's column order.
    untied: tuple[str, ...] = ()
    # Why the framework refuses the pairing call this row comes from (spec 2026-11-02 rule
    # 7, `_refusal`); None where it accepts it.
    refused: str | None = None
    # Whether the refusal is that the trigger is never stored at all: every call that would
    # store it is refused (review 2, M1), so the job `forJob` names never runs on it.
    never_stored: bool = False
    # Whether it refuses could not be decided (a job the walk cannot name on the binding
    # call's path): the row is no surer than `partial`.
    undecided: bool = False


def _entries_of(end: ChainEnd, context: _Context) -> Iterator[TriggerEntry]:
    """The rows of one chain end, one per distinct row the paths give.

    **A row is `resolved` only when every part of it comes from ONE binding of one read**
    (`_on_paths`): the trigger's key, the literal cron and the job's class, read together
    WITHIN the path the schedule took to the trigger and the path the trigger and the job
    took to the call that paired them (`_pairings`). So the `addJob(jobClass, cron)` helper
    two callers call is two rows, and a trigger built in `trigger(cron)` and scheduled by
    each of its callers keeps each caller's cron with that caller's job. A pairing no path
    can hold is read part by part (`_apart`), and such a row is never `resolved`.

    **A chain walked back across methods is read on the path that walk took** (`ChainEnd.
    path`, ruling 5, spec 2026-10-30): a trigger started in `base(n)` and built by each of
    its callers is one end per caller, and its key, read in the helper, is that caller's
    argument. So each schedule's path is joined with the end's, and a schedule on a path
    the end's disagrees with is not this end's."""
    pairings = _pairings(end, context)
    found: list[_Found] = []
    for schedule in _schedules(end.captures, context):
        if end.path is not None:
            on_end = schedule.path.joined(end.path)
            if on_end is None:
                continue
            schedule = replace(schedule, path=on_end)
        rows: list[_Found] = []
        for job, path, refusal in pairings:
            if path is None:
                rows.extend(_refused(_apart(end, schedule, job, context), refusal, context))
                continue
            anchor = schedule.path.joined(path)
            # A schedule and a pairing on paths that disagree are never one trigger's: no
            # row.
            if anchor is not None:
                rows.extend(
                    _refused(_on_paths(end, schedule, job, anchor, context), refusal, context)
                )
        # A schedule no pairing's path reaches is a trigger nothing on its path schedules:
        # its row names no job.
        found.extend(rows or _on_paths(end, schedule, None, schedule.path, context))
    # Neither a kind nor a job: the chain says nothing a reader could use (§3a), and a row
    # of NULLs would claim work nobody can name.
    found = [row for row in found if row.trigger is not None or row.handler is not None]
    # Classes on one branch (`narrowed` answers) reaching ONE body are one row at its own
    # resolution; reaching several, each row is `narrowed` (§3c).
    branched = {row.handler for row in found if row.narrowed}
    rows_by_key: dict[
        tuple[
            str | None, str | None, str | None, str | None, str | None, tuple[str, ...], str | None
        ],
        str,
    ] = {}
    for row in found:
        resolution = (
            _row_resolution(row.handler, row.narrowed and len(branched) > 1, row.resolution)
            # A trigger chain the walk back reached on an inexact path (spec 2026-11-02 rule 9,
            # review 3 re-review M-B) is kept, never surer than `partial`.
            if row.tied and not row.undecided and not end.inexact
            else _PARTIAL
        )
        named = f"trigger {row.name + ' ' if row.name else ''}"
        refused = (
            None
            if row.refused is None
            else f"{named}is never stored: every call that schedules it is refused, as it is "
            f"already bound to {row.refused}"
            if row.never_stored
            else f"{named}is already bound to {row.refused}"
        )
        key = (
            row.name,
            row.trigger,
            row.expression,
            row.source,
            row.handler,
            row.untied,
            refused,
        )
        # One body found exactly on one path and through a branch on another is one row,
        # at the weaker word: that it may not run is the true half.
        rows_by_key[key] = (
            resolution
            if key not in rows_by_key
            else _weaker_schedule_word(rows_by_key[key], resolution)
        )
    for (
        name,
        trigger,
        expression,
        source,
        handler,
        untied,
        refused,
    ), resolution in rows_by_key.items():
        yield TriggerEntry(
            caller=end.caller,
            row={
                "handler": handler,
                "trigger": trigger,
                "name": name,
                "expression": expression,
                "expression_source": source,
                "resolution": resolution,
                "evidence": "compiler",
                "catalog_id": context.catalog.id,
                "untied": list(untied) or None,
                "refused": refused,
            },
        )


def _refused(rows: list[_Found], refusal: "_Refusal", context: _Context) -> list[_Found]:
    """`rows` with what `_refusal` read of the call they come from: the job the trigger is
    already bound to where the framework refuses it, `undecided` where that is not known."""
    if refusal.bound_to is not None:
        named = _bound_name(refusal.bound_to, context)
        return [replace(row, refused=named, never_stored=refusal.never_stored) for row in rows]
    if refusal.undecided:
        return [replace(row, undecided=True) for row in rows]
    return rows


def _unread_triggers(context: _Context) -> list[TriggerEntry]:
    """**A job whose trigger the walk cannot read keeps its row, the trigger unknown** — the
    user's ruling of 2026-11-02 (spec 2026-11-02 rule 4's "own row, unknown part", applied to
    this reader). A pairing call in the module whose trigger argument the walk answers
    `escapes` on some path — something it cannot follow may have changed the trigger first —
    still schedules the job it is handed: one row per job class, its trigger, name and
    expression NULL, `partial`. Such a call is no chain end's consumer (the execute-join
    walks the same way and stops at the same place), so it is read here, once per call,
    rather than dropped.

    The case that found it: one `Trigger` scheduled with two jobs. Quartz 2.3.2's
    `QuartzScheduler.scheduleJob(JobDetail, Trigger)` calls `setJobKey` on the trigger and
    throws "Trigger does not reference given job!" when it already names another, so after
    the first `scheduleJob` the trigger is not what the code built, and the second job's
    trigger is unknown rather than the cron the first one ran on."""
    entries: list[TriggerEntry] = []
    for key, consumer in sorted(context.index.sites.items()):
        for pairing in context.rules.pairing:
            if not (
                consumer["owner"] in pairing.owners
                and consumer["name"] == pairing.method
                and consumer.get("descriptor") == pairing.descriptor
            ):
                continue
            escaped = [
                path
                for producer, path in producer_paths(
                    context.index,
                    consumer,
                    pairing.trigger,
                    context.built,
                    past_accessors=context.dispatch.ancestors,
                )
                if producer.reason in _UNREAD_ENDS
            ]
            if not escaped:
                continue
            handlers: dict[str | None, bool] = {}
            for job, path in _built_jobs(consumer, pairing.job, context):
                if job is None or context.rules.class_arg >= len(job.root["arguments"] or []):
                    continue
                anchors = [both for one in escaped if (both := one.joined(path)) is not None]
                for anchor in anchors or [path]:
                    read = resolve_positions(
                        context.workspace,
                        {_CLASS: (job.root, context.rules.class_arg)},
                        context.index,
                        within=anchor,
                    )
                    for answers in read or [{}]:
                        job_class, _ = _job_class(answers.get(_CLASS))
                        handlers.setdefault(
                            None if job_class is None else _handler(job_class, context), True
                        )
            entries.extend(
                TriggerEntry(
                    caller=key[0],
                    row={
                        "handler": handler,
                        "trigger": None,
                        "name": None,
                        "expression": None,
                        "expression_source": None,
                        "resolution": _PARTIAL,
                        "evidence": "compiler",
                        "catalog_id": context.catalog.id,
                        "untied": None,
                        "refused": None,
                    },
                )
                # Neither a kind nor a job says nothing (§3a), as in `_entries_of`.
                for handler in handlers
                if handler is not None
            )
    return entries


def _positions(
    end: ChainEnd, schedule: _Schedule, job: ChainEnd | None, context: _Context
) -> tuple[dict[str, tuple[Mapping[str, Any], int | str]], Mapping[str, Any] | None]:
    """The positions a row is read from — the trigger's key, the literal root's argument,
    the job root's class — and the literal root, where the schedule has one."""
    positions: dict[str, tuple[Mapping[str, Any], int | str]] = {}
    name = _position(end.captures.get(_NAME), context)
    group = _position(end.captures.get(_GROUP), context)
    if name is not None:
        positions[_NAME] = name
        if group is not None:
            positions[_GROUP] = group
    root = None if schedule.literal is None else context.index.sites[schedule.literal]
    slot = int(context.literal["arg"])
    if root is not None and slot < len(root["arguments"] or []):
        positions[_VALUE] = (root, slot)
    if job is not None and context.rules.class_arg < len(job.root["arguments"] or []):
        positions[_CLASS] = (job.root, context.rules.class_arg)
    return positions, root


def _on_paths(
    end: ChainEnd,
    schedule: _Schedule,
    job: ChainEnd | None,
    anchor: Path,
    context: _Context,
) -> list[_Found]:
    """A row per binding of ONE read of every position (`values.resolve_positions`),
    within `anchor`: on each, the values that binding gives and no other's. Where no
    binding reaches every position at once, the parts are read apart (`_apart`)."""
    positions, root = _positions(end, schedule, job, context)
    paths = (
        resolve_positions(context.workspace, positions, context.index, within=anchor)
        if positions
        else [{}]
    )
    if not paths:
        return _apart(end, schedule, job, context)
    slot = int(context.literal["arg"])
    found: list[_Found] = []
    for answers in paths:
        expression, resolution, source = schedule.expression, schedule.resolution, schedule.source
        if root is not None:
            expression, resolution, source = _expression(answers.get(_VALUE), root, slot, context)
        job_class, narrowed = _job_class(answers.get(_CLASS))
        found.append(
            _Found(
                name=_key_of(answers, context),
                trigger=schedule.kind,
                expression=expression,
                resolution=resolution,
                source=source,
                handler=None if job_class is None else _handler(job_class, context),
                narrowed=narrowed,
            )
        )
    return found


def _apart(
    end: ChainEnd, schedule: _Schedule, job: ChainEnd | None, context: _Context
) -> list[_Found]:
    """The row of a pairing no single binding holds, every part read on its own, `partial`.

    **A part no binding ties to the row is kept only where every path agrees on it;
    otherwise it is NULL** — the name (`_keys`), the cron, the job's class alike. Two paths
    giving two values say nothing about which one THIS pairing ran with, and publishing each
    beside the other parts would state pairings no execution builds. A cron that varies is
    NULL with `expression_source` naming where the walk stopped (`_varies_at`). **Each part
    NULL for that reason is named in `untied`**: the code does state it, so the row must not
    read as though it did not."""
    positions, root = _positions(end, schedule, job, context)
    slot = int(context.literal["arg"])
    expression, resolution, source = schedule.expression, schedule.resolution, schedule.source
    cron_varies = False
    if root is not None:
        read = (
            resolve_positions(
                context.workspace,
                {_VALUE: positions[_VALUE]},
                context.index,
                within=schedule.path,
            )
            if _VALUE in positions
            else []
        )
        expressions = {
            _expression(answers.get(_VALUE), root, slot, context) for answers in read or [{}]
        }
        cron_varies = len(expressions) > 1
        expression, resolution, source = (
            expressions.pop()
            if len(expressions) == 1
            else (None, _PARTIAL, _varies_at(root, slot, context))
        )
    read = (
        resolve_positions(context.workspace, {_CLASS: positions[_CLASS]}, context.index)
        if _CLASS in positions
        else []
    )
    classes = {_job_class(answers.get(_CLASS)) for answers in read or [{}]}
    job_class, narrowed = classes.pop() if len(classes) == 1 else (None, False)
    names = _keys(end.captures.get(_NAME), end.captures.get(_GROUP), context, end.path)
    untied = {
        "handler": len(classes) > 1,
        "name": len(names) > 1,
        "expression": cron_varies,
    }
    return [
        _Found(
            name=names.pop() if len(names) == 1 else None,
            trigger=schedule.kind,
            expression=expression,
            resolution=resolution,
            source=source,
            handler=None if job_class is None else _handler(job_class, context),
            narrowed=narrowed,
            tied=False,
            untied=tuple(part for part, varies in untied.items() if varies),
        )
    ]


def _varies_at(root: Mapping[str, Any], slot: int, context: _Context) -> str | None:
    """Where the walk to a cron that differs between paths stopped being one value: the
    method whose PARAMETER the argument is, where it is one (each caller hands its own), as
    its bare symbol; else the call `_source` names."""
    arguments = root["arguments"] or []
    argument = arguments[slot] if slot < len(arguments) else None
    if isinstance(argument, Mapping) and argument.get("kind") == "parameter":
        return bare_descriptor(str(root["caller"]))
    return _source(root, slot, context)


# The resolution words from the strongest claim to the weakest, in this engine's own §3a
# reading: `unresolved` is ONE gap (a placeholder), so it is stronger than a branch and than
# `partial`. Deliberately not `shapes.mounts.weaker`, whose `unresolved` is the weakest word.
_SCHEDULE_STRENGTH = (_RESOLVED, _UNRESOLVED, _NARROWED, _PARTIAL)


def _weaker_schedule_word(one: str, other: str) -> str:
    return max(one, other, key=_SCHEDULE_STRENGTH.index)


def _row_resolution(handler: str | None, narrowed: bool, expression: str) -> str:
    """§3a, from the handler and the expression's own resolution: one gap of one kind is
    that kind's word, a missing half or two gaps at once are `partial`."""
    if handler is None or expression == _PARTIAL:
        return _PARTIAL
    if narrowed:
        return _NARROWED if expression in (_RESOLVED, _NARROWED) else _PARTIAL
    return expression
