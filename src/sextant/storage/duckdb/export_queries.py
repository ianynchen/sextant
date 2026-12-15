"""Holds the queries that write the tables of an export bundle."""

from sextant.storage.duckdb.named_sql import _NAMED_QUERIES

# What the export PROJECTION masks (2K design §1), each named where its own
# query below says why. ONE MAP PER RULE, because the rule is the thing that
# must not be duplicated — not the column:
#
#   addresses    `endpoints.path`/`.peer`, `open_questions.path`, `roots.path`,
#                `endpoint_metadata.path`, `endpoint_conditions.path`,
#                `scheduled_work.expression`, `resolved_schedules.expression`,
#                `hops.path`
#   schedules    `resolved_schedules.value` (`redact_schedule_value`: whole by the
#                keys it was read through, else `redact_text`)
#   candidates   `open_questions.candidates` (`redact_candidates`)
#   the grammar  `call_sites.arguments`, `annotations.args`,
#                `return_flows.value`, `method_returns.value`,
#                `bean_conditions.expression` (and the view repeating it)
#   evidence     `bean_conditions.evidence`, `bean_presence.evidence` and the
#                views repeating them — free text quoting the grammar
#   config       `resolved_config.value`, `config_entries.value`, and
#                `config_entry` fact payloads (`_stage_fact_redactions`, joined
#                by BOTH the `facts/*.parquet` stream and `graph/raw_facts`)
#
# A column joins the map its VALUE belongs to, never one chosen per table:
# `roots.path` is carried column-for-column from the endpoint that named the
# handler, so a root masked by a different map would name a different thing;
# and all four grammar columns are built from the same string constants read
# out of bytecode, so a hardcoded `https://user:pass@host` reaches a bundle
# through any of them.
# The masking is here and only here: the workspace itself keeps verbatim values,
# because analysis needs them — peer resolution substitutes real addresses —
# and the user's own disk is not the trust boundary. The bundle is.
#
# The mechanism is a LEFT JOIN against a staged substitution table, not a
# scalar function: DuckDB's Python UDFs require numpy, which is not a
# dependency here, and restating the redactor's rules as SQL would be a second
# copy of `domain/redaction.py` drifting beside the first. `_stage_redactions`
# computes the masked strings in Python, through the one redactor, and stages
# only the ones that actually change; `coalesce` leaves every other value
# exactly as the table holds it, byte for byte.
_REDACTED_CONFIG_VALUES = "redacted_config_values"
_REDACTED_ADDRESSES = "redacted_addresses"
# `open_questions.candidates` — a `self_exchange` candidate carries a peer, and an
# `environment_divergence` one per-environment config values — through `redact_candidates`.
_REDACTED_CANDIDATES = "redacted_candidates"
_REDACTED_JSON = "redacted_json"
_REDACTED_PAYLOADS = "redacted_payloads"
# Free text that QUOTES the grammar — a condition's `evidence`, which repeats its expression
# (`bean_presence`'s "the configured value is unknown here: …"), a placeholder's raw
# spelling or a configured value — masked by `redact_condition_evidence`: each quoted value by
# its key, the rest by `redact_text`, since it is not a JSON document `redact_json` can walk.
_REDACTED_EVIDENCE = "redacted_evidence"
# `resolved_schedules.value`, keyed on (keys, value) — a schedule is the value of the keys
# that configure it, so it masks by them (`redact_schedule_value`), as `resolved_config`'s
# map keys on (key, value).
_REDACTED_SCHEDULE_VALUES = "redacted_schedule_values"
# `config_entries` is the RAW half of what `resolved_config` holds resolved —
# the same values, before the resolver joined them — so it masks by the same
# rule through the same `Redactor.redact_value`, keyed on the entry's own
# `key_path` exactly as `redact_config_entry_line` keys it. Its own map rather
# than `_REDACTED_CONFIG_VALUES` because the two are keyed on different key
# spellings: a raw entry's `key_path` and a resolved row's `key` are not
# always the same string, and a join across them would silently miss.
_REDACTED_ENTRY_VALUES = "redacted_entry_values"


# One query per table and view IN THE SCHEMA — all of them, with no exclusion
# class. The ratchet runs the direction that catches the defect: an object in
# `schema.sql` with no query here is a TEST FAILURE
# (`tests/storage/test_workspace.py`), not a quiet omission.
#
# It used to be eleven hand-listed names, and the SEVEN they omitted —
# `raw_facts`, `call_edges` (1,393 rows on `mall-admin`), `return_flows` (444),
# `roots` (79), and the three views `config_entries`, `field_writes` and
# `method_returns` — were dropped from every bundle with nothing saying so. A
# consumer could read a rendered trace and had no way to recompute or check
# what it asserted. Ruled by the user: **nothing is dropped on export.**
# Parquet, DuckDB and the indices exist so an agent or a program can query
# fast, and making a consumer re-derive what we already hold is the friction
# the format removes.
#
# `_EXPORTED_TABLES` is DERIVED from this dict rather than restated beside it,
# so adding a table asks its author exactly two questions and neither can be
# skipped: *does it export?* — write the query or the ratchet fails — and *does
# analysis read its values?* — yes keeps the real value and redacts here, no
# redacts at the origin instead (§6.2). There is no third answer to either.
_EXPORT_QUERIES = {
    "documents": _NAMED_QUERIES["documents"],
    # `path` and `peer` are the columns that can carry a whole address (D01
    # §3, 2I's unsplit-expression ruling), so they carry URL userinfo too.
    # Ordered on the table's own columns — `e.path`, not the projected alias —
    # so masking a row cannot reorder the file (NFR-1). `row_id` is left out:
    # it names a row for one resolve and nothing outside it.
    "endpoints": f"""
        SELECT e.* EXCLUDE (row_id)
                   REPLACE (coalesce(p.masked, e.path) AS path,
                            coalesce(q.masked, e.peer) AS peer)
        FROM endpoints e
        LEFT JOIN {_REDACTED_ADDRESSES} p ON p.address = e.path
        LEFT JOIN {_REDACTED_ADDRESSES} q ON q.address = e.peer
        ORDER BY e.protocol, e.method, e.path, e.handler, e.caller
    """,
    # The ledger carries the SAME `path` an endpoint row does — it is keyed on
    # a wire identity — so it masks by the same map. Render and export must
    # agree about one address: a question rendered against a stripped address
    # and exported against a bare one names two different rows. Its
    # `candidates` mask by the call the document and the brief make on them.
    "open_questions": f"""
        SELECT o.protocol, o.method, coalesce(a.masked, o.path) AS path, o.question,
               coalesce(c.masked::JSON, o.candidates) AS candidates, o.evidence,
               o.method_kind, o.path_kind
        FROM open_questions o
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = o.path
        LEFT JOIN {_REDACTED_CANDIDATES} c ON c.original = o.candidates::VARCHAR
        ORDER BY o.protocol, o.method, o.path, o.question, o.candidates::VARCHAR, o.evidence,
                 o.method_kind, o.path_kind
    """,
    # The live exposure 2K closes: this table's `value` column exported
    # verbatim. Joined on (key, value) rather than key alone because one key
    # resolves to different values in different environments, and the mask a
    # key pattern produces is the same either way only by coincidence — a
    # value pattern's is not.
    "resolved_config": f"""
        SELECT c.key, coalesce(m.masked, c.value) AS value, c.source, c.environment,
               c.unresolved_reason, c.unresolved_detail, c.resolution
        FROM resolved_config c
        LEFT JOIN {_REDACTED_CONFIG_VALUES} m ON m.key = c.key AND m.value = c.value
        ORDER BY c.environment, c.key
    """,
    # Where a config row exists: `expression` and `evidence` quote the code's test, masked
    # as `endpoint_existence`'s are.
    "config_existence": f"""
        SELECT x.* REPLACE (coalesce(j.masked, x.expression) AS expression,
                            coalesce(t.masked, x.evidence) AS evidence)
        FROM config_existence x
        LEFT JOIN {_REDACTED_JSON} j ON j.original = x.expression
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = x.evidence
        ORDER BY x.environment, x.key, x.route, x.position, x.via, x.kind, x.expression
    """,
    "shapes": _NAMED_QUERIES["shapes"],
    "shape_fields": _NAMED_QUERIES["shape_fields"],
    # A schedule's `expression` is the annotation's own literal, which `annotations.args`
    # carries and masks on the way out (the grammar map) — so it masks here too, or the
    # bundle hides a literal in one file and ships it in this one. Through the address map,
    # `redact_text`'s rule, since the column is one string rather than a JSON document;
    # `resolved_schedules.expression` takes the same map, being this column carried. Ordered
    # on the table's own columns, the `endpoints` reasoning, so masking cannot reorder rows.
    "scheduled_work": f"""
        SELECT w.handler, w.trigger, coalesce(n.masked, w.name) AS name,
               coalesce(a.masked, w.expression) AS expression,
               w.expression_source, w.resolution, w.evidence, w.catalog_id, w.untied,
               w.refused
        FROM scheduled_work w
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = w.expression
        LEFT JOIN {_REDACTED_ADDRESSES} n ON n.address = w.name
        ORDER BY w.handler, w.trigger, w.name, w.expression, w.expression_source, w.resolution,
                 w.evidence, w.catalog_id, w.untied, w.refused
    """,
    # `error_handlers` exports through its named query verbatim, and the reason is that it
    # carries no masked column: a scope attribute is a package or a type, an exception and
    # a response shape are types, and a status is a status. Stated rather than left to
    # inference, because "this table is exported unmasked" is the claim a reviewer has to
    # be able to check.
    "error_handlers": _NAMED_QUERIES["error_handlers"],
    # Spec 2026-10-23-configured-schedules §3b: a job's schedule as each environment's
    # configuration resolves it. `value` IS configuration read into the bundle, so it masks
    # as configuration does: WHOLE where a key it was read through names a secret — the
    # schedule of `${app.token.cleanup.cron}` is that key's value, which `resolved_config`
    # masks by the key — and otherwise by `redact_text`, the value patterns and URL userinfo
    # stripping (`redact_schedule_value`, the one decision the document makes too). `keys`
    # are configuration key NAMES, exported as `resolved_config.key` is. `expression` is
    # `scheduled_work.expression` carried, and masks by that column's map.
    "resolved_schedules": f"""
        SELECT s.handler, s.trigger, coalesce(n.masked, s.name) AS name,
               coalesce(a.masked, s.expression) AS expression,
               s.environment, s.keys, coalesce(v.masked, s.value) AS value,
               s.unresolved_reason, s.unresolved_detail
        FROM resolved_schedules s
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = s.expression
        LEFT JOIN {_REDACTED_ADDRESSES} n ON n.address = s.name
        LEFT JOIN {_REDACTED_SCHEDULE_VALUES} v ON v.keys = s.keys AND v.value = s.value
        ORDER BY s.handler, s.trigger, s.name, s.expression, s.environment
    """,
    # `arguments` and `args` carry JSON the analysis read out of code, and a
    # hardcoded `https://user:pass@host` literal lands in one whole. They pass
    # `redact_json` — userinfo stripping over every string leaf — and NOT the
    # key-based rule: a call argument is not a configuration key, and the path
    # and URL literals in one ARE the wire identities the linking tier matches
    # services on (2K Task 1 review, ruled). Joined on the column's own
    # canonical JSON text, which is what `_stage_redactions` staged.
    "call_sites": f"""
        SELECT c.* REPLACE (coalesce(j.masked::JSON, c.arguments) AS arguments,
                            coalesce(g.masked, c.guards) AS guards)
        FROM call_sites c
        LEFT JOIN {_REDACTED_JSON} j ON j.original = c.arguments::VARCHAR
        LEFT JOIN {_REDACTED_JSON} g ON g.original = c.guards
        ORDER BY c.caller, c.ordinal
    """,
    "symbols": "SELECT * FROM symbols ORDER BY symbol",
    "annotations": f"""
        SELECT a.target, a.annotation, coalesce(j.masked::JSON, a.args) AS args,
               a.type_path, a.retention
        FROM annotations a
        LEFT JOIN {_REDACTED_JSON} j ON j.original = a.args::VARCHAR
        ORDER BY a.target, a.annotation, a.type_path, a.args
    """,
    # ---- The six a bundle used to drop, plus the fact table itself (C10) ----
    #
    # The fact stream ALSO travels as `facts/<document_id>.parquet`, one file
    # per document, which is the shape a reader wanting ONE document's facts
    # needs. This is the other shape: the whole table, queryable in a single
    # scan beside the derived tables it explains. Same rows, same mask, same
    # `_REDACTED_PAYLOADS` map — `export_facts` and this cannot disagree,
    # because there is one map and one redactor behind both.
    #
    # `rowid` is the order the facts were loaded in, which is the order the
    # fact files declare them in (D00 §7) — the same ordering `export_facts`
    # already ships on, reused rather than invented.
    "raw_facts": f"""
        SELECT f.kind, f.document_id, coalesce(m.masked::JSON, f.payload) AS payload
        FROM raw_facts f
        LEFT JOIN {_REDACTED_PAYLOADS} m ON m.original = f.payload::VARCHAR
        ORDER BY f.rowid
    """,
    # Carries a whole address in `path` — copied column-for-column from the
    # `endpoints` row that named the handler — so it masks through the SAME
    # address map those columns and `open_questions.path` use. A root masked
    # differently from the endpoint it was carried from would name two
    # different things.
    #
    # Ordering is the named query's, which is total where `handler` alone is
    # not: one method can be both a request target and a clock target, and one
    # handler can serve three addresses.
    # F8 §9.4 (W37). The alternate orderings. Their masking is their base table's, applied
    # again here rather than referenced: `roots.path` is an address, and a second file of
    # the same rows that skipped the mask would be the leak the index bundle just had.
    "call_edges_by_callee": (
        "SELECT * FROM call_edges_by_callee ORDER BY callee, caller, ordinal, target"
    ),
    "roots_by_address": f"""
        SELECT r.handler, r.root_kind, r.protocol, r.method,
               coalesce(a.masked, r.path) AS path, r.method_kind, r.path_kind
        FROM roots_by_address r
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = r.path
        ORDER BY r.protocol, r.method, r.path, r.handler, r.root_kind, r.method_kind,
                 r.path_kind
    """,
    # F8 §9.4 (W37). No masked column: every value is a symbol, an integer or a boolean.
    # The ROOT here is a handler, not an address — `roots` carries the address, and this
    # table joins to it on the handler rather than repeating a column the redactor would
    # then have to reach in two places.
    "reachability": _NAMED_QUERIES["reachability"],
    "roots": f"""
        SELECT r.handler, r.root_kind, r.protocol, r.method,
               coalesce(a.masked, r.path) AS path, r.method_kind, r.path_kind
        FROM roots r
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = r.path
        ORDER BY r.handler, r.root_kind, r.protocol, r.method, r.path, r.method_kind,
                 r.path_kind
    """,
    # Spec 2026-09-22 §3d/§7a's shadow review list, and its `value` column is masked by
    # the ADDRESS map rather than by the grammar one. That is the map's own rule applied
    # rather than a choice per table: a `would_resolve` row carries the string an engine
    # WOULD publish as `endpoints.path`, so it is the same value the address map already
    # masks one table along, and masking it by a different rule would spell one address
    # two ways in one bundle. `value_resolutions.value` is staged INTO that map beside
    # the four address columns (`_stage_redactions`), for the reason the map's own
    # comment gives about `roots.path`: a map built from the columns that existed when it
    # was written leaves any later address unmasked with nothing saying so.
    #
    # Empty in every ordinary bundle — the table is filled only by `--shadow` — and
    # exported anyway, because there is no exclusion class (the ratchet above), and
    # because a shadow bundle is exactly the artefact a reviewer would hand to someone
    # else to read.
    "value_resolutions": f"""
        SELECT v.catalog, v.caller, v.ordinal, v.slot, v.path, v.outcome,
               v.answer_kind, v.literal_kind, coalesce(m.masked, v.value) AS value, v.reason
        FROM value_resolutions v
        LEFT JOIN {_REDACTED_ADDRESSES} m ON m.address = v.value
        ORDER BY v.catalog, v.caller, v.ordinal, v.slot, v.path
    """,
    # No masked column, and stated rather than left to inference (the
    # `scheduled_work`/`error_handlers` precedent above): every column here is
    # a symbol, a descriptor, a dispatch form, an integer or a closed-set
    # value. There is nowhere in it for an address, a config value or a string
    # constant out of bytecode to be.
    "call_edges": _NAMED_QUERIES["call_edges"],
    # Spec 2026-11-06 §3b. Symbols, an integer, closed-set words, a path of symbols and
    # ordinals, and a detail naming them: no column holds a value the code was handed, so the
    # named query exports verbatim, the `call_edges` reasoning.
    "bound_receivers": _NAMED_QUERIES["bound_receivers"],
    # Spec 2026-10-25 §3e. Symbols, an integer and closed-set words (`evidence` is
    # `compiler` on every row, a dispatch send's included, spec 2026-11-04 §3c), plus
    # `path`: the wire path of the inbound row the hop lands on, so it masks by that
    # column's address map, as `roots.path` does for the same reason (D06 §3). A dispatch
    # send's `path` is a class or constant symbol, which no address matches. Ordered on the
    # table's own columns, the `endpoints` reasoning, so masking cannot reorder rows.
    "hops": f"""
        SELECT h.caller, h.ordinal, h.protocol, coalesce(a.masked, h.path) AS path,
               h.handler, h.evidence
        FROM hops h
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = h.path
        ORDER BY h.caller, h.ordinal, h.handler
    """,
    # Spec 2026-11-05 §3. Symbols, an integer, booleans and a closed-set word: a class, a
    # constant, an object's producing call and a handler are each named by its symbol, so
    # there is nowhere in it for an address, a config value or a string constant out of
    # bytecode to be, the `call_edges` reason above.
    "dispatch_registrations": _NAMED_QUERIES["dispatch_registrations"],
    # F3 §4.2. Both carry only symbols, a closed-set value and an integer — no address,
    # config value or bytecode string — so redaction has nothing to reach here, the same
    # reason `call_edges` above is exported whole. W34's ratchet requires them: a table
    # in the schema and absent from the export is a test failure.
    "type_hierarchy": ("SELECT * FROM type_hierarchy ORDER BY child, position, ancestor"),
    # F5 §6.2 (W29): exported WHOLE and unmasked here, which is the one place that reads
    # differently from every other value column in this map. `value` was already redacted
    # by the pass that wrote it — nothing in this system reads a metadata value, so there
    # is no analysis to break by masking early and no second chance to forget. A mask
    # applied here as well would be the redactor run twice over its own output.
    #
    # Its `path` is NOT that value, though: it is the endpoint's own identity column,
    # carried so the row joins its endpoint, and an outbound path may be a whole address
    # (`https://svc:s3cret@billing.internal/invoices`). Until 2026-10-23 it shipped verbatim
    # beside the masked `endpoints.path` (OI-169), which put the credential in the bundle
    # and broke the join a bundle reader makes on `path`. It masks by the address map, as
    # `roots.path` does for the same reason.
    "endpoint_metadata": f"""
        SELECT m.* REPLACE (coalesce(a.masked, m.path) AS path)
        FROM ({_NAMED_QUERIES["endpoint_metadata"]}) m
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = m.path
        ORDER BY m.protocol, m.direction, m.method, m.path, m.caller, m.kind, m.name, m.value,
                 m.resolution, m.evidence, m.requirement
    """,
    # Structured for a machine (ruling 1, 2026-10-22): the conditions rows go out as they
    # are, the document being the one verbose rendering of them — the bean's own rows and the
    # view every endpoint row reads them through (spec 2026-10-22-conditional-beans), the
    # symbol-to-bean rule both views use, and the per-environment candidates of every narrowed
    # call site a trace block states. Three of their columns reach a value redaction exists
    # for, and each is masked by the map its value belongs to. `endpoint_conditions.path` is
    # the endpoint row's own `path` — an outbound row's address, URL userinfo and all — so it
    # masks by the address map `endpoints.path` uses. `expression` quotes a condition's
    # annotation arguments verbatim (a `havingValue` is a string out of bytecode), so it takes
    # the `redact_json` pass `annotations.args` takes. `evidence` is free text quoting that
    # expression, the raw spelling of a placeholder in the configuration, or a configured
    # value, so it takes `redact_condition_evidence` — `redact_text`'s strip, over text that is
    # not a JSON document, with each configured value it quotes masked by its key
    # (`_REDACTED_EVIDENCE`). `symbol_beans` and `interface_beans` hold symbols only.
    "endpoint_conditions": f"""
        SELECT c.* REPLACE (coalesce(a.masked, c.path) AS path,
                            coalesce(j.masked, c.expression) AS expression,
                            coalesce(t.masked, c.evidence) AS evidence)
        FROM ({_NAMED_QUERIES["endpoint_conditions"]}) c
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = c.path
        LEFT JOIN {_REDACTED_JSON} j ON j.original = c.expression
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = c.evidence
        ORDER BY c.protocol, c.direction, c.method, c.path, c.handler, c.kind, c.expression,
                 c.environment, c.caller, c.via, c.bean_kind, c.bean
    """,
    # OI-368: where each registered row exists. `path` is the row's own, so it masks by the
    # address map; `expression` and `evidence` quote the code's test, masked as a condition's
    # are (`redact_json`, `redact_condition_evidence`). `row_id` names nothing outside the run.
    "endpoint_existence": f"""
        SELECT x.* EXCLUDE (row_id)
                   REPLACE (coalesce(a.masked, x.path) AS path,
                            coalesce(j.masked, x.expression) AS expression,
                            coalesce(t.masked, x.evidence) AS evidence)
        FROM endpoint_existence x
        LEFT JOIN {_REDACTED_ADDRESSES} a ON a.address = x.path
        LEFT JOIN {_REDACTED_JSON} j ON j.original = x.expression
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = x.evidence
        ORDER BY x.protocol, x.direction, x.method, x.path, x.handler, x.caller, x.route,
                 x.position, x.via, x.expression, x.environment
    """,
    "bean_conditions": f"""
        SELECT b.* REPLACE (coalesce(j.masked, b.expression) AS expression,
                            coalesce(t.masked, b.evidence) AS evidence)
        FROM ({_NAMED_QUERIES["bean_conditions"]}) b
        LEFT JOIN {_REDACTED_JSON} j ON j.original = b.expression
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = b.evidence
        ORDER BY b.bean, b.bean_kind, b.via, b.kind, b.expression, b.environment, b.holds,
                 b.resolution, b.evidence
    """,
    "bean_presence": f"""
        SELECT p.* REPLACE (coalesce(t.masked, p.evidence) AS evidence)
        FROM ({_NAMED_QUERIES["bean_presence"]}) p
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = p.evidence
        ORDER BY p.bean, p.environment
    """,
    "symbol_beans": _NAMED_QUERIES["symbol_beans"],
    "candidate_presence": f"""
        SELECT p.* REPLACE (coalesce(t.masked, p.evidence) AS evidence)
        FROM ({_NAMED_QUERIES["candidate_presence"]}) p
        LEFT JOIN {_REDACTED_EVIDENCE} t ON t.original = p.evidence
        ORDER BY p.caller, p.ordinal, p.callee NULLS LAST, p.bean, p.environment
    """,
    "interface_beans": _NAMED_QUERIES["interface_beans"],
    "method_resolution": ("SELECT * FROM method_resolution ORDER BY class, name, descriptor"),
    # `value` is an entry of the ARGUMENT grammar — the constant a field was written from —
    # so it takes the same `redact_json` pass `constants.value` and `call_sites.arguments`
    # take, by the same join. Exporting it clear while `raw_facts` ships the same literal
    # masked would put both spellings in one bundle, which is what review caught here:
    # `private String endpoint = "https://alice:s3cr3t@internal.example.com/orders"` reached
    # `field_writes.parquet` in the clear while `raw_facts.parquet` carried it masked.
    "field_writes": f"""
        SELECT w.document_id, w.field, w.from_parameter,
               coalesce(j.masked::JSON, w.value) AS value, w.written_by,
               coalesce(g.masked, w.guards) AS guards, w.replaceable
        FROM field_writes w
        LEFT JOIN {_REDACTED_JSON} j ON j.original = w.value::VARCHAR
        LEFT JOIN {_REDACTED_JSON} g ON g.original = w.guards
        ORDER BY w.document_id, w.field, w.from_parameter NULLS LAST, w.value::VARCHAR,
                 w.written_by, w.guards
    """,
    # Worth carrying rather than recomputable: without it a consumer sees the
    # tagged copies in `documents` and cannot tell which one the derived rows
    # were built from.
    "selected_documents": _NAMED_QUERIES["selected_documents"],
    # A constant IS a string read out of bytecode, which is the exact
    # population `_REDACTED_JSON`'s userinfo rule exists for — the same rule
    # `call_sites.arguments` takes. Exporting it clear while `raw_facts` ships
    # the same literal masked would put both spellings in one bundle.
    "constants": f"""
        SELECT c.document_id, c.symbol, coalesce(j.masked::JSON, c.value) AS value
        FROM constants c
        LEFT JOIN {_REDACTED_JSON} j ON j.original = c.value::VARCHAR
        ORDER BY c.symbol
    """,
    # `value` is an entry of the ARGUMENT grammar — the same JSON shape
    # `call_sites.arguments` carries, produced from the same string constants
    # in bytecode — so it takes the same `redact_json` pass, over userinfo in
    # every string leaf. Its rows are staged alongside the call-site and
    # annotation JSON in `_stage_redactions`, one map for one grammar.
    "return_flows": f"""
        SELECT rf.caller, rf.ordinal, rf.result, rf.callee, rf.return_ordinal,
               coalesce(j.masked::JSON, rf.value) AS value, rf.resolution, rf.evidence
        FROM return_flows rf
        LEFT JOIN {_REDACTED_JSON} j ON j.original = rf.value::VARCHAR
        ORDER BY rf.caller, rf.ordinal, rf.callee, rf.return_ordinal
    """,
    "method_returns": f"""
        SELECT mr.document_id, mr.method, mr.ordinal,
               coalesce(j.masked::JSON, mr.value) AS value,
               coalesce(g.masked, mr.guards) AS guards
        FROM method_returns mr
        LEFT JOIN {_REDACTED_JSON} j ON j.original = mr.value::VARCHAR
        LEFT JOIN {_REDACTED_JSON} g ON g.original = mr.guards
        ORDER BY mr.document_id, mr.method, mr.ordinal
    """,
    # The raw half of `resolved_config` — a configuration value as the file
    # declared it, before the resolver joined profiles and placeholders. It is
    # therefore exactly as disclosing as the resolved column beside it, and
    # exporting it in the clear beside a masked `resolved_config` would mask
    # nothing at all.
    "config_entries": f"""
        SELECT c.document_id, c.key_raw, c.key_path,
               coalesce(m.masked, c.value) AS value, c.doc_index, c.seq
        FROM config_entries c
        LEFT JOIN {_REDACTED_ENTRY_VALUES} m
               ON m.key_path = c.key_path AND m.value = c.value
        ORDER BY c.document_id, c.doc_index, c.seq
    """,
}


# Derived, never restated (see the note above `_EXPORT_QUERIES`): the exported
# list IS the set of queries, so the two cannot fall out of step. Sorted, so
# the manifest's `contents.tables` is deterministic too.
_EXPORTED_TABLES = tuple(sorted(_EXPORT_QUERIES))
