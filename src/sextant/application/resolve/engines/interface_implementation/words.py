"""Reads what an `interface_implementation` catalog says (D02 §2): the record the engine runs
on, or the refusal of a catalog whose words cannot be honoured (`ports/catalogs.py`'s own
discipline, the `single_call` `validate_methods` precedent): a `matches` block missing
`interface`/`handler_method`/`registration`, a `registration` missing one of its own required
keys, or a malformed `channel_via` entry, is a broken file, not a degraded run."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.arguments import valid_via_arity
from sextant.application.resolve.shapes.rooting import catalog_symbols, check_type_names

_REQUIRED_MATCHES = ("interface", "handler_method", "registration")
_REQUIRED_REGISTRATION = ("owner", "method", "channel_arg", "receiver_arg")


@dataclass(frozen=True)
class Step:
    """One call of `registration.started_by`: `{owner, method}`."""

    # A LIST or a scalar (§3.1): a `started_by` step that could not name a second spelling
    # would be the one key in the schema where it is impossible.
    owners: tuple[str, ...]
    method: str
    # The step as the catalog wrote it, which the question about an unstarted registration
    # quotes.
    written: str


@dataclass(frozen=True)
class Registration:
    """`registration`: the call that binds a receiver to a channel."""

    # A LIST or a scalar (§3.1). Plural, so a consumer still comparing with `==` fails loudly
    # rather than matching nothing.
    owners: tuple[str, ...]
    method: str
    # The positions of the channel and of the receiver, as the catalog writes an argument
    # reference (`arg_at` and the walk's slots read them).
    channel_arg: Any
    receiver_arg: Any
    # `registration.started_by` — the calls that must FOLLOW a registration before it is a
    # live boundary (D02 §2, GUIDELINES §8.6).
    #
    # **Why this key exists.** `Subscriber.newBuilder(subscription, receiver).build()` is
    # CONSTRUCTION, and construction subscribes to nothing: messages arrive only once
    # something calls `startAsync()`. Without this conjunct the catalog derived a live
    # inbound endpoint from the construction alone — and our own acceptance fixture built
    # two subscribers, started neither, and had both published as endpoints the test suite
    # asserted were correct (`OI-64`).
    #
    # Each step is applied in order, each linked to the previous by receiver-to-result within
    # one method (D00 §5). Empty, the style behaves exactly as before: the registration alone
    # is the evidence, which is right for a framework whose registration call IS the
    # subscription.
    started_by: tuple[Step, ...]


@dataclass(frozen=True)
class InterfaceImplementationWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write."""

    # A LIST or a scalar (§3.1): the handler interface may be reachable under more than one
    # name. Plural, so any consumer left comparing with `==` fails.
    interfaces: tuple[str, ...]
    handler_method: str
    registration: Registration


def words_of(catalog: Catalog) -> InterfaceImplementationWords:
    _check(catalog)
    matches = catalog.matches
    interfaces = catalog_symbols(matches["interface"], f"{catalog.source}: matches.interface")
    registration = matches["registration"]
    owners = catalog_symbols(registration["owner"], f"{catalog.source}: registration.owner")
    return InterfaceImplementationWords(
        interfaces=interfaces,
        handler_method=matches["handler_method"],
        registration=Registration(
            owners=owners,
            method=registration["method"],
            channel_arg=registration["channel_arg"],
            receiver_arg=registration["receiver_arg"],
            started_by=_started_by(catalog, registration),
        ),
    )


def _check(catalog: Catalog) -> None:
    matches = catalog.matches
    check_type_names(matches, ("registration", "owner"), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `interface_implementation` needs `interface`, "
            f"`handler_method` and `registration` (D02 §2's `interface_implementation` style)"
        )
    registration = matches["registration"]
    missing_registration = [key for key in _REQUIRED_REGISTRATION if key not in registration]
    if missing_registration:
        raise CatalogError(
            f"loading catalog {catalog.source}: `registration` is missing "
            f"{', '.join(missing_registration)} — `registration` needs `owner`, `method`, "
            f"`channel_arg` and `receiver_arg` (D02 §2's `interface_implementation` style)"
        )
    # `channel_via` is read by the value walk (`catalog.value_model`), not here: it is checked
    # for its form alone.
    for entry in _channel_via_entries(registration):
        valid = (
            isinstance(entry, dict)
            and isinstance(entry.get("owner"), str)
            and isinstance(entry.get("method"), str)
            and (entry.get("arg") == "all_strings" or isinstance(entry.get("arg"), int))
            and valid_via_arity(entry)
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: `registration.channel_via` declares an "
                f'entry that must be `{{owner, method, arg: int|"all_strings", arity?: int}}`, '
                f"got {entry!r}"
            )


def _channel_via_entries(registration: dict[str, Any]) -> list[Any]:
    """`channel_via`'s `{owner, method, arg}` | `[{...}, ...]` grammar,
    normalized to a list without touching the entries themselves — the
    `single_call.word_checks.channel_via_entries` precedent, shared in spirit rather
    than in code (this module owns its own `registration` shape, not a
    `methods` row)."""
    via = registration.get("channel_via")
    if via is None:
        return []
    return via if isinstance(via, list) else [via]


def _started_by(catalog: Catalog, registration: dict[str, Any]) -> tuple[Step, ...]:
    declared = registration.get("started_by")
    if declared is None:
        return ()
    if not isinstance(declared, list) or not declared:
        raise CatalogError(
            f"loading catalog {catalog.source}: `registration.started_by` must be a non-empty "
            f"list of steps"
        )
    for step in declared:
        if not isinstance(step, dict) or not step.get("owner") or not step.get("method"):
            raise CatalogError(
                f"loading catalog {catalog.source}: each `registration.started_by` step names an "
                f"`owner` and a `method`"
            )
    return tuple(
        Step(
            owners=catalog_symbols(
                step["owner"], f"{catalog.source}: registration.started_by[].owner"
            ),
            method=step["method"],
            written=f"{step['owner']}.{step['method']}",
        )
        for step in declared
    )
