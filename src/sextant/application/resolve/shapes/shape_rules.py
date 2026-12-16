"""Reads a catalog's shape-model rules into one value."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.conditions import AnnotationArg, parse_condition
from sextant.application.resolve.shapes.model_naming import Naming, naming_of
from sextant.application.resolve.shapes.rooting import _catalog_symbol


@dataclass(frozen=True)
class Rules:
    """The catalog's serialisation and type knowledge, with every dotted name
    already converted — the binding seam, crossed once so no rule below has to
    remember which notation it is holding."""

    # UNCONDITIONAL entries only (spec 2026-09-18 §5a). This is the list shape
    # expansion reads (`expansion.derive_shapes`, `root_type`): a
    # conditional envelope is a ROOTING fact, evaluated per owner, and must
    # never make a type an envelope module-wide just because a `when` on it
    # held for one handler somewhere. `contracts.py`'s `_wrappers_for` is what
    # adds the conditional entries back in, once per owner.
    wrappers: list[dict[str, Any]]
    # Each `when`-guarded wrapper entry, parsed once at catalog load (D02
    # §2a): the condition beside the entry it guards, `when` itself already
    # stripped out — `holds(condition, owner, index)` is the per-owner test
    # `_wrappers_for` runs.
    conditional_wrappers: tuple[tuple[AnnotationArg, dict[str, Any]], ...]
    known_types: dict[str, dict[str, Any]]
    name_from: list[dict[str, str]]
    # N12: the naming a shape model reads off the calls that make a field's value, None for a
    # model naming fields by annotation alone (`model_naming.naming_of`).
    naming: Naming | None
    ignore: tuple[str, ...]
    default_strategy: str
    # D02 §2f's accessor prefixes (W26), each with the `wire_type` its return must
    # carry or None for "any". A model declaring none reads no accessor at all: the
    # fallback exists because a shape model said which methods name properties, and
    # inventing the prefixes here would be the same framework knowledge in code that
    # §1b moved out of forty-two catalogs.
    accessors: tuple[tuple[str, str | None], ...]
    # D02 §2e's three ways a catalog declares nullability, each already
    # converted at the binding seam like every other block here.
    nullable_annotations: tuple[str, ...]
    not_null_annotations: tuple[str, ...]
    # Scope annotation symbol -> the `nullable` value it implies for
    # everything the symbol it was found on claims (`_scope_prefixes`).
    scope_annotations: dict[str, bool]
    # The methods that serialise a model (`order.model_dump()`, plan 3 N4): an argument that
    # is such a call carries its RECEIVER's shape — only where the call writes
    # `serializer_names_when`'s keyword as its value (`by_alias=True`), since otherwise it
    # writes the fields' own names, not the shape's wire names. Empty for a model naming none.
    serializers: tuple[str, ...] = ()
    serializer_names_when: tuple[str, Any] | None = None


def rules_of(catalog: Catalog) -> Rules:
    serialization = catalog.serialization
    nullability = catalog.nullability
    # Split on `when` (D02 §2a; spec §5a): an entry with no `when` is the
    # unconditional list expansion also reads; one that has it is parsed into
    # an `AnnotationArg` beside the entry minus the `when` key itself, so
    # `_wrappers_for` never has to strip it again per owner.
    unconditional_wrappers: list[dict[str, Any]] = []
    conditional_wrappers: list[tuple[AnnotationArg, dict[str, Any]]] = []
    for wrapper in catalog.wrappers:
        when = wrapper.get("when")
        if when is None:
            unconditional_wrappers.append(wrapper)
        else:
            condition = parse_condition(
                when, f"loading catalog {catalog.source}: wrappers[type={wrapper['type']}]"
            )
            conditional_wrappers.append(
                (condition, {key: value for key, value in wrapper.items() if key != "when"})
            )
    return Rules(
        # Wrappers stay dotted: `root_type` crosses the same seam itself.
        wrappers=unconditional_wrappers,
        conditional_wrappers=tuple(conditional_wrappers),
        known_types={_catalog_symbol(known["type"]): known for known in catalog.known_types},
        name_from=[
            {"annotation": _catalog_symbol(source["annotation"]), "arg": source["arg"]}
            for source in serialization.get("name_from", [])
            if "annotation" in source
        ],
        naming=naming_of(serialization),
        ignore=tuple(_catalog_symbol(name) for name in serialization.get("ignore", [])),
        # A catalog that declares no strategy renames nothing. Absence is not a
        # licence to invent one.
        default_strategy=serialization.get("default_strategy", "as_declared"),
        accessors=tuple(
            (str(entry["prefix"]), entry.get("wire_type"))
            for entry in serialization.get("accessors", [])
        ),
        nullable_annotations=tuple(
            _catalog_symbol(name) for name in nullability.get("nullable", [])
        ),
        not_null_annotations=tuple(
            _catalog_symbol(name) for name in nullability.get("not_null", [])
        ),
        scope_annotations={
            _catalog_symbol(entry["annotation"]): _SCOPE_MEANINGS[entry["means"]]
            for entry in nullability.get("scope", [])
        },
        serializers=tuple(str(name) for name in serialization.get("serializers", [])),
        serializer_names_when=(
            None
            if serialization.get("serializer_names_when") is None
            else (
                str(serialization["serializer_names_when"]["keyword"]),
                serialization["serializer_names_when"]["value"],
            )
        ),
    )


# D02 §2e's one scope meaning. A catalog naming one that is not here is a
# broken file, and the KeyError above names it — the same discipline
# `_STRATEGIES` uses for serialisation strategies.
_SCOPE_MEANINGS: dict[str, bool] = {"not_null_by_default": False}
