"""Holds the named queries that read only facts."""

FACT_QUERIES = {
    "documents": "SELECT * FROM documents ORDER BY document_id",
    # The field facts the shape pass expands, in declaration order within each
    # defining document — `seq` is what `ordinal` is derived from, so the
    # ordering is part of the answer rather than a convenience (NFR-1).
    #
    # The two modifiers come through because nothing else can say whether a
    # declared field reaches a payload: a constant bound to the type and a
    # field declared not serialized are as public and as typed as any other,
    # and a pass with nothing to filter on turns both into contract terms
    # nobody wrote. False where a scanner reports no modifiers at all — an
    # absent answer is not a claim that the field is off the wire.
    #
    # A field declared in a type's body only: one a Python method declares
    # (`self.slug: str = ...`, its `enclosing` the method, never a type) is an
    # attribute the call graph reads, never a field a framework puts on the wire
    # (ruling R27), so it is `method_fields`' alone.
    "fields": """
        SELECT symbol, document_id, seq, signature -> 'returns' AS returns,
               coalesce((modifiers ->> 'static')::BOOLEAN, false) AS "static",
               coalesce((modifiers ->> 'transient')::BOOLEAN, false) AS "transient",
               signature -> 'annotation_value' AS annotation_value,
               coalesce((modifiers ->> 'not_required')::BOOLEAN, false) AS not_required,
               coalesce((modifiers ->> 'never_runs')::BOOLEAN, false) AS never_runs
        FROM symbols AS f
        WHERE construct_kind = 'field' AND NOT EXISTS (
            SELECT 1 FROM symbols AS m
            WHERE m.symbol = f.enclosing AND m.construct_kind IN ('method', 'constructor')
        )
        ORDER BY document_id, seq
    """,
    # The attributes a Python method declares (`self.client: HttpClient = ...`): the
    # field facts whose `enclosing` is that method. Their written type is the
    # resolver's, for the owner of a call (A7).
    "method_fields": """
        SELECT symbol, signature -> 'returns' AS returns
        FROM symbols AS f
        WHERE construct_kind = 'field' AND EXISTS (
            SELECT 1 FROM symbols AS m
            WHERE m.symbol = f.enclosing AND m.construct_kind IN ('method', 'constructor')
        )
        ORDER BY document_id, seq
    """,
    # The declared types the facts call enumerations. A reference to an
    # enumeration is indistinguishable from a reference to a record — only the
    # referenced type's own fact carries the construct kind — so the pass reads
    # them all once rather than looking one up per field.
    "enum_types": """
        SELECT symbol FROM symbols WHERE construct_kind = 'enum' ORDER BY symbol
    """,
    # Annotations on one target. Ordered by name so a target carrying two of
    # them is read the same way twice; which one wins is the caller's rule,
    # never this ordering.
    "annotations_of": """
        SELECT annotation, args, type_path FROM annotations WHERE target = ? ORDER BY annotation
    """,
    # Every annotation in the workspace, regardless of target — what a scope
    # rule (D02 §2e) needs: the class or package it was declared on is not the
    # field it claims, so `annotations_of`'s per-field lookup cannot find it.
    # `args` rides along for Task 6's effective-annotations pre-pass
    # (`resolve/effective_annotations.py`), which needs a composing type's
    # own declared attributes and not just which annotation it carries.
    # Ordered so two fields under the same scope read its claim the same way.
    # The ORDER BY must uniquely determine row order: the parallel parquet
    # writer preserves only what the sort fixes, so tied rows land in
    # nondeterministic order. (target, annotation) ties are real — 6 of 11
    # field-checked workspaces carry them (review audit, 2026-09-04) — so
    # this widening is genuine hardening. It is NOT the identified cause of
    # the byte-identity e2e's two observed flakes: that fixture has zero
    # tied groups, and the flake's cause remains unidentified and open.
    "annotations": """
        SELECT target, annotation, args, type_path FROM annotations
        ORDER BY target, annotation, type_path, args
    """,
    # `ordinal` alone would tie across callers; `caller` first is what makes
    # the ordering total, the same reason `shape_fields` orders by
    # `shape_id, ordinal` rather than `ordinal` alone (NFR-1).
    "call_sites": "SELECT * FROM call_sites ORDER BY caller, ordinal",
    # D00 §5's field_write: constructors only, direct traces only — the field
    # resolution ladder's (2F) second rung, joining a `field`-kind argument's
    # symbol back to the parameter it was assigned from. Ordered by `field`
    # so a field written by more than one constructor overload reads its
    # candidates together, `from_parameter` breaking the tie (NFR-1).
    # `value` beside them since 2026-10-18 (`OI-138` cause 2): a write from a CONSTANT
    # carries the constant and no parameter, so `from_parameter` is NULL on those rows and
    # the ladder's own reader skips them. NULLS LAST keeps the parameter writes — the rung
    # that reads this — ahead of the constant ones in the tie-break order (NFR-1).
    "field_writes": (
        "SELECT field, from_parameter, value, written_by, guards, replaceable FROM field_writes "
        # `value` is in the key as well: one method can write one field from several
        # constants, and the other three columns are equal on those rows, so without it the
        # order between them is whatever the engine happens to produce (NFR-1).
        "ORDER BY field, from_parameter NULLS LAST, value::VARCHAR, written_by, guards"
    ),
    # D00 §5's `method_return` (capability 9.18): what each method hands back,
    # one row per return instruction. 2Q's `G3` — cross-method return
    # propagation — is its consumer, and the first one: OI-15 recorded the
    # gap between the fact shipping and a reader existing, and this query is
    # half of closing it.
    #
    # `value` stays JSON and is parsed by the caller, exactly as
    # `call_sites.arguments` is: it is an entry of D00 §5's argument grammar,
    # and a void return's explicit JSON `null` says something a
    # `{"kind":"unresolved"}` does not. Ordered by `method, ordinal` so a
    # method with two `return` statements reads its two answers in
    # instruction order, twice (NFR-1) — the same total ordering
    # `call_sites` takes for the same reason.
    "method_returns": (
        "SELECT method, ordinal, value, guards FROM method_returns ORDER BY method, ordinal"
    ),
    # What each generator yields (`method_return.yielded`, plan 2026-11-08 N10), which the
    # `method_returns` view leaves out: one row per `yield`, in the same order and grammar.
    "method_yields": (
        "SELECT payload ->> 'method' AS method, (payload ->> 'ordinal')::INTEGER AS ordinal, "
        "payload -> 'value' AS value FROM raw_facts WHERE kind = 'method_return' "
        "AND coalesce((payload ->> 'yielded')::BOOLEAN, false) "
        "AND document_id IN (SELECT document_id FROM selected_documents) "
        "ORDER BY method, ordinal"
    ),
    # D00 §5a's PTR carrier: every declared type's own generic supertype
    # reference, keyed by the type's own (module-prefixed) symbol — the
    # `single_call` engine strips the prefix itself, the same way
    # `enum_symbols` does, so this stays a plain projection like every other
    # named query. `json_type(...) NOT IN ('NULL')` is deliberate, not
    # `IS NOT NULL`: DuckDB's `->` returns the JSON scalar `'null'` (a string,
    # not SQL NULL) for a fact that explicitly recorded no supertype, and only
    # a genuinely absent key evaluates to SQL NULL — `IS NOT NULL` alone would
    # keep the explicit-null rows too and hand the engine a supertype to
    # follow that no fact ever carried.
    "supertypes": """
        SELECT payload ->> 'symbol' AS symbol, payload -> 'supertype' AS supertype
        FROM raw_facts
        WHERE kind = 'symbol' AND json_type(payload -> 'supertype') NOT IN ('NULL')
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # `implemented_interfaces`: every class symbol's own declared interfaces,
    # keyed by the type's own (module-prefixed) symbol — Task 10 consumes this
    # the way `single_call` consumes `supertypes` above. Unlike `supertype`,
    # whose Python default is `None` (dumped as the JSON scalar `null`),
    # `interfaces`' default is an empty list — a hand-built or Python-written
    # fact always carries the key, empty or not, so `json_type(...) <> 'NULL'`
    # would keep every symbol. `json_array_length(...) > 0` excludes both a
    # genuinely absent key (SQL NULL propagates through the comparison) and an
    # explicit empty array the same way, which is what "a class implementing
    # none" must mean regardless of which writer produced the fact.
    "implementations": """
        SELECT payload ->> 'symbol' AS symbol, payload -> 'interfaces' AS interfaces,
               payload ->> 'construct_kind' AS construct_kind
        FROM raw_facts
        WHERE kind = 'symbol' AND json_array_length(payload -> 'interfaces') > 0
          AND document_id IN (SELECT document_id FROM selected_documents)
        UNION ALL
        SELECT payload ->> 'symbol' AS symbol, payload -> 'interfaces' AS interfaces,
               payload ->> 'construct_kind' AS construct_kind
        FROM raw_facts
        WHERE kind = 'type_header' AND json_array_length(payload -> 'interfaces') > 0
        ORDER BY symbol
    """,
    # Capability 9.13's own erased-superclass carrier (2O design §1b, Task 5):
    # every class symbol that declares one, keyed by the class's own
    # (module-prefixed) symbol, its `superclass` alongside it — unlike
    # `interfaces` above, both sides arrive ALREADY module-prefixed in the
    # real emitted fact (`ClassScanner`'s `erasedSuperclassJson` writes the
    # full symbol form directly, not the bare descriptor `interfaces`
    # entries carry), so no strip-then-reprefix step is needed at either
    # side of a join against `symbols`/`superclasses` itself. A plain TEXT
    # field, not a JSON one — `payload ->> 'superclass'` alone already
    # excludes an absent key (SQL NULL) the way `supertype`'s own
    # `json_type(...) NOT IN ('NULL')` guard has to spell out, because
    # `superclass` was never given a `null`-writing Python default the way
    # `supertype`'s PTR carrier was (D00 §5a). `supertype_derived`'s own
    # "the extends target is itself in the module's facts" test reads this
    # alongside `declared_symbols`. The parens around `(payload ->>
    # 'superclass')` are load-bearing, not stylistic: this DuckDB build binds
    # `AND` tighter than a bare `->>` immediately after it, so
    # `kind = 'symbol' AND payload ->> 'superclass' IS NOT NULL` parses as
    # `(kind = 'symbol' AND payload) ->> 'superclass' IS NOT NULL` and fails
    # casting the JSON `payload` column to a boolean — reproduced directly
    # against `raw_facts` before this fix landed, not a guess.
    # **`type_header` facts are unioned in here and in `implementations`, and NOWHERE
    # else** (D00 §5, 2026-10-21). They are the superclass, interfaces and class-level
    # annotations of every DEPENDENCY type this module refers to, read from the class file's
    # header in the resolved classpath — so a module exception extending a library exception
    # reaches `Throwable`, and `type_hierarchy`'s walk no longer stops at the first class in
    # a jar. They are a kind of their own rather than `symbol` facts precisely so that the
    # engines minting endpoint rows from declarations (`symbols`, `annotations`) cannot see
    # a library's `@RestController` or `CrudRepository` through them: a header-read type is
    # in the LATTICE and nowhere else, and `declared_symbols` still does not list it, which
    # keeps `type_hierarchy.scanned` and `method_resolution` saying — truthfully — that its
    # methods were never read.
    "superclasses": """
        SELECT payload ->> 'symbol' AS symbol, payload ->> 'superclass' AS superclass
        FROM raw_facts
        WHERE kind = 'symbol' AND (payload ->> 'superclass') IS NOT NULL
          AND document_id IN (SELECT document_id FROM selected_documents)
        UNION ALL
        SELECT payload ->> 'symbol' AS symbol, payload ->> 'superclass' AS superclass
        FROM raw_facts
        WHERE kind = 'type_header' AND (payload ->> 'superclass') IS NOT NULL
        ORDER BY symbol
    """,
    # Every static body a compiler-emitted holder of an interface's default
    # method bodies carries (D00 §5, the delivery register's `DefaultImpls`
    # item): the body's own module-prefixed symbol, the interface its holder
    # stands for (`implements_default_of`, module-prefixed as `superclass`
    # above is), the interface method's NAME (`bridge_of`) and the body's
    # `signature`, whose first parameter is the interface instance. Neither key
    # is projected by `symbols`, so this reads `raw_facts` the way
    # `superclasses` does. The join to the enclosing type's own fact is what
    # keeps an ordinary `$default` bridge — which carries `bridge_of` too, on
    # every data class — out: only a method whose TYPE carries
    # `implements_default_of` is a holder body. `dispatch.py` reads this and
    # nothing else does.
    # A `DefaultImpls` holder and its bodies are facts, read once per resolve like
    # every other declaration (the merge of the delivery branch added the query).
    "default_bodies": """
        SELECT m.payload ->> 'symbol'               AS symbol,
               t.payload ->> 'implements_default_of' AS interface,
               m.payload ->> 'bridge_of'            AS stands_for,
               m.payload ->  'signature'            AS signature
        FROM raw_facts m
        JOIN raw_facts t
          ON t.kind = 'symbol'
         AND (t.payload ->> 'symbol') = (m.payload ->> 'enclosing')
         AND (t.payload ->> 'implements_default_of') IS NOT NULL
        WHERE m.kind = 'symbol' AND (m.payload ->> 'bridge_of') IS NOT NULL
          AND m.document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # Spec 2026-09-19 §3a. Every method fact carrying `bridge_of` — module and library
    # documents alike — with the name of the function it stands for, which is what
    # `resolve/effective_calls.py` needs to re-target a call to a compiler-emitted
    # default-argument bridge: the site's own target names the bridge, this says which
    # function, and `method_declarations` says whether the sibling exists and is static.
    # `symbols` does not project `bridge_of`, so this reads `raw_facts` as `default_bodies`
    # does. Ordered on the symbol (NFR-1).
    # A default-argument bridge's own fact, read once per resolve by the call-site
    # projection (spec 2026-09-19 §3a).
    "bridge_declarations": """
        SELECT m.payload ->> 'symbol'    AS symbol,
               m.payload ->> 'bridge_of' AS bridge_of
        FROM raw_facts m
        WHERE m.kind = 'symbol' AND (m.payload ->> 'bridge_of') IS NOT NULL
          AND m.document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # Spec 2026-09-19 §3b (R2). Every type fact carrying `lambda_body` — the extractor's
    # statement that this class is a compiled lambda and which method holds its body —
    # which is what `resolve/effective_calls.py` needs to hand an `instance` argument of
    # that class to the engines as the `lambda` it is. Read from `raw_facts` as
    # `bridge_declarations` is, for the same reason: `symbols` does not project the key.
    # Ordered on the symbol (NFR-1).
    # A class-compiled lambda's type fact, read once per resolve by the same
    # projection (spec 2026-09-19 §3b).
    "lambda_bodies": """
        SELECT payload ->> 'symbol' AS symbol, payload ->> 'lambda_body' AS body
        FROM raw_facts
        WHERE kind = 'symbol' AND (payload ->> 'lambda_body') IS NOT NULL
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # Every declared method's own enclosing type and visibility (2O design
    # §1b, Task 5): `method_declarations` below carries `signature` instead,
    # which this join has no use for, and `method_symbols` carries neither
    # `enclosing` nor `visibility` at all — `supertype_derived`'s own
    # `overridden_public_methods` evidence needs both, to tell an
    # implementer's own override from an unrelated same-named method
    # elsewhere in the module AND to gate it on visibility (D00 §5, `Visibility`'s
    # four members — `G-73` — the same column `mapping.members: public_methods`
    # already reads SQL-side in `derive_endpoints.sql`). Both `symbol` and `enclosing`
    # share the module-prefixed coordinate space `effective_annotations.py`'s
    # own `method_declarations` join already relies on. Ordered by symbol for
    # the same reason every other declaration-level query here is.
    #
    # `static` comes through for the same reason it does on `fields` above —
    # the declaring language is the only thing that can say it, and a reader
    # enumerating an interface's exposed members has to tell a member bound to
    # the TYPE from one bound to an instance. `derived_resource` is that reader
    # (fix round 3, I-3): a `static` helper on a Spring Data repository is not
    # a query method, and deriving a `/search/` route for one publishes a URL
    # the framework does not serve. False where a scanner reports no modifiers
    # at all — an absent answer is not a claim that the method is static.
    # `abstract` is for the same reader: a method with a body is not a query
    # method (OI-612). True where no modifiers are reported, for the same reason.
    "method_visibility": """
        SELECT symbol, enclosing, visibility,
               coalesce((modifiers ->> 'static')::BOOLEAN, false) AS "static",
               coalesce((modifiers ->> 'abstract')::BOOLEAN, true) AS "abstract"
        FROM symbols
        WHERE construct_kind = 'method' ORDER BY symbol
    """,
    # Every `declared_shape` fact (2G design §3), keyed by its own `symbol` —
    # the generated class a compiled schema type travels as, or the schema's
    # own full name for a source-origin one — with its `fields` JSON array
    # carried through verbatim for the expansion pass to project. Only the
    # columns expansion actually reads: `schema_name`/`schema_format`/`origin`
    # are DR-4 precedence's own concern, already settled upstream (`analyze`'s
    # `_prefer_compiled`) before a fact ever reaches this table — reselecting
    # `origin` here would read as if precedence lived in this query too.
    # Ordered by `(symbol, document_id)`, the same tiebreak the interpreter's
    # own sort uses for a symbol that legitimately arrives twice (a shared
    # nested type inlined into more than one schema payload), so which
    # occurrence wins a dict keyed on `symbol` never depends on read order
    # (NFR-1).
    # `schema_format` is the format ladder's rung 4 (2G design §5): the
    # schema that described this shape is the only thing that can say which
    # wire format the payload's own TYPE suggests. `role` is 2H's
    # `schema_operations` engine (D02 §2, 2H design §3): the operation root a
    # type serves, where its schema names one — re-added here WITH a consumer,
    # which is the rule the 2G trim enforced, and read by nothing else.
    # `operation` (2O design §1a) is that same engine's consumer, one role
    # later: the `{input_ref, output_ref, client_streaming, server_streaming}`
    # sub-record a `role == "operation"` shape carries, SQL NULL for every
    # other shape (the amendment added the key; it did not fill it
    # retroactively). `schema_name`/`origin` stay unselected — DR-4 precedence
    # is settled upstream, in `analyze`'s `_prefer_compiled`, before a fact
    # reaches this table.
    "declared_shapes": """
        SELECT payload ->> 'symbol'        AS symbol,
               payload ->> 'evidence'      AS evidence,
               payload ->> 'schema_format' AS schema_format,
               payload ->> 'role'          AS role,
               payload ->  'operation'     AS operation,
               payload ->  'fields'        AS fields,
               -- F4 §5.2 (W24). `schema_operations` mints rows with NO handler and no
               -- caller — its own docstring's "the schema names no code" — so
               -- `drop_borrowed_endpoints.sql` has nothing on such a row to key on.
               -- The tier is projected here instead, and that engine filters its own
               -- roots: a dependency's `.proto` describes the DEPENDENCY's service,
               -- and publishing its operations as this module's API is the same
               -- fabrication by a route the delete cannot reach.
               (SELECT d.origin_tier FROM documents d
                 WHERE d.document_id = raw_facts.document_id) AS origin_tier
        FROM raw_facts WHERE kind = 'declared_shape'
        ORDER BY symbol, document_id
    """,
    # Every declared method symbol, module-prefixed exactly as the fact wrote
    # it — what `interface_implementation` joins a receiver back to (D02 §2's
    # handler rule). A registration's own receiver argument carries only the
    # BARE descriptor (D00 §5a: a call argument never repeats the module
    # coordinates), so a handler built by concatenating that descriptor with
    # the catalog's method name would name no symbol any fact ever emitted;
    # the engine matches against these instead and writes the row it found,
    # verbatim. Ordered by symbol so a type declaring two overloads of the
    # handler method is read the same way twice (NFR-1).
    #
    # A handler may be a method OR a free function (D00 §4) — the same
    # widening `derive_endpoints.sql` already carries; the JVM extractor
    # emits no `function`, so today's behavior is unchanged.
    "method_symbols": """
        SELECT symbol FROM symbols WHERE construct_kind IN ('method', 'function') ORDER BY symbol
    """,
    # Annotation TYPE symbols — checkpoint item (2): an annotation type
    # compiles to `construct_kind: "interface"` (there is no dedicated
    # `annotation` kind), so this is the cheapest correct source for Task
    # 6's "module-local" test (`resolve/effective_annotations.py`): a
    # composed annotation's own type symbol must appear here before its
    # meta-annotations are followed at all — the jar half (D02 §7) never
    # does. `method_symbols` above cannot serve this; a composing type is
    # never a method.
    # BOTH kinds, and `annotation` is the one this exists for: an `@interface`
    # reported `construct_kind: "interface"` until W7 read `ACC_ANNOTATION`, which
    # is why the query is named for the kind it was never really about. Dropping
    # `annotation` here loses every composed mapping — measured on the fixture,
    # `@ApiGet` and `@OrderTopicListener` took `GET /api/composed`, `GET /composed`
    # and the `composed-orders` listener with them. Plain interfaces stay in the
    # set because they were always in it and nothing measured says they should go.
    "interface_symbols": """
        SELECT symbol FROM symbols
        WHERE construct_kind IN ('interface', 'annotation') ORDER BY symbol
    """,
    # Every declared type nothing can instantiate: an interface or annotation type, or
    # a class whose own modifiers say `abstract` (D00 §5a, W7). Ruling 8 of the
    # 2026-10-30 object-identity design reads it — an abstract class is no bean and no
    # resource, so it serves none of the mappings it inherits. A class from a scanner
    # that reports no modifiers reads as concrete: the catalog's type gate still has to
    # admit it before anything derives.
    "abstract_types": """
        SELECT symbol FROM symbols
        WHERE construct_kind IN ('interface', 'annotation')
           OR (construct_kind = 'class'
               AND coalesce((modifiers ->> 'abstract')::BOOLEAN, false))
        ORDER BY symbol
    """,
    # Every declared method's own enclosing type and signature JSON,
    # module-prefixed exactly as the fact wrote them (D00 §5a) — checkpoint
    # item (4)'s inheritance join needs both, and `method_symbols` above
    # cannot serve it: `enclosing` places a candidate within its declaring
    # type at all (interface, implementer, or a scanned ancestor further up
    # the chain), and `signature` is what the structural bridge rule
    # (`resolve/effective_annotations.py`'s `inherited_rows`) compares a
    # same-name sibling's parameter/return types against. Ordered by symbol
    # for the same reason `method_symbols` is.
    #
    # `construct_kind = 'method'`, deliberately not `'function'` too (unlike
    # `method_symbols` above, which is a plain call-registration lookup a
    # free function could equally satisfy): inheritance needs `enclosing` to
    # place a candidate within a declaring type at all, and a free function
    # has none — there is no hierarchy for it to inherit through, so
    # widening this query to `IN ('method', 'function')` would only ever add
    # rows this pass's own `enclosing IS NULL` guard immediately drops.
    # `modifiers` carries D00 §5a's `synthetic`, which folds in `ACC_BRIDGE`
    # because javac sets the two together. The effective-annotations walk needs
    # it to tell a method a human wrote from the forwarder javac generates
    # beside it — a distinction it used to infer from the two having the same
    # name and different return types, which sees a covariant bridge and is
    # blind to a generic-parameter one.
    #
    # One symbol can have several rows (a Python `@overload` stub and its implementation),
    # and a sort on the symbol alone gave them in another order in each run (ruling R29):
    # `document_id, seq` keeps them in file order.
    "method_declarations": """
        SELECT symbol, enclosing, signature, modifiers FROM symbols
        WHERE construct_kind = 'method' ORDER BY symbol, document_id, seq
    """,
    # F4 §5.2 (W26). The same method rows as `method_declarations` above PLUS
    # `visibility`, for shape expansion's bean-accessor fallback: a payload type whose
    # fields yield no wire contract is described from its public accessors instead, and
    # "public" is the half neither existing query carries beside a signature.
    # `method_declarations` has the signature and no visibility; `method_visibility` has
    # the visibility and no signature. Joining the two in Python would make the accessor
    # set depend on two queries agreeing about which rows exist, which is a second place
    # for the answer to be wrong. Widening `method_declarations` itself would change what
    # its existing readers select, the reason `declared_symbols_with_documents` was added
    # beside `declared_symbols` rather than replacing it.
    # Narrowed here rather than in Python because these three are the ACCESSOR's own
    # definition, not one shape model's opinion: a `serialization.accessors` entry
    # constrains the method NAME and optionally its return's wire type, so it can narrow
    # this set further but can never make a private, parameterised or `void` method an
    # accessor. Pushing them down is what keeps the pass from parsing the `signature`
    # JSON of every method in the workspace — on `mall-admin` that is tens of thousands
    # of rows, and this runs once per catalog.
    #
    # **The no-value test is on `wire_type`, not on the key's presence**, and the first
    # version got that wrong (W26 review). `json_type(... -> 'returns') NOT IN ('NULL')`
    # reads as "the scanner omitted the key for a method that returns nothing", and no
    # scanner does that: `returns` is ALWAYS written, and a no-value one is a JSON OBJECT
    # like any other. Six such methods passed this filter on the fixture, and one named
    # `getNothing` would have reached `shape_fields` as a field called `nothing` with
    # `wire_type: ''` — a value outside D00 §5b's vocabulary, in the export.
    #
    # `wire_type = ''` is the projection's own answer for "reaches no wire type at all",
    # and it covers both the no-value return and the uninstantiable placeholder TYPE
    # beside it, which a test on the type's own name would have let through. Asking the
    # projection rather than the name is also what keeps a language's spelling out of
    # this layer (`test_language_confinement`).
    #
    # `visibility` is in the WHERE and NOT in the SELECT: the narrowing is this query's
    # whole contribution over `method_declarations`, and no reader wants the value back.
    # It was projected until W26's review, which read the comment above as saying the
    # column travels to the caller.
    "accessor_declarations": """
        SELECT symbol, enclosing, signature, modifiers FROM symbols
        WHERE construct_kind = 'method'
          AND visibility = 'public'
          AND coalesce(signature -> 'returns' ->> 'wire_type', '') <> ''
          AND coalesce(json_array_length(signature -> 'parameters'), 0) = 0
        ORDER BY symbol, document_id, seq
    """,
    # Every declared constructor's own enclosing type and signature JSON —
    # the field ladder's rung 2 (2F design §4). A `field_write` fact names
    # the parameter INDEX a field was assigned from and nothing else, and a
    # constructor PARAMETER's own annotations live only inside this
    # signature: they are never emitted as their own `annotation` fact (Task
    # 6 checkpoint item (3)), so the `annotations` view cannot serve this and
    # `method_declarations` above never sees a constructor at all. Ordered by
    # symbol so a type declaring two overloads reads its candidates in the
    # same order twice (NFR-1); `document_id, seq` keeps several rows of one symbol (a
    # Python `@overload` stub and its implementation) in file order, and `modifiers` says
    # which is a stub (ruling R29).
    "constructor_declarations": """
        SELECT symbol, enclosing, signature, modifiers FROM symbols
        WHERE construct_kind = 'constructor' ORDER BY symbol, document_id, seq
    """,
    # Every declared symbol, whatever its construct kind — the one thing
    # `application/enrich/validate.py` needs to answer "does this exist?" about
    # a member a claim names or a node a diagram draws (2K design §6). The
    # kind-filtered queries above cannot serve it: a component's members are
    # types, methods and fields together, and asking three queries to rebuild
    # one set would make the answer depend on which kinds were remembered.
    # One column, because existence is the whole question. Ordered by symbol
    # for NFR-1, like every other projection here.
    "declared_symbols": "SELECT symbol FROM symbols ORDER BY symbol",
    # The class-level annotations a `type_header` carries, flattened to the `annotations`
    # view's own columns so a consumer can treat the two sources alike. Read by
    # `error_advice` alone, for `@ResponseStatus` on a handled exception's class — the one
    # engine that asks a TYPE question of an annotation rather than minting a row from it.
    # Deliberately not folded into the `annotations` view: that view is what every endpoint
    # engine scans for declarations, and a dependency's class-level annotations must not
    # appear there (the `superclasses` note above says why).
    # Every dependency type whose class-file header was read (D00 §5 `type_header`): the
    # types whose place in the hierarchy is KNOWN although the module did not compile them.
    # Read by the bean ladder, which must tell a type it read and found unrelated from a
    # type it never read (spec 2026-11-05 di-recipe-hop, Task 4 review).
    "type_headers": """
        SELECT payload ->> 'symbol' AS symbol, payload ->> 'construct_kind' AS construct_kind
        FROM raw_facts
        WHERE kind = 'type_header'
        ORDER BY symbol
    """,
    # The types this module compiled and those of the reactor siblings it builds with
    # (`ModuleFact.sibling_coordinates`): no dependency on the classpath extends one of them,
    # because a dependency does not depend on the module. An opted-in library
    # (`extract_libraries`) is scanned too but is not here: another dependency may extend it.
    # The module's own types and its siblings' (`symbols` and `documents`, both facts).
    "own_types": """
        SELECT s.symbol
        FROM symbols s
        JOIN documents d ON d.document_id = s.document_id
        WHERE d.origin_tier = 'module_output'
           OR d.origin IN (
               SELECT unnest(from_json(payload -> 'sibling_coordinates', '["VARCHAR"]'))
               FROM raw_facts WHERE kind = 'module'
           )
        ORDER BY s.symbol
    """,
    # The Python headers whose class body was read (D00 §5 `type_header`, fact schema 12), each
    # with the functions it defines; the body's names are the header document's own `symbol`
    # facts. Read by shape expansion (plan 2026-11-08 task 9c); no endpoint engine reads it.
    "type_header_bodies": """
        SELECT payload ->> 'symbol' AS symbol, payload -> 'methods' AS methods
        FROM raw_facts
        WHERE kind = 'type_header' AND (payload -> 'methods') IS NOT NULL
        ORDER BY symbol
    """,
    # The Python module types (`construct_kind: module`, D00 §5a): an attribute read off a
    # module is not a class attribute's, so no descriptor's `__get__` runs (task 9c re-review N1).
    "module_types": """
        SELECT symbol FROM symbols WHERE construct_kind = 'module' ORDER BY symbol
    """,
    # Each class statement's keyword arguments (fact schema 12, task 9c review C1): a module
    # class's off its `symbol` fact, a library class's off its type header.
    "class_keywords": """
        SELECT payload ->> 'symbol' AS symbol, payload -> 'keywords' AS keywords
        FROM raw_facts
        WHERE kind = 'symbol' AND (payload -> 'keywords') IS NOT NULL
          AND document_id IN (SELECT document_id FROM selected_documents)
        UNION ALL
        SELECT payload ->> 'symbol' AS symbol, payload -> 'keywords' AS keywords
        FROM raw_facts
        WHERE kind = 'type_header' AND (payload -> 'keywords') IS NOT NULL
        ORDER BY symbol
    """,
    # The class-level annotations of header-read dependency types (D00 §5
    # `type_header`): a read over `raw_facts` alone, so cached per load like every
    # other fact query — the cache rule test is what said so.
    "type_header_annotations": """
        SELECT payload ->> 'symbol'          AS target,
               use ->> 'annotation'          AS annotation,
               use ->  'args'                AS args
        FROM raw_facts, UNNEST(from_json(payload -> 'annotations', '["JSON"]')) AS t(use)
        WHERE kind = 'type_header'
        ORDER BY target, annotation
    """,
    # W4b: JVMS 4.7.28's `NestHost` — the TOP-LEVEL type whose nest a nested type
    # belongs to, which three engines had been deriving by splitting a binary name
    # on `$`. Only a nested type above a certain class-file version carries it, so
    # this is a partial map by construction and its reader falls back rather than
    # treating an absent row as "already top-level".
    "nest_hosts": """
        SELECT payload ->> 'symbol' AS symbol, payload ->> 'nest_host' AS nest_host
        FROM raw_facts
        WHERE kind = 'symbol' AND (payload ->> 'nest_host') IS NOT NULL
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # Every declared INTERFACE with the three things a supertype-shaped match
    # asks of it (2O design §2a, Task 6): its own visibility, its erased
    # superinterfaces, and capability 9.14's parameterized references to them.
    # Read from `raw_facts` rather than the `symbols` view because that view
    # projects neither list — and both are needed together: `interfaces` is
    # what the closure walk follows, `generic_interfaces` the only place a
    # superinterface's TYPE ARGUMENTS survive (`interfaces` erases
    # `CrudRepository<Order, Long>` to a bare symbol), and joining two queries
    # on symbol would only rebuild this row.
    #
    # `generic_interfaces` is SQL NULL for a class the extractor found nothing
    # generic on — the emitter writes the key only when it has one — which is
    # a different absence from an empty array and is read as the same "nothing
    # parameterized here" by the caller.
    "interface_declarations": """
        SELECT payload ->> 'symbol'            AS symbol,
               payload ->> 'visibility'        AS visibility,
               payload -> 'interfaces'         AS interfaces,
               payload -> 'generic_interfaces' AS generic_interfaces
        FROM raw_facts
        WHERE kind = 'symbol' AND (payload ->> 'construct_kind') = 'interface'
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # The programs the module's build declares (D00 §5 `module.entry_points`, design
    # 2026-11-06-reading-decorators §7a), each name with its target as written, projected
    # whole as the coordinates are below. NULL on a JVM module and on facts that predate it.
    "entry_points": """
        SELECT payload ->> 'module_id' AS module_id, payload -> 'entry_points' AS entry_points
        FROM raw_facts WHERE kind = 'module'
        ORDER BY module_id
    """,
    # How a method is looked up in the analysed module (D00 §5 `module.lookup`), as the
    # module fact names the rule. Read by `resolve/dispatch.py`.
    "lookup_rules": """
        SELECT payload ->> 'module_id' AS module_id, payload ->> 'lookup' AS lookup
        FROM raw_facts WHERE kind = 'module'
        ORDER BY module_id
    """,
    # The Python classes whose written parents were not all read (`parents_unread`): method
    # lookup ends where the parent not read comes in. Read by `resolve/dispatch.py`.
    "parents_unread": """
        SELECT payload ->> 'symbol' AS symbol
        FROM raw_facts
        WHERE kind = 'symbol' AND json_type(payload -> 'parents_unread') = 'OBJECT'
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # D00 §5's `module` fact, as the one question a catalog asks of it today
    # (2O design §2a, ruling R9): which `groupId:artifactId` coordinates this
    # module's build declares. The JSON array is projected whole and parsed by
    # the reader, the same way `implementations` hands `interfaces` over —
    # unnesting it here would need a second column to keep the ordering
    # deterministic, and the list is small enough that the reader's own set is
    # cheaper. NO ROW AT ALL is the honest answer for a workspace whose facts
    # predate the module fact, or one a test built by hand, and it is a
    # DIFFERENT answer from an empty array (a build that declares nothing) —
    # which is why the gate distinguishes them.
    # `dependency_versions` rides the same row (F1): the version each of those
    # coordinates resolved to, projected whole for the same reason the
    # coordinates are. A coordinate ABSENT from the map is a version this
    # analysis could not read, which is a different answer from a dependency
    # with no version — so a reader scoping a rule to a version must treat the
    # absence as unanswerable, exactly as the gate treats a missing row.
    "module_dependencies": """
        SELECT payload ->> 'module_id'            AS module_id,
               payload -> 'dependency_coordinates' AS dependency_coordinates,
               payload -> 'dependency_versions'    AS dependency_versions,
               -- Who answered for the two above (spec 2026-10-21 §3c): `maven` or `gradle`
               -- means the build tool's own resolved set, transitives included, and an
               -- absence from it is a real absence; `declared` means a build-file parse.
               payload ->> 'dependency_source'     AS dependency_source
        FROM raw_facts WHERE kind = 'module'
        ORDER BY module_id
    """,
    # `documents` counts class files this module BUILT; the one synthetic document holding
    # every `type_header` fact is not one, so it is left out here and counted on its own as
    # `type_headers` — the number of dependency types whose header was read.
    "coverage": """
        SELECT count(*) FILTER (WHERE NOT header_only)                AS documents,
               sum(CASE WHEN partial AND NOT header_only THEN 1 ELSE 0 END) AS partial_documents,
               (SELECT count(*) FROM raw_facts WHERE kind = 'type_header') AS type_headers,
               -- The other half of that number (spec 2026-10-21 §3e): named types the read
               -- found in no archive, off the header document that holds the read.
               (SELECT coalesce(max(type_headers_unlocated), 0) FROM documents
                WHERE header_only)                                    AS type_headers_unlocated
        FROM documents
    """,
    # `resolve/config.py`'s own input: every config_entry, in declaration
    # order within its document (`config_entries.seq`, D00 §5c) and its
    # document ahead of that (`document_id`) so a multi-document file's own
    # documents are read together, `doc_index` breaking the tie between them
    # — the same NFR-1 ordering role `call_sites`'s `caller, ordinal` plays.
    "config_entries": "SELECT * FROM config_entries ORDER BY document_id, doc_index, seq",
    # Every symbol that came out of an extracted LIBRARY rather than the
    # module's own output, with the coordinate it came from (D00 §2's
    # `origin`). Read by the renderer, which has to mark a row a library
    # contributed: an endpoint row names a handler or a caller and nothing
    # else, so the attribution has to be joined back through the document the
    # symbol was declared in.
    #
    # Joined through the `documents` view, which projects `origin` for the
    # bundle's sake anyway (schema.sql's own note): one projection, read by the
    # renderer and exported, rather than a second extraction that could drift
    # from it. `origin` is absent — hence NULL here — on a module's own
    # document, so `IS NOT NULL` is the whole filter. Ordered by symbol for
    # NFR-1.
    "library_symbols": """
        SELECT s.symbol AS symbol, d.origin AS origin
        FROM symbols s
        JOIN documents d ON d.document_id = s.document_id
        WHERE d.origin IS NOT NULL
        ORDER BY symbol
    """,
    # Every symbol of the header document (D00 §5 `type_header`): the library bodies a module
    # class's lookup order has read (fact schema 22). F4 §5.2 (W24): nobody asked for them, so
    # a row registered in one is the library's, never published (`drop_borrowed_endpoints.sql`,
    # and at source where a row carries no caller). Not a symbol the library's own document
    # holds too: the module opted into that library, and its rows were asked for (R9).
    "header_symbols": """
        SELECT s.symbol AS symbol
        FROM symbols s
        JOIN documents d ON d.document_id = s.document_id
        GROUP BY s.symbol
        HAVING bool_and(d.header_only)
        ORDER BY symbol
    """,
    # 2Q `G4`'s call graph. `caller, ordinal` alone is not total — a site whose
    # dispatch narrowed to two bodies is two rows — so `target` and `callee`
    # close it; `callee` is last because it is the column those two rows differ
    # in, and NULLs sort together at one end rather than interleaving (NFR-1).
    #
    # Ordered by `ordinal` within a caller and NOT by anything else first,
    # because that order is the answer: it is the control-flow position the
    # statements were written in, and it is what gives a walk over these rows
    # its nesting.
    # F3 §4.2's two resolution tables. Ordered by their own search order rather than
    # alphabetically: `position` is what decides which ancestor answered, so a reader
    # sorting these rows any other way is reading them wrong.
    # F4 §5.2 (W25). The formal type parameters a generic declaration introduces, in
    # DECLARATION ORDER — which is what binds them to a reference's own `arguments`:
    # `CommonResult<T>` seen as `CommonResult<UmsAdmin>` binds `T` to `UmsAdmin` by
    # position, and a list that lost its order would bind the wrong one silently.
    # Emitted only where a declaration HAS parameters (`ClassScanner`'s "nothing
    # generic, nothing captured" rule), so an absent row means a non-generic type.
    # A declared symbol with the document that declared it, so a consumer can ask where
    # a type came from (W25's `shapes.origin_tier`). `declared_symbols` answers the
    # symbol alone, and widening it would change what every existing reader gets.
    "declared_symbols_with_documents": ("SELECT symbol, document_id FROM symbols ORDER BY symbol"),
    # F8 §9.3 (W35). Everything the index needs to PLACE a symbol, in one query: the
    # symbol, the document that declared it, its kind and enclosing type, and the line
    # extent `LineNumberTable` gave it.
    #
    # Its own query rather than widening `declared_symbols_with_documents`, whose two
    # readers want exactly two columns — the reason `declared_symbols_with_documents` was
    # added beside `declared_symbols` rather than replacing it.
    #
    # `line_start`/`line_end` are 0 where the class file states none, which for a TYPE or a
    # FIELD is always: neither carries a `LineNumberTable`. The index turns that 0 into a
    # NULL, because "the class file does not say" and "line zero" are different things.
    # F8 §9.3 (W35). Every document's path AND where its class file was read from, which
    # is what lets the index reach a SIBLING module's sources: the sibling's own root is
    # the parent of its `target/classes`, and nothing else in the workspace names it.
    "located_documents": """
        SELECT document_id, relative_path, origin_entry FROM documents ORDER BY document_id
    """,
    # F8 §9.3 (W36 review). The annotation view WITH its document, which is what places an
    # annotation whose target is not a symbol: a package declaration
    # (`…/package-info#`) has no symbol row of its own, so `NullMarked` — a scope rule
    # covering every type in the package — came out of the index with `file: null`.
    "located_annotations": """
        SELECT target, annotation, document_id FROM annotations
        ORDER BY target, annotation, document_id
    """,
    "located_symbols": """
        SELECT symbol, document_id, construct_kind, enclosing, line_start, line_end
        FROM symbols ORDER BY symbol
    """,
    "type_parameters": """
        SELECT payload ->> 'symbol'         AS symbol,
               payload ->  'type_parameters' AS type_parameters
        FROM raw_facts
        WHERE kind = 'symbol'
          AND json_type(payload -> 'type_parameters') NOT IN ('NULL')
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # Each class's written parents with their type arguments (D00 §5a `supertype` and
    # `generic_interfaces`), for mapping a generic class's type parameters through its
    # subclasses (OI-324 part 2). A class with no generic parent has no row.
    "generic_bases": """
        SELECT payload ->> 'symbol'            AS symbol,
               payload -> 'supertype'          AS supertype,
               payload -> 'generic_interfaces' AS generic_interfaces
        FROM raw_facts
        WHERE kind = 'symbol'
          AND (json_type(payload -> 'supertype') NOT IN ('NULL')
               OR json_array_length(payload -> 'generic_interfaces') > 0)
          AND document_id IN (SELECT document_id FROM selected_documents)
        ORDER BY symbol
    """,
    # A Python type header's type parameters and generic parents (fact schema 29, U1), the
    # keys `type_parameters` and `generic_bases` read off a module class's `symbol` fact.
    # A Python header's type parameters and generic parents (U1): `raw_facts` alone.
    "header_generics": """
        SELECT payload ->> 'symbol'            AS symbol,
               payload -> 'type_parameters'    AS type_parameters,
               payload -> 'supertype'          AS supertype,
               payload -> 'generic_interfaces' AS generic_interfaces
        FROM raw_facts
        WHERE kind = 'type_header'
          AND ((payload -> 'type_parameters') IS NOT NULL
               OR (payload -> 'supertype') IS NOT NULL
               OR (payload -> 'generic_interfaces') IS NOT NULL)
        ORDER BY symbol
    """,
    # OI-368: the call sites that run under a test of their own body (D00 §5 `guards`), and
    # the calls that run each method, read once per resolve (`registration_conditions`).
    # The call sites under a test of their own body (OI-368): `call_sites` alone.
    "call_site_guards": """
        SELECT caller, ordinal, guards FROM call_sites WHERE guards IS NOT NULL
        ORDER BY caller, ordinal
    """,
    # Fact schema 23 (OI-508, OI-509): the tests a field write runs under, each set once per
    # writing method (D00 §5 `field_write.guards`), read beside `call_site_guards`.
    # The field writes under a test of their own body: `field_writes` alone.
    "field_write_guards": """
        SELECT DISTINCT written_by, guards FROM field_writes
        WHERE guards IS NOT NULL AND written_by IS NOT NULL
        ORDER BY written_by, guards
    """,
    # Fact schema 24 (OI-532): the tests a return runs under, each set once per method (D00 §5
    # `method_return.guards`), read beside `field_write_guards`.
    # The returns under a test of their own body: `method_returns` alone.
    "method_return_guards": """
        SELECT DISTINCT method, guards FROM method_returns
        WHERE guards IS NOT NULL
        ORDER BY method, guards
    """,
    # Spec 2026-10-22-boundary-vocabulary-and-diff §5 (FR-24): the six in-process questions
    # `application/query/questions.py` answers, each ONE read (GUIDELINES §8.7) and the walk
    # behind `impact` one read per hop of its frontier, never one per symbol it reaches.
    #
    # A symbol is placed by its declaring document's path and the line extent its fact
    # gives. A line of 0 is the class file stating none — always so for a type or a field —
    # and comes back NULL, the export index's own rule (`located_symbols` above).
    #
    # `type_hierarchy` and a signature name a type BARE (D00 §5a) while `symbols`,
    # `call_edges.caller` and `.callee` carry the module coordinates, so the caller hands a
    # type over bare and a hierarchy row joins `symbols` on the symbol's last
    # space-separated token, as `boundary_shape_documents` does. Every answer is ordered on
    # the symbol, then the file, so a symbol two documents declare is two rows in a fixed
    # order (NFR-1).
    "question_source": """
        SELECT s.symbol AS symbol, d.relative_path AS file,
               nullif(s.line_start, 0) AS line_start, nullif(s.line_end, 0) AS line_end
        FROM symbols s JOIN documents d ON d.document_id = s.document_id
        WHERE s.symbol = ?
        ORDER BY symbol, file
    """,
    # A type's own members — what `impact` of a type seeds its walk with beside the type,
    # because a change to the type is a change to what its members' callers depend on.
    "question_members": """
        SELECT symbol FROM symbols WHERE enclosing = ? ORDER BY symbol
    """,
    # A cheap read of what `analyze` already loaded — for `render`, which
    # queries the workspace instead of reloading fact files from disk.
    "facts": "SELECT count(*) AS facts FROM raw_facts",
    # Which documents survived multi-release selection (W3c). Its own named
    # query so the export and any reader ask the same question, ordered so the
    # answer is stable between runs (NFR-1).
    "selected_documents": "SELECT * FROM selected_documents ORDER BY document_id",
    # D00 §5's `constant` (W4), which had no producer until `ConstantValue` was
    # read. Ordered on the symbol, which is unique per field.
    "constants": "SELECT * FROM constants ORDER BY symbol",
}


# The named queries whose answer depends on the loaded facts and nothing else: each
# reads only `raw_facts` and the fact views (`_FACT_VIEWS`), and no derivation writes
# any of those — `load_facts` is their one writer, which is why `query` can hand back
# the rows it already read (`_fact_reads`) until the next load. Measured on
# `mall-admin` before this existed: the resolve read `method_declarations` 59 times
# (22,059 rows each, 1.3 million rows built into dicts), `call_sites` 39 times,
# `declared_symbols_with_documents` 74 times — 11.8s of the 53.7s analyze, for rows
# that could not have changed between one read and the next. A query that reads a
# DERIVED table (`endpoints`, `shapes`, `call_edges`, `resolved_config`, ...) is not
# here and is never cached: the passes that write those tables run between the reads.
#
# Rows served from the cache are the SAME list and dict objects every time, so a
# caller reads them and never writes into them — the one discipline this asks, and
# `tests/storage/test_workspace.py` pins the cache, its invalidation, and that a
# derived-table query stays uncached. The cache is per instance: a second
# `DuckDbWorkspace` opened on the same file would not see this one's `load_facts`.
# No caller opens two — `analyze` owns one workspace per module and `render`/`export`
# reopen it only after `analyze` has closed — and two open handles writing one
# DuckDB file would be a conflict the database refuses before the cache mattered.
FACT_ONLY = frozenset(FACT_QUERIES)
