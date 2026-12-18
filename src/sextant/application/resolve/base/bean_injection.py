"""Chooses the recipe for every parameter the container fills."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import (
    NAMES_RECIPE,
    NO_RECIPE,
    UNREAD_TYPE,
    Ambiguous,
    BeanRef,
    BeanTable,
    Injection,
    NotProvided,
    ProvidedBy,
    declared_beans,
    injected_bean,
    meta_annotated_types,
)
from sextant.application.resolve.base.conditions import annotation_index
from sextant.application.resolve.base.type_lattice import UNREAD, type_lattice
from sextant.domain.symbols import bare_descriptor, member_name, names_a_type, type_descriptor


def injected_parameters(
    workspace: Workspace,
    models: Mapping[str, Mapping[str, Any]],
    configured_by: Iterable[str] = (),
) -> Mapping[tuple[str, int], Injection]:
    """For each parameter the container fills, keyed `(method full symbol, index)`, the recipe
    the container chooses for it (spec 2026-11-05 di-recipe-hop §2). `models` are every bean
    model by id (`Catalog.bean_models`); a model with no `injection` declares no recipe.

    The container fills each parameter of a method that carries the model's
    `declaring_annotation` (a recipe's own parameters), and of a constructor that carries one
    of its `injecting_annotations`. The model's `injection` chooses the recipe:
    `exact_key` mirrors Dagger, `candidates` takes Spring's ladder (`bean_of`) unchanged.

    Two kinds of slot get NO entry, so the walk keeps its own reading of them:
    - a slot carrying one of `configured_by` (dotted annotation names: the catalogs'
      `field_sources.value_annotation`, Spring's `@Value`): the container fills it from
      configuration, not from a recipe;
    - under `candidates`, a slot whose declared type carries type arguments: Spring fills
      `List<T>` with every bean of `T`, and the ladder keys on the erasure, so its answer
      would be false (missing, never false: `annotation_driven.generic_parameter`).

    Built once per load through `Workspace.once`, keyed on the models' contents
    (GUIDELINES §8.7), and catalog-free: it reads facts only."""
    return workspace.once(
        _Injected(
            # `default=dict`: the index's stated models are read-only mappings (`Stated`, OI-629).
            json.dumps(models, sort_keys=True, default=dict),
            frozenset(type_descriptor(name) for name in configured_by),
        )
    )


# `injected_parameters`' key and builder in one, as `beans._Fold`: the models as canonical
# JSON, so two equal mappings build one key and share the entry.
@dataclass(frozen=True)
class _Injected:
    models: str
    configured_by: frozenset[str]  # descriptor form

    def __call__(self, workspace: Workspace) -> dict[tuple[str, int], Injection]:
        index = annotation_index(workspace)
        declarations = {str(row["symbol"]): row for row in workspace.query("method_declarations")}
        constructors = {
            str(row["symbol"]): json.loads(str(row["signature"] or "{}")) or {}
            for row in workspace.query("constructor_declarations")
        }
        models = json.loads(self.models)
        found: dict[tuple[str, int], Injection] = {}
        # Sorted by id, so a method two models claim gets one answer in every run (NFR-1).
        for model_id in sorted(models):
            model = models[model_id]
            # A model whose parameters name their recipe has no recipe to choose: the walk
            # reads the one a marker call names (`recipe_calls`).
            if model.get("injection") in (None, NAMES_RECIPE):
                continue
            declaring = type_descriptor(str(model["declaring_annotation"]))
            injecting = frozenset(
                type_descriptor(name) for name in model.get("injecting_annotations") or []
            )
            filled: dict[str, list[dict[str, Any]]] = {}
            for symbol, row in declarations.items():
                if any(annotation == declaring for annotation, _ in index.get(symbol, [])):
                    filled[symbol] = _parameters(row["signature"])
            for symbol, signature in constructors.items():
                if any(annotation in injecting for annotation, _ in index.get(symbol, [])):
                    filled[symbol] = _parameters(signature)
            if model["injection"] == "exact_key":
                choose = _ExactKey(workspace, model, index, declarations).recipe_for
            else:
                choose = _Ladder(workspace, model).recipe_for
            ladder = model["injection"] == "candidates"
            for method, parameters in sorted(filled.items()):
                for position, declared in enumerate(parameters):
                    configured = any(
                        bare_descriptor(str(use.get("annotation"))) in self.configured_by
                        for use in declared.get("annotations") or []
                    )
                    if configured or (ladder and (declared.get("type") or {}).get("arguments")):
                        continue
                    found.setdefault((method, position), choose(method, parameters, position))
        return found


class _ExactKey:
    """Dagger's rule (spec §2a): the key is the qualifier annotation with all of its
    attributes and the full type with its type arguments. An unqualified parameter matches
    an unqualified recipe only; there is no name rung and no primary. A recipe that adds to
    a collection (`multibinding_annotations`) is never a candidate for `T`. Dagger refuses
    two recipes of one key on one component, but Sextant sees the whole module, not the
    component: one recipe is the answer, several are `Ambiguous`. "The module" is what the
    analysis read: the module's own classes and the reactor siblings it depends on, which
    the detector scans as library roots (Maven W24, Gradle W55), so a sibling's recipe is
    read and uniqueness is decided over the module and those siblings together. A recipe in
    a jar the analysis does not scan is not read (`NO_RECIPE`).

    Whether an annotation is a qualifier is read off its type. Where that type was not read
    (`TypeLattice.is_read`) and no read qualifier is beside it, the key is not known: the slot
    is `UNREAD_TYPE`, and so is every unqualified slot of a type that has such a recipe."""

    def __init__(
        self,
        workspace: Workspace,
        model: Mapping[str, Any],
        index: Mapping[str, list[tuple[str, dict[str, Any]]]],
        declarations: Mapping[str, Mapping[str, Any]],
    ) -> None:
        self._workspace = workspace
        self._declarations = declarations
        self._qualifiers = meta_annotated_types(
            workspace,
            frozenset(type_descriptor(name) for name in model["qualifier_meta_annotations"]),
        )
        declaring = type_descriptor(str(model["declaring_annotation"]))
        multibinding = frozenset(
            type_descriptor(name) for name in model.get("multibinding_annotations") or []
        )
        self._lattice = type_lattice(workspace)
        self._recipes: dict[tuple[Any, Any], list[str]] = {}
        # The types with an unqualified recipe that may yet be qualified (`_unread_qualifier`).
        self._unsure: set[Any] = set()
        for symbol, row in declarations.items():
            uses = index.get(symbol, [])
            names = {annotation for annotation, _ in uses}
            if declaring not in names or names & multibinding:
                continue
            signature = row["signature"] if isinstance(row["signature"], dict) else {}
            returned = _type_key(signature.get("returns"))
            if returned is not None:
                key = (self._qualifier_key(uses), returned)
                self._recipes.setdefault(key, []).append(symbol)
                if not key[0] and self._unread_qualifier(
                    [use for use in uses if use[0] != declaring]
                ):
                    self._unsure.add(returned)
        self._type_enclosing: dict[str, str] | None = None

    def recipe_for(
        self, method: str, parameters: Sequence[Mapping[str, Any]], position: int
    ) -> Injection:
        declared = parameters[position]
        declared_type = _type_key(declared.get("type"))
        if declared_type is None:
            return NotProvided(UNREAD_TYPE)
        uses = [
            (str(use.get("annotation")), dict(use.get("args") or {}))
            for use in declared.get("annotations") or []
        ]
        qualifier = self._qualifier_key(uses)
        if not qualifier and (self._unread_qualifier(uses) or declared_type in self._unsure):
            return NotProvided(UNREAD_TYPE)
        candidates = self._one_per_recipe(self._recipes.get((qualifier, declared_type), []))
        if not candidates:
            return NotProvided(NO_RECIPE)
        if len(candidates) == 1:
            return ProvidedBy(candidates[0])
        return Ambiguous(tuple(sorted(candidates)))

    def _qualifier_key(self, uses: Sequence[tuple[str, dict[str, Any]]]) -> tuple[str, ...]:
        """The qualifier annotations among `uses`, each with all of its attributes, as one
        comparable value: empty for an unqualified slot."""
        return tuple(
            sorted(
                bare_descriptor(annotation) + json.dumps(args, sort_keys=True)
                for annotation, args in uses
                if bare_descriptor(annotation) in self._qualifiers
            )
        )

    def _unread_qualifier(self, uses: Sequence[tuple[str, dict[str, Any]]]) -> bool:
        """Whether `uses` carry an annotation whose type was not read, so whether it is a
        qualifier is not known. Asked only where no read qualifier is among them: Dagger
        refuses two qualifiers on one binding, so beside a read one it is not a qualifier."""
        return any(not self._lattice.is_read(bare_descriptor(annotation)) for annotation, _ in uses)

    def _one_per_recipe(self, candidates: list[str]) -> list[str]:
        """`candidates` less the second method of one recipe. A compiler can emit one recipe of
        a nested object (a companion) as two methods with the declaring annotation: the
        object's own instance method, and a static method of the same name and descriptor on
        the enclosing type that forwards to it. The container makes one recipe of the two and
        calls the static one (measured on the OI-304 probe with Dagger 2.57.2: the component
        calls the enclosing module's factory). So the instance method is dropped where the
        enclosing type of its own type declares that static twin."""
        if len(candidates) < 2:
            return candidates
        if self._type_enclosing is None:
            self._type_enclosing = {
                str(row["symbol"]): str(row["enclosing"])
                for row in self._workspace.query("located_symbols")
                if row["enclosing"] is not None
            }
        statics = {
            (str(self._declarations[symbol]["enclosing"]), _member(symbol))
            for symbol in candidates
            if _modifier(self._declarations[symbol], "static")
        }
        return [
            symbol
            for symbol in candidates
            if _modifier(self._declarations[symbol], "static")
            or (
                self._type_enclosing.get(str(self._declarations[symbol]["enclosing"])),
                _member(symbol),
            )
            not in statics
        ]


class _Ladder:
    """Spring's rule (spec §2b): the existing ladder, `bean_of`, unchanged. The fold's
    channel names are none: a channel the index knows is not a recipe."""

    def __init__(self, workspace: Workspace, model: Mapping[str, Any]) -> None:
        self._model = dict(model)
        self._declared = declared_beans(workspace, self._model)
        channel_types = frozenset(
            type_descriptor(name) for name in model.get("channel_types") or []
        )
        self._beans = BeanTable(self._declared, channel_types, frozenset(), type_lattice(workspace))

    def recipe_for(
        self, method: str, parameters: Sequence[Mapping[str, Any]], position: int
    ) -> Injection:
        answer = injected_bean(self._beans, method, parameters, position, self._model)
        if isinstance(answer, BeanRef):
            return NotProvided(NO_RECIPE) if answer.method is None else ProvidedBy(answer.method)
        if answer.reason == UNREAD:
            return NotProvided(UNREAD_TYPE)
        if answer.reason != "ambiguous":
            return NotProvided(NO_RECIPE)
        return Ambiguous(
            tuple(sorted(str(bean.method) for bean in answer.candidates if bean.method))
        )


def _parameters(signature: Any) -> list[dict[str, Any]]:
    return list((signature if isinstance(signature, dict) else {}).get("parameters") or [])


def _type_key(declared: Any) -> tuple[Any, ...] | None:
    """A declared type with its type arguments, recursively, as one comparable value; None
    where no type is declared or the type is a type variable (D00 §5a's `names_a_type`).
    Nullability is not part of it: the container does not key on it."""
    if not isinstance(declared, Mapping) or not declared.get("symbol"):
        return None
    symbol = str(declared["symbol"])
    if not names_a_type(symbol):
        return None
    arguments = []
    for argument in declared.get("arguments") or []:
        key = _type_key(argument)
        if key is None:
            return None
        arguments.append(key)
    return (symbol, tuple(arguments))


def _member(symbol: str) -> str:
    """A method's name and descriptor without its type: the part two twins share."""
    return member_name(bare_descriptor(symbol))


def _modifier(row: Mapping[str, Any], name: str) -> bool:
    modifiers = row.get("modifiers")
    return isinstance(modifiers, dict) and bool(modifiers.get(name))
