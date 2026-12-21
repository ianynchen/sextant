"""The `value_resolutions` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# Spec 2026-09-22 §3d and §7a: what the backward value walk WOULD resolve, and
# what it could not, at every position a catalog asked about.
#
# **It is a review list, and nothing reads it to derive a row.** §7 states the
# risk this whole work carries: converting misses into answers means every
# conversion is a new assertion, across fourteen shipped catalogs, and a
# migration diff shows MOVEMENT rather than WRONGNESS — a wrong address looks
# exactly like a right one in a diff. So the walk runs in shadow mode, writes
# here, and publishes nothing; each migration then flips one engine with its
# diff already read.
#
# **Bounded by what catalogs ASK, never by the facts.** How narrow that bound
# is was measured estate-wide by Task 4 and is stated in ONE place —
# `docs/research/2026-09-23-value-walk-measurement.md` §2, where the asked
# surface is reported beside the ceiling it is a fraction of. This comment
# cites it rather than carrying a copy: the figure moved once and four copies
# of it did not. A row per fact would be a second copy of the argument
# grammar; a row per ask is a list a person can read.
#
# **Empty unless the analysis was run in shadow mode** (`--shadow`), and
# emptied at the start of every resolve either way: rows describing a walk
# THIS analysis did not run would be a review list about another workspace.
# Replaced whole through value_resolutions_reset +
# value_resolutions_insert, both run from the one pass that writes here
# (`resolve/passes/shadow.py`) — the roots_reset discipline, since there is
# exactly one writer.
#
# In a bundle:
# Spec 2026-09-22 §3d/§7a's shadow review list, and its `value` column is masked by
# the ADDRESS map rather than by the grammar one. That is the map's own rule applied
# rather than a choice per table: a `would_resolve` row carries the string an engine
# WOULD publish as `endpoints.path`, so it is the same value the address map already
# masks one table along, and masking it by a different rule would spell one address
# two ways in one bundle. `value_resolutions.value` is staged INTO that map beside
# the four address columns (`Schema.stage`), for the reason the map's own
# comment gives about `roots.path`: a map built from the columns that existed when it
# was written leaves any later address unmasked with nothing saying so.
#
# Empty in every ordinary bundle — the table is filled only by `--shadow` — and
# exported anyway, because there is no exclusion class (the export ratchet), and
# because a shadow bundle is exactly the artefact a reviewer would hand to someone
# else to read.
TABLE = Table(
    name="value_resolutions",
    columns=(
        # Which catalog asked. It is what BOUNDS this table, so a row that could
        # not name it would not be able to say why it is here — and it is how
        # Tasks 7-9 read their own engine's candidate conversions before changing
        # it, and how COVERAGE's boundary statements are generated per framework
        # rather than hand-written (§3d). Two catalogs asking about one position
        # are two rows, because they are two questions that will be migrated at
        # two different times.
        Column("catalog", "TEXT", PLAIN),
        # The position, spelled the way D01 spells one everywhere else: the
        # method containing the call site, module-prefixed exactly as
        # `call_sites.caller` does (D00 §5a), its control-flow `ordinal` within
        # that method, and the slot on that call.
        Column("caller", "TEXT", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        # TEXT rather than INTEGER because a slot is an argument index OR the
        # receiver (§1b: one entry point, not two — a receiver is a slot like any
        # other). No shipped catalog asks about a receiver today; a column that
        # could not spell one would have to be migrated the day one does.
        Column("slot", "TEXT", PLAIN),
        # The crossings the walk made to reach this answer, outermost first,
        # joined with ` -> `. **The unit of resolution is the PATH, not the
        # position** (§1c, ruling M-1): a helper called from two sites with
        # different values is two rows here, never the four combinations a
        # per-position reading would mint. The EMPTY STRING is the answer for a
        # position the walk read without crossing anything, which is most of them.
        Column("path", "TEXT", PLAIN),
        # The review question, and the only one a reader of this table is asking:
        # `would_resolve` — a value an engine does not publish today and would
        # once it is migrated, so a NEW CLAIM to be read — or `unresolved`, a miss
        # that stays a miss and is what COVERAGE reports.
        Column("outcome", "TEXT", PLAIN),
        # §1b's answer kinds, carried beside the outcome because they are not the
        # same question. `literal`, `expression` (a `${…}` or a composed address,
        # verbatim with its holes unfilled), `absent` (the code STATES there is no
        # value — an explicit null, a zero-length varargs call, which is an answer
        # and not a miss) or `unresolved`.
        Column("answer_kind", "TEXT", PLAIN),
        # `string`, `int`, `bool`, or `symbol` for a declaration reference. **It
        # is load-bearing rather than decoration**: a `symbol` answer carries
        # `com/acme/OrderWorker#`, and a catalog reading a destination out of that
        # slot would publish a symbol as an address — a fabrication at `resolved`,
        # which is the one failure §7 says this work risks. A reviewer reading a
        # `would_resolve` row checks this column first.
        Column("literal_kind", "TEXT", PLAIN),
        # What the walk read, verbatim. NULL for `absent` and for every
        # `unresolved` row, which carry no value by construction.
        Column("value", "TEXT", ADDRESS),
        # §1d's closed reason set on an `unresolved` row, NULL otherwise:
        # `not_readable`, `non_enumerable`, `escapes`, `no_writer`, `external`,
        # `cycle`. Today every miss in this project collapses into one word, so
        # COVERAGE can say only "unresolved" and a reader cannot tell "we cannot
        # see the jar" from "the code branches". This column is the place that
        # vocabulary is recorded; without it §1d is decoration.
        Column("reason", "TEXT", PLAIN),
    ),
    # Spec 2026-09-22 §3d/§7a's shadow review list. Empty on every analysis that
    # did not ask for shadow mode, which is what an ordinary run should answer.
    #
    # The ordering is what a REVIEWER reads it in: one catalog's questions
    # together, then position, then path — because the review is per catalog
    # (Tasks 7-9 migrate one engine at a time and read their own rows first),
    # and because a position answered on several paths is several rows that
    # belong beside one another. Total by construction: (catalog, caller,
    # ordinal, slot, path) is the row's identity, so no tie survives it.
    order=("catalog", "caller", "ordinal", "slot", "path"),
    form=STORED,
    derivations={
        # Spec 2026-09-22 §3d/§7a. A reset/insert pair owned by its one writing pass
        # (`resolve/passes/shadow.py`), the `roots`/`reachability` discipline — but with the RESET
        # run on every resolve and the insert only in shadow mode, so an ordinary analysis
        # empties a table it never fills rather than leaving a previous shadow run's review
        # list behind. The file itself says why that is not merely tidy.
        #
        # Clears spec 2026-09-22 §3d's shadow review list for one resolve.
        #
        # Runs from the PASS rather than from the pipeline, the roots_reset
        # precedent and for the same reason: `value_resolutions` has exactly one
        # writer, `resolve/passes/shadow.py`, so reset and insert belong together there.
        #
        # **UNCONDITIONAL, including on a run with shadow mode OFF**, which is the
        # whole point of it. A workspace analysed once with `--shadow` and again
        # without it would otherwise keep the first run's rows — a review list
        # describing a walk this analysis did not run, against sites this analysis may
        # have moved. `reachability_reset` records what the missing reset cost
        # there; this one exists so it cannot happen here.
        #
        # The table itself is never dropped: the schema pre-declares it so the
        # "value_resolutions" query and the export both answer with an empty result on
        # every ordinary analysis, which is what they should answer.
        "value_resolutions_reset": Reset("value_resolutions"),
        # Spec 2026-09-22 §7a's shadow rows: what the walk WOULD resolve at every
        # position a catalog asked about, and what it could not.
        #
        # The rows are built in `resolve/passes/shadow.py` — which catalog asks about which
        # slot, and what the walk answers there, are that pass's rules, and restating
        # any of it as SQL would be a second answer (the roots_insert /
        # reachability precedent for a Python-built derivation). This file
        # is handed the finished rows and only inserts them.
        #
        # NO insert-if-absent guard. A row is (catalog, caller, ordinal, slot, path)
        # and the pass emits each such tuple once by construction: the positions are
        # deduplicated before the walk runs, and a site's bindings are one per
        # DISTINCT path (§1c). A duplicate surviving to this table would be a defect
        # in the pass, and a silent dedup here would hide it.
        #
        # Parameters:
        #   $rows -- {catalog, caller, ordinal, slot, path, outcome, answer_kind,
        #            literal_kind, value, reason} rows, one per (asked position, path).
        "value_resolutions_insert": Rows(),
    },
)
