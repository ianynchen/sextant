"""Reads the catalog's rows, refused when malformed."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.arguments import valid_via_arity
from sextant.application.resolve.shapes.client_base import CLIENT_IS_RECEIVER, request_url_of
from sextant.application.resolve.shapes.rooting import _catalog_symbol, names_a_type
from sextant.domain.closed_sets import Direction
from sextant.domain.symbols import parameter_types

_DIRECTIONS = sorted(member.value for member in Direction)

# 2I design §4, form 1's catalog key — spelled once because the run loop tests
# for it, normalizes it and reads it.
_IDENTITY = "path_from_argument_type"

# The keys form 1 may carry, split by whether the rule means anything without
# them. `arg` is the position handed over, `annotation` the type-level
# annotation carrying the identity, `name_from` the attribute holding the
# name; `qualifier_from` and `format` are the optional PAIR that scopes it.
_IDENTITY_REQUIRED = frozenset({"arg", "annotation", "name_from"})
_IDENTITY_OPTIONAL = frozenset({"qualifier_from", "format"})

# How a scope composes with the name it qualifies (2I design §2, word 1's own
# closed vocabulary, restated for the rule that reads a scope off a TYPE's
# annotation rather than off a declaration's). One word today, and the same
# word: `{scope}name`, one bracketed token with no separator equivalent.
_IDENTITY_FORMATS = frozenset({"qname"})

# 2I design §4, form 2's catalog key and its two required parts.
_DEFAULT_ADDRESS = "default_address"
_DEFAULT_ADDRESS_KEYS = frozenset({"method", "arg"})

# 2O Task 7's PAIRED destination (D02 §2's single_call style). Some protocols
# name a destination with TWO values at the call, neither of which is the
# identity on its own — AMQP's wire identity is the exchange AND the routing
# key, and a row publishing either alone names a different destination from
# the one the call reaches. `address_arg_2` is the second capture's position,
# declared on the row beside `channel_arg`; `address_separator` is the single
# character the framework's own rendering of the pair puts between them, and
# it is CATALOG data rather than row data because how a protocol spells its
# composite identity is a property of the protocol, not of one overload.
_ADDRESS_ARG_2 = "address_arg_2"
# `OI-74` (W57). A row whose whole send is handed over as ONE builder lambda:
# the argument at `lambda_arg` is that lambda, and `lambda_steps` names the
# methods called INSIDE it and which of their arguments carry what.
_LAMBDA_ARG = "lambda_arg"
_LAMBDA_STEPS = "lambda_steps"
# Spec 2026-10-26 §3g item 4. The positions of a call's OTHER address parts — a scheme, a
# host, a port — beside the one `url_arg`/`channel_arg` reads: Ktor's `webSocket(method, host,
# port, path)` and `sse(scheme, host, port, path)` (CP-54 row 28, 32). Where any of them is
# given, the address is assembled from parts, which no shipped rule does, so the part read is
# kept and never taken for the whole address. A `null` at a part is the part not given.
_ADDRESS_PARTS = "address_parts"


# How the library writes a verb its call is handed as text (`request("get", url)`, plan 3
# ruling R10): `upper`, the one case rule measured (requests and httpx upper-case it, probe
# `requests_httpx_rules.md` "Verb case"). A row reading a text verb with no rule reads it as
# written.
_METHOD_CASE = "method_case"
_METHOD_CASES = ("upper",)


_ADDRESS_SEPARATOR = "address_separator"

# 2O Task 7 review, Critical 1: the OVERLOAD DISCRIMINATOR. `name` + `arity`
# cannot tell `convertAndSend(String routingKey, Object message)` from
# `convertAndSend(Object message, MessagePostProcessor after)` — both are
# `convertAndSend` at arity 2 on the same owner — so a row declaring an
# address position read the SECOND call's payload as its destination. The
# call site already carries the one value that separates them, the target's
# own erased JVM descriptor (`storage/duckdb/schema.sql:243`, projected onto
# every `call_sites` row), and a row declaring `descriptor` is matched on it
# exactly.
_DESCRIPTOR = "descriptor"


def _refuse_options_rung(declared: Mapping[str, Any] | None, catalog: Catalog) -> None:
    """Refuses an options-object `client_base` (`setters`, `fill_authority`), whatever its
    `client_arg`: this style reads a block ladder's base and joins it with
    `against_client_base`, and its call has no chain whose root a client could be the receiver
    of. A block ladder naming `client_arg: receiver` is already refused by `client_base_of`,
    which reads a block ladder's client at an argument index only."""
    if declared is None:
        return
    if "setters" in declared:
        raise CatalogError(
            f"loading catalog {catalog.source}: `client_base` is an options-object rung or "
            f"names `client_arg: {CLIENT_IS_RECEIVER}`, which only the `fluent` style reads "
            f"(D02 §2); a `single_call` client base is a block ladder at an argument index"
        )


def _validate_client_rows(rows: list[dict[str, Any]], declared: Any, catalog: Catalog) -> None:
    """Refuses a broken `request_url` or `address_parts` before any call site is matched, the
    `_validate_methods` discipline: `request_url` through the client base's own reader, which
    also refuses it on a catalog with no base to join; `address_parts` as a non-empty list of
    argument positions."""
    for row in rows:
        where = f"loading catalog {catalog.source}: `{row['name']}`"
        request_url_of(row, declared, where)
        case = row.get(_METHOD_CASE)
        if case is not None and (case not in _METHOD_CASES or "method_arg" not in row):
            raise CatalogError(
                f"{where} declares `{_METHOD_CASE}: {case!r}`, which is one of "
                f"{list(_METHOD_CASES)} beside a `method_arg` (D02 §2's single_call style)"
            )
        parts = row.get(_ADDRESS_PARTS)
        if parts is not None and not (
            isinstance(parts, list)
            and parts
            and all(isinstance(p, int) and not isinstance(p, bool) and p >= 0 for p in parts)
        ):
            raise CatalogError(
                f"{where} declares `{_ADDRESS_PARTS}: {parts!r}`, which is a non-empty list of "
                f"argument positions (D02 §2's single_call style)"
            )


def _matching_method(
    rows: list[dict[str, Any]], name: str, descriptor: Any, arguments: list[dict[str, Any]]
) -> dict[str, Any] | None:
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
    overload, never the payload's own type (`_IdentityFacts` below reads the
    caller's signature for that, and says why). *This said "compared verbatim"
    until F2 §4.1 — the return type is in the descriptor and is NOT part of
    method identity (JLS 8.4.2), and comparing it tied every row to a library
    version by accident.*"""
    candidates = [
        row for row in rows if row["name"] == name and row.get("arity") in (None, len(arguments))
    ]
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
        if _DESCRIPTOR in row and parameter_types(str(row[_DESCRIPTOR])) == wanted:
            return row
    if any(_DESCRIPTOR in row for row in candidates):
        return None
    return candidates[0] if candidates else None


def _validate_methods(rows: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `methods` row before any call site is matched — the
    `chains._validate_steps` precedent: an unchecked value does not stay in
    the file (`ports/catalogs.py`'s own discipline), so this runs once, at
    `run` start, over every declared row, rather than lazily on whichever
    row a call site happens to reach first.

    `url_arg` and `channel_arg` name the same capture (D02 §2); a row
    declaring both is a broken catalog, not two pieces of evidence. A row's
    own `direction`, where declared, still has to be one of D00's closed
    Direction values — the catalog-level `direction` is checked at load time
    (`yaml_source.py`'s `_closed`), but a row's override lives inside
    `matches`, opaque to that loader-level check, so it is checked here
    instead. `record_arg` (Task 7) IS the channel+payload source — a row
    declaring it alongside `url_arg`/`channel_arg`/`body_arg`/`response_arg`
    is contradictory evidence, not a richer row. `channel_via` (Task 7's
    linked-call follow) says HOW to read an instance already named by
    `channel_arg` — it is not itself a position, so a row declaring it
    without one is missing the position it describes; each declared form
    must be `{owner, method, arg: int|"all_strings"}`, the same shape
    discipline `record_wrappers` entries keep.

    `channel_via` alongside `url_arg` is refused too (final review, minor
    10): `linked_channels` reads a linked call's own argument through
    `channel_of` — verbatim, `peer` unconditionally NULL — which is
    `channel_arg`'s reader, while `url_arg` asks for CP-2's peer/path split.
    A row declaring both asks for one destination to be read two
    incompatible ways depending on which rung of the ladder answered, and
    the ladder's own fallback would silently drop the split the row asked
    for. No shipped catalog declares the pair; this refuses the file rather
    than letting the contradiction pick a reader at derive time."""
    for row in rows:
        if (
            isinstance(row.get("channel_arg"), list)
            and {"channel_via", _ADDRESS_ARG_2, _ADDRESS_PARTS} & row.keys()
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares a LIST "
                f"`channel_arg` beside `channel_via`, `{_ADDRESS_ARG_2}` or `{_ADDRESS_PARTS}` "
                f"— the list reads one destination from the first slot the call writes, and "
                f"the other three read it from a linked call, pair a second one, or read the "
                f"text at one position (D02 §2, ruled 2026-12-02)"
            )
        if "url_arg" in row and "channel_arg" in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares both "
                f"`url_arg` and `channel_arg` — they name the same capture (D02 §2's "
                f"single_call style)"
            )
        # `lambda_arg`/`lambda_steps` (`OI-74`, W57) are one declaration in two
        # halves: WHICH argument is the builder lambda, and WHAT to read inside
        # it. Either alone is a row that says it reads a destination somewhere and
        # never names the place, which derives an unresolved row while LOOKING
        # like it declares an address — the shape `address_declared` would then
        # count as declared and the reader would never fill.
        if (_LAMBDA_ARG in row) != (_LAMBDA_STEPS in row):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_LAMBDA_ARG}` without `{_LAMBDA_STEPS}` or the reverse — one names the "
                f"argument that IS the builder lambda and the other what to read inside it, "
                f"and a row carrying only one of them names no readable position at all "
                f"(D02 §2, `OI-74`)"
            )
        # The lambda IS the whole call, so nothing is left at the call site for an
        # outer position to name — and the engine relies on that: it swaps the whole
        # resolution FRAME to the lambda's, which would silently misresolve any
        # argument still belonging to the enclosing method (W57 review, Critical 1).
        outer = {
            "url_arg",
            "channel_arg",
            "body_arg",
            "record_arg",
            "response_arg",
            "channel_via",
            _ADDRESS_ARG_2,
        } & row.keys()
        if _LAMBDA_ARG in row and outer:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_LAMBDA_ARG}` beside {sorted(outer)} — a builder lambda IS the whole "
                f"call, so every position is read inside it, and the values inside belong "
                f"to a different frame from the ones outside (D02 §2, `OI-74`)"
            )
        if _LAMBDA_STEPS in row and not row[_LAMBDA_STEPS]:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares an EMPTY "
                f"`{_LAMBDA_STEPS}` — the row then says it reads a position inside the "
                f"lambda and names none, which is the shape the paired-key refusal above "
                f"exists to prevent (D02 §2, `OI-74`)"
            )
        for step in row.get(_LAMBDA_STEPS, ()):
            if "owner" not in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: a `{_LAMBDA_STEPS}` entry on "
                    f"`{row['name']}` names no `owner` — a step matched on NAME alone "
                    f"reads any call in the body that happens to share it, on any type, "
                    f"which publishes an unrelated literal as this row's destination "
                    f"(D02 §2, `OI-74`; W57 review)"
                )
            if "method" not in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: a `{_LAMBDA_STEPS}` entry on "
                    f"`{row['name']}` names no `method` — a step is matched by the name of "
                    f"the builder method called inside the lambda, and one without a name "
                    f"matches every call in the body (D02 §2, `OI-74`)"
                )
            if not {"channel_arg", "body_arg"} & step.keys():
                raise CatalogError(
                    f"loading catalog {catalog.source}: the `{_LAMBDA_STEPS}` entry "
                    f"`{step['method']}` on `{row['name']}` declares neither `channel_arg` "
                    f"nor `body_arg` — a step that reads nothing is a name with no consumer "
                    f"(D02 §2, `OI-74`)"
                )
            if "url_arg" in step:
                raise CatalogError(
                    f"loading catalog {catalog.source}: the `{_LAMBDA_STEPS}` entry "
                    f"`{step['method']}` on `{row['name']}` declares `url_arg` — a "
                    f"destination read inside a builder lambda is an opaque CHANNEL, kept "
                    f"whole, and CP-2's peer/path split has nothing to say about it. Use "
                    f"`channel_arg` (D02 §2, `OI-74`)"
                )
        if "channel_via" in row and "channel_arg" not in row and "url_arg" not in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares `channel_via` "
                f"without `channel_arg`/`url_arg` — `channel_via` says how to read an "
                f"instance already named by one of those, never a destination position on "
                f"its own (D02 §2's single_call style)"
            )
        if "channel_via" in row and "url_arg" in row:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares `channel_via` "
                f"together with `url_arg` — `channel_via` pairs with `channel_arg`'s "
                f"verbatim destination reader, and `url_arg`'s CP-2 peer/path splitter "
                f"cannot be mixed with it on one row (D02 §2's single_call style)"
            )
        for entry in _channel_via_entries(row):
            valid = (
                isinstance(entry, dict)
                and isinstance(entry.get("owner"), str)
                and isinstance(entry.get("method"), str)
                and (entry.get("arg") == "all_strings" or isinstance(entry.get("arg"), int))
                and valid_via_arity(entry)
            )
            if not valid:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares a "
                    f"`channel_via` entry that must be `{{owner, method, "
                    f'arg: int|"all_strings", arity?: int, class_arg?: int}}`, got {entry!r}'
                )
        if _ADDRESS_ARG_2 in row:
            # The second half of a PAIR, so it means nothing without the
            # first. Read as "no pair", a stray `address_arg_2` would publish
            # the exchange alone as the whole identity — a destination the
            # broker does not route to, at `resolved` where nothing downstream
            # can tell it from an observation.
            if "channel_arg" not in row:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`{_ADDRESS_ARG_2}` without `channel_arg` — it names the SECOND half of a "
                    f"composite destination, never a position on its own (D02 §2's single_call "
                    f"style)"
                )
            # `url_arg` asks for CP-2's peer/path split and `channel_via` for a
            # linked-call read; neither has an answer for half of a pair, so a
            # row declaring either with this one states two incompatible
            # readers for one destination. Refused rather than resolved by a
            # precedence nobody wrote down — the `channel_via`/`url_arg`
            # precedent above, for the same reason.
            paired_conflicts = [key for key in ("url_arg", "channel_via") if key in row]
            if paired_conflicts:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`{_ADDRESS_ARG_2}` together with {', '.join(paired_conflicts)} — a paired "
                    f"destination is read verbatim on both halves, and neither of those readers "
                    f"can answer for half of one (D02 §2's single_call style)"
                )
        if _DESCRIPTOR in row and not (
            isinstance(row[_DESCRIPTOR], str)
            and row[_DESCRIPTOR].startswith("(")
            # `)` as well as `(` since F2 §4.1: the match now PARSES the parameter
            # portion out, so a value with no `)` raises where it used to merely fail
            # to match — and it would raise from `domain/symbols.py`, naming neither
            # the catalog nor the row. A load-time refusal names both.
            and ")" in row[_DESCRIPTOR]
        ):
            # Checked rather than trusted, because the failure is INVISIBLE:
            # a `descriptor` that no call site can ever equal claims its arity
            # all the same (`_matching_method` above), so the whole overload
            # set silently derives nothing. A target descriptor always opens
            # its parameter list with `(`, which is the cheapest check that
            # separates a real one from a source-level signature someone wrote
            # from memory.
            #
            # The MESSAGE names no language, deliberately (ARCHITECTURE §10,
            # and `test_jvm_names_stay_in_the_jvm_extractor` enforces it on
            # string literals): `descriptor` is whatever the extractor for the
            # module's own language records at `target.descriptor`, and this
            # engine may not assume which one that is.
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`{_DESCRIPTOR}: {row[_DESCRIPTOR]!r}`, which is not a method "
                f"descriptor — its parameter portion is compared against a call site's own "
                f"`target.descriptor`, so it must be spelled the way the extractor "
                f"records one, opening with `(` (D02 §2's single_call style)"
            )
        if "record_arg" in row:
            conflicts = [
                key
                for key in ("url_arg", "channel_arg", _ADDRESS_ARG_2, "body_arg", "response_arg")
                if key in row
            ]
            if conflicts:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{row['name']}` declares "
                    f"`record_arg` together with {', '.join(conflicts)} — the record IS "
                    f"the channel+payload source (D02 §2's `record_arg`)"
                )
        _validate_identity(row, catalog)
        direction = row.get("direction")
        if direction is not None and direction not in _DIRECTIONS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{row['name']}` declares "
                f"`direction: {direction}`, which is not one of {', '.join(_DIRECTIONS)} "
                f"— D00's closed sets are closed (NFR-5)"
            )


def _default_address(matches: dict[str, Any], catalog: Catalog) -> dict[str, Any] | None:
    """Form 2's declaration, refused at run start where its shape cannot be
    honoured — the `_validate_methods` discipline. A block naming no method,
    or naming a position that is not one, would silently resolve every
    address-less call to nothing, which is indistinguishable from the catalog
    never declaring the word at all."""
    declared = matches.get(_DEFAULT_ADDRESS)
    if declared is None:
        return None
    valid = (
        isinstance(declared, dict)
        and set(declared) == _DEFAULT_ADDRESS_KEYS
        and isinstance(declared.get("method"), str)
        and isinstance(declared.get("arg"), int)
        and not isinstance(declared.get("arg"), bool)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_DEFAULT_ADDRESS}` must be "
            f"`{{method: str, arg: int}}`, got {declared!r} (2I design §4)"
        )
    return dict(declared)


def _address_separator(
    matches: dict[str, Any], methods: list[dict[str, Any]], catalog: Catalog
) -> str | None:
    """The character joining the two halves of a PAIRED destination, checked
    against the rows that need it — the `_validate_methods` discipline, and
    the same stakes `annotation_driven/catalog_words.py::validate_naming` names for
    `path_separator`.

    Declared with no row naming `address_arg_2` is a key this catalog never
    reads, refused rather than ignored: a file whose author believed they had
    asked for a composite identity would otherwise get the first half alone,
    with nothing saying so. Declared as anything but exactly one STRING
    character is refused for `path_separator`'s reason — a YAML int or bool
    coerces to text and would join two halves with a character nobody wrote,
    composing a destination the broker does not route to.
    """
    declared = matches.get(_ADDRESS_SEPARATOR)
    if not any(_ADDRESS_ARG_2 in row for row in methods):
        if declared is not None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS_SEPARATOR}: {declared!r}` is "
                f"declared with no `methods` row naming `{_ADDRESS_ARG_2}` — it describes how a "
                f"composite destination composes, and this catalog reads none (D02 §2's "
                f"single_call style)"
            )
        return None
    if not isinstance(declared, str) or len(declared) != 1:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS_SEPARATOR}: {declared!r}` is not a "
            f"single character — what joins the two halves of a composite destination is catalog "
            f"data, and a value that isn't exactly one character would compose a destination "
            f"nothing routes to (D02 §2's single_call style)"
        )
    return declared


def _validate_identity(row: dict[str, Any], catalog: Catalog) -> None:
    """Refuses a form 1 rule whose shape the resolution cannot honour — the
    `_validate_methods` discipline, and the same stakes `annotation_driven/
    catalog_words.py::validate_naming` names: every check here catches a file that would derive
    a quietly WRONG identity rather than fail, and a wrong one is published at
    `resolved`/`compiler` where nothing downstream can tell it from an
    observation.

    A missing or misspelled key would leave the rule reading NULL and naming
    nothing, which is indistinguishable from a catalog that never asked. An
    unrecognised `format` would fall through to the bare name, silently
    dropping the scope the file asked for. And a `format` without a
    `qualifier_from` — or the reverse — states half a composition: the two
    are declared together or not at all, exactly as `qualifier_format` and
    `qualifier_from` are on the annotation-driven side."""
    rule = row.get(_IDENTITY)
    if rule is None:
        return
    if "record_arg" in row:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` "
            f"together with `record_arg` — the record IS the payload source, so the two "
            f"name one capture twice (D02 §2's single_call style)"
        )
    if "body_arg" in row:
        # The same collision as `record_arg`, and it became reachable with `OI-77`
        # (W44's review). The identity rule resolves the payload from the argument's
        # DECLARED TYPE, and the run loop falls back to it whenever `body_arg` read
        # nothing — so a row declaring both would hand that fallback descriptor to
        # `_capture_resolved` and answer `resolved` over a body capture that genuinely
        # failed. No shipped catalog declares the pair; refusing it at load is what
        # keeps that true, rather than a comment asking the next author to know.
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` "
            f"together with `body_arg` — the identity rule already resolves the payload "
            f"from the argument's declared type, so the two name one capture twice and "
            f"the row would report a failed body capture as resolved (D02 §2)"
        )
    keys = set(rule) if isinstance(rule, dict) else set()
    valid = (
        isinstance(rule, dict)
        and _IDENTITY_REQUIRED <= keys <= (_IDENTITY_REQUIRED | _IDENTITY_OPTIONAL)
        and isinstance(rule.get("arg"), int)
        and not isinstance(rule.get("arg"), bool)
        and names_a_type(rule.get("annotation"))
        and isinstance(rule.get("name_from"), str)
        and isinstance(rule.get("qualifier_from", ""), str)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares `{_IDENTITY}` that "
            f"must name `arg` (int), `annotation` (a type or a list of them) and "
            f"`name_from`, optionally "
            f"`qualifier_from` and `format`, got {rule!r} (2I design §4)"
        )
    fmt = rule.get("format")
    if ("qualifier_from" in rule) != ("format" in rule):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares one of "
            f"`qualifier_from`/`format` on `{_IDENTITY}` without the other — a scope and "
            f"how it composes are one declaration (2I design §4)"
        )
    if fmt is not None and fmt not in _IDENTITY_FORMATS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{row['name']}` declares "
            f"`{_IDENTITY}.format: {fmt}`, which is not one of "
            f"{', '.join(sorted(_IDENTITY_FORMATS))} (2I design §4)"
        )


def _channel_via_entries(method: dict[str, Any]) -> list[Any]:
    """`channel_via`'s `{owner, method, arg}` | `[{...}, ...]` grammar,
    normalized to a list without touching the entries themselves — shared by
    `_validate_methods` (which must not crash reading `owner`/`method` off a
    malformed entry) and `_channel_via_forms` below (which converts each
    `owner` once a row is already known-valid)."""
    via = method.get("channel_via")
    if via is None:
        return []
    return via if isinstance(via, list) else [via]


def _channel_via_forms(method: dict[str, Any]) -> list[dict[str, Any]]:
    """Task 7's `channel_via` entries, each declared `owner` converted to
    the SCIP symbol form once. Only ever called on a row `_validate_methods`
    already passed, from the `methods` normalization at `run` start."""
    return [
        {
            "owner": _catalog_symbol(entry["owner"]),
            "method": entry["method"],
            "arg": entry["arg"],
            **({"arity": entry["arity"]} if "arity" in entry else {}),
        }
        for entry in _channel_via_entries(method)
    ]


def _validate_record_wrappers(rows: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `record_wrappers` block before any call site is
    matched — the same `_validate_methods` discipline, applied to the
    catalog-level block a `record_arg` row's lookup depends on. Each entry
    must be `{type, channel_ctor_arg, payload_ctor_arg, descriptor?}`: `type` a
    string, `channel_ctor_arg` an int, `payload_ctor_arg` either an int or the
    literal string `"last"` (the constructor's own final argument), and
    `descriptor` — optional — the JVM descriptor of the one overload this entry
    is about — anything else is a broken catalog, never a silent no-op once a
    call site reaches it.

    `descriptor` exists because `"last"` is a claim about a type's WHOLE
    constructor set and one measured set disagrees with it (CP-34): two of
    `ProducerRecord`'s six put `Iterable<Header>` last, so `"last"` read the
    headers as the payload there. Arity cannot separate those two from the
    correct ones — two five-argument overloads answer differently — so the
    discriminator is the descriptor."""
    for wrapper in rows:
        payload_ctor_arg = wrapper.get("payload_ctor_arg")
        descriptor = wrapper.get("descriptor")
        valid = (
            isinstance(wrapper.get("type"), str)
            and isinstance(wrapper.get("channel_ctor_arg"), int)
            and (isinstance(payload_ctor_arg, int) or payload_ctor_arg == "last")
            and (descriptor is None or (isinstance(descriptor, str) and ")" in descriptor))
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: a `record_wrappers` entry must be "
                f'`{{type, channel_ctor_arg: int, payload_ctor_arg: int|"last", '
                f"descriptor?: str}}`, got {wrapper!r}"
            )
