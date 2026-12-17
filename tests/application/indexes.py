"""A value index a test builds by hand, from the tables its walk reads and no others.

Its own module, for the reason `fixture_module.py` states."""

import dataclasses
from typing import Any, get_origin, get_type_hints

from sextant.application.resolve.base.value_index import ValueIndex


def index_of(**tables: Any) -> ValueIndex:
    """An index holding `tables`, each by its name in its record, and every other table empty
    rather than plausible: a table the test did not state has no business answering."""

    def filled(kind: Any) -> Any:
        hints = get_type_hints(kind)
        return kind(
            **{
                field.name: filled(hints[field.name])
                if dataclasses.is_dataclass(hints[field.name])
                else tables.pop(field.name, _EMPTY.get(get_origin(hints[field.name]), {}))
                for field in dataclasses.fields(kind)
                if field.init
                and field.default is dataclasses.MISSING
                and field.default_factory is dataclasses.MISSING
            }
        )

    index: ValueIndex = filled(ValueIndex)
    assert not tables, f"no such table: {sorted(tables)}"
    return index


_EMPTY: dict[Any, Any] = {frozenset: frozenset(), tuple: ()}
