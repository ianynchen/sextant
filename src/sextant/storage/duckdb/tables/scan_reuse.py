"""The `scan_reuse` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# ==========================================================================
# How this workspace was built (OI-325, D01 §7 "Reuse"). Not facts and not the
# module's graph: what a re-run reads to keep what did not change. Neither is
# exported (`DuckDbWorkspace.schema_objects`) or read by any other command.
# ==========================================================================
#
# One row per document the module's own scan wrote or kept, as the scanner
# recorded it (`ports/scanner.py` `ReuseRecord`): the fact file relative to the
# fact root, the scanner's key, and its own detail. Replaced whole by every
# scan: emptied before it runs, so a scan that stops part-way leaves none, and
# the next run reads every file.
TABLE = Table(
    name="scan_reuse",
    columns=(
        Column("target", "TEXT", OMITTED),
        Column("key", "TEXT", OMITTED),
        Column("detail", "TEXT", OMITTED),
    ),
    # OI-325: what the previous run recorded, for the next analyze alone. Total by `target`,
    # one row per fact file.
    order=("target", "key"),
    form=STORED,
    derivations={
        # OI-325: how the workspace was built, read by the next run's analyze and by nothing
        # else. Each is a reset/insert pair the analyze stage runs around the step it vouches for.
        #
        # Empties `scan_reuse` before the module's own scan runs (OI-325): the stage has read the
        # previous scan's records first, and a scan that stops part-way must leave none behind, so
        # the next run reads every file rather than trust records for fact files it never finished.
        "scan_reuse_reset": Reset("scan_reuse"),
        # The module's own scan's records (OI-325, `ports/scanner.py` `ReuseRecord`), one per
        # document it wrote or kept, for the next run's scan. The scanner built them; this file
        # only inserts them.
        #
        # Parameters:
        #   $rows -- {target, key, detail} rows.
        "scan_reuse_insert": Rows(),
    },
)
