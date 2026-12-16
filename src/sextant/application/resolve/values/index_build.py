"""Builds the value index of one resolve."""

from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any
from weakref import WeakKeyDictionary

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.bean_injection import injected_parameters
from sextant.application.resolve.base.beans import recipe_calls
from sextant.application.resolve.base.dispatch import Dispatch, dispatch_of
from sextant.application.resolve.base.effective_calls import settled_owners
from sextant.application.resolve.base.settings_fields import CONFIG_MODEL_FORM, settings_keys
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    Answer,
    ParameterValues,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import (
    class_parameters,
    generic_bases,
)
from sextant.application.resolve.values.index_reads import (
    CallEdges,
    CallSites,
    Declarations,
    FieldWrites,
    ValueEdges,
    read_call_edges,
    read_call_sites,
    read_declarations,
    read_declared_fields,
    read_field_writes,
    read_method_returns,
    read_method_yields,
    read_value_edges,
)
from sextant.application.resolve.values.index_tables import (
    Shapes,
    bind_by_name,
    bind_captures,
    changed_lists,
    class_receivers_of,
    descriptor_tables,
    hands_on,
    named_functions,
    stated_hands,
)
from sextant.application.resolve.values.paths import unresolved
from sextant.application.resolve.values.rows import defining_body
from sextant.application.resolve.values.terms import (
    ENVIRONMENT_READ,
    INHERITED_FORMS,
    KEY_READ,
    NOT_READABLE,
    RETURNS_NEW,
)
from sextant.domain.symbols import bare_descriptor

# The index, built once per RESOLVE instead of once per catalog that asks for it.
#
# **This is a correctness enabler as much as a saving.** `fluent.run` built its own index
# only where the catalog declared a `channel_via`/`url_via`, because building it per
# catalog was measured as real: removing that gate cost **+1.3s on `mall-admin`** (6.22s
# -> 7.50s end to end, resolve 4.65s -> 6.05s). But the gate also kept the walk away from
# catalogs that need it for an ASSEMBLED address, which is not a hop and declares no key.
# Sharing one index makes the gate unnecessary rather than merely cheaper: `mall-admin`
# built the same index FIVE times before this.
#
# **A WeakKeyDictionary, not `id(workspace)`** — and the difference is a defect this
# cache shipped with for one gate run. Keyed on `id()`, the argument for safety was "the
# pipeline clears it before anything can ask", which is true of a pipeline run and FALSE
# of every test that calls an engine directly: a workspace was freed, a new one landed at
# the same address, and the previous test's index answered for it. Two tests in other
# files failed while passing in isolation, which is how it was found.
#
# A weak key cannot do that. The entry disappears with the workspace it belongs to, so a
# new object at the same address is simply a different key, and no clearing discipline has
# to be remembered by anybody.
_INDEX_BY_WORKSPACE: "WeakKeyDictionary[Workspace, ValueIndex]" = WeakKeyDictionary()


def reset_value_index() -> None:
    """Drops every cached index, so a resolve never answers from facts a previous one
    loaded.

    The weak keys above make this unnecessary for CORRECTNESS across objects — an entry
    dies with its workspace — but a single workspace REUSED for two resolves, with facts
    reloaded in between, is the same object and would keep the first resolve's index.
    `pipeline.resolve` calls this before `load_facts` for that case.
    """
    _INDEX_BY_WORKSPACE.clear()


def cached_value_index(
    workspace: Workspace,
    not_hand_offs: Sequence[str] = (),
    hand_off_effects: Sequence[Mapping[str, Any]] = (),
    bean_models: Mapping[str, Mapping[str, Any]] | None = None,
    value_annotations: Sequence[str] = (),
    returns_arguments: Sequence[Mapping[str, Any]] = (),
) -> "ValueIndex":
    """`value_index`, built at most once per workspace per resolve.

    Every engine that resolves values should ask for this rather than `value_index`
    directly: the fold is the same, and three engines times N catalogs each paid for it
    separately before.
    """
    index = _INDEX_BY_WORKSPACE.get(workspace)
    if index is None:
        index = value_index(
            workspace,
            not_hand_offs,
            hand_off_effects,
            bean_models,
            value_annotations,
            returns_arguments=returns_arguments,
        )
        _INDEX_BY_WORKSPACE[workspace] = index
    return index


def value_index(
    workspace: Workspace,
    not_hand_offs: Sequence[str] = (),
    hand_off_effects: Sequence[Mapping[str, Any]] = (),
    bean_models: Mapping[str, Mapping[str, Any]] | None = None,
    value_annotations: Sequence[str] = (),
    returns_arguments: Sequence[Mapping[str, Any]] = (),
) -> ValueIndex:
    """The index for one resolve. Built by `resolve_site` when it is not handed one.

    `not_hand_offs` is the catalogs' `not_hand_offs` (every catalog carries the same tuple):
    the owners whose calls take a value without handing it off. Empty, every call that takes
    a value is a hand-off. `hand_off_effects` is the catalogs' `hand_off_effects` (spec
    2026-11-02 rule 7): the hand-offs whose effect a catalog states (`ValueIndex.stated`).
    `bean_models` and `value_annotations` are the catalogs' (`Catalog.bean_models`,
    `Catalog.value_annotations`, the same on every catalog): what each container-filled
    parameter receives (`ValueIndex.injected`). None, no parameter is container-filled.
    `returns_arguments` is the catalogs' (`Catalog.returns_arguments`): the library calls
    that hand back one of their arguments (`ValueIndex.stated_returns`)."""
    shapes = Shapes(not_hand_offs=frozenset(not_hand_offs))
    call_sites = read_call_sites(workspace, shapes)
    sites, calls = call_sites.sites, call_sites.calls
    dispatch = workspace.once(dispatch_of)
    # A module whose calls may name their arguments binds them by name (R2), from the edges
    # and the callees' parameter names below, never slot for slot.
    by_name = dispatch.lookup == "c3"
    value_edges = read_value_edges(workspace, by_name)
    declared = read_declarations(workspace, by_name)
    returned_values, returning = read_method_returns(workspace)
    bind_captures(
        sites,
        returned_values,
        value_edges.producers,
        declared.parameters,
        value_edges.callers,
        shapes,
        by_name,
    )
    writes = read_field_writes(workspace, by_name)
    yielded_values = read_method_yields(workspace)
    call_edges = read_call_edges(workspace, value_edges, writes)
    class_receivers = (
        class_receivers_of(sites, dispatch, value_edges.writers, writes.constants, writes.produced)
        if by_name
        else frozenset()
    )
    if by_name:
        bind_by_name(
            value_edges.callers,
            call_edges.edges,
            sites,
            declared.call_parameters,
            declared.instance_methods,
            class_receivers,
        )
    static_fields, declared_fields = read_declared_fields(workspace, writes.field_rows, by_name)
    reached = call_edges.reached
    unscanned = frozenset(
        (str(row.get("owner")), str(row["name"]))
        for key, row in sites.items()
        if key not in reached and row.get("owner") is not None
    )
    # The module's config model, as `config.with_config_model` hands it over (plan 3 Task 5).
    model = next((entry for entry in returns_arguments if entry["form"] == CONFIG_MODEL_FORM), None)
    return ValueIndex(
        **_fact_tables(
            workspace,
            call_sites,
            value_edges,
            declared,
            writes,
            call_edges,
            class_receivers,
            shapes,
            returned_values,
            returning,
            static_fields,
            unscanned,
            by_name,
        ),
        **_catalog_tables(
            workspace,
            hand_off_effects,
            bean_models,
            value_annotations,
            returns_arguments,
            shapes,
            dispatch,
            calls,
            by_name,
            declared,
            class_receivers,
            model,
        ),
        declared_returns={key: value for key, value in declared.declared_returns.items() if value},
        declared_fields={key: value for key, value in declared_fields.items() if value},
        class_parameters=class_parameters(workspace) if by_name else {},
        declared_parameters=declared.declared_parameters,
        generic_bases=generic_bases(workspace) if by_name else {},
        parameter_values={
            key: ParameterValues(defining_body(key[0], declared.call_parameters.keys()), *values)
            for key, values in declared.evaluated.items()
        },
        yielded_values=yielded_values,
        named_functions=named_functions(dispatch) if by_name else {},
        recipes=recipe_calls(bean_models),
        **(descriptor_tables(workspace) if by_name else {}),
    )


def _fact_tables(
    workspace: Workspace,
    call_sites: CallSites,
    value_edges: ValueEdges,
    declared: Declarations,
    writes: FieldWrites,
    call_edges: CallEdges,
    class_receivers: frozenset[tuple[str, int]],
    shapes: Shapes,
    returned_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]],
    returning: set[str],
    static_fields: frozenset[str],
    unscanned: frozenset[tuple[str, str]],
    by_name: bool,
) -> dict[str, Any]:
    """The index's tables read off the facts, each as the walk asks for it."""
    sites, receivers = call_sites.sites, call_sites.receivers
    parameter_receivers = call_sites.parameter_receivers
    producers, returns = value_edges.producers, value_edges.returns
    callers, writers = value_edges.callers, value_edges.writers
    parameters, parameter_types = declared.parameters, declared.parameter_types
    call_parameters, instance_methods = declared.call_parameters, declared.instance_methods
    constants, produced = writes.constants, writes.produced
    stored, stored_parameters = writes.stored, writes.stored_parameters
    replaceable, init_writes = writes.replaceable, writes.init_writes
    parameter_tests = writes.parameter_tests
    reached, called_at, callees = call_edges.reached, call_edges.called_at, call_edges.callees
    return {
        "sites": sites,
        "receivers": {key: tuple(value) for key, value in receivers.items()},
        "producers": {key: tuple(value) for key, value in producers.items()},
        "returns": {key: tuple(value) for key, value in returns.items()},
        "callers": {key: tuple(value) for key, value in callers.items()},
        "parameters": parameters,
        "constants": {key: tuple(value) for key, value in constants.items()},
        "produced": {key: tuple(value) for key, value in produced.items()},
        "writers": {key: tuple(value) for key, value in writers.items()},
        "writers_under": {
            key: str(next(iter(tests)))
            for key, tests in parameter_tests.items()
            if len(tests) == 1 and None not in tests
        },
        "returned_values": returned_values,
        "reached": reached,
        "static_fields": static_fields,
        "unscanned": unscanned,
        "called_at": {key: tuple(value) for key, value in called_at.items()},
        "superclasses": {
            bare_descriptor(str(row["symbol"])): bare_descriptor(str(row["superclass"]))
            for row in workspace.query("superclasses")
        },
        "handed": {key: tuple(value) for key, value in shapes.handed.items()},
        "handed_parameters": {key: tuple(value) for key, value in shapes.handed_parameters.items()},
        "parameter_receivers": {key: tuple(value) for key, value in parameter_receivers.items()},
        "callees": {key: tuple(value) for key, value in callees.items()},
        "never_return": frozenset(bare_descriptor(method) for method, _ in sites) - returning,
        "stored": frozenset(stored),
        "stored_parameters": frozenset(stored_parameters),
        "init_writes": frozenset(init_writes),
        "nested": {key: tuple(value) for key, value in shapes.nested.items()},
        "nested_parameters": {key: tuple(value) for key, value in shapes.nested_parameters.items()},
        "value_types": shapes.value_types,
        "parameter_types": parameter_types,
        "unread_receivers": {key: tuple(value) for key, value in shapes.unread_receivers.items()},
        "captured_as": shapes.captured_as,
        "hands_on": hands_on(sites, returned_values),
        "changed_lists": (
            changed_lists(
                sites, constants, callees, call_parameters, class_receivers, instance_methods
            )
            if by_name
            else frozenset()
        ),
        "replaceable": frozenset(replaceable),
        "lambda_types": frozenset(shapes.lambda_types),
        "not_hand_offs": shapes.not_hand_offs,
    }


def _catalog_tables(
    workspace: Workspace,
    hand_off_effects: Sequence[Mapping[str, Any]],
    bean_models: Mapping[str, Mapping[str, Any]] | None,
    value_annotations: Sequence[str],
    returns_arguments: Sequence[Mapping[str, Any]],
    shapes: Shapes,
    dispatch: Dispatch,
    calls: list[dict[str, Any]],
    by_name: bool,
    declared: Declarations,
    class_receivers: frozenset[tuple[str, int]],
    model: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """The index's tables the catalogs state, and the module's config model."""
    call_parameters, instance_methods = declared.call_parameters, declared.instance_methods
    coroutines = declared.coroutines
    return {
        "stated": frozenset(
            (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"]))
            for e in hand_off_effects
        ),
        "stated_hands": stated_hands(workspace, hand_off_effects, shapes.lambda_types),
        "injected": (
            {}
            if bean_models is None
            else injected_parameters(workspace, bean_models, value_annotations)
        ),
        "dispatch": dispatch,
        "bound_owners": {
            (str(calls[position]["caller"]), int(str(calls[position]["ordinal"]))): owner
            for position, owner in settled_owners(workspace).items()
        },
        "heirs": lru_cache(maxsize=None)(dispatch.heirs),
        "by_name": by_name,
        "call_parameters": call_parameters,
        "instance_methods": frozenset(instance_methods),
        "coroutines": frozenset(coroutines),
        "class_receivers": class_receivers,
        "stated_returns": {
            (str(entry["owner"]), str(entry["method"])): (str(entry["form"]), int(entry["arg"]))
            for entry in returns_arguments
            if entry["form"] not in (ENVIRONMENT_READ, KEY_READ, CONFIG_MODEL_FORM)
        },
        "stated_names": frozenset(
            str(entry["method"]) for entry in returns_arguments if entry["form"] in INHERITED_FORMS
        ),
        "stated_new": {
            (str(entry["owner"]), str(entry["method"])): str(entry["new"])
            for entry in returns_arguments
            if entry["form"] == RETURNS_NEW
        },
        "stated_unwritten": {
            (str(entry["owner"]), str(entry["method"])): str(entry["unwritten"])
            for entry in returns_arguments
            if entry.get("unwritten") is not None
        },
        "stated_elements": {
            (str(entry["owner"]), str(entry["method"])): int(entry["element"])
            for entry in returns_arguments
            if entry.get("element") is not None
        },
        "environment_reads": {
            (str(entry["owner"]), str(entry["method"])): (entry["arg"], entry.get("default"))
            for entry in returns_arguments
            if entry["form"] == ENVIRONMENT_READ
        },
        "key_reads": frozenset(
            str(entry["owner"]) for entry in returns_arguments if entry["form"] == KEY_READ
        ),
        "placeholders": None if model is None else dict(model["placeholders"]),
        "settings_fields": (
            {}
            if model is None or not by_name
            else {
                field: (
                    unresolved(NOT_READABLE)
                    if expression is None
                    else Answer(kind=EXPRESSION, value=expression)
                )
                for field, found in settings_keys(workspace, model, dispatch).items()
                for expression in (found.expression(model["placeholders"]),)
            }
        ),
    }
