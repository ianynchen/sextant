"""Reads and checks a catalog's `client_base` key."""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from functools import cached_property
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.url_join import (
    FILL_AUTHORITY,
    JOINS,
    LADDER_JOINS,
    RequestUrl,
)
from sextant.application.resolve.values import argument_reference
from sextant.domain.symbols import type_descriptor

_KEYS = {"client_arg", "ladder", "setter", "join", "may_set_base"}
# THE ARGUMENT RUNG (plan 3 ruling R8): a client handed its base as an argument of the call
# that builds it — `httpx.Client(base_url="…")` — rather than set inside a block. The rung
# names that argument (`base_arg`, an argument reference, `argument_slots.argument_slot`), and a
# ladder of argument rungs has no block to hold a setter, so `setter` and `may_set_base`
# are not declared.
_BASE_ARG = "base_arg"
_BLOCK_ONLY_KEYS = {"setter", "may_set_base"}
# THE OPTIONS-OBJECT RUNG (Vert.x spec 2026-10-30 §3d, §3g item 7). A client configured by an
# OBJECT handed to its factory — `WebClient.create(vertx, options)` — rather than by a block:
# each rung names the factory and the argument holding the object (`options_arg`), and the
# address parts are the calls made ON that object (`setters`, each naming the `part` it
# sets). One ladder is one shape: a rung of each kind in one ladder is refused, since the
# reader of one cannot follow the other.
_OPTIONS_KEYS = {"client_arg", "ladder", "setters", "join"}
_OPTIONS_RUNG_KEYS = {"owner", "method", "options_arg", "descriptor"}
_OPTIONS_SETTER_KEYS = {"owner", "method", "descriptor", "part", "value_arg"}
# `ssl` is not a part: a peer carries no scheme, so a read of it would change nothing.
PARTS = ("host", "port", "uri")
# Optional beside the setters: which calls on an options object CONFIGURE it — hand back that
# same object — named by the object's type and the declared return types that mean "this
# object" (an inherited setter is declared to return a supertype, CP-56 row 112). The window
# between the object's construction and its use reads them as configuring it, not as the
# object escaping (ruling 4, spec 2026-10-30).
_CONFIGURES = "configures"
_CONFIGURES_KEYS = {"owner", "returns"}
# Optional beside the setters: the framework's own value of each part an options object leaves
# unset (`{part: value}`, spec 2026-11-02 rule 5) — Vert.x's `localhost` and 80, CP-56 row 132.
# Used only on a path whose object the no-argument constructor built and every call on which
# was read; anywhere else an unset part is unknown.
_UNSET = "unset"
# Where the client sits, besides an argument index of the call executing the request: the
# RECEIVER of the chain's root call — `client.get("/q")` is called on the client itself.
CLIENT_IS_RECEIVER = "receiver"
# Optional: the default port of each scheme (`{scheme: port}`), which a call that sets its
# own scheme on the request needs to know whether Ktor writes the port (CP-54 rows 94-108).
_DEFAULT_PORTS = "default_ports"
# One call's `request_url`, what it sets on the request's URL before its address is read:
# a `scheme`, and a `port` where the call sets one too.
_REQUEST_KEYS = {"scheme", "port"}
_RUNG_KEYS = {"owner", "method", "block_arg", "descriptor", "parent"}
_ARGUMENT_RUNG_KEYS = {"owner", "method", _BASE_ARG, "descriptor"}
_SETTER_KEYS = {"owner", "method", "value_arg", "descriptor"}
# One `may_set_base` entry: an owner, optionally narrowed to a method and a descriptor, and
# optionally to a call whose argument `arg` reads the static field `field` (`{owner, name}`)
# — a plugin handed to a generic installer (`install(DefaultRequest)`, CP-54 row 92).
_MAY_SET_KEYS = {"owner", "method", "descriptor", "arg", "field"}
# A rung that DERIVES a client from another (`HttpClient.config { … }`) inherits the other's
# base where its own block sets none (CP-54 row 80). `receiver` is the one place the parent
# can be: the call is made on it.
FROM_RECEIVER = "receiver"
_PARENTS = (FROM_RECEIVER,)


# The interim word Task 4 shipped, folded into `client_base`: declaring where the base is set
# is what says a relative address is relative to it.
_RETIRED = "relative_to_client_base"


@dataclass(frozen=True)
class Rung:
    """One call of the ladder: a call that builds a client. One ladder is one shape, so every
    rung of it names the same one of the three arguments."""

    owner: str
    method: str
    # None: every overload is the rung.
    descriptor: str | None
    # The argument holding the block the base is set in.
    block_arg: int | None
    # The argument that is the base, an argument reference (`argument_slots.argument_slot`).
    base_arg: Any
    # The argument holding the options object.
    options_arg: int | None
    # Where the client this one is derived from sits (`FROM_RECEIVER`). None: derived from none.
    parent: str | None


@dataclass(frozen=True)
class Setter:
    """A call that sets the base, or one part of it."""

    owner: str
    method: str
    # None: every overload is the setter.
    descriptor: str | None
    value_arg: int
    # The part an options object's setter sets (`PARTS`). None: a block's, which sets it whole.
    part: str | None


@dataclass(frozen=True)
class MaySetBase:
    """A call that may move the base although it is not the setter. A None narrows nothing."""

    owner: str
    method: str | None
    descriptor: str | None
    # The argument that reads the static field `field`, `(owner, name)`. Both or neither.
    arg: int | None
    field: tuple[str, str] | None


@dataclass(frozen=True)
class ClientBase:
    """`matches.client_base`, checked: where a client's base address is set. Every owner and
    every type is a symbol."""

    # An argument index of the call that executes the request, or `CLIENT_IS_RECEIVER`.
    client_arg: int | str
    ladder: tuple[Rung, ...]
    join: str
    # The call in a block that sets the base. None: the ladder has no block rungs.
    setter: Setter | None
    # The calls on an options object that each set a part. Empty: no options rungs.
    setters: tuple[Setter, ...]
    may_set_base: tuple[MaySetBase, ...]
    default_ports: Mapping[str, int]
    # An options type to the return types that mean "this same object".
    configures: Mapping[str, tuple[str, ...]]
    unset: Mapping[str, str]

    @cached_property
    def key(self) -> str:
        """What the answers a run keeps are held by (`Resolve.kept`): equal for two catalogs that
        declare the same base, which share them. Text, because a mapping has no hash."""
        return json.dumps(asdict(self), sort_keys=True, default=str)


def client_base_of(catalog: Catalog) -> ClientBase | None:
    """A catalog's `matches.client_base`, checked, or None where it declares none — the one
    reader every style declaring the key calls (`fluent` and `single_call`), so the refusals
    are written once.

    The retired `relative_to_client_base` is refused rather than ignored, so a catalog still
    spelling it does not load as one whose relative rows read `resolved`."""
    if _RETIRED in catalog.matches:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_RETIRED}` is folded into "
            f"`client_base` (D02 §2, read by the `fluent` and `single_call` styles), which "
            f"declares where the client's base is set; declare that instead"
        )
    declared = catalog.matches.get("client_base")
    if declared is None:
        return None
    where = f"loading catalog {catalog.source}: `client_base`"
    if not isinstance(declared, dict):
        raise CatalogError(f"{where} is a mapping of {sorted(_KEYS)}, got {declared!r}")
    ladder = declared.get("ladder")
    if isinstance(ladder, list) and any(
        isinstance(rung, dict) and "options_arg" in rung for rung in ladder
    ):
        _check_options(declared, where)
        return _record(declared)
    by_argument = isinstance(ladder, list) and any(
        isinstance(rung, dict) and _BASE_ARG in rung for rung in ladder
    )
    keys = _KEYS - _BLOCK_ONLY_KEYS if by_argument else _KEYS
    unknown = sorted(set(declared) - keys - {_DEFAULT_PORTS})
    missing = sorted(keys - set(declared))
    if unknown or missing:
        raise CatalogError(f"{where} declares {sorted(keys)}; unknown {unknown}, missing {missing}")
    # The client of an argument rung's call is its receiver (`client.get("/x")`) or an
    # argument; a block ladder's is an argument (`fluent` reads a receiver client only through
    # an options rung).
    if not (by_argument and declared["client_arg"] == CLIENT_IS_RECEIVER):
        _index(declared["client_arg"], f"{where}'s `client_arg`")
    ladder = declared["ladder"]
    if not isinstance(ladder, list) or not ladder:
        raise CatalogError(f"{where}'s `ladder` is a non-empty list of calls, got {ladder!r}")
    if by_argument:
        for rung in ladder:
            _argument_rung(rung, f"{where}'s `ladder` entry {rung!r}")
        _check_ladder_join(declared, where)
        return _record(declared)
    for rung in ladder:
        _call(rung, _RUNG_KEYS, "block_arg", f"{where}'s `ladder` entry {rung!r}")
        if "parent" in rung and rung["parent"] not in _PARENTS:
            raise CatalogError(
                f"{where}'s `ladder` entry `{rung.get('method')}` declares `parent: "
                f"{rung['parent']!r}`; the parent a derived client inherits from is one of "
                f"{list(_PARENTS)}"
            )
    _call(declared["setter"], _SETTER_KEYS, "value_arg", f"{where}'s `setter`")
    may = declared["may_set_base"]
    if not isinstance(may, list):
        raise CatalogError(f"{where}'s `may_set_base` is a list of calls, got {may!r}")
    for entry in may:
        _may_set_entry(entry, f"{where}'s `may_set_base` entry {entry!r}")
    ports = declared.get(_DEFAULT_PORTS, {})
    if not isinstance(ports, dict) or not all(
        isinstance(scheme, str) and scheme and _is_port(port) for scheme, port in ports.items()
    ):
        raise CatalogError(
            f"{where}'s `{_DEFAULT_PORTS}` maps each scheme to its default port, got {ports!r}"
        )
    _check_ladder_join(declared, where)
    return _record(declared)


def _record(declared: dict[str, Any]) -> ClientBase:
    """`declared`, checked, as the record its readers take."""
    setter = declared.get("setter")
    return ClientBase(
        client_arg=declared["client_arg"],
        ladder=tuple(
            Rung(
                owner=type_descriptor(rung["owner"]),
                method=rung["method"],
                descriptor=rung.get("descriptor"),
                block_arg=rung.get("block_arg"),
                base_arg=rung.get(_BASE_ARG),
                options_arg=rung.get("options_arg"),
                parent=rung.get("parent"),
            )
            for rung in declared["ladder"]
        ),
        join=declared["join"],
        setter=None if setter is None else _setter(setter),
        setters=tuple(_setter(each) for each in declared.get("setters", ())),
        may_set_base=tuple(
            MaySetBase(
                owner=type_descriptor(entry["owner"]),
                method=entry.get("method"),
                descriptor=entry.get("descriptor"),
                arg=entry.get("arg"),
                field=(
                    (type_descriptor(entry["field"]["owner"]), entry["field"]["name"])
                    if "field" in entry
                    else None
                ),
            )
            for entry in declared.get("may_set_base", ())
        ),
        default_ports=declared.get(_DEFAULT_PORTS, {}),
        configures={
            type_descriptor(entry["owner"]): tuple(map(type_descriptor, entry["returns"]))
            for entry in declared.get(_CONFIGURES, ())
        },
        unset={part: str(value) for part, value in declared.get(_UNSET, {}).items()},
    )


def _setter(declared: dict[str, Any]) -> Setter:
    return Setter(
        owner=type_descriptor(declared["owner"]),
        method=declared["method"],
        descriptor=declared.get("descriptor"),
        value_arg=declared["value_arg"],
        part=declared.get("part"),
    )


def _argument_rung(rung: Any, where: str) -> None:
    """One argument rung: `{owner, method, base_arg}` and an optional `descriptor`, every rung
    of its ladder one (a block rung's reader cannot read it, nor the other way)."""
    if not isinstance(rung, dict) or _BASE_ARG not in rung:
        raise CatalogError(
            f"{where}: a ladder of argument rungs (`{_BASE_ARG}`) mixes in another shape; one "
            f"ladder is one shape"
        )
    unknown = sorted(set(rung) - _ARGUMENT_RUNG_KEYS)
    if unknown:
        raise CatalogError(
            f"{where} declares unknown {unknown}; it may declare {sorted(_ARGUMENT_RUNG_KEYS)}"
        )
    for word in ("owner", "method"):
        if not isinstance(rung.get(word), str) or not rung[word]:
            raise CatalogError(f"{where} names no `{word}`")
    if "descriptor" in rung and not isinstance(rung["descriptor"], str):
        raise CatalogError(f"{where}'s `descriptor` is a method descriptor string")
    if argument_reference(rung[_BASE_ARG], spelled=False) is None:
        raise CatalogError(
            f"{where}'s `{_BASE_ARG}` is an argument reference (a position, `{{keyword: name}}` "
            f"or `{{arg: N, keyword: name}}`), got {rung[_BASE_ARG]!r}"
        )


def _check_ladder_join(declared: dict[str, Any], where: str) -> None:
    """Refuses a `join` that a ladder of block or argument rungs may not use."""
    if declared["join"] not in LADDER_JOINS:
        raise CatalogError(
            f"{where}'s `join` is one of {list(LADDER_JOINS)} for a ladder of block or argument "
            f"rungs ({list(JOINS)} by shape), got {declared['join']!r}"
        )


def _check_options(declared: dict[str, Any], where: str) -> None:
    """An options-object `client_base`: every rung an options rung, the setters naming the part
    each sets, `fill_authority`, and the optional `configures` and `unset` — refused unless every
    part is readable."""
    unknown = sorted(set(declared) - _OPTIONS_KEYS - {_CONFIGURES, _UNSET})
    missing = sorted(_OPTIONS_KEYS - set(declared))
    if unknown or missing:
        raise CatalogError(
            f"{where} of options rungs declares {sorted(_OPTIONS_KEYS)} and optionally "
            f"`{_CONFIGURES}` and `{_UNSET}`; unknown {unknown}, missing {missing}"
        )
    if declared["client_arg"] != CLIENT_IS_RECEIVER:
        _index(declared["client_arg"], f"{where}'s `client_arg` (or `{CLIENT_IS_RECEIVER}`)")
    for rung in declared["ladder"]:
        if not isinstance(rung, dict) or "options_arg" not in rung:
            raise CatalogError(
                f"{where}'s `ladder` mixes options rungs (`options_arg`) with {rung!r}: one "
                f"ladder is one shape"
            )
        _call(rung, _OPTIONS_RUNG_KEYS, "options_arg", f"{where}'s `ladder` entry {rung!r}")
    setters = declared["setters"]
    if not isinstance(setters, list) or not setters:
        raise CatalogError(f"{where}'s `setters` is a non-empty list of calls, got {setters!r}")
    for setter in setters:
        _call(setter, _OPTIONS_SETTER_KEYS, "value_arg", f"{where}'s `setters` entry {setter!r}")
        if setter.get("part") not in PARTS:
            raise CatalogError(
                f"{where}'s `setters` entry `{setter['method']}` declares `part: "
                f"{setter.get('part')!r}`; a part is one of {list(PARTS)}"
            )
    if declared["join"] != FILL_AUTHORITY:
        raise CatalogError(
            f"{where}'s `join` is `{FILL_AUTHORITY}` for a ladder of options rungs, got "
            f"{declared['join']!r}"
        )
    for entry in declared.get(_CONFIGURES, ()):
        if (
            not isinstance(entry, dict)
            or set(entry) != _CONFIGURES_KEYS
            or not isinstance(entry["owner"], str)
            or not isinstance(entry["returns"], list)
            or not all(isinstance(each, str) and each for each in entry["returns"])
        ):
            raise CatalogError(
                f"{where}'s `{_CONFIGURES}` entry {entry!r} is `{{owner, returns}}`: the options "
                f"type and the declared return types that hand back that same object"
            )
    unset = declared.get(_UNSET, {})
    if not isinstance(unset, dict) or not all(
        part in PARTS
        and (_is_port(value) if part == "port" else isinstance(value, str) and bool(value))
        for part, value in unset.items()
    ):
        raise CatalogError(
            f"{where}'s `{_UNSET}` maps a part ({list(PARTS)}) to the framework's own value of "
            f"it — a port a port number, any other part a non-empty string — got {unset!r}"
        )


def request_url_of(
    row: Mapping[str, Any], declared: ClientBase | None, where: str
) -> RequestUrl | None:
    """A call row's `request_url`, checked, or None where it declares none: what the call
    sets on its request's URL before the address is read — `ws("/chat")` the scheme `ws`,
    `wss("/chat")` the scheme `wss` and the port 443 (CP-54 rows 95-108). It means something
    only against a client base, and only where the base's `default_ports` names the scheme,
    because whether the port is written depends on the scheme's default."""
    request = row.get("request_url")
    if request is None:
        return None
    if declared is None:
        raise CatalogError(
            f"{where} declares `request_url` and its catalog no `client_base`: what a call sets "
            f"on its request only changes the address it is joined to"
        )
    ports = declared.default_ports
    if (
        not isinstance(request, dict)
        or not set(request) <= _REQUEST_KEYS
        or not isinstance(request.get("scheme"), str)
        or ("port" in request and not _is_port(request["port"]))
    ):
        raise CatalogError(
            f"{where}'s `request_url` is `{{scheme, port?}}`, a scheme and a port, got {request!r}"
        )
    if request["scheme"] not in ports:
        raise CatalogError(
            f"{where}'s `request_url` scheme `{request['scheme']}` has no default port in the "
            f"client base's `{_DEFAULT_PORTS}` ({sorted(ports)})"
        )
    return RequestUrl(scheme=request["scheme"], port=request.get("port"))


def _is_port(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 65536


def _may_set_entry(entry: Any, where: str) -> None:
    """One `may_set_base` entry: an `owner`, and optional `method`, `descriptor`, and an
    `arg`/`field` pair, each of its own type."""
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping of {sorted(_MAY_SET_KEYS)}")
    unknown = sorted(set(entry) - _MAY_SET_KEYS)
    if unknown:
        raise CatalogError(
            f"{where} declares unknown {unknown}; it may declare {sorted(_MAY_SET_KEYS)}"
        )
    if not isinstance(entry.get("owner"), str) or not entry["owner"]:
        raise CatalogError(f"{where} names no `owner`")
    for word in ("method", "descriptor"):
        if word in entry and (not isinstance(entry[word], str) or not entry[word]):
            raise CatalogError(f"{where}'s `{word}` is a non-empty string")
    if ("arg" in entry) != ("field" in entry):
        raise CatalogError(f"{where} declares `arg` and `field` together or neither")
    if "arg" in entry:
        _index(entry["arg"], f"{where}'s `arg`")
        field = entry["field"]
        if (
            not isinstance(field, dict)
            or set(field) != {"owner", "name"}
            or not all(isinstance(part, str) and part for part in field.values())
        ):
            raise CatalogError(f"{where}'s `field` is `{{owner, name}}`, got {field!r}")


def _call(entry: Any, keys: set[str], position: str, where: str) -> None:
    """One `{owner, method, <position>}` call of the key, with an optional `descriptor`."""
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping of {sorted(keys)}")
    unknown = sorted(set(entry) - keys)
    if unknown:
        raise CatalogError(f"{where} declares unknown {unknown}; it may declare {sorted(keys)}")
    for word in ("owner", "method"):
        if not isinstance(entry.get(word), str) or not entry[word]:
            raise CatalogError(f"{where} names no `{word}`")
    if "descriptor" in entry and not isinstance(entry["descriptor"], str):
        raise CatalogError(f"{where}'s `descriptor` is a method descriptor string")
    if position not in entry:
        raise CatalogError(f"{where} names no `{position}`")
    _index(entry[position], f"{where}'s `{position}`")


def _index(value: Any, where: str) -> None:
    """An argument position: a non-negative integer, and not a boolean (Python counts one
    as an integer)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CatalogError(f"{where} is an argument index, a non-negative integer, got {value!r}")


# Where an engine stamps the position it READ an argument at, `(caller, ordinal, slot)` —
# the key `chain_captures.captured_at` writes, and what the walk names a position by.
READ_AT = "captured_at"


def matches_call(site: Mapping[str, Any], call: Rung | Setter) -> bool:
    """`site` is the declared call: owner and method, and the descriptor where one is
    declared."""
    return (
        site.get("owner") == call.owner
        and site.get("name") == call.method
        and (call.descriptor is None or site.get("descriptor") == call.descriptor)
    )
