"""The `annotations` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, OMITTED, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
SELECT document_id,
       payload ->> 'target'              AS target,
       payload -> 'use' ->> 'annotation' AS annotation,
       payload -> 'use' ->  'args'       AS args,
       -- Only a type-use annotation carries this at all: NULL for a
       -- declaration annotation, '' for the outermost type, and a deeper path
       -- for an annotation on a type argument (D00 §5a).
       payload ->> 'type_path'           AS type_path,
       payload ->> 'retention'           AS retention
FROM raw_facts WHERE kind = 'annotation'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

# Every annotation in the workspace, regardless of target — what a scope
# rule (D02 §2e) needs: the class or package it was declared on is not the
# field it claims, so `annotations_of`'s per-field lookup cannot find it.
# `args` rides along for Task 6's effective-annotations pre-pass
# (`resolve/rules/effective_annotations.py`), which needs a composing type's
# own declared attributes and not just which annotation it carries.
# Ordered so two fields under the same scope read its claim the same way.
# The ORDER BY must uniquely determine row order: the parallel parquet
# writer preserves only what the sort fixes, so tied rows land in
# nondeterministic order. (target, annotation) ties are real — 6 of 11
# field-checked workspaces carry them (review audit, 2026-09-04) — so
# this widening is genuine hardening. It is NOT the identified cause of
# the byte-identity e2e's two observed flakes: that fixture has zero
# tied groups, and the flake's cause remains unidentified and open.
READ = """
        SELECT target, annotation, args, type_path FROM annotations
        ORDER BY target, annotation, type_path, args
    """

TABLE = Table(
    name="annotations",
    columns=(
        Column("document_id", "VARCHAR", OMITTED),
        Column("target", "VARCHAR", PLAIN),
        Column("annotation", "VARCHAR", PLAIN),
        Column("args", "JSON", GRAMMAR),
        Column("type_path", "VARCHAR", PLAIN),
        Column("retention", "VARCHAR", PLAIN),
    ),
    order=("target", "annotation", "type_path", "args"),
    read=READ,
    form=FactView(SELECT),
    derivations={},
)
