"""Binds bean methods by name suffix."""

import json
from typing import Any, cast

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dependencies import unmet_dependency
from sextant.application.resolve.engines.config_join.rows import addressed, binding_row, protocol_of
from sextant.application.resolve.engines.config_join.words import (
    ADDRESS,
    ALL,
    BINDER_PROTOCOL,
    BINDING,
    SOLE,
    UNSELECTED,
    UNSELECTED_VALUES,
    parallel,
)
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor_under
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rules import rules_of
from sextant.domain.symbols import bare_descriptor, method_name

# The vocabulary's own default separators (D02 §2d): `selected_by` names a
# LIST of bindings, and one entry may itself COMPOSE several functions into
# a single binding. Both are declarable per catalog (`selection_separator`,
# `composition_separator`) — these are only what a catalog that states
# neither gets, so the two behaviours D02 §2d describes in prose have a
# spelling even before a second framework family declares its own.
_SELECTION_SEPARATOR = ";"
_COMPOSITION_SEPARATOR = "|"
_UNSELECTED_BINDING = "unselected_binding"
_UNCHOSEN = (
    "{count} candidates were found and the selection key names none of them, so which one "
    "this module binds was not read — the count taken here is over declared methods, not "
    "over registered beans, so it is not the count the framework takes either"
)
_UNMAPPED_BINDER = (
    "the configured binder `{binder}` is absent from this catalog's `binder_protocols`, "
    "so the protocol this binding speaks was not read"
)


# --- job 1: addresses that live in configuration (D02 §2d) ----------------


def derive_bindings(workspace: Workspace, catalog: Catalog) -> None:
    """One row per selected binding, inserted through the same
    `call_endpoints` derive every call-site style uses (D02 §5).

    Rows are verbless (`method` always NULL — a binding declares no
    HTTP-style verb), `evidence: compiler` (the bean's own declared type is
    what named the interface, and the configuration is a file the build
    itself carries), and carry this catalog's `catalog_id` like every other
    derived row.

    **`handler` versus `caller` follows D01 §3's direction rule, not the
    style**: an inbound binding's bean method is the row's `handler`
    (`caller` NULL); an outbound one's is its `caller` (`handler` NULL). The
    schema is explicit that "an outbound row carries `caller` with `handler`
    NULL", and a `Supplier`-shaped bean is exactly that — a producer.

    **`handler_signature` is deliberately NULL on every row this job
    derives**, the same as every `single_call`/`fluent` call-site row and
    every `reply` row: `derive_endpoint_contracts.sql`'s owner-keyed update
    fills a row's shapes from its own declared signature and is guarded on
    exactly that column, so a binding row carrying one would have the
    payload computed HERE (the functional interface's own type argument,
    which is the only place the wire payload appears) overwritten by a
    descriptor rooted at the functional interface itself — a `Consumer`
    reported as the thing on the wire. The row computes its own
    `request_shape` instead, and `shapes/contracts.py` harvests that column's
    roots back out for expansion, exactly as it does for the other
    pass-computed rows.
    """
    address = catalog.matches[ADDRESS]
    binding = address["binding"]
    key_template = str(address["key"])
    suffix_rules = list(binding["suffix"])
    config = config_values(workspace)
    candidates = _candidates(workspace, suffix_rules)
    entries = _selected_entries(config, binding, candidates)

    rules = rules_of(catalog)
    enums = enum_symbols(workspace)
    # `payload_descriptor_under` requires an accumulator and this one is
    # DISCARDED, the `annotation_driven.engine._derive_replies` precedent: what
    # carries these payloads into shape expansion is the `request_shape`
    # column itself, which `shapes/contracts.py` reads back through
    # `shape_roots_of` for every row whose `handler_signature` is NULL.
    referenced: list[str] = []

    rows: list[dict[str, Any]] = []
    # Only a row whose identity is known dedups (the `single_call`/`fluent`
    # precedent): the composition row and a missing-key row both carry
    # `path` NULL and nothing to compare, so each stays its own row — a
    # dict keyed on the wire identity alone would silently collapse them
    # into one and lose whichever came second.
    seen: set[tuple[str, str, str]] = set()
    composition = str(binding.get("composition_separator", _COMPOSITION_SEPARATOR))
    for entry in entries:
        candidate = None if composition in entry else candidates.get(entry)
        if candidate is None:
            # Two ways an entry names no single readable bean, and both land
            # on the SAME degraded row — `path` NULL, `handler` AND `caller`
            # NULL, `unresolved`, the catalog's own declared direction, since
            # no functional shape was read to say otherwise:
            #
            # * a COMPOSED entry (D02 §2d): not decomposed, because guessing
            #   which half contributed the destination would be an invention;
            # * a GHOST entry (fix round 1, M-1): a name the selection states
            #   but no candidate answers to — a bean renamed, deleted, or of
            #   a shape this catalog's interfaces say nothing about.
            #
            # The ghost case used to derive nothing at all, which made the
            # most common real cause of it — configuration still selecting a
            # bean the code has since renamed — look exactly like a module
            # that never selected it. The configuration DID declare a
            # binding; that it names nobody is the finding, not a reason to
            # stay silent.
            #
            # The BINDER is resolved for this row too. It used to take
            # `catalog.protocol` unconditionally, bypassing `protocol_of`
            # entirely — so `definition: a|b` under an unmapped binder published
            # `protocol: kafka`, a wire nobody read, on the very path F2 §3.4
            # says removes the default "entirely". Its `path` is NULL so it never
            # linked by address, which is the only reason that was not the same
            # defect as the row above; the column was wrong all the same.
            degraded = protocol_of(config, address, entry, catalog)
            if degraded is None:
                continue
            rows.append(binding_row(catalog, degraded, catalog.direction, None, None, None))
            continue
        for suffix, direction, payload_arg in _rule_bindings(candidate.rule, catalog):
            name = entry + suffix
            protocol = protocol_of(config, address, name, catalog)
            if protocol is None:
                # The configured binder maps to no protocol, so the WIRE is
                # unread. No row: `gaps` files a `binder_protocol` question
                # instead, which says the binding exists and its protocol did
                # not resolve — where a row would have asserted a wire nobody
                # read (F2 §3.4).
                continue
            resolved = agreed_value_of(config, key_template.replace(BINDING, name))
            destination = None if resolved is None else addressed(resolved, protocol, direction)
            if destination is not None:
                identity = (protocol, direction, destination)
                if identity in seen:
                    continue
                seen.add(identity)
            rows.append(
                binding_row(
                    catalog,
                    protocol,
                    direction,
                    destination,
                    candidate.symbol,
                    _request_shape(candidate.returns, payload_arg, rules, enums, referenced),
                )
            )

    workspace.derive("call_endpoints", rows=rows)


class _Candidate:
    """One bean method that matched a declared suffix rule: its own
    module-prefixed symbol (what a `handler`/`caller` must be to join
    `symbols` at all), the `returns` reference its payload roots from, and
    the rule that matched."""

    __slots__ = ("returns", "rule", "symbol")

    def __init__(self, symbol: str, returns: dict[str, Any], rule: dict[str, Any]) -> None:
        self.symbol = symbol
        self.returns = returns
        self.rule = rule


def _candidates(workspace: Workspace, suffix_rules: list[dict[str, Any]]) -> dict[str, _Candidate]:
    """Every declared method whose RETURN type matches one of the declared
    suffix rules, keyed by its bean name (D02 §2d: "its bean name is the
    method's own name", the framework default stated as data rather than
    re-derived).

    **Two readings of "matches", tried in that order** (D02 §2d: "a method
    whose return type IS, or implements, one of the declared interfaces"):
    equality against the declared interface's own descriptor first, then the
    `implemented_interfaces` join for a SCANNED type that declares it. The
    equality half is the one a declared library interface reaches — an
    interface the module does not itself compile has no symbol fact and can
    therefore never appear in any class's interface table — and the join
    half is what a module's own named implementation of a framework
    interface needs.

    First match wins on both axes: suffix rules are tried in declared order
    (a type implementing two of them is the catalog's ordering to state, not
    this engine's to arbitrate), and two methods sharing one bean name keep
    the first in `method_declarations`' own symbol order (NFR-1) — a real
    module declares one bean per name, so this is a tiebreak rather than a
    choice.
    """
    implemented = _implemented_interfaces(workspace)
    # A LIST or a scalar (§3.1): the interface a bean is recognised by may be
    # reachable under more than one name. One entry per name, so the search below
    # is unchanged — it already scans a list of candidates.
    declared = [
        (str(name), symbol, rule)
        for rule in suffix_rules
        for name, symbol in zip(
            _declared_names(rule["when"]["implements"]),
            catalog_symbols(rule["when"]["implements"], "config_join: when.implements"),
            strict=True,
        )
    ]
    found: dict[str, _Candidate] = {}
    for row in workspace.query("method_declarations"):
        signature = cast(dict[str, Any] | None, row["signature"])
        if signature is None:
            continue
        returns = signature.get("returns")
        if not isinstance(returns, dict) or returns.get("symbol") is None:
            continue
        returned = bare_descriptor(str(returns["symbol"]))
        rule = next(
            (
                rule
                for _, symbol, rule in declared
                if symbol == returned or symbol in implemented.get(returned, [])
            ),
            None,
        )
        if rule is None:
            continue
        symbol = str(row["symbol"])
        found.setdefault(method_name(bare_descriptor(symbol)), _Candidate(symbol, returns, rule))
    return found


def _declared_names(declared: object) -> tuple[str, ...]:
    """The dotted names a `when.implements` writes, in the order it wrote them.

    Paired with `catalog_symbols`'s output one-for-one so a list produces one
    `declared` entry per name. The dotted half of each pair is NOT read — the
    search below unpacks `for _, symbol, rule in declared` — and it predates
    §3.1; it is carried here rather than dropped because dropping an unread
    element of a shipped tuple is a separate change from widening the key, and
    is recorded as such.

    Any other shape falls through to `catalog_symbols`, which is the one place
    that refuses it, naming the file and the key."""
    if isinstance(declared, str):
        return (declared,)
    if isinstance(declared, list):
        return tuple(str(name) for name in declared)
    return ()


def _implemented_interfaces(workspace: Workspace) -> dict[str, list[str]]:
    """Every class symbol's own directly declared interfaces, keyed and
    valued by bare descriptor — the same strip, for the same reason, as
    `interface_implementation._implemented_interfaces`: a returned type's
    `symbol` on a signature reference never carries module coordinates, and
    each declared interface entry in the fact is itself module-prefixed."""
    return {
        bare_descriptor(str(row["symbol"])): [
            bare_descriptor(str(entry)) for entry in json.loads(str(row["interfaces"]))
        ]
        for row in workspace.query("implementations")
    }


def _unselected(binding: dict[str, Any], candidates: dict[str, _Candidate]) -> list[str]:
    """Which candidates bind when the selection key names nobody.

    Defaults to `all`, which is what this engine did before the conjunct existed
    — the default is the old behaviour, so declaring the key is what changes a
    catalog rather than the reverse.

    `sole` mirrors a framework that binds a lone candidate implicitly and refuses
    to choose between several. That is not a policy this engine invents: Spring
    Cloud Function's own `normalizeFunctionDefinition` opens its guard with
    `eligibleFunction.size() == 1`, and `FunctionBindingRegistrar` then binds only
    a definition with text, so with two eligible functions nothing binds
    (`scripts/probes/w13_stream_binding.md`).

    **Two or more under `sole` bind nothing HERE and earn a question**, and the
    reason is a mismatch this engine cannot close on its own. The framework counts
    registered BEANS; `_candidates` counts every declared method whose return type
    is one of the declared interfaces — no `@Bean` conjunct exists yet
    (`docs/COVERAGE.md` records the over-count). Those are different sets, so a
    count taken here is not the count the framework takes.

    The first version of this rule suppressed silently, on the reasoning that "the
    framework binds nothing, so no row is the complete answer". That reasoning
    needed our count to EQUAL the framework's, and it does not: measured, one real
    `Consumer` bean beside one ordinary helper method returning `Function` derived
    nothing at all, where the framework binds the bean. It traded a known
    over-report for an unknown silent under-report, which is the worse of the two
    by §8 — an absent row that nothing explains cannot be told from a module that
    has no such boundary.

    So the caller files one `unselected_binding` question naming every candidate.
    Not a guess, not a fabricated row, and not silence.
    """
    declared = binding.get(UNSELECTED, ALL)
    if declared not in UNSELECTED_VALUES:
        raise CatalogError(
            f"`{UNSELECTED}: {declared!r}` is not one of {list(UNSELECTED_VALUES)} "
            f"(F2 §3.4). `all` binds every candidate when the selection key names nobody; "
            f"`sole` binds one candidate only where there is exactly one."
        )
    if declared == ALL or len(candidates) == 1:
        return list(candidates)
    return []


def _suppressed_by_cardinality(
    config: dict[str, dict[str, str | None]],
    binding: dict[str, Any],
    candidates: dict[str, _Candidate],
) -> list[str]:
    """The candidates `sole` declined to choose between, or nothing.

    Empty whenever the selection key ANSWERED — a module that named its function
    has no unanswered question — and whenever one candidate or `all` applies.
    """
    key = binding.get(UNSELECTED, ALL)
    if key != SOLE or len(candidates) < 2:
        return []
    selected = binding.get("selected_by")
    if selected is not None and config.get(str(selected)) is not None:
        return []
    return sorted(candidates)


def _selected_entries(
    config: dict[str, dict[str, str | None]],
    binding: dict[str, Any],
    candidates: dict[str, _Candidate],
) -> list[str]:
    """D02 §2d's `selected_by`: the configuration key that narrows the
    candidate set, read through `resolved_config`.

    **Absent — or declared but resolvable in no environment — the CARDINALITY
    rule decides** (F2 §3.4, `unselected` below), and the two values it can take
    are the only two a framework has been observed to use. Present, the value's
    separator-split entries are the answer, in the order the value lists them,
    and a candidate the value never names derives nothing at all: selection is
    the only thing that can exclude a bean whose facts are otherwise identical
    to a selected one's.

    This used to read "absent — every candidate binds, **the framework's own
    default**", and that sentence named a framework as its authority while
    saying the opposite of what the framework does. Measured
    (`scripts/probes/w13_stream_binding.md`): Spring Cloud Function's
    `normalizeFunctionDefinition` defaults the definition only when
    `eligibleFunction.size() == 1`, so two beans and no definition bind NOTHING
    — while this bound both, one fabricated endpoint each.

    **An EXPLICITLY EMPTY selection selects nothing** (fix round 1, I-2) —
    an empty value, or separators alone, is a statement, not an absence, and
    the two must not collapse into the same answer.

    Where environments DISAGREE about the selection, the entries are unioned
    in environment order rather than one environment being picked: a bean
    selected in production binds in production, and an endpoint row is
    environment-neutral by design (D01) — it says a boundary exists, never
    which profile it exists under.
    """
    key = binding.get("selected_by")
    per_environment = config.get(str(key)) if key is not None else None
    if per_environment is None:
        return _unselected(binding, candidates)
    separator = str(binding.get("selection_separator", _SELECTION_SEPARATOR))
    entries: list[str] = []
    # Whether ANY environment resolved this key to a value at all — the
    # distinction fix round 1 (I-2) turns on. "Nobody said anything" and
    # "somebody said: nothing" are opposite statements, and only the first is
    # the framework default. A key declared but resolvable in no environment
    # (every row `external`) is still nobody saying anything, so it takes
    # the default; a key that resolved to an empty value, or to separators
    # alone, is an explicit select-NOTHING and must derive nothing. Falling
    # through to `candidates` there would bind every bean in the module
    # against a configuration that said the opposite — the one place this
    # engine could fabricate a boundary rather than degrade.
    stated = False
    for environment in sorted(per_environment):
        value = per_environment[environment]
        if value is None:
            continue
        stated = True
        for entry in value.split(separator):
            stripped = entry.strip()
            if stripped and stripped not in entries:
                entries.append(stripped)
    return entries if stated else list(candidates)


def _rule_bindings(rule: dict[str, Any], catalog: Catalog) -> list[tuple[str, str, int]]:
    """One suffix rule's `(suffix, direction, payload_arg)` triples.

    `then` is a suffix or a LIST of them — D02 §2d's "both halves at once"
    case, where one declared bean is an input and an output in the same
    breath and derives TWO rows rather than a single row whose direction
    cannot say which. `direction` and `payload_arg` are read in parallel:
    a scalar applies to every suffix, a list gives each suffix its own. The
    parallel-list form is what makes the both-halves case expressible as
    data — each half of a two-argument functional type carries a different
    payload position and a different direction, and neither is derivable
    from the suffix string without the engine learning the framework's own
    naming convention.

    Defaults: the catalog's own declared `direction` where a rule states
    none, and payload position 0 — the single type argument a one-argument
    functional type carries.
    """
    then = rule["then"]
    suffixes = [str(entry) for entry in then] if isinstance(then, list) else [str(then)]
    directions = parallel(rule.get("direction", catalog.direction), len(suffixes))
    payload_args = parallel(rule.get("payload_arg", 0), len(suffixes))
    return [
        (suffixes[index], str(directions[index]), int(payload_args[index]))
        for index in range(len(suffixes))
    ]


def _request_shape(
    returns: dict[str, Any],
    payload_arg: int,
    rules: Any,
    enums: set[str],
    referenced: list[str],
) -> str | None:
    """The wire descriptor for the payload this binding carries — rooted
    from the functional type's own type ARGUMENT at the declared position,
    never from the functional type itself (which is machinery, not a
    payload).

    `request_shape` on both directions, the `reply` row precedent (D01 §3 as
    amended): an outbound row's payload is what it sends, and
    `response_shape` is reserved for a response the row actually receives —
    a binding has none.

    A raw functional type — no type arguments at all, or fewer than the
    declared position needs — leaves the column NULL: the payload is
    genuinely unread, and the shape rooting itself decides the rest (a
    declared envelope, a `void`).
    """
    arguments = returns.get("arguments") or []
    if payload_arg >= len(arguments):
        return None
    return payload_descriptor_under(
        arguments[payload_arg], rules, enums, referenced, rules.wrappers
    )


def bean_name_questions(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The two questions the `bean_name` shape earns where `run` wrote no row
    (F2 §3.4): `binder_protocol`, and `unselected_binding`.

    **Gated on the module's build declaration, unlike the package's other `gaps`.**
    `record_service_identity_gaps` re-checks neither `requires` nor the dependency
    gate, which costs nothing for a `gaps` that re-walks the same facts `run`
    needed — but this one reads `method_declarations` and `resolved_config`, which
    a skipped catalog's module still has. Without the gate a module that declares
    no Spring Cloud Stream at all published a question asserting a binding
    exists, for a catalog the run explicitly declined; the skip message names the
    parent-POM case, which is exactly when configuration is present and the
    coordinate is not.

    `binder_protocol` carries the BINDING and the configured NAME — the two things
    a reader needs to close it: add the name to `binder_protocols` if that binder
    speaks a protocol D00 declares, or record why it does not.

    `protocol` on the question row itself is NULL, and that is the point of the
    whole change — a question that named a protocol would assert the very thing
    it says was unread.
    """
    if unmet_dependency(workspace, catalog) is not None:
        return []
    address = catalog.matches[ADDRESS]
    binding = address.get("binding") or {}
    config = config_values(workspace)
    rules = binding.get("suffix") or []
    candidates = _candidates(workspace, rules)
    entries = _selected_entries(config, binding, candidates)
    protocols = address.get("binder_protocols") or {}
    rows: list[dict[str, Any]] = [
        {
            "protocol": None,
            "method": None,
            "path": name,
            "question": _UNSELECTED_BINDING,
            "candidates": json.dumps(
                [{"candidate": name, "selected_by": str(binding.get("selected_by"))}],
                sort_keys=True,
                separators=(",", ":"),
            ),
            "evidence": _UNCHOSEN.format(count=len(candidates)),
        }
        for name in _suppressed_by_cardinality(config, binding, candidates)
    ]
    seen: set[tuple[str, str]] = set()
    composition = str(binding.get("composition_separator", _COMPOSITION_SEPARATOR))
    for entry in entries:
        candidate = None if composition in entry else candidates.get(entry)
        # A composed or ghost entry has no suffix rules to walk, so the BINDING
        # is the entry itself. Skipping those left the degrade row's own dropped
        # binder unquestioned — no row and no question, the silence this whole
        # change exists to remove.
        names = (
            [entry]
            if candidate is None
            else [entry + suffix for suffix, _d, _p in _rule_bindings(candidate.rule, catalog)]
        )
        for name in names:
            configured = None
            template = address.get("binder_key")
            if template is not None:
                configured = agreed_value_of(config, str(template).replace(BINDING, name))
            if configured is None and address.get("default_binder_key") is not None:
                configured = agreed_value_of(config, str(address["default_binder_key"]))
            if configured is None or configured in protocols:
                continue
            if (name, configured) in seen:
                continue
            seen.add((name, configured))
            rows.append(
                {
                    "protocol": None,
                    "method": None,
                    "path": name,
                    "question": BINDER_PROTOCOL,
                    "candidates": json.dumps(
                        [{"binding": name, "binder": configured}],
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    "evidence": _UNMAPPED_BINDER.format(binder=configured),
                }
            )
    return rows
