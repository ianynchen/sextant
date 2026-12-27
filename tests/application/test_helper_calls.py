"""The functions of the language that hand back what they are given: `cast(list[One], x)`,
`next(x for x in xs)`, `list(reversed(xs))`, `getattr(hub, "one")` (design
2026-12-25-python-result-types, row 5). Each is read by its written signature; `getattr` by the
attribute its written name names."""

from pathlib import Path

import pytest
from test_attribute_types import _owners

_LIBRARY = """
from typing import Generic, TypeVar

T = TypeVar("T")

class One:
    n: int
    def go(self): ...

class Two:
    def go(self): ...

class Hub:
    one: One
    two: Two

class Turn(Generic[T]):
    def __next__(self) -> T: ...

class Shelf(Generic[T]):
    def __iter__(self) -> Turn[T]: ...
"""

_KNOWN = {
    "a cast to a list": ("x", "cast(list[One], x)[0].go()"),
    "a cast to a class written as a text": ("x", "cast('One', x).go()"),
    "a cast to a list written as a text": ("x", "cast('list[One]', x)[0].go()"),
    "the next of a generator expression": ("xs: list[One]", "next(x for x in xs).go()"),
    "the next, or None": ("xs: list[One]", "next((x for x in xs if x.n), None).go()"),
    "the next of an iterator": ("xs: list[One]", "next(iter(xs)).go()"),
    "the next of a dict's values": ("d: dict[str, One]", "next(iter(d.values())).go()"),
    "the next of a library's own iterator": ("s: Shelf[One]", "next(iter(s)).go()"),
    "the least, or None": ("xs: list[One]", "min(xs, key=lambda x: x.n, default=None).go()"),
    "a sorted list": ("xs: list[One]", "sorted(xs, key=lambda x: x.n)[0].go()"),
    "a list of a generator expression": ("xs: list[One]", "list(x for x in xs)[0].go()"),
    "a list of a dict's values": ("d: dict[str, One]", "list(d.values())[0].go()"),
    "a list with one unpacked": ("xs: list[One], o: One", "[*xs, o][0].go()"),
    "a filtered list": ("xs: list[One]", "list(filter(None, xs))[0].go()"),
    "a reversed list": ("xs: list[One]", "for x in reversed(xs):\n        x.go()"),
    "an attribute by its written name": ("h: Hub", "getattr(h, 'one').go()"),
    "an attribute by its written name, or None": ("h: Hub", "getattr(h, 'one', None).go()"),
}


def _use(signature: str, body: str, module: str) -> str:
    return (
        f"from typing import cast\nfrom {module} import Hub, One, Shelf, Two\n"
        f"def f({signature}):\n    {body}\n"
    )


@pytest.mark.parametrize("shape", _KNOWN)
def test_a_helper_gives_the_type_it_is_given(shape: str, tmp_path: Path) -> None:
    signature, body = _KNOWN[shape]
    caller = "app/c#f(sig_dd69782a)."
    found = _owners(
        tmp_path, "", _use(signature, body, "shelf"), "go", caller=caller, library=_LIBRARY
    )
    assert found == (["shelf/One#"], {"resolved"})


@pytest.mark.parametrize(
    "shape", [one for one in _KNOWN if one != "the next of a library's own iterator"]
)
def test_a_helper_gives_a_class_of_the_module(shape: str, tmp_path: Path) -> None:
    signature, body = _KNOWN[shape]
    caller = "app/c#f(sig_dd69782a)."
    found = _owners(tmp_path, _LIBRARY, _use(signature, body, "app.b"), "go", caller=caller)
    assert found == (["app/b/One#"], {"resolved"})


@pytest.mark.parametrize(
    ("signature", "body"),
    [
        ("h: Hub, name: str", "getattr(h, name).go()"),
        ("h: Hub", "getattr(h, 'absent', None).go()"),
        ("h: Hub", "getattr(h, 'one', Two()).go()"),
        ("x", "cast('Absent', x).go()"),
        ("xs", "next(iter(xs)).go()"),
        ("xs: list[One], ys", "[*xs, *ys][0].go()"),
    ],
)
def test_a_helper_given_no_known_type_gives_none(signature: str, body: str, tmp_path: Path) -> None:
    caller = "app/c#f(sig_dd69782a)."
    found = _owners(
        tmp_path, "", _use(signature, body, "shelf"), "go", caller=caller, library=_LIBRARY
    )
    assert found == ([], {"unresolved"})


def test_a_constructor_written_to_give_any_type_makes_the_class(tmp_path: Path) -> None:
    library = """
from typing import Any, Generic, TypeVar

T = TypeVar("T")

class Table(Generic[T]):
    def __new__(cls, *args: Any, **kw: Any) -> Any: ...
    def __init__(self, row: T) -> None: ...
    def first(self) -> T: ...
"""
    use = (
        "from shelf import Table\nfrom app.a import One\ndef f(x):\n    Table(One()).first().go()\n"
    )
    caller = "app/c#f(sig_dd69782a)."
    found = _owners(tmp_path, "", use, "go", caller=caller, library=library)
    assert found == (["app/a/One#"], {"resolved"})


_GETTER = """
from typing import Any, Callable, Generic, Self, TypeVar, overload

T = TypeVar("T")

class cached_property(Generic[T]):
    def __init__(self, wrapped: Callable[[Any], T]) -> None: ...
    @overload
    def __get__(self, inst: None, owner: type[object] | None = None) -> Self: ...
    @overload
    def __get__(self, inst: Any, owner: type[object] | None = None) -> T: ...
    def __get__(self, inst, owner=None): ...
"""


@pytest.mark.parametrize(
    ("decorator", "module"),
    [("property", "functools"), ("cached_property", "functools"), ("cached_property", "shelf")],
)
def test_a_property_read_on_the_class_is_not_what_its_getter_gives(
    decorator: str, module: str, tmp_path: Path
) -> None:
    classes = f"""
from {module} import cached_property

class Hub:
    @{decorator}
    def one(self) -> One:
        return self.absent()

class Big(Hub): ...
"""
    use = "from app.b import Big, Hub\ndef f(h: Hub):\n    {}.one.go()\n"
    caller = "app/c#f(sig_dd69782a)."
    for at, (held, expected) in enumerate(
        [
            ("h", (["app/a/One#"], {"resolved"})),
            ("Hub", ([], {"unresolved"})),
            ("Big", ([], {"unresolved"})),
        ]
    ):
        place = tmp_path / str(at)
        place.mkdir()
        found = _owners(place, classes, use.format(held), "go", caller=caller, library=_GETTER)
        assert found == expected
