"""Reads the keys that say whether the value a marker call takes may be left out of a request,
which a `request_params` entry and `request_body` both write (plan 2026-11-08-python-fastapi-inbound
N3)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.values import argument_reference

# `annotated_default`'s one word: a marker written in `Annotated` takes the parameter's own
# default (FastAPI's `field_info.default = value`).
PARAMETER_DEFAULT = "parameter"


@dataclass(frozen=True)
class RequiredWhen:
    """`required_when`: the value is required where the argument `arg` is written as the static
    field `field`."""

    arg: Any
    # The field's symbol (D00 §5's `field` kind: `builtins.Ellipsis` is `...`).
    field: str


def check_requirement_keys(entry: Mapping[str, Any], where: str) -> None:
    """Refuses `required_when` and `annotated_default` in any form but their one:
    `required_when: {arg: <reference>, equals_field: <owner>.<name>}`, `annotated_default:
    parameter`."""
    when = entry.get("required_when")
    if when is not None and not (
        isinstance(when, dict)
        and set(when) == {"arg", "equals_field"}
        and argument_reference(when["arg"], spelled=False) is not None
        and isinstance(when["equals_field"], str)
        and "." in when["equals_field"]
    ):
        raise CatalogError(
            f"{where} `required_when` is `{{arg: <reference>, equals_field: <owner>.<name>}}`, "
            f"got {when!r}"
        )
    if "annotated_default" in entry and entry["annotated_default"] != PARAMETER_DEFAULT:
        raise CatalogError(
            f"{where} `annotated_default` is `{PARAMETER_DEFAULT}`, got "
            f"{entry['annotated_default']!r}"
        )


def required_when_of(entry: Mapping[str, Any]) -> RequiredWhen | None:
    """An entry's `required_when`, checked by `check_requirement_keys`, or None."""
    declared = entry.get("required_when")
    if declared is None:
        return None
    owner, _, name = declared["equals_field"].rpartition(".")
    return RequiredWhen(arg=declared["arg"], field=f"{catalog_symbol(owner)}{name}.")


def references_of(declared: Any) -> list[Any]:
    """A `*_arg` key's references: the list `default_arg` may be, else the one."""
    return list(declared) if isinstance(declared, list) else [declared]
