"""Expansion is computed here rather than in SQL for two reasons: it re-roots
every field through the same wrapper rules, and the `item` descriptor is
recursive — assembled bottom-up over a queue of shapes, which one statement
cannot express. The derivation is handed the finished rows."""

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.shapes.model_fields import ModelNames
from sextant.application.resolve.shapes.model_naming import FieldName, weaker
from sextant.application.resolve.shapes.nullability import _nullability_of, _scope_prefixes
from sextant.application.resolve.shapes.rooting import root_type
from sextant.application.resolve.shapes.shape_fields import (
    _Accessors,
    _declared_shapes,
    _enum_symbols,
    _Fields,
)
from sextant.application.resolve.shapes.shape_rules import _Rules, _rules_of
from sextant.application.resolve.values import cached_value_index
from sextant.domain.symbols import bare_descriptor, names_a_type, owner_of


@dataclass(frozen=True)
class ExpandedShapes:
    """What the pass could not expand: types with no field facts and no
    `known_types` entry. Returned rather than dropped because M04 reports
    them (D2) — a catalog grows from observation, and a gap nobody can see is
    a gap nobody closes."""

    unexpanded_types: tuple[str, ...]


def derive_shapes(
    workspace: Workspace,
    catalog: Catalog,
    roots: Sequence[str],
    directions: tuple[AbstractSet[str], AbstractSet[str]] | None = None,
) -> ExpandedShapes:
    """Expands each root into a `shapes` row and its `shape_fields`, following
    every reference it finds.

    `directions` is the roots a request carries and the roots a response carries, for a shape
    model that names a field option dropping a field from output (`excluded_when`, task 9
    review M4): such a field leaves a shape only responses reach, stays in one only requests
    reach, and stays at `partial` in one both reach or whose direction is not known (None).

    Cycles terminate by construction: an `object` field holds a *reference* to
    another shape, never an inlining, so `Node { Node parent; }` needs no depth
    counter — only the discipline that each shape is expanded once.
    """
    rules = _rules_of(catalog)
    scope_prefixes = _scope_prefixes(workspace, rules)
    names = _model_names(workspace, catalog, rules)
    declared = _Fields(workspace=workspace)
    accessors = _Accessors(workspace=workspace, rules=rules)
    descriptors = _declared_shapes(workspace)
    parameters = _type_parameters(workspace)
    # Built once per load and shared by every catalog's expansion (`Workspace.once`):
    # the fold over every declared symbol ran 79 times on `mall-admin`.
    tiers = workspace.once(_origin_tiers)
    enums = _enum_symbols(workspace)
    shapes: list[dict[str, object]] = []
    fields: list[dict[str, object]] = []
    unexpanded: list[str] = []
    # A list, not a set: the order shapes are reached in decides the order rows
    # are written and the order the report names gaps (NFR-1).
    pending = list(dict.fromkeys(roots))
    expanded: set[str] = set()
    # Per shape, the shapes it references and its fields an output option drops (`excluded_when`):
    # ordinal -> True, or None where the option is written as no literal.
    edges: dict[str, list[str]] = {}
    dropped: dict[str, dict[int, bool | None]] = {}
    # Per shape, its fields written on output only (`output_fields`, task 9c), and whether its
    # output and its input are built by something other than its fields (`output_open_when`).
    output_only: dict[str, set[int]] = {}
    hooked: dict[str, tuple[bool, bool]] = {}

    while pending:
        shape_id = pending.pop(0)
        if shape_id in expanded:
            continue
        expanded.add(shape_id)
        referenced: list[str] = []
        # A type owning a `declared_shape` takes ONLY its declared fields,
        # never bytecode ones (the never-a-blend rule, D01 §3): a compiled
        # schema class's own fields are serializer machinery — bitfields,
        # cached hash codes — not the wire contract the schema states, so
        # `declared.get(shape_id, [])` is never consulted once a descriptor
        # is found here.
        # F4 §5.2 (W25). A parameterised id names a type plus its bound arguments, and
        # everything the workspace holds is keyed on the type ALONE — its fields, its
        # declared shape, its formal parameters. So the base is what is looked up, and
        # the binding is applied to the fields that come back.
        base, arguments = bindings_of(shape_id)
        substitution = _substitution(parameters.get(base, []), arguments)
        descriptor = descriptors.get(base)
        # F4 §5.2 (W26). Fields first, accessors only when the fields produced NO wire
        # contract — which keeps this purely additive: every shape that had rows before
        # has the same rows now, and the fallback replaces an empty answer rather than
        # competing with a real one. The trigger is the empty ROW SET rather than an
        # absent field fact, so a type whose only fields are static or `@JsonIgnore`d
        # falls back too; those are the same "we found no contract" as an interface's
        # no fields at all, and a shape with neither fields nor accessors is still open.
        #
        # **A type whose accessors are ALL filtered out is CLOSED with zero fields**, and
        # that is the answer rather than a hole (W26 review raised it; measured and
        # rejected). `_rows_of`'s only filters are `static`/`transient` and the catalog's
        # own `ignore` list, and every one of those means the member is genuinely not on
        # the wire — a type whose every accessor carries `@JsonIgnore` serialises as `{}`,
        # and `{}` is a complete description. It is also exactly what the FIELD path does
        # one line up: a class whose fields are all ignored has `base in declared` and is
        # closed too. Making the accessor half report open would leave the two halves
        # disagreeing about one question.
        from_accessors = False
        # The ordinals of fields read on input under a name other than the one published.
        renamed: set[int] = set()
        if descriptor is not None:
            rows = _declared_rows_of(descriptor, referenced)
        else:
            rows = _rows_of(
                workspace,
                rules,
                scope_prefixes,
                _bound(declared.of(base), substitution),
                enums,
                referenced,
                (base, names),
                dropped.setdefault(shape_id, {}),
                output_only.setdefault(shape_id, set()),
                renamed,
            )
            if not rows:
                from_accessors = bool(accessors.of(base))
                rows = _rows_of(
                    workspace,
                    rules,
                    scope_prefixes,
                    _bound(accessors.of(base), substitution),
                    enums,
                    referenced,
                )
        pending.extend(referenced)
        edges[shape_id] = list(referenced)
        # Expansion needs field facts, and only scanned types have them, so a
        # type without them stops here whoever wrote it (ruling F4). Its
        # reference is still kept: an open, zero-field shape row (D2).
        # `declared.of(base)` rather than "does `base` declare a field of its own": a type
        # that declares none and inherits all of them IS described, and asking only about
        # its own facts reported `DetailedOrderResult extends OrderResult` unexpandable
        # while publishing both of its inherited fields. Same shape as the mistake
        # `_Accessors` records for accessors and `corpus_shapes.py` for resolvable calls.
        expandable = descriptor is not None or bool(declared.of(base)) or from_accessors
        if not expandable:
            unexpanded.append(shape_id)
        # Task 9c: a model whose configuration lets it take keys no field declares
        # (`open_when`), and one whose output or input something other than its fields builds
        # (`output_open_when`, decided per direction below).
        takes_more = False
        if names is not None and descriptor is None:
            takes_more = names.opened(base)
            output_opens, input_opens = names.output_opens(base)
            # A field read under another name than the published one, or one not read, leaves
            # the shape's INPUT field set described under names a request does not use (N13 B
            # keeps one shape, under output names): a shape input reaches is open.
            input_opens = input_opens or bool(renamed)
            if output_opens or input_opens:
                hooked[shape_id] = (output_opens, input_opens)
        shapes.append(
            {
                "shape_id": shape_id,
                "content_hash": _content_hash(rows),
                # Direct, never transitive: a shape is open because a field of
                # its own stopped, not because something further down did.
                # A referenced type closes the field every way it can be
                # expanded — bytecode fields, a declared shape's own, or the bean
                # accessors W26 reads when a type has no fields. The third had to be
                # added here as well as at `expandable` above: `Page`'s `pageable`
                # field holds `Pageable`, an interface expansion now describes in
                # full, and a shape reported OPEN because of a field that is in fact
                # described is a gap report pointing at nothing.
                # F4 §5.2 (W25): where the declaring class file was read from. A
                # contract whose fields came from a neighbour's compiled output reads
                # exactly like one from this module unless the row says so.
                "origin_tier": tiers.get(base),
                "open": not expandable
                # F4 §5.2. An UNSCANNED superclass may declare fields nobody here can
                # see, so a subtype of one is not a complete description however many
                # fields of its own were read. Before this, a type extending a scanned
                # parent and one extending a vendor jar's base both read `open: false`.
                #
                # **Only where the fields came from BYTECODE.** A type owning a
                # `declared_shape` takes its contract from the schema and never from its
                # class file (the never-a-blend rule, D01 §3), so whatever its GENERATED
                # class happens to extend says nothing about the payload — every protobuf
                # message extends the runtime's `GeneratedMessage`, which is unscanned,
                # and counting it opened all four of the fixture's proto shapes while the
                # `.proto` describes them completely.
                or (descriptor is None and declared.reaches_an_unscanned_SUPERCLASS(base))
                or any(
                    held not in descriptors and not declared.of(held) and not accessors.of(held)
                    for held in referenced
                )
                # F4 §5.2 (W25). A field holding an UNBOUND type variable — a raw
                # `CommonResult`'s `data`, declared `T` and bound to nothing — gets no
                # shape id, because a variable's name means something only inside the
                # declaration that introduced it. The field is therefore undescribed,
                # and a shape with an undescribed field is OPEN. Without this the raw
                # envelope reported `open: false` while saying nothing about its own
                # payload, which is a stronger claim than the evidence supports.
                or any(_holds_an_undescribed_object(row) for row in rows)
                # N12: a field whose wire name a generator no entry names would give is not
                # guessed at (§2g), so the description is not complete.
                or any(row["wire_name"] is None for row in rows)
                or takes_more,
            }
        )
        fields.extend(
            {"shape_id": shape_id, "ordinal": ordinal, **row} for ordinal, row in enumerate(rows)
        )

    if any(dropped.values()) or any(output_only.values()) or hooked:
        shapes, fields = _without_excluded(
            shapes, fields, (dropped, output_only, hooked), edges, directions
        )
    # Fields first: the shape row is what marks a shape settled for a later
    # catalog, so it is written once its fields are in (D02 §5).
    workspace.derive("shape_fields", fields=fields)
    workspace.derive("shapes", shapes=shapes)
    return ExpandedShapes(unexpanded_types=tuple(unexpanded))


def _reached(starts: AbstractSet[str], edges: dict[str, list[str]]) -> set[str]:
    """Every shape `starts` reach through the fields' references."""
    seen: set[str] = set()
    pending = list(starts)
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(edges.get(current, ()))
    return seen


def _without_excluded(
    shapes: list[dict[str, object]],
    fields: list[dict[str, object]],
    marked: tuple[
        dict[str, dict[int, bool | None]], dict[str, set[int]], dict[str, tuple[bool, bool]]
    ],
    edges: dict[str, list[str]],
    directions: tuple[AbstractSet[str], AbstractSet[str]] | None,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The shapes and fields with each field an output option drops (`excluded_when`) left out
    of a shape only responses reach, kept in one only requests reach, and kept at `partial`
    anywhere else: one shape holds both directions (N13 B), so a field present in one and
    absent in the other is described there only in part. A field whose option is written as
    no literal is `partial` wherever it stays.

    A field written on output only (`output_fields`, task 9c) is the mirror: left out of a
    shape only requests reach, kept in one only responses reach, `partial` anywhere else. A
    shape whose output something other than its fields builds (`output_open_when`) is open
    unless only requests reach it; one whose input is built so, unless only responses do."""
    dropped, written_only, hooked = marked
    inputs = _reached(directions[0], edges) if directions is not None else set()
    outputs = _reached(directions[1], edges) if directions is not None else set()
    by_shape: dict[str, list[dict[str, object]]] = {}
    for row in fields:
        by_shape.setdefault(str(row["shape_id"]), []).append(row)
    kept_fields: list[dict[str, object]] = []
    kept_shapes: list[dict[str, object]] = []
    for shape in shapes:
        shape_id = str(shape["shape_id"])
        marks = dropped.get(shape_id) or {}
        outputs_only = written_only.get(shape_id) or set()
        rows = by_shape.get(shape_id, [])
        output_only = shape_id in outputs and shape_id not in inputs
        input_only = shape_id in inputs and shape_id not in outputs
        output_opens, input_opens = hooked.get(shape_id, (False, False))
        if (output_opens and not input_only) or (input_opens and not output_only):
            shape = {**shape, "open": True}
        if marks or outputs_only:
            rewritten: list[dict[str, object]] = []
            for row in rows:
                ordinal = int(str(row["ordinal"]))
                if ordinal in outputs_only:
                    if input_only:
                        continue
                    if not output_only:
                        row = {**row, "resolution": weaker(str(row["resolution"]), "partial")}
                if ordinal in marks:
                    excluded = marks[ordinal]
                    if excluded is True and output_only:
                        continue
                    if excluded is None or not input_only:
                        row = {**row, "resolution": weaker(str(row["resolution"]), "partial")}
                rewritten.append(row)
            rows = [{**row, "ordinal": ordinal} for ordinal, row in enumerate(rewritten)]
            payload = [
                {key: value for key, value in row.items() if key not in ("shape_id", "ordinal")}
                for row in rows
            ]
            shape = {**shape, "content_hash": _content_hash(payload)}
        kept_shapes.append(shape)
        kept_fields.extend(rows)
    return kept_shapes, kept_fields


def _model_names(workspace: Workspace, catalog: Catalog, rules: "_Rules") -> ModelNames | None:
    """The catalog's shape model's call-read naming (N12), None where it has none: each field's
    value is read through the walk's index, the one the engines built
    (`index_build.cached_value_index`)."""
    if rules.naming is None:
        return None
    index = cached_value_index(
        workspace,
        catalog.not_hand_offs,
        catalog.hand_off_effects,
        catalog.bean_models,
        catalog.value_annotations,
        returns_arguments=catalog.returns_arguments,
    )
    return ModelNames(workspace, rules.naming, index)


@dataclass
class ModelFields:
    """Each model's fields as its shape model names them (N12), for a reader of a model as a set
    of request parameters (plan 2026-11-08-python-fastapi-inbound R25): the fields expansion
    publishes, its own and its scanned ancestors', each with its `FieldName`."""

    names: ModelNames
    fields: "_Fields"

    def of(self, model: str) -> list[tuple[str, FieldName]] | None:
        """`model`'s fields in declaration order, `(declared name, FieldName)`; None where it has
        none to read."""
        declared = [
            field
            for field in self.fields.of(model)
            if not field["static"]
            and not field["transient"]
            and not field.get("never_runs")
            and not self.names.is_private(field["name"])
        ]
        if not declared:
            return None
        return [
            (
                field["name"],
                self.names.of(
                    model,
                    owner_of(bare_descriptor(str(field["symbol"]))) or model,
                    field["name"],
                    field.get("annotation_value"),
                ),
            )
            for field in declared
        ]


def model_fields(workspace: Workspace, catalog: Catalog) -> ModelFields | None:
    """`ModelFields` for the catalog's shape model, None where it reads no names off calls."""
    names = _model_names(workspace, catalog, _rules_of(catalog))
    return None if names is None else ModelFields(names, _Fields(workspace=workspace))


def _origin_tiers(workspace: Workspace) -> dict[str, str]:
    """Where each declared type's class file was read from, by bare symbol (W25).
    Read through `Workspace.once`, so the map is read and never written into."""
    tiers = {
        str(row["document_id"]): str(row["origin_tier"]) for row in workspace.query("documents")
    }
    return {
        bare_descriptor(str(row["symbol"])): tiers[str(row["document_id"])]
        for row in workspace.query("declared_symbols_with_documents")
        if str(row["document_id"]) in tiers
    }


def _type_parameters(workspace: Workspace) -> dict[str, list[str]]:
    """The formal type parameter NAMES each generic type declares, in declaration
    order, keyed by bare symbol (F4 §5.2, W25).

    Order is the binding: a reference's `arguments` are positional, so
    `CommonResult<UmsAdmin>` binds the first declared name to `UmsAdmin`. Only TYPE
    declarations are kept — a generic METHOD declares its own parameters under the same
    key, and binding a class's argument to a method's variable of the same name would
    substitute across two unrelated scopes.
    """
    found: dict[str, list[str]] = {}
    for row in workspace.query("type_parameters"):
        symbol = bare_descriptor(str(row["symbol"]))
        if "(" in symbol:
            continue
        # A list rather than an object, so `_json_object` does not fit — the same
        # absent-column reasoning applies and is spelled out here.
        raw = row["type_parameters"]
        declared = [] if raw is None else json.loads(str(raw))
        found[symbol] = [str(entry["name"]) for entry in declared if entry.get("name")]
    return found


def _substitution(names: list[str], arguments: list[str]) -> dict[str, str]:
    """`{variable name: bound shape id}`, positionally.

    A reference carrying fewer arguments than the declaration has parameters — a raw
    type — binds nothing rather than binding what it can: a partial binding would leave
    some fields substituted and others holding a variable, which reads as a real type to
    everything downstream.
    """
    if not names or len(names) != len(arguments):
        return {}
    return dict(zip(names, arguments, strict=True))


def _bound(members: list[dict[str, Any]], substitution: dict[str, str]) -> list[dict[str, Any]]:
    """`members` with the shape id's own type arguments substituted into each declared
    type — the one operation fields and accessors both need (W25 for the first, W26 for
    the second), written once rather than beside each caller.

    **Substitution is by variable NAME, across the whole ancestry.** `Page<T>` binds its
    own `T`, and `Slice`'s `getContent(): List<T>` is reached through the closure — so
    the binding lands because both declarations spell the variable `T`, which is what
    Spring's do. A hierarchy that RENAMES the variable (`interface Page<P> extends
    Slice<T>`) leaves `getContent`'s `T` bound to nothing, and an unbound variable gets
    no shape id at all (`_described`) — the field reads as undescribed and the shape
    stays open. That is the safe direction to be wrong in: the answer degrades to what
    it was before W26 rather than binding a variable to whatever sat at that position.
    """
    if not substitution:
        return members
    return [
        {**member, "returns": _substituted(member.get("returns"), substitution)}
        for member in members
    ]


def _substituted(returns: object, substitution: dict[str, str]) -> object:
    """One field's declared type with its variables replaced by what they are bound to.

    Recursive, because a variable can appear nested — `List<T>` inside `Page<T>`. The
    replacement carries the bound id in `symbol`; the wire attributes come from the
    variable's own reference, which is what the field's serialiser sees.
    """
    if not isinstance(returns, dict):
        return returns
    symbol = str(returns.get("symbol", ""))
    bound = substitution.get(symbol)
    replaced = dict(returns)
    if bound is not None:
        base, _ = bindings_of(bound)
        replaced["symbol"] = base
        replaced["arguments"] = returns.get("arguments") or []
        # `object` is what a bound type reference is; the variable's own `wire_type`
        # was already `object` for a class-bounded parameter, and this keeps a bound
        # scalar honest rather than asserting a wire mapping nobody measured.
        return replaced
    replaced["arguments"] = [
        _substituted(argument, substitution) for argument in (returns.get("arguments") or [])
    ]
    return replaced


def _rows_of(
    workspace: Workspace,
    rules: _Rules,
    scope_prefixes: list[tuple[str, bool]],
    declared: list[dict[str, Any]],
    enums: set[str],
    referenced: list[str],
    model: tuple[str, ModelNames | None] = ("", None),
    dropped: dict[int, bool | None] | None = None,
    output_only: set[int] | None = None,
    renamed: set[int] | None = None,
) -> list[dict[str, object]]:
    """One projected row per field that reaches the wire, appending every shape
    the fields reference to `referenced`. `model` is the type the fields describe and the
    shape model's call-read naming (N12), None where it has none. `dropped` receives the
    ordinal of each row an output option drops (`excluded_when`): True, or None where the
    option is written as no literal. `output_only` receives the ordinal of each row written on
    output only (`output_fields`, task 9c), and `renamed` each row read on input under another
    name than its published one, or under one not read."""
    rows: list[dict[str, object]] = []
    shape, names = model
    for field in declared:
        written_only = None
        if field["static"] and not field["transient"] and names is not None:
            holder = owner_of(bare_descriptor(str(field["symbol"])))
            written_only = names.output_field(shape, holder or shape, field["name"])
        if written_only is not None and not names.is_private(field["name"]):  # type: ignore[union-attr]
            output, returns = written_only
            rows.append(
                _output_row(
                    workspace, rules, scope_prefixes, enums, referenced, field, output, returns
                )
            )
            if output_only is not None:
                output_only.add(len(rows) - 1)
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
            if renamed is not None and named.input != named.output:
                renamed.add(len(rows))
        # Rooted first: a field inside a declared envelope is described by what
        # the envelope holds, not by the envelope (D02 §2a).
        rooted = root_type(field["returns"], rules.wrappers)
        described = _described(rules, rooted.reference, enums, referenced)
        nullable, resolution = _nullability_of(
            rules,
            rooted.reference,
            described["nullable"],
            annotations,
            scope_prefixes,
            field["symbol"],
        )
        if named is not None and named.excluded is not False and dropped is not None:
            dropped[len(rows)] = named.excluded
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
    workspace: Workspace,
    rules: _Rules,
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
        described = _described(rules, rooted.reference, enums, referenced)
        nullable, resolution = _nullability_of(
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


def _declared_rows_of(shape: dict[str, Any], referenced: list[str]) -> list[dict[str, object]]:
    """One projected row per `DeclaredFieldFact`, appending every shape a field
    references to `referenced` — `_rows_of`'s declared-shape counterpart.

    Nothing here is re-derived: `wire_name`, `wire_type`, `wire_format`,
    `field_number`, `required` and `nullable` already arrive in D00 §5b's wire
    vocabulary, projected by the interpreter that understands the schema
    format (2G design §3), so this only reshapes them into the row grammar
    `_rows_of` also produces — never re-answers a question the schema already
    settled. `resolution` is `"resolved"` throughout: a schema's own
    presence/nullability rule is as settled an answer as a known type's own
    override (`_nullability_of`'s same-named branch). `evidence` is the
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
    the way `_shape_roots_of` (contracts.py) walks a finished descriptor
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
    rules: _Rules, declared_name: str, annotations: list[dict[str, object]]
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


def _described(
    rules: _Rules, reference: dict[str, Any], enums: set[str], referenced: list[str]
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
            described["item"] = _described(rules, reference["arguments"][-1], enums, referenced)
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


def bindings_of(shape_id: str) -> tuple[str, list[str]]:
    """A parameterised id split back into its base symbol and its arguments.

    The inverse of `parameterised_id`, and it has to be a parse rather than a lookup
    because the id is what travels: a `shapes` row, an endpoint's payload column and an
    exported bundle carry the id and nothing beside it."""
    if not shape_id.endswith(">") or "<" not in shape_id:
        return shape_id, []
    base, _, rest = shape_id.partition("<")
    inner = rest[:-1]
    arguments: list[str] = []
    depth = 0
    current = ""
    for character in inner:
        if character == "<":
            depth += 1
        elif character == ">":
            depth -= 1
        if character == "," and depth == 0:
            arguments.append(current)
            current = ""
            continue
        current += character
    if current:
        arguments.append(current)
    return base, arguments


def _holds_an_undescribed_object(row: dict[str, Any]) -> bool:
    """Whether a field row holds an object this expansion could not name.

    An `object` field normally carries a `shape_id` pointing at the shape holding its
    fields. One that does not is a field whose type we have no name for — today, an
    unbound type variable — and its owner cannot claim to be a closed description.

    **Through the element chain, not only at the top.** W25 tested the row's own
    `wire_type` alone, so a field declared `List<T>` on a raw type came out `array`
    holding an undescribed `object` and its owner was reported CLOSED — a complete
    description of a payload whose element type is unnamed. A generic type declaring a
    collection of its own parameter is the ordinary source that reaches it, and W26's own
    `Slice<T>.getContent()` is the same shape one hierarchy up. An over-claim is the direction NFR-2 rates worst, and this
    one also hides itself: `open` is what puts a shape in the gap report at all.
    """
    # `_item_of` returns the descriptor itself for an object that HAS a `shape_id`, so
    # a described object always carries an item. An `object` row with none is precisely
    # the case where nothing could be named.
    if row.get("wire_type") == "object" and row.get("item") is None:
        return True
    held = row.get("item")
    if held is None:
        # An ARRAY with no element descriptor is a RAW collection — `List` written with
        # no type argument — and its element type is exactly as unnamed as the unbound
        # variable above (W26 review). Every other `wire_type` genuinely holds nothing:
        # a `string` or an `integer` has no element to describe and is complete as it is.
        # Zero live instances across the fixture and the three corpora, so this closes a
        # hole rather than changing a published answer.
        return bool(row.get("wire_type") == "array")
    return _describes_no_object(json.loads(str(held)))


def _describes_no_object(described: dict[str, Any]) -> bool:
    """Whether an `item` descriptor, or anything it holds in turn, describes no object it
    could name — `List<List<T>>` is why this recurses rather than looking once."""
    if described.get("wire_type") == "object" and "shape_id" not in described:
        return True
    held = described.get("item")
    if held is None:
        # The nested twin of the raw-collection case above: `List<List>` is as unnamed
        # one level down as `List` is at the top.
        return bool(described.get("wire_type") == "array")
    return isinstance(held, dict) and _describes_no_object(held)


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


def _content_hash(rows: list[dict[str, object]]) -> str:
    """Change detection, never identity (ruling F1): `item` points at other
    shapes by `shape_id`, so a content-derived identity for a type that refers
    to itself would depend on itself. Taken over the rows in order, because
    two runs that disagree on field order are two different answers (NFR-1)."""
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "md5:" + hashlib.md5(payload, usedforsecurity=False).hexdigest()
