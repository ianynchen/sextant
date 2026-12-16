"""Pairs a trigger with its job as Quartz decides."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from sextant.application.resolve.engines.scheduled_chain.jobs import (
    built_jobs,
    built_keys,
    captured_key,
    injected_jobs,
    job_class_of,
    position_of,
    trigger_paths,
)
from sextant.application.resolve.engines.scheduled_chain.model import (
    ANY_PATH,
    CLASS,
    GROUP,
    JOB_DETAIL,
    JOB_GROUP,
    JOB_KEY_FIELD,
    JOB_NAME,
    NAME,
    Context,
    Pairing,
)
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_match import site_key
from sextant.application.resolve.values import Path, entered_position, resolve_positions
from sextant.domain.symbols import simple_name


def pairings_of(
    end: ChainEnd, context: Context
) -> list[tuple[ChainEnd | None, Path | None, "Refusal"]]:
    """The job chains the trigger of `end` runs, by every pairing Quartz honours (§3c), each
    with the path that ties it to the trigger, in order and once each: the pairing calls its
    built value reaches, then its `forJob`. `(None, ANY_PATH)` where no job is found.

    A pairing call's path is the trigger's path to it JOINED with the job's: both values
    are what one call was handed. Where every join disagrees on a caller crossed out to,
    the two came from different executions and there is no pairing; where they disagree
    only on which call of one helper handed each back, the pairing is real but no one path
    holds it, and the path is None (`_apart` reads the row). A job named by a constant
    `forJob(name)` key, or injected as a bean, is paired on any path, being the same on
    every one; a job named by a key a `job_key` call builds is paired on the path to that
    call (`built_keys`).

    **Each pairing call carries whether Quartz refuses it** (`_refusal`, spec 2026-11-02 rule
    7): read on the trigger's own path to that call, from what the calls the trigger was
    handed to before it did to the trigger, as the catalog states."""
    found: list[tuple[ChainEnd | None, Path | None, Refusal]] = []
    for_job = _for_job_binds(end, context)
    # What each call that would STORE the trigger does with it, on each of the trigger's paths
    # (`_stored`): the refusal a `forJob` row takes where every such call refuses (M1).
    storing: list[tuple[Path, Refusal]] = []
    unsure = False
    for consumer in end.consumers:
        paired = False
        for pairing in context.rules.pairing:
            if not (
                consumer["owner"] in pairing.owners
                and consumer["name"] == pairing.method
                and consumer.get("descriptor") == pairing.descriptor
            ):
                continue
            paired = True
            triggers = trigger_paths(consumer, pairing.trigger, end, context)
            before = len(storing)
            for job, path in built_jobs(consumer, pairing.job, context) if triggers else []:
                joined = [
                    (both, trigger)
                    for trigger in triggers
                    if (both := trigger.joined(path)) is not None
                ]
                for both, trigger in joined:
                    refusal = _refusal(consumer, pairing, job, path, trigger, for_job, context)
                    found.append((job, both, refusal))
                    storing.append((trigger, refusal))
                # A trigger and a job that reached this call through DIFFERENT callers of
                # the method holding it are two executions: no pairing. Only where the
                # paths disagree solely on which call of one helper handed each back (the
                # M-1 bound) is the pairing real and read apart (`_apart`).
                apart = [trigger for trigger in triggers if trigger.two_calls_of_one_helper(path)]
                if not joined and apart:
                    refusal = _refusal(consumer, pairing, job, path, apart[0], for_job, context)
                    found.append((job, None, refusal))
                    storing.append((apart[0], refusal))
            # A pairing call the walk read no pairing from may store the trigger all the same,
            # and whether Quartz refuses it is not known (review 2, N3): undecided on any path.
            if len(storing) == before:
                storing.append((ANY_PATH, _UNDECIDED))
        # A call the reader does not pair (`scheduleJob(Trigger)`) may store the trigger.
        unsure = unsure or not paired
    stored = _stored_by(storing, unsure)
    position = position_of(end.captures.get(JOB_DETAIL), context)
    if position is not None:
        found.extend((job, path, stored(path)) for job, path in built_jobs(*position, context))
        # A bean is the one the container injects, whichever path reached the method that
        # takes it: the pairing holds on any path.
        found.extend((job, ANY_PATH, stored(ANY_PATH)) for job in injected_jobs(*position, context))
    # A `forJob(name[, group])` key is one constant on EVERY path (`captured_key`), so the job it
    # names is paired on any path; a key built by a `job_key` call is paired on the path
    # the walk took to that call (`built_keys`).
    key = captured_key(end.captures.get(JOB_NAME), end.captures.get(JOB_GROUP), context)
    position = position_of(end.captures.get(JOB_KEY_FIELD), context)
    keys: list[tuple[str | None, Path]] = [(key, ANY_PATH)] if key is not None else []
    if position is not None:
        keys.extend(built_keys(*position, context))
    for named, path in keys:
        if named is None:
            found.append((None, path, stored(path)))
            continue
        found.extend(
            (job, path, stored(path)) for job in (context.jobs_by_key or {}).get(named, ())
        )
    unique = {
        (
            None if job is None or job.terminal is None else site_key(job.terminal),
            path,
            refusal.undecided,
            None if refusal.bound_to is None else refusal.bound_to.identity,
        ): (job, path, refusal)
        for job, path, refusal in found
    }
    return list(unique.values()) or [(None, ANY_PATH, _ACCEPTED)]


@dataclass(frozen=True)
class _Bound:
    """The job a trigger is bound to, as Quartz compares it (`JobKey.equals`, CP-55 row 27):
    the built job where one is known (`end`), its key `group.name` where it can be read, and
    whether that key is one `Key.createUniqueName` generates (a job built with no
    `withIdentity`, rows 30, 39), which equals no other job's key."""

    end: ChainEnd | None = field(default=None, compare=False, hash=False)
    key: str | None = None
    unique: bool = False
    # The path the walk reached the job's `build()` on: which EXECUTION of that site built it
    # (review 2, C2). One site reached through two calls of a helper is two jobs.
    path: Path = ANY_PATH

    @property
    def identity(self) -> tuple[Any, ...]:
        """What tells two binds apart: the `build()` that made the job and the execution that
        ran it, else its key."""
        built = None if self.end is None or self.end.terminal is None else self.end.terminal
        return (None if built is None else site_key(built), self.key, self.unique, self.path)


@dataclass(frozen=True)
class Refusal:
    """Whether the framework refuses one pairing call (spec 2026-11-02 rule 7): `bound_to`
    is the job the trigger was already bound to where the call is refused, `undecided` where
    whether it is cannot be read. Neither: the call is accepted."""

    bound_to: _Bound | None = field(default=None, compare=False, hash=False)
    undecided: bool = False
    # The trigger is never stored: every call that would store it is refused (M1).
    never_stored: bool = False


_ACCEPTED = Refusal()
_UNDECIDED = Refusal(undecided=True)


def _stored_by(storing: list[tuple[Path, Refusal]], unsure: bool) -> Callable[[Path], Refusal]:
    """What a job `forJob` names takes, on a path, from the calls that would store the
    trigger (review 2, M1): Quartz runs it on the trigger only through a call that stores the
    trigger, so where EVERY such call on the path is refused, nothing is stored and the job
    never runs on it — the same refusal, `never_stored`; where any is undecided and none
    accepts, undecided. Where one accepts, where a call may store it that the reader does not
    pair (`unsure`), or where no call reaches it, the row stands as it is: a trigger nothing
    stores is the pre-existing case, logged, not decided here."""

    def stored(path: Path) -> Refusal:
        relevant = [refusal for trigger, refusal in storing if trigger.joined(path) is not None]
        if (
            unsure
            or not relevant
            or any(not refusal.undecided and refusal.bound_to is None for refusal in relevant)
        ):
            return _ACCEPTED
        if any(refusal.undecided for refusal in relevant):
            return _UNDECIDED
        return replace(relevant[0], never_stored=True)

    return stored


def _bound_of(job: ChainEnd, context: Context, path: Path = ANY_PATH) -> _Bound:
    """A built job as a bind, on the path its `build()` was reached by: its key where it has
    one, else the unique key Quartz gives it."""
    if NAME not in job.captures:
        return _Bound(end=job, unique=True, path=path)
    return _Bound(
        end=job,
        key=captured_key(job.captures.get(NAME), job.captures.get(GROUP), context),
        path=path,
    )


def _first_binder(
    trigger: Path,
    effects: Mapping[tuple[str, str, str, int], Mapping[str, Any]],
    context: Context,
) -> tuple[str, int, int, tuple[tuple[str, int], ...]] | None:
    """The stated call that bound the trigger FIRST on `trigger`'s path, in RUN order (review
    2, N1), or None where no stated call on it binds. One of the two places order is decided
    for a refusal, beside `_ran_before`.

    The walk meets frames backward (`Path.stated_by_frame`): each frame it crosses out to or
    descends into ran before the one met just before it — `y(){ scheduleJob(B, t); h(t); }`
    ran `y`'s call before any of `h`'s. So the frames are read last-met first, and within a
    frame its calls in the window's order. A call the window holds only on some paths is on
    this path because the walk split there (spec 2026-11-02 rule 9); whether it ran before
    the call being read on EVERY path is `_ran_before`'s."""
    for frame in reversed(trigger.stated_by_frame()):
        for caller, ordinal, slot, entered in frame:
            site = context.index.sites.get((caller, ordinal))
            effect = None if site is None else effects.get((*_call_of(site), slot))
            if effect is not None and effect["binds"] is not None:
                return caller, ordinal, slot, entered
    return None


def _ran_before(
    binder: tuple[str, int, int, tuple[tuple[str, int], ...]],
    consumer: Mapping[str, Any],
    trigger: Path,
    context: Context,
) -> bool:
    """Whether the stated call at `binder` runs before `consumer` on every path that reaches
    both — the one place a refusal from an EARLIER call rests on order (C1, C2 and M1 of
    review 2) — read off the control-flow fact (spec 2026-11-02 rule 9, `Path.ran_before`):
    in one method, the binder is on the consumer's `dominator` chain; across a hand-off, it
    is `on_every_exit` in the callee and the hand-off is on the chain. Anything else is
    undecided (review 2, C3): `if (useB) scheduleJob(B, t); else scheduleJob(C, t);` puts
    `B` before `C` in the window, and the row for `C` is `partial`, never refused."""
    return trigger.ran_before(
        context.index, binder, (str(consumer["caller"]), int(str(consumer["ordinal"])))
    )


def _for_job_binds(end: ChainEnd, context: Context) -> list[tuple[_Bound | None, Path]] | None:
    """**The trigger's FIRST bind, where its builder makes it**: `forJob(…)`, every overload
    the catalog lists, binds the trigger before `build()` and so before any call it is handed
    to. Each bind the walk reads, with the path it holds on — `None` for one it cannot read
    (a key the walk loses). None where the builder calls no `forJob` at all: the trigger is
    then unbound until a stated call binds it (`_refusal`)."""
    if not any(
        field_name in end.captures
        for field_name in (JOB_DETAIL, JOB_NAME, JOB_GROUP, JOB_KEY_FIELD)
    ):
        return None
    binds: list[tuple[_Bound | None, Path]] = []
    position = position_of(end.captures.get(JOB_DETAIL), context)
    if position is not None:
        binds.extend(
            (None if job is None else _bound_of(job, context, path), path)
            for job, path in built_jobs(*position, context)
        )
        binds.extend(
            (_bound_of(job, context), ANY_PATH) for job in injected_jobs(*position, context)
        )
    if JOB_NAME in end.captures:
        key = captured_key(end.captures.get(JOB_NAME), end.captures.get(JOB_GROUP), context)
        binds.append((None if key is None else _Bound(key=key), ANY_PATH))
    position = position_of(end.captures.get(JOB_KEY_FIELD), context)
    if position is not None:
        binds.extend(
            (None if key is None else _Bound(key=key), path)
            for key, path in built_keys(*position, context)
        )
    return binds


def _refusal(
    consumer: Mapping[str, Any],
    pairing: "Pairing",
    job: ChainEnd | None,
    job_path: Path,
    trigger: Path,
    for_job: list[tuple[_Bound | None, Path]] | None,
    context: Context,
) -> Refusal:
    """Whether Quartz refuses `consumer`, handed `job` and the trigger on `trigger`'s path,
    **from what the catalog states** (`Catalog.hand_off_effects`, spec 2026-11-02 rule 7,
    ruled by the user that day; measured in CP-55 rows 24-48), never from a model of our own.

    **The trigger's binding is its FIRST bind on the path.** The builder's `forJob(…)`
    (`_for_job_binds`) comes first where there is one; else the first call the trigger was
    handed to that `binds` it (`Path.stated`, read in order), to the job at its `to`
    argument on this same path. Every later call either names that job, which changes
    nothing, or is refused, which changes nothing either — so the binding stays the first
    bind. This call is then refused where its own statement `refuses` `bound_elsewhere` and
    its job's key is not the bound one (`_same_job`; CP-55 rows 27, 40-41, 44).

    **An earlier call's arguments are read in the frame that ran it** (review 2, C1): a
    stated call inside a helper the trigger was handed to is read through the call that
    ENTERED the helper (`Path.stated`'s `entered`, `paths.entered_position`), so two calls of one
    helper are two executions. **One `build()` is one job only in one execution** (C2,
    `_same_job`). That the earlier call runs first is `_ran_before`'s.

    Undecided — never guessed, the row capped at `partial` — where either key cannot be
    read, or where this call states no effect at all and the trigger is already bound (rule
    2: what an unstated call does is unknown)."""
    effects = {
        (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"])): e
        for e in context.catalog.hand_off_effects
    }
    bound: _Bound | None = None
    known = True
    if for_job is not None:
        binds = {
            None if one is None else one.identity: one
            for one, path in for_job
            if trigger.joined(path) is not None
        }
        if len(binds) != 1 or None in binds:
            known = False
        else:
            bound = next(iter(binds.values()))
    else:
        first = _first_binder(trigger, effects, context)
        if first is not None and not _ran_before(first, consumer, trigger, context):
            known = False
        elif first is not None:
            caller, ordinal, slot, entered = first
            site = context.index.sites[(caller, ordinal)]
            effect = effects[(*_call_of(site), slot)]
            read_at, to = entered_position(context.index, site, int(effect["binds"]["to"]), entered)
            binders: dict[Any, _Bound | None] = {
                None if one is None else (built := _bound_of(one, context, path)).identity: (
                    None if one is None else built
                )
                for one, path in built_jobs(read_at, to, context)
                if trigger.joined(path) is not None
            }
            if len(binders) != 1 or None in binders:
                known = False
            else:
                bound = next(iter(binders.values()))
    if known and bound is None:
        return _ACCEPTED
    own = effects.get((*_call_of(consumer), pairing.trigger))
    if not known or bound is None or job is None or own is None:
        return _UNDECIDED
    same = _same_job(bound, _bound_of(job, context, job_path))
    if same is None:
        return _UNDECIDED
    if same or own["refuses"] != "bound_elsewhere":
        return _ACCEPTED
    return Refusal(bound_to=bound)


def _same_job(one: _Bound, other: _Bound) -> bool | None:
    """Whether two binds name one `JobKey` — what Quartz compares (CP-55 row 27,
    `JobKey.equals`). The same `build()` is one job. A key `Key.createUniqueName` generated
    (rows 30, 39) equals no other; two keys read are equal where their text is. None where a
    key cannot be read."""
    if one.end is not None and other.end is not None:
        mine, theirs = one.end.terminal, other.end.terminal
        if (
            mine is not None
            and theirs is not None
            and site_key(mine) == site_key(theirs)
            # The same EXECUTION of that `build()` (review 2, C2): the two paths agree on
            # every call they crossed, so neither reached it through another call of a helper.
            and one.path.joined(other.path) is not None
        ):
            return True
    if one.unique or other.unique:
        return False
    if one.key is None or other.key is None:
        return None
    return one.key == other.key


def bound_name(bound: _Bound, context: Context) -> str:
    """The job a refused call's trigger is already bound to, as the refusal names it: its
    class's simple name (the user's own example: "already bound to BJob"), where the walk
    reads one; else the job's key (`job DEFAULT.report`), as a `forJob(name)` gives it; else
    `another job`."""
    job = bound.end
    if job is None:
        return "another job" if bound.key is None else f"job {bound.key}"
    if context.rules.class_arg < len(job.root["arguments"] or []):
        classes = {
            job_class_of(answers.get(CLASS))[0]
            for answers in resolve_positions(
                context.workspace,
                {CLASS: (job.root, context.rules.class_arg)},
                context.index,
                # On the path that reached the bound job: a helper's class parameter is the
                # class THAT call handed in.
                within=bound.path,
            )
            or [{}]
        }
        if len(classes) == 1 and None not in classes:
            return simple_name(str(classes.pop()))
    return "another job"


def _call_of(site: Mapping[str, Any]) -> tuple[str, str, str]:
    """A site's call as a `hand_off_effects` entry names it: owner, name, descriptor."""
    return (str(site.get("owner")), str(site["name"]), str(site.get("descriptor")))
