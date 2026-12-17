"""Builds the value index of one resolve."""

from dataclasses import replace
from functools import lru_cache
from typing import Any

from sextant.application.resolve.base.bean_injection import injected_parameters
from sextant.application.resolve.base.beans import recipe_calls
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.index_records import Stated
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.settings_fields import CONFIG_MODEL_FORM, settings_keys
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    Answer,
    Code,
    ParameterValues,
    ValueIndex,
)
from sextant.application.resolve.values.index_reads import (
    read_call_edges,
    read_call_sites,
    read_declarations,
    read_field_writes,
    read_method_returns,
    read_method_yields,
    read_value_edges,
)
from sextant.application.resolve.values.index_tables import (
    Shapes,
    changed_lists,
    class_receivers_of,
    hands_on,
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

# What the receiver binding's index is built without: these two came for the readers of a
# value, after the binding, and the binding was not given them. So in its walk every call that
# takes a value is a hand-off, and no hand-off has a stated effect. OI-621 asks whether it
# should be given them.
BINDING_LEAVES_OUT = frozenset({"not_hand_offs", "hand_off_effects"})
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
    workspace = resolve.workspace
    stated = _stated(resolve, leaves_out)
    shapes = Shapes(not_hand_offs=stated.not_hand_offs)
    code, callers = _read_code(resolve, stated, shapes)
    call_edges = read_call_edges(code, callers)
    calls, declared, rules = code.calls, code.declared, code.rules
    return ValueIndex(
        code,
        call_edges,
        **_catalog_tables(code, shapes),
        **_hand_off_tables(shapes),
        unscanned=frozenset(
            (str(row.get("owner")), str(row["name"]))
            for key, row in calls.sites.items()
            if key not in call_edges.reached and row.get("owner") is not None
        ),
        superclasses={
            bare_descriptor(str(row["symbol"])): bare_descriptor(str(row["superclass"]))
            for row in workspace.query("superclasses")
        },
        never_return=frozenset(bare_descriptor(method) for method, _ in calls.sites)
        - code.returned.returning,
        hands_on=hands_on(calls.sites, code.returned.values),
        changed_lists=(
            changed_lists(
                calls.sites,
                code.writes.constants,
                call_edges.callees,
                declared.call_parameters,
                calls.class_receivers,
                declared.instance_methods,
            )
            if rules.lists_change_in_place
            else frozenset()
        ),
        parameter_values={
            key: ParameterValues(defining_body(key[0], declared.call_parameters.keys()), *values)
            for key, values in declared.evaluated.items()
        },
        yielded_values=read_method_yields(workspace),
        recipes=recipe_calls(stated.bean_models),
    )


def _stated(resolve: Resolve, leaves_out: frozenset[str]) -> Stated:
    """The words of the run's first catalog, those `leaves_out` names empty."""

    def word(name: str) -> Any:
        left_out = name in leaves_out or not resolve.catalogs
        return () if left_out else getattr(resolve.catalogs[0], name)

    return Stated(
        not_hand_offs=frozenset(word("not_hand_offs")),
        hand_off_effects=word("hand_off_effects"),
        returns_arguments=word("returns_arguments"),
        bean_models=word("bean_models") or {},
        value_annotations=word("value_annotations"),
    )


def _read_code(
    resolve: Resolve, stated: Stated, shapes: Shapes
) -> tuple[Code, dict[tuple[str, int], list[tuple[str, int, int]]]]:
    """The records read off the facts, and the callers of each parameter that need no call edge
    (`read_value_edges`), which `read_call_edges` completes."""
    workspace = resolve.workspace
    dispatch = workspace.once(dispatch_of)
    # A module whose calls may name their arguments binds them by name (R2), from the edges
    # and the callees' parameter names, never slot for slot.
    rules = dispatch.rules
    calls = read_call_sites(resolve, shapes)
    field_rows = workspace.query("fields")
    declared = read_declarations(workspace, field_rows, rules)
    returned = read_method_returns(workspace)
    edges, callers = read_value_edges(
        workspace, calls.sites, declared.parameters, returned.values, rules
    )
    writes = read_field_writes(workspace, field_rows, rules)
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


def _hand_off_tables(shapes: Shapes) -> dict[str, Any]:
    """The index's hand-off tables, which `record_hand_offs` gathered in `shapes`."""
    return {
        "handed": {key: tuple(value) for key, value in shapes.handed.items()},
        "handed_parameters": {key: tuple(value) for key, value in shapes.handed_parameters.items()},
        "nested": {key: tuple(value) for key, value in shapes.nested.items()},
        "nested_parameters": {key: tuple(value) for key, value in shapes.nested_parameters.items()},
        "value_types": shapes.value_types,
        "unread_receivers": {key: tuple(value) for key, value in shapes.unread_receivers.items()},
        "lambda_types": frozenset(shapes.lambda_types),
    }


def _catalog_tables(code: Code, shapes: Shapes) -> dict[str, Any]:
    """The index's tables the catalogs state, and the module's config model."""
    workspace, rules, dispatch, stated = code.workspace, code.rules, code.dispatch, code.stated
    assert dispatch is not None
    returns_arguments = stated.returns_arguments
    # The module's config model, as `config.with_config_model` hands it over (plan 3 Task 5).
    model = next((entry for entry in returns_arguments if entry["form"] == CONFIG_MODEL_FORM), None)
    return {
        "stated": frozenset(
            (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"]))
            for e in stated.hand_off_effects
        ),
        "stated_hands": stated_hands(workspace, stated.hand_off_effects, shapes.lambda_types),
        "injected": (
            injected_parameters(workspace, stated.bean_models, stated.value_annotations)
            if stated.bean_models
            else {}
        ),
        "heirs": lru_cache(maxsize=None)(dispatch.heirs),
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
            if model is None or not rules.settings_objects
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
