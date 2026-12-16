"""Writes the rows of every trigger chain."""

from collections.abc import Sequence
from dataclasses import replace

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import bean_table
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.engines.scheduled_chain.catalog_words import (
    job_rules,
    validated,
    walks,
)
from sextant.application.resolve.engines.scheduled_chain.jobs import captured_key
from sextant.application.resolve.engines.scheduled_chain.model import (
    GROUP,
    JOB_DETAIL,
    NAME,
    Context,
    TriggerEntry,
)
from sextant.application.resolve.engines.scheduled_chain.rows import entries_of, unread_triggers
from sextant.application.resolve.rules.config import config_model_of, placeholder_rule
from sextant.application.resolve.shapes.call_facts import field_facts
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chains import chain_ends, configuring_calls
from sextant.application.resolve.values import cached_value_index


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
    kinds, literal, default_group, default_schedule = validated(catalog)
    rules = job_rules(catalog)
    trigger_walk, job_walk = walks(catalog, rules)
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
    context = Context(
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
        # expression stopped at (`source_of`); the kinds' owners, for the call that built a
        # schedule (`schedules`). Both read off the index the resolve already built.
        every_call=frozenset((str(s["owner"]), str(s["name"])) for s in index.sites.values()),
        builder_calls=frozenset(
            (str(s["owner"]), str(s["name"])) for s in index.sites.values() if s["owner"] in kinds
        ),
        # The calls the catalog declares `returns_receiver: true` on either walk, which
        # configure the builder they are called on (ruling 4, spec 2026-10-30): the chain
        # reader gathers one made on the builder in a statement of its own (`schedules`).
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
