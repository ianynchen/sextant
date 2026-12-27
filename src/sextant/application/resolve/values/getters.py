"""Tells the classes on which a read of a name runs a getter from those that hold a value there.

    class Hub:
        @property
        def held(self): return One()
    class Low(Hub):
        held = Two()

A read of `held` on a `Hub` runs the getter, and on a `Low` it gives the `Two`: Python takes the
first class of the object's lookup order whose body writes the name. A type written for the name
(`held: One`) is what the author says the object holds there, so it counts as a write.
"""

from collections.abc import Iterator

from sextant.application.resolve.base.value_index import INIT, Code
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.rows import owner_and_name
from sextant.application.resolve.values.terms import CLASS_BODY
from sextant.domain.symbols import bare_descriptor
from sextant.domain.type_solving import CALLABLE_TYPES


class Getters:
    """A fold of `Code`."""

    def __init__(self, code: Code) -> None:
        self._dispatch = code.dispatch
        self._writes = code.writes
        self._declared = code.declared.declared_fields
        self._functions = {owner_and_name(one): one for one in _getters(code)}
        # Every function a call takes first: a decorator's, above all.
        self._taken = {
            owner_and_name(bare_descriptor(str(arguments[0].get("symbol"))))
            for site in code.calls.rows
            if (arguments := site.get("arguments")) and arguments[0].get("kind") == "lambda"
        }
        self._names = {name for _, name in self._functions}
        self._split: dict[tuple[str, frozenset[str]], tuple[tuple[str, ...], frozenset[str]]] = {}

    def hands_out(self, method: tuple[str, str]) -> bool:
        """Whether a read of the library method `method` (its class, its name) gives the function
        itself (`poll = device.poll`): no decorator above it may make it a value of another type."""
        return method not in self._taken

    def runs(self, method: str) -> bool:
        """Whether a read of the name of the project's `method` (bare) runs it."""
        return self._functions.get(owner_and_name(method)) == method

    def split(self, name: str, classes: frozenset[str]) -> tuple[tuple[str, ...], frozenset[str]]:
        """The getters a read of `name` runs on the objects of `classes`, and the classes whose
        objects hold a value there."""
        if self._dispatch is None or name not in self._names:
            return (), classes
        key = (name, classes)
        found = self._split.get(key)
        if found is None:
            run = {type_: self._run(type_, name) for type_ in sorted(classes)}
            found = self._split[key] = (
                tuple(dict.fromkeys(one for one in run.values() if one is not None)),
                frozenset(type_ for type_, one in run.items() if one is None),
            )
        return found

    def _run(self, type_: str, name: str) -> str | None:
        assert self._dispatch is not None
        for each in self._dispatch.order_through_headers(type_)[0]:
            getter = self._functions.get((each, name))
            if getter is not None:
                return getter
            field = f"{each}{name}."
            if field in self._declared:
                return None
            written = (
                *self._writes.constants.get(field, ()),
                *self._writes.produced.get(field, ()),
            )
            if any(by is not None and CLASS_BODY in by for by, _ in written):
                return None
        return None


def _getters(code: Code) -> Iterator[str]:
    """The functions a read of their name runs, bare: each one handed to the construction of a
    descriptor (`@property`, a project's own class with `__get__`) by the decorator above it. A
    descriptor whose `__get__` gives a callable (`staticmethod`) hands the function out instead."""
    types = code.fold(TypeReads)
    gives_a_value: dict[str, bool] = {}
    for site in code.calls.rows:
        arguments = site.get("arguments") or []
        if site["name"] != INIT or site["owner"] is None or not arguments:
            continue
        if arguments[0].get("kind") != "lambda":
            continue
        made = str(site["owner"])
        if made not in gives_a_value:
            descriptor = types.descriptor_of(made)
            gives = None if descriptor is None else descriptor[0]
            gives_a_value[made] = descriptor is not None and (
                gives is None or gives.get("symbol") not in CALLABLE_TYPES
            )
        if gives_a_value[made]:
            yield bare_descriptor(str(arguments[0].get("symbol")))
