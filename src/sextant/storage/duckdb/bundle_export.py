"""Writes the workspace's tables to a bundle with the redactions applied."""

import json
from pathlib import Path

import duckdb

from sextant.application.resolve.passes.resolved_schedules import redact_schedule_value
from sextant.application.resolve.rules.condition_evidence import redact_condition_evidence
from sextant.domain.factfile import redact_config_entry_line
from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.export_queries import (
    EXPORT_QUERIES,
    EXPORTED_TABLES,
    REDACTED_ADDRESSES,
    REDACTED_CANDIDATES,
    REDACTED_CONFIG_VALUES,
    REDACTED_ENTRY_VALUES,
    REDACTED_EVIDENCE,
    REDACTED_JSON,
    REDACTED_PAYLOADS,
    REDACTED_SCHEDULE_VALUES,
)


class BundleExporter:
    """Exports the workspace's tables or facts, masking each payload once for both."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection
        # The rows `_stage_fact_redactions` last computed, with the hash of the rule
        # set that computed them: `export_tables` and `export_facts` both stage the
        # same map over the same `raw_facts`, and computing it twice per export was
        # the single largest cost of exporting `mall-admin` (4.0s of 5.4s under the
        # profiler). Kept as rows rather than as the temp table because each export
        # method still drops its table when it finishes — the values are re-inserted,
        # never re-derived. Cleared with `_fact_reads`, for the same reason: this is
        # a reading of `raw_facts`, and `load_facts` is its one writer.
        self._staged_payloads: tuple[str, list[tuple[str, ...]]] | None = None

    def forget_staged_payloads(self) -> None:
        """Drops the masked payload rows: the workspace no longer holds the facts they mask."""
        self._staged_payloads = None

    def export_tables(self, destination: Path, redactor: Redactor) -> list[str]:
        graph = destination / "graph"
        graph.mkdir(parents=True, exist_ok=True)
        self._stage_redactions(redactor)
        # `raw_facts` exports here as well as through `export_facts`, and both
        # join the same payload map — so it is staged for both rather than
        # owned by either.
        self._stage_fact_redactions(redactor)
        try:
            for name in EXPORTED_TABLES:
                sql = EXPORT_QUERIES[name]
                self._connection.execute(
                    f"COPY ({sql}) TO ? (FORMAT parquet, COMPRESSION zstd)",
                    [str(graph / f"{name}.parquet")],
                )
        finally:
            self._drop_staged(
                REDACTED_CONFIG_VALUES,
                REDACTED_ADDRESSES,
                REDACTED_JSON,
                REDACTED_ENTRY_VALUES,
                REDACTED_PAYLOADS,
                REDACTED_EVIDENCE,
                REDACTED_SCHEDULE_VALUES,
            )
        return list(EXPORTED_TABLES)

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
            REDACTED_CONFIG_VALUES,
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
            REDACTED_ADDRESSES,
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
            REDACTED_SCHEDULE_VALUES,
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
        self._stage_map(REDACTED_CANDIDATES, "original VARCHAR, masked VARCHAR", staged)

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
            REDACTED_JSON,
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
            REDACTED_EVIDENCE,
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
            REDACTED_ENTRY_VALUES,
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
                    f"FROM raw_facts f LEFT JOIN {REDACTED_PAYLOADS} m "
                    "     ON m.original = f.payload::VARCHAR "
                    "WHERE f.document_id = $1 ORDER BY f.rowid) "
                    "TO $2 (FORMAT parquet, COMPRESSION zstd)",
                    [document_id, str(target)],
                )
            return len(rows)
        finally:
            self._drop_staged(REDACTED_PAYLOADS)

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
                REDACTED_PAYLOADS, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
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
            REDACTED_PAYLOADS, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
        )
