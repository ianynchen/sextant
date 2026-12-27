"""Reads the keys that say whether the value a marker call takes may be left out of a request,
which a `request_params` entry and `request_body` both write (plan 2026-11-08-python-fastapi-inbound
N3)."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.application.resolve.values import argument_reference


def check_condition(entry: Mapping[str, Any], key: str, where: str) -> None:
    """Refuses a condition `key` states in any form but `{arg: <reference>, equals: <value>}`
    (`argument_conditions.WrittenAs`)."""
    when = entry.get(key)
    if key in entry and not (
        isinstance(when, dict)
        and set(when) == {"arg", "equals"}
        and argument_reference(when["arg"], spelled=False) is not None
        and isinstance(when["equals"], str | int | float | bool)
    ):
        raise CatalogError(
            f"{where} `{key}` is `{{arg: <reference>, equals: <value>}}`, got {when!r}"
        )


def references_of(declared: Any) -> list[Any]:
    """A `*_arg` key's references: the list `default_arg` may be, else the one."""
    return list(declared) if isinstance(declared, list) else [declared]
