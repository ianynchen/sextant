"""The `participants` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# ==========================================================================
# System scope (D01 "System scope — two native tables, everything else
# federated"). These two are the ONLY tables the system workspace owns; every
# participant's own graph is read through a view over its workspace, never
# copied. Written by `application/stitch`, one reset/insert pair each.
# ==========================================================================
TABLE = Table(
    name="participants",
    columns=(
        # The name this participant is MATCHED by: a service-discovery name a client
        # states (`customers-service`) is matched against this. On the reactor path it
        # is the module's artifactId, which is what Spring's `spring.application.name`
        # defaults to and what every `lb://` in the two pinned gateways names.
        Column("name", "TEXT", OMITTED),
        # `service` or `external`. Only `service` is written on the reactor path — a
        # declared external host is a `system.yml` fact and there is no manifest
        # (M06 "External participants", not built; user decision 5).
        Column("kind", "TEXT", OMITTED),
        # The build coordinate, so two modules whose artifactId collides across groups
        # are still two participants. `modules.json`'s own `module_id`.
        Column("module_id", "TEXT", OMITTED),
        # **Every other name this participant answers to**, as a JSON array (D01's system
        # scope names this column; `M05`'s output calls it the alias index).
        #
        # A build coordinate is not a service name. The artifactId is
        # `spring-petclinic-customers-service` and every client states `customers-service` —
        # the name the module registers in discovery, read from the configuration key a
        # catalog declares (`participant_name_key`). Without it a client naming a service by
        # its registered name matches no participant at all, which is measured: that corpus
        # scores 0 links on the artifactId alone.
        Column("aliases", "TEXT", OMITTED),
        # Where this participant's graph is read FROM, and the obligation D01 attaches
        # to recording it: one unreachable at query time fails naming it, never a
        # shorter answer. A module workspace on the reactor path, a bundle under M05.
        Column("location", "TEXT", OMITTED),
        # The commit the participant was analyzed at, from its own metadata.
        Column("commit_id", "TEXT", OMITTED),
        # Whether this participant's graph could be read at all. A module `analyze`
        # skipped, or one whose workspace is missing, is `absent` WITH a reason —
        # M06's rule depends on it: an unmatched call into an absent participant is
        # attributed to the gap rather than reported as an architectural finding.
        Column("present", "BOOLEAN", OMITTED),
        Column("absent_reason", "TEXT", OMITTED),
    ),
    # D01's system scope. The two native tables, ordered for NFR-1 exactly as every
    # other query here is: a tie left to insert order is not an ordering.
    order=("name", "module_id"),
    form=STORED,
    derivations={
        # D01's system scope, written by `application/stitch`. A reset/insert pair each,
        # both run once per `system analyze` — unlike the resolve tables above, where the
        # reset is the pipeline's and the insert is per catalog.
        #
        # Replaced WHOLE per `system analyze`, the `endpoint_metadata` discipline: this table
        # states which participants ONE run could read, and a row surviving from a previous run
        # would claim a participant that may no longer be in the reactor at all.
        "participants_reset": Reset("participants"),
        # D01's system scope, first of the two native tables. One row per participant the
        # reactor names, present or absent — an ABSENT one is a row on purpose, because M06's
        # rule depends on being able to tell "a call into a participant nobody could read" from
        # "a call into nothing", and a missing row cannot say which.
        #
        # A plain insert, not insert-if-absent: `participants_reset` runs immediately before
        # it and one run writes each participant once. The guard on `insert_endpoint_metadata`
        # exists because three passes reach it; one pass reaches this.
        "participants_insert": Rows(),
    },
)
