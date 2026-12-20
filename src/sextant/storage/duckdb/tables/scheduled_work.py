"""The `scheduled_work` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# The first of the two NON-WIRE tables (2O design §4): work the framework
# starts on a clock rather than on a request. It is its own table and not a
# row in `endpoints` because `endpoints` is wire-true (user ruling) — a
# scheduled method serves no protocol, no address and no direction, and a row
# claiming any of the three would be an invented boundary.
#
# Pre-declared empty for the same reason `endpoints`/`shapes`/
# `resolved_config`/`open_questions` above are: the "scheduled_work" query
# must answer with an empty result, never an error, on a module that
# schedules nothing or a scan too weak to see it.
#
# Replaced WHOLE per resolve through scheduled_work_reset +
# scheduled_work_insert, and the reset runs once, in the pipeline, ahead
# of every writer rather than inside the engine — `derive_endpoints`'s own
# reason (`resolve/passes/endpoints.py`): 2O design §4a promises "Quartz: later
# catalog, same table", so more than one catalog will write here and a reset
# owned by the engine would leave only whichever ran last.
#
# In a bundle:
# A schedule's `expression` is the annotation's own literal, which `annotations.args`
# carries and masks on the way out (the grammar map) — so it masks here too, or the
# bundle hides a literal in one file and ships it in this one. Through the address map,
# `redact_text`'s rule, since the column is one string rather than a JSON document;
# `resolved_schedules.expression` takes the same map, being this column carried. Ordered
# on the table's own columns, the `endpoints` reasoning, so masking cannot reorder rows.
TABLE = Table(
    name="scheduled_work",
    columns=(
        # The scheduled method's own symbol (D00 §5a), module coordinates
        # included, exactly as the annotation's target names it. NULL where the
        # schedule is declared but the code that runs when it fires is not
        # reachable from the declaration (a Quartz trigger whose job was not
        # found): the row is then not a root.
        Column("handler", "TEXT", PLAIN),
        # Which KIND of schedule the declaration names, as the catalog's own
        # `triggers` map spells it — `cron`, `fixedRate` or `fixedDelay` today.
        # Catalog vocabulary rather than a D00 closed set: the framework owns the
        # word, so it lives in the catalog file with every other framework name
        # (D02's "there is no `if spring` anywhere in Sextant"). NULL where the
        # kind is not in the code.
        Column("trigger", "TEXT", PLAIN),
        # The trigger's own name where the framework gives one (a Quartz
        # trigger's identity), part of the schedule's identity beside `handler`
        # and `trigger` (Quartz design, ruling 5). EMPTY for `@Scheduled`, which
        # gives none; NULL where the framework gives one and the code does not
        # say what it is (or `untied` names it).
        Column("name", "TEXT", ADDRESS),
        # The trigger's declared expression, VERBATIM (2O design §4a) — the cron
        # string, or the delay/rate as it was written. Never normalised, never
        # evaluated: a `${...}` placeholder is preserved exactly as declared and
        # `resolution` says `unresolved` beside it. NULL where the walk could not
        # reach a literal; `expression_source` then says where it stopped.
        Column("expression", "TEXT", ADDRESS),
        # The bare descriptor (D00 §5a) of the method or field the walk to the
        # expression stopped at: a method in a jar has no module coordinates. Set
        # only when `expression` is NULL.
        Column("expression_source", "TEXT", PLAIN),
        # D00's resolution set. `resolved` where the expression is the literal the
        # framework will schedule on; `unresolved` where it is a property
        # placeholder this analysis did not substitute (COVERAGE names the
        # boundary); `partial` where part of the schedule is read and part is
        # not; `narrowed` where it is one of several candidates.
        Column("resolution", "TEXT", PLAIN),
        # D00's evidence set. Always `compiler`: every column above is read off
        # the class file — the annotation the compiler wrote there, or the calls
        # of a schedule built in code (the `scheduled_chain` style's builder
        # chains).
        Column("evidence", "TEXT", PLAIN),
        # The id of the catalog that derived this row — provenance, exactly as
        # `endpoints.catalog_id` is, and for the same reason: rule scoping, never
        # identity.
        Column("catalog_id", "TEXT", PLAIN),
        # The parts of the row, by column name (`handler`, `name`, `expression`,
        # in that order), that are NULL because the paths reaching this trigger
        # disagree on them, not because the code states none: a helper two
        # callers call with two names states both, and ties neither to the row
        # (Quartz design, R20). NULL where no part is.
        Column("untied", "VARCHAR[]", PLAIN),
        # Why the framework REFUSES the call that schedules this job, as text ("trigger
        # nightly is already bound to BJob"), read from what the catalog states the call does
        # (spec 2026-11-02 rule 7, `hand_off_effects`) [ruled 2026-11-02 by the user]. NULL on
        # every row the framework accepts. `resolution` keeps its meaning — how sure the read
        # is — so a refused row keeps the resolution it was read at, and may be `partial`. A
        # refused row's handler is NOT a root: the job never runs on this schedule.
        Column("refused", "TEXT", PLAIN),
    ),
    # The two NON-WIRE tables (2O design §4). Ordered on their whole content
    # rather than on a key, for the reason `open_questions` above states: these
    # rows carry no wire identity to order by, and an ordering with ties is one
    # that can change between runs (NFR-1). Two `@Scheduled` methods sharing a
    # trigger and an expression are two real rows — nothing but the handler
    # tells them apart — so the handler leads, then the trigger and its `name`
    # (two Quartz triggers of one kind differ only there), and `catalog_id` closes the tie
    # a second catalog claiming the same annotation would otherwise leave open.
    order=(
        "handler",
        "trigger",
        "name",
        "expression",
        "expression_source",
        "resolution",
        "evidence",
        "catalog_id",
        "untied",
        "refused",
    ),
    form=STORED,
    derivations={
        # 2O design §4's two non-wire families. Each is a reset/insert PAIR for the
        # reason `open_questions` is: the reset runs once per resolve from the
        # pipeline, the insert once per catalog from the engine.
        #
        # Clears the scheduled-work table for one resolve. Mirrors
        # open_questions_reset, and for the same reason rather than by analogy:
        # MORE THAN ONE catalog will write here (2O design §4a's "Quartz: later
        # catalog, same table"), so a reset owned by the engine would empty the table
        # once per catalog and leave only whichever ran last — `derive_endpoints`'s
        # own stated defect (`resolve/passes/endpoints.py`).
        #
        # The table itself is never dropped: schema.sql pre-declares it so the
        # "scheduled_work" query still succeeds on a module that schedules nothing.
        # Unconditional, so a resolve in which every catalog is skipped still leaves
        # an empty table rather than the previous run's rows.
        "scheduled_work_reset": Reset("scheduled_work"),
        # The `scheduled_work` engine's rows (2O design §4a). Every decision — which
        # annotation the catalog claims, which of its attributes name a trigger at
        # all, and what the expression literally says — is made in the pass itself, in
        # Python, where the annotation-argument grammar lives; this file is handed the
        # finished rows and only inserts them. The derive_call_endpoints.sql /
        # insert_resolved_config.sql precedent for a Python-built engine.
        #
        # Appends rather than replaces, the open_questions_insert precedent: more
        # than one catalog contributes rows within one resolve (2O design §4a's
        # "Quartz: later catalog, same table"), so emptying the table happens once per
        # resolve in scheduled_work_reset, outside this file.
        #
        # NO insert-if-absent guard, unlike derive_call_endpoints.sql, and the
        # difference is a property of what the two tables hold. An endpoint row is a
        # WIRE IDENTITY, which two catalogs can legitimately describe twice and which
        # must collapse to one. A scheduled row is a DECLARATION — this method, this
        # trigger, this expression — and two identical ones can only come from two
        # catalogs claiming the same annotation, which is a catalog defect a silent
        # dedup would hide. The pass deduplicates its OWN rows before they reach here
        # (an annotation cannot be written twice on one method), so a duplicate that
        # survives to this table is evidence and not noise.
        #
        # Parameters:
        #   $rows -- {handler, trigger, name, expression, expression_source, resolution,
        #            evidence, catalog_id, untied, refused}
        #            rows, one per trigger attribute the declaration writes. A
        #            declaration naming no trigger at all contributes none: there is
        #            no expression to carry, and a row with an empty schedule would
        #            claim work the framework never runs.
        "scheduled_work_insert": Rows(),
    },
)
