"""`## Scheduled work`: the work a framework starts on a clock. Always present: "this service runs
no background work" is a finding."""

import json
from collections.abc import Callable, Mapping, Sequence

from sextant.application.resolve.passes.resolved_schedules import redact_schedule_value
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.condition_words import (
    BeanConditions,
    bean_conditions,
    condition_entries,
)
from sextant.egress.render.document_model import (
    Block,
    DetailEntry,
    MachineDetail,
    MachineHeading,
    MachineParagraph,
    MachineTable,
    Run,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.section import Built, Document, Section

_SCHEDULED_HEADERS = ("Handler", "Trigger", "Name", "Expression", "Resolution")
# What a refused schedule's Resolution cell adds (`scheduled_work.refused`, spec 2026-11-02
# rule 7): the read stays as sure as it was, and the cell says the framework refuses it, so
# a reader of the table alone never takes the row for work that runs. The reason is in the
# job's detail block.
_REFUSED_RESOLUTION = ", refused by the framework"
# What a `scheduled_work` cell reads where the code does not say: a Quartz trigger the walk
# found no job for has no handler, a schedule read at runtime has no expression. In words
# rather than a dash, because here the absence is itself the finding (`partial`), not an
# unrecorded value.
_NOT_IN_THE_CODE = "not in the code"
# What it reads where the code DOES say, and differently on each path to the trigger, so no
# one value is this row's (the row's `untied`): `not in the code` there would send a reader
# to the code, where they would find the value and stop trusting the table.
_NOT_TIED_DOWN = "not tied down"
# An EMPTY cell: the framework has no such part at all (an `@Scheduled` job's name).
_DOES_NOT_APPLY = "—"


def build(document: Document) -> Built:
    blocks = _jobs(
        document.rows["scheduled_work"],
        document.rows["resolved_schedules"],
        document.kept(bean_conditions),
        document.redactor,
    )
    return Built((MachineHeading(2, "Scheduled work"), *blocks))


def _jobs(
    rows: Sequence[dict[str, object]],
    configured: Sequence[dict[str, object]],
    beans: BeanConditions,
    redactor: Redactor,
) -> list[Block]:
    """The `scheduled_work` table as one machine table, or the "None found."
    paragraph the endpoint sections use.

    The expression is rendered as CODE and never reformatted: a cron string
    re-spaced for the page names a different schedule from the one that runs. It passes
    the render redactor (`redact_text`) in the table and in a detail header alike: it is
    the annotation literal the bundle masks in `annotations.args` and in both schedule
    tables.
    `resolution` rides along because an `unresolved` expression is a
    placeholder this analysis did not substitute, and a reader who cannot see
    that would read `${orders.cron}` as the schedule itself.

    A job whose bean is conditional gets a detail block under the table stating where it
    exists (`condition_entries`); an unconditional job gets none.

    A job whose expression holds a placeholder gets, in the same block, what THIS
    REPOSITORY configures for it per environment (`resolved_schedules`, spec
    2026-10-23-configured-schedules §3c) — labelled as such, because the schedule that runs
    is still the deployment's and the row stays `unresolved`. Such a block is headed by the
    job's whole identity, trigger and expression after the handler: under `@Schedules` one
    method is several jobs, and a handler alone would put two jobs' values under one name.
    """
    if not rows:
        return [MachineParagraph(runs_of("None found."))]
    table = tuple(
        (
            _scheduled_cell(
                row["handler"],
                lambda value: bare_descriptor(str(value)),
                True,
                _untied(row, "handler"),
            ),
            _scheduled_cell(row["trigger"], str, False),
            _scheduled_cell(
                row["name"],
                lambda value: redactor.redact_text(str(value)),
                False,
                _untied(row, "name"),
            ),
            _scheduled_cell(
                row["expression"],
                lambda value: redactor.redact_text(str(value)),
                True,
                _untied(row, "expression"),
            ),
            text_run(
                str(row["resolution"])
                + (_REFUSED_RESOLUTION if row.get("refused") is not None else "")
            ),
        )
        for row in rows
    )
    sections: list[Block] = [MachineTable(_SCHEDULED_HEADERS, table)]
    by_job: dict[tuple[object, ...], list[dict[str, object]]] = {}
    for value in configured:
        by_job.setdefault(_job_key(value), []).append(value)
    for row in rows:
        values = by_job.get(_job_key(row))
        entries = condition_entries(row["handler"], beans)
        if (
            row["resolution"] == "partial"
            and row["expression"] is None
            and row["expression_source"]
        ):
            # Where the walk stopped means something different for a cron the paths disagree
            # on: the method whose callers each hand their own, not a read at runtime.
            stopped = (
                "the schedule differs between the calls that reach "
                if _untied(row, "expression")
                else "the schedule is read at runtime from "
            )
            entries = [
                DetailEntry(
                    text_run(stopped) + code_run(bare_descriptor(str(row["expression_source"]))),
                    None,
                    None,
                )
            ] + entries
        if values:
            body = runs_of(_configured_values(values, redactor))
            entries = [
                DetailEntry(text_run("as configured in this repository"), body, None)
            ] + entries
        if row.get("refused") is not None:
            # Spec 2026-11-02 rule 7, the `refused` column ruled by the user 2026-11-02: the
            # framework throws on the call that schedules this job, so it never runs on this
            # schedule. First, because it outweighs every other line about the job.
            entries = [
                DetailEntry(
                    text_run(
                        "refused by the framework, so this job never runs on this schedule: "
                        + redactor.redact_text(str(row["refused"]))
                    ),
                    None,
                    None,
                )
            ] + entries
        if entries:
            sections.append(
                MachineDetail((DetailEntry(_job_header(row, redactor), None, None), *entries))
            )
    return sections


def _job_key(row: dict[str, object]) -> tuple[object, ...]:
    """A scheduled job's identity as `resolved_schedules` carries it: the columns of
    `scheduled_work` a configured value joins back on. NULL stays NULL, so two jobs that
    differ only in a NULL column are not confused with one another."""
    return tuple(row[column] for column in ("handler", "trigger", "name", "expression"))


def _job_header(row: dict[str, object], redactor: Redactor) -> tuple[Run, ...]:
    """A scheduled job's detail-block header: its whole identity, once — handler (or `not in
    the code`), then trigger, name where it has one, and expression where it has one. Under
    `@Schedules` one method is several jobs and under Quartz one job has several named
    triggers, so a shorter header would put two jobs' lines under one name. A job with no
    expression ends at what it has, never at a dangling dash."""
    header = _scheduled_cell(
        row["handler"], lambda value: bare_descriptor(str(value)), True, _untied(row, "handler")
    )
    words = [str(row["trigger"])] if row["trigger"] is not None else []
    if row["name"]:
        words.append(redactor.redact_text(str(row["name"])))
    if words:
        header += text_run(" — " + " ".join(words) + (" " if row["expression"] is not None else ""))
    elif row["expression"] is not None:
        header += text_run(" — ")
    if row["expression"] is not None:
        header += code_run(redactor.redact_text(str(row["expression"])))
    return header


def _scheduled_cell(
    value: object, show: Callable[[object], str], code: bool, untied: bool = False
) -> tuple[Run, ...]:
    """One `scheduled_work` cell: `show` of the value, as code where it is code; for a NULL,
    `not tied down` where the row's `untied` names the part and `not in the code` otherwise;
    `—` for an empty value, a part the framework does not have."""
    if value is None:
        return text_run(_NOT_TIED_DOWN if untied else _NOT_IN_THE_CODE)
    if value == "":
        return text_run(_DOES_NOT_APPLY)
    return code_run(show(value)) if code else text_run(show(value))


def _untied(row: Mapping[str, object], part: str) -> bool:
    """Whether the row's `untied` names `part`: NULL because the paths disagree on it."""
    untied = row.get("untied")
    return isinstance(untied, (list, tuple)) and part in untied


def _schedule_reason(row: Mapping[str, object], redactor: Redactor) -> str:
    """A configured value's reason and detail. The detail does not name the environment, so two
    environments that fail the same way read as one entry
    (`` not set in `default`, `prod` (external: orders.rate is not set) ``)."""
    detail = redactor.redact_text(str(row["unresolved_detail"]))
    return f"{row['unresolved_reason']}: {detail}"


def _configured_values(rows: Sequence[dict[str, object]], redactor: Redactor) -> str:
    """One job's per-environment values, in the rows' environment order: environments that
    read the same thing share one entry (`` `v` in `a`, `b` ``), and one whose value could
    not be read says so with its reason and detail (`` not set in `prod` (external: orders.rate
    is not set) ``). A value is
    masked by this exit's redactor before it is compared — whole where a key it was read
    through names a secret (`redact_schedule_value`, the decision the bundle takes too) —
    so two environments that differ only in what the redactor hides read as the one entry
    they render as."""
    environments: dict[tuple[str | None, str | None], list[str]] = {}
    for row in rows:
        value = row["value"]
        keys = json.loads(str(row["keys"]))
        shown = None if value is None else redact_schedule_value(redactor, keys, str(value))
        reason = None if value is not None else _schedule_reason(row, redactor)
        environments.setdefault((shown, reason), []).append(f"`{row['environment']}`")
    entries = []
    for (shown, reason), names in environments.items():
        where = ", ".join(names)
        entries.append(
            f"not set in {where} ({reason})" if shown is None else f"`{shown}` in {where}"
        )
    return "; ".join(entries)


SECTION = Section(
    "scheduled work",
    reads=(
        "bean_conditions",
        "bean_presence",
        "resolved_schedules",
        "scheduled_work",
        "symbol_beans",
    ),
    build=build,
)
