"""The `resolved_schedules` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, PLAIN, SCHEDULE_VALUE, keyed
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# A scheduled job's placeholder expression, per environment (spec
# 2026-10-23-configured-schedules §3b, option A): BESIDE `scheduled_work`, which
# keeps one row per job and its `unresolved`, because the job's schedule is still
# the deployment's. These rows are what the repository's own configuration says it
# is, environment by environment. One row per (`scheduled_work` row whose
# `expression` holds the config model's placeholder opener, environment of
# `resolved_config`); a job with no placeholder has none, and with no resolved
# environment the table is empty.
#
# A derived TABLE rather than a view because the rule it applies — delimiters,
# `:default`, relaxed key matching — is `resolve/rules/config.py::substitute`, in Python,
# and a SQL copy of it would be a second placeholder rule. Replaced whole per resolve
# through resolved_schedules_reset + resolved_schedules_insert, both run by
# its one writing pass (`resolve/passes/resolved_schedules.py`), the `return_flows` pairing.
#
# In a bundle:
# Spec 2026-10-23-configured-schedules §3b: a job's schedule as each environment's
# configuration resolves it. `value` IS configuration read into the bundle, so it masks
# as configuration does: WHOLE where a key it was read through names a secret — the
# schedule of `${app.token.cleanup.cron}` is that key's value, which `resolved_config`
# masks by the key — and otherwise by `redact_text`, the value patterns and URL userinfo
# stripping (`redact_schedule_value`, the one decision the document makes too). `keys`
# are configuration key NAMES, exported as `resolved_config.key` is. `expression` is
# `scheduled_work.expression` carried, and masks by that column's map.
TABLE = Table(
    name="resolved_schedules",
    columns=(
        # `scheduled_work.handler`, `.trigger`, `.name` and `.expression`, verbatim, so a reader
        # joins straight back. `expression` is part of the job's identity, not decoration: a
        # method carrying two schedules of one kind (`@Schedules`) is two `scheduled_work` rows
        # that share the others, and only the expression says which job a value belongs to.
        Column("handler", "TEXT", PLAIN),
        Column("trigger", "TEXT", PLAIN),
        Column("name", "TEXT", ADDRESS),
        Column("expression", "TEXT", ADDRESS),
        # One of `resolved_config`'s environments.
        Column("environment", "TEXT", PLAIN),
        # Every key the substitution asked this environment's configuration for, in the
        # order it asked, as a JSON array (the `participants.aliases` convention). What the
        # redactor's KEY rule is applied to at every exit: a schedule is the value of the
        # key that configures it, so a key naming a secret masks the value whole
        # (`resolve/passes/resolved_schedules.py::redact_schedule_value`).
        Column("keys", "TEXT", PLAIN),
        # The expression with every placeholder substituted from that environment's
        # resolved configuration, or the annotation's own `:default` where none sets the
        # key. NULL exactly when `unresolved_reason` is set.
        Column("value", "TEXT", keyed(SCHEDULE_VALUE, "keys")),
        # One word of the general reason list (`values._REASONS`), from the lookup.
        Column("unresolved_reason", "TEXT", PLAIN),
        # Text for a person, from the same lookup. NULL exactly when `unresolved_reason` is.
        Column("unresolved_detail", "TEXT", PLAIN),
    ),
    # Spec 2026-10-23-configured-schedules §3b: a placeholder job's value per environment,
    # read as `scheduled_work` is — the job's own (handler, trigger, name, expression) leads —
    # and then by environment, so one job's environments read as adjacent rows. Total
    # (NFR-1): a job has one row per environment, and two schedules of one kind on one
    # method (`@Schedules`) differ in `expression`, two named triggers in `name`.
    order=("handler", "trigger", "name", "expression", "environment"),
    form=STORED,
    derivations={
        # Spec 2026-10-23-configured-schedules §3b. A reset/insert pair owned by its one
        # writing pass, exactly as `return_flows` above is and for the same reason: nothing
        # but `resolve/passes/resolved_schedules.py` writes here.
        #
        # Clears `resolved_schedules` for one resolve (spec 2026-10-23-configured-schedules
        # §3b). Runs from the PASS rather than from the pipeline, the
        # return_flows_reset reasoning: the table has exactly one writer,
        # `resolve/passes/resolved_schedules.py`, so reset and insert belong together there.
        #
        # The table itself is never dropped: the schema pre-declares it so the
        # "resolved_schedules" query still succeeds on a module that schedules nothing
        # from configuration. Unconditional, so a resolve with no placeholder job, no
        # config model or no resolved environment still leaves an empty table rather
        # than the previous run's rows.
        "resolved_schedules_reset": Reset("resolved_schedules"),
        # `resolve/passes/resolved_schedules.py`'s rows (spec 2026-10-23-configured-schedules
        # §3b). Every decision — which jobs hold a placeholder, the delimiters and
        # `:default` of the config model, relaxed or exact key matching — is made in the
        # pass, through `resolve/rules/config.py::substitute`, the project's one placeholder
        # rule; this file is handed the finished rows and only inserts them. The
        # insert_resolved_config.sql / scheduled_work_insert precedent for a
        # Python-built derivation.
        #
        # Parameters:
        #   $rows -- {handler, trigger, name, expression, environment, keys, value,
        #             unresolved_reason, unresolved_detail} rows, one per (placeholder job,
        #             environment of `resolved_config`); the first four are the job's
        #             `scheduled_work` columns verbatim, `keys` a JSON array of the keys the
        #             substitution asked for.
        #             `value` is NULL exactly when `unresolved_reason` is set, one word of the
        #             general reason list (`values._REASONS`); `unresolved_detail` says where.
        "resolved_schedules_insert": Rows(),
    },
)
