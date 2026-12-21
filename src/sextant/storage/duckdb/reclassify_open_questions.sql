-- `reclassify_protocol.sql`'s second half (2H Task 6 fix round 1): the 2K
-- hand-off ledger follows the rows it asks about.
--
-- **Why this exists.** `open_questions.protocol` is a SNAPSHOT of the wire
-- identity taken when a question was recorded, not a foreign key (`tables/open_questions.py`
-- says so: the endpoint table is rebuilt every resolve, so a key into it would
-- name nothing outside the run). `parse_binding` runs BEFORE the
-- reclassification and copies each row's protocol as it stood then, so a
-- reclassified row's `payload_binding` question would keep publishing the old
-- protocol while `endpoints` published the new one — two tables in one bundle
-- disagreeing about one channel. (`format_conflict` questions cannot go stale:
-- the format ladder runs AFTER this pass and reads the protocol it left.)
--
-- **Why a second file rather than a second statement.** DuckDB binds prepared
-- parameters only on the LAST statement of a multi-statement execute, so the
-- two UPDATEs cannot share one file while both read `$rows`. They are one
-- family regardless: the same parameter, the same call site, run back to back
-- in `resolve/passes/protocol_hint.py` — this one FIRST, because the question is
-- found by the row's identity as it stands before the reclassification, read
-- off the row `row_id` names.
--
-- **The match is WIDER here, and that is a stated limitation rather than an
-- oversight.** The ledger carries three of the six identity columns — no
-- `direction`, `handler` or `caller` — because a question is about a wire
-- identity, not about a symbol. So where two endpoint rows share
-- `(protocol, method, path)` and only ONE of them reclassifies, a question
-- belonging to the other moves too: the ledger cannot tell them apart, and
-- nothing in it could. Moving is still the right side to err on — the row a
-- reader looks up by identity is the one that just changed protocol — but a
-- future ledger that carried the handler could tighten this.
--
-- Parameters:
--   $rows -- the same struct `reclassify_protocol.sql` is handed, {row_id,
--            reclassified}; a struct per call site, not a struct per statement.
UPDATE open_questions q
SET protocol = h.reclassified
FROM (SELECT UNNEST(
    $rows::STRUCT(row_id BIGINT, reclassified VARCHAR)[]
) AS h)
JOIN endpoints e ON e.row_id = h.row_id
WHERE q.protocol IS NOT DISTINCT FROM e.protocol
  AND q.method   IS NOT DISTINCT FROM e.method
  AND q.path     IS NOT DISTINCT FROM e.path;
