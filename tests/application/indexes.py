"""A value index a test builds by hand, from the tables its walk reads and no others.

Its own module, for the reason `fixture_module.py` states."""

from collections.abc import Callable, Mapping
from typing import Any, get_origin, get_type_hints

from sextant.application.resolve.base.call_rules import JVM
from sextant.application.resolve.base.index_records import (
    CallEdges,
    CallSites,
    Declarations,
    FieldWrites,
    MethodReturns,
    Stated,
    ValueEdges,
)
from sextant.application.resolve.base.value_index import Code, ValueIndex

_EMPTY: Mapping[Any, Any] = {Mapping: {}, frozenset: frozenset(), tuple: ()}


# The fact queries the folds of the code ask. A derived table is no fact, and the workspace's
# own `once` refuses a fold that reads one.
_FACT_QUERIES = frozenset({"superclasses", "method_yields"})


class _NoFacts:
    """What a table asks a workspace for (`Code.fold`), and every fact query empty."""

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        if name not in _FACT_QUERIES:
            raise ValueError(f"not a query over facts: {name}")
        return []

    def once[T](self, build: Callable[[Any], T]) -> T:
        return build(self)


def index_of(**tables: Any) -> ValueIndex:
    """An index holding `tables`, each by its name in its record, and every other table empty
    rather than plausible: a table the test did not state has no business answering. A JVM
    module's, with no dispatch, over a workspace with no facts."""

    def record[T](kind: type[T]) -> T:
        empty = {name: _EMPTY[get_origin(hint)] for name, hint in get_type_hints(kind).items()}
        return kind(**{name: tables.pop(name, table) for name, table in empty.items()})

    code = Code(
        calls=record(CallSites),
        edges=record(ValueEdges),
        declared=record(Declarations),
        writes=record(FieldWrites),
        returned=record(MethodReturns),
        stated=record(Stated),
        dispatch=None,
        rules=JVM,
        workspace=_NoFacts(),  # type: ignore[arg-type]
    )
    index = ValueIndex(code, record(CallEdges))
    assert not tables, f"no record has the tables {sorted(tables)}"
    return index
