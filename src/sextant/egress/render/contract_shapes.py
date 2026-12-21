"""Describes the payload shapes of the module's contracts."""

import json
import re
from collections.abc import Sequence

from sextant.domain.symbols import without_type_marker
from sextant.egress.render.document_model import DetailEntry, MachineTable, Run, text_run
from sextant.egress.render.viewmodel import ClassEdge, ClassNode, simple_name


def _shape_ref(name: str) -> tuple[Run, ...]:
    """A single run naming a shape declared once, elsewhere, in the
    `### Shapes` subsection (2M design §5c) — `name` is the shape's DISPLAY
    name (`simple_name(shape_id)`), the same string the shape's own entry is
    headed by, so both ends of the reference are built from the one value
    rather than a name derived one way at the citation and another at the
    declaration."""
    return (("shaperef", name),)


def group_fields_by_shape(
    shape_fields: Sequence[dict[str, object]],
) -> dict[str, list[dict[str, object]]]:
    """`shape_fields` grouped by owning shape, in the ordinal order the
    `shape_fields` query already fixed (NFR-1)."""
    grouped: dict[str, list[dict[str, object]]] = {}
    for field in shape_fields:
        grouped.setdefault(str(field["shape_id"]), []).append(field)
    return grouped


def contract_nodes(
    shapes: Sequence[dict[str, object]],
    shape_fields: Sequence[dict[str, object]],
    hierarchy: Sequence[dict[str, object]] = (),
) -> tuple[list[ClassNode], list[ClassEdge]]:
    """`shapes`/`shape_fields` projected into the view model the emitter draws
    (M07 "Structure — contract class diagram"): one node per shape with its
    own wire fields, one edge per field whose `item` descriptor points at
    another shape, and — since W33 — one INHERITANCE edge per ancestor that
    explains where a contract came from (F7 §8.4).

    **Which ancestors earn an arrow, measured.** Not all of them: `type_hierarchy` holds
    every supertype, and drawing every one buries the diagram in noise that says nothing
    about the wire. On `mall-admin` 30 of the 34 shape ancestors are one marker interface;
    on this repo's fixture four are a protobuf runtime base and four are generated builder
    interfaces. So the rule is what the ancestor CONTRIBUTES:

    * a **scanned** ancestor that is itself a shape here — its fields were inlined into
      this shape's own list (the field pass walks the ancestry), so the arrow is what
      explains their presence;
    * an **unscanned SUPERCLASS of a shape that is itself `open`** — it may declare fields
      nobody read, which is exactly why the subtype is open, and the arrow plus an
      `<<open>>` node is where a reader is told the rest of the contract lives;
    * nothing else. An **unscanned interface** cannot hold instance fields (an interface's
      own fields are constants), so it explains no part of the payload, and a scanned
      ancestor that contributed nothing has nothing to explain either.

    An unscanned superclass gets a node of its own, with no fields and `<<open>>` — D02's
    stereotype means "the expansion stopped here", which is exactly what it is.

    **Reading the shape's own `open` flag is what keeps the two halves of the diagram from
    contradicting each other.** A type whose contract comes from a SCHEMA takes nothing
    from its class file, so it is closed however exotic its generated superclass is — every
    protobuf message extends the runtime's unscanned `GeneratedMessage`, and drawing that
    arrow put four `<<open>>` boxes above four shapes the `.proto` describes completely.
    Deciding it from the flag rather than re-deriving the reason means the arrow and the
    stereotype can never disagree.

    **A scanned ancestor that is NOT itself a shape gets no arrow**, and that is a stated
    boundary rather than an oversight. `mall-admin`'s `dto/OmsOrderDetail extends
    model/OmsOrder` is the case: the parent's 45 fields are IN the child's own list, since
    the field pass walks the ancestry, so the contract on the diagram is complete and an
    arrow would point at an empty box. JSON has no inheritance; the flattening is what the
    wire really carries, and this diagram draws the wire.
    """
    grouped = group_fields_by_shape(shape_fields)
    described = {str(shape["shape_id"]) for shape in shapes}
    ancestors = _ancestors_by_child(hierarchy)
    nodes: list[ClassNode] = []
    edges: list[ClassEdge] = []
    opened: list[str] = []
    for shape in shapes:
        shape_id = str(shape["shape_id"])
        rows = grouped.get(shape_id, [])
        fields = tuple((str(row["wire_name"]), str(row["wire_type"])) for row in rows)
        nodes.append(ClassNode(shape_id, fields, bool(shape["open"])))
        for row in rows:
            item = row.get("item")
            if not item:
                continue
            target = json.loads(str(item)).get("shape_id")
            if target:
                edges.append(ClassEdge(shape_id, str(target)))
        # A parameterised shape id names a type plus its bound arguments; the hierarchy is
        # keyed on the type alone, exactly as the field and accessor passes key it.
        for ancestor, kind, scanned in ancestors.get(_unparameterised(shape_id), ()):
            drawn_as = _described_as(ancestor, shape_id, described)
            if scanned and drawn_as is not None:
                edges.append(ClassEdge(shape_id, drawn_as, kind))
            elif not scanned and kind == "extends" and bool(shape["open"]):
                edges.append(ClassEdge(shape_id, ancestor, kind))
                if ancestor not in described and ancestor not in opened:
                    opened.append(ancestor)
    # After every shape's own node, so a reader meets the module's types first and the
    # boundary they stop at second. `open=True` and no fields is the whole of what is
    # known about one.
    nodes.extend(ClassNode(ancestor, (), True) for ancestor in opened)
    return nodes, edges


def _described_as(ancestor: str, child: str, described: set[str]) -> str | None:
    """Which shape id in the diagram IS this ancestor, or None where none is.

    The hierarchy names a TYPE (`a/Slice#`) and a shape id names a type plus its bound
    arguments (`a/Slice#<a/OrderView#>`), so a plain membership test misses every
    parameterised contract — and `Page<T>`/`Slice<T>` is precisely the case W33 cites as
    the reason its `<|..` rule ships at all. Measured against the shipped projection before
    this: `Page#<OrderView#> implements Slice#` drew zero edges with both shapes described.

    **The child's own binding is preferred**, because a generic type that extends another
    usually passes its parameter straight through — `Page<T> extends Slice<T>` — so
    `Page#<OrderView#>`'s ancestor is `Slice#<OrderView#>` and not some other `Slice`.
    Where that exact binding is not described, the BARE ancestor is used if it is; where
    the ancestor is described only under bindings that are not the child's, there is no
    edge, because the erased hierarchy fact does not say which of them this child extends
    and drawing a guess would be a claim about the source.
    """
    if ancestor in described:
        return ancestor
    arguments = child[len(_unparameterised(child)) :]
    if arguments and (bound := ancestor + arguments) in described:
        return bound
    return None


def _unparameterised(shape_id: str) -> str:
    """A shape id with its bound type arguments dropped — `CommonResult#<OrderView#>`
    becomes `CommonResult#`. The hierarchy is keyed on the TYPE, which is what declares a
    supertype; the binding belongs to the reference."""
    return shape_id.split("<", 1)[0]


def _ancestors_by_child(
    hierarchy: Sequence[dict[str, object]],
) -> dict[str, list[tuple[str, str, bool]]]:
    """`type_hierarchy` rows as `child -> [(ancestor, kind, scanned)]`, in the table's own
    `position` order so two runs draw one order (NFR-1)."""
    found: dict[str, list[tuple[str, str, bool]]] = {}
    for row in hierarchy:
        found.setdefault(str(row["child"]), []).append(
            (str(row["ancestor"]), str(row["kind"]), bool(row["scanned"]))
        )
    return found


def _inline_descriptor(descriptor: dict[str, object]) -> str:
    """The payload label for a descriptor with no shape at its own level —
    a scalar, or a collection of one — since there is no shape to tabulate
    (`array of object OrderView`, `string`)."""
    wire_type = str(descriptor.get("wire_type"))
    shape_id = descriptor.get("shape_id")
    if shape_id:
        return f"{wire_type} {simple_name(str(shape_id))}"
    item = descriptor.get("item")
    if isinstance(item, dict):
        return f"{wire_type} of {_inline_descriptor(item)}"
    return wire_type


_SHAPE_FIELD_HEADERS = ("Field", "Type", "Required", "Nullable")

# `Response: none recorded` (2M design §5c): a shape whose OWN fields query
# came back empty renders one line, never a table with a header row and no
# body — the `## Coverage`/`## Known gaps` NFR-7 discipline this document
# keeps everywhere else, extended to a shape table specifically because a
# header-only `| Field | Type | Required | Nullable |` with nothing under it
# is indistinguishable, at a glance, from a table a reader just has not
# scrolled far enough to see the rows of.
_SHAPE_NONE_RECORDED = "none recorded"


def shape_fields_table(rows: Sequence[dict[str, object]]) -> MachineTable:
    """A shape's OWN field table — `_SHAPE_FIELD_HEADERS` beside one row per
    `shape_fields` entry — factored out of `descriptor_entry` so it can be
    built exactly once per shape (`_named_shape_reference`) rather than once
    per endpoint that happens to reference the same shape (2M design §5c,
    "each shape's table emitted exactly once")."""
    table_rows = []
    for row in rows:
        # The schema's own field number (protobuf), shown the same
        # unobtrusive way `wire_format` already rides beside `wire_type` —
        # NULL for Avro and every annotation-derived field, which render
        # unchanged (2G design §8, Task 5).
        field_number = row.get("field_number")
        wire_name = (
            f"{row['wire_name']} ({field_number})"
            if field_number is not None
            else str(row["wire_name"])
        )
        wire_format = row.get("wire_format")
        field_type = f"{row['wire_type']} ({wire_format})" if wire_format else str(row["wire_type"])
        # NULL where the code does not let it be read (a default made by a call not read).
        required = "not read" if row["required"] is None else ("yes" if row["required"] else "no")
        nullable = "yes" if row["nullable"] else "no"
        table_rows.append(
            (text_run(wire_name), text_run(field_type), text_run(required), text_run(nullable))
        )
    return MachineTable(_SHAPE_FIELD_HEADERS, tuple(table_rows))


_ANCHOR_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


def shape_anchor_id(display_name: str) -> str:
    """The in-page HTML `id` a `### Shapes` entry's header carries, and a
    `shaperef` run's `<a href="#...">` targets — both built from the SAME
    already-FINAL display name (`disambiguated_shape_names`), never
    re-derived independently at each end, so the two can never name two
    different anchors for one shape (2M design §5c). Every character an
    HTML id cannot safely carry — a QName's `{`/`}`, a disambiguated
    fallback's own `/` — is replaced with `-`, since a display name is no
    longer always a bare SCIP simple name once `#5c`'s per-shape
    disambiguation can fall back to something closer to the raw id.

    This sanitizing is lossy — a `.` and a `-` both collapse to the same
    `-` — so it is `disambiguated_shape_names`' job, not this function's,
    to guarantee the mirror mistake (fix round 1, MEDIUM 2) never happens:
    that two DIFFERENT final names handed to this function never produce
    the same anchor, ACROSS EVERY shape in one document, not only within
    whichever group first collided (2M Task 7 fix round 1, High: the
    per-group fallback alone still let two names from DIFFERENT groups
    collide — `_globally_unique_anchors` is where that promise is actually
    kept). This function alone cannot promise it; it only sanitizes what it
    is given."""
    return f"shape-{_ANCHOR_UNSAFE.sub('-', display_name)}"


def _shape_display_name(shape_id: str) -> str:
    """One shape id's own display name, honestly — never blindly
    `simple_name`, which reads the last `/`-segment and assumes every shape
    id is a SCIP symbol. A SOAP element's shape id is a QName wire identity,
    `{uri}local` (D00 §4's own verbless-protocol shape), and the URI's own
    path segments make `simple_name` land mid-URI —
    `{http://orders.example.com/ws}quoteOrderRequest` reads back as
    `ws}quoteOrderRequest`, not `quoteOrderRequest` (fix round 1, LOW
    finding). A QName's own grammar says a local part is whatever follows
    the LAST `}`; an ordinary package-path shape id has none, and keeps
    `simple_name`'s existing convention exactly — trailing `#` stripped by
    `without_type_marker` on THIS branch too (2M Task 7 ride-along): nothing
    says a QName's local part can never carry the same SCIP type marker a
    package-path shape id does, and `without_type_marker` is a harmless
    no-op everywhere it does not. `domain.symbols.simple_name` itself is
    untouched — this is local to the two `### Shapes` call sites that are
    the first to ever display a shape id that might not be SCIP at all."""
    if "}" in shape_id:
        return without_type_marker(shape_id.rsplit("}", 1)[-1])
    return simple_name(shape_id)


def disambiguated_shape_names(cited_shapes: dict[str, list[dict[str, object]]]) -> dict[str, str]:
    """Every cited shape id's FINAL display name: `_shape_display_name`
    ordinarily, or — within a group of shape ids whose OWN display names
    would sanitize to the SAME `shape_anchor_id` — the shape id itself
    (trailing `#` stripped, otherwise verbatim) for every member of that
    group (fix round 1, MEDIUM 2). Two shapes reading as the same name is
    not a cosmetic near-miss: their `### Shapes` entries become
    indistinguishable and their citations' anchors collide (an invalid,
    duplicate HTML `id`, and a link that can no longer promise which table
    it lands on) — so a collision falls all the way back to something
    already guaranteed unique, the very key this dict (and `cited_shapes`)
    is built on, rather than a half-measure that only postpones the next
    collision.

    Grouped on the SANITIZED anchor id (`shape_anchor_id` of the display
    name), not the display name's own bytes (2M Task 7 ride-along): two
    display names that read as different TEXT — `order.request` and
    `order-request` — still sanitize to the identical `order-request` once
    `shape_anchor_id` collapses a `.` to the same `-` a literal `-` already
    is, so comparing the pre-sanitized strings let exactly this pair through
    uncaught. Comparing the anchor each would actually produce is the only
    check that matches what `shape_anchor_id` itself promises never
    collides.

    Built in `cited_shapes`' own order (its first-seen citation order, the
    order `### Shapes` itself renders in) before the final pass below runs,
    so which shape wins a shared anchor bare is the one the document cites
    first — not an artifact of which dict this function happened to group
    things into internally.

    `_globally_unique_anchors` then runs ONCE, over every shape at once,
    because the per-group fallback above is not by itself enough (fix round
    1, High — the reviewer's proven counterexample): `p/q/A#` and `p/r/A#`
    collide on the simple name `A` and fall back to their own full ids,
    `p/q/A` and `p/r/A` — genuinely distinct from EACH OTHER — but a THIRD,
    unrelated shape `x/p-q-A#`, alone in its own group, keeps its unchanged
    display name `p-q-A`, whose anchor (`shape-p-q-A`) is the SAME one
    `p/q/A`'s fallback produces once `/` and `-` both sanitize to `-`. No
    per-group check ever compares those two names, because they were never
    in the same group — only a pass over the WHOLE finished set can."""
    display_names = {shape_id: _shape_display_name(shape_id) for shape_id in cited_shapes}
    by_anchor: dict[str, list[str]] = {}
    for shape_id, display in display_names.items():
        by_anchor.setdefault(shape_anchor_id(display), []).append(shape_id)
    per_group: dict[str, str] = {}
    for colliding in by_anchor.values():
        if len(colliding) == 1:
            shape_id = colliding[0]
            per_group[shape_id] = display_names[shape_id]
        else:
            for shape_id in colliding:
                per_group[shape_id] = without_type_marker(shape_id)
    ordered = {shape_id: per_group[shape_id] for shape_id in cited_shapes}
    return _globally_unique_anchors(ordered)


def _globally_unique_anchors(names: dict[str, str]) -> dict[str, str]:
    """`names`, walked in order, with a positional ordinal (` (2)`, ` (3)`,
    ...) appended to any name whose `shape_anchor_id` a PRIOR entry in this
    same walk already claimed (fix round 1, High — see
    `disambiguated_shape_names`' own docstring for the counterexample this
    closes). The first shape to reach a given anchor keeps its name bare;
    every later one competing for the same anchor gets the next free
    ordinal — deterministic (NFR-1) because `names` itself is already
    ordered, and because a digit is a character `shape_anchor_id` never
    touches, so appending one is guaranteed to change the anchor it
    produces.

    A churn hazard worth naming: appending a NEW shape earlier in citation
    order than an existing one that happens to share its anchor can shift
    which one keeps the bare name and which gets `(2)` — this walk has no
    memory of a PRIOR run's assignment, only of citation order within the
    CURRENT one."""
    claimed: set[str] = set()
    final: dict[str, str] = {}
    for shape_id, name in names.items():
        candidate = name
        anchor = shape_anchor_id(candidate)
        ordinal = 2
        while anchor in claimed:
            candidate = f"{name} ({ordinal})"
            anchor = shape_anchor_id(candidate)
            ordinal += 1
        claimed.add(anchor)
        final[shape_id] = candidate
    return final


def cited_named_shapes(
    endpoints: Sequence[dict[str, object]],
    fields_by_shape: dict[str, list[dict[str, object]]],
) -> dict[str, list[dict[str, object]]]:
    """Every NAMED shape (a `request_shape`/`response_shape` descriptor
    carrying a `shape_id`) with recorded fields, cited by at least one of
    `endpoints`, keyed by shape id in FIRST-SEEN order — pass ONE of the two
    `### Shapes` needs (fix round 1, MEDIUM 2's own reasoning): the full set
    of cited shapes must be known before ANY citation can pick a (possibly
    disambiguated) display name, so nothing here builds an entry yet. An
    empty-fields shape (`Response: none recorded`, NFR-7) is deliberately
    excluded: nothing about it is ever named or linked."""
    cited: dict[str, list[dict[str, object]]] = {}
    for endpoint in endpoints:
        for key in ("request_shape", "response_shape"):
            descriptor_json = endpoint.get(key)
            if descriptor_json is None:
                continue
            descriptor = json.loads(str(descriptor_json))
            # An assembled body (`fields`, D01 §3) has no shape of its own: its fields' shapes
            # are the ones it cites.
            for shape_id in [
                descriptor.get("shape_id"),
                *(
                    (field.get("type") or {}).get("shape_id")
                    for field in descriptor.get("fields") or ()
                ),
            ]:
                if not shape_id:
                    continue
                shape_id = str(shape_id)
                rows = fields_by_shape.get(shape_id, [])
                if rows and shape_id not in cited:
                    cited[shape_id] = rows
    return cited


def descriptor_entry(
    label: str,
    descriptor_json: object,
    fields_by_shape: dict[str, list[dict[str, object]]],
    shape_names: dict[str, str],
) -> DetailEntry | None:
    """One endpoint's request or response, nested under its detail block's
    header entry: a citation of the shape's own `### Shapes` entry (by its
    FINAL, already-disambiguated `shape_names` entry) when the payload is
    itself a NAMED shape with recorded fields, the `Response: none recorded`
    one-liner for a shape with none (NFR-7), or an inline label when it is a
    scalar or a collection of one (anonymous — nothing to tabulate, so
    nothing to name or move). `None` (no descriptor) contributes nothing.
    `shape_names` is READ ONLY here — pass two of the two `### Shapes` needs,
    over the registry `cited_named_shapes`/`disambiguated_shape_names`
    already finished building from every inbound endpoint at once."""
    if descriptor_json is None:
        return None
    descriptor = json.loads(str(descriptor_json))
    if isinstance(descriptor.get("fields"), list):
        return DetailEntry(
            text_run(label), None, _assembled_fields_table(descriptor["fields"], shape_names)
        )
    shape_id = descriptor.get("shape_id")
    if not shape_id:
        return DetailEntry(text_run(label), text_run(_inline_descriptor(descriptor)), None)
    shape_id = str(shape_id)
    if not fields_by_shape.get(shape_id):
        return DetailEntry(text_run(label), text_run(_SHAPE_NONE_RECORDED), None)
    return DetailEntry(text_run(label), _shape_ref(shape_names[shape_id]), None)


def _assembled_fields_table(
    fields: list[dict[str, object]], shape_names: dict[str, str]
) -> MachineTable:
    """A body the framework assembles from the handler's parameters (D01 §3's `fields`): one
    row per field, the shape table's own columns, a field of a NAMED shape citing that shape's
    `### Shapes` entry. An unread name or type says so rather than leaving a blank."""
    rows = []
    for field in fields:
        described = field.get("type")
        if not isinstance(described, dict):
            field_type: tuple[Run, ...] = text_run("not read")
        else:
            shape_id = described.get("shape_id")
            if shape_id and str(shape_id) in shape_names:
                field_type = (
                    *text_run(f"{described.get('wire_type')} "),
                    *_shape_ref(shape_names[str(shape_id)]),
                )
            else:
                field_type = text_run(_inline_descriptor(described))
        nullable = isinstance(described, dict) and bool(described.get("nullable"))
        required = field.get("required")
        rows.append(
            (
                text_run(str(field["name"]) if field.get("name") is not None else "not read"),
                field_type,
                text_run("yes" if required == "required" else "no" if required else "not read"),
                text_run("yes" if nullable else "no"),
            )
        )
    return MachineTable(_SHAPE_FIELD_HEADERS, tuple(rows))


def streaming_entry(descriptor_json: object) -> DetailEntry | None:
    """gRPC's `unary | server-streaming | client-streaming | bidi` (2O design
    §1a), when the descriptor carries one — a typed 2M Detail line, not a new
    `endpoints` column, `schema_operations/engine.py`'s own ruling for exactly this
    reason. `_grpc_operation_row` writes the word under a `streaming` key
    beside `response_shape`'s own `shape_id`, a key no other schema format's
    descriptor ever carries, so a bare presence check is the whole rule:
    every non-gRPC row's `None` here is silence, not a gap."""
    if descriptor_json is None:
        return None
    streaming = json.loads(str(descriptor_json)).get("streaming")
    if streaming is None:
        return None
    return DetailEntry(text_run("Streaming"), text_run(str(streaming)), None)
