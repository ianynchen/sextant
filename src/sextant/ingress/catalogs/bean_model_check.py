"""Checks a bean model file."""

from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.ingress.catalogs.argument_checks import _is_argument_reference

_CONDITION_KINDS = ("profile", "property", "other")


def _check_bean_model(raw: dict[str, Any], path: Path) -> None:
    """Refuses a malformed `conditions` or `presence` block of a bean model — or a malformed
    `stereotypes` / `configuration_annotation` / `stereotype_name_attrs` /
    `interface_registrations` / `qualifier_meta_annotations` — naming the file
    (spec 2026-10-22 conditional-beans §2a). What the resolve pass reads from them is a
    framework rule, so every entry carries the probe that measured it (`by:`): a rule nobody
    measured is a guess, and a typo here would silently strip every bean of its condition."""
    where = f"loading model {path}"
    if "conditions" in raw:
        declared = raw["conditions"]
        if not isinstance(declared, dict):
            raise CatalogError(
                f"{where}: `conditions` must be a mapping of kind to entry, got {declared!r}"
            )
        for kind, entry in declared.items():
            if kind not in _CONDITION_KINDS or not isinstance(entry, dict):
                raise CatalogError(
                    f"{where}: `conditions.{kind}`: the kinds are `profile`, `property` and "
                    "`other`, each a mapping"
                )
            if kind == "other":
                names = entry.get("annotations")
                if not isinstance(names, list) or not names or not entry.get("by"):
                    raise CatalogError(
                        f"{where}: `conditions.other` needs `annotations` (a list) and a `by:` probe"
                    )
            elif not isinstance(entry.get("annotation"), str) or not entry.get("by"):
                raise CatalogError(
                    f"{where}: `conditions.{kind}` needs `annotation` and a `by:` probe"
                )
            # Who sets the condition's inputs (spec 2026-10-23 deployment-set-conditions §3a):
            # a misspelling would silently decide from the module's files again.
            if "set_by" in entry and entry["set_by"] != "deployment":
                raise CatalogError(
                    f"{where}: `conditions.{kind}.set_by` is `deployment` or absent, "
                    f"got {entry['set_by']!r}"
                )
            if "set_by" in entry and not entry.get("set_by_probe"):
                raise CatalogError(
                    f"{where}: `conditions.{kind}.set_by` needs a `set_by_probe:` probe"
                )
    if "presence" in raw:
        presence = raw["presence"]
        strings = ("missing", "present", "order_reason", "present_cycle_reason")
        lists = ("type_attrs", "name_attrs", "annotation_attrs")
        if (
            not isinstance(presence, dict)
            or not all(isinstance(presence.get(key), str) for key in strings)
            or not all(isinstance(presence.get(key), list) for key in lists)
            or not presence.get("by")
        ):
            raise CatalogError(
                f"{where}: `presence` needs `missing` and `present` (annotation names), "
                "`type_attrs`, `name_attrs` and `annotation_attrs` (lists), `order_reason`, "
                "`present_cycle_reason` and a `by:` probe"
            )
    # Which classes are beans at all (CP-44 row 5): an empty or malformed list would make
    # every scanned class unconditional without a word, the failure the blocks above refuse.
    if "stereotypes" in raw:
        stereotypes = raw["stereotypes"]
        if (
            not isinstance(stereotypes, list)
            or not stereotypes
            or not all(isinstance(name, str) and name for name in stereotypes)
        ):
            raise CatalogError(
                f"{where}: `stereotypes` must be a non-empty list of annotation names, "
                f"got {stereotypes!r}"
            )
    if "configuration_annotation" in raw:
        configuration = raw["configuration_annotation"]
        if not isinstance(configuration, str) or not configuration:
            raise CatalogError(
                f"{where}: `configuration_annotation` must be one annotation name, "
                f"got {configuration!r}"
            )
    # The attribute naming a scanned bean, per stereotype (CP-44 row 6): a malformed entry
    # would give every scanned class its default name, read as decided.
    if "stereotype_name_attrs" in raw:
        naming = raw["stereotype_name_attrs"]
        if not isinstance(naming, dict) or not all(
            isinstance(name, str) and name and isinstance(attr, str) and attr
            for name, attr in naming.items()
        ):
            raise CatalogError(
                f"{where}: `stereotype_name_attrs` must map each annotation name to one "
                f"attribute, got {naming!r}"
            )
    # Which annotations make another a qualifier (spec 2026-11-05 §4 item 6): a bare string would
    # iterate as its characters and mark nothing, every qualified observer silently keyed.
    if "qualifier_meta_annotations" in raw:
        markers = raw["qualifier_meta_annotations"]
        if (
            not isinstance(markers, list)
            or not markers
            or not all(isinstance(name, str) and name for name in markers)
        ):
            raise CatalogError(
                f"{where}: `qualifier_meta_annotations` must be a non-empty list of annotation "
                f"names, got {markers!r}"
            )
    _check_injection(raw, where)
    # Interfaces the framework registers and implements at run time (CP-46): a malformed entry
    # would leave every such interface without a route, its calls reading as unanswered.
    if "interface_registrations" in raw:
        registrations = raw["interface_registrations"]
        optional = ("annotation", "excluded_by")
        if (
            not isinstance(registrations, list)
            or not registrations
            or not all(
                isinstance(entry, dict)
                and isinstance(entry.get("supertypes"), list)
                and entry["supertypes"]
                and all(isinstance(name, str) and name for name in entry["supertypes"])
                and all(isinstance(entry.get(key, ""), str) for key in optional)
                and isinstance(entry.get("by"), str)
                and entry["by"]
                for entry in registrations
            )
        ):
            raise CatalogError(
                f"{where}: `interface_registrations` must be a non-empty list of entries, each "
                "with `supertypes` (a non-empty list of type names), optional `annotation` and "
                f"`excluded_by` (annotation names) and a `by:` probe, got {registrations!r}"
            )


_INJECTIONS = ("exact_key", "candidates")
_NAMES_RECIPE = "names_recipe"
_EMPTY_RECIPES = ("parameter_type",)


def _check_names_recipe(raw: dict[str, Any], where: str) -> None:
    """`injection: names_recipe`'s keys (`_check_injection`): a misspelt one would leave every
    marked parameter filled by nothing, read as a parameter no call fills."""
    if "declaring_annotation" in raw:
        raise CatalogError(
            f"{where}: `injection: names_recipe` reads the recipe a call names; it declares no "
            "`declaring_annotation`"
        )
    calls = raw.get("recipe_calls")
    if not isinstance(calls, list) or not calls:
        raise CatalogError(f"{where}: `injection: names_recipe` needs a non-empty `recipe_calls`")
    for entry in calls:
        reference = entry.get("recipe_arg") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or set(entry) != {"owner", "method", "recipe_arg"}
            or not all(isinstance(entry[key], str) and entry[key] for key in ("owner", "method"))
            or not _is_argument_reference(reference)
        ):
            raise CatalogError(
                f"{where}: a `recipe_calls` entry is `{{owner, method, recipe_arg}}`, "
                f"`recipe_arg` a position, `{{keyword: name}}` or `{{arg: N, keyword: name}}`, "
                f"got {entry!r}"
            )
    if raw.get("empty_recipe", _EMPTY_RECIPES[0]) not in _EMPTY_RECIPES:
        raise CatalogError(
            f"{where}: `empty_recipe` is one of {list(_EMPTY_RECIPES)}, got {raw['empty_recipe']!r}"
        )


# Spring's rungs (D02 §1c): `candidates` weighs the candidates by them, `exact_key` reads none.
_LADDER_KEYS = ("qualifier_annotation", "name_attrs", "primary_annotation")


def _check_injection(raw: dict[str, Any], where: str) -> None:
    """Refuses a malformed recipe vocabulary of a bean model (spec 2026-11-05 di-recipe-hop
    §2c). The value walk reads every model, so a model that declares recipes must say how
    the container matches a parameter to one: `exact_key` (Dagger's qualifier and full type)
    or `candidates` (Spring's ladder, whose keys it then needs). A model with no
    `declaring_annotation` declares no recipe and says nothing about injection.

    `names_recipe` (plan 2026-11-08 N5) is the third: the recipe is the value a marker call is
    handed, so the model names those calls (`recipe_calls`: `{owner, method, recipe_arg}`,
    `recipe_arg` an argument reference) and, optionally, what a call handed none makes the
    recipe (`empty_recipe: parameter_type`), and declares no `declaring_annotation`."""
    if raw.get("injection") == _NAMES_RECIPE:
        _check_names_recipe(raw, where)
        return
    if "declaring_annotation" not in raw:
        for key in ("injection", "multibinding_annotations", "injecting_annotations"):
            if key in raw:
                raise CatalogError(
                    f"{where}: `{key}` needs the `declaring_annotation` that marks a recipe"
                )
        return
    injection = raw.get("injection")
    if injection not in _INJECTIONS:
        raise CatalogError(
            f"{where}: a model with a `declaring_annotation` declares how a parameter is "
            f"matched to a recipe; `injection` is `exact_key` or `candidates`, "
            f"got {injection!r}"
        )
    if injection == "candidates":
        for key in _LADDER_KEYS:
            value = raw.get(key)
            if key == "name_attrs":
                valid = isinstance(value, list) and all(isinstance(v, str) and v for v in value)
            else:
                valid = isinstance(value, str) and bool(value)
            if not valid:
                raise CatalogError(
                    f"{where}: `injection: candidates` weighs candidates by the ladder; "
                    f"`{key}` is missing or malformed, got {value!r}"
                )
    elif not raw.get("qualifier_meta_annotations"):
        # Without it no annotation is a qualifier, and every qualified recipe would match an
        # unqualified parameter: a false value for each.
        raise CatalogError(
            f"{where}: `injection: exact_key` compares qualifiers; `qualifier_meta_annotations` "
            "must name the annotations that make one"
        )
    for key in ("multibinding_annotations", "injecting_annotations"):
        if key not in raw:
            continue
        names = raw[key]
        if (
            not isinstance(names, list)
            or not names
            or not all(isinstance(name, str) and name for name in names)
        ):
            raise CatalogError(
                f"{where}: `{key}` must be a non-empty list of annotation names, got {names!r}"
            )
