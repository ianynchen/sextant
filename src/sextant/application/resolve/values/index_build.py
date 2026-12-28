"""Builds the value index of one resolve."""

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType
from typing import Any

from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.index_records import Stated
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import Code, ValueIndex
from sextant.application.resolve.values.attribute_setters import attribute_setters
from sextant.application.resolve.values.index_reads import (
    class_receivers_of,
    read_call_edges,
    read_call_sites,
    read_declarations,
    read_field_writes,
    read_method_returns,
    read_value_edges,
)

# What the shadow run's index is built without: `returns_arguments` came after the shadow
# run, which was not given it. It records the walk's answers for a developer to compare, so no
# row of a document is read from this index.
SHADOW_LEAVES_OUT = frozenset({"returns_arguments"})


def shared_index(resolve: Resolve) -> ValueIndex:
    """The run's one `value_index`, which every reader of a value asks for: a fold of six
    queries, 0.16s on `mall-admin`, where each catalog that read a value built its own until
    it was shared. Built by the first that asks, and again by the first after the binding
    changed the owners it holds (`Resolve.kept`)."""
    return resolve.kept(value_index)


def value_index(resolve: Resolve, leaves_out: frozenset[str] = frozenset()) -> ValueIndex:
    """An index over the run's facts and what its catalogs state (`Stated`), less the words
    `leaves_out` names. A reader that wants all of them asks for `shared_index`."""
    stated = _stated(resolve, leaves_out)
    code, callers = _read_code(resolve, stated)
    return ValueIndex(code, read_call_edges(code, callers))


def _stated(resolve: Resolve, leaves_out: frozenset[str]) -> Stated:
    """The words of the run's first catalog, those `leaves_out` names empty."""

    def word(name: str) -> Any:
        left_out = name in leaves_out or not resolve.catalogs
        return () if left_out else getattr(resolve.catalogs[0], name)

    return Stated(
        not_hand_offs=frozenset(word("not_hand_offs")),
        hand_off_effects=_frozen(word("hand_off_effects")),
        returns_arguments=_frozen(word("returns_arguments")),
        bean_models=_frozen(word("bean_models") or {}),
        value_annotations=word("value_annotations"),
    )


def _frozen(value: Any) -> Any:
    """`value` copied with every mapping read-only and every list a tuple, at any depth: the index
    never shares the catalog's own dicts, and a write into a stated word fails at once (OI-629)."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _frozen(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_frozen(item) for item in value)
    return value


def _read_code(
    resolve: Resolve, stated: Stated
) -> tuple[Code, dict[tuple[str, int], list[tuple[str, int, int]]]]:
    """The records read off the facts, and the callers of each parameter that need no call edge
    (`read_value_edges`), which `read_call_edges` completes."""
    workspace = resolve.workspace
    dispatch = workspace.once(dispatch_of)
    # A module whose calls may name their arguments binds them by name (R2), from the edges
    # and the callees' parameter names, never slot for slot.
    rules = dispatch.rules
    calls = read_call_sites(resolve)
    field_rows = workspace.query("fields")
    declared = read_declarations(workspace, field_rows, rules)
    returned = read_method_returns(workspace)
    edges, callers = read_value_edges(
        workspace, calls.sites, declared.parameters, returned.values, rules
    )
    writes = read_field_writes(workspace, field_rows, rules)
    if rules.attributes_by_name:
        setters = attribute_setters(calls, dispatch)
        writers = dict(edges.writers)
        for setter, field in setters.fields.items():
            writers[field] = (*writers.get(field, ()), (setter, 0))
        edges = replace(edges, writers=writers, setter_calls=setters.calls)
        taken = dict.fromkeys(setters.fields, ((None, "positional"),))
        declared = replace(declared, call_parameters={**declared.call_parameters, **taken})
    receivers = class_receivers_of(
        calls.sites, dispatch, edges.writers, writes.constants, writes.produced, rules
    )
    code = Code(
        calls=replace(calls, class_receivers=receivers),
        edges=edges,
        declared=declared,
        writes=writes,
        returned=returned,
        stated=stated,
        dispatch=dispatch,
        rules=rules,
        workspace=workspace,
    )
    return code, callers
