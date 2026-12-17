"""Reads what a `single_call` catalog says (D02 §2): the record the engine runs on, or the
refusal of a catalog whose words cannot be honoured (`word_checks.py`)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.engines.single_call.word_checks import (
    ADDRESS_ARG_2,
    ADDRESS_PARTS,
    ADDRESS_SEPARATOR,
    CHANNEL_VIA,
    CLASS_ARG,
    DEFAULT_ADDRESS,
    DESCRIPTOR,
    IDENTITY,
    LAMBDA_ARG,
    LAMBDA_STEPS,
    METHOD_CASE,
    address_separator_of,
    channel_via_entries,
    refuse_options_rung,
    validate_client_rows,
    validate_default_address,
    validate_key_rows,
    validate_methods,
    validate_record_wrappers,
)
from sextant.application.resolve.shapes.call_facts import (
    FieldSources,
    field_sources_of,
    type_carriers_of,
)
from sextant.application.resolve.shapes.client_base_key import (
    ClientBase,
    client_base_of,
    request_url_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.shapes.url_join import RequestUrl
from sextant.domain.symbols import parameter_types


@dataclass(frozen=True)
class Written:
    """A position the row writes: an argument reference (`value_index.argument_slot`), or None
    where the key stands with no value (`url_arg:`). That is not an absent key: the row says
    that the call has an address, so its configured one is not read, and names no argument
    that holds it, so the address is unread."""

    reference: Any


@dataclass(frozen=True)
class ChannelVia:
    """One call of `channel_via`, which made the destination handed over. Who it is and which
    of its arguments is the name are the value walk's to read, from the table the loader
    hoisted (`catalog.value_model`): here they are checked for their form alone."""

    # The argument of that call which is the class of the key it makes (spec 2026-11-05 §2),
    # read by `passes/dispatch_hops.py`. None: the key carries no class.
    class_arg: int | None


@dataclass(frozen=True)
class LambdaStep:
    """One call inside a builder lambda (`OI-74`, W57)."""

    # A LIST or a scalar (§3.1).
    owners: tuple[str, ...]
    method: str
    channel_arg: Written | None
    body_arg: Written | None


@dataclass(frozen=True)
class TypeIdentity:
    """`path_from_argument_type` (2I design §4, form 1): the operation is named on the declared
    type of the argument handed over, by an annotation."""

    arg: int
    # A LIST or a scalar (§3.1), in the file's order: the first spelling the type carries
    # answers. `spring-ws-template.yml` reads the operation off `@XmlRootElement`, which moved
    # packages, and a codebase on the old spelling got a SOAP endpoint with no operation on it
    # (W11, `scripts/probes/w11_javax_jakarta.md` finding 3).
    annotations: tuple[str, ...]
    name_from: str
    # The scope of the name and how the two compose. Both or neither.
    qualifier_from: str | None
    format: str | None


@dataclass(frozen=True)
class MethodRow:
    """One row of `methods`: one call of the library, and what its arguments hold. A position
    is an argument reference, as the catalog writes it."""

    name: str
    # None: every overload is the row's.
    arity: int | None
    # The overload discriminator (`word_checks.DESCRIPTOR`). None: told apart by arity alone.
    descriptor: str | None
    # The row's own, else the catalog's: Pub/Sub's `subscribe` is inbound even inside an
    # otherwise outbound file (D02 §2).
    direction: str
    # A row declaring neither `http_method` nor `method_arg` is verbless by declaration (D02
    # §2): a topic has no verb. Either key with no value is a verb that was not read.
    verbless: bool
    # The verb of every call of this method.
    http_method: str | None
    # The position of a verb the call hands over.
    method_arg: Any
    # `upper`: how the library writes a verb handed over as text (`word_checks.METHOD_CASE`).
    method_case: str | None
    # The destination: a URL, split into peer and path (CP-2), or a channel, an opaque name
    # kept whole. One at most.
    url_arg: Written | None
    # A position, or a LIST of them, of which the first that the call writes is read.
    channel_arg: Written | None
    # The calls that can have made the channel. None: the row follows no call. Empty: it says
    # that it follows one and names none.
    channel_via: tuple[ChannelVia, ...] | None
    # The second half of a composite destination, joined by `address_separator`.
    address_arg_2: Written | None
    # The positions of the address's other parts (`word_checks.ADDRESS_PARTS`). None: the
    # address is whole.
    address_parts: tuple[int, ...] | None
    # An argument whose linked constructor holds both the channel and the payload.
    record_arg: Written | None
    # A position, or a LIST of them in the library's own precedence.
    body_arg: Any
    response_arg: Any
    # The argument that IS the builder lambda, and the calls read inside it. Empty steps: the
    # row reads no lambda.
    lambda_arg: Any
    lambda_steps: tuple[LambdaStep, ...]
    path_from_argument_type: TypeIdentity | None
    # What the call sets on its request's URL before its address is read (spec 2026-10-26 §3g
    # item 2), meaningful only beside `client_base`.
    request_url: RequestUrl | None

    @property
    def address(self) -> Written | None:
        """The position of the destination, whichever of the two keys names it."""
        return self.url_arg or self.channel_arg

    @property
    def address_arg(self) -> Any:
        """The argument reference at `address`. None: the row names no argument."""
        return None if self.address is None else self.address.reference


@dataclass(frozen=True)
class DefaultAddress:
    """`default_address` (2I design §4, form 2): the method that configures a client with the
    address its address-less calls use, and the argument that is it."""

    method: str
    arg: int


@dataclass(frozen=True)
class SingleCallWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write."""

    # A catalog may name ONE library under several names (§3.1): `JmsTemplate` and the
    # `JmsOperations` interface a codebase more often declares its field as, or a type under
    # its old package.
    owners: tuple[str, ...]
    # Not a dict-by-name (Task 6): `arity` lets two rows share a `name` —
    # `send(topic, payload)` and `send(topic, key, payload)` — and the file's order decides
    # which row matches first.
    methods: tuple[MethodRow, ...]
    # Where a client holds the base its relative addresses join (spec 2026-10-26 §3g item 2).
    client_base: ClientBase | None
    # What joins the two halves of a composite destination. None: no row has two.
    address_separator: str | None
    # Of the catalog rather than of a row, because it describes the owner, not one of its
    # methods.
    default_address: DefaultAddress | None
    type_carriers: tuple[str, ...]
    field_sources: FieldSources | None


def words_of(catalog: Catalog) -> SingleCallWords:
    matches = catalog.matches
    if catalog.dispatch is not None and "key" in catalog.dispatch:
        # No engine runs a catalog of in-process dispatch
        # (`declared_catalogs._reads_by_a_later_pass`), and its blocks are the loader's. Only
        # the refusal `passes/dispatch_hops.py` had for every catalog holds for it, so nothing
        # else of it is refused here.
        validate_key_rows(matches.get("methods") or [], catalog)
        return SingleCallWords((), (), None, None, None, (), None)
    owners = catalog_symbols(matches["owner"], f"{catalog.source}: matches.owner")
    rows = list(matches["methods"])
    validate_methods(rows, catalog)
    client_base = client_base_of(catalog)
    refuse_options_rung(client_base, catalog)
    validate_client_rows(rows, catalog)
    # Checked against the rows: a separator with no paired row, or a paired row with no
    # separator, is a file that cannot be honoured either way.
    address_separator = address_separator_of(matches.get(ADDRESS_SEPARATOR), rows, catalog)
    methods = tuple(_method_row(row, client_base, catalog) for row in rows)
    default_address = matches.get(DEFAULT_ADDRESS)
    validate_default_address(default_address, catalog)
    # `record_wrappers` is read from the table the loader hoisted
    # (`arguments.wrappers_of`), which refuses a malformed block itself: this check is a
    # second line of defence that only a hand-built catalog reaches.
    validate_record_wrappers(list(matches.get("record_wrappers", [])), catalog)
    words = SingleCallWords(
        owners=owners,
        methods=methods,
        client_base=client_base,
        address_separator=address_separator,
        default_address=None if default_address is None else DefaultAddress(**default_address),
        type_carriers=type_carriers_of(catalog),
        field_sources=field_sources_of(catalog),
    )
    validate_key_rows(rows, catalog)
    return words


def _method_row(row: dict[str, Any], client_base: ClientBase | None, catalog: Catalog) -> MethodRow:
    http_method = row.get("http_method")
    parts = row.get(ADDRESS_PARTS)
    return MethodRow(
        name=str(row["name"]),
        arity=row.get("arity"),
        descriptor=row.get(DESCRIPTOR),
        direction=row.get("direction", catalog.direction),
        verbless="http_method" not in row and "method_arg" not in row,
        http_method=None if http_method is None else str(http_method),
        method_arg=row.get("method_arg"),
        method_case=row.get(METHOD_CASE),
        url_arg=_written(row, "url_arg"),
        channel_arg=_written(row, "channel_arg"),
        channel_via=(
            tuple(ChannelVia(class_arg=entry.get(CLASS_ARG)) for entry in channel_via_entries(row))
            if CHANNEL_VIA in row
            else None
        ),
        address_arg_2=_written(row, ADDRESS_ARG_2),
        address_parts=None if parts is None else tuple(parts),
        record_arg=_written(row, "record_arg"),
        body_arg=row.get("body_arg"),
        response_arg=row.get("response_arg"),
        lambda_arg=row.get(LAMBDA_ARG),
        lambda_steps=tuple(
            LambdaStep(
                owners=catalog_symbols(
                    step["owner"], f"{catalog.source}: {row['name']}.{LAMBDA_STEPS}[].owner"
                ),
                method=str(step["method"]),
                channel_arg=_written(step, "channel_arg"),
                body_arg=_written(step, "body_arg"),
            )
            for step in row.get(LAMBDA_STEPS, ())
        ),
        path_from_argument_type=_type_identity(row[IDENTITY], catalog) if IDENTITY in row else None,
        request_url=request_url_of(
            row, client_base, f"loading catalog {catalog.source}: `{row['name']}`"
        ),
    )


def _written(block: dict[str, Any], key: str) -> Written | None:
    return Written(block[key]) if key in block else None


def _type_identity(rule: dict[str, Any], catalog: Catalog) -> TypeIdentity:
    return TypeIdentity(
        arg=rule["arg"],
        annotations=catalog_symbols(rule["annotation"], f"{catalog.source}: {IDENTITY}.annotation"),
        name_from=rule["name_from"],
        qualifier_from=rule.get("qualifier_from"),
        format=rule.get("format"),
    )


def matching_method(
    rows: Sequence[MethodRow], name: str, descriptor: Any, arguments: list[dict[str, Any]]
) -> MethodRow | None:
    """The one `methods` row matching a call site's own name, argument count
    (D02 §2's `arity`) and, where any candidate row declares one, the target's
    own JVM `descriptor` — first match wins. A row without `arity` matches
    every overload, which is what kept the 2C catalogs parsing unchanged when
    the key arrived. *No shipped catalog relies on that any more: every
    `matches.methods` row declares both `arity` and `descriptor` — 96 declared
    descriptors across the 14 catalogs that declare any, recounted by F2 §4.1's own
    collision sweep (this said "75 rows across the 55 shipped catalogs", which was
    stale in the count and wrong in the denominator: descriptors have never appeared
    in more than a quarter of the catalogs), and
    `tests/architecture/test_catalog_descriptor_coverage.py` is the ratchet that
    keeps it so. This sentence claimed the opposite until the 2O documentation
    sweep (`A-Mi13`). The ratchet reaches this grammar only; the other
    call-matching grammars are `A-Mi19`.* The permissive branch stays because a
    hand-built catalog in a test may still omit the key; a catalog that needs to
    tell `send(topic, payload)` from `send(topic, key, payload)` apart writes
    one row per arity instead, and
    this is the scan that replaces the old dict-by-name (`:40` before Task 6),
    which could only ever keep one row per name.

    **Arity alone cannot separate same-arity overloads, and where it cannot,
    an unmatched call derives NOTHING** (2O Task 7 review, Critical 1).
    `RabbitTemplate.convertAndSend` overloads at arity 2 as both
    `(String routingKey, Object message)` and `(Object message,
    MessagePostProcessor after)`; first-match-wins on name+arity handed the
    second call's PAYLOAD to a row declaring `channel_arg: 0`, publishing a
    message body as a destination at `resolved`/`compiler`. So once ANY
    candidate row for this name and arity declares `descriptor`, that arity is
    CLAIMED: a call whose own descriptor matches none of them falls through to
    no row at all rather than to a descriptor-less sibling, because falling
    through is exactly the fabrication the key exists to stop. The cost is a
    stated under-report — the unclaimed overloads derive nothing where they
    used to derive an `unresolved` row — which is §8's honest direction and a
    `docs/COVERAGE.md` boundary, not a silent miss.

    `descriptor`'s PARAMETER PORTION is compared against the call's own
    `target.descriptor` (`storage/duckdb/schema.sql:243`), which is the ERASED
    JVM descriptor: it discriminates the declared parameter types of an
    overload, never the payload's own type (`context.IdentityFacts` reads the
    caller's signature for that, and says why). *This said "compared verbatim"
    until F2 §4.1 — the return type is in the descriptor and is NOT part of
    method identity (JLS 8.4.2), and comparing it tied every row to a library
    version by accident.*"""
    candidates = [row for row in rows if row.name == name and row.arity in (None, len(arguments))]
    # PARAMETER TYPES only, not the whole descriptor (F2 §4.1, JLS 8.4.2). A method is
    # identified by its name and parameter types; the return type is in the JVM
    # descriptor and is not part of the signature. Comparing whole descriptors made
    # every row version-dependent by accident — a library changing a return type changes
    # nothing in its callers' source and the descriptor entirely, which is why every
    # Spring Kafka 2.x producer derived NOTHING: ten rows here declare
    # `CompletableFuture`, the 3.x return, and 2.x returns `ListenableFuture`.
    #
    # Measured before the change, over all 96 declared descriptors in the 14 catalogs
    # that declare any: dropping the return type creates **zero** collisions — no two
    # rows share a catalog, owner, name and parameter list while differing only in what
    # they return. A covariant-return bridge does put two such methods in one class
    # file, but call sites are disambiguated by OWNER, which is already part of this
    # match, and both are semantically one method because the bridge delegates.
    wanted = parameter_types(str(descriptor)) if descriptor is not None else None
    for row in candidates:
        if row.descriptor is not None and parameter_types(row.descriptor) == wanted:
            return row
    if any(row.descriptor is not None for row in candidates):
        return None
    return candidates[0] if candidates else None
