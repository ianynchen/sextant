"""Writes each store of an attribute as the facts a setter gives (`c.url = v`, `c.setUrl(v)`).

A class a compiler writes has the setter's body, which writes the field from its parameter, and
the calls that name it. A Python class writes a setter of its own for a property alone; any other
attribute is stored as if it had one. Every reader of a setter reads both.
"""

from collections.abc import Mapping
from typing import NamedTuple

from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.index_records import CallSites
from sextant.domain.symbols import PY_SIGNATURE, SETTER_SUFFIX, member_field, method_descriptor


class Setters(NamedTuple):
    """The setters no code writes."""

    # Each setter, to the field it writes from its one parameter.
    fields: Mapping[str, str]
    # Each setter, to the calls of it.
    calls: Mapping[str, tuple[tuple[str, int], ...]]


def attribute_setters(calls: CallSites, dispatch: Dispatch) -> Setters:
    """The `Setters` of a module whose attributes are read by name. A store on an object whose
    class is not known names no setter, and one a class writes a setter for is an ordinary call."""
    fields: dict[str, str] = {}
    called: dict[str, list[tuple[str, int]]] = {}
    for site, row in calls.sites.items():
        name, owner = str(row["name"]), row.get("owner") or calls.bound_owners.get(site)
        if not name.endswith(SETTER_SUFFIX) or not (
            owner in dispatch.scanned or owner in dispatch.headers
        ):
            continue
        lookup = dispatch.lookup_order(str(owner))
        if any(name in dispatch.declared_names.get(one, ()) for one in lookup):
            continue
        setter = method_descriptor(str(owner), name, PY_SIGNATURE)
        fields[setter] = member_field(str(owner), name.removesuffix(SETTER_SUFFIX))
        called.setdefault(setter, []).append(site)
    return Setters(fields, {setter: tuple(sites) for setter, sites in called.items()})
