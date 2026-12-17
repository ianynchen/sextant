"""Reads what a `supertype_dispatch` catalog says (D02 §2, 2O design §3b): the record the
engine runs on, or the refusal of a catalog whose words cannot be honoured."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.dispatch import Selector
from sextant.application.resolve.shapes.rooting import catalog_symbols, check_type_names
from sextant.domain.symbols import type_descriptor

_REQUIRED_MATCHES = ("supertype", "address", "members", "dispatch", "bypassed_by")
_MEMBERS = "overridden_dispatch_methods"


@dataclass(frozen=True)
class AddressFrom:
    """`address`: the annotation whose argument is the address a class is registered at."""

    # The annotation's type descriptor.
    annotation: str
    # The argument spellings that carry the address, of which a declaration writes exactly one.
    args: tuple[str, ...]


@dataclass(frozen=True)
class DispatchedMethod:
    """One entry of `dispatch`: a member, by name AND parameter types, and the operation it
    serves."""

    selector: Selector
    method: str


@dataclass(frozen=True)
class SupertypeDispatchWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts
    write."""

    # A LIST or a scalar (§3.1): the abstract base may be reachable under more than one name —
    # the javax/jakarta case is NOT this (those are separate catalogs, §3.3), but a base
    # renamed between major versions of one library is.
    supertypes: tuple[str, ...]
    address: AddressFrom
    dispatch: tuple[DispatchedMethod, ...]
    # The entry points whose override replaces the dispatch where it does not call back into
    # the supertype's own. May be empty: a supertype with no bypass says so.
    bypassed_by: tuple[Selector, ...]


def words_of(catalog: Catalog) -> SupertypeDispatchWords:
    _check(catalog)
    matches = catalog.matches
    address = matches["address"]
    return SupertypeDispatchWords(
        supertypes=catalog_symbols(matches["supertype"], f"{catalog.source}: matches.supertype"),
        address=AddressFrom(
            annotation=type_descriptor(address["annotation"]),
            args=tuple(str(key) for key in address["args"]),
        ),
        dispatch=tuple(
            DispatchedMethod(_selector(entry), str(entry["method"]))
            for entry in matches["dispatch"]
        ),
        bypassed_by=tuple(_selector(entry) for entry in matches["bypassed_by"]),
    )


def _selector(entry: dict[str, Any]) -> Selector:
    return (
        str(entry["name"]),
        tuple(type_descriptor(parameter) for parameter in entry["parameters"]),
    )


def _check(catalog: Catalog) -> None:
    """Every key here could be WRONG without being INVALID (GUIDELINES §10's own test for a
    guard), and the `dispatch` parameter list is the sharpest of them: omitted, it would read
    as a name-only selector, which CP-9 row 18 measured publishing an address nothing serves."""
    matches = catalog.matches
    check_type_names(matches, ("supertype",), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `supertype_dispatch` needs `supertype`, `address`, "
            f"`members`, `dispatch` and `bypassed_by` (2O design §3b). `bypassed_by` may "
            f"be empty, but a supertype with no bypass says so rather than omitting it"
        )
    if not isinstance(matches["supertype"], (str, list)):
        raise CatalogError(
            f"loading catalog {catalog.source}: `supertype` must be a dotted type name "
            f"or a list of them (§3.1), got {matches['supertype']!r} (2O design §3b)"
        )
    # The one legal value: checked, and no field.
    if matches["members"] != _MEMBERS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.members: {matches['members']}` "
            f"is not `{_MEMBERS}` (2O design §3b's only vocabulary for this style)"
        )
    _check_address(catalog, matches["address"])
    _check_selectors(catalog, matches["dispatch"], "dispatch", operation=True)
    _check_selectors(catalog, matches["bypassed_by"], "bypassed_by", operation=False)


def _check_address(catalog: Catalog, declared: Any) -> None:
    valid = (
        isinstance(declared, dict)
        and isinstance(declared.get("annotation"), str)
        and isinstance(declared.get("args"), list)
        and bool(declared["args"])
        and all(isinstance(key, str) for key in declared["args"])
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `address` must be "
            f"`{{annotation, args}}` — a dotted annotation name and a non-empty list of "
            f"the argument spellings that carry the address, of which a declaration "
            f"writes exactly one — got {declared!r} (2O design §3b)"
        )


def _check_selectors(catalog: Catalog, declared: Any, key: str, *, operation: bool) -> None:
    """Refuses a member table whose entries the selector cannot honour.

    `dispatch` must be non-empty — a style deriving from overridden members
    with no member to look for derives nothing at all, silently, which is the
    permanently-quiet rule §10 warns about. `bypassed_by` may be empty: that
    is a claim, and an explicit one.
    """
    entries = declared if isinstance(declared, list) else None
    valid = entries is not None and (bool(entries) or not operation)
    if valid:
        assert entries is not None
        for entry in entries:
            if not (
                isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and isinstance(entry.get("parameters"), list)
                and all(isinstance(parameter, str) for parameter in entry["parameters"])
                and (not operation or isinstance(entry.get("method"), str))
            ):
                valid = False
                break
    if not valid:
        shape = "{name, parameters, method}" if operation else "{name, parameters}"
        raise CatalogError(
            f"loading catalog {catalog.source}: `{key}` must be a "
            f"{'non-empty ' if operation else ''}list of `{shape}` entries — a member is "
            f"identified by its name AND its parameter types in order, so an entry naming "
            f"no `parameters` is a selector the language does not have (GUIDELINES §8.1) — "
            f"got {declared!r} (2O design §3b)"
        )
