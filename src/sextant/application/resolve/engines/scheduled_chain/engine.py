"""Writes the rows of every trigger chain."""

from dataclasses import replace

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.beans import bean_table
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.engine import Engine, never
from sextant.application.resolve.engines.scheduled_chain.jobs import captured_key
from sextant.application.resolve.engines.scheduled_chain.model import (
    GROUP,
    JOB_DETAIL,
    NAME,
    Context,
    TriggerEntry,
)
from sextant.application.resolve.engines.scheduled_chain.rows import entries_of, unread_triggers
from sextant.application.resolve.engines.scheduled_chain.words import (
    ScheduledChainWords,
    words_of,
)
from sextant.application.resolve.rules.config import config_model_of, placeholder_rule
from sextant.application.resolve.shapes.call_facts import field_facts
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chains import chain_ends, configuring_calls
from sextant.application.resolve.values import shared_index


def run(resolve: Resolve, catalog: Catalog, words: ScheduledChainWords | None) -> None:
    """Every entry `entries` derives, appended to `scheduled_work` in the walk's order
    (NFR-1). The table is emptied once per resolve by the pipeline, never here: the
    annotation engine writes to it too."""
    assert words is not None, "a catalog with no words is one no engine runs"
    rows = [entry.row for entry in entries(resolve, catalog, words)]
    resolve.workspace.derive("scheduled_work_insert", rows=rows)


def entries(resolve: Resolve, catalog: Catalog, words: ScheduledChainWords) -> list[TriggerEntry]:
    """One entry per chain end the walk yields, or one per distinct schedule where the walk
    finds several on separate paths (§1c's multiplicity: several paths are several values),
    and per distinct handler where the job is several classes.

    The placeholder opener is the config model's of the whole run (`config_model_of`, the
    choice the annotation engine and `resolved_schedules` make)."""
    workspace = resolve.workspace
    ends = list(chain_ends(resolve, catalog, words.chain, pairs_every_send=True))
    if not ends:
        # Most modules build no trigger: nothing below is read for them (GUIDELINES §8.7).
        return []
    opener = placeholder_rule(config_model_of(resolve.catalogs))[0]["open"]
    index = shared_index(resolve)
    job_ends = list(chain_ends(resolve, catalog, words.job_chain, pairs_every_send=True))
    context = Context(
        workspace=workspace,
        catalog=catalog,
        index=index,
        kinds=words.kinds,
        literal=words.literal_expression,
        default_group=words.default_group,
        default_schedule=words.default_schedule,
        opener=opener,
        field_sources=field_facts(workspace, words.field_sources),
        # Every call identity the module makes, for naming the call a walk to the
        # expression stopped at (`source_of`); the kinds' owners, for the call that built a
        # schedule (`schedules`). Both read off the index the resolve already built.
        every_call=frozenset((str(s["owner"]), str(s["name"])) for s in index.calls.sites.values()),
        builder_calls=frozenset(
            (str(s["owner"]), str(s["name"]))
            for s in index.calls.sites.values()
            if s["owner"] in words.kinds
        ),
        # The calls the catalog declares `returns_receiver: true` on either walk, which
        # configure the builder they are called on (ruling 4, spec 2026-10-30): the chain
        # reader gathers one made on the builder in a statement of its own (`schedules`).
        configuring=configuring_calls(words.chain, index.calls.sites.values())
        | configuring_calls(words.job_chain, index.calls.sites.values()),
        rules=words.job_rules,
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
            if any(JOB_DETAIL in end.captures for end in ends)
            else None
        ),
    )
    by_key: dict[str, list[ChainEnd]] = {}
    for job in job_ends:
        key = captured_key(job.captures.get(NAME), job.captures.get(GROUP), context)
        if key is not None:
            by_key.setdefault(key, []).append(job)
    context = replace(context, jobs_by_key=by_key)
    return [entry for end in ends for entry in entries_of(end, context)] + unread_triggers(context)


ENGINE = Engine(style="scheduled_chain", read=words_of, derive=run, mints_endpoints=never)
