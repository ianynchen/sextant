CREATE TABLE IF NOT EXISTS raw_facts (
    kind        TEXT,
    document_id TEXT,
    payload     JSON
);

-- Pre-declared so the "endpoints" query always succeeds, even when every
-- catalog is skipped by capability gating and derive_endpoints.sql never
-- runs (D02 §2, M04): a weaker scanner must degrade visibly via
-- skipped_catalogs, not crash. derive_endpoints.sql still replaces this
-- table whole via CREATE OR REPLACE TABLE whenever at least one catalog runs.
CREATE TABLE IF NOT EXISTS endpoints (
    -- This row's identity for one resolve (follow-the-object, Ruling 7): minted
    -- by the INSERT that writes the row, one above the highest id already in
    -- the table, in a fixed order, so a second resolve of the same facts mints
    -- the same ids. Never a DEFAULT or sequence: a migrated workspace gets a
    -- column added with its TYPE only, so the id must come from the writer.
    -- It names nothing outside the run, so the export leaves it out.
    row_id            BIGINT,
    protocol          TEXT,
    direction         TEXT,
    method            TEXT,
    path              TEXT,
    handler           TEXT,
    handler_signature JSON,
    -- The client-side method symbol (D01 §3, amended this phase): an
    -- outbound row carries `caller` with `handler` NULL; a `both` row keeps
    -- both. `peer` is the declared target hint — a service name or a literal
    -- authority — that the system tier later resolves to a participant; NULL
    -- where the base address lives in builder code the annotations never see.
    caller            TEXT,
    peer              TEXT,
    resolution        TEXT,
    evidence          TEXT,
    -- The id of the catalog that derived this row (2E-prep design §1a):
    -- provenance for rule scoping, never part of wire identity, never
    -- compared across services.
    catalog_id        TEXT,
    request_shape     TEXT,
    response_shape    TEXT,
    -- JSON arrays of MIME strings, or NULL where no declaration is
    -- derivable from any evidence source (2E design §4): carried data,
    -- never identity — dedup and merge never compare these two columns.
    consumes          TEXT,
    produces          TEXT,
    -- What is on this channel's wire, and how much the answer is worth (2G
    -- design §4, §5). Both are stamped by one late pass over every row
    -- (`resolve/passes/format.py`), never by a derivation: `format` is one of D00's
    -- format values or NULL, and `format_resolution` is the same resolution
    -- set every other column uses — `resolved` where declared evidence named
    -- the wire outright, `narrowed` where only a framework default or the
    -- payload's own type suggested it, `unresolved` where nothing did.
    -- As the ladder writes them, `format` is NULL exactly when
    -- `format_resolution` is `unresolved`, and **nothing breaks that pair
    -- today**. One statement used to: `merge_endpoints.sql` kept the
    -- surviving row's format while taking the WEAKER of the two halves'
    -- markers, so a merged row could read (`protobuf`, `unresolved`) — and
    -- that statement is gone with the merge (F5 §6.1, W27), because folding
    -- two directions into one row is a claim about the far end of a call.
    -- A reader should still treat `format_resolution` as the authority on
    -- trust and `format` as an answer worth showing beside it: that is what
    -- the two columns mean, whether or not any writer currently separates
    -- them.
    format            TEXT,
    format_resolution TEXT,
    -- The class that SERVES this row (ruling 8 of the 2026-10-30 object-identity
    -- design): the type whose prefix and gate an annotation-derived row was
    -- composed with — the handler's own class for an ordinary mapping, and the
    -- concrete subclass for a mapping it inherits without overriding, or for an
    -- inherited exposed member (`A-M15`), whose handler is declared in a base.
    -- The row exists where this class's bean does, so `endpoint_conditions` reads
    -- the bean here. NULL from an engine that composes no type with a row, which
    -- then falls back to the handler's (or caller's) enclosing class. Last, so a
    -- workspace migrated by adding columns has the same column order.
    served_by         TEXT,
    -- Two markers about the row's OWN address, read by the canonicaliser and the linker off
    -- the row they already hold (`closed_sets.PATH_KIND_PATTERN`, `ANY_METHOD`). `path_kind`
    -- is `pattern` where the path is a regular expression the framework matches rather than
    -- a template it serves, NULL otherwise: a pattern is never canonicalised and never
    -- linked by path. `method_kind` is `any` where the row serves every HTTP method, NULL
    -- otherwise; a NULL `method` WITHOUT it still means "nobody read the verb". Columns, not
    -- `endpoint_metadata` entries, because `system_endpoints` is the one list the linker
    -- reads and a side table would add a read per row. Last, as `served_by` was.
    path_kind         TEXT,
    method_kind       TEXT
);

-- Pre-declared for the same reason as `endpoints` above: a scanner too weak
-- to populate shapes must still answer the "shapes"/"shape_fields" query
-- with an empty result, not an error, and degrade visibly through
-- skipped_catalogs instead. Tasks 9-11 replace these whole via CREATE OR
-- REPLACE TABLE once shape derivation runs.
CREATE TABLE IF NOT EXISTS shapes (
    shape_id     TEXT,
    content_hash TEXT,
    open         BOOLEAN,
    -- Where the class file declaring this shape was read from (D00 §2's `origin_tier`),
    -- F4 §5.2 (W25). `module_output` for the module's own types; `dependency` for a type
    -- reached across the module edge — a reactor sibling or an opted-in library.
    --
    -- Carried because crossing that edge is what makes most shapes describable at all,
    -- and a reader deciding how much to trust a contract has to be able to see that its
    -- fields came from a neighbour's compiled output rather than from the module in
    -- front of them. NULL where the shape was never expanded, which is the same row
    -- `open` is already true on.
    origin_tier  TEXT
);

CREATE TABLE IF NOT EXISTS shape_fields (
    shape_id    TEXT,
    ordinal     INTEGER,
    wire_name   TEXT,
    -- The schema's own field number (protobuf) — NULL for a format with none
    -- (Avro) and for every bytecode-derived (annotation/reflection) shape,
    -- which never carries one at all (2G design §3, Task 5).
    field_number INTEGER,
    wire_type   TEXT,
    wire_format TEXT,
    required    BOOLEAN,
    nullable    BOOLEAN,
    resolution  TEXT,
    evidence    TEXT,
    tags        JSON,
    -- The recursive descriptor {wire_type, wire_format, nullable, shape_id?,
    -- item?} for a collection's element (array) or value (map) type — NULL
    -- for a scalar field. A single wire_type cannot distinguish
    -- List<String> from List<CustomerRef>; without item, DR-5 would match a
    -- caller sending an array of strings against a callee expecting an
    -- array of records (D01 §3 Contracts).
    item        JSON
);

-- Pre-declared for the same reason as `endpoints`/`shapes` above: M04 pass 2
-- (`resolve/rules/config.py`) must answer the "resolved_config" query with an
-- empty result, not an error, when no catalog declares a config_model or no
-- config file was read (2F design §2). `resolve_config` replaces it whole
-- via resolved_config_reset.sql + insert_resolved_config.sql once per
-- resolve — unconditionally, so an empty resolve still leaves an empty
-- table rather than a stale previous run's rows.
CREATE TABLE IF NOT EXISTS resolved_config (
    key               TEXT,
    value             TEXT,
    -- The file that won precedence for this key in this profile's layering
    -- (D02 §2i's config_model) — NULL only when the key was never declared
    -- for this environment at all, so no file ever won it (D01).
    source            TEXT,
    environment       TEXT,
    -- NULL where the value is read whole. One word of the general reason list
    -- (`values._REASONS`): `external` for a key the deployment sets or a remote import,
    -- `cycle` for a placeholder chain that loops. Beside a `value` on a `partial` row: the
    -- reason of the part that was not read.
    unresolved_reason TEXT,
    -- Text for a person that names the key and the place (`orders.url is not set`).
    -- The environment is a column of the row. NULL exactly when `unresolved_reason` is. No code branches on it.
    unresolved_detail TEXT,
    -- `resolved`: `value` is what the repository states. `partial`: `value` holds a named
    -- hole (`<not read>/login/`, `${KEY:-<default>}`) for a part that was not read, and the
    -- reason says why (ruled 2026-11-27, as an endpoint row with a hole in its path).
    -- `unresolved`: no `value`. Set by the insert from the two columns above.
    resolution        TEXT
);

-- Where a `resolved_config` row EXISTS when the write its value was read through runs under
-- a test of the code (ruled 2026-11-27; the role of `endpoint_existence` for a registered
-- row): `if USE_S3: AWS_ACCESS_KEY_ID = ...` gives the key that test. `key` and `environment`
-- name the row. `route` numbers the alternatives (AND within, OR across), `position` orders
-- the tests of one, outermost first, `via` is the method whose body holds the test,
-- `expression` is JSON `{test, holds, reads}` as in `endpoint_existence`. `holds` and
-- `resolution` are `unresolved`: the test is not evaluated, and `evidence` says so. A test
-- the code fixes is decided by the walk and gives no entry. Replaced whole per resolve.
CREATE TABLE IF NOT EXISTS config_existence (
    key         TEXT,
    environment TEXT,
    route       INTEGER,
    position    INTEGER,
    via         TEXT,
    kind        TEXT,
    expression  TEXT,
    holds       TEXT,
    resolution  TEXT,
    evidence    TEXT
);

-- The 2K hand-off ledger (2G design §6): one row per question a programmatic
-- pass could not answer and refused to guess at. Pre-declared empty for the
-- same reason `endpoints`/`shapes`/`resolved_config` above are — the
-- "open_questions" query must answer with an empty result, never an error,
-- on a run where no pass had anything to ask.
--
-- Replaced WHOLE per resolve through reset_open_questions.sql +
-- insert_open_questions.sql, and the reset runs once, in the pipeline, ahead
-- of every writer rather than inside one of them: MORE THAN ONE pass writes
-- here (the format ladder's `format_conflict`, the parse-binding pass's
-- `payload_binding`), so a reset owned by either would erase the other's
-- rows depending on which ran first.
--
-- Programmatic passes never READ this table (2G design §6): it is a hand-off
-- to 2K's enrichment seat, not an input, and a pass that read its own
-- unanswered questions back would be answering them.
CREATE TABLE IF NOT EXISTS open_questions (
    -- The endpoint's wire identity (D01 §3), carried rather than joined: the
    -- row is an artifact a human and 2K read, and a foreign key into a table
    -- that is rebuilt every resolve would name nothing outside this run.
    protocol   TEXT,
    method     TEXT,
    path       TEXT,
    -- One of the closed set `payload_binding`, `format_conflict`,
    -- `channel_destination`, `service_identity`, `environment_divergence`,
    -- `binder_protocol`, `unselected_binding`, `handler_protocol`,
    -- `registration_activation`, `self_exchange`, `routing_conflict`,
    -- `routing_depth`, `web_stack`, `prefix_not_measured`,
    -- `refused_registration`, `handler_pass_through`, `mount_prefix` and `not_read` - checked in
    -- `resolve/base/open_questions.py`, which
    -- owns the set (its `QUESTIONS`, with each kind's reason) and refuses
    -- anything outside it. This list is kept equal to that tuple.
    question   TEXT,
    -- The answers that were on the table, as a JSON array — each carrying
    -- what it would have made the format or payload type, where it was seen,
    -- and why no rung could choose it. Sorted by the pass that writes it, so
    -- two runs produce the same bytes (NFR-1).
    candidates JSON,
    -- The evidence TRAIL, in prose: which columns and configuration keys the
    -- pass actually read to reach the impasse. Deliberately NOT one of D00's
    -- closed evidence tiers — an unanswered question has no tier, and the
    -- reader of this table needs to know where to look, not how much to
    -- trust an answer nobody gave.
    evidence   TEXT,
    -- The endpoint row's own markers (`endpoints.path_kind`/`method_kind`, Vert.x spec §3a),
    -- carried with the identity they qualify by the pass that filed the question against
    -- that row: without them a question on a row serving every verb renders its NULL
    -- `method` as a verb nobody read, and a pattern path as an address. NULL on a question
    -- filed against no endpoint row, and on every row whose identity needs no marker. Not
    -- part of the question's identity (`domain/enrichment.question_identity`): they say
    -- what the identity's columns mean, not which row it is. Last, so a workspace migrated
    -- by adding columns has the same column order.
    method_kind TEXT,
    path_kind   TEXT
);

-- The first of the two NON-WIRE tables (2O design §4): work the framework
-- starts on a clock rather than on a request. It is its own table and not a
-- row in `endpoints` because `endpoints` is wire-true (user ruling) — a
-- scheduled method serves no protocol, no address and no direction, and a row
-- claiming any of the three would be an invented boundary.
--
-- Pre-declared empty for the same reason `endpoints`/`shapes`/
-- `resolved_config`/`open_questions` above are: the "scheduled_work" query
-- must answer with an empty result, never an error, on a module that
-- schedules nothing or a scan too weak to see it.
--
-- Replaced WHOLE per resolve through reset_scheduled_work.sql +
-- insert_scheduled_work.sql, and the reset runs once, in the pipeline, ahead
-- of every writer rather than inside the engine — `derive_endpoints`'s own
-- reason (`resolve/passes/endpoints.py`): 2O design §4a promises "Quartz: later
-- catalog, same table", so more than one catalog will write here and a reset
-- owned by the engine would leave only whichever ran last.
CREATE TABLE IF NOT EXISTS scheduled_work (
    -- The scheduled method's own symbol (D00 §5a), module coordinates
    -- included, exactly as the annotation's target names it. NULL where the
    -- schedule is declared but the code that runs when it fires is not
    -- reachable from the declaration (a Quartz trigger whose job was not
    -- found): the row is then not a root.
    handler    TEXT,
    -- Which KIND of schedule the declaration names, as the catalog's own
    -- `triggers` map spells it — `cron`, `fixedRate` or `fixedDelay` today.
    -- Catalog vocabulary rather than a D00 closed set: the framework owns the
    -- word, so it lives in the catalog file with every other framework name
    -- (D02's "there is no `if spring` anywhere in Sextant"). NULL where the
    -- kind is not in the code.
    trigger    TEXT,
    -- The trigger's own name where the framework gives one (a Quartz
    -- trigger's identity), part of the schedule's identity beside `handler`
    -- and `trigger` (Quartz design, ruling 5). EMPTY for `@Scheduled`, which
    -- gives none; NULL where the framework gives one and the code does not
    -- say what it is (or `untied` names it).
    name       TEXT,
    -- The trigger's declared expression, VERBATIM (2O design §4a) — the cron
    -- string, or the delay/rate as it was written. Never normalised, never
    -- evaluated: a `${...}` placeholder is preserved exactly as declared and
    -- `resolution` says `unresolved` beside it. NULL where the walk could not
    -- reach a literal; `expression_source` then says where it stopped.
    expression TEXT,
    -- The bare descriptor (D00 §5a) of the method or field the walk to the
    -- expression stopped at: a method in a jar has no module coordinates. Set
    -- only when `expression` is NULL.
    expression_source TEXT,
    -- D00's resolution set. `resolved` where the expression is the literal the
    -- framework will schedule on; `unresolved` where it is a property
    -- placeholder this analysis did not substitute (COVERAGE names the
    -- boundary); `partial` where part of the schedule is read and part is
    -- not; `narrowed` where it is one of several candidates.
    resolution TEXT,
    -- D00's evidence set. Always `compiler`: every column above is read off
    -- the class file — the annotation the compiler wrote there, or the calls
    -- of a schedule built in code (the `scheduled_chain` style's builder
    -- chains).
    evidence   TEXT,
    -- The id of the catalog that derived this row — provenance, exactly as
    -- `endpoints.catalog_id` is, and for the same reason: rule scoping, never
    -- identity.
    catalog_id TEXT,
    -- The parts of the row, by column name (`handler`, `name`, `expression`,
    -- in that order), that are NULL because the paths reaching this trigger
    -- disagree on them, not because the code states none: a helper two
    -- callers call with two names states both, and ties neither to the row
    -- (Quartz design, R20). NULL where no part is.
    untied     VARCHAR[],
    -- Why the framework REFUSES the call that schedules this job, as text ("trigger
    -- nightly is already bound to BJob"), read from what the catalog states the call does
    -- (spec 2026-11-02 rule 7, `hand_off_effects`) [ruled 2026-11-02 by the user]. NULL on
    -- every row the framework accepts. `resolution` keeps its meaning — how sure the read
    -- is — so a refused row keeps the resolution it was read at, and may be `partial`. A
    -- refused row's handler is NOT a root: the job never runs on this schedule.
    refused    TEXT
);

-- A scheduled job's placeholder expression, per environment (spec
-- 2026-10-23-configured-schedules §3b, option A): BESIDE `scheduled_work`, which
-- keeps one row per job and its `unresolved`, because the job's schedule is still
-- the deployment's. These rows are what the repository's own configuration says it
-- is, environment by environment. One row per (`scheduled_work` row whose
-- `expression` holds the config model's placeholder opener, environment of
-- `resolved_config`); a job with no placeholder has none, and with no resolved
-- environment the table is empty.
--
-- A derived TABLE rather than a view because the rule it applies — delimiters,
-- `:default`, relaxed key matching — is `resolve/rules/config.py::substitute`, in Python,
-- and a SQL copy of it would be a second placeholder rule. Replaced whole per resolve
-- through reset_resolved_schedules.sql + insert_resolved_schedules.sql, both run by
-- its one writing pass (`resolve/passes/resolved_schedules.py`), the `return_flows` pairing.
CREATE TABLE IF NOT EXISTS resolved_schedules (
    -- `scheduled_work.handler`, `.trigger`, `.name` and `.expression`, verbatim, so a reader
    -- joins straight back. `expression` is part of the job's identity, not decoration: a
    -- method carrying two schedules of one kind (`@Schedules`) is two `scheduled_work` rows
    -- that share the others, and only the expression says which job a value belongs to.
    handler           TEXT,
    trigger           TEXT,
    name              TEXT,
    expression        TEXT,
    -- One of `resolved_config`'s environments.
    environment       TEXT,
    -- Every key the substitution asked this environment's configuration for, in the
    -- order it asked, as a JSON array (the `participants.aliases` convention). What the
    -- redactor's KEY rule is applied to at every exit: a schedule is the value of the
    -- key that configures it, so a key naming a secret masks the value whole
    -- (`resolve/passes/resolved_schedules.py::redact_schedule_value`).
    keys              TEXT,
    -- The expression with every placeholder substituted from that environment's
    -- resolved configuration, or the annotation's own `:default` where none sets the
    -- key. NULL exactly when `unresolved_reason` is set.
    value             TEXT,
    -- One word of the general reason list (`values._REASONS`), from the lookup.
    unresolved_reason TEXT,
    -- Text for a person, from the same lookup. NULL exactly when `unresolved_reason` is.
    unresolved_detail TEXT
);

-- The second non-wire table (2O design §4b): which exceptions a module answers
-- and how. Its own table for the same reason `scheduled_work` is — an error
-- handler is not a boundary anyone can address, it is what happens INSIDE one
-- that already exists — and pre-declared empty for the same reason too.
--
-- Replaced WHOLE per resolve through reset_error_handlers.sql +
-- insert_error_handlers.sql, reset from the pipeline, exactly as above.
CREATE TABLE IF NOT EXISTS error_handlers (
    -- The handler method's own symbol (D00 §5a).
    handler       TEXT,
    -- The type that DECLARES the handler — an advice class, or the controller
    -- whose own handlers are scoped to itself (Spring's own rule, mirrored in
    -- `resolve/engines/error_advice/engine.py`).
    advice        TEXT,
    -- The class-level annotation that made `advice` a handler container, as
    -- the facts spell it. It is what tells the two containers apart, and the
    -- distinction is load-bearing: an advice class declaring NO scope
    -- attributes applies to every controller in the application, while a
    -- controller's own handler applies to that controller alone. A single
    -- NULL `scope` cannot say which of those two a row is.
    declared_by   TEXT,
    -- The advice's scope attributes, VERBATIM, as a JSON object holding only
    -- the keys the declaration actually wrote (`annotations`, `basePackages`,
    -- `assignableTypes` — whichever the catalog names and the declaration
    -- carries). NULL where the declaration writes none, which for an advice
    -- class means "every controller" and for a controller means "this one".
    scope         JSON,
    -- One exception type per row, as its own symbol. A handler naming three
    -- types is three rows: each is a distinct, separately answerable fact, and
    -- an array in one cell cannot be joined against anything.
    exception     TEXT,
    -- The status the declaration names, verbatim as the literal was read — an
    -- enum reference stays the symbol the facts carry. NULL where no
    -- `@ResponseStatus` was found on the handler or on the exception class,
    -- and NULL is an answer: a status computed inside a `ResponseEntity` body
    -- is a STATED BOUNDARY of this phase (2O design §4b), not a gap this
    -- column fills in.
    status        TEXT,
    -- The symbol of the type the handler returns, where the return type names
    -- one — NULL for a handler returning nothing, and NULL for one whose
    -- return type is a framework envelope the catalog declares no wrapper for.
    response_shape TEXT,
    -- D00's resolution and evidence sets, as `scheduled_work` above.
    resolution    TEXT,
    evidence      TEXT,
    catalog_id    TEXT
);

-- 2Q `G3`: the one link a value chain was missing, and the only one that
-- crosses a method boundary (D01 §3).
--
-- Within a method the chain is already complete — a `call_site` carries the
-- value id its call produced (`result`) and every argument carries the
-- `source` id of the call that produced it — so
-- `OmsOrderService#list -> CommonPage#restPage -> CommonResult#success` is
-- three facts today. What nothing said is where the FIRST of those values came
-- from: the caller knows `OmsOrderService#list` produced value 7, and not that
-- 7 is whatever `OmsOrderServiceImpl#list` hands back. One row here is exactly
-- that sentence.
--
-- **Derived, never a fact.** Every column is read off `call_sites`,
-- `method_returns` and the type hierarchy the symbol facts carry; nothing is
-- inferred from a name and nothing is evaluated. It is a table rather than a
-- view because the join is arithmetic (a SHA-256 of the callee's JVM
-- descriptor) and a bounded hierarchy walk, neither of which belongs in SQL.
--
-- **Absence is the third-party boundary, and it is the common case.** A call
-- whose callee this workspace never scanned — a MyBatis mapper, a Spring Data
-- repository, a JDBC driver, anything in the JDK — contributes NO row, because
-- the trace stops there by ruling and a row would claim a body we cannot read.
-- Measured on `macrozheng/mall`'s `mall-admin`: 1,411 of 2,065 value-producing
-- call sites are exactly that.
CREATE TABLE IF NOT EXISTS return_flows (
    -- The method containing the call site, module-prefixed exactly as
    -- `call_sites.caller` spells it (D00 §5a).
    caller         TEXT,
    -- The call site's own control-flow position within `caller` — `caller`
    -- plus `ordinal` is the site's identity, the same pair `call_sites` uses.
    ordinal        INTEGER,
    -- The value id, IN THE CALLER, that this call produced: `call_sites.result`
    -- verbatim. It is what an argument of a later call in the same method
    -- carries as its `source`, which is what makes the chain continue.
    result         INTEGER,
    -- The method whose return this row carries, module-prefixed like `caller`
    -- and like `method_returns.method`. It is the DECLARED callee for a call
    -- the JVM dispatches exactly, and an implementation of it where the JVM
    -- dispatches virtually.
    callee         TEXT,
    -- Which of `callee`'s return instructions this row is —
    -- `method_returns.ordinal` verbatim. A method with two `return` statements
    -- contributes two rows: two possible answers and no single one, exactly as
    -- the fact kind models it. Collapsing them would state a fact about code
    -- that may never run.
    return_ordinal INTEGER,
    -- What `callee` hands back at that return, as D00 §5's argument grammar
    -- wrote it — verbatim JSON, carried rather than flattened. A `source` in
    -- here is a value id in the CALLEE, so a reader that wants the next hop
    -- joins it against that callee's own `call_sites`, never against the
    -- caller's: D00 §5's value ids are meaningless across methods, and this
    -- table is the only thing licensed to cross that line.
    value          JSON,
    -- D00 §4's resolution set, describing the SITE rather than this candidate
    -- (D01 §3's dispatch rule: the tier lives on the site and does not rank
    -- candidates against one another). `resolved` where exactly one method can
    -- run — a static or special call, or a virtual one with a single
    -- candidate; `narrowed` where several can, every one of them listed and
    -- none picked.
    resolution     TEXT,
    -- D00 §4's evidence set. Always `compiler`: the call site, the return, the
    -- descriptors and the hierarchy are all what the compiler wrote into the
    -- class files.
    evidence       TEXT
);

-- 2Q `I1`: the set a trace starts FROM (D01 §3). One row per (method, kind,
-- wire address).
--
-- D00 §4 has documented a `root_kind` set since the fact schema was written
-- and nothing produced it, which is why the two non-wire tables above carry
-- the note that they "feed no root set" — an inbound row and a scheduled row
-- were equally the start of some work and only one of them was ever traced
-- from. This table is that set, made real, and it is what lets a traversal
-- take a ROOT rather than an endpoint handler: the same walk runs from work
-- the framework starts on a clock as from work a request starts, because
-- nothing in it branches on the kind.
--
-- **It carries no trust columns, deliberately.** A row says one thing — this
-- method is where a trace of this kind begins — and every claim underneath it
-- (which address is served, which schedule declares it, how well either
-- resolved) already lives on the row that named the handler. Copying a
-- `resolution` or an `evidence` here would put one claim in two places with
-- nothing keeping the two equal, which is the rule D01 §6 states as "no fact
-- that was merely copied".
--
-- **One ROOT per (handler, kind); one ROW per address that reaches it**
-- (2Q close, defect 1). A method serving three paths is still one root — the
-- walk that runs from it is the same walk whichever address invoked it, and
-- `roots_of` collapses these rows back to one `Root` carrying all of them, so
-- the traversal sees one root and produces one trace. The rows are per address
-- because the address is the only name a READER has for a trace: a document
-- naming a trace by its handler descriptor alone can be searched for
-- `GET /order/list` and answer nothing, which is what shipped and what this
-- column set closes. A root nothing addresses — a scheduled job — is one row
-- with all three NULL, which is an honest absence rather than an invented
-- label.
--
-- **The wire columns are carried, not the trust columns.** `protocol`,
-- `method` and `path` say WHICH address reaches this root; `resolution` and
-- `evidence` would say how well the row that named it resolved, and every such
-- claim already lives on the `endpoints` row, with nothing keeping two copies
-- equal (D01 §6's "no fact that was merely copied"). The distinction is that
-- an address is this row's own identity while a trust column is a judgement
-- about a different row — and both halves are written by ONE pass from ONE
-- read of `endpoints`, replaced whole, so the addresses cannot drift from the
-- rows they came from within a workspace.
--
-- Replaced WHOLE per resolve through reset_roots.sql + insert_roots.sql, and
-- BOTH run from the one pass that writes here — the return_flows discipline
-- rather than the scheduled_work one, because there is exactly one writer.
-- Pre-declared empty like every table above it, so the "roots" query answers
-- with an empty result rather than an error on a module that exposes nothing.
CREATE TABLE IF NOT EXISTS roots (
    -- The method a trace starts at, module-prefixed exactly as the row that
    -- named it spells it (D00 §5a) — `endpoints.handler` or
    -- `scheduled_work.handler`, verbatim, so a reader joins straight back.
    handler   TEXT,
    -- D00 §4's root_kind. `inbound_endpoint` where a row the module EXPOSES
    -- named this handler; `scheduled` where a declaration hands it to a clock.
    -- `entry_point` where a catalog declaring `root_kind: entry_point` read a
    -- command (D02 §2's `fluent`, design 2026-11-06-reading-decorators §5):
    -- that engine writes the row, with no wire address, `path` the command.
    root_kind TEXT,
    -- The wire address that reaches this root, carried from the `endpoints`
    -- row that named the handler, column for column and unformatted: the
    -- renderer composes `GET /order/list` from these three with the SAME
    -- function it composes the `## Inbound endpoints` table with, so the two
    -- sections cannot spell one address two ways, and a `path` still passes
    -- the render exit's redactor rather than arriving pre-composed past it.
    --
    -- **All three NULL is the answer for a root nothing addresses** — a
    -- scheduled job is started by a clock, and inventing `(unresolved)` or a
    -- label for it would report a gap where there is none.
    protocol  TEXT,
    method    TEXT,
    path      TEXT,
    -- The `endpoints` row's own markers for that address (`path_kind`, `method_kind`,
    -- Vert.x spec §3a), carried with it for the reason the address is: they are part of
    -- what the three columns above MEAN — a NULL `method` beside `any` serves every verb,
    -- beside NULL nobody read it — so the renderer spells the root's address the way the
    -- endpoint table does. NULL for a scheduled root, as its address is. Last, as on
    -- `endpoints`.
    method_kind TEXT,
    path_kind   TEXT
);

-- F8 §9.4 (W37): what each root REACHES, materialised.
--
-- **The trace walk already computes this and throws it away.** `query/trace.py`
-- walks every root on every render and hands the renderer a tree; nothing keeps
-- the reachability, so "what does changing this method affect" is a walk over
-- the whole graph per question. This is that walk's own answer, written down —
-- and written by the same function, so the table and a rendered trace cannot
-- disagree about what is reachable.
--
-- One row per (root, symbol): the walk expands a method ONCE per trace, so the
-- depth here is the depth it was expanded at, and a method reached again by
-- another route is the `revisited` step that carries no subtree. Recording
-- every route instead would be the exponential tree D01 gives as its reason for
-- not storing traces at all.
CREATE TABLE IF NOT EXISTS reachability (
    -- The root the walk started from — `roots.handler`, verbatim, so a reader
    -- joins straight back to the address that reaches it.
    root     TEXT,
    -- A symbol the walk reached. The CALLEE where a body was read, and the
    -- call TARGET where none was: a terminal is a thing the root reaches, and
    -- omitting it would make a root that only calls a library look like a root
    -- that calls nothing.
    symbol   TEXT,
    -- Edges from the root, so a root's own body is depth 0 and what it calls
    -- is depth 1.
    depth    INTEGER,
    -- Whether the walk STOPPED here: no body was read, so this is where the
    -- work leaves the module. `terminal_kind` on the edge says what KIND of
    -- thing it stopped at; this says only that it did.
    terminal BOOLEAN
);

-- 2Q `G4`: the call graph a trace walks (D01 §3's Edges). One row per (call
-- site, candidate callee), and one row for a call site whose callee's body this
-- workspace never read — because THAT is the terminal, and a trace that
-- reported nothing there would be indistinguishable from a call nobody made.
--
-- **`return_flows` is the value chain; this is the control one, and the second
-- is the larger.** A return flow exists only where a call produced a value, so
-- a method that hands nothing back — a write, a publish, a delete — contributes
-- no row there at all. A trace has to see those: they are frequently the whole
-- point of the work.
--
-- **Which method a site can run is answered once**, in
-- `resolve/base/dispatch.py`, and both this table and `return_flows` read it. M04 §4
-- designs a third answer that is not built; the open register carries that as a
-- known future disagreement rather than this table quietly minting a second one.
--
-- Replaced WHOLE per resolve through reset_call_edges.sql +
-- insert_call_edges.sql, both run from the one pass that writes here — the
-- return_flows discipline. Pre-declared empty like every table above it.
-- JVMS 5.4.3.3's two halves, computed in ONE pass and never cached (F3 §4.2).
--
-- **Why two tables and not one.** Storing RESOLUTIONS rather than only ancestors is
-- required, not a convenience: a reader holding a flat ancestor list cannot tell which
-- ancestor answered, and the answer depends on a search order the list does not carry.
-- `type_hierarchy` says what the shape is; `method_resolution` says what the shape
-- ANSWERED, per method actually called.
--
-- **5.4.3.4's maximal-specificity rule is NOT implemented**, and saying so is the point
-- of a stated reason. Where two unrelated interfaces both declare a signature the walk
-- takes the first in the class file's own `interfaces` order; the JVM's answer is that
-- two maximally-specific non-abstract candidates are an `IncompatibleClassChangeError`,
-- i.e. there is no single body to name. No corpus measured so far contains the shape.
-- An earlier draft of this comment cited 5.4.3.4 as a REASON for the two tables, which
-- claimed an implementation that does not exist.
--
-- Both are replaced whole per resolve, like `call_edges` and `return_flows`, from the
-- same pass that writes those — the one place "which method can this site run" is
-- answered.
--
-- ---------------------------------------------------------------------------------------
--
-- NOT DECLARED HERE, AND DOCUMENTED HERE SO THE OMISSION IS DELIBERATE: `channel_bindings`
-- (spec 2026-09-21 §3b), the channel edge as data, is a TEMP table
-- (`reset_channel_bindings.sql`), like `route_requirements` and `endpoint_candidates`:
-- working state of one resolve, never a bundle table, left out of `schema_objects` by
-- name.
--
--     channel_bindings(channel TEXT, role TEXT, symbol TEXT, protocol TEXT,
--                      direction TEXT, destination TEXT, catalog_id TEXT, resolution TEXT)
--
-- `channel` is the in-process channel's name; `role` is one of `fed_by` (an adapter or
-- flow that feeds the channel — `symbol` the constructing method, `protocol` and
-- `destination` the wire behind it), `read_by` (a handler whose annotation names the
-- channel — `symbol` the handler, `protocol`/`destination` NULL: a reader knows nothing
-- about the wire) and `sends_to` (a handler's OUTPUT channel — a link a flow captures
-- after its handler; written by fluent, read by nothing yet, and the slot for a gateway
-- or a direct send); `direction` is the direction the edge means for the endpoint row it
-- may become; `resolution` is role-dependent (D01 §3): the channel NAME's on `read_by` —
-- a name spelled as a configuration placeholder is resolved before it is written, and
-- one configuration never answered stays as written, `unresolved`, and can join nothing —
-- and the WIRE's on `fed_by`, the edge standing in for the row the chain would have
-- written. `resolve/passes/channel_bindings.py` joins `fed_by` to
-- `read_by` on `channel` once per resolve and mints one `endpoints` row per pair (and
-- one with `handler` NULL for a feeder nobody reads); `config_join.gaps` files a
-- `channel_destination` question only for a channel no `fed_by` row names.
--
-- ---------------------------------------------------------------------------------------
--
-- F5 §6.2 (W29). What an outbound call carries BESIDE its address and payload: an HTTP
-- header or query parameter, a Kafka record header or partition key, an AMQP routing key,
-- a JMS property, an SQS message attribute, a Pub/Sub attribute. It is what makes an
-- outbound row identifiable — two calls to one path with different headers are two calls.
-- And, since spec 2026-09-19 §5, what an INBOUND endpoint's framework demands of a
-- request beside its address — the same columns, `caller` the handler, `requirement`
-- stating what is enforced.
--
-- **A side table, not columns on `endpoints`**, for the reason `scheduled_work` is its own
-- table: the count is unbounded and per-entry. One row per entry, each carrying its OWN
-- resolution and evidence, so a header whose value could not be read is visibly
-- unresolved rather than absent — which is the difference between "this call sends no
-- Authorization header" and "it sends one we could not read".
-- A bean that exists in some environments only (spec 2026-10-22-conditional-beans §2, §2a;
-- the general rule spec 2026-10-21-conditional-controllers was a case of): the CONDITION
-- Spring evaluates when it registers a bean, stated as a fact about the BEAN — structured
-- for a machine, one row per (bean, registration route, condition, environment the module
-- resolves) — and never deciding whether any row derived from it exists. `bean` is the
-- class whose code runs, spelled as `symbols.symbol` spells a type (the spelling
-- `symbols.enclosing` uses, which is how every derived row finds it); `bean_kind` is `class`
-- (a condition on a scanned class), `factory` (on the `@Bean` method that constructs and
-- returns it), `configuration` (on that method's configuration class) or `proxy` (on an
-- INTERFACE the framework registers and implements at run time, CP-46 — the bean is the
-- interface); `via` is that method, NULL for `class` and `proxy` — except on an inherited
-- body's rows, copies of each heir's that keep its `bean_kind` with `via` the heir's own or the
-- heir class (D01; `inherited` marks only a body no bean runs). `kind`, `expression` and
-- `holds` are the conditions pass's encoding (CP-42, CP-43, CP-44): `profile`, `property`,
-- `presence` (a bean-presence condition judged from the module's own beans, `resolution =
-- partial` with the reason in `evidence`, spec §2c) or `other`, the expression JSON typed per
-- kind, and the framework's own verdict for that environment or `unresolved`. A route with
-- NO condition — an unconditional scan or factory of a class that also has a conditional
-- route, or a plain `new` of it outside any factory (`bean_kind = constructed`) — is one row
-- per environment with `kind` NULL: `true`, or `unresolved` for a plain `new`. Written only
-- for a class with at least one conditional route. Replaced whole per resolve, as
-- `endpoint_metadata` is.
CREATE TABLE IF NOT EXISTS bean_conditions (
    bean        TEXT,
    bean_kind   TEXT,
    via         TEXT,
    kind        TEXT,
    expression  TEXT,
    environment TEXT,
    holds       TEXT,
    resolution  TEXT,
    evidence    TEXT
);

-- Every INTERFACE the framework registers as a bean and implements at run time (CP-46; the
-- bean model's `interface_registrations`), conditional or not, one row per type it is
-- assignable to — itself and every supertype `type_hierarchy` reaches, bare. Written by the
-- conditions pass beside `bean_conditions` and replaced whole with it; read by
-- `candidate_presence`, where a call naming one of those types is answered by the
-- framework's implementation too.
CREATE TABLE IF NOT EXISTS interface_beans (
    bean TEXT,
    type TEXT
);

-- Where an endpoint row EXISTS when the calls that register it run only under tests this
-- analysis does not decide (OI-368, plan 2026-11-08-python-fastapi-inbound Task 10b, approved
-- by the user 2026-11-09; the ruling of 2026-10-23, "deployment decides what it can set"): one
-- row per (endpoint row, alternative, test, environment the module resolves). Keyed by the ROW,
-- not by a bean as `bean_conditions` is: a route, include or mount is made by a call, and one
-- handler served through a conditional include and an unconditional one exists differently at
-- each address. `row_id` is bound when the entry is written and followed as
-- `endpoint_metadata`'s is (`follow_endpoint_rows.sql`); the identity columns beside it are
-- what a reader outside the run joins on. `route` numbers the alternatives: the row exists
-- where every test of one alternative goes its way (AND within, OR across). `position` orders
-- the tests of one alternative, outermost first (a caller's before its callee's, an include's
-- before the routes under it). `via` is the method whose body holds the test. `kind` is
-- `test`; `expression` is JSON `{test, holds, reads}` — the test as the code writes it, the arm the registration is in, the names it
-- reads (`call_site.guards`, D00 §5). `holds` is `unresolved` and `resolution` `unresolved`:
-- the test is not evaluated, and `evidence` says so, quoting the test. A `property` condition
-- on one key is `true` or `false` and `resolved` in an environment whose settings module
-- fixes the key (ruling R3 of 2026-11-25, D01). A row registered under no test has no entry
-- here. Replaced whole per resolve.
CREATE TABLE IF NOT EXISTS endpoint_existence (
    row_id      BIGINT,
    protocol    TEXT,
    direction   TEXT,
    method      TEXT,
    path        TEXT,
    handler     TEXT,
    caller      TEXT,
    route       INTEGER,
    position    INTEGER,
    via         TEXT,
    kind        TEXT,
    expression  TEXT,
    environment TEXT,
    holds       TEXT,
    resolution  TEXT,
    evidence    TEXT
);

CREATE TABLE IF NOT EXISTS endpoint_metadata (
    -- The `endpoints` row this entry belongs to, for this resolve (follow-the-object,
    -- Ruling 7). Bound when the entry is WRITTEN, by joining `endpoints` on the identity
    -- columns below as the row was minted — no pass has rewritten them yet — and matched on
    -- from then on: a pass that moves the row (the path prefix, a protocol reclassification)
    -- moves the entry by this id, not by the address it had. NULL where no row matched when
    -- it was written; where several did, one entry per row. It names nothing outside the run,
    -- so the export leaves it out (`derived_queries.py`'s named query lists the other columns).
    row_id     BIGINT,
    -- The endpoint this belongs to, by the columns that identify one (D01 §3). Carried
    -- beside `row_id` rather than replaced by it: the id lives one resolve and the bundle
    -- leaves it out, so these columns are what a reader outside the run joins on — the
    -- `open_questions` reasoning. Kept equal to the row's own by the passes that rewrite it.
    protocol   TEXT,
    direction  TEXT,
    method     TEXT,
    path       TEXT,
    -- The caller, so two callers reaching one address keep their own metadata. Without
    -- it the table would state one call's headers about another's — the identity defect
    -- W27 removed from `endpoints`, reintroduced one table over.
    caller     TEXT,
    -- Which KIND of thing this is, as the catalog declared it: `header`, `query`, `key`,
    -- `routing_key`, `property`, `attribute`. Not a closed set in D00 — the vocabulary is
    -- per protocol and the catalog names it, exactly as `semantics` on a wrapper is.
    kind       TEXT,
    -- The entry's own name, verbatim: `Authorization`, `X-Tenant`, a partition key's
    -- absent name (NULL — a Kafka key has no name, only a value).
    --
    -- **These rows are a SET, and the order two values under one name were written in is
    -- not preserved.** `header("Accept", "a", "b")` becomes two rows and the query sorts
    -- them, for the determinism every other query here keeps (NFR-1). The loss is real
    -- and small: HTTP orders repeated values, and nothing downstream reads one. An
    -- `ordinal` column would preserve it and is not here because no consumer asked.
    name       TEXT,
    -- **Redacted at the ORIGIN, never at export** (F5 §6.2). Nothing in this system reads
    -- a metadata value — no pass substitutes one into an address the way `resolved_config`
    -- is substituted — so the redacted value is the only one ever written down and there
    -- is no export query to add and nothing to forget. A compiled-in
    -- `Authorization: Bearer …` literal is realistic and the bundle is the trust boundary.
    value      TEXT,
    -- D00 §4's sets. `unresolved` where the entry's presence is known and its value is
    -- not — a header built from a variable, a value read from configuration.
    resolution TEXT,
    evidence   TEXT,
    -- Spec 2026-09-19 §5a. What the FRAMEWORK enforces about this entry on an inbound row:
    -- `required` (it rejects a request without it), `optional` (it serves one without it),
    -- `absent` (Spring's `params = "!name"`). NULL on every outbound row — an entry sent
    -- has no requirement — and on an inbound row the code states nothing about: a bare
    -- read in a handler body says only that the handler READS the value (A3).
    requirement TEXT
);

-- ==========================================================================
-- How this workspace was built (OI-325, D01 §7 "Reuse"). Not facts and not the
-- module's graph: what a re-run reads to keep what did not change. Neither is
-- exported (`DuckDbWorkspace.schema_objects`) or read by any other command.
-- ==========================================================================

-- One row per document the module's own scan wrote or kept, as the scanner
-- recorded it (`ports/scanner.py` `ReuseRecord`): the fact file relative to the
-- fact root, the scanner's key, and its own detail. Replaced whole by every
-- scan: emptied before it runs, so a scan that stops part-way leaves none, and
-- the next run reads every file.
CREATE TABLE IF NOT EXISTS scan_reuse (
    target TEXT,
    key    TEXT,
    detail TEXT
);

-- At most one row: the key of the last resolve that finished, over everything
-- it read (the fact files' bytes, the catalogs, Sextant's code and versions,
-- the scanner's capabilities, `--shadow`), and the part of its report no table
-- holds, as JSON. Emptied before a resolve runs, written after it finishes.
CREATE TABLE IF NOT EXISTS resolve_stamp (
    key    TEXT,
    report TEXT
);

-- ==========================================================================
-- System scope (D01 "System scope — two native tables, everything else
-- federated"). These two are the ONLY tables the system workspace owns; every
-- participant's own graph is read through a view over its workspace, never
-- copied. Written by `application/stitch`, one reset/insert pair each.
-- ==========================================================================

CREATE TABLE IF NOT EXISTS participants (
    -- The name this participant is MATCHED by: a service-discovery name a client
    -- states (`customers-service`) is matched against this. On the reactor path it
    -- is the module's artifactId, which is what Spring's `spring.application.name`
    -- defaults to and what every `lb://` in the two pinned gateways names.
    name          TEXT,
    -- `service` or `external`. Only `service` is written on the reactor path — a
    -- declared external host is a `system.yml` fact and there is no manifest
    -- (M06 "External participants", not built; user decision 5).
    kind          TEXT,
    -- The build coordinate, so two modules whose artifactId collides across groups
    -- are still two participants. `modules.json`'s own `module_id`.
    module_id     TEXT,
    -- **Every other name this participant answers to**, as a JSON array (D01's system
    -- scope names this column; `M05`'s output calls it the alias index).
    --
    -- A build coordinate is not a service name. The artifactId is
    -- `spring-petclinic-customers-service` and every client states `customers-service` —
    -- the name the module registers in discovery, read from the configuration key a
    -- catalog declares (`participant_name_key`). Without it a client naming a service by
    -- its registered name matches no participant at all, which is measured: that corpus
    -- scores 0 links on the artifactId alone.
    aliases       TEXT,
    -- Where this participant's graph is read FROM, and the obligation D01 attaches
    -- to recording it: one unreachable at query time fails naming it, never a
    -- shorter answer. A module workspace on the reactor path, a bundle under M05.
    location      TEXT,
    -- The commit the participant was analyzed at, from its own metadata.
    commit_id     TEXT,
    -- Whether this participant's graph could be read at all. A module `analyze`
    -- skipped, or one whose workspace is missing, is `absent` WITH a reason —
    -- M06's rule depends on it: an unmatched call into an absent participant is
    -- attributed to the gap rather than reported as an architectural finding.
    present       BOOLEAN,
    absent_reason TEXT
);

CREATE TABLE IF NOT EXISTS links (
    -- The OUTBOUND end, by the columns that identify an endpoint (D01 §3) plus the
    -- participant it belongs to. Carried rather than joined, for `endpoint_metadata`'s
    -- stated reason: a key into a table rebuilt every resolve names nothing outside
    -- the run that built it, and here the two ends are in two different workspaces.
    from_participant TEXT,
    from_protocol    TEXT,
    from_method      TEXT,
    from_path        TEXT,
    from_caller      TEXT,
    -- The INBOUND end. NULL on a participant-level link: a gateway forwarding to
    -- `lb://customers-service` names the destination service and no route, so the
    -- link is to the participant and the endpoint columns say so by being NULL.
    to_participant   TEXT,
    to_protocol      TEXT,
    to_method        TEXT,
    to_path          TEXT,
    -- D00 §4's sets, as M06 step 4 assigns them. `resolved` for one survivor,
    -- `narrowed` for several with every candidate listed below, and no row at all
    -- where nothing matched — an unmatched outbound endpoint is a finding the
    -- document states, not a link with an empty other end.
    resolution       TEXT,
    -- `declared` for a shared contract or a resolved deployment chain, `name_match`
    -- for uniqueness, `human` for a curation. No heuristic sits above `name_match`.
    evidence         TEXT,
    -- Every candidate a `narrowed` link could not choose between, as a JSON array.
    -- M06's honesty obligation: "every `narrowed` link with all candidates and the
    -- evidence that produced them".
    candidates       TEXT
);

CREATE TABLE IF NOT EXISTS type_hierarchy (
    -- The subtype, bare (D00 §5a) — the spelling `call_sites.owner` uses, so a site
    -- joins straight to its own ancestry with no rewriting.
    child     TEXT,
    -- One supertype of `child`. A class contributes its superclass and every interface
    -- it declares; an interface contributes its extended interfaces.
    ancestor  TEXT,
    -- `extends` or `implements`, as the class file spelled it. Kept because 5.4.3.3
    -- searches the superclass chain BEFORE the interfaces, and a reader checking a
    -- resolution has to be able to see which arm answered.
    kind      TEXT,
    -- Where this ancestor sits in the search: `0` for the direct superclass, then each
    -- declared interface in the order the class file lists them. The JVM resolves in
    -- this order and so does `method_resolution`, so the order is DATA rather than an
    -- implementation detail of whichever pass happens to walk it.
    position  INTEGER,
    -- Whether this workspace read the ancestor's own class file. **This is the column
    -- that separates "external boundary" from "unresolved"** — an unscanned ancestor is
    -- why a method can be genuinely unreachable while the subtype is fully known, and
    -- without it a reader cannot tell that case from a type we simply have not walked.
    scanned   BOOLEAN
);

-- One row per (class, name, descriptor) a CALL SITE actually names — not per method
-- declared, which would be the whole hierarchy's cross product for no reader's benefit.
CREATE TABLE IF NOT EXISTS method_resolution (
    -- The owner named at the call site, bare.
    class            TEXT,
    -- The method's own name and its erased JVM descriptor, verbatim from the site, so a
    -- row can be joined back to the call that asked for it without recomposing anything.
    name             TEXT,
    descriptor       TEXT,
    -- The type whose class file declares the body, bare — the answer 5.4.3.3 returns.
    -- NULL when there is none in this workspace, and `reason` then says which kind of
    -- none it is. A row NEVER carries both a NULL here and a reason claiming success.
    declaring_class  TEXT,
    -- NULL when a body was found (`declaring_class` then says where; equal to `class`
    -- means declared here). Otherwise one word of the general list (`values._REASONS`):
    -- `external` when the type that would hold the declaration is not in the scanned
    -- code, `not_readable` when every type reached was read and none declares it.
    reason           TEXT,
    -- A sentence for a person that names the type. No code reads it.
    detail           TEXT
);

-- Spec 2026-11-06 §3b (plan 1 task 8): the owner of a call the facts leave to the resolver
-- (D00 §5: a `virtual` call with a `receiver` and no `target.owner`), bound from what
-- produced its receiver, one row per PATH the value walk reached the receiver by
-- (`resolve/values/`, ruling M-1: per path, never combined). A derived table, never a
-- fact: `call_sites` keeps what the scanner wrote, and `call_edges` reads a site's owner as
-- the fact's where it names one and as these rows' where it does not, one edge per owner.
-- Replaced whole each round by reset_bound_receivers.sql + insert_bound_receivers.sql, both
-- run by its one writing pass (`resolve/passes/receiver_binding.py`), the `return_flows` pairing;
-- the pipeline also runs the reset once before the first `call_edges` of a resolve, so a
-- reused workspace never reads the previous resolve's owners. A JVM module has no such call,
-- so its table is empty.
CREATE TABLE IF NOT EXISTS bound_receivers (
    -- The call site, `call_sites.caller` and `.ordinal` verbatim.
    caller      TEXT,
    ordinal     INTEGER,
    -- The path the walk reached the receiver by: its crossings, outermost first, as
    -- `caller@ordinal` and `callee returns N` labels joined by ` > ` (empty where it crossed
    -- nothing). Two rows of one site on two paths are two calling contexts, never a choice.
    path_id     TEXT,
    -- The type the receiver is on that path, bare. NULL where the path ends without one, and
    -- `reason` then says why.
    owner       TEXT,
    -- D00 §4's evidence set: `syntax`, a type worked out by a rule (spec §3a's words).
    evidence    TEXT,
    -- D00 §4's resolution set, describing the SITE: `resolved` where every path names one
    -- type, `narrowed` where they name several from a closed list, `partial` where some path
    -- names none, `unresolved` on a row naming none.
    resolution  TEXT,
    -- NULL on a bound row. Otherwise one word of the general list (`values._REASONS`):
    -- `external` where the receiver comes from outside the scanned code (a parameter no
    -- call in it binds), `escapes` where it is a parameter of a function the module hands
    -- on as a value, `not_readable` where the walk stopped in code it has.
    reason      TEXT,
    -- A sentence for a person naming the call and where the walk stopped. No code reads it.
    detail      TEXT
);

CREATE TABLE IF NOT EXISTS call_edges (
    -- The method containing the call site, module-prefixed exactly as
    -- `call_sites.caller` spells it (D00 §5a).
    caller      TEXT,
    -- The call site's own control-flow position within `caller`. `caller` plus
    -- `ordinal` is the site's identity, the same pair `call_sites` uses — and
    -- it is what gives a walk its NESTING, so the order statements were
    -- written survives into anything rendered from this table.
    ordinal     INTEGER,
    -- The dispatch form, carried verbatim from `call_sites.invoke_kind` rather
    -- than re-spelled. It is what tells a reader a `dynamic` row apart, and a
    -- `dynamic` row means something different from every other: the body named
    -- below is CREATED at this site and runs later, elsewhere, if at all. A
    -- new vocabulary for that distinction would have been a second spelling of
    -- a value the facts already carry.
    invoke_kind TEXT,
    -- The method this edge NAMES, as a bare descriptor (D00 §5a): what the
    -- compiler wrote at the site, or — for a `dynamic` site — the
    -- implementation the bootstrap will run, which is the only thing at such a
    -- site that names a body at all. It is what a reader sees in the source at
    -- that line. NULL on a rethrow whose type was unread, and on a call whose
    -- owner the facts left to the resolver and nothing bound (`bound_receivers`).
    target      TEXT,
    -- The body this edge REACHES, module-prefixed so a walk can join it
    -- straight to that method's own rows and take the next hop. **NULL is the
    -- third-party boundary and the answer, not a gap**: the workspace read no
    -- body for `target`, so the call IS the terminal. A site whose dispatch
    -- narrowed to several bodies is several rows, one per body, none picked.
    callee      TEXT,
    -- The value id, IN THE CALLER, that this call produced — `call_sites.result`
    -- verbatim, NULL where the callee hands nothing back. It is what an
    -- argument of a later call in the same method carries as its `source`,
    -- which is how a reader follows a value within the caller without this
    -- table having to restate one.
    result      INTEGER,
    -- D00 §4's resolution set, describing the SITE (D01 §3's dispatch rule:
    -- the tier lives on the site and does not rank candidates against one
    -- another). `resolved` where exactly one body can run — and where NONE
    -- can, because the compiler named that target exactly and there is no
    -- candidate set to be uncertain about; `narrowed` where several can, all
    -- listed and none picked. On a call whose owner was bound from its receiver
    -- (`bound_receivers`): `partial` where some path of the binding named no type,
    -- and `unresolved` on the one row of such a call nothing bound.
    resolution  TEXT,
    -- D00 §4's evidence set. `compiler`: the call site, the descriptors and the
    -- hierarchy are what the compiler wrote into the class files — except on an
    -- edge drawn from a bound owner (`bound_receivers`), which is `syntax`.
    evidence    TEXT,
    -- D00 §4's `terminal_kind` (F7 §8.2, W30), and **NULL means this edge is not a
    -- terminal at all** — the walk expanded it, so there is nothing to classify. A
    -- terminal that could not be classified carries `unresolved`, which is a different
    -- answer: we looked at what the call reaches and could not say.
    --
    -- It classifies the CALLEE, which is why it needed framework knowledge and why D00
    -- carried it with no producer for so long: a data-access call is `persistence` only
    -- to something that knows the callee is one. That knowledge is catalog data
    -- ([D02](D02-catalog-schema.md) §2j), never a name heuristic — `*Mapper` is a naming
    -- convention and `@MapperScan`'s own package list is the framework's own answer.
    --
    -- Distinct from `TraceStop`, which says why the WALK stopped and is decided entirely
    -- from what the walk did. One edge can carry both: `boundary` because no body was
    -- read here, and `persistence` because the catalog knows what the callee is.
    terminal_kind TEXT,
    -- `persistence`'s own sub-field: `database`, `cache`, `file`. NULL for every other
    -- kind and for a `persistence` row whose catalog rule named none, so that splitting
    -- the kind later is a rendering choice rather than a re-index (D00 §4).
    target_kind   TEXT
);

-- Spec 2026-10-25 §3d (ruling 2): where a gRPC client stub's call to an RPC this module
-- serves lands. `call_edges` stops at the client-call API, a library boundary; this table
-- names the module's own handler on the far side, so the trace walk can follow a
-- self-call instead of stopping. `call_edges` itself is untouched: the hop is a catalog
-- rule over compiled facts, not something the compiler wrote at the site.
--
-- One row per (stub method, handler), written only for a service the module serves
-- (§3c). A stub method naming no single wire method, or never reaching the client-call
-- API, has none.
--
-- Spec 2026-11-05 §3: its SECOND writer, `resolve/passes/dispatch_hops.py`, writes an in-process
-- dispatch send's hops here (named `rpc_hops` until then, spec 2026-11-04 §3c): the send's
-- call site, the value's class (or a constant's own symbol) as `path`, one row per handler it
-- reaches; a class nobody handles has `handler` NULL, a key not read `path` NULL too;
-- `evidence` stays `compiler`.
--
-- A derived TABLE because both rules are Python; replaced whole per resolve through ONE
-- reset_hops.sql, run by the pipeline before both writers, each of which only runs
-- insert_hops.sql (spec 2026-11-04 §3d item 7).
CREATE TABLE IF NOT EXISTS hops (
    -- The stub method making the call, module-prefixed as `call_edges.caller` is.
    caller   TEXT,
    -- The call site in `caller` whose target belongs to the client-call API: where the
    -- call leaves for the wire. `caller` plus `ordinal` joins the `call_edges` row.
    ordinal  INTEGER,
    -- The catalog's protocol (`grpc`, `actor`).
    protocol TEXT,
    -- The wire path `<service identity>/<wire method>`, spelled as the inbound
    -- `endpoints.path` it names; for a dispatch send, the value's class symbol or the
    -- constant's own, NULL where the class was not read.
    path     TEXT,
    -- That inbound row's handler, module-prefixed. NULL where the module serves the
    -- service but has no handler for this RPC: the trace still carries the wire path.
    -- For a dispatch send, the handler its class reaches; NULL where none does.
    handler  TEXT,
    -- D00 §4's evidence set, `compiler`, the convention endpoint rows follow: a catalog's
    -- rule over compiled facts. A dispatch send's rows too, its class read or not: the send
    -- site is a compiler fact, and a class not read is said by `path` and `handler` NULL.
    evidence TEXT
);

-- Spec 2026-11-05 §3 (from the actor design's `message_handlers`, 2026-11-04 §3b): every
-- in-process dispatch registration a module makes — which key (a class, or a constant) reaches
-- which handler, in each group in the order it is tried, and under which match rule. The rule
-- is `resolve/dispatch_cases.reachable_handlers`, applied by the passes that read
-- this table: `first`, the first matching registration in its group, a predicated one never
-- shadowing a later one; `all` and `one`, every matching registration. One row per
-- registration. A derived TABLE because the reading is Python (the chain walk); replaced
-- whole per resolve through reset_dispatch_registrations.sql +
-- insert_dispatch_registrations.sql, both run by that one writing pass, the `hops` pairing.
CREATE TABLE IF NOT EXISTS dispatch_registrations (
    -- The group: the chain that made it, `<caller>#<root ordinal>`, or a registration call
    -- no chain holds, `<caller>#<ordinal>`; the caller module-prefixed as
    -- `call_edges.caller` is.
    "group"     TEXT,
    -- The registration's 0-based place in its group, in the order the group tries them.
    position    INTEGER,
    -- The class the registration takes, the class literal's symbol. NULL for a value
    -- registration, a predicate-only one, or a class the code does not state as a literal.
    key_type    TEXT,
    -- The constant the registration takes a value equal to, by identity: the constant's own
    -- symbol (`<owner>#<field>.`). NULL for a class registration.
    key_value   TEXT,
    -- The channel object an object key names, its producing call `<caller>#<ordinal>`. NULL
    -- for a type key.
    key_object  TEXT,
    -- Whether the registration also tests a predicate: it may decline, so it never shadows
    -- a later one.
    predicated  BOOLEAN,
    -- The handler method, module-prefixed. NULL where the handler argument names none.
    handler     TEXT,
    -- Whether the handler's return is a value handed to its own receiver.
    delivers    BOOLEAN,
    -- The declaring catalog's `dispatch.match`: `first`, `all` or `one`.
    match       TEXT,
    -- The dispatch mechanism the registration belongs to: a send, or an inbound key, reaches
    -- only registrations of its own catalog's mechanism (the catalog's declared
    -- `dispatch.mechanism`, D02 §2m).
    mechanism   TEXT
);

-- Spec 2026-09-22 §3d and §7a: what the backward value walk WOULD resolve, and
-- what it could not, at every position a catalog asked about.
--
-- **It is a review list, and nothing reads it to derive a row.** §7 states the
-- risk this whole work carries: converting misses into answers means every
-- conversion is a new assertion, across fourteen shipped catalogs, and a
-- migration diff shows MOVEMENT rather than WRONGNESS — a wrong address looks
-- exactly like a right one in a diff. So the walk runs in shadow mode, writes
-- here, and publishes nothing; each migration then flips one engine with its
-- diff already read.
--
-- **Bounded by what catalogs ASK, never by the facts.** How narrow that bound
-- is was measured estate-wide by Task 4 and is stated in ONE place —
-- `docs/research/2026-09-23-value-walk-measurement.md` §2, where the asked
-- surface is reported beside the ceiling it is a fraction of. This comment
-- cites it rather than carrying a copy: the figure moved once and four copies
-- of it did not. A row per fact would be a second copy of the argument
-- grammar; a row per ask is a list a person can read.
--
-- **Empty unless the analysis was run in shadow mode** (`--shadow`), and
-- emptied at the start of every resolve either way: rows describing a walk
-- THIS analysis did not run would be a review list about another workspace.
-- Replaced whole through reset_value_resolutions.sql +
-- insert_value_resolutions.sql, both run from the one pass that writes here
-- (`resolve/passes/shadow.py`) — the reset_roots.sql discipline, since there is
-- exactly one writer.
CREATE TABLE IF NOT EXISTS value_resolutions (
    -- Which catalog asked. It is what BOUNDS this table, so a row that could
    -- not name it would not be able to say why it is here — and it is how
    -- Tasks 7-9 read their own engine's candidate conversions before changing
    -- it, and how COVERAGE's boundary statements are generated per framework
    -- rather than hand-written (§3d). Two catalogs asking about one position
    -- are two rows, because they are two questions that will be migrated at
    -- two different times.
    catalog      TEXT,
    -- The position, spelled the way D01 spells one everywhere else: the
    -- method containing the call site, module-prefixed exactly as
    -- `call_sites.caller` does (D00 §5a), its control-flow `ordinal` within
    -- that method, and the slot on that call.
    caller       TEXT,
    ordinal      INTEGER,
    -- TEXT rather than INTEGER because a slot is an argument index OR the
    -- receiver (§1b: one entry point, not two — a receiver is a slot like any
    -- other). No shipped catalog asks about a receiver today; a column that
    -- could not spell one would have to be migrated the day one does.
    slot         TEXT,
    -- The crossings the walk made to reach this answer, outermost first,
    -- joined with ` -> `. **The unit of resolution is the PATH, not the
    -- position** (§1c, ruling M-1): a helper called from two sites with
    -- different values is two rows here, never the four combinations a
    -- per-position reading would mint. The EMPTY STRING is the answer for a
    -- position the walk read without crossing anything, which is most of them.
    path         TEXT,
    -- The review question, and the only one a reader of this table is asking:
    -- `would_resolve` — a value an engine does not publish today and would
    -- once it is migrated, so a NEW CLAIM to be read — or `unresolved`, a miss
    -- that stays a miss and is what COVERAGE reports.
    outcome      TEXT,
    -- §1b's answer kinds, carried beside the outcome because they are not the
    -- same question. `literal`, `expression` (a `${…}` or a composed address,
    -- verbatim with its holes unfilled), `absent` (the code STATES there is no
    -- value — an explicit null, a zero-length varargs call, which is an answer
    -- and not a miss) or `unresolved`.
    answer_kind  TEXT,
    -- `string`, `int`, `bool`, or `symbol` for a declaration reference. **It
    -- is load-bearing rather than decoration**: a `symbol` answer carries
    -- `com/acme/OrderWorker#`, and a catalog reading a destination out of that
    -- slot would publish a symbol as an address — a fabrication at `resolved`,
    -- which is the one failure §7 says this work risks. A reviewer reading a
    -- `would_resolve` row checks this column first.
    literal_kind TEXT,
    -- What the walk read, verbatim. NULL for `absent` and for every
    -- `unresolved` row, which carry no value by construction.
    value        TEXT,
    -- §1d's closed reason set on an `unresolved` row, NULL otherwise:
    -- `not_readable`, `non_enumerable`, `escapes`, `no_writer`, `external`,
    -- `cycle`. Today every miss in this project collapses into one word, so
    -- COVERAGE can say only "unresolved" and a reader cannot tell "we cannot
    -- see the jar" from "the code branches". This column is the place that
    -- vocabulary is recorded; without it §1d is decoration.
    reason       TEXT
);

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
