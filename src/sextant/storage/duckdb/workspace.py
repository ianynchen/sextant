import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeVar, cast

import duckdb

from sextant.application.boundary.source import STAMPS, NotABoundarySource
from sextant.application.resolve.condition_evidence import redact_condition_evidence
from sextant.application.resolve.resolved_schedules import redact_schedule_value
from sextant.domain.factfile import redact_config_entry_line
from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.derived_queries import _SQL_DIR
from sextant.storage.duckdb.fact_queries import _FACT_ONLY
from sextant.storage.duckdb.named_sql import _NAMED_QUERIES, _bound, _run_named, _sql_string

T = TypeVar("T")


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
# The first of two temp tables a DERIVATION stages (P-4): every annotation-driven
# catalog's candidate endpoint rows, written by `derive_endpoints.sql` once per
# resolve and read by `insert_endpoints.sql` once per catalog. Temp for the
# reason the redaction maps are: it is working state of one resolve, never
# part of the schema and never in a bundle — every row it holds that survives
# its catalog's turn is in `endpoints`, and every row that does not was
# refused by the earlier-catalog-wins rule.
_ENDPOINT_CANDIDATES = "endpoint_candidates"
# The second (spec 2026-09-19 §4d/§5a): the combinator's per-route requirements,
# written by `route_requirements_insert` per engine run and read once by the
# requirements pass after every row's protocol is final. Temp for the same
# reason — every row it holds that names a live route is in `endpoint_metadata`
# by the end of the resolve, and every row that does not named a route the
# engine refused.
_ROUTE_REQUIREMENTS = "route_requirements"
# The third (spec 2026-09-21 §3b): the channel edge, written by every engine that learns
# one end of a named channel and joined once per resolve by `resolve/channel_bindings.py`.
# Temp for the same reason — every edge that reaches a wire is in `endpoints` by the end
# of the resolve, and every one that does not is a `channel_destination` question.
_CHANNEL_BINDINGS = "channel_bindings"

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


_NAMED_DERIVATIONS = {
    # P-4: `endpoints` derives EVERY annotation-driven catalog's candidate rows
    # in one execution, into the temp table `endpoint_candidates`, which
    # `endpoints_insert` then reads one catalog at a time — the statement's
    # cost is its size at bind time, so it runs once per resolve where it ran
    # once per catalog.
    "endpoints": "derive_endpoints.sql",
    "endpoints_insert": "insert_endpoints.sql",
    "endpoint_candidates_address": "address_endpoint_candidates.sql",
    "call_endpoints": "derive_call_endpoints.sql",
    "endpoints_reset": "reset_endpoints.sql",
    "endpoint_contracts": "derive_endpoint_contracts.sql",
    "prefix_endpoint_paths": "prefix_endpoint_paths.sql",
    # Run BEFORE prefix_endpoint_paths with the same rows: the questions are matched by
    # the identity that statement is about to change (the file says why).
    "prefix_question_paths": "prefix_question_paths.sql",
    # Follow-the-object, Ruling 7: the entries bound to a row's `row_id` brought back into
    # line with the row, after each pass that moves or removes rows (the file says which).
    "endpoint_rows_follow": "follow_endpoint_rows.sql",
    "shapes": "derive_shapes.sql",
    "shape_fields": "derive_shape_fields.sql",
    "shapes_reset": "reset_shapes.sql",
    "resolved_config_reset": "reset_resolved_config.sql",
    "resolved_config_insert": "insert_resolved_config.sql",
    "config_existence_insert": "insert_config_existence.sql",
    "stamp_media": "stamp_media.sql",
    "stamp_declared_response": "stamp_declared_response.sql",
    "stamp_declared_request": "stamp_declared_request.sql",
    "stamp_format": "stamp_format.sql",
    "bind_request_shape": "bind_request_shape.sql",
    "reclassify_protocol": "reclassify_protocol.sql",
    "reclassify_open_questions": "reclassify_open_questions.sql",
    "open_questions_reset": "reset_open_questions.sql",
    "open_questions_insert": "insert_open_questions.sql",
    # 2O design §4's two non-wire families. Each is a reset/insert PAIR for the
    # reason `open_questions` is: the reset runs once per resolve from the
    # pipeline, the insert once per catalog from the engine.
    "scheduled_work_reset": "reset_scheduled_work.sql",
    "scheduled_work_insert": "insert_scheduled_work.sql",
    "error_handlers_reset": "reset_error_handlers.sql",
    "error_handlers_insert": "insert_error_handlers.sql",
    # 2Q `G3`. A reset/insert pair like the two above, but reset and insert
    # BOTH run from the one pass that writes here — there is exactly one
    # writer, and the pipeline-owned reset those two need exists only because
    # more than one catalog writes to them.
    "return_flows_reset": "reset_return_flows.sql",
    "return_flows_insert": "insert_return_flows.sql",
    # Spec 2026-10-23-configured-schedules §3b. A reset/insert pair owned by its one
    # writing pass, exactly as `return_flows` above is and for the same reason: nothing
    # but `resolve/resolved_schedules.py` writes here.
    "resolved_schedules_reset": "reset_resolved_schedules.sql",
    "resolved_schedules_insert": "insert_resolved_schedules.sql",
    # Spec 2026-10-25 §3d, 2026-11-04 §3d item 7. Two writers, `resolve/rpc_hops.py` and
    # `resolve/dispatch_hops.py`, each running only the insert; the pipeline runs the reset
    # once, before both.
    "hops_reset": "reset_hops.sql",
    "hops_insert": "insert_hops.sql",
    # OI-325: how the workspace was built, read by the next run's analyze and by nothing
    # else. Each is a reset/insert pair the analyze stage runs around the step it vouches for.
    "scan_reuse_reset": "reset_scan_reuse.sql",
    "scan_reuse_insert": "insert_scan_reuse.sql",
    "resolve_stamp_reset": "reset_resolve_stamp.sql",
    "resolve_stamp_insert": "insert_resolve_stamp.sql",
    # Spec 2026-11-05 §3. A reset/insert pair owned by its one writing pass, as above:
    # nothing but `resolve/dispatch_registrations.py` writes here.
    "dispatch_registrations_reset": "reset_dispatch_registrations.sql",
    "dispatch_registrations_insert": "insert_dispatch_registrations.sql",
    # 2Q `I1`. A reset/insert pair owned by its one writing pass, exactly as
    # `return_flows` above is and for the same reason.
    "roots_reset": "reset_roots.sql",
    "roots_insert": "insert_roots.sql",
    # F8 §9.4 (W37): the trace walk's own reachability, kept. Reset BESIDE the insert —
    # this was the one insert in this map without one, and a second `analyze` over a
    # workspace doubled every row.
    "reachability_reset": "reset_reachability.sql",
    "reachability": "insert_reachability.sql",
    # 2Q `G4`. A reset/insert pair owned by its one writing pass, as above.
    # F4 §5.2 (W24). Runs from inside `derive_endpoints`, immediately before the merge
    # — see the statement's own header for why that ordering is load-bearing.
    "borrowed_endpoints_drop": "drop_borrowed_endpoints.sql",
    "borrowed_error_handlers_drop": "drop_borrowed_error_handlers.sql",
    # Spec 2026-10-25 §3c. Runs from `resolve/self_calls.py`, right after `derive_endpoints`,
    # and from `resolve/dispatch_hops.record_key_handlers` (spec 2026-11-04 §3d item 6).
    "self_call_endpoints_drop": "drop_self_call_endpoints.sql",
    "bound_receivers_reset": "reset_bound_receivers.sql",
    "bound_receivers_insert": "insert_bound_receivers.sql",
    "call_edges_reset": "reset_call_edges.sql",
    "call_edges_insert": "insert_call_edges.sql",
    "type_hierarchy_reset": "reset_type_hierarchy.sql",
    "type_hierarchy_insert": "insert_type_hierarchy.sql",
    "method_resolution_reset": "reset_method_resolution.sql",
    "method_resolution_insert": "insert_method_resolution.sql",
    "endpoint_metadata_reset": "reset_endpoint_metadata.sql",
    "endpoint_metadata_insert": "insert_endpoint_metadata.sql",
    "endpoint_existence_reset": "reset_endpoint_existence.sql",
    "endpoint_existence_insert": "insert_endpoint_existence.sql",
    "bean_conditions_reset": "reset_bean_conditions.sql",
    "bean_conditions_insert": "insert_bean_conditions.sql",
    "interface_beans_insert": "insert_interface_beans.sql",
    # D01's system scope, written by `application/stitch`. A reset/insert pair each,
    # both run once per `system analyze` — unlike the resolve tables above, where the
    # reset is the pipeline's and the insert is per catalog.
    "participants_reset": "reset_participants.sql",
    "participants_insert": "insert_participants.sql",
    "links_reset": "reset_links.sql",
    "links_insert": "insert_links.sql",
    # Spec 2026-09-19 §4d/§5a. A reset/insert pair like `endpoint_metadata`'s and
    # for the same reason: the reset runs once per resolve from `derive_endpoints`
    # (beside `endpoints_reset`, ahead of every engine), the insert once per engine run.
    "route_requirements_reset": "reset_route_requirements.sql",
    "route_requirements_insert": "insert_route_requirements.sql",
    # Spec 2026-09-21 §3b. The same pair, for the same reason: the reset runs once per
    # resolve from `derive_endpoints` beside `route_requirements_reset`, the insert once
    # per engine run that learned an end of a channel.
    "channel_bindings_reset": "reset_channel_bindings.sql",
    "channel_bindings_insert": "insert_channel_bindings.sql",
    # Spec 2026-09-22 §3d/§7a. A reset/insert pair owned by its one writing pass
    # (`resolve/shadow.py`), the `roots`/`reachability` discipline — but with the RESET
    # run on every resolve and the insert only in shadow mode, so an ordinary analysis
    # empties a table it never fills rather than leaving a previous shadow run's review
    # list behind. The file itself says why that is not merely tidy.
    "value_resolutions_reset": "reset_value_resolutions.sql",
    "value_resolutions_insert": "insert_value_resolutions.sql",
}

# The fact "tables" `schema.sql` defines as VIEWS over `raw_facts`, in dependency
# order: `documents` first, `selected_documents` reads it, and every view after
# those filters on `selected_documents`. Measured on `mall-admin` (648 documents,
# 75,614 facts), a view is re-evaluated on EVERY query — the JSON extraction and
# the selection subquery both — and `derive_endpoint_shapes` ran `annotations_of`
# 629 times at 32ms each to fetch 369 rows. Each of these is materialized into a
# `fact_<view>` table once per load (`_materialize_facts`), and the view is
# re-pointed at that table, so the named queries and the derivations stay exactly
# as written. `call_edges_by_callee` and `roots_by_address` are not here: they
# are orderings of derived tables, and read no JSON.
_FACT_VIEWS = (
    "documents",
    "selected_documents",
    "symbols",
    "annotations",
    "config_entries",
    "call_sites",
    "method_returns",
    "constants",
    "field_writes",
)
# No index on any of them, which was measured rather than assumed: with
# `annotations(target)`, `symbols(symbol)`, `symbols(enclosing)`,
# `call_sites(caller)` and `method_returns(method)` all built, no pass moved on
# either corpus (`derive_endpoint_shapes` 5.4s either way on `mall-admin`, the one
# pass with a point lookup — `annotations_of` — and it reads 369 rows across 629
# calls at 0.1s total once the table exists), and building them added 0.1s to
# every load. That holds as long as no named query or derivation looks a fact up
# by equality against a table too large to scan in the time a lookup takes.


def _fact_table(view: str) -> str:
    return f"fact_{view}"


# Rows per execute for the derivations below. One JSON value for a whole list is a single
# string allocation that grows with the list: memray on a cold py-polar analyze put
# `call_edges_insert` (83k rows), `bound_receivers_insert` (163k) and `reachability` (42k)
# among the allocations over 70MB, the largest 536MB, on a run whose peak was 2.7GB.
# These three are plain row-by-row inserts (`UNNEST($rows)` into a table, no guard that
# looks across rows), so the same statement run once per slice writes the same rows.
_CHUNK_ROWS = 10_000
_CHUNKED_DERIVATIONS = frozenset({"call_edges_insert", "bound_receivers_insert", "reachability"})


# The tables the boundary queries read (spec 2026-10-22 §2): the ten a bundle ships as
# `graph/<name>.parquet` and a workspace holds as tables or views of the same name. The set
# the `boundary_*` queries above name and nothing else, so a read-only open creates only
# what the diff can ask for.
READ_ONLY_TABLES = (
    "documents",
    "endpoint_conditions",
    "endpoint_metadata",
    "endpoints",
    "error_handlers",
    "resolved_config",
    "scheduled_work",
    "shape_fields",
    "shapes",
    "symbols",
)


_WORKSPACE_FILE = "workspace.duckdb"
_LOOKED_FOR = (
    "a workspace (a directory holding workspace.duckdb and metadata.json, usually "
    "<module>/.sextant) or a bundle (a directory holding manifest.json and graph/)"
)


def _json_document(directory: Path, name: str) -> dict[str, object]:
    file = directory / name
    if not file.is_file():
        raise NotABoundarySource(directory, f"{name} is missing")
    return cast(dict[str, object], json.loads(file.read_text(encoding="utf-8")))


def _block(document: dict[str, object], *path: str) -> dict[str, object]:
    for step in path:
        document = cast(dict[str, object], document.get(step) or {})
    return document


def _required(where: Path, document: dict[str, object], *path: str) -> str:
    value = _block(document, *path[:-1]).get(path[-1])
    if value is None:
        raise NotABoundarySource(where, f"its {path[0]} document names no {'.'.join(path)}")
    return str(value)


def _names(document: dict[str, object], key: str) -> list[str]:
    return [str(name) for name in cast(list[object], document.get(key, []))]


class ReadOnlyGraph:
    """A workspace or an exported bundle opened to be read and never changed, behind the
    `GraphReader` port. The named queries run on either unchanged because both are presented
    as views called what the queries call them."""

    def __init__(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        module: dict[str, object],
        commit: str,
        producer: dict[str, object],
        environments: list[str],
        is_bundle: bool,
        module_root: Path | None,
    ) -> None:
        self._connection = connection
        self._module = module
        self._commit = commit
        self._producer = producer
        self._environments = environments
        self._is_bundle = is_bundle
        self._module_root = module_root

    @property
    def module(self) -> dict[str, object]:
        return self._module

    @property
    def commit(self) -> str:
        return self._commit

    @property
    def producer(self) -> dict[str, object]:
        return self._producer

    @property
    def environments(self) -> list[str]:
        return self._environments

    @property
    def is_bundle(self) -> bool:
        return self._is_bundle

    @property
    def module_root(self) -> Path | None:
        return self._module_root

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        return _run_named(self._connection, name, params)

    def close(self) -> None:
        self._connection.close()


def _views(connection: duckdb.DuckDBPyConnection, definition: Callable[[str], str]) -> None:
    for table in READ_ONLY_TABLES:
        connection.execute(f"CREATE VIEW {table} AS {definition(table)}")


def open_read_only(path: Path) -> ReadOnlyGraph:
    """`path` is `<module>/.sextant`, `<module>` (whose `.sextant` is used) or a bundle
    directory. Nothing is created, migrated or written: a workspace is attached READ_ONLY
    (which `DuckDbWorkspace.__init__` is not — it runs the schema on every open) and a
    bundle's Parquet is only read. Raises `NotABoundarySource` for anything else."""
    if (path / "manifest.json").is_file():
        return _open_bundle(path)
    for workspace in (path, path / ".sextant"):
        if (workspace / _WORKSPACE_FILE).is_file():
            return _open_workspace(workspace)
    raise NotABoundarySource(path, f"neither is there {_LOOKED_FOR}")


def _open_workspace(workspace: Path) -> ReadOnlyGraph:
    metadata = _json_document(workspace, "metadata.json")
    provenance = _block(metadata, "provenance")
    found: dict[str, object] = {
        "sextant_version": provenance.get("sextant_version"),
        "fact_schema_version": provenance.get("fact_schema_version"),
        "graph_schema_version": metadata.get("schema_version"),
        "boundary_vocabulary_version": metadata.get("boundary_vocabulary_version"),
        "catalog_hash": metadata.get("catalog_hash"),
    }
    _required(workspace, metadata, "module", "id")
    commit = _required(workspace, metadata, "provenance", "commit")
    connection = duckdb.connect()
    try:
        # READ_ONLY is the guarantee: the engine refuses any write.
        connection.execute(
            f"ATTACH {_sql_string(str(workspace / _WORKSPACE_FILE))} AS w (READ_ONLY)"
        )
        _views(connection, lambda table: f"SELECT * FROM w.{table}")
    except duckdb.Error as error:
        connection.close()
        raise NotABoundarySource(workspace, f"it could not be opened read-only: {error}") from error
    return ReadOnlyGraph(
        connection,
        module=_block(metadata, "module"),
        commit=commit,
        producer={name: value for name, value in found.items() if value is not None},
        environments=_names(metadata, "environments"),
        is_bundle=False,
        module_root=workspace.parent,
    )


def _open_bundle(bundle: Path) -> ReadOnlyGraph:
    manifest = _json_document(bundle, "manifest.json")
    _required(bundle, manifest, "module", "id")
    commit = _required(bundle, manifest, "source", "commit")
    missing = [t for t in READ_ONLY_TABLES if not (bundle / "graph" / f"{t}.parquet").is_file()]
    if missing:
        raise NotABoundarySource(
            bundle, f"its graph/ lacks {', '.join(missing)} (exported by an older Sextant)"
        )
    producer = _block(manifest, "producer")
    connection = duckdb.connect()
    try:
        _views(
            connection,
            lambda table: (
                f"SELECT * FROM read_parquet({_sql_string(str(bundle / 'graph' / f'{table}.parquet'))})"
            ),
        )
    except duckdb.Error as error:
        connection.close()
        raise NotABoundarySource(bundle, f"it could not be opened read-only: {error}") from error
    return ReadOnlyGraph(
        connection,
        module=_block(manifest, "module"),
        commit=commit,
        producer={name: producer[name] for name in STAMPS if producer.get(name) is not None},
        environments=_names(manifest, "environments"),
        is_bundle=True,
        module_root=None,
    )


# Re-exported so the layers above can name DuckDB's out-of-memory failure without importing duckdb.
DuckDbOutOfMemory = duckdb.OutOfMemoryException


class StaleParticipantError(RuntimeError):
    """`federate` was handed a participant workspace lacking a table the system views read:
    derived by an older Sextant, before that table existed. Named, with the command to run,
    rather than a bare `Catalog Error` on the first system query."""


# The system views, each a `UNION ALL` over one table of every participant (D01 "System
# scope"): (view, participant table, columns).
_FEDERATED_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("system_endpoints", "endpoints", "*"),
    ("system_config", "resolved_config", "*"),
    # Spec 2026-10-21-conditional-controllers (ruling 2): a condition is data on the
    # inbound endpoint and the link states it, read from the participant's own
    # `endpoint_conditions` — a VIEW since spec 2026-10-22-conditional-beans, which binds
    # inside the participant's own catalog when attached.
    ("system_endpoint_conditions", "endpoint_conditions", "*"),
    # Where each conditional bean exists, per environment: the verdict a link states for
    # either end, read beside the rows above (spec 2026-10-22-conditional-beans §3).
    ("system_bean_presence", "bean_presence", "*"),
    # Each participant's `endpoint_metadata`, for the routes served on one host only (a `host`
    # entry, OI-368): the linker never takes one for a route of the main host.
    ("system_endpoint_metadata", "endpoint_metadata", "*"),
)

# Names `schema.sql` once declared as a TABLE and now declares as a VIEW (spec
# 2026-10-22-conditional-beans: `endpoint_conditions`). `CREATE OR REPLACE VIEW` refuses to
# replace a table, so a workspace file an earlier build wrote is dropped of the table first
# — `_add_columns_the_schema_has_gained`'s reasoning: it is derived, and the next resolve
# rebuilds what it held.
_TABLES_NOW_VIEWS = ("endpoint_conditions",)


class DuckDbWorkspace:
    """The Workspace port over DuckDB. Owns SQL and D01; knows nothing about
    frameworks, languages or protocols (ARCHITECTURE §10)."""

    def __init__(self, path: Path, memory_limit_mb: int | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # None keeps DuckDB's own default, so an unset limit changes nothing.
        if memory_limit_mb is None:
            self._connection = duckdb.connect(str(path))
        else:
            self._connection = duckdb.connect(
                str(path), config={"memory_limit": f"{memory_limit_mb}MiB"}
            )
        schema = (_SQL_DIR / "schema.sql").read_text(encoding="utf-8")
        self._drop_tables_the_schema_made_views()
        # BEFORE the schema runs, not after: the schema's views select the tables'
        # columns, and `CREATE OR REPLACE VIEW` binds at creation — a view naming a
        # column an older workspace's table lacks (`endpoint_conditions` reading
        # `endpoints.served_by`) refused to be created at all.
        self._add_columns_the_schema_has_gained(schema)
        self._connection.execute(schema)
        # Read HERE, while every fact view is still the form `schema.sql` just gave
        # it: once `_materialize_facts` has re-pointed a view at its table, the
        # catalog holds `SELECT * FROM fact_<view>` and the defining SELECT is gone
        # from it until the next open. `schema.sql` stays the single source — this
        # is DuckDB's own parse of it, never a copy kept beside it.
        self._fact_view_definitions = self._fact_view_definitions_from_catalog()
        self._reuse_or_drop_materialized_facts()
        # `_FACT_ONLY` rows already read since the last `load_facts`, keyed by the query
        # name and its bound values in order — the order `?` placeholders bind in.
        self._fact_reads: dict[tuple[object, ...], list[dict[str, object]]] = {}
        # What `once` built since the last `load_facts`, keyed by the builder (the
        # port states the contract). The builder running right now, if any, so that
        # `query` can refuse it a derived table — an answer folded from one would
        # survive the derivation that changed it, silently, until the next load.
        self._folds: dict[Callable[[DuckDbWorkspace], object], object] = {}
        self._folding: Callable[[DuckDbWorkspace], object] | None = None
        # Every derivation that fell back to per-value binding (`derive`), in order —
        # the slow route, counted so a whole pipeline can assert it took none
        # (`tests/application/test_pipeline.py`).
        self._per_value_retries: list[str] = []
        # The rows `_stage_fact_redactions` last computed, with the hash of the rule
        # set that computed them: `export_tables` and `export_facts` both stage the
        # same map over the same `raw_facts`, and computing it twice per export was
        # the single largest cost of exporting `mall-admin` (4.0s of 5.4s under the
        # profiler). Kept as rows rather than as the temp table because each export
        # method still drops its table when it finishes — the values are re-inserted,
        # never re-derived. Cleared with `_fact_reads`, for the same reason: this is
        # a reading of `raw_facts`, and `load_facts` is its one writer.
        self._staged_payloads: tuple[str, list[tuple[str, ...]]] | None = None

    def _drop_tables_the_schema_made_views(self) -> None:
        """Drops an existing TABLE `schema.sql` now declares as a view (`_TABLES_NOW_VIEWS`),
        so the schema's `CREATE OR REPLACE VIEW` can run on a workspace file an earlier build
        wrote — `module analyze` reopens that file rather than starting a new one, and is the
        command every stale-workspace refusal tells the reader to run."""
        placeholders = ", ".join("?" for _ in _TABLES_NOW_VIEWS)
        held = self._connection.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = current_database() "
            f"AND schema_name = 'main' AND table_name IN ({placeholders})",
            list(_TABLES_NOW_VIEWS),
        ).fetchall()
        for (table,) in held:
            self._connection.execute(f"DROP TABLE {table}")

    def _add_columns_the_schema_has_gained(self, schema: str) -> None:
        """Adds any column `schema.sql` declares that an EXISTING workspace file does
        not have.

        `schema.sql` is all `CREATE TABLE IF NOT EXISTS`, which does exactly nothing to
        a table that already exists — so every column added to it since a workspace file
        was written is missing from that file, and the first statement to select it dies
        with `Binder Error: Table "shapes" does not have a column with name
        "origin_tier"`. That is not a hypothetical: re-running `analyze` over the
        fixture's own `.sextant` directory did it, and the message names a column rather
        than the thing a reader can act on.

        **Adding is the whole migration, and it is enough because these tables are
        derived.** Everything but `raw_facts` is rebuilt from the facts on each
        `analyze`, and `raw_facts` itself is emptied and reloaded — so a column that
        arrives empty here is filled by the run that added it. Nothing is dropped or
        retyped: a column the schema no longer declares is left alone rather than
        deleted, because deleting data to satisfy a shape is the destructive direction
        and no shipped change has needed it.

        The expected shape comes from DuckDB's own parse of the same text, in a throwaway
        in-memory database, rather than from a regex over the DDL or a list maintained
        beside it — the two ways this could disagree with `schema.sql` while looking
        right.
        """
        reference = duckdb.connect(":memory:")
        try:
            reference.execute(schema)
            expected = reference.execute(
                "SELECT c.table_name, c.column_name, c.data_type "
                "FROM information_schema.columns c JOIN information_schema.tables t "
                "ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                "WHERE c.table_schema = 'main' AND t.table_type = 'BASE TABLE' "
                "ORDER BY c.table_name, c.ordinal_position"
            ).fetchall()
        finally:
            reference.close()
        # Only the tables this file already holds: it runs before the schema does, and
        # a table the file lacks is created whole by the schema's own statement.
        tables = {
            str(table)
            for (table,) in self._connection.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' AND table_type = 'BASE TABLE'"
            ).fetchall()
        }
        held = {
            (str(table), str(column))
            for table, column in self._connection.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'main'"
            ).fetchall()
        }
        for table, column, data_type in expected:
            if str(table) not in tables or (str(table), str(column)) in held:
                continue
            self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {data_type}")

    def load_facts(self, fact_root: Path) -> int:
        """One bulk statement over the whole tree. Per-row insertion is a
        defect under NFR-11 — the difference is orders of magnitude."""
        pattern = str(fact_root / "**" / "*.jsonl")
        # Before the table is touched, not after the load succeeds: a load that fails
        # half-way must not leave the previous facts' rows answering for it.
        self._fact_reads.clear()
        self._folds.clear()
        self._per_value_retries.clear()
        self._staged_payloads = None
        self._connection.execute("DELETE FROM raw_facts")
        self._connection.execute(
            """
            INSERT INTO raw_facts
            SELECT json ->> 'kind', json ->> 'document_id', json
            FROM read_ndjson_objects(?)
            """,
            [pattern],
        )
        row = self._connection.execute("SELECT count(*) FROM raw_facts").fetchone()
        assert row is not None
        self._materialize_facts()
        return int(row[0])

    def _fact_view_definitions_from_catalog(self) -> dict[str, str]:
        """Each fact view's defining SELECT, as DuckDB stores it: `CREATE VIEW <name>
        AS <select>;`, normalized and stripped of comments, so the text after the
        first ` AS ` is the SELECT itself."""
        rows = self._connection.execute(
            "SELECT view_name, sql FROM duckdb_views() WHERE view_name IN "
            f"({', '.join('?' for _ in _FACT_VIEWS)})",
            list(_FACT_VIEWS),
        ).fetchall()
        return {str(name): str(sql).split(" AS ", 1)[1] for name, sql in rows}

    def _materialize_facts(self) -> None:
        """Each fact view becomes a `fact_<view>` table holding the view's rows, and
        the view is re-pointed at it, so no query re-extracts JSON from `raw_facts`.

        Called at the end of `load_facts` and nowhere else, which is what makes the
        tables stale-proof: `raw_facts` has exactly one writer, and this runs after
        it. In `_FACT_VIEWS` order, so a definition that reads `selected_documents`
        reads the table just built for it rather than the JSON form. Measured on
        `mall-admin`: 0.4s to build; `derive_endpoint_shapes` went from 39.8s to 5.4s
        and `derive_endpoints` from 44.1s to 27.7s. On `fixtures/orders-service` it
        costs 20ms and the same two passes go from 5.1s to 2.8s.
        """
        for view in _FACT_VIEWS:
            table = _fact_table(view)
            self._connection.execute(
                f"CREATE OR REPLACE TABLE {table} AS {self._fact_view_definitions[view]}"
            )
            self._connection.execute(f"CREATE OR REPLACE VIEW {view} AS SELECT * FROM {table}")

    def _reuse_or_drop_materialized_facts(self) -> None:
        """A REOPENED workspace keeps its `fact_*` tables only while they still match
        the schema; otherwise they are dropped and the next `load_facts` rebuilds them.

        `__init__` has just run `schema.sql`, which re-issues every fact view in its
        JSON form — so without this, every command that opens an analyzed workspace
        (render, export, every test that reopens the file) would run the slow views
        while the tables sat unused. The rule: the views are re-pointed at the tables
        only if EVERY table exists and its column list — names and types, in order —
        equals the view's as the schema defines it now. A schema that gained a column
        since the tables were written must not be masked by a stale table, and a
        table that lost one must not answer for a view that still declares it.
        """
        held = {
            str(name)
            for (name,) in self._connection.execute(
                "SELECT table_name FROM duckdb_tables() WHERE table_name IN "
                f"({', '.join('?' for _ in _FACT_VIEWS)})",
                [_fact_table(view) for view in _FACT_VIEWS],
            ).fetchall()
        }
        if all(_fact_table(view) in held for view in _FACT_VIEWS) and all(
            self._columns_of(view) == self._columns_of(_fact_table(view)) for view in _FACT_VIEWS
        ):
            for view in _FACT_VIEWS:
                self._connection.execute(
                    f"CREATE OR REPLACE VIEW {view} AS SELECT * FROM {_fact_table(view)}"
                )
            return
        for table in held:
            self._connection.execute(f"DROP TABLE {table}")

    def _columns_of(self, name: str) -> list[tuple[str, str]]:
        return [
            (str(column), str(data_type))
            for column, data_type in self._connection.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                [name],
            ).fetchall()
        ]

    def derive(self, name: str, **params: object) -> None:
        rows = params.get("rows")
        if name in _CHUNKED_DERIVATIONS and isinstance(rows, list) and len(rows) > _CHUNK_ROWS:
            # One transaction, so a failed slice leaves the table as it was.
            self._connection.execute("BEGIN")
            try:
                for start in range(0, len(rows), _CHUNK_ROWS):
                    self._derive_once(name, False, rows=rows[start : start + _CHUNK_ROWS])
            except duckdb.ConversionException:
                # The per-value route (`_derive_once`) cannot run inside the aborted
                # transaction, so the slices are undone and the whole list is redone
                # unchunked, the way it was always written.
                self._connection.execute("ROLLBACK")
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            else:
                self._connection.execute("COMMIT")
                return
        self._derive_once(name, True, **params)

    def _derive_once(self, name: str, retry: bool, **params: object) -> None:
        sql = (_SQL_DIR / _NAMED_DERIVATIONS[name]).read_text(encoding="utf-8")
        try:
            self._connection.execute(sql, _bound(params) or None)
        except duckdb.ConversionException:
            if not retry:
                raise
            # Where the JSON route refuses and the Python route did not (`_bound`):
            # a struct key the statement declares and a bound row does not carry
            # (NULL by the Python route), a key the row carries and the struct does
            # not declare (`has unknown key`, dropped by the Python route), and a key
            # whose case differs from the declaration's (matched case-blind by the
            # Python route). The first is a contract the hand-built rows in
            # `tests/storage/test_workspace.py` and
            # `tests/application/test_effective_annotations.py` pin — a row states
            # what differs, the statement's own type supplies the rest — so all three
            # are kept by handing the statement the values the way it always took
            # them. A value DuckDB genuinely cannot convert fails this second run
            # too, with the statement's own error; nothing is masked, and any other
            # error (a binder error, say) propagates from the first run untouched.
            # Every production row builder fills exactly the declared keys, which is
            # what keeps this the slow route nobody takes — and because one
            # undeclared key would put a whole list back on the 8.9s path, each
            # retry is recorded by name and the pipeline test asserts there were
            # none.
            self._per_value_retries.append(name)
            self._connection.execute(sql, params or None)

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        if name not in _FACT_ONLY:
            if self._folding is not None:
                raise ValueError(
                    f"{self._folding!r} reads `{name}`, which is not a query over facts "
                    f"alone: a value `once` keeps until the next load may read only the "
                    f"fact tables, or a derivation run after it would leave it stale"
                )
            return self._read(name, params)
        key = (name, *params.values())
        rows = self._fact_reads.get(key)
        if rows is None:
            rows = self._fact_reads[key] = self._read(name, params)
        return rows

    def once(self, build: Callable[["DuckDbWorkspace"], T]) -> T:
        if build in self._folds:
            return cast(T, self._folds[build])
        # Saved and restored rather than set and cleared, so a builder that reads
        # another fold leaves the outer builder under the guard when the inner returns.
        outer, self._folding = self._folding, build
        try:
            value = self._folds[build] = build(self)
        finally:
            self._folding = outer
        return value

    def _read(self, name: str, params: dict[str, object]) -> list[dict[str, object]]:
        return _run_named(self._connection, name, params)

    def export_tables(self, destination: Path, redactor: Redactor) -> list[str]:
        graph = destination / "graph"
        graph.mkdir(parents=True, exist_ok=True)
        self._stage_redactions(redactor)
        # `raw_facts` exports here as well as through `export_facts`, and both
        # join the same payload map — so it is staged for both rather than
        # owned by either.
        self._stage_fact_redactions(redactor)
        try:
            for name in _EXPORTED_TABLES:
                sql = _EXPORT_QUERIES[name]
                self._connection.execute(
                    f"COPY ({sql}) TO ? (FORMAT parquet, COMPRESSION zstd)",
                    [str(graph / f"{name}.parquet")],
                )
        finally:
            self._drop_staged(
                _REDACTED_CONFIG_VALUES,
                _REDACTED_ADDRESSES,
                _REDACTED_JSON,
                _REDACTED_ENTRY_VALUES,
                _REDACTED_PAYLOADS,
                _REDACTED_EVIDENCE,
                _REDACTED_SCHEDULE_VALUES,
            )
        return list(_EXPORTED_TABLES)

    def schema_objects(self) -> list[str]:
        """Every table and view `schema.sql` created, from DuckDB's own
        catalog rather than from a list beside it — a list would be the very
        thing the export ratchet exists to stop being hand-maintained.

        Read by `tests/storage/test_workspace.py`, whose assertion runs the
        direction that catches the defect: an object HERE with no export query
        fails the build. Eleven names were hand-listed for four phases and the
        seven they omitted left every bundle quietly incomplete.

        Staged redaction tables are excluded by name — they are temp tables
        this class creates and drops inside one export, never part of the
        schema. So are the endpoint-candidates table the endpoints derivation
        stages, the route-requirements stash the combinator writes and the channel
        edge the engines write, for the same reason (`_ENDPOINT_CANDIDATES`,
        `_ROUTE_REQUIREMENTS`, `_CHANNEL_BINDINGS`).
        """
        rows = self._connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name NOT IN "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ORDER BY table_name",
            [
                _REDACTED_CONFIG_VALUES,
                _REDACTED_ADDRESSES,
                _REDACTED_CANDIDATES,
                _REDACTED_JSON,
                _REDACTED_ENTRY_VALUES,
                _REDACTED_PAYLOADS,
                _REDACTED_EVIDENCE,
                _REDACTED_SCHEDULE_VALUES,
                _ENDPOINT_CANDIDATES,
                _ROUTE_REQUIREMENTS,
                _CHANNEL_BINDINGS,
                # D01's two SYSTEM-scope tables. They are in `schema.sql` because one
                # class opens both kinds of workspace, and they are not in a module
                # bundle because a bundle is a MODULE artifact (D06 describes no bundle
                # for the system workspace). A module bundle carrying an empty `links`
                # would state that this module has no links, which is not a fact about
                # the module — linking is a tier above it. This is the only exclusion
                # here that is about SCOPE rather than about a table `schema.sql` did
                # not create, which is why it is spelled out rather than listed.
                "participants",
                "links",
                # How the workspace was built (OI-325), never what the module is: a bundle
                # carrying them would ship one machine's file records and a stamp nothing
                # off it can use.
                "scan_reuse",
                "resolve_stamp",
            ],
        ).fetchall()
        # The `fact_*` tables are excluded for the same reason the staged tables are:
        # not objects `schema.sql` created. Each holds the rows of one fact view, and
        # that view exports under its own name, so nothing is dropped — a second
        # export of the same rows would be the copy that could fall out of step.
        materialized = {_fact_table(view) for view in _FACT_VIEWS}
        return [str(name) for (name,) in rows if str(name) not in materialized]

    def _drop_staged(self, *names: str) -> None:
        """Dropped rather than left behind: these hold the very values the
        export exists to keep out of a bundle, and a workspace reused by a
        later command has no business carrying them."""
        for staged in names:
            self._connection.execute(f"DROP TABLE IF EXISTS {staged}")

    def _stage_map(self, name: str, columns: str, rows: list[tuple[str, ...]]) -> None:
        """One substitution table, holding only the rows that actually CHANGE.
        An ordinary module stages nothing at all, which is what makes the join
        free where there is nothing to mask and keeps every unmatched value
        byte-identical to what the table holds."""
        self._connection.execute(f"CREATE OR REPLACE TEMP TABLE {name}({columns})")
        if rows:
            placeholders = ", ".join("?" for _ in rows[0])
            self._connection.executemany(f"INSERT INTO {name} VALUES ({placeholders})", rows)

    def _stage_redactions(self, redactor: Redactor) -> None:
        """The masked strings the export projections join against — computed
        in Python, through the one redactor, over the DISTINCT values the
        masked columns hold (a value repeated across environments, or a JSON
        argument list repeated across call sites, is redacted once, not once
        per row)."""
        config_rows = self._connection.execute(
            "SELECT DISTINCT key, value FROM resolved_config WHERE value IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_CONFIG_VALUES,
            "key VARCHAR, value VARCHAR, masked VARCHAR",
            [
                (str(key), str(value), masked)
                for key, value in config_rows
                if (masked := redactor.redact_value(str(key), str(value))) != str(value)
            ],
        )

        # `open_questions` is unioned in with the endpoint columns because it
        # is keyed on a wire identity and carries the same `path` — one map,
        # so a question and the row it asks about cannot mask differently.
        # `roots` joins for the same reason and is not merely redundant: its
        # `path` is CARRIED from the endpoint that named the handler, so the
        # values overlap today, but a map built from endpoints alone would
        # leave any future root address unmasked with nothing saying so.
        # `endpoint_metadata` and `endpoint_conditions` join for `roots`'s reason:
        # each carries its endpoint's `path` as the key it joins by (OI-169).
        # `value_resolutions.value` joins the same map (spec 2026-09-22 §7a): a
        # `would_resolve` row carries the string an engine WOULD publish as an
        # endpoint's `path`, so it is the same value by a different name and one
        # map is what keeps a shadow row and the row it anticipates spelled alike.
        # Empty on every analysis but a `--shadow` one, which costs this UNION a
        # scan of an empty table.
        # A trigger's `name` joins for the same reason: it is a `withIdentity(name, group)`
        # literal, which `call_sites.arguments` masks.
        # A schedule's `expression` joins because it is the annotation literal
        # `annotations.args` masks (spec 2026-10-23-configured-schedules, final review):
        # one string, so `redact_text`'s map rather than the grammar's.
        # `hops.path` joins for `roots`'s reason (spec 2026-10-25 §3e): it is the wire
        # path of the inbound row a hop lands on, carried.
        address_rows = self._connection.execute(
            "SELECT DISTINCT path AS address FROM endpoints WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT peer FROM endpoints WHERE peer IS NOT NULL "
            "UNION SELECT DISTINCT path FROM endpoint_metadata WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT path FROM endpoint_existence WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT path FROM endpoint_conditions WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT path FROM open_questions WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT path FROM roots WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT value FROM value_resolutions WHERE value IS NOT NULL "
            "UNION SELECT DISTINCT path FROM hops WHERE path IS NOT NULL "
            "UNION SELECT DISTINCT expression FROM scheduled_work WHERE expression IS NOT NULL "
            "UNION SELECT DISTINCT expression FROM resolved_schedules "
            "WHERE expression IS NOT NULL "
            "UNION SELECT DISTINCT name FROM scheduled_work WHERE name IS NOT NULL "
            "UNION SELECT DISTINCT name FROM resolved_schedules WHERE name IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_ADDRESSES,
            "address VARCHAR, masked VARCHAR",
            [
                (str(address), masked)
                for (address,) in address_rows
                if (masked := redactor.redact_text(str(address))) != str(address)
            ],
        )

        # Keyed on (keys, value) and masked by `redact_schedule_value` — the one decision
        # `resolved_schedules.value` takes at every exit (spec 2026-10-23-configured-
        # schedules §3b): whole where a key names a secret, `redact_text` otherwise.
        schedule_rows = self._connection.execute(
            "SELECT DISTINCT keys, value FROM resolved_schedules WHERE value IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_SCHEDULE_VALUES,
            "keys VARCHAR, value VARCHAR, masked VARCHAR",
            [
                (str(keys), str(value), masked)
                for keys, value in schedule_rows
                if (masked := redact_schedule_value(redactor, json.loads(str(keys)), str(value)))
                != str(value)
            ],
        )

        candidate_rows = self._connection.execute(
            "SELECT DISTINCT candidates::VARCHAR FROM open_questions WHERE candidates IS NOT NULL"
        ).fetchall()
        staged: list[tuple[str, ...]] = []
        for (original,) in candidate_rows:
            candidates = json.loads(str(original))
            if (masked_candidates := redactor.redact_candidates(candidates)) != candidates:
                staged.append((str(original), json.dumps(masked_candidates)))
        self._stage_map(_REDACTED_CANDIDATES, "original VARCHAR, masked VARCHAR", staged)

        # One map for one GRAMMAR: `call_sites.arguments`, `annotations.args`,
        # `return_flows.value`, `method_returns.value`, `constants.value` and
        # `field_writes.value` are all entries of D00 §5's argument shape,
        # built from the same string constants read out of bytecode — so one
        # hardcoded `https://user:pass@host` reaches a bundle through any of
        # the six, and all six take the same pass.
        #
        # **`field_writes.value` joined the grammar on 2026-10-18 and this
        # union did not, which shipped a credential in the clear beside the
        # same literal masked in `raw_facts`** — found by review, with the
        # bundle dumped, before the change was committed. The lesson is the
        # one `constants` already carried in its own export comment: a new
        # column of this grammar is not added until it is in this list, and
        # `tests/storage/test_workspace.py::test_the_three_unpinned_redaction_joins_actually_mask`
        # carries a row per column so the next one cannot ship untested.
        json_rows = self._connection.execute(
            "SELECT DISTINCT arguments::VARCHAR AS original FROM call_sites "
            "WHERE arguments IS NOT NULL "
            "UNION SELECT DISTINCT args::VARCHAR FROM annotations WHERE args IS NOT NULL "
            "UNION SELECT DISTINCT value::VARCHAR FROM return_flows WHERE value IS NOT NULL "
            "UNION SELECT DISTINCT value::VARCHAR FROM method_returns WHERE value IS NOT NULL "
            "UNION SELECT DISTINCT value::VARCHAR FROM constants WHERE value IS NOT NULL "
            "UNION SELECT DISTINCT value::VARCHAR FROM field_writes WHERE value IS NOT NULL "
            "UNION SELECT DISTINCT expression FROM bean_conditions WHERE expression IS NOT NULL "
            # OI-368: a code test's text, quoted in a guard and in a row's existence entry.
            "UNION SELECT DISTINCT guards FROM call_sites WHERE guards IS NOT NULL "
            "UNION SELECT DISTINCT guards FROM field_writes WHERE guards IS NOT NULL "
            "UNION SELECT DISTINCT guards FROM method_returns WHERE guards IS NOT NULL "
            "UNION SELECT DISTINCT expression FROM endpoint_existence WHERE expression IS NOT NULL "
            "UNION SELECT DISTINCT expression FROM config_existence WHERE expression IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_JSON,
            "original VARCHAR, masked VARCHAR",
            [
                (str(original), masked)
                for (original,) in json_rows
                if (masked := redactor.redact_json(str(original))) != str(original)
            ],
        )

        # A condition's evidence, from the table and the view that composes it: the view's
        # reasons are built from the table's expressions, so each composed string is staged
        # as the view spells it rather than masked piecewise. `candidate_presence` carries
        # `bean_presence`'s evidence or `compiler`, and `endpoint_conditions` the table's, so
        # both are covered without evaluating either view a second time. Masked by
        # `redact_condition_evidence`, the one owner of the evidence's format: a value a
        # property condition quotes is masked by its KEY, which `redact_text` cannot see.
        evidence_rows = self._connection.execute(
            "SELECT DISTINCT evidence FROM bean_conditions WHERE evidence IS NOT NULL "
            "UNION SELECT DISTINCT evidence FROM bean_presence WHERE evidence IS NOT NULL "
            "UNION SELECT DISTINCT evidence FROM endpoint_existence WHERE evidence IS NOT NULL "
            "UNION SELECT DISTINCT evidence FROM config_existence WHERE evidence IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_EVIDENCE,
            "original VARCHAR, masked VARCHAR",
            [
                (str(original), masked)
                for (original,) in evidence_rows
                if (masked := redact_condition_evidence(redactor, str(original))) != str(original)
            ],
        )

        # Keyed on `key_path` and masked by `redact_value`, which is the SAME
        # call `domain/factfile.redact_config_entry_line` makes on the same
        # field of the same fact — not a second expression of the rule, the
        # same one, reached from the column instead of from the payload text.
        entry_rows = self._connection.execute(
            "SELECT DISTINCT key_path, value FROM config_entries WHERE value IS NOT NULL"
        ).fetchall()
        self._stage_map(
            _REDACTED_ENTRY_VALUES,
            "key_path VARCHAR, value VARCHAR, masked VARCHAR",
            [
                (str(key_path), str(value), masked)
                for key_path, value in entry_rows
                if (masked := redactor.redact_value(str(key_path), str(value))) != str(value)
            ],
        )

    def export_facts(self, destination: Path, redactor: Redactor) -> int:
        """The bundle's fact files, with `config_entry` payload VALUES masked
        on the way out (2K Task 1 review, ruled): everything that LEAVES is
        masked, and a bundle carrying `graph/resolved_config.parquet` masked
        beside a `facts/` holding the same values in the clear masks nothing.

        The **local** fact files under the workspace are untouched, and so is
        `raw_facts` — the same verbatim-workspace rule the graph tables keep.
        Hence the two hashes a bundle carries, which describe two different
        moments: a document's own `redaction_set_hash` stays `sha256:none`
        because nothing was applied when those facts were READ, and the
        manifest's names the set that masked THIS bundle."""
        self._stage_fact_redactions(redactor)
        try:
            rows = self._connection.execute(
                "SELECT DISTINCT document_id FROM raw_facts ORDER BY document_id"
            ).fetchall()
            for (document_id,) in rows:
                target = destination / "facts" / f"{document_id}.parquet"
                target.parent.mkdir(parents=True, exist_ok=True)
                # Two bound values, not one: DuckDB's `?` positional binding does
                # not carry through a COPY statement's TO clause when the query
                # it wraps also binds a `?` (reproduced against duckdb 1.5.5) —
                # `$1`/`$2` does. `?` still covers the single-parameter case in
                # export_tables above.
                self._connection.execute(
                    "COPY (SELECT f.kind, f.document_id, "
                    f"      coalesce(m.masked::JSON, f.payload) AS payload "
                    f"FROM raw_facts f LEFT JOIN {_REDACTED_PAYLOADS} m "
                    "     ON m.original = f.payload::VARCHAR "
                    "WHERE f.document_id = $1 ORDER BY f.rowid) "
                    "TO $2 (FORMAT parquet, COMPRESSION zstd)",
                    [document_id, str(target)],
                )
            return len(rows)
        finally:
            self._drop_staged(_REDACTED_PAYLOADS)

    def _stage_fact_redactions(self, redactor: Redactor) -> None:
        """Masked `config_entry` payloads, keyed by the payload text the export
        joins on. Each one is masked by `domain/factfile.redact_config_entry_line`
        — the ONE place "a config_entry's value, masked by its own key" is
        expressed (2K Task 7 fix round 2), shared with the enrichment jail's
        fact-serving path (`application/enrich/tools.py`) rather than each
        carrying its own copy of the same shape.

        Only `config_entry` is rewritten. Every other fact kind copies through
        untouched, which is why this reads the kind rather than walking every
        payload: a symbol or a call-site fact is not a place a configuration
        value can be, and the JSON columns those facts project into the graph
        are masked at their own exit above.

        **Residual, stated rather than discovered:** an exotic hardcoded
        secret in a string constant — one no key names, no value pattern
        matches, and that is not a URL with userinfo — survives into the
        bundle. Closing that means value patterns, which is what `.sextant.yml`
        gives a repository that knows the shape of its own secrets."""
        # EVERY fact payload, not only `config_entry`. The bundle masks
        # `call_sites.arguments`, `annotations.args`, `return_flows.value` and
        # `method_returns.value` — and then shipped `raw_facts`, which contains
        # those very facts, verbatim in the same directory. A consumer
        # recomputing a derived table from the fact stream got different values
        # and could not tell a redaction from a defect.
        #
        # Two rules, applied in order, because they answer different questions:
        # a `config_entry`'s value is masked by its own KEY (the pattern rule),
        # and every payload's string leaves then pass the userinfo strip that
        # `call_sites` and the rest already take.
        #
        # Computed ONCE per rule set: the second export method of the same
        # workspace re-stages the rows the first computed. The rule-set hash is
        # the key because it is what names a redactor — two redactors with the
        # same hash mask every payload the same way.
        if self._staged_payloads is not None and self._staged_payloads[0] == redactor.rule_set_hash:
            self._stage_map(
                _REDACTED_PAYLOADS, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
            )
            return
        #
        # Filtered in SQL first: a payload reaches `redact_json` only when the
        # redactor's own prefilter says some string in it could match a rule.
        # The predicate is a SUPERSET of "the walk would change this payload"
        # (`Redactor.json_text_prefilter` states the argument per rule), so
        # every payload the walk would change is still walked, and a payload
        # the predicate excludes has no string any rule can act on — the walk
        # would have handed it back unchanged, and unchanged payloads are not
        # staged. The masking itself is untouched: the one redactor still
        # decides, over every payload that passes. Measured on `mall-admin`:
        # 75,296 distinct payloads walked became 592, and one staging went
        # from 1.1s to 0.11s, 0.1s of it this query. `None` means a value
        # pattern has no literal prefix, and then every payload is walked as
        # before.
        prefilter = redactor.json_text_prefilter()
        grammar = self._connection.execute(
            "SELECT original FROM ("
            "  SELECT DISTINCT payload::VARCHAR AS original FROM raw_facts "
            "  WHERE kind <> 'config_entry')"
            + (" WHERE regexp_matches(original, ?)" if prefilter is not None else ""),
            [] if prefilter is None else [prefilter],
        ).fetchall()
        staged_grammar: list[tuple[str, ...]] = [
            (str(original), masked)
            for (original,) in grammar
            if (masked := redactor.redact_json(str(original))) != str(original)
        ]
        entries = self._connection.execute(
            "SELECT DISTINCT payload::VARCHAR AS original FROM raw_facts "
            "WHERE kind = 'config_entry' "
            # Parenthesised because `IS NOT NULL` binds tighter than `->>`
            # in DuckDB (RUNBOOK) — unbracketed this reads as a boolean
            # subscript and fails at run time naming the whole payload.
            "AND (payload ->> 'value') IS NOT NULL"
        ).fetchall()
        staged: list[tuple[str, ...]] = [
            (str(original), masked)
            for (original,) in entries
            if (masked := redactor.redact_json(redact_config_entry_line(str(original), redactor)))
            != str(original)
        ]
        self._staged_payloads = (redactor.rule_set_hash, staged + staged_grammar)
        self._stage_map(
            _REDACTED_PAYLOADS, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
        )

    def federate(self, participants: Mapping[str, Path]) -> None:
        """The port's contract, as DuckDB does it: `ATTACH` each participant read-only and
        define the two views as a `UNION ALL` across them.

        **`ATTACH` reads a header, not a database**, which is what makes D01's "federating
        them costs no import stage" true rather than aspirational. MEASURED 2026-10-19 on
        `ruoyi-vue-pro`: 18 workspaces totalling 432 MB attach in 45 ms, the views define
        in 0.5 ms, and one scan of all 484 endpoint rows takes 2 ms. Nothing here needs
        caching or a narrowed view.

        The alias is positional (`p0`, `p1`, …) and never the participant's own name: a
        name is an artifactId and may carry a hyphen, which is not an identifier, and
        quoting it would put the caller's string into SQL. The name travels as a VALUE in
        the view's own `participant` column instead, which is also what the matcher reads.
        """
        aliases = []
        for index, (name, location) in enumerate(sorted(participants.items())):
            alias = f"p{index}"
            self._connection.execute(f"DETACH DATABASE IF EXISTS {alias}")
            # READ_ONLY because this workspace is the only one being written: a system run
            # must not be able to touch a participant's graph, and the flag is the
            # enforcement rather than a convention.
            self._connection.execute(f"ATTACH {_sql_string(str(location))} AS {alias} (READ_ONLY)")
            aliases.append((alias, name))
            # A view binds at creation, so a participant lacking one of the federated tables
            # — a workspace an OLDER Sextant derived, before that table existed — would make
            # the first system query raise a bare `Catalog Error`. Refused here, naming the
            # participant and what to do, which is the same answer `render` gives a stale
            # workspace (D01 §7's stamp): there is no analysis here this build can read.
            # Present means present as the KIND this build's own schema makes it — a table
            # or a view, read off this workspace's own catalog — because a participant
            # analysed before `endpoint_conditions` became a view still holds a TABLE of
            # that name, with a column fewer, and the `UNION ALL` below would fail on it.
            present = self._object_kinds(alias)
            expected = self._object_kinds(None)
            missing = sorted(
                table
                for _, table, _ in _FEDERATED_VIEWS
                if present.get(table) != expected.get(table)
            )
            if missing:
                raise StaleParticipantError(
                    f"participant `{name}` ({location}) carries no `{'`, `'.join(missing)}` "
                    "as this build derives it: its workspace was derived by an older Sextant. "
                    "Run `sextant module analyze` on it again, then `system analyze`."
                )
        for view, table, columns in _FEDERATED_VIEWS:
            if not aliases:
                # No participant whose graph could be read. The view still EXISTS and is
                # empty, because the alternative — no view — makes a system query raise
                # `Catalog Error` and say nothing about why. `participants` carries the
                # reason per participant; this keeps the query answerable.
                self._connection.execute(
                    f"CREATE OR REPLACE VIEW {view} AS "
                    f"SELECT NULL AS participant, {table}.* FROM {table} WHERE false"
                )
                continue
            union = " UNION ALL ".join(
                f"SELECT {_sql_string(name)} AS participant, {columns} FROM {alias}.{table}"
                for alias, name in aliases
            )
            self._connection.execute(f"CREATE OR REPLACE VIEW {view} AS {union}")

    def _object_kinds(self, database: str | None) -> dict[str, str]:
        """Every table and view `database` holds (this workspace's own where None), mapped
        to `table` or `view` — what `federate` compares a participant's against."""
        where = "database_name = coalesce(?, current_database()) AND NOT internal"
        kinds = {
            str(name): "table"
            for (name,) in self._connection.execute(
                f"SELECT table_name FROM duckdb_tables() WHERE {where}", [database]
            ).fetchall()
        }
        kinds.update(
            (str(name), "view")
            for (name,) in self._connection.execute(
                f"SELECT view_name FROM duckdb_views() WHERE {where}", [database]
            ).fetchall()
        )
        return kinds

    def close(self) -> None:
        # The staged rows hold the values the export exists to keep out of a
        # bundle; nothing after `close` has a use for them.
        self._staged_payloads = None
        self._connection.close()
