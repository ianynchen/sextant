"""The `error_handlers` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Statement, Table

# The second non-wire table (2O design §4b): which exceptions a module answers
# and how. Its own table for the same reason `scheduled_work` is — an error
# handler is not a boundary anyone can address, it is what happens INSIDE one
# that already exists — and pre-declared empty for the same reason too.
#
# Replaced WHOLE per resolve through error_handlers_reset +
# error_handlers_insert, reset from the pipeline, exactly as above.
#
# In a bundle:
# `error_handlers` exports through its named query verbatim, and the reason is that it
# carries no masked column: a scope attribute is a package or a type, an exception and
# a response shape are types, and a status is a status. Stated rather than left to
# inference, because "this table is exported unmasked" is the claim a reviewer has to
# be able to check.
TABLE = Table(
    name="error_handlers",
    columns=(
        # The handler method's own symbol (D00 §5a).
        Column("handler", "TEXT", PLAIN),
        # The type that DECLARES the handler — an advice class, or the controller
        # whose own handlers are scoped to itself (Spring's own rule, mirrored in
        # `resolve/engines/error_advice/engine.py`).
        Column("advice", "TEXT", PLAIN),
        # The class-level annotation that made `advice` a handler container, as
        # the facts spell it. It is what tells the two containers apart, and the
        # distinction is load-bearing: an advice class declaring NO scope
        # attributes applies to every controller in the application, while a
        # controller's own handler applies to that controller alone. A single
        # NULL `scope` cannot say which of those two a row is.
        Column("declared_by", "TEXT", PLAIN),
        # The advice's scope attributes, VERBATIM, as a JSON object holding only
        # the keys the declaration actually wrote (`annotations`, `basePackages`,
        # `assignableTypes` — whichever the catalog names and the declaration
        # carries). NULL where the declaration writes none, which for an advice
        # class means "every controller" and for a controller means "this one".
        Column("scope", "JSON", PLAIN),
        # One exception type per row, as its own symbol. A handler naming three
        # types is three rows: each is a distinct, separately answerable fact, and
        # an array in one cell cannot be joined against anything.
        Column("exception", "TEXT", PLAIN),
        # The status the declaration names, verbatim as the literal was read — an
        # enum reference stays the symbol the facts carry. NULL where no
        # `@ResponseStatus` was found on the handler or on the exception class,
        # and NULL is an answer: a status computed inside a `ResponseEntity` body
        # is a STATED BOUNDARY of this phase (2O design §4b), not a gap this
        # column fills in.
        Column("status", "TEXT", PLAIN),
        # The symbol of the type the handler returns, where the return type names
        # one — NULL for a handler returning nothing, and NULL for one whose
        # return type is a framework envelope the catalog declares no wrapper for.
        Column("response_shape", "TEXT", PLAIN),
        # D00's resolution and evidence sets, as `scheduled_work` above.
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", PLAIN),
        Column("catalog_id", "TEXT", PLAIN),
    ),
    # `scope` is cast to text in the ORDER BY for the reason `open_questions`
    # casts `candidates`: it is a JSON document, DuckDB has no ordering for
    # one, and it is the column that differs between two rows agreeing on
    # everything to its left.
    order=(
        "advice",
        "handler",
        "exception",
        "status",
        "response_shape",
        "declared_by",
        "scope::VARCHAR",
        "resolution",
        "evidence",
        "catalog_id",
    ),
    form=STORED,
    derivations={
        # Clears the error-handler table for one resolve. The scheduled_work_reset
        # twin, and it runs from the pipeline for the same reason: a second catalog
        # describing another framework's advice mechanism writes to this same table,
        # and a reset owned by the engine would erase whichever catalog ran first.
        #
        # The table itself is never dropped: the schema pre-declares it so the
        # "error_handlers" query still succeeds on a module that handles nothing.
        "error_handlers_reset": Reset("error_handlers"),
        # The `error_advice` engine's rows (2O design §4b). The
        # scheduled_work_insert twin: every decision — which classes are handler
        # containers, which methods are handlers, which exceptions a handler names and
        # where its status came from — is made in the pass, in Python, and this file
        # only inserts.
        #
        # Appends rather than replaces, and the reset lives in the pipeline, for the
        # reason error_handlers_reset states.
        #
        # Parameters:
        #   $rows -- {handler, advice, declared_by, scope, exception, status,
        #            response_shape, resolution, evidence, catalog_id} rows, one per
        #            (handler, exception) pair. `scope` arrives as JSON TEXT, already
        #            serialized and key-sorted by the pass, and is cast to JSON here
        #            so the column holds a document rather than a string — the
        #            open_questions_insert precedent for `candidates`.
        "error_handlers_insert": Rows(),
        "borrowed_error_handlers_drop": Statement("drop_borrowed_error_handlers.sql"),
    },
)
