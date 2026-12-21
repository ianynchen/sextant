"""`## Inbound endpoints`: the table, one detail block for each row, and the shapes they cite."""

from collections.abc import Mapping, Sequence

from sextant.egress.render.condition_words import (
    bean_conditions,
    condition_entries,
    existence_entries,
    shared_root_condition,
)
from sextant.egress.render.contract_shapes import (
    cited_named_shapes,
    descriptor_entry,
    disambiguated_shape_names,
    group_fields_by_shape,
    shape_anchor_id,
    shape_fields_table,
    streaming_entry,
)
from sextant.egress.render.detail_items import (
    MEDIA_LEGEND,
    detail_header,
    fails_with_entry,
    format_of,
    group_throws_by_root,
    inbound_rows,
    library_origins,
    media_of,
    via_entry,
)
from sextant.egress.render.document_model import (
    Block,
    DetailEntry,
    MachineDetail,
    MachineHeading,
    MachineParagraph,
    MachineTable,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.section import Built, Document, Section
from sextant.egress.render.wire_cells import handler_cell, handler_identity, wire_identity

type _Rows = Sequence[dict[str, object]]

_HEADERS = ("Endpoint", "Handler", "Media", "Format", "Resolution")


def build(document: Document) -> Built:
    inbound = inbound_rows(document)
    if not inbound:
        return Built(
            (MachineHeading(2, "Inbound endpoints"), MachineParagraph(runs_of("None found.")))
        )
    # Two passes (fix round 1, MEDIUM 2): a citation needs the shape's
    # FINAL display name, and two different shapes sharing one simple
    # name can only be told apart once every shape this section will
    # cite is already known — a citation built inline, endpoint by
    # endpoint, could not yet know a same-named collision two endpoints
    # later was coming. `cited_named_shapes` is pass one, over ALL of
    # `inbound`; `shape_names` is the disambiguated registry both the
    # per-endpoint citations and `### Shapes` itself read from pass two.
    cited_shapes = cited_named_shapes(inbound, document.kept(_fields_by_shape))
    shape_names = disambiguated_shape_names(cited_shapes)
    # One block comes before the detail blocks where rows share a condition (ruled
    # 2026-11-25, Q3).
    shared, besides = shared_root_condition(inbound, document.kept(_existence))
    return Built(
        (
            MachineHeading(2, "Inbound endpoints"),
            _table(inbound, document),
            MachineParagraph(runs_of(MEDIA_LEGEND)),
            *([] if shared is None else [_shared_condition(shared, besides, document)]),
            # Every inbound endpoint gets a detail block, not only the ones
            # with a `Via`/`Request`/`Response` line to hang under it (2M design
            # §5c, adversarial review C3): the full symbol the Handler column no
            # longer spells out lives here instead, and with one block per row in
            # table order, correlating a block back to its row needs no shared
            # identity between them.
            *(_detail(endpoint, document, shape_names, shared, besides) for endpoint in inbound),
            *_shapes(cited_shapes, shape_names),
        )
    )


def _table(inbound: _Rows, document: Document) -> MachineTable:
    lines = []
    for endpoint in inbound:
        media = f"{media_of(endpoint.get('consumes'))} → {media_of(endpoint.get('produces'))}"
        lines.append(
            (
                code_run(wire_identity(endpoint, document.redactor)),
                handler_cell(endpoint),
                text_run(media),
                text_run(format_of(endpoint)),
                text_run(str(endpoint["resolution"])),
            )
        )
    return MachineTable(_HEADERS, tuple(lines))


def _shared_condition(
    shared: str, besides: Mapping[object, Sequence[Mapping[str, object]]], document: Document
) -> MachineDetail:
    """The condition most rows have in common, stated once above their blocks."""
    said = (
        f"{len(besides)} endpoints have one condition in common: each endpoint below, "
        "with the conditions of its own block, unless its block says the common "
        "condition does not apply"
    )
    first = document.kept(_existence)[next(iter(besides))]
    route = min(int(str(row["route"])) for row in first)
    common = [
        row for row in first if str(row["expression"]) == shared and int(str(row["route"])) == route
    ]
    return MachineDetail(
        (DetailEntry(text_run(said), None, None), *existence_entries(common, document.redactor))
    )


def _detail(
    endpoint: dict[str, object],
    document: Document,
    shape_names: dict[str, str],
    shared: str | None,
    besides: Mapping[object, Sequence[Mapping[str, object]]],
) -> MachineDetail:
    """One endpoint: who handles it, what it takes and answers, and where it exists."""
    redactor, existence = document.redactor, document.kept(_existence)
    fields_by_shape = document.kept(_fields_by_shape)
    conditions = condition_entries(
        endpoint.get("handler"), document.kept(bean_conditions), endpoint.get("served_by")
    )
    row_id = endpoint.get("row_id")
    if row_id in besides:
        conditions += existence_entries(besides[row_id], redactor, existence[row_id])
    elif shared is not None:
        # The row's own block says all of its conditions, the shared one where it
        # has it on some of the ways it is registered.
        own = existence.get(row_id, [])
        said = "does not apply; its own conditions follow" if own else "does not apply"
        conditions.append(DetailEntry(text_run("Common condition"), runs_of(said), None))
        conditions += existence_entries(own, redactor)
    else:
        conditions += existence_entries(existence.get(row_id, []), redactor)
    entries = (
        via_entry(endpoint, document.kept(library_origins)),
        descriptor_entry("Request", endpoint.get("request_shape"), fields_by_shape, shape_names),
        descriptor_entry("Response", endpoint.get("response_shape"), fields_by_shape, shape_names),
        streaming_entry(endpoint.get("response_shape")),
        fails_with_entry(endpoint, document.kept(_throws_by_root)),
        *conditions,
    )
    header = detail_header(wire_identity(endpoint, redactor), handler_identity(endpoint))
    return MachineDetail((header, *(entry for entry in entries if entry is not None)))


def _shapes(cited_shapes: Mapping[str, _Rows], shape_names: dict[str, str]) -> list[Block]:
    """`### Shapes`: each cited shape once, under its final name."""
    if not cited_shapes:
        return []
    blocks: list[Block] = [MachineHeading(3, "Shapes")]
    for shape_id, shape_rows in cited_shapes.items():
        name = shape_names[shape_id]
        header = DetailEntry(code_run(name), None, None)
        fields = DetailEntry(text_run("Fields"), None, shape_fields_table(shape_rows))
        blocks.append(MachineDetail((header, fields), anchor=shape_anchor_id(name)))
    return blocks


def _fields_by_shape(document: Document) -> dict[str, list[dict[str, object]]]:
    return group_fields_by_shape(document.rows["shape_fields"])


def _throws_by_root(document: Document) -> dict[str, tuple[str | None, ...]]:
    return group_throws_by_root(document.rows["reachable_throws"])


def _existence(document: Document) -> dict[object, list[Mapping[str, object]]]:
    """Where each registered row exists, by the row (OI-368)."""
    existence: dict[object, list[Mapping[str, object]]] = {}
    for row in document.rows["endpoint_existence"]:
        existence.setdefault(row["row_id"], []).append(row)
    return existence


SECTION = Section(
    "inbound endpoints",
    reads=(
        "bean_conditions",
        "bean_presence",
        "endpoint_existence",
        "endpoints",
        "library_symbols",
        "reachable_throws",
        "shape_fields",
        "symbol_beans",
    ),
    build=build,
)
