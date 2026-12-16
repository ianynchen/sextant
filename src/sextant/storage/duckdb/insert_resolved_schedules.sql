-- `resolve/passes/resolved_schedules.py`'s rows (spec 2026-10-23-configured-schedules
-- §3b). Every decision — which jobs hold a placeholder, the delimiters and
-- `:default` of the config model, relaxed or exact key matching — is made in the
-- pass, through `resolve/rules/config.py::substitute`, the project's one placeholder
-- rule; this file is handed the finished rows and only inserts them. The
-- insert_resolved_config.sql / insert_scheduled_work.sql precedent for a
-- Python-built derivation.
--
-- Parameters:
--   $rows -- {handler, trigger, name, expression, environment, keys, value,
--             unresolved_reason, unresolved_detail} rows, one per (placeholder job,
--             environment of `resolved_config`); the first four are the job's
--             `scheduled_work` columns verbatim, `keys` a JSON array of the keys the substitution asked for.
--             `value` is NULL exactly when `unresolved_reason` is set, one word of the
--             general reason list (`values._REASONS`); `unresolved_detail` says where.
INSERT INTO resolved_schedules (handler, trigger, name, expression, environment, keys, value,
                                unresolved_reason, unresolved_detail)
SELECT r.handler, r.trigger, r.name, r.expression, r.environment, r.keys, r.value,
       r.unresolved_reason, r.unresolved_detail
FROM (SELECT UNNEST(
    $rows::STRUCT(
        handler VARCHAR, trigger VARCHAR, name VARCHAR, expression VARCHAR,
        environment VARCHAR,
        keys VARCHAR, value VARCHAR, unresolved_reason VARCHAR, unresolved_detail VARCHAR
    )[]
) AS r);
