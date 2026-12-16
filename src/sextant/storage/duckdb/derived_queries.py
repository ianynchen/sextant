"""Holds the named queries that read derived tables."""

from pathlib import Path

SQL_DIR = Path(__file__).parent


DERIVED_QUERIES = {
    # `handler` is part of the ordering, not decoration: two mappings may share
    # a wire identity, and an ordering with ties is an ordering that can change
    # between runs (NFR-1). `caller` closes the last tie: an outbound row has
    # no handler at all, so a messaging row whose destination could not be read
    # (`method`/`path`/`handler` all NULL — `sendDefault`, and a reply whose
    # `@SendTo` names nothing) ties with every other such row on the first four
    # columns, leaving their order the insert order rather than an ordering.
    "endpoints": "SELECT * FROM endpoints ORDER BY protocol, method, path, handler, caller",
    # One catalog's staged candidate rows (`derive_endpoints.sql`), for the `made_by` pass
    # that joins each row's server address before the rows go into `endpoints`
    # (`resolve/shapes/made_by.py`). Ordered on every column the insert numbers rows by.
    "endpoint_candidates_of": (
        "SELECT * FROM endpoint_candidates WHERE catalog_id = ? "
        "ORDER BY protocol, direction, method, path, handler, caller, peer"
    ),
    "shapes": "SELECT * FROM shapes ORDER BY shape_id",
    # `ordinal` alone would tie across shapes; `shape_id` first is what makes
    # the ordering total rather than merely stable within one shape (NFR-1).
    "shape_fields": "SELECT * FROM shape_fields ORDER BY shape_id, ordinal",
    # 2Q `G3`'s own derived table. Ordered so a site's candidate callees and
    # each callee's several returns read in one fixed order (NFR-1); `caller,
    # ordinal` alone is not total, since a site whose dispatch narrowed to
    # two implementations contributes a row per implementation.
    "return_flows": """
        SELECT caller, ordinal, result, callee, return_ordinal, value, resolution, evidence
        FROM return_flows ORDER BY caller, ordinal, callee, return_ordinal
    """,
    # FR-17 clause 3 (F8 §9.5, W38). How much was UNDERSTOOD, beside how many files were
    # opened. Three GROUP BYs on columns that already exist, composed into `coverage` by
    # `resolve/passes/pipeline.py` — the vocabulary is D00's closed sets and folding rows into a
    # summary is Python's job, not a CASE expression's.
    "resolution_distribution": """
        SELECT resolution AS bucket, count(*) AS edges
        FROM call_edges GROUP BY 1 ORDER BY 1
    """,
    # The number the one above cannot give. `resolution` says whether DISPATCH settled a
    # call; it reads 100% `resolved` on two of the four measured corpora, because naming a
    # target the compiler wrote is easy and reading its BODY is the hard part. This says
    # how often the body was there: `mall-admin` 78%, and 32% on the three that depend
    # heavily on libraries nobody scanned.
    "reach_distribution": """
        SELECT CASE WHEN callee IS NULL THEN 'boundary' ELSE 'body_read' END AS bucket,
               count(*) AS edges
        FROM call_edges GROUP BY 1 ORDER BY 1
    """,
    # WHY a body was not reached, which is what makes the reach rate actionable: `external`
    # (a type in an unscanned jar) is a scanning decision, `not_readable` is a defect. A
    # found body has no reason and counts as `resolved`.
    # Keyed per (class, name, descriptor) rather than per edge — that is the grain the
    # lookup itself answers at (JVMS 5.4.3.3, F3 §4.2).
    "method_resolution_distribution": """
        SELECT coalesce(reason, 'resolved') AS bucket, count(*) AS methods
        FROM method_resolution GROUP BY 1 ORDER BY 1
    """,
    # `resolved_config`'s own export/read shape (D01): ordered by
    # `environment, key` so "unresolved for prod, resolved for dev" reads as
    # two adjacent rows rather than an arbitrary interleaving (NFR-1).
    "resolved_config": """
        SELECT key, value, source, environment, unresolved_reason, unresolved_detail,
               resolution
        FROM resolved_config ORDER BY environment, key
    """,
    # Where a config row exists (ruled 2026-11-27), by the row, every column in the order.
    "config_existence": """
        SELECT * FROM config_existence
        ORDER BY environment, key, route, position, via, kind, expression
    """,
    # The 2K hand-off ledger (2G design §6). Ordered by the wire identity the
    # row carries, `question` breaking a tie where one endpoint raises both
    # kinds — "rows are ordered by wire identity for NFR-1 determinism", and
    # an ordering with ties is one that can change between runs.
    #
    # Wire identity plus `question` is NOT total, which is why the row's own
    # content closes it: two listeners on one destination are two rows sharing
    # every one of those four columns (`endpoints` itself orders by
    # `handler, caller` for exactly this reason), and their order would
    # otherwise be the insert order rather than an ordering. `candidates` is
    # cast to text because it is the answer that differs between two such
    # rows, and `evidence` then the two markers are the last tie-breaks — two
    # rows agreeing on all eight are the same question asked twice and may
    # appear in either order without changing a byte.
    "open_questions": """
        SELECT protocol, method, path, question, candidates, evidence, method_kind, path_kind
        FROM open_questions
        ORDER BY protocol, method, path, question, candidates::VARCHAR, evidence,
                 method_kind, path_kind
    """,
    # The two NON-WIRE tables (2O design §4). Ordered on their whole content
    # rather than on a key, for the reason `open_questions` above states: these
    # rows carry no wire identity to order by, and an ordering with ties is one
    # that can change between runs (NFR-1). Two `@Scheduled` methods sharing a
    # trigger and an expression are two real rows — nothing but the handler
    # tells them apart — so the handler leads, then the trigger and its `name`
    # (two Quartz triggers of one kind differ only there), and `catalog_id` closes the tie
    # a second catalog claiming the same annotation would otherwise leave open.
    "scheduled_work": """
        SELECT handler, trigger, name, expression, expression_source, resolution, evidence,
               catalog_id, untied, refused
        FROM scheduled_work
        ORDER BY handler, trigger, name, expression, expression_source, resolution, evidence,
                 catalog_id, untied, refused
    """,
    # Spec 2026-10-23-configured-schedules §3b: a placeholder job's value per environment,
    # read as `scheduled_work` is — the job's own (handler, trigger, name, expression) leads —
    # and then by environment, so one job's environments read as adjacent rows. Total
    # (NFR-1): a job has one row per environment, and two schedules of one kind on one
    # method (`@Schedules`) differ in `expression`, two named triggers in `name`.
    "resolved_schedules": """
        SELECT handler, trigger, name, expression, environment, keys, value, unresolved_reason,
               unresolved_detail
        FROM resolved_schedules
        ORDER BY handler, trigger, name, expression, environment
    """,
    # `scope` is cast to text in the ORDER BY for the reason `open_questions`
    # casts `candidates`: it is a JSON document, DuckDB has no ordering for
    # one, and it is the column that differs between two rows agreeing on
    # everything to its left.
    "error_handlers": """
        SELECT handler, advice, declared_by, scope, exception, status,
               response_shape, resolution, evidence, catalog_id
        FROM error_handlers
        ORDER BY advice, handler, exception, status, response_shape,
                 declared_by, scope::VARCHAR, resolution, evidence, catalog_id
    """,
    # Spec 2026-10-22-boundary-vocabulary-and-diff §2: one query per boundary kind, read by
    # `application/boundary/source.py` over a workspace and over a bundle's Parquet alike,
    # so each is plain SELECT over the exported tables' columns. One row per table row —
    # grouping on identity is the reader's, because it must treat NULL as equal to NULL
    # and SQL equality does not.
    #
    # The ORDER BY is identity, then every attribute, then the evidence columns, so the
    # rows arrive in a fixed order (NFR-1). It decides no attribute: where the rows of a
    # group disagree on one, the reader carries every distinct value, sorted, as
    # `{"several": [...]}`, never the value of whichever row came first.
    # The `direction` test is the same text as `Kind.where` in the vocabulary (a test pins
    # it): a `both` row is one wire identity on each side.
    "boundary_endpoint": """
        SELECT protocol, method, path, request_shape, response_shape, consumes, produces,
               format, resolution, direction, handler, caller, catalog_id
        FROM endpoints WHERE direction IN ('inbound', 'both')
        ORDER BY protocol, method, path, request_shape, response_shape, consumes, produces,
                 format, resolution, direction, handler, caller, catalog_id
    """,
    "boundary_dependency": """
        SELECT protocol, method, path, peer, request_shape, response_shape, format,
               resolution, direction, handler, caller, catalog_id
        FROM endpoints WHERE direction IN ('outbound', 'both')
        ORDER BY protocol, method, path, peer, request_shape, response_shape, format,
                 resolution, direction, handler, caller, catalog_id
    """,
    "boundary_contract": """
        SELECT shape_id, content_hash, origin_tier FROM shapes
        ORDER BY shape_id, content_hash, origin_tier
    """,
    "boundary_property": """
        SELECT key, environment, value, unresolved_reason, unresolved_detail, source
        FROM resolved_config
        ORDER BY key, environment, value, unresolved_reason, unresolved_detail, source
    """,
    "boundary_schedule": """
        SELECT handler, trigger, name, expression, resolution, refused, catalog_id
        FROM scheduled_work
        ORDER BY handler, trigger, name, expression, resolution, refused, catalog_id
    """,
    "boundary_error_handler": """
        SELECT handler, exception, advice, scope, status, response_shape, catalog_id
        FROM error_handlers
        ORDER BY handler, exception, advice, status, response_shape, scope::VARCHAR,
                 catalog_id
    """,
    # The documents that declare the symbols the boundary rows name — every handler and
    # caller an endpoint row carries, and the handler of a schedule and of an error
    # handler — so the reader learns each row's documents and their `origin_tier` in one
    # read rather than one per row. `symbols` is already limited to the documents the
    # multi-release selection kept. A symbol declared in two documents is two rows.
    "boundary_symbol_documents": """
        SELECT DISTINCT s.symbol AS symbol, d.relative_path, d.origin_tier
        FROM symbols s JOIN documents d ON d.document_id = s.document_id
        WHERE s.symbol IN (
            SELECT handler FROM endpoints UNION SELECT caller FROM endpoints
            UNION SELECT handler FROM scheduled_work UNION SELECT handler FROM error_handlers
        )
        ORDER BY s.symbol, d.relative_path, d.origin_tier
    """,
    # A shape's declaring document. The shape id is the symbol with its module prefix
    # (`<scanner> <build> <coordinates> <version> `) removed, and the prefix holds the only
    # spaces a symbol has, so the last space-separated token of the symbol IS the shape id —
    # an equality, which the engine hashes, where a suffix test would be a scan per shape.
    # A declared schema's bare name matches no symbol and has no row here, which is right:
    # no class file declares it.
    "boundary_shape_documents": """
        SELECT DISTINCT sh.shape_id AS shape_id, d.relative_path, d.origin_tier
        FROM shapes sh
        JOIN symbols s ON regexp_extract(s.symbol, '[^ ]+$') = sh.shape_id
        JOIN documents d ON d.document_id = s.document_id
        ORDER BY sh.shape_id, d.relative_path, d.origin_tier
    """,
    # 2Q `I1`'s root set — the methods a trace starts at, with the kind of
    # thing that starts it and the wire address that reaches it. Ordered on the
    # whole row because that is all there is: `handler` alone is not total (one
    # method can be both the target of a request and the target of a clock,
    # which is two rows and two different answers, and one handler can serve
    # three addresses, which is three rows `roots_of` collapses back into one
    # root), and an ordering with ties is one that can change between runs
    # (NFR-1) — the `scheduled_work` reasoning, one table on.
    "roots": """
        SELECT handler, root_kind, protocol, method, path, method_kind, path_kind
        FROM roots
        ORDER BY handler, root_kind, protocol, method, path, method_kind, path_kind
    """,
    # F8 §9.4's reachability (W37). The pass that WRITES this table has no need to read it
    # back, so it shipped with an export query and no named one — which meant nothing
    # in-process could see it and every check on its content had to open the parquet.
    # Ordered `root, depth, symbol` rather than the pass's own `root, symbol`: depth is
    # what a reader slices on ("what does this handler call directly"), and it is total
    # with `symbol` behind it because one (root, symbol) is one row by construction.
    "reachability": """
        SELECT root, symbol, depth, terminal
        FROM reachability
        ORDER BY root, depth, symbol
    """,
    # Spec 2026-09-22 §3d/§7a's shadow review list. Empty on every analysis that
    # did not ask for shadow mode, which is what an ordinary run should answer.
    #
    # The ordering is what a REVIEWER reads it in: one catalog's questions
    # together, then position, then path — because the review is per catalog
    # (Tasks 7-9 migrate one engine at a time and read their own rows first),
    # and because a position answered on several paths is several rows that
    # belong beside one another. Total by construction: (catalog, caller,
    # ordinal, slot, path) is the row's identity, so no tie survives it.
    "value_resolutions": """
        SELECT catalog, caller, ordinal, slot, path, outcome,
               answer_kind, literal_kind, value, reason
        FROM value_resolutions
        ORDER BY catalog, caller, ordinal, slot, path
    """,
    # `G-74`'s own join: every `invoke_kind: throw` call site whose CALLER is a symbol a
    # root reaches (`reachability`, the root's own body at depth 0 included) — a throw
    # site reachable from a handler, at whatever depth. `cs.owner` is the thrown TYPE,
    # Task 16's own shape (`G-52`): non-NULL where the extractor read it (a `NEW`, an
    # invoke's declared return) and NULL for a rethrow whose type lives in the try-catch
    # table nothing here reads. `call_sites` is already scoped to `selected_documents` in
    # its own view definition, so this join needs no filter of its own — the
    # `default_bodies` precedent (`fact_queries.py`) scopes at `raw_facts`; this one scopes
    # at the view built on it. `egress/render/detail_items.py`'s `Fails with` line is the
    # only reader.
    "reachable_throws": """
        SELECT r.root AS root, cs.caller AS caller, cs.ordinal AS ordinal, cs.owner AS target
        FROM reachability r
        JOIN call_sites cs ON cs.caller = r.symbol
        WHERE cs.invoke_kind = 'throw'
        ORDER BY root, caller, ordinal
    """,
    "type_hierarchy": "SELECT * FROM type_hierarchy ORDER BY child, position, ancestor",
    # F5 §6.2 (W29). Ordered on the whole row because nothing shorter is total: one call
    # may carry several headers, and two callers may reach one address with different ones
    # — so the endpoint columns alone tie, and `kind, name` ties for a repeated header
    # name, which is legal HTTP. A tie is an order that can change between runs (NFR-1).
    # Spec 2026-10-21-conditional-controllers (ruled 2026-10-22), read since spec
    # 2026-10-22-conditional-beans through the VIEW of that name: the conditions an endpoint
    # row's bean carries, one row per environment, in the order a reader compares them —
    # endpoint, then environment. `caller`, `via` and `bean_kind` last, the view's own order;
    # they join the ORDER BY so an outbound row (no handler) and two routes of one bean are as
    # total an order as one inbound row (NFR-1).
    "endpoint_conditions": """
        SELECT protocol, direction, method, path, handler, kind, expression, environment,
               holds, resolution, evidence, caller, via, bean_kind, bean
        FROM endpoint_conditions
        ORDER BY protocol, direction, method, path, handler, kind, expression, environment,
                 caller, via, bean_kind, bean
    """,
    # Spec 2026-10-22-conditional-beans §2: the conditions every bean carries, keyed by the
    # bean. Ordered on the whole row — one bean may be reached by several routes, each a
    # (bean_kind, via), and several conditions per route.
    "bean_conditions": """
        SELECT bean, bean_kind, via, kind, expression, environment, holds, resolution,
               evidence
        FROM bean_conditions
        ORDER BY bean, bean_kind, via, kind, expression, environment, holds, resolution,
                 evidence
    """,
    # Where each conditional bean exists, per environment — the view folding the rows above
    # (OR across routes, AND within one; ruled 2026-10-22).
    "bean_presence": """
        SELECT bean, environment, holds, resolution, evidence
        FROM bean_presence
        ORDER BY bean, environment
    """,
    # The bean each code symbol belongs to — the one rule (own symbol, then owner class) the
    # `endpoint_conditions` view and the documents both read (Task 5, ruling 1). One row per
    # symbol whose bean is conditional.
    "symbol_beans": "SELECT symbol, bean FROM symbol_beans ORDER BY symbol, bean",
    # Which candidates of each narrowed call site exist in each environment (spec §3; Task 5,
    # ruling 3): every candidate of a site with a conditional one, per environment. Ordered on
    # the site, then the candidate, then the environment — the order a trace block reads it.
    "candidate_presence": """
        SELECT caller, ordinal, callee, bean, environment, holds, resolution, evidence
        FROM candidate_presence
        ORDER BY caller, ordinal, callee NULLS LAST, bean, environment
    """,
    # Every interface the framework registers and implements at run time, with each type it
    # is assignable to (CP-46) — what `candidate_presence` matches a call site's named type on.
    "interface_beans": "SELECT bean, type FROM interface_beans ORDER BY bean, type",
    # The lambda bodies each method's `dynamic` call sites create (spec 2026-10-22-conditional-
    # beans §2a): a body a factory method creates is that factory's code. `invoke_kind` is the
    # site's own dispatch form; the reader keeps the synthetic bodies (lambdas) among them.
    "lambda_edges": """
        SELECT DISTINCT caller, callee FROM call_edges
        WHERE invoke_kind = 'dynamic' AND callee IS NOT NULL
        ORDER BY caller, callee
    """,
    # The bodies every virtual or interface call site dispatches to, each with the method the
    # site names and the type declaring the body (spec 2026-10-22-conditional-beans, ruled
    # 2026-10-22): which bean an INHERITED body runs as part of is asked of the module's own
    # method resolution for exactly these. Equi-joins on the site and the body's own symbol.
    "dispatched_bodies": """
        SELECT DISTINCT e.callee AS body, s.name, s.descriptor, y.enclosing
        FROM call_edges e
        JOIN call_sites s ON s.caller = e.caller AND s.ordinal = e.ordinal
        JOIN symbols y ON y.symbol = e.callee
        WHERE e.invoke_kind IN ('virtual', 'interface') AND y.enclosing IS NOT NULL
        ORDER BY body, s.name, s.descriptor, y.enclosing
    """,
    # The constructor calls a `@Bean` method's body makes, and every other one in the module
    # (spec 2026-10-22-conditional-beans §2a): which class a factory constructs, and whether
    # that class is also constructed anywhere else. Read once per resolve, restricted here to
    # `<init>` sites with a body this workspace read — a library class has no code a derived
    # row could live in. The site's own `name` says what is called, so nothing parses a
    # descriptor to tell a constructor from a method.
    "constructor_edges": """
        SELECT DISTINCT e.caller, e.callee
        FROM call_edges e
        JOIN call_sites s ON s.caller = e.caller AND s.ordinal = e.ordinal
        WHERE s.name = '<init>' AND e.callee IS NOT NULL
        ORDER BY e.caller, e.callee
    """,
    # DISTINCT because `row_id` is left out: one entry bound to two rows that share an
    # identity (two outbound rows differing only in `peer`) is two rows in the table, one
    # per row it follows, and one entry to a reader who joins on the identity columns.
    "endpoint_metadata": """
        SELECT DISTINCT protocol, direction, method, path, caller, kind, name, value,
               resolution, evidence, requirement
        FROM endpoint_metadata
        ORDER BY protocol, direction, method, path, caller, kind, name, value,
                 resolution, evidence, requirement
    """,
    # OI-368: where each registered row exists, by the row; the identity columns and every
    # condition column complete the order (NFR-1). `row_id` is kept here (the documents key on
    # it, as on `endpoints`) and left out of the export.
    "endpoint_existence": """
        SELECT * FROM endpoint_existence
        ORDER BY row_id, route, position, via, kind, expression, environment
    """,
    "calls_running": """
        SELECT DISTINCT callee, caller, ordinal FROM call_edges WHERE callee IS NOT NULL
        ORDER BY callee, caller, ordinal
    """,
    # Spec 2026-09-19 §4d/§5a. The combinator's stash of per-route requirements, read once
    # per resolve by the requirements pass. Ordered on the whole row for the reason the
    # query above is: two selectors under one route are two rows that tie on every
    # route column.
    "route_requirements": """
        SELECT * FROM route_requirements
        ORDER BY caller, handler, method, path, catalog_id, kind, name, value, requirement,
                 resolution, evidence, row_id
    """,
    # Spec 2026-09-21 §3b. The channel edge — `fed_by`/`read_by`/`sends_to` rows several
    # engines write — read once per resolve by the join pass and once by `config_join.gaps`.
    # Ordered on the whole row for the reason the two above are: one channel may be read
    # by several handlers and fed by several adapters, so nothing shorter is total.
    "channel_bindings": """
        SELECT * FROM channel_bindings
        ORDER BY channel, role, symbol, protocol, direction, destination, catalog_id,
                 resolution
    """,
    "method_resolution": ("SELECT * FROM method_resolution ORDER BY class, name, descriptor"),
    "call_edges": """
        SELECT caller, ordinal, invoke_kind, target, callee, result, resolution, evidence,
               terminal_kind, target_kind
        FROM call_edges ORDER BY caller, ordinal, target, callee
    """,
    # Spec 2026-11-06 §3b: the owner bound to each call the facts left to the resolver, one
    # row per path. `path_id` and `owner` complete the order, so two paths of one site read
    # alike twice (NFR-1); `call_edges` reads it to draw one edge per owner.
    "bound_receivers": """
        SELECT caller, ordinal, path_id, owner, evidence, resolution, reason, detail
        FROM bound_receivers ORDER BY caller, ordinal, path_id, owner NULLS LAST, reason
    """,
    # Spec 2026-10-25 §3d/§5: the gRPC hop pass reads the methods that make calls, picks
    # the ones declared in a client stub class by the one symbol rule (`domain/symbols.py`,
    # the rule it reads a callee's class by), and reads only their edges below — a handful
    # of rows rather than every edge of the module.
    "call_edge_callers": "SELECT DISTINCT caller FROM call_edges ORDER BY caller",
    "stub_call_edges": """
        SELECT caller, ordinal, target, callee
        FROM call_edges
        WHERE caller IN (SELECT unnest(?::VARCHAR[]))
        ORDER BY caller, ordinal, target, callee
    """,
    # Spec 2026-10-25 §3d: a stub call to a served RPC, and the handler it lands on. Total
    # (NFR-1): one (caller, ordinal) names one wire path, and a path with several handlers
    # is one row per handler.
    # Named `rpc_hops` until spec 2026-11-05, which made it every hop's table.
    "hops": """
        SELECT caller, ordinal, protocol, path, handler, evidence
        FROM hops
        ORDER BY caller, ordinal, handler
    """,
    # OI-325: what the previous run recorded, for the next analyze alone. Total by `target`,
    # one row per fact file.
    "scan_reuse": "SELECT target, key, detail FROM scan_reuse ORDER BY target, key",
    "resolve_stamp": "SELECT key, report FROM resolve_stamp ORDER BY key",
    # Spec 2026-11-05 §3: each group's registrations, in the order the group tries them.
    # Every column orders it (NFR-1): two ends of one root share a group id and may each put
    # a different registration at one position, so (group, position) alone is not total.
    "dispatch_registrations": """
        SELECT "group", position, key_type, key_value, key_object, predicated, handler,
               delivers, match, mechanism
        FROM dispatch_registrations
        ORDER BY "group", position, key_type, key_value, key_object, predicated, handler,
                 delivers, match, mechanism
    """,
    # One hop each way. A call that left the workspace has no callee — no body was read —
    # and is not a symbol, so `question_callees` leaves it out.
    "question_callers": """
        SELECT DISTINCT e.caller AS symbol, d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM call_edges e
        LEFT JOIN symbols s ON s.symbol = e.caller
        LEFT JOIN documents d ON d.document_id = s.document_id
        WHERE e.callee = ?
        ORDER BY symbol, file
    """,
    "question_callees": """
        SELECT DISTINCT e.callee AS symbol, d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM call_edges e
        LEFT JOIN symbols s ON s.symbol = e.callee
        LEFT JOIN documents d ON d.document_id = s.document_id
        WHERE e.caller = ? AND e.callee IS NOT NULL
        ORDER BY symbol, file
    """,
    # The direct subtypes of a BARE type — a class's superclass and every interface it
    # declares are each a row, so this is "implements or extends".
    "question_implementations": """
        SELECT DISTINCT coalesce(s.symbol, t.child) AS symbol, d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM type_hierarchy t
        LEFT JOIN symbols s ON regexp_extract(s.symbol, '[^ ]+$') = t.child
        LEFT JOIN documents d ON d.document_id = s.document_id
        WHERE t.ancestor = ?
        ORDER BY symbol, file
    """,
    # What references a BARE type: a member whose signature names it as a parameter's type
    # or as what it returns (a field's own type is its `returns`), at ANY depth of type
    # arguments — `List<Money>` and `Map<String, Money>` both name `Money` — and a direct
    # subtype.
    #
    # **The signature rows are CANDIDATES, confirmed by the caller.** A recursive walk of
    # the JSON in SQL needs `json_tree`, which the dependency floor (`duckdb>=1.1`) does
    # not have, so this read selects every member whose signature TEXT contains the bare
    # type — which a true match always does, the descriptor being written verbatim in the
    # JSON — and hands the text over; `application/query/questions.py` walks the parsed
    # signature and drops a row that merely contains it (`com/a/Money#` inside
    # `com/b/com/a/Money#`, or inside an annotation's arguments). `kind` says which arm a
    # row came from: `signature` rows are to be confirmed, `subtype` rows are answers.
    "question_uses": """
        WITH subject AS (SELECT ?::VARCHAR AS type),
        users AS (
            SELECT 'signature' AS kind, s.symbol AS symbol, s.signature::VARCHAR AS signature
            FROM symbols s JOIN subject ON contains(s.signature::VARCHAR, subject.type)
            UNION
            SELECT 'subtype' AS kind, coalesce(s.symbol, t.child) AS symbol, NULL AS signature
            FROM type_hierarchy t
            JOIN subject ON t.ancestor = subject.type
            LEFT JOIN symbols s ON regexp_extract(s.symbol, '[^ ]+$') = t.child
        )
        SELECT DISTINCT u.kind AS kind, u.symbol AS symbol, u.signature AS signature,
               d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM users u
        LEFT JOIN symbols s ON s.symbol = u.symbol
        LEFT JOIN documents d ON d.document_id = s.document_id
        ORDER BY symbol, file, kind
    """,
    # One hop of `impact`'s upstream walk, for the WHOLE frontier at once: `walked` is a
    # list of `{symbol, bare, owner}` (the caller splits the symbol, through the one seam
    # that knows its grammar), and every row names the walked symbol it came from.
    #
    #   caller      a call edge whose callee is the walked symbol, with its resolution
    #   signature   a CANDIDATE member whose signature text contains the walked type, with
    #               that text, for the caller to confirm (`question_uses` says why)
    #   use         a direct subtype of the walked type
    #   unread      a call edge whose target names the walked symbol and whose callee is
    #               NULL — the callee's body was not read, so whether the call dispatches
    #               to the walked symbol is unconfirmed
    #   unscanned   a DIRECT ancestor of the walked symbol's own type (or of the type
    #               itself) that this workspace never read, through which code it holds no
    #               body for may call in (`type_hierarchy` rows are direct only)
    #
    # The last two are where the walk cannot see, and the caller lists them rather than
    # walking them.
    "question_impact_step": """
        WITH walked AS (
            SELECT w.symbol AS symbol, w.bare AS bare, w.owner AS owner
            FROM (
                SELECT unnest(?::STRUCT(symbol VARCHAR, bare VARCHAR, owner VARCHAR)[]) AS w
            )
        ),
        reached AS (
            SELECT 'caller' AS arm, w.symbol AS walked, e.caller AS symbol,
                   e.resolution AS resolution, NULL AS signature
            FROM call_edges e JOIN walked w ON e.callee = w.symbol
            UNION ALL
            -- Only a walked TYPE is looked for in signature text (a type's bare descriptor
            -- is its own owner): a member's descriptor is no type a signature names, and
            -- containment is the one join here that is not an equality.
            SELECT 'signature', w.symbol, s.symbol, 'resolved', s.signature::VARCHAR
            FROM symbols s JOIN walked w
              ON w.bare = w.owner AND contains(s.signature::VARCHAR, w.bare)
            UNION ALL
            SELECT 'use', w.symbol, coalesce(s.symbol, t.child), 'resolved', NULL
            FROM type_hierarchy t
            JOIN walked w ON t.ancestor = w.bare
            LEFT JOIN symbols s ON regexp_extract(s.symbol, '[^ ]+$') = t.child
            UNION ALL
            SELECT 'unread', w.symbol, e.caller, e.resolution, NULL
            FROM call_edges e JOIN walked w ON e.target = w.bare
            WHERE e.callee IS NULL
            UNION ALL
            SELECT 'unscanned', w.symbol, t.ancestor, NULL, NULL
            FROM type_hierarchy t JOIN walked w ON t.child = w.owner
            WHERE NOT t.scanned
        )
        SELECT DISTINCT r.arm AS arm, r.walked AS walked, r.symbol AS symbol,
               r.resolution AS resolution, r.signature AS signature, d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM reached r
        LEFT JOIN symbols s ON s.symbol = r.symbol
        LEFT JOIN documents d ON d.document_id = s.document_id
        ORDER BY arm, walked, symbol, resolution, file
    """,
    # Spec 2026-09-22 §1a's five value edges, normalised out of `call_sites`,
    # `return_flows` and `call_edges`. The ONE named query whose text is read
    # from a file rather than written here, and the file's header says why: five
    # arms, each naming the fact and the projection behind it, would read badly
    # wedged between one-line neighbours.
    #
    # **Read, never executed as DDL.** §3b refuses a materialised copy of rows
    # three tables already hold, and a `CREATE VIEW` is still an object in the
    # catalog — `schema_objects()` finds it, the export ratchet quite
    # correctly demands a query for it, and every bundle then carries a derived
    # copy beside the three tables it derives from. Measured while it was a
    # view: 420 KB on `mall-admin`, the second-largest file in the bundle.
    # Schema growth is one of the costs §3b names, so there is no database
    # object at all; `query("value_edges")` runs this text against the three
    # tables as they stand.
    #
    # **Nothing calls it yet, deliberately.** The walk that reads it is the next
    # task and the measurement that gates the walk is the one after; an engine
    # reading a value edge before that measurement lands is exactly what §3a
    # forbids ("Build the edge view and the walk. No engine calls it.").
    #
    # Its ordering is the file's last statement, over the whole union and on
    # every column (NFR-1) — stated there, beside the arms whose ties it breaks.
    "value_edges": (SQL_DIR / "value_edges.sql").read_text(encoding="utf-8"),
    # D01's system scope. The two native tables, ordered for NFR-1 exactly as every
    # other query here is: a tie left to insert order is not an ordering.
    "participants": "SELECT * FROM participants ORDER BY name, module_id",
    "links": (
        "SELECT * FROM links ORDER BY from_participant, from_protocol, from_method, "
        "from_path, from_caller, to_participant, to_method, to_path"
    ),
    # Every participant's endpoints, through the federated view `federate` builds — one
    # view over the module workspaces, never a copy (D01, amended 2026-10-19). Reading it
    # before `federate` has run raises, which is the honest failure: a system query over
    # no participants would otherwise answer "no endpoints" and mean "no participants".
    "system_endpoints": (
        "SELECT * FROM system_endpoints "
        "ORDER BY participant, protocol, method, path, handler, caller"
    ),
    # The same, for the configuration a comparison resolves values from. Filtered to one
    # environment by the caller (`M06` step 0, user decision 7): never a fall back to
    # another environment's value, so the filter is the query's own parameter.
    "system_config": (
        "SELECT * FROM system_config WHERE environment = ? ORDER BY participant, key"
    ),
    # Every participant's `endpoint_conditions`, federated as `system_endpoints` is: the
    # conditions an inbound endpoint carries, which a link to it states beside itself.
    "system_endpoint_conditions": (
        "SELECT * FROM system_endpoint_conditions "
        "ORDER BY participant, protocol, direction, method, path, handler, caller, via, bean, "
        "kind, expression, environment"
    ),
    # Every participant's `bean_presence`, federated the same way: where the bean behind a
    # link's endpoint (either end of it) EXISTS — the one answer, OR across the bean's routes.
    "system_bean_presence": (
        "SELECT * FROM system_bean_presence ORDER BY participant, bean, environment"
    ),
    # Every inbound row served on one host only (an `endpoint_metadata` entry of kind `host`,
    # OI-368), by its identity: the rows the linker leaves out of its path index.
    "system_endpoint_hosts": (
        "SELECT DISTINCT participant, protocol, method, path FROM system_endpoint_metadata "
        "WHERE direction = 'inbound' AND kind = 'host' ORDER BY participant, protocol, method, path"
    ),
}
