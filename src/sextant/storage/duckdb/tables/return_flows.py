"""The `return_flows` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# 2Q `G3`: the one link a value chain was missing, and the only one that
# crosses a method boundary (D01 §3).
#
# Within a method the chain is already complete — a `call_site` carries the
# value id its call produced (`result`) and every argument carries the
# `source` id of the call that produced it — so
# `OmsOrderService#list -> CommonPage#restPage -> CommonResult#success` is
# three facts today. What nothing said is where the FIRST of those values came
# from: the caller knows `OmsOrderService#list` produced value 7, and not that
# 7 is whatever `OmsOrderServiceImpl#list` hands back. One row here is exactly
# that sentence.
#
# **Derived, never a fact.** Every column is read off `call_sites`,
# `method_returns` and the type hierarchy the symbol facts carry; nothing is
# inferred from a name and nothing is evaluated. It is a table rather than a
# view because the join is arithmetic (a SHA-256 of the callee's JVM
# descriptor) and a bounded hierarchy walk, neither of which belongs in SQL.
#
# **Absence is the third-party boundary, and it is the common case.** A call
# whose callee this workspace never scanned — a MyBatis mapper, a Spring Data
# repository, a JDBC driver, anything in the JDK — contributes NO row, because
# the trace stops there by ruling and a row would claim a body we cannot read.
# Measured on `macrozheng/mall`'s `mall-admin`: 1,411 of 2,065 value-producing
# call sites are exactly that.
#
# In a bundle:
# `value` is an entry of the ARGUMENT grammar — the same JSON shape
# `call_sites.arguments` carries, produced from the same string constants
# in bytecode — so it takes the same `redact_json` pass, over userinfo in
# every string leaf. Its rows are staged alongside the call-site and
# annotation JSON in `Schema.stage`, one map for one grammar.
TABLE = Table(
    name="return_flows",
    columns=(
        # The method containing the call site, module-prefixed exactly as
        # `call_sites.caller` spells it (D00 §5a).
        Column("caller", "TEXT", PLAIN),
        # The call site's own control-flow position within `caller` — `caller`
        # plus `ordinal` is the site's identity, the same pair `call_sites` uses.
        Column("ordinal", "INTEGER", PLAIN),
        # The value id, IN THE CALLER, that this call produced: `call_sites.result`
        # verbatim. It is what an argument of a later call in the same method
        # carries as its `source`, which is what makes the chain continue.
        Column("result", "INTEGER", PLAIN),
        # The method whose return this row carries, module-prefixed like `caller`
        # and like `method_returns.method`. It is the DECLARED callee for a call
        # the JVM dispatches exactly, and an implementation of it where the JVM
        # dispatches virtually.
        Column("callee", "TEXT", PLAIN),
        # Which of `callee`'s return instructions this row is —
        # `method_returns.ordinal` verbatim. A method with two `return` statements
        # contributes two rows: two possible answers and no single one, exactly as
        # the fact kind models it. Collapsing them would state a fact about code
        # that may never run.
        Column("return_ordinal", "INTEGER", PLAIN),
        # What `callee` hands back at that return, as D00 §5's argument grammar
        # wrote it — verbatim JSON, carried rather than flattened. A `source` in
        # here is a value id in the CALLEE, so a reader that wants the next hop
        # joins it against that callee's own `call_sites`, never against the
        # caller's: D00 §5's value ids are meaningless across methods, and this
        # table is the only thing licensed to cross that line.
        Column("value", "JSON", GRAMMAR),
        # D00 §4's resolution set, describing the SITE rather than this candidate
        # (D01 §3's dispatch rule: the tier lives on the site and does not rank
        # candidates against one another). `resolved` where exactly one method can
        # run — a static or special call, or a virtual one with a single
        # candidate; `narrowed` where several can, every one of them listed and
        # none picked.
        Column("resolution", "TEXT", PLAIN),
        # D00 §4's evidence set. Always `compiler`: the call site, the return, the
        # descriptors and the hierarchy are all what the compiler wrote into the
        # class files.
        Column("evidence", "TEXT", PLAIN),
    ),
    # 2Q `G3`'s own derived table. Ordered so a site's candidate callees and
    # each callee's several returns read in one fixed order (NFR-1); `caller,
    # ordinal` alone is not total, since a site whose dispatch narrowed to
    # two implementations contributes a row per implementation.
    order=("caller", "ordinal", "callee", "return_ordinal"),
    form=STORED,
    derivations={
        # 2Q `G3`. A reset/insert pair like the two above, but reset and insert
        # BOTH run from the one pass that writes here — there is exactly one
        # writer, and the pipeline-owned reset those two need exists only because
        # more than one catalog writes to them.
        #
        # Clears 2Q `G3`'s cross-method return links for one resolve.
        #
        # Unlike scheduled_work_reset / error_handlers_reset, this runs from
        # the PASS rather than from the pipeline, and the difference is a property of
        # how many writers the table has. Those two are written by catalogs — more
        # than one catalog contributes rows to each — so a reset owned by the writer
        # would empty the table once per catalog and leave only whichever ran last.
        # `return_flows` has exactly one writer, `resolve/passes/return_flow.py`, which reads
        # facts and no catalog at all; reset and insert belong together there, the
        # resolved_config_reset precedent.
        #
        # The table itself is never dropped: the schema pre-declares it so the
        # "return_flows" query still succeeds on a module whose every call leaves for
        # a third party. Unconditional, so a resolve that links nothing still leaves
        # an empty table rather than the previous run's rows.
        "return_flows_reset": Reset("return_flows"),
        # 2Q `G3`'s rows. Every decision — which methods a call site can dispatch
        # into, how the callee's descriptor is computed from the target triple, and
        # which of the callee's returns exist — is made in the pass itself, in Python,
        # where the symbol grammar and the hierarchy walk live; this file is handed
        # the finished rows and only inserts them. The scheduled_work_insert /
        # insert_resolved_config.sql precedent for a Python-built derivation.
        #
        # `value` arrives as the JSON TEXT the `method_returns` projection handed out,
        # and is cast back on the way in so the column holds JSON rather than a string
        # that looks like it. Round-tripping the extractor's own text, not
        # re-serialising a parsed copy: a re-serialised object would be a second
        # spelling of the same value, and NFR-1 asks that two runs agree byte for
        # byte.
        #
        # NO insert-if-absent guard. A row is (call site, callee, return ordinal), and
        # the pass emits each of those once by construction — a duplicate could only
        # come from a hierarchy walk that reached one implementation twice, which is a
        # defect in the walk and not something a silent dedup should hide.
        #
        # Parameters:
        #   $rows -- {caller, ordinal, result, callee, return_ordinal, value,
        #             resolution, evidence} rows, one per (call site, callee, return).
        "return_flows_insert": Rows(chunked=True),
    },
)
