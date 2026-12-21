"""Writes the workspace's tables to a bundle with the redactions applied."""

from pathlib import Path

import duckdb

from sextant.domain.factfile import redact_config_entry_line
from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.tables.masks import MASKS, PAYLOAD
from sextant.storage.duckdb.tables.schema import Schema


class BundleExporter:
    """Exports the workspace's tables or facts, masking each payload once for both. The tables,
    their columns, masks and order are the schema's (`tables/`)."""

    def __init__(self, connection: duckdb.DuckDBPyConnection, schema: Schema) -> None:
        self._connection = connection
        self._schema = schema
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
        # The masked values of every masked column, staged once and joined by each table's
        # export (`Schema.stage`, `Schema.export`). `raw_facts` exports here as well as
        # through `export_facts`, and both join the same payload map — so it is staged for
        # both rather than owned by either.
        try:
            self._schema.stage(self._connection, redactor)
            self._stage_fact_redactions(redactor)
            for table in self._schema.exported:
                self._connection.execute(
                    f"COPY ({self._schema.export(table.name)}) TO ? "
                    "(FORMAT parquet, COMPRESSION zstd)",
                    [str(graph / f"{table.name}.parquet")],
                )
        finally:
            self._drop_staged(*(mask.staged_as for mask in MASKS), PAYLOAD.staged_as)
        return [table.name for table in self._schema.exported]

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
                    f"FROM raw_facts f LEFT JOIN {PAYLOAD.staged_as} m "
                    "     ON m.original = f.payload::VARCHAR "
                    "WHERE f.document_id = $1 ORDER BY f.rowid) "
                    "TO $2 (FORMAT parquet, COMPRESSION zstd)",
                    [document_id, str(target)],
                )
            return len(rows)
        finally:
            self._drop_staged(PAYLOAD.staged_as)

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
                PAYLOAD.staged_as, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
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
            PAYLOAD.staged_as, "original VARCHAR, masked VARCHAR", self._staged_payloads[1]
        )
