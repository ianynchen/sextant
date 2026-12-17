"""The catalog words that say how the facts of a call are read (`shapes/call_facts.py`): where a
field's value is written as configuration, and which types only carry the type they name."""

from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbol


def type_carriers_of(catalog: Catalog) -> tuple[str, ...]:
    """`matches.type_carriers`, the types whose own declared supertype names the payload
    (`CarrierRules`). Empty for a catalog declaring none."""
    return tuple(catalog_symbol(name) for name in catalog.matches.get("type_carriers", []))


@dataclass(frozen=True)
class FieldSources:
    """The catalog data the field ladder reads (2F design §4's `field_sources`
    block): which annotation carries a placeholder expression on a field or a
    constructor parameter, which annotation binds a whole type to a
    configuration prefix, which of THAT annotation's own arguments spells the
    prefix, and the accessor prefixes a property getter is written with. Every
    dotted type name already converted to the symbol grammar — the same
    binding-seam discipline `CarrierRules` keeps, so no rung has to remember
    which notation it is holding."""

    value_annotation: str
    properties_annotation: str
    prefix_from: str
    getter_prefixes: tuple[str, ...]


def field_sources_of(catalog: Catalog) -> FieldSources | None:
    """`matches.field_sources`, or None where the catalog declares no block at all — the gate: a
    catalog that never names which annotations carry configuration never consults the ladder,
    and every row it derives is exactly what it was before 2F.

    Absence is the ONLY gate (fix round 1): a `field_sources: {}` that is
    present but empty is a block that declares nothing it must declare, and it
    is refused exactly as any other malformed one is. `if not declared`
    would have read the two as the same thing and turned a broken file into a
    silent no-op — which is the one outcome `ports/catalogs.py`'s own
    discipline exists to prevent. A block naming no annotation, or naming one as
    something other than a dotted type, would make the whole ladder a silent
    no-op, which is indistinguishable from the gate."""
    declared = catalog.matches.get("field_sources")
    if declared is None:
        return None
    valid = (
        isinstance(declared, dict)
        and isinstance(declared.get("value_annotation"), str)
        and isinstance(declared.get("properties_annotation"), str)
        and isinstance(declared.get("prefix_from"), str)
        and isinstance(declared.get("getter_prefixes", []), list)
        and all(isinstance(prefix, str) for prefix in declared.get("getter_prefixes", []))
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `field_sources` must be "
            f"`{{value_annotation, properties_annotation, prefix_from, "
            f"getter_prefixes?}}` with dotted type names and string keys, got {declared!r}"
        )
    return FieldSources(
        value_annotation=catalog_symbol(declared["value_annotation"]),
        properties_annotation=catalog_symbol(declared["properties_annotation"]),
        prefix_from=str(declared["prefix_from"]),
        getter_prefixes=tuple(declared.get("getter_prefixes", [])),
    )
