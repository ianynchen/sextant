"""The `open_questions` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, CANDIDATES, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Statement, Table

# The 2K hand-off ledger (2G design §6): one row per question a programmatic
# pass could not answer and refused to guess at. Pre-declared empty for the
# same reason `endpoints`/`shapes`/`resolved_config` above are — the
# "open_questions" query must answer with an empty result, never an error,
# on a run where no pass had anything to ask.
#
# Replaced WHOLE per resolve through open_questions_reset +
# open_questions_insert, and the reset runs once, in the pipeline, ahead
# of every writer rather than inside one of them: MORE THAN ONE pass writes
# here (the format ladder's `format_conflict`, the parse-binding pass's
# `payload_binding`), so a reset owned by either would erase the other's
# rows depending on which ran first.
#
# Programmatic passes never READ this table (2G design §6): it is a hand-off
# to 2K's enrichment seat, not an input, and a pass that read its own
# unanswered questions back would be answering them.
#
# In a bundle:
# The ledger carries the SAME `path` an endpoint row does — it is keyed on
# a wire identity — so it masks by the same map. Render and export must
# agree about one address: a question rendered against a stripped address
# and exported against a bare one names two different rows. Its
# `candidates` mask by the call the document and the brief make on them.
TABLE = Table(
    name="open_questions",
    columns=(
        # The endpoint's wire identity (D01 §3), carried rather than joined: the
        # row is an artifact a human and 2K read, and a foreign key into a table
        # that is rebuilt every resolve would name nothing outside this run.
        Column("protocol", "TEXT", PLAIN),
        Column("method", "TEXT", PLAIN),
        Column("path", "TEXT", ADDRESS),
        # One of the closed set `payload_binding`, `format_conflict`,
        # `channel_destination`, `service_identity`, `environment_divergence`,
        # `binder_protocol`, `unselected_binding`, `handler_protocol`,
        # `registration_activation`, `self_exchange`, `routing_conflict`,
        # `routing_depth`, `web_stack`, `prefix_not_measured`,
        # `refused_registration`, `handler_pass_through`, `mount_prefix` and `not_read` - checked in
        # `resolve/base/open_questions.py`, which
        # owns the set (its `QUESTIONS`, with each kind's reason) and refuses
        # anything outside it. This list is kept equal to that tuple.
        Column("question", "TEXT", PLAIN),
        # The answers that were on the table, as a JSON array — each carrying
        # what it would have made the format or payload type, where it was seen,
        # and why no rung could choose it. Sorted by the pass that writes it, so
        # two runs produce the same bytes (NFR-1).
        Column("candidates", "JSON", CANDIDATES),
        # The evidence TRAIL, in prose: which columns and configuration keys the
        # pass actually read to reach the impasse. Deliberately NOT one of D00's
        # closed evidence tiers — an unanswered question has no tier, and the
        # reader of this table needs to know where to look, not how much to
        # trust an answer nobody gave.
        Column("evidence", "TEXT", PLAIN),
        # The endpoint row's own markers (`endpoints.path_kind`/`method_kind`, Vert.x spec §3a),
        # carried with the identity they qualify by the pass that filed the question against
        # that row: without them a question on a row serving every verb renders its NULL
        # `method` as a verb nobody read, and a pattern path as an address. NULL on a question
        # filed against no endpoint row, and on every row whose identity needs no marker. Not
        # part of the question's identity (`domain/enrichment.question_identity`): they say
        # what the identity's columns mean, not which row it is. Last, so a workspace migrated
        # by adding columns has the same column order.
        Column("method_kind", "TEXT", PLAIN),
        Column("path_kind", "TEXT", PLAIN),
    ),
    # The 2K hand-off ledger (2G design §6). Ordered by the wire identity the
    # row carries, `question` breaking a tie where one endpoint raises both
    # kinds — "rows are ordered by wire identity for NFR-1 determinism", and
    # an ordering with ties is one that can change between runs.
    #
    # Wire identity plus `question` is NOT total, which is why the row's own
    # content closes it: two listeners on one destination are two rows sharing
    # every one of those four columns (`endpoints` itself orders by
    # `handler, caller` for exactly this reason), and their order would
    # otherwise be the insert order rather than an ordering. `candidates` is
    # cast to text because it is the answer that differs between two such
    # rows, and `evidence` then the two markers are the last tie-breaks — two
    # rows agreeing on all eight are the same question asked twice and may
    # appear in either order without changing a byte.
    order=(
        "protocol",
        "method",
        "path",
        "question",
        "candidates::VARCHAR",
        "evidence",
        "method_kind",
        "path_kind",
    ),
    form=STORED,
    derivations={
        # Run BEFORE prefix_endpoint_paths with the same rows: the questions are matched by
        # the identity that statement is about to change (the file says why).
        "prefix_question_paths": Statement("prefix_question_paths.sql"),
        "reclassify_open_questions": Statement("reclassify_open_questions.sql"),
        # Clears the 2K hand-off ledger for one resolve. Mirrors
        # resolved_config_reset: the table itself is never dropped (the schema
        # pre-declares it), and this runs exactly once per resolve,
        # unconditionally — so a resolve in which every pass could answer every
        # question still leaves an empty table rather than the previous run's rows.
        #
        # Unlike the resolved_config reset, this one runs from the PIPELINE rather
        # than from inside the pass that writes: two passes write these rows (2G
        # design §6's two question kinds), and a reset owned by either would erase
        # the other's.
        "open_questions_reset": Reset("open_questions"),
        # One question a pass could not answer and refused to guess at (2G design
        # §6). The insert-only half of the reset/replace pair the ledger is
        # rebuilt through; `resolve/base/open_questions.py` is the only caller, and it
        # has already checked `question` against the closed set (seven values since
        # F2 §3.4; this comment said TWO, which it has not been since Phase 2G) and
        # ordered the rows.
        #
        # Appends rather than replaces, the derive_shapes.sql precedent: several
        # passes contribute rows within one resolve, so emptying the table happens
        # once per resolve in open_questions_reset, outside this file.
        #
        # Parameters:
        #   $rows -- {protocol, method, path, question, candidates, evidence,
        #            method_kind, path_kind} rows. `candidates` arrives as JSON TEXT,
        #            already serialized and key-sorted by the pass, and is cast to JSON
        #            here so the column holds a document rather than a string.
        "open_questions_insert": Rows(),
    },
)
