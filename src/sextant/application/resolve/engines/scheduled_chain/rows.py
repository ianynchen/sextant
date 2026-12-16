"""Turns one chain end into rows."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.resolve.engines.scheduled_chain.jobs import (
    built_jobs,
    captured_keys,
    job_class_of,
    job_handler_of,
    key_of,
    position_of,
)
from sextant.application.resolve.engines.scheduled_chain.model import (
    CLASS,
    GROUP,
    NAME,
    NARROWED,
    PARTIAL,
    RESOLVED,
    UNREAD_ENDS,
    UNRESOLVED,
    VALUE,
    Context,
    Schedule,
    TriggerEntry,
)
from sextant.application.resolve.engines.scheduled_chain.pairing import (
    Refusal,
    bound_name,
    pairings_of,
)
from sextant.application.resolve.engines.scheduled_chain.schedules import (
    expression_of,
    schedules,
    source_of,
)
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.values import Path, producer_paths, resolve_positions
from sextant.domain.symbols import bare_descriptor


@dataclass(frozen=True)
class _Found:
    """One path's row, before rows equal but for their resolution are one (`entries_of`)."""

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


def entries_of(end: ChainEnd, context: Context) -> Iterator[TriggerEntry]:
    """The rows of one chain end, one per distinct row the paths give.

    **A row is `resolved` only when every part of it comes from ONE binding of one read**
    (`_on_paths`): the trigger's key, the literal cron and the job's class, read together
    WITHIN the path the schedule took to the trigger and the path the trigger and the job
    took to the call that paired them (`pairings_of`). So the `addJob(jobClass, cron)` helper
    two callers call is two rows, and a trigger built in `trigger(cron)` and scheduled by
    each of its callers keeps each caller's cron with that caller's job. A pairing no path
    can hold is read part by part (`_apart`), and such a row is never `resolved`.

    **A chain walked back across methods is read on the path that walk took** (`ChainEnd.
    path`, ruling 5, spec 2026-10-30): a trigger started in `base(n)` and built by each of
    its callers is one end per caller, and its key, read in the helper, is that caller's
    argument. So each schedule's path is joined with the end's, and a schedule on a path
    the end's disagrees with is not this end's."""
    pairings = pairings_of(end, context)
    found: list[_Found] = []
    for schedule in schedules(end.captures, context):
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
            else PARTIAL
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


def _refused(rows: list[_Found], refusal: "Refusal", context: Context) -> list[_Found]:
    """`rows` with what `_refusal` read of the call they come from: the job the trigger is
    already bound to where the framework refuses it, `undecided` where that is not known."""
    if refusal.bound_to is not None:
        named = bound_name(refusal.bound_to, context)
        return [replace(row, refused=named, never_stored=refusal.never_stored) for row in rows]
    if refusal.undecided:
        return [replace(row, undecided=True) for row in rows]
    return rows


def unread_triggers(context: Context) -> list[TriggerEntry]:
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
                if producer.reason in UNREAD_ENDS
            ]
            if not escaped:
                continue
            handlers: dict[str | None, bool] = {}
            for job, path in built_jobs(consumer, pairing.job, context):
                if job is None or context.rules.class_arg >= len(job.root["arguments"] or []):
                    continue
                anchors = [both for one in escaped if (both := one.joined(path)) is not None]
                for anchor in anchors or [path]:
                    read = resolve_positions(
                        context.workspace,
                        {CLASS: (job.root, context.rules.class_arg)},
                        context.index,
                        within=anchor,
                    )
                    for answers in read or [{}]:
                        job_class, _ = job_class_of(answers.get(CLASS))
                        handlers.setdefault(
                            None if job_class is None else job_handler_of(job_class, context), True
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
                        "resolution": PARTIAL,
                        "evidence": "compiler",
                        "catalog_id": context.catalog.id,
                        "untied": None,
                        "refused": None,
                    },
                )
                # Neither a kind nor a job says nothing (§3a), as in `entries_of`.
                for handler in handlers
                if handler is not None
            )
    return entries


def _positions(
    end: ChainEnd, schedule: Schedule, job: ChainEnd | None, context: Context
) -> tuple[dict[str, tuple[Mapping[str, Any], int | str]], Mapping[str, Any] | None]:
    """The positions a row is read from — the trigger's key, the literal root's argument,
    the job root's class — and the literal root, where the schedule has one."""
    positions: dict[str, tuple[Mapping[str, Any], int | str]] = {}
    name = position_of(end.captures.get(NAME), context)
    group = position_of(end.captures.get(GROUP), context)
    if name is not None:
        positions[NAME] = name
        if group is not None:
            positions[GROUP] = group
    root = None if schedule.literal is None else context.index.sites[schedule.literal]
    slot = int(context.literal["arg"])
    if root is not None and slot < len(root["arguments"] or []):
        positions[VALUE] = (root, slot)
    if job is not None and context.rules.class_arg < len(job.root["arguments"] or []):
        positions[CLASS] = (job.root, context.rules.class_arg)
    return positions, root


def _on_paths(
    end: ChainEnd,
    schedule: Schedule,
    job: ChainEnd | None,
    anchor: Path,
    context: Context,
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
            expression, resolution, source = expression_of(answers.get(VALUE), root, slot, context)
        job_class, narrowed = job_class_of(answers.get(CLASS))
        found.append(
            _Found(
                name=key_of(answers, context),
                trigger=schedule.kind,
                expression=expression,
                resolution=resolution,
                source=source,
                handler=None if job_class is None else job_handler_of(job_class, context),
                narrowed=narrowed,
            )
        )
    return found


def _apart(
    end: ChainEnd, schedule: Schedule, job: ChainEnd | None, context: Context
) -> list[_Found]:
    """The row of a pairing no single binding holds, every part read on its own, `partial`.

    **A part no binding ties to the row is kept only where every path agrees on it;
    otherwise it is NULL** — the name (`captured_keys`), the cron, the job's class alike. Two paths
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
                {VALUE: positions[VALUE]},
                context.index,
                within=schedule.path,
            )
            if VALUE in positions
            else []
        )
        expressions = {
            expression_of(answers.get(VALUE), root, slot, context) for answers in read or [{}]
        }
        cron_varies = len(expressions) > 1
        expression, resolution, source = (
            expressions.pop()
            if len(expressions) == 1
            else (None, PARTIAL, _varies_at(root, slot, context))
        )
    read = (
        resolve_positions(context.workspace, {CLASS: positions[CLASS]}, context.index)
        if CLASS in positions
        else []
    )
    classes = {job_class_of(answers.get(CLASS)) for answers in read or [{}]}
    job_class, narrowed = classes.pop() if len(classes) == 1 else (None, False)
    names = captured_keys(end.captures.get(NAME), end.captures.get(GROUP), context, end.path)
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
            handler=None if job_class is None else job_handler_of(job_class, context),
            narrowed=narrowed,
            tied=False,
            untied=tuple(part for part, varies in untied.items() if varies),
        )
    ]


def _varies_at(root: Mapping[str, Any], slot: int, context: Context) -> str | None:
    """Where the walk to a cron that differs between paths stopped being one value: the
    method whose PARAMETER the argument is, where it is one (each caller hands its own), as
    its bare symbol; else the call `source_of` names."""
    arguments = root["arguments"] or []
    argument = arguments[slot] if slot < len(arguments) else None
    if isinstance(argument, Mapping) and argument.get("kind") == "parameter":
        return bare_descriptor(str(root["caller"]))
    return source_of(root, slot, context)


# The resolution words from the strongest claim to the weakest, in this engine's own §3a
# reading: `unresolved` is ONE gap (a placeholder), so it is stronger than a branch and than
# `partial`. Deliberately not `shapes.mount_places.weaker`, whose `unresolved` is the weakest word.
_SCHEDULE_STRENGTH = (RESOLVED, UNRESOLVED, NARROWED, PARTIAL)


def _weaker_schedule_word(one: str, other: str) -> str:
    return max(one, other, key=_SCHEDULE_STRENGTH.index)


def _row_resolution(handler: str | None, narrowed: bool, expression: str) -> str:
    """§3a, from the handler and the expression's own resolution: one gap of one kind is
    that kind's word, a missing half or two gaps at once are `partial`."""
    if handler is None or expression == PARTIAL:
        return PARTIAL
    if narrowed:
        return NARROWED if expression in (RESOLVED, NARROWED) else PARTIAL
    return expression
