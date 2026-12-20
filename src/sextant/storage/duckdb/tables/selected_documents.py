"""The `selected_documents` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# MULTI-RELEASE SELECTION (W3c, Fork 4 rule 3). The JVM's own rule, applied to
# the copies W3 tagged: among documents holding the SAME class name, the
# highest release not exceeding the module's target wins, and base is the
# fallback. Without this the tag changed nothing — the duplicates were merely
# LABELLED duplicates, which is the caution Fork 4 attached to its own ruling.
#
# **A name with exactly one candidate is ALWAYS kept**, whatever its release.
# The fallback must not be implemented as "base copies only": 626 names across
# the measured corpus exist ONLY under `META-INF/versions/`, and dropping them
# would assert they do not load — a stronger claim than keeping them, and a
# false one.
#
# The target is the module's own declared release (W3b), and `2147483647` when
# it declares none: with no stated target nothing is out of reach, so the
# highest overlay wins rather than base. That is the JVM's behaviour on a
# modern runtime, and it beats silently preferring a base copy the build may
# have overlaid precisely because it does not work.
SELECT = """
WITH target AS (
    -- Spec §2.4 rule 4, in the order it states. The build's DECLARED release
    -- first (W3b) — §8.2 admits it, because it is written in the pom or build
    -- script. Then the module's OWN class-file major, which W1 records on every
    -- document: a module compiled at 21 cannot load an overlay built for 24,
    -- whatever its build forgot to declare. Then base, which is what -1 selects
    -- for, since every real release exceeds it.
    --
    -- `TRY_CAST`, not `::BIGINT`: a malformed pom property reaching this cast
    -- would take down this view and therefore EVERY view that filters on it.
    -- An unusable value is an absent one, which falls to the next tier.
    SELECT coalesce(
               max(TRY_CAST(payload ->> 'declared_release' AS BIGINT)),
               (SELECT max(TRY_CAST(payload ->> 'class_major' AS BIGINT)) - 44
                FROM raw_facts WHERE kind = 'document'
                  AND TRY_CAST(payload ->> 'class_major' AS BIGINT) >= 45),
               -1
           ) AS release
    FROM raw_facts WHERE kind = 'module'
),
candidates AS (
    -- `base` sorts as -1: it is reachable on every runtime, so it is never
    -- excluded by the target and always loses to a reachable overlay.
    SELECT d.document_id,
           d.class_name,
           d.origin,
           CASE WHEN d.class_release = 'base' THEN -1
                ELSE TRY_CAST(d.class_release AS BIGINT) END AS release
    FROM documents d
),
ranked AS (
    SELECT c.document_id,
           c.class_name,
           row_number() OVER (
               -- Scoped BY ARCHIVE as well as by name. JEP 238 lets a jar
               -- overlay ITS OWN classes, never another jar's — and `class_name`
               -- carries no archive identity, so partitioning on it alone put
               -- library A's `com/x/Foo.class` and library B's overlay of the
               -- same name in one group and threw one away. Real for shaded
               -- jars and for two versions of one library in a build.
               -- `origin` is the library coordinate, NULL for the module's own
               -- output, which is its own group.
               PARTITION BY c.origin, c.class_name
               ORDER BY
                   -- 1. a copy the target can actually reach beats one it cannot
                   (c.release <= t.release) DESC,
                   -- 2. among reachable copies, the highest release wins (JEP 238)
                   CASE WHEN c.release <= t.release THEN c.release END DESC,
                   -- 3. among UNREACHABLE ones — every copy overlaid above the
                   --    target and no base copy at all — the lowest wins. The
                   --    spec does not cover this case; dropping the name would
                   --    assert the class does not exist, which is false, and
                   --    the lowest is the one this module reaches first as its
                   --    target rises.
                   c.release ASC NULLS LAST,
                   -- 4. a total order, so the view is deterministic (NFR-1).
                   --    `NULLS LAST` is stated rather than left to the session's
                   --    `default_null_order`: a claim of determinism that rests
                   --    on a setting is not one.
                   c.document_id ASC
           ) AS rank
    FROM candidates c, target t
)
SELECT document_id
FROM ranked
-- A document that is not a class file has no name to group on and is never a
-- candidate for replacement: config, schema and module documents pass through.
WHERE class_name = '' OR rank = 1
"""

# In a bundle:
# Worth carrying rather than recomputable: without it a consumer sees the
# tagged copies in `documents` and cannot tell which one the derived rows
# were built from.
TABLE = Table(
    name="selected_documents",
    columns=(Column("document_id", "VARCHAR", PLAIN),),
    # Which documents survived multi-release selection (W3c). Its own named
    # query so the export and any reader ask the same question, ordered so the
    # answer is stable between runs (NFR-1).
    order=("document_id",),
    form=FactView(SELECT),
    derivations={},
)
