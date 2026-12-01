"""The path a class stands for (`class_path` and `class_label`, approved 2026-11-30): a
registration whose path argument is a class is served at a path built from the class's name
and the label of the unit that holds it. Names no framework: every type, field and package
name is the catalog's.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.domain.symbols import simple_name, without_type_marker

# The hole a path holds where no `class_label` entry answers.
UNREAD_LABEL = "<label>"

_ENTRY_KEYS = (
    frozenset({"nested_class", "field"}),
    frozenset({"supertype", "package_field", "field"}),
    frozenset({"package_before"}),
)


def class_label_rules(matches: Mapping[str, Any], source: object) -> tuple[dict[str, Any], ...]:
    """`matches.class_label`, checked: a list of `{nested_class, field}` (a field of a class
    written in the class), `{supertype, package_field, field}` (a field of the subclass of
    `supertype` whose `package_field` names the longest start of the class's module, or the
    last part of that name) and `{package_before}` (the last part of the package that holds
    the module of that name). The first entry that answers is the label."""
    entries = matches.get("class_label", [])
    if not (
        isinstance(entries, list)
        and all(
            isinstance(entry, dict)
            and frozenset(entry) in _ENTRY_KEYS
            and all(isinstance(value, str) and value for value in entry.values())
            for entry in entries
        )
    ):
        raise CatalogError(
            f"loading catalog {source}: `class_label` is a list of `{{nested_class, field}}`, "
            f"`{{supertype, package_field, field}}` and `{{package_before}}` entries, each "
            f"value a text (D02 §2's `fluent` style)"
        )
    return tuple(
        {**entry, "owners": catalog_symbols(entry["supertype"], f"{source}: class_label")}
        if "supertype" in entry
        else dict(entry)
        for entry in entries
    )


def class_path(
    type_: str,
    template: str,
    case: str | None,
    rules: Sequence[Mapping[str, Any]],
    constants: Mapping[str, Sequence[tuple[Any, Mapping[str, Any]]]],
    below: Mapping[str, Sequence[str]],
) -> tuple[str, bool]:
    """The path the class `type_` stands for, and whether its label was read. `below` gives,
    for each `supertype` a rule names, the types under it."""
    name = simple_name(type_)
    module = without_type_marker(type_).removesuffix(f"/{name}")
    name = name.rpartition("$")[2]
    label = _label(type_, module, rules, constants, below)
    text = template.replace("{name}", name.lower() if case == "lower" else name)
    return text.replace("{label}", UNREAD_LABEL if label is None else label), label is not None


def _label(
    type_: str,
    module: str,
    rules: Sequence[Mapping[str, Any]],
    constants: Mapping[str, Sequence[tuple[Any, Mapping[str, Any]]]],
    below: Mapping[str, Sequence[str]],
) -> str | None:
    for rule in rules:
        if "nested_class" in rule:
            field = f"{type_[:-1]}${rule['nested_class']}#{rule['field']}."
            if field in constants:
                return _text(constants, field)
        elif "package_field" in rule:
            best: tuple[str, str] | None = None
            for owner in rule["owners"]:
                for config in below.get(owner, ()):
                    package = _text(constants, f"{config}{rule['package_field']}.")
                    path = None if package is None else package.replace(".", "/")
                    if (
                        path is not None
                        and (module == path or module.startswith(path + "/"))
                        and (best is None or len(path) > len(best[0]))
                    ):
                        best = (path, config)
            if best is not None:
                field = f"{best[1]}{rule['field']}."
                if field in constants:
                    return _text(constants, field)
                return best[0].rpartition("/")[2]
        else:
            parts = module.split("/")
            if rule["package_before"] in parts[1:]:
                return parts[parts.index(rule["package_before"], 1) - 1]
    return None


def _text(
    constants: Mapping[str, Sequence[tuple[Any, Mapping[str, Any]]]], field: str
) -> str | None:
    """The one text every write of `field` gives; None where it has none or several."""
    values = {
        written.get("value") if written.get("kind") == "string" else None
        for _, written in constants.get(field, ())
    }
    (value,) = values if len(values) == 1 else (None,)
    return value if isinstance(value, str) else None
