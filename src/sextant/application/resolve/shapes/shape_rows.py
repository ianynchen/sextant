"""Writes one shape's field rows with their item descriptors."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.shapes.model_fields import ModelNames
from sextant.application.resolve.shapes.model_naming import FieldName, weaker
from sextant.application.resolve.shapes.nullability import nullability_of
from sextant.application.resolve.shapes.rooting import root_type
from sextant.application.resolve.shapes.shape_rules import Rules
from sextant.domain.symbols import bare_descriptor, names_a_type, owner_of


@dataclass(frozen=True)
class RowNotes:
    """What `rows_of` learns of one shape's rows beside the rows, by each row's ordinal: the
    rows an output option drops (`excluded_when`: True, or None where the option is written as
    no literal), the rows written on output only (`output_fields`, task 9c), and the rows read
    on input under another name than the published one, or under one not read."""

    dropped: dict[int, bool | None] = dataclass_field(default_factory=dict)
    output_only: set[int] = dataclass_field(default_factory=set)
    renamed: set[int] = dataclass_field(default_factory=set)


def rows_of(
    workspace: Workspace,
    rules: Rules,
    scope_prefixes: list[tuple[str, bool]],
    declared: list[dict[str, Any]],
    enums: set[str],
    referenced: list[str],
    model: tuple[str, ModelNames | None] = ("", None),
    notes: RowNotes | None = None,
) -> list[dict[str, object]]:
    """One projected row per field that reaches the wire, appending every shape
    the fields reference to `referenced`. `model` is the type the fields describe and the
    shape model's call-read naming (N12), None where it has none. `notes` receives what is
    learnt beside the rows."""
    rows: list[dict[str, object]] = []
    noted = notes or RowNotes()
    shape, names = model
    for field in declared:
        written_only = None
        if field["static"] and not field["transient"] and names is not None:
            holder = owner_of(bare_descriptor(str(field["symbol"])))
            written_only = names.output_field(shape, holder or shape, field["name"])
        if written_only is not None and not names.is_private(field["name"]):  # type: ignore[union-attr]
            output, returns = written_only
            rows.append(
                _output_row(rules, scope_prefixes, enums, referenced, field, output, returns)
            )
            noted.output_only.add(len(rows) - 1)
            continue
        # On no payload, whoever wrote it: a value bound to the type rather than
        # to an instance, or one the language declares as not serialized. Both
        # are ordinary declarations — the facts keep them — and only the
        # modifier the language recorded separates them from a contract field.
        # Filtered here rather than where the facts are grouped, so a type whose
        # every field is excluded stays a type the pass expanded rather than one
        # it reports as a gap. No row at all, for the reason the ignore rule
        # below gives.
        if field["static"] or field["transient"] or field.get("never_runs"):
            continue
        annotations = workspace.query("annotations_of", target=field["symbol"])
        # No row, not a row marked absent: DR-5 would compare a field the
        # catalog says is off the wire against a peer that correctly omits it.
        if any(use["annotation"] in rules.ignore for use in annotations):
            continue
        declared_name, evidence = _wire_name(rules, field["name"], annotations)
        wire_name: str | None = declared_name
        named = None
        if names is not None:
            # A name the serialiser keeps as a private attribute is no field (N12).
            if names.is_private(field["name"]):
                continue
            holder = owner_of(bare_descriptor(str(field["symbol"])))
            named = names.of(shape, holder or shape, field["name"], field.get("annotation_value"))
            wire_name = named.output
            if named.input != named.output:
                noted.renamed.add(len(rows))
        # Rooted first: a field inside a declared envelope is described by what
        # the envelope holds, not by the envelope (D02 §2a).
        rooted = root_type(field["returns"], rules.wrappers)
        described = wire_descriptor_of(rules, rooted.reference, enums, referenced)
        nullable, resolution = nullability_of(
            rules,
            rooted.reference,
            described["nullable"],
            annotations,
            scope_prefixes,
            field["symbol"],
        )
        if named is not None and named.excluded is not False:
            noted.dropped[len(rows)] = named.excluded
        rows.append(
            {
                "wire_name": wire_name,
                # NULL: no schema format numbers a bytecode-derived field —
                # only a `declared_shape`'s own fields ever carry one.
                "field_number": None,
                "wire_type": described["wire_type"],
                "wire_format": described["wire_format"],
                # Presence machinery only, never nullability (D00 §5b): the
                # one source this phase has is the wrapper chain rooting
                # already recorded — an `optional` wrapper is what makes a
                # field omittable. A shape model with a `required` rule says it
                # instead (N12: `no_default`).
                # A key the language lets be left out (a `TypedDict`'s `NotRequired`) is not
                # required, whatever else is said.
                # A shape model with a `required` rule that could not read whether a default
                # is written publishes NULL: unknown, never a guess (ruled 2026-11-09).
                "required": False
                if field.get("not_required")
                else (
                    "optional" not in rooted.chain
                    if named is None or names is None or names.naming.required is None
                    else named.required
                ),
                "nullable": nullable,
                "resolution": resolution if named is None else weaker(resolution, named.resolution),
                "evidence": evidence,
                "item": _item_of(described),
            }
        )
    return rows


def _output_row(
    rules: Rules,
    scope_prefixes: list[tuple[str, bool]],
    enums: set[str],
    referenced: list[str],
    field: dict[str, Any],
    named: FieldName,
    returns: Any,
) -> dict[str, object]:
    """One row for a field written on output only (`output_fields`, task 9c): typed by what
    its method returns, named and required as the shape model reads its decorator."""
    reference = returns if isinstance(returns, dict) and returns else None
    if reference is None:
        described: dict[str, Any] = {"wire_type": None, "wire_format": None, "nullable": None}
        nullable, resolution = None, "unresolved"
    else:
        rooted = root_type(reference, rules.wrappers)
        described = wire_descriptor_of(rules, rooted.reference, enums, referenced)
        nullable, resolution = nullability_of(
            rules,
            rooted.reference,
            described["nullable"],
            [],
            scope_prefixes,
            field["symbol"],
        )
    return {
        "wire_name": named.output,
        "field_number": None,
        "wire_type": described["wire_type"],
        "wire_format": described["wire_format"],
        "required": named.required,
        "nullable": nullable,
        "resolution": weaker(resolution, named.resolution),
        "evidence": "declared",
        "item": _item_of(described),
    }


def declared_rows_of(shape: dict[str, Any], referenced: list[str]) -> list[dict[str, object]]:
    """One projected row per `DeclaredFieldFact`, appending every shape a field
    references to `referenced` — `rows_of`'s declared-shape counterpart.

    Nothing here is re-derived: `wire_name`, `wire_type`, `wire_format`,
    `field_number`, `required` and `nullable` already arrive in D00 §5b's wire
    vocabulary, projected by the interpreter that understands the schema
    format (2G design §3), so this only reshapes them into the row grammar
    `rows_of` also produces — never re-answers a question the schema already
    settled. `resolution` is `"resolved"` throughout: a schema's own
    presence/nullability rule is as settled an answer as a known type's own
    override (`nullability_of`'s same-named branch). `evidence` is the
    shape's own — `compiler` for a schema compiled into the artifact,
    `declared` for one read off a repository file (D00 §3) — one shape, one
    evidence tier, for every field it declares.
    """
    rows: list[dict[str, object]] = []
    for field in shape["fields"]:
        target = field.get("shape_ref")
        if target is not None:
            referenced.append(str(target))
        elif field.get("item") is not None:
            referenced.extend(_declared_referenced(field["item"]))
        rows.append(
            {
                "wire_name": field["wire_name"],
                "field_number": field.get("field_number"),
                "wire_type": field["wire_type"],
                "wire_format": field.get("wire_format"),
                "required": field["required"],
                "nullable": field["nullable"],
                "resolution": "resolved",
                "evidence": shape["evidence"],
                "item": _declared_item_of(field),
            }
        )
    return rows


def _declared_item_of(field: dict[str, Any]) -> str | None:
    """`_item_of`'s declared-shape counterpart: a collection field's `item`
    already carries D01 §5's recursive descriptor verbatim (the interpreter
    built it); a singular object field has no such descriptor of its own —
    only `shape_ref`, its bare symbol — so one is assembled here from the
    field's own wire columns, the same shape `_item_of` gives a bytecode
    object field."""
    if field.get("item") is not None:
        return json.dumps(field["item"], sort_keys=True, separators=(",", ":"))
    if field.get("shape_ref") is None:
        return None
    held = {
        "wire_type": field["wire_type"],
        "wire_format": field.get("wire_format"),
        "nullable": field["nullable"],
        "shape_id": field["shape_ref"],
    }
    return json.dumps(held, sort_keys=True, separators=(",", ":"))


def _declared_referenced(item: dict[str, Any]) -> list[str]:
    """Every shape a collection's `item` chain reaches, walking `item.item`
    the way `shape_roots_of` (contracts.py) walks a finished descriptor
    column — needed here because a declared collection can nest (Avro's
    array-of-array), and each level's own `shape_id` must still reach the
    expansion queue."""
    found: list[str] = []
    node: dict[str, Any] | None = item
    while node is not None:
        shape_id = node.get("shape_id")
        if shape_id is not None:
            found.append(str(shape_id))
        held = node.get("item")
        node = held if isinstance(held, dict) else None
    return found


def _wire_name(
    rules: Rules, declared_name: str, annotations: list[dict[str, object]]
) -> tuple[str, str]:
    """The wire name and the evidence behind it (D02 §2f). `wire_name` is the
    identity (D01 §5), so the source name is only ever the fallback."""
    for source in rules.name_from:
        use = next((a for a in annotations if a["annotation"] == source["annotation"]), None)
        given = json.loads(str(use["args"])).get(source["arg"]) if use and use["args"] else None
        if given:
            return str(given), "compiler"
    # A strategy is a declaration a module's own configuration may override, so
    # a name derived from it is never presented as observed.
    return _STRATEGIES[rules.default_strategy](declared_name), "declared"


def _separated(name: str, separator: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", separator, name).lower()


# D02 §2f's four strategies. A catalog naming one that is not here is a broken
# file, and the KeyError names it.
_STRATEGIES: dict[str, Callable[[str], str]] = {
    "as_declared": lambda name: name,
    "snake_case": lambda name: _separated(name, "_"),
    "kebab_case": lambda name: _separated(name, "-"),
    "upper_camel": lambda name: name[:1].upper() + name[1:],
}

# The two wire types that hold something other than themselves (D00 §5b).
_COLLECTIONS = ("array", "map")


def wire_descriptor_of(
    rules: Rules, reference: dict[str, Any], enums: set[str], referenced: list[str]
) -> dict[str, Any]:
    """The recursive `{wire_type, wire_format, nullable, shape_id?, item?}`
    descriptor for one type reference (D01 §5)."""
    known = rules.known_types.get(reference["symbol"])
    if known is not None and known["wire"] in _COLLECTIONS:
        # A collection a shape model names (a bare `list` reaching rooting as a symbol, as a
        # type form's own does, R24): its wire type is the entry's, and what it holds is read
        # from its arguments as a scanned collection's is, below.
        reference = {**reference, "wire_type": known["wire"], "wire_format": known.get("format")}
    elif known is not None:
        # Mapped and never expanded: a type the serialiser turns into a scalar
        # has no field list on the wire, and expanding it would invent one
        # (D02 §2g). A known type may also declare its own `nullable` (D02
        # §2g) — a wrapper type such as protobuf's, whose wire behaviour the
        # reference's own flag does not describe — which then overrides the
        # reference's answer for this field or element.
        return {
            "wire_type": known["wire"],
            "wire_format": known.get("format", ""),
            "nullable": known.get("nullable", reference["nullable"]),
        }
    described = {
        "wire_type": reference["wire_type"],
        "wire_format": reference["wire_format"],
        "nullable": reference["nullable"],
    }
    if reference["symbol"] in enums:
        # A closed set of constants is one value on the wire, which is why D00
        # §5b keeps `enum` in the vocabulary — so it is mapped and never
        # expanded, exactly as a known type is. Expanded, its constants become
        # fields of a payload nobody sends; left as the `object` the reference
        # says it is, it marks its owner open and is reported as a gap the
        # catalog cannot close, because nothing is missing. The overridden
        # answer comes from the referenced type's own construct kind, which is
        # fact data every language produces, not knowledge of one of them.
        return {**described, "wire_type": "enum"}
    if described["wire_type"] in _COLLECTIONS:
        # What a collection holds is its last type argument: a keyed
        # collection's keys are strings on the wire, so only its value
        # argument describes the payload, and a sequence has just the one.
        # A sequence holding SEVERAL types by position (`tuple[int, str]`) has no one item
        # type, so none is published and its owner is open (`_holds_an_undescribed_object`).
        if reference["arguments"] and (
            described["wire_type"] == "map" or len(reference["arguments"]) == 1
        ):
            described["item"] = wire_descriptor_of(
                rules, reference["arguments"][-1], enums, referenced
            )
    elif described["wire_type"] == "object":
        # F4 §5.2 (W25). The id carries the BOUND ARGUMENTS where the reference has
        # any, so `CommonResult<UmsAdmin>` and `CommonResult<List<UmsRole>>` are two
        # shapes rather than one envelope standing for both. Identity is the point:
        # DR-5 gates stitching on payload equality, and one id for every
        # parameterisation says two services exchange the same payload when they do
        # not. Measured on `mall-admin`: 59 distinct parameterisations collapsed onto
        # one id.
        #
        # A reference with NO arguments keeps the bare symbol, unchanged — 100 of
        # `mall-admin`'s 160 handlers return raw `CommonResult`, which states no
        # payload type, and inventing one would be the fabrication §8 forbids.
        if not names_a_type(str(reference["symbol"])):
            # An UNBOUND type variable. `CommonResult`'s `data` is declared `T`, and a
            # raw `CommonResult` binds nothing — so this field holds a variable, not a
            # type. Rooting it would publish `shape_id: "T"`, and every unrelated `T`
            # in the module collides onto that one id: one shape claiming to describe
            # several unrelated payloads, which is this module's own stated rule
            # (`_body_reference`, §8.1 rule 2). The field keeps its wire type and gets
            # no shape, which marks its owner OPEN — the honest answer, and visible.
            #
            # Newly reachable with W24/W25: before the module edge was crossed, a raw
            # `CommonResult` had no fields at all, so nothing here could hold a variable.
            return described
        described["shape_id"] = parameterised_id(reference)
        referenced.append(described["shape_id"])
    return described


def parameterised_id(reference: dict[str, Any]) -> str:
    """A shape id carrying the reference's own bound arguments (F4 §5.2).

    `com/x/CommonResult#<com/x/UmsAdmin#>`, nested for a nested argument. No spaces,
    deliberately: `bare_descriptor` splits a symbol on its last space to drop module
    coordinates, and an id containing one would be silently truncated wherever that
    helper is applied to a shape id.

    A type VARIABLE argument contributes its own name — an unbound `CommonResult<T>`
    is a distinct thing from `CommonResult`, and the 10 such handlers on `mall-admin`
    should not silently join either group.
    """
    arguments = reference.get("arguments") or []
    symbol = str(reference["symbol"])
    if not arguments:
        return symbol
    return symbol + "<" + ",".join(parameterised_id(argument) for argument in arguments) + ">"


def _item_of(described: dict[str, Any]) -> str | None:
    """What the field holds, as JSON — a collection's element, or the shape an
    object field points at (ruling F3). Without it nothing links a field to the
    shape carrying its fields, and one `wire_type` cannot tell a sequence of
    strings from a sequence of records.

    D01 §5 states one grammar, `{wire_type, wire_format, nullable, shape_id?,
    item?}`, so an object field's descriptor is the whole one and not a shorter
    variant: two shapes of `item` would make every consumer detect which it was
    holding before it could read a single key.
    """
    held = described.get("item")
    if held is None and "shape_id" in described:
        held = described
    return None if held is None else json.dumps(held, sort_keys=True, separators=(",", ":"))
