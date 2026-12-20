CREATE OR REPLACE VIEW documents AS
SELECT document_id,
       payload ->> 'relative_path'   AS relative_path,
       payload ->> 'module_id'       AS module_id,
       payload ->> 'language'        AS language,
       payload ->> 'origin_tier'     AS origin_tier,
       -- The library this document was extracted from, as its coordinate, and
       -- NULL for the module's own output (D00 §2). Projected here — and so
       -- carried into the exported `documents` table — because opting a
       -- library in is an ASSERTION the reader makes, and an assertion that is
       -- visible in the rendered document but invisible in the published
       -- bundle would be laundered into module-observed evidence exactly where
       -- it travels furthest from the person who made it.
       payload ->> 'origin'          AS origin,
       -- WHERE this document's class file was read from — the classes directory
       -- itself, not the library coordinate above (D00 §2). Projected for the
       -- index (F8 §9.3, W35): a SIBLING module's sources are under that
       -- sibling's own root, and `origin_entry` is the only thing that says
       -- which sibling. Without it an index built from one module's source
       -- roots placed 157 of `mall-admin`'s 648 documents — every one of its
       -- own and none of the four reactor siblings it scans.
       payload ->> 'origin_entry'    AS origin_entry,
       (payload ->> 'partial')::BOOLEAN AS partial,
       -- D00 §2 (2026-10-21): true on the ONE synthetic document per module that holds
       -- every `type_header` fact. Not a class file this module built, so `coverage`
       -- leaves it out of `documents`; false on every real document, where the key is
       -- absent and `coalesce` says so.
       coalesce((payload ->> 'header_only')::BOOLEAN, false) AS header_only,
       -- Spec 2026-10-21 §3e: on the header-only document, the dependency types this
       -- module names that were in no archive on its classpath; 0 elsewhere.
       coalesce((payload ->> 'type_headers_unlocated')::INTEGER, 0) AS type_headers_unlocated,
       -- JEP 238 (W3): which copy of an overlaid class this document holds, and
       -- the name the JVM knows that class by. Projected so `selected_documents`
       -- below can group copies without re-reading the payload, and so a reader
       -- of the exported table can see that a selection happened at all.
       coalesce(payload ->> 'class_release', 'base') AS class_release,
       coalesce(payload ->> 'class_name', '')       AS class_name
FROM raw_facts WHERE kind = 'document';

-- MULTI-RELEASE SELECTION (W3c, Fork 4 rule 3). The JVM's own rule, applied to
-- the copies W3 tagged: among documents holding the SAME class name, the
-- highest release not exceeding the module's target wins, and base is the
-- fallback. Without this the tag changed nothing — the duplicates were merely
-- LABELLED duplicates, which is the caution Fork 4 attached to its own ruling.
--
-- **A name with exactly one candidate is ALWAYS kept**, whatever its release.
-- The fallback must not be implemented as "base copies only": 626 names across
-- the measured corpus exist ONLY under `META-INF/versions/`, and dropping them
-- would assert they do not load — a stronger claim than keeping them, and a
-- false one.
--
-- The target is the module's own declared release (W3b), and `2147483647` when
-- it declares none: with no stated target nothing is out of reach, so the
-- highest overlay wins rather than base. That is the JVM's behaviour on a
-- modern runtime, and it beats silently preferring a base copy the build may
-- have overlaid precisely because it does not work.
CREATE OR REPLACE VIEW selected_documents AS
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
WHERE class_name = '' OR rank = 1;

-- Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
-- alone left labelled duplicates; this is where a losing copy stops
-- contributing rows, which is the difference between G-62 fixed and G-62
-- renamed.
CREATE OR REPLACE VIEW symbols AS
-- `seq` is the load order of the fact within its file, and a fact file is
-- written in declaration order (D00 §7). It is the only ordering that survives
-- into the workspace, and shape_fields.ordinal is declaration order (D01 §5),
-- so it is projected here rather than re-derived from anything the payload
-- happens to carry. A view over a table keeps the base table's rowid.
--
-- That rowid follows the order the loader read the lines in is **tested
-- behaviour, not a documented contract** — measured on this engine at 300k
-- rows across 8 files with 10 threads, where the bulk read preserved each
-- file's line order. An engine upgrade is the moment to re-verify it: if it
-- ever stops holding, `ordinal` stops being declaration order and every
-- content hash moves with it (NFR-1).
SELECT rowid                        AS seq,
       document_id,
       payload ->> 'symbol'         AS symbol,
       payload ->> 'construct_kind' AS construct_kind,
       payload ->> 'enclosing'      AS enclosing,
       -- W4b: JVMS 4.7.28's `NestHost` — the TOP-LEVEL type whose nest this one
       -- belongs to. The extractor has emitted it since W7 and the fact model has
       -- carried it since; it was never projected, so nothing downstream could
       -- read it and three engines went on deriving the same answer by splitting
       -- a binary name on `$`. A class file that states its nest host is telling
       -- us; a split is guessing, and guesses right until a name contains a `$`
       -- that is not nesting.
       payload ->> 'nest_host'      AS nest_host,
       payload ->  'signature'      AS signature,
       -- D00 §5, `Visibility`'s four members (`G-73`): `public`, `protected`,
       -- `package` or `private`, as the declaring language sees it. Carried on
       -- every symbol fact and, until 2I's class-gate member rule, read by
       -- nothing — a rule that derives a class's EXPOSED members is the first
       -- thing that has to tell one from a member nobody can call.
       payload ->> 'visibility'     AS visibility,
       -- Declaration modifiers (D00 §5): what only the declaring language can
       -- say about whether a field reaches a payload at all. Absent on every
       -- other construct, and on a fact from a scanner that does not report
       -- them, so each reader supplies its own default rather than this view
       -- inventing one for constructs the modifier means nothing for.
       payload ->  'modifiers'      AS modifiers,
       -- JVMS 4.7.12 `LineNumberTable`, read by F1 and until W35 reachable only
       -- by parsing a payload. The extent of the CODE, not of the declaration:
       -- the first line is the body's first statement, so annotations and the
       -- signature sit above it.
       --
       -- **0 means the class file states none, which for a TYPE or a FIELD is
       -- always.** Neither carries a `LineNumberTable` — only a method body
       -- does — so `line_start = 0` on a class is not a gap in the scan, and
       -- subtracting to guess a declaration line would be a claim about
       -- formatting. Measured on `mall-admin`: 20,961 of 22,059 methods and
       -- 818 of 818 constructors carry one; every one of 509 classes, 132
       -- interfaces and 2,000 fields reads 0.
       coalesce((payload ->> 'line_start')::INTEGER, 0) AS line_start,
       coalesce((payload ->> 'line_end')::INTEGER, 0)   AS line_end
FROM raw_facts WHERE kind = 'symbol'
  AND document_id IN (SELECT document_id FROM selected_documents);

-- Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
-- alone left labelled duplicates; this is where a losing copy stops
-- contributing rows, which is the difference between G-62 fixed and G-62
-- renamed.
CREATE OR REPLACE VIEW annotations AS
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
  AND document_id IN (SELECT document_id FROM selected_documents);

CREATE OR REPLACE VIEW config_entries AS
-- `seq` is declaration order within the entry's file: a config_entry fact
-- carries no explicit sequence field of its own (D00 §5c) because a fact
-- file is written in declaration order (D00 §7) and `rowid` already
-- reconstructs it losslessly — the same precedent `symbols.seq` states
-- above, reused rather than re-derived.
SELECT document_id,
       payload ->> 'key_raw'              AS key_raw,
       payload ->> 'key_path'             AS key_path,
       payload ->> 'value'                AS value,
       (payload ->> 'doc_index')::INTEGER AS doc_index,
       rowid                              AS seq
FROM raw_facts WHERE kind = 'config_entry';

-- Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
-- alone left labelled duplicates; this is where a losing copy stops
-- contributing rows, which is the difference between G-62 fixed and G-62
-- renamed.
CREATE OR REPLACE VIEW call_sites AS
SELECT document_id,
       payload ->> 'caller'                    AS caller,
       payload -> 'target' ->> 'owner'         AS owner,
       payload -> 'target' ->> 'name'          AS name,
       payload -> 'target' ->> 'descriptor'    AS descriptor,
       payload ->> 'invoke_kind'               AS invoke_kind,
       -- Capability 9.17: the lambda body a `dynamic` site dispatches into,
       -- bare-spelled (D00 §5). `->>` on an absent key is SQL NULL, which is
       -- the answer for every site whose target already names its callee —
       -- the extractor writes the key only where there is a body to name.
       payload ->> 'implementation'            AS implementation,
       (payload ->> 'ordinal')::INTEGER        AS ordinal,
       (payload ->> 'receiver')::INTEGER       AS receiver,
       -- Spec §10a: the receiver as the enclosing method's parameter N, where it is one.
       -- `->>` on an absent key is SQL NULL, which is today's meaning for every site
       -- that carries no such parameter.
       (payload ->> 'receiver_parameter')::INTEGER AS receiver_parameter,
       -- D00 §5: the field a `getstatic` receiver, or a `getfield` on `this`, was read
       -- from; NULL elsewhere. `receiver_field_kind` is `instance` for the second.
       payload ->> 'receiver_field'            AS receiver_field,
       payload ->> 'receiver_field_kind'       AS receiver_field_kind,
       (payload ->> 'result')::INTEGER         AS result,
       payload ->  'arguments'                 AS arguments,
       -- Rule 9 (spec 2026-11-02-per-path-truth, D00 §5): the nearest call that ran before
       -- this one on every path, NULL where none did; whether this one runs on every path to
       -- a normal return, NULL only where the position was never computed; the nearest call
       -- that runs after this one on every path to a normal return, NULL where none does; and
       -- whether every path from this one ends at a normal return, NULL only where not computed;
       -- and the loop it is in, named by the loop's lowest call ordinal, NULL where none.
       (payload ->> 'dominator')::INTEGER      AS dominator,
       (payload ->> 'on_every_exit')::BOOLEAN  AS on_every_exit,
       (payload ->> 'post_dominator')::INTEGER AS post_dominator,
       (payload ->> 'reaches_return')::BOOLEAN AS reaches_return,
       (payload ->> 'loop_group')::INTEGER     AS loop_group,
       -- D00 §5 (OI-368): the undecided tests the call runs under within its own body, a
       -- JSON list of `{test, holds, reads}`; NULL where it runs under none and on the JVM.
       payload ->> 'guards'                    AS guards,
       -- D00 §5 (fact schema 26): the texts a read's value is compared with, where that is
       -- its only use; a JSON list, NULL elsewhere and on the JVM.
       payload ->> 'compared_with'             AS compared_with,
       -- Fact schema 28: the one value a read is compared with that is no written text, in
       -- the argument grammar; NULL elsewhere and on the JVM.
       payload ->  'compared_to'               AS compared_to,
       -- Fact schema 29 (U6): the classes an `isinstance` test narrows the receiver to,
       -- where they are several; a JSON list, NULL elsewhere and on the JVM.
       payload ->> 'narrowed'                  AS narrowed,
       -- Fact schema 29 (U7): the classes an exact-type test ruled out of `narrowed`; a JSON
       -- list, NULL elsewhere and on the JVM.
       payload ->> 'narrowed_exact'            AS narrowed_exact,
       -- Fact schema 29 (U8): TRUE where the code reads the call's result through `await`;
       -- NULL elsewhere and on the JVM.
       (payload ->> 'awaited')::BOOLEAN        AS awaited
FROM raw_facts WHERE kind = 'call_site'
  AND document_id IN (SELECT document_id FROM selected_documents);

-- Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
-- alone left labelled duplicates; this is where a losing copy stops
-- contributing rows, which is the difference between G-62 fixed and G-62
-- renamed.
CREATE OR REPLACE VIEW method_returns AS
-- D00 §5's method_return (capability 9.18): what a method hands back, one row
-- per return instruction. `value` stays JSON rather than being flattened to a
-- value id, because it is an entry of the argument grammar and the whole point
-- of that shape is that a void return's SQL NULL (`->` on an explicit JSON
-- null, which DuckDB gives as the JSON scalar 'null', is distinguished by the
-- reader) says something a `{"kind":"unresolved"}` does not.
-- A generator's `yield` (`yielded`, plan 2026-11-08 N10) is no return: a call of the
-- method hands back the generator object, the method's own return beside it. Its value is
-- read by the one reader that asks what a generator yields (`method_yields`).
SELECT document_id,
       payload ->> 'method'                    AS method,
       (payload ->> 'ordinal')::INTEGER        AS ordinal,
       payload ->  'value'                     AS value,
       -- D00 §5 (fact schema 24, OI-532): the tests the return runs under within
       -- its own body, as `call_sites.guards`; NULL where under none and on the JVM.
       payload ->> 'guards'                    AS guards
FROM raw_facts WHERE kind = 'method_return'
  AND NOT coalesce((payload ->> 'yielded')::BOOLEAN, false)
  AND document_id IN (SELECT document_id FROM selected_documents);

-- D00 §5's `constant` (W4): a compile-time constant field and its value, from
-- JVMS 4.7.2's `ConstantValue`. Its stated consumer is topic and URL
-- resolution — `static final String TOPIC = "orders"` is how a great many real
-- listeners name their destination.
--
-- `value` stays JSON rather than being cast to text: the attribute admits a
-- String or a numeric, a consumer resolving an address needs the one and a
-- consumer reading a port needs the other, and flattening here would put a
-- re-parse between them and the class file.
CREATE OR REPLACE VIEW constants AS
SELECT document_id,
       payload ->> 'symbol' AS symbol,
       payload ->  'value'  AS value
FROM raw_facts WHERE kind = 'constant'
  AND document_id IN (SELECT document_id FROM selected_documents);

-- Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
-- alone left labelled duplicates; this is where a losing copy stops
-- contributing rows, which is the difference between G-62 fixed and G-62
-- renamed.
CREATE OR REPLACE VIEW field_writes AS
-- D00 §5's field_write: an instance method assigning parameter N straight to
-- field F, direct traces only, with `written_by` naming the method that did it.
-- Two consumers: the field resolution ladder (2F) and — since 2026-10-18 — the
-- walk's sixth edge, `written_by` in `value_edges.sql`.
--
-- `written_by` is NULL for a fact written before the extractor carried it, and
-- for a hand-authored or third-party fact file that omits it. The edge skips
-- such a row (a write whose method nobody named cannot be crossed); the 2F
-- ladder never read it and is unaffected.
SELECT document_id,
       payload ->> 'field'                     AS field,
       (payload ->> 'from_parameter')::INTEGER AS from_parameter,
       -- The CONSTANT a field was written from, as an argument-grammar entry (`OI-138`
       -- cause 2), or since 2026-10-26 the CALL whose result it was written from
       -- (`unresolved` with a `source` in the writer's frame). NULL for a write from a
       -- parameter, and exactly one of the two is ever set. Kept as JSON text rather
       -- than split into kind and value: it is the same grammar `call_sites.arguments`
       -- carries, and the walk reads it with the same reader, so a second spelling here
       -- would be a second thing to keep in step.
       payload -> 'value'                      AS value,
       payload ->> 'written_by'                AS written_by,
       -- D00 §5 (fact schema 23, OI-508, OI-509): the undecided tests the write runs under
       -- within its own body, as `call_sites.guards`; NULL where under none and on the JVM.
       payload ->> 'guards'                    AS guards,
       -- D00 §5 (fact schema 25, ruling R10 of 2026-11-25): a star import of the name's module
       -- can replace the name; NULL where none can and on the JVM.
       (payload ->> 'replaceable')::BOOLEAN    AS replaceable
FROM raw_facts WHERE kind = 'field_write'
  AND document_id IN (SELECT document_id FROM selected_documents);

-- F8 §9.4 (W37): the two ALTERNATE ORDERINGS, which are the only index DuckDB
-- over Parquet has.
--
-- There are no B-trees here. The levers are sort order and the zone maps that
-- come with it: a row group carries the min and max of each column, so a query
-- filtering on a column the file is SORTED by can skip whole groups. `call_edges`
-- ships caller-major, and traversal needs both directions.
--
-- **The skipping buys nothing at today's sizes, and that is stated rather than
-- implied.** DuckDB writes one row group per 122,880 rows; `mall-admin`'s
-- `call_edges` is 24,591, so every parquet the export writes is a SINGLE group
-- and there is nothing to skip — measured, the min/max statistics are identical
-- between the two files because each group spans all rows, and a point lookup on
-- `callee` costs the same against either. What the second file gives today is a
-- second ORDER, which a reader scanning it or a tool merging it can use; the
-- group skipping begins at roughly five times the largest corpus here.
--
-- **Views, not tables**: the rows are `call_edges`' own and `roots`' own, so a
-- second TABLE would be a second copy that could fall out of step. What ships
-- is a second PARQUET of the same rows in a different order, which is exactly
-- the artifact the zone maps live in. The bundle pays one extra file per view
-- for it, and the export ratchet requires every schema object to have an
-- export query, so a view added here cannot quietly fail to travel.
--
-- The index bundle answers "who calls X" too (F8 §9.3's `callers.ndjson`), and
-- these are not that: an NDJSON lookup serves an agent grepping a file, and a
-- sorted parquet serves a query engine reading the dataset. Two audiences, two
-- artifacts, one set of rows.
CREATE OR REPLACE VIEW call_edges_by_callee AS
SELECT * FROM call_edges ORDER BY callee, caller, ordinal, target;

-- `roots` addressable by the WIRE ADDRESS rather than by the handler, which is
-- the order the table itself ships in. A person names a route and a query
-- engine filtering on `path` against a handler-sorted file reads every row.
CREATE OR REPLACE VIEW roots_by_address AS
SELECT * FROM roots ORDER BY protocol, method, path, handler, root_kind;

-- Which conditional bean a piece of code belongs to — the ONE rule for it (spec
-- 2026-10-22-conditional-beans, decision 3; Task 5 ruling 1), read by `endpoint_conditions`,
-- by `candidate_presence` and by the documents, so no reader carries a copy of it. A symbol's
-- bean is that symbol itself where the conditions pass wrote rows for it (a lambda body a
-- factory method creates), and otherwise its owner class (`enclosing`). Only symbols whose
-- bean has rows in `bean_conditions` are here: a symbol absent from this view belongs to no
-- conditional bean. A view, so it is never stale against the two it reads.
--
-- **Two equi-joins, never one `OR` join** (GUIDELINES §8.7): a join on `bean = symbol OR
-- (bean = enclosing AND NOT EXISTS …)` cannot be hashed and plans a nested loop — measured
-- at review, 11 s for 20,000 endpoint rows against 12,000 condition rows, against 5 ms for
-- the same rows this way. Each symbol is matched once: to itself where it is a bean, else
-- (an anti-join on the beans) to its owner class.
CREATE OR REPLACE VIEW symbol_beans AS
WITH beans AS (SELECT DISTINCT bean FROM bean_conditions)
SELECT DISTINCT s.symbol, own.bean
FROM symbols s JOIN beans own ON own.bean = s.symbol
UNION ALL
SELECT DISTINCT s.symbol, owner.bean
FROM symbols s
JOIN beans owner ON owner.bean = s.enclosing
LEFT JOIN beans own ON own.bean = s.symbol
WHERE own.bean IS NULL;

-- The conditions an endpoint row carries, read through the bean its code lives in (spec
-- 2026-10-22-conditional-beans, decision 3): a VIEW, so no row copies them, and kept under
-- PR #61's name and columns — `caller`, `via`, `bean_kind` and `bean` appended, in that order — so
-- the documents, the system tier (which federates it by name) and the bundle read what they
-- read before, now for rows of every direction. A row's code is its handler, or its caller
-- where it has no handler (an outbound call); its bean is `symbol_beans`' answer for that
-- symbol. `via` tells two routes of one bean apart: two
-- mutually exclusive factories are two routes, each holding somewhere, and whether the row
-- EXISTS in an environment is `bean_presence`'s answer (OR across routes), never "every row
-- here holds". Condition-less route rows (`kind` NULL) are no condition and are left out.
-- Last in this file because a view binds at creation, and `symbols` is defined above.
--
-- **The bean is the code's own where the code is a bean, and otherwise the class SERVING
-- the row** (ruling 8 of the 2026-10-30 object-identity design, fix round 1) — not
-- `symbol_beans`' owner class. Spring reads a bean's conditions off the class it registers,
-- and `@Conditional` is not `@Inherited`: a mapping `OrderController` inherits runs
-- `CrudController`'s method, so reading the handler's enclosing class gave that row the
-- base's conditions (none, or the wrong ones) and never `OrderController`'s. `served_by` is
-- that class; NULL from an engine composing none, which falls back to the enclosing class
-- exactly as `symbol_beans` reads it. Two equi-joins, never one `OR` join, for the reason
-- `symbol_beans` gives (§8.7): the own-symbol arm, then the serving-class arm anti-joined
-- against it.
CREATE OR REPLACE VIEW endpoint_conditions AS
WITH beans AS (SELECT DISTINCT bean FROM bean_conditions),
endpoint_beans AS (
    SELECT e.protocol, e.direction, e.method, e.path, e.handler, e.caller, own.bean
    FROM endpoints e
    JOIN beans own ON own.bean = coalesce(e.handler, e.caller)
    UNION ALL
    SELECT e.protocol, e.direction, e.method, e.path, e.handler, e.caller, served.bean
    FROM endpoints e
    LEFT JOIN symbols s ON s.symbol = coalesce(e.handler, e.caller)
    JOIN beans served ON served.bean = coalesce(e.served_by, s.enclosing)
    LEFT JOIN beans own ON own.bean = coalesce(e.handler, e.caller)
    WHERE own.bean IS NULL
)
SELECT DISTINCT e.protocol, e.direction, e.method, e.path, e.handler, b.kind, b.expression,
       b.environment, b.holds, b.resolution, b.evidence, e.caller, b.via, b.bean_kind, e.bean
FROM endpoint_beans e
JOIN bean_conditions b ON b.bean = e.bean
WHERE b.kind IS NOT NULL;

-- Where each conditional bean EXISTS, per environment (ruled 2026-10-22): a class exists
-- wherever ANY of its registration routes registers it — OR across routes, AND across one
-- route's conditions — because each scan, import or factory registers its own definition.
-- A route is a bean's rows under one `via` (NULL for the scanned class). A route holds
-- where every condition of it holds, fails where any fails, and is `unresolved` otherwise;
-- a condition-less bean route holds everywhere and a plain `new` is `unresolved`. The bean
-- holds where any route holds, fails where every route fails, and is `unresolved` otherwise,
-- its evidence then naming what left each open route open: a plain `new`, a configured
-- value this analysis does not know (a placeholder nothing fills), a composed profile
-- expression, a condition it does not evaluate, or a bean-presence verdict left open.
--
-- `resolution` says how firmly (spec §2c): a bean-presence verdict is `partial`, decided
-- from the module's own beans only, and a verdict resting on one is `partial` too —
-- `unresolved` > `partial` > `resolved`, by what DECIDES the outcome. A route that fails is
-- `resolved` when a `resolved` row fails it and `partial` when only `partial` rows do; one
-- that holds is `partial` when any of its rows is. The bean holds `resolved` when a
-- `resolved` route holds — a `partial` route beside it decides nothing — and `partial` when
-- only `partial` routes hold; it fails `partial` when any failing route is `partial`. A
-- `partial` verdict's evidence is the reason its `partial` rows give.
CREATE OR REPLACE VIEW bean_presence AS
WITH reasons AS (
    SELECT *,
           CASE WHEN holds <> 'unresolved' THEN NULL
                WHEN evidence <> 'compiler' THEN evidence
                WHEN kind = 'property' THEN 'the configured value is unknown here: '
                     || expression || ' reads a placeholder nothing fills'
                WHEN kind = 'profile' THEN 'a composed profile expression, not evaluated: '
                     || expression
                ELSE 'a condition this analysis does not evaluate: ' || coalesce(expression, '')
           END AS reason
    FROM bean_conditions
),
routes AS (
    SELECT bean, coalesce(via, '') AS route, environment,
           CASE WHEN bool_or(holds = 'false') THEN 'false'
                WHEN bool_and(holds = 'true') THEN 'true'
                ELSE 'unresolved' END AS holds,
           CASE WHEN bool_or(holds = 'false' AND resolution = 'resolved') THEN 'resolved'
                WHEN bool_or(holds = 'false') THEN 'partial'
                WHEN bool_and(holds = 'true') AND bool_and(resolution = 'resolved')
                     THEN 'resolved'
                WHEN bool_and(holds = 'true') THEN 'partial'
                ELSE 'unresolved' END AS resolution,
           string_agg(DISTINCT reason, '; ' ORDER BY reason) AS reason,
           string_agg(DISTINCT evidence, '; ' ORDER BY evidence)
               FILTER (WHERE resolution = 'partial') AS hedge
    FROM reasons
    GROUP BY bean, coalesce(via, ''), environment
)
SELECT bean, environment,
       CASE WHEN bool_or(holds = 'true') THEN 'true'
            WHEN bool_and(holds = 'false') THEN 'false'
            ELSE 'unresolved' END AS holds,
       CASE WHEN bool_or(holds = 'true' AND resolution = 'resolved') THEN 'resolved'
            WHEN bool_or(holds = 'true') THEN 'partial'
            WHEN bool_and(holds = 'false') AND bool_and(resolution = 'resolved') THEN 'resolved'
            WHEN bool_and(holds = 'false') THEN 'partial'
            ELSE 'unresolved' END AS resolution,
       CASE WHEN bool_or(holds = 'true' AND resolution = 'resolved') THEN 'compiler'
            WHEN bool_or(holds = 'true')
                 THEN string_agg(DISTINCT hedge, '; ' ORDER BY hedge) FILTER (WHERE holds = 'true')
            WHEN bool_and(holds = 'false') AND bool_and(resolution = 'resolved') THEN 'compiler'
            WHEN bool_and(holds = 'false')
                 THEN string_agg(DISTINCT hedge, '; ' ORDER BY hedge)
                          FILTER (WHERE resolution = 'partial')
            ELSE string_agg(DISTINCT reason, '; ' ORDER BY reason)
                     FILTER (WHERE holds = 'unresolved')
            END AS evidence
FROM routes
GROUP BY bean, environment;

-- Which candidates of a call site exist in each environment (spec 2026-10-22-conditional-beans
-- §3, second bullet; Task 5 ruling 3; Task 7b fix ruling 1): the per-site, per-environment
-- answer as rows, so a machine reads it without re-implementing the join. Read, never
-- written: `call_edges` and its resolutions are unchanged (spec §4), and every candidate is
-- here — none dropped in any environment. A site is listed where a NARROWED candidate's bean
-- is conditional (`symbol_beans`), or where an INTERFACE bean's framework-generated
-- implementation answers it — an `interface` call naming a type the interface is assignable
-- to (`interface_beans`), whatever the site's resolution. Then every candidate of it is
-- listed: a body with a conditional bean with its bean's `bean_presence` verdict, resolution
-- and evidence; a body with none with `bean` NULL holding `true` (`resolved`) in every
-- environment; a framework-generated implementation with `callee` NULL and `bean` the
-- interface, its `bean_presence` verdict where it is conditional and `true` everywhere where
-- it is not. A site with none of these has no rows, and its trace renders as it always did.
-- The environments are the module's: those the conditions pass wrote, or (a module whose
-- only interface beans are unconditional) `resolved_config`'s, else `default`, as the pass
-- has them.
--
-- Equi-joins only, for the reason `symbol_beans` gives (§8.7): one hash join per step, and
-- the unconditional arms cross joins against the handful of environments.
CREATE OR REPLACE VIEW candidate_presence AS
WITH edges AS (
    SELECT DISTINCT c.caller, c.ordinal, c.callee, c.resolution, m.bean
    FROM call_edges c
    LEFT JOIN symbol_beans m ON m.symbol = c.callee
    WHERE c.callee IS NOT NULL
),
proxied AS (
    SELECT DISTINCT c.caller, c.ordinal, i.bean
    FROM call_edges c
    JOIN interface_beans i ON i.type = split_part(c.target, '#', 1) || '#'
    WHERE c.invoke_kind = 'interface'
),
sites AS (
    SELECT DISTINCT caller, ordinal FROM edges WHERE resolution = 'narrowed' AND bean IS NOT NULL
    UNION
    SELECT DISTINCT caller, ordinal FROM proxied
),
listed AS (
    SELECT e.caller, e.ordinal, e.callee, e.bean FROM edges e
    JOIN sites s ON s.caller = e.caller AND s.ordinal = e.ordinal
),
conditional AS (SELECT DISTINCT bean FROM bean_conditions),
environments AS (
    SELECT environment FROM bean_conditions
    UNION
    SELECT environment FROM resolved_config
    UNION
    SELECT 'default' AS environment
    WHERE NOT EXISTS (SELECT 1 FROM bean_conditions) AND NOT EXISTS (SELECT 1 FROM resolved_config)
)
SELECT l.caller, l.ordinal, l.callee, l.bean, p.environment, p.holds, p.resolution, p.evidence
FROM listed l JOIN bean_presence p ON p.bean = l.bean
UNION ALL
SELECT l.caller, l.ordinal, l.callee, NULL AS bean, e.environment, 'true' AS holds,
       'resolved' AS resolution, 'compiler' AS evidence
FROM listed l CROSS JOIN environments e
WHERE l.bean IS NULL
UNION ALL
SELECT x.caller, x.ordinal, NULL AS callee, x.bean, p.environment, p.holds, p.resolution,
       p.evidence
FROM proxied x JOIN bean_presence p ON p.bean = x.bean
UNION ALL
SELECT x.caller, x.ordinal, NULL AS callee, x.bean, e.environment, 'true' AS holds,
       'resolved' AS resolution, 'compiler' AS evidence
FROM proxied x
LEFT JOIN conditional k ON k.bean = x.bean
CROSS JOIN environments e
WHERE k.bean IS NULL;
