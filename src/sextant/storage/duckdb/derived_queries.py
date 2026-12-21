"""Holds the named queries that read derived tables."""

from pathlib import Path

SQL_DIR = Path(__file__).parent


DERIVED_QUERIES = {
    # How many endpoint rows a resolve wrote, which is all its report says of them.
    "endpoint_count": "SELECT count(*) AS endpoints FROM endpoints",
    # One catalog's staged candidate rows (`derive_endpoints.sql`), for the `made_by` pass
    # that joins each row's server address before the rows go into `endpoints`
    # (`resolve/shapes/made_by.py`). Ordered on every column the insert numbers rows by.
    "endpoint_candidates_of": (
        "SELECT * FROM endpoint_candidates WHERE catalog_id = ? "
        "ORDER BY protocol, direction, method, path, handler, caller, peer"
    ),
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
    "calls_running": """
        SELECT DISTINCT callee, caller, ordinal FROM call_edges WHERE callee IS NOT NULL
        ORDER BY callee, caller, ordinal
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
    # the JSON in SQL needs `json_tree`, which the dependency floor of the time
    # (`duckdb>=1.1`) did not have, so this read selects every member whose signature TEXT contains the bare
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
    # catalog — the database's own list of objects finds it, the export ratchet quite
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
