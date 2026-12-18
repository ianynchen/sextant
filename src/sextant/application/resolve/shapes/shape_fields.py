"""Lists the fields a type declares, from facts or accessors."""

import dataclasses
import json
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.call_rules import lookup_of, rules_of
from sextant.application.resolve.base.dispatch import ancestry_of
from sextant.application.resolve.shapes.model_class_facts import library_bodies
from sextant.application.resolve.shapes.shape_rules import Rules
from sextant.domain.symbols import bare_descriptor, owner_of


@dataclass
class Fields:
    """Each type's wire fields — its own and its scanned ancestors' — resolved on the
    first ask and remembered (F4 §5.2).

    **A payload class extending another published only its OWN fields, and said the
    description was CLOSED.** Measured on `mall-admin`: `dto/OmsOrderDetail extends
    model/OmsOrder` published two fields (`orderItemList`, `historyList`) with
    `open: false`, and the merged contract is **46** — the parent declares 45, of which
    `serialVersionUID` is static and reaches no wire. So 2 of 46, and likewise
    `PmsProductParam` 7 of 49 and `SmsCouponParam` 2 of 20; `jhipster-sample-app`'s
    `ManagedUserVM` published 1 of 14. *(An earlier version of this note said 47, 50, 21
    and 15 — the parents' DECLARED counts, one static field each above what serialises.)*

    This repo's own fixture `DetailedOrderResult` published **1 of 3**: it declares
    `detail` and inherits `orderId` and `status`. *(It was described here as "2 of 4",
    which is not a state it was ever in — before `detail` was added it declared nothing at
    all and came out right through the accessor fallback, which is exactly why the fixture
    could not see this defect.)*

    A wire contract missing most of the payload, published as complete, is the over-claim
    NFR-2 rates worst, and DR-5 links services on exactly this comparison.

    It is the same walk `Accessors` already did for the accessor half, and the two
    halves disagreeing about whether inheritance counts was the whole defect: W26 gave
    accessors an ancestry and left fields without one.

    First declaration of a field NAME wins, so a subtype shadowing an ancestor's field
    takes precedence, and the walk order is `closure_of`'s — the superclass chain before
    interfaces — so which declaration that is never depends on iteration order (NFR-1).

    **That order is JVMS 5.4.3.3's, which is METHOD resolution**; field resolution is
    5.4.3.2 and searches superinterfaces BEFORE the superclass. Reusing the method walk is
    correct here anyway, and not by luck: an interface's own fields are implicitly static,
    `rows_of` drops every static field, so no interface can contribute a field for the
    two orders to disagree about. Shared with the accessor half rather than written twice,
    which is worth more than matching a search order neither can observe. *(This note said
    5.4.3.3 as though it were the field rule.)*

    **The PUBLICATION order is child-first, and a serializer's is not.** Jackson collects a
    superclass's fields before the subtype's, so the JSON on the wire reads `orderId,
    status, detail` where this publishes `detail, orderId, status`. `shape_fields.ordinal`
    is declaration order within the closure and never a claim about the order of keys in a
    document — no consumer reads it as one, and `content_hash` is over the row SET — so it
    is a difference from the framework rather than a divergence from it. Matching would
    mean the accessor half diverging from the field half, or changing with it, for an
    ordering nothing on the wire depends on.
    """

    workspace: Workspace
    _cache: dict[str, list[dict[str, Any]]] = dataclasses.field(default_factory=dict)
    _read: tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, str, bool]]]] | None = (
        dataclasses.field(default=None)
    )

    def of(self, base: str) -> list[dict[str, Any]]:
        """What `base` declares on the wire, its ancestors' included."""
        remembered = self._cache.get(base)
        if remembered is not None:
            return remembered
        own, ancestry = self._declared()
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for holder in closure_of(base, ancestry):
            for field in own.get(holder, []):
                if field["name"] in seen:
                    continue
                seen.add(field["name"])
                rows.append(field)
        self._cache[base] = rows
        return rows

    def reaches_an_unscanned_SUPERCLASS(self, base: str) -> bool:
        """Whether the closure above stops at a SUPERCLASS this workspace did not scan.

        An unscanned superclass may declare fields nobody here can see, so a subtype of
        one cannot claim a complete description (F7 §8.4's `<<open>>`, applied to the
        shape rather than only to the diagram). Before this, `PmsProductParam extends
        PmsProduct` and `SomeDto extends VendorBase` were indistinguishable in the output:
        both read `open: false`, one correctly and one not.

        **`extends` only, and the exclusion is the difference between a useful gap report
        and a flood.** An unscanned INTERFACE cannot contribute a wire field: an
        interface's own fields are constants, which `rows_of` drops as `static` — so
        implementing a MARKER interface says nothing about the payload. Counting it opened
        30 of `mall-admin`'s 107 shapes for one such interface with no members at all,
        which is an under-claim in the other direction.

        **This rule opens ZERO shapes on every corpus measured**, and that is recorded
        rather than implied. Across `mall-admin`, `jhipster-sample-app`,
        `spring-petclinic-rest` and the fixture, four shapes reach an unscanned superclass
        and all four are the fixture's protobuf messages, which the `descriptor is None`
        guard at the call site then excludes. So it is a rule shipped against a shape no
        corpus has — a payload extending a vendor jar's base class — declared and pinned
        rather than deferred, the same standing `<|..` has in the class diagram.
        *(An earlier version of this note claimed it kept "the four real unscanned-base
        cases" from being buried. Those four are `mall-admin`'s newly-open shapes, which
        are open because they hold an unscanned DATE type — nothing to do with this rule.)*
        """
        _own, ancestry = self._declared()
        described, every_base = self._described()
        # A library class whose header read its body (task 9c) is described by it, as a
        # scanned class is. Under the `c3` lookup every written parent is a base whose
        # fields a subclass takes, so any of them, at any depth, may open the shape (task 9c
        # review M1); under the JVM's, only the superclass chain can.
        return any(
            (kind == "extends" or every_base) and not is_scanned and parent not in described
            for holder in closure_of(base, ancestry)
            for parent, kind, is_scanned in ancestry.get(holder, [])
        )

    def _described(self) -> tuple[set[str], bool]:
        """The library classes whose header read their body, and whether every written parent
        is a base (`CallRules.type_headers`, the module fact's lookup as `dispatch_of` reads it)."""
        rules = rules_of(lookup_of(self.workspace))
        # No rule asks "is every parent a base": the one language with type headers is the
        # `c3` one, where every written parent is, so its header rule answers for it.
        return set(self.workspace.once(library_bodies)), rules.type_headers

    def _declared(
        self,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, str, bool]]]]:
        """Every field each type declares ITSELF, keyed by owner, plus the ancestry to
        walk them through. Read once per instance."""
        if self._read is not None:
            return self._read
        ancestry, _scanned = ancestry_of(self.workspace)
        self._read = (_declared_fields(self.workspace), ancestry)
        return self._read


def _declared_fields(workspace: Workspace) -> dict[str, list[dict[str, Any]]]:
    """Every field fact grouped by the type that declares it, in declaration
    order — the `ordinal` source (NFR-1)."""
    owners: dict[str, list[dict[str, Any]]] = {}
    for row in workspace.query("fields"):
        symbol = str(row["symbol"])
        # A symbol is module coordinates then a descriptor (D00 §5a); shape ids
        # and type references are both keyed on the descriptor alone.
        descriptor = bare_descriptor(symbol)
        owner = owner_of(descriptor)
        if owner is None:
            # A field with no owning type belongs to no shape.
            continue
        owners.setdefault(owner, []).append(
            {
                "symbol": symbol,
                "name": descriptor[len(owner) :].removesuffix("."),
                # `_json_object`, not a bare `json.loads`: the `fields` query projects
                # `signature -> 'returns'` with no NOT NULL predicate, so a fact that
                # omitted it reads back as SQL NULL and `str(None)` is `"None"` — the
                # exact crash this helper exists for, on the path that carries every
                # field in the workspace. Left bare until W26's review pointed out that
                # the helper was guarding the accessor path and not this one.
                "returns": _json_object(row["returns"]),
                "static": bool(row["static"]),
                "transient": bool(row["transient"]),
                # The annotation's value where it is not a plain type, and whether the
                # language lets the key be left out (`TypedDict`), Python's (D00 §5a).
                "annotation_value": _json_object(row["annotation_value"]) or None,
                "not_required": bool(row["not_required"]),
                # Declared only where the class body never runs (`if TYPE_CHECKING:`): no field.
                "never_runs": bool(row["never_runs"]),
            }
        )
    return owners


def _json_object(value: object) -> dict[str, Any]:
    """One optional JSON column read as a mapping, empty when the fact omitted it.

    `str(None)` is `"None"`, which `json.loads` rejects — so a column a scanner left
    unwritten took the whole expansion pass down rather than reading as "nothing was
    said". Absence means the fact stated nothing, never that the pass should stop.
    """
    if value is None:
        return {}
    parsed = json.loads(str(value))
    return parsed if isinstance(parsed, dict) else {}


def _property_name(method: str, prefix: str) -> str | None:
    """The property a bean accessor names, or None when the method names none.

    Jackson's `legacyManglePropertyName`, which is what runs unless a module turns on
    `MapperFeature.USE_STD_BEAN_NAMING` — read from jackson-databind 2.22.1's own
    bytecode rather than from its documentation (§5.3):

    * a bare `get()`/`is()` names nothing (the length-equals-offset arm returns null),
      which is why `Streamable`'s own `get()` is not a `Slice`'s wire field;
    * the leading RUN of upper-case letters is lowercased, not just the first, and the
      remainder is then appended WHOLE — `getURL` is `url` and `getURLValue` is
      `urlvalue`, not `urlValue`. Lowercasing only the first character would publish
      `uRL`; stopping the run at the first letter of the next word would publish
      `urlValue`. Both are names no Jackson on either side of the wire writes, and
      `urlValue` is what this looks like it should produce, which is why it is pinned.
      (`URLValue` is the answer under `MapperFeature.USE_STD_BEAN_NAMING`, which is off
      by default and is a different strategy, not a different reading of this one.)
    """
    if not method.startswith(prefix):
        return None
    rest = method[len(prefix) :]
    if not rest:
        return None
    if rest[0].islower():
        return rest
    lowered: list[str] = []
    for index, character in enumerate(rest):
        if character.lower() == character:
            return "".join(lowered) + rest[index:]
        lowered.append(character.lower())
    return "".join(lowered)


@dataclass
class Accessors:
    """Each type's bean accessors, its own and its scanned ancestors', resolved on the
    first ask and remembered (F4 §5.2, W26).

    **Nothing is read until something asks**, and `derive_shapes` runs once per catalog,
    so building the map eagerly scanned every method symbol and walked the whole type
    graph forty-odd times before knowing whether any answer was wanted. Measured on
    `mall-admin`: eager cost 15s of a 90s resolve.

    The saving is in the ORDER, not in rarity — this docstring used to add "which most
    catalogs never reach", and W26's review measured that as false. `of` is also asked
    from the `open` computation, once per referenced type that is neither declared nor a
    descriptor, which is the ordinary case on any corpus reporting unexpanded types. So
    the map really is built for most catalogs; it is built at the first ask rather than at
    construction, which is what the measurement above is about.

    **Resolved per type asked about rather than per type that DECLARES an accessor**, and
    that is why `of` walks rather than reading a prebuilt dict. A first attempt keyed the
    map on the types that declare one, which drops the purest form of the shape: a type
    that declares no accessor of its own and inherits every one of them — `interface
    OrderPage extends Page<OrderView> {}` — had no entry at all, so the fallback never
    fired for it. That is the same mistake `scripts/corpus_shapes.py` records making about
    resolvable calls, where "the owner declares at least one method of its own" dropped
    `PetType` and `Specialty` and understated the count by 27%. Membership in a declaring
    set is not the question; what the type PRESENTS is.
    """

    workspace: Workspace
    rules: "Rules"
    # `dataclasses.field`, qualified: `field` is a loop variable of this module (`Fields.of`),
    # and an unqualified import here shadows it.
    _cache: dict[str, list[dict[str, Any]]] = dataclasses.field(default_factory=dict)
    _read: tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, str, bool]]]] | None = (
        dataclasses.field(default=None)
    )

    def of(self, base: str) -> list[dict[str, Any]]:
        """What `base` presents on the wire, in declaration order.

        First declaration of a property name wins, so an override on the subtype takes
        precedence over the ancestor it overrides — and the walk order is JVMS 5.4.3.3's
        (superclass chain before interfaces), so which declaration that is never depends
        on iteration order (NFR-1).
        """
        if not self.rules.accessors:
            return []
        remembered = self._cache.get(base)
        if remembered is not None:
            return remembered
        own, ancestry = self._declared()
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for holder in closure_of(base, ancestry):
            for accessor in own.get(holder, []):
                if accessor["name"] in seen:
                    continue
                seen.add(accessor["name"])
                rows.append(accessor)
        self._cache[base] = rows
        return rows

    def _declared(
        self,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, str, bool]]]]:
        """Every accessor each type declares ITSELF, keyed by owner, plus the ancestry to
        walk them through. Read once per instance.

        `symbol` is the accessor METHOD's symbol, not a field's, and that is deliberate:
        `rows_of` looks up `annotations_of(symbol)`, and a naming or ignore annotation on
        a payload type with no fields is written on the getter. The method is where the
        annotation is, so the method is what is asked about.

        The query already returns only public, zero-argument methods that reach a wire
        type — the accessor's own definition, which a shape model can narrow but never
        widen. A return that reaches NO wire type is excluded there by its empty
        `wire_type` — the projection's own answer, which covers both the no-value return
        and the uninstantiable placeholder type beside it; the guard that tested the
        `returns` KEY instead let both through (W26 review). What is left here is what
        the DECLARED prefixes decide.
        """
        if self._read is not None:
            return self._read
        ancestry, _scanned = ancestry_of(self.workspace)
        own: dict[str, list[dict[str, Any]]] = {}
        for row in self.workspace.query("accessor_declarations"):
            if row["enclosing"] is None:
                continue
            # Optional on the fact and read back as SQL NULL when a scanner wrote none
            # (D00 §5a) — the ASM one always writes it for a method, but a reader that
            # assumed so crashed the whole pass on a fact that did not.
            modifiers = _json_object(row["modifiers"])
            # A bridge or other compiler-generated forwarder is not a method anyone wrote,
            # and it carries the same name as the one they did.
            if modifiers.get("static") or modifiers.get("synthetic"):
                continue
            returns = _json_object(row["signature"]).get("returns")
            if not isinstance(returns, dict):
                continue
            descriptor = bare_descriptor(str(row["symbol"]))
            owner = owner_of(descriptor)
            if owner is None:
                continue
            method = descriptor[len(owner) :].removesuffix(".").split("(")[0]
            for prefix, required_wire_type in self.rules.accessors:
                if (
                    required_wire_type is not None
                    and returns.get("wire_type") != required_wire_type
                ):
                    continue
                name = _property_name(method, prefix)
                if name is None:
                    continue
                own.setdefault(owner, []).append(
                    {
                        "symbol": str(row["symbol"]),
                        "name": name,
                        "returns": returns,
                        "static": False,
                        "transient": False,
                    }
                )
                break
        self._read = (own, ancestry)
        return self._read


def closure_of(start: str, ancestry: dict[str, list[tuple[str, str, bool]]]) -> list[str]:
    """`start` and every ancestor above it, in JVMS 5.4.3.3's search order — the
    superclass chain to exhaustion, THEN the interfaces breadth-first.

    The order is the same one `dispatch.resolve` walks, and for the same reason W22's
    review found the hard way: answering from a depth-1 interface while a depth-2
    superclass holds the declaration recreates the defect one level deeper.
    """
    order: list[str] = []
    seen: set[str] = set()
    queue = [start]
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        order.append(current)
        parents = ancestry.get(current, [])
        queue = (
            [parent for parent, kind, _ in parents if kind == "extends"]
            + queue
            + [parent for parent, kind, _ in parents if kind == "implements"]
        )
    return order


def declared_shapes(workspace: Workspace) -> dict[str, dict[str, Any]]:
    """Every `declared_shape` fact (2G design §3), keyed by its own `symbol` —
    the lookup a payload type reference meets once expansion reaches it.
    `bare_descriptor` normalizes the key the same way `_declared_fields`
    above normalizes its owners: a compiled shape's symbol is the generated
    class it travels as (bare today, since that is what `JvmGeneratedNaming`
    emits), but nothing here should depend on a naming implementation never
    prefixing one with module coordinates — normalizing both maps the same
    way is what makes "either map" below actually true rather than true by
    accident.

    A symbol may legitimately arrive more than once — a shared nested type is
    declared once per schema payload that inlines it (2G design §3's own
    interpreter docstring) — so later rows win; ordered by `(symbol,
    document_id)` first, the interpreter's own sort key, so which row that is
    never depends on read order (NFR-1).
    """
    return {
        bare_descriptor(str(row["symbol"])): {
            "evidence": str(row["evidence"]),
            "fields": json.loads(str(row["fields"])),
        }
        for row in workspace.query("declared_shapes")
    }


def enum_symbols(workspace: Workspace) -> set[str]:
    """The declared types the facts call enumerations, as the descriptors a
    type reference is keyed on.

    Read once per pass rather than once per field, for the reason
    `scope_prefixes_of` is: the answer is on the referenced type's own fact, not
    on the reference that reaches it.
    """
    return {bare_descriptor(str(row["symbol"])) for row in workspace.query("enum_types")}
