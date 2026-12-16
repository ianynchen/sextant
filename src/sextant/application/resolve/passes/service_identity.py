"""The engine `gaps` hand-off (2G design §6, 2O design §1b/§1c/§5) — an
engine's own unanswered matches, filed to the 2K ledger.

**Named for its first question kind, and it is no longer the only one.**
`supertype_derived`, `injected_client` and `annotation_driven` file
`service_identity`; `config_join` files `channel_destination` (2O design §5,
Task 9). The seam is the same for both and is the reason this module exists at
all — WHERE a `gaps` function may write — so a second kind rides it rather
than earning a second pass with the identical ordering constraint. The module
and its entry point keep their names: renaming them would touch every caller
and every test that pins the pipeline's order, and the docstrings say what
they carry.

**A separate pass, not written from inside `derive_endpoints`**
(`resolve/passes/endpoints.py`): `open_questions` is reset once, in the pipeline,
AFTER `derive_endpoints` runs (`resolve/passes/pipeline.py`) — the same
ledger-ownership discipline `bind_parse_calls`/`resolve_format` already
follow (`resolve/base/open_questions.py`'s own module docstring: more than one
pass writes this table, so the reset is owned by neither). A write from
inside an engine's own `run` would be erased by that later reset.

This module re-walks the SAME two engines' own matching logic
(`supertype_derived.gaps`/`injected_client.gaps`) rather than reading it back
off `endpoints`: the row `derive_endpoints` wrote for the unresolved case
carries the SUPERTYPE's/stub type's own bare descriptor as `path` and no
handler at all, which does not carry the flagged CLASS `open_questions.py`'s
own vocabulary for `service_identity` asks for (candidates: "the class symbol
and the reason") — only the matching walk itself still has that."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.open_questions import record_open_questions
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines import engine_of


def record_service_identity_gaps(resolve: Resolve, catalogs: list[Catalog]) -> None:
    """Files one question row per unresolved match, across every catalog of an engine whose
    questions are not gated (`engines.engine.Gaps`), one `derive_endpoints` skipped included:
    nothing here re-checks `catalog.requires`.

    `supertype_derived`, `injected_client` and `config_join` walk the facts their `run` needed
    again, so the capability that left `run` nothing to derive leaves nothing to ask either,
    and `config_join` asks the gate on the module's build itself. `annotation_driven` reads the
    finished `annotations` and `endpoints` tables, so it can ask about a class no handler
    claimed also where the reason is that ANOTHER catalog was skipped. `grpc-spring.yml`'s
    `requires` is written for this: it omits `superclass`, which the core gRPC catalog needs,
    so a scan without it skips that catalog and still files this question."""
    rows = [
        row
        for catalog in catalogs
        if (engine := engine_of(catalog.style)) is not None
        and engine.gaps is not None
        and not engine.gaps.gated
        for row in engine.gaps.ask(resolve, catalog)
    ]
    record_open_questions(resolve.workspace, _merged(rows))


def _merged(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per question IDENTITY, with the candidates of every catalog that
    asked it (F2 §3.6 review, finding 3).

    An `open_questions` row is identified by `(protocol, method, path, question)`
    — `domain/enrichment.py`'s `open_question_identity`, which is what both
    verdict validation and document assembly key on. Two catalogs asking
    `handler_protocol` about one class produce that identity twice, and the
    result was two byte-identical lines in the rendered document plus a verdict
    that anchors under whichever came first and leaves the other standing
    unanswered forever.

    Merging is the honest shape rather than dropping the second: the question
    really is one question — *which of these wires does this class serve* — and
    the answer needs every candidate in front of the reader, so the candidate
    lists are unioned and each catalog's evidence kept.
    """
    merged: dict[tuple[object, ...], dict[str, Any]] = {}
    for row in rows:
        key = (row.get("protocol"), row.get("method"), row.get("path"), row.get("question"))
        first = merged.get(key)
        if first is None:
            merged[key] = dict(row)
            continue
        candidates = json.loads(first["candidates"]) + json.loads(row["candidates"])
        deduped = {json.dumps(c, sort_keys=True, separators=(",", ":")): c for c in candidates}
        first["candidates"] = json.dumps(
            [deduped[k] for k in sorted(deduped)], sort_keys=True, separators=(",", ":")
        )
        if row["evidence"] not in first["evidence"]:
            first["evidence"] = f"{first['evidence']}; and {row['evidence']}"
    return list(merged.values())
