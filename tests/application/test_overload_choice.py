"""A method written as `@overload`s gives what the overload the call's arguments fit writes."""

from pathlib import Path

import pytest
from test_attribute_types import _owners

_SHELF = (
    "from typing import Any, Generic, TypeVar, overload\nT = TypeVar('T')\n"
    "class One:\n    def go(self): ...\n"
    "class Two:\n    def go(self): ...\n"
    "class Below(One): ...\n"
    "class Query(Generic[T]):\n    def first(self) -> T:\n        return self.unknown()\n"
    "class Key(Generic[T]):\n    def __init__(self, name: str) -> None: ...\n"
    "class Session:\n"
    "    @overload\n    def query(self, k: type[T]) -> Query[T]: ...\n"
    "    @overload\n    def query(self, k: int, *more: int) -> Query[Any]: ...\n"
    "    def query(self, *k):\n        return self.unknown(k)\n"
    "class App:\n"
    "    @overload\n    def __getitem__(self, k: Key[T]) -> T: ...\n"
    "    @overload\n    def __getitem__(self, k: str) -> Any: ...\n"
    "    def __getitem__(self, k):\n        return self.unknown(k)\n"
    "class Pick:\n"
    "    @overload\n    def at(self, k: One) -> One: ...\n"
    "    @overload\n    def at(self, k: Two) -> Two: ...\n"
    "    @overload\n    def at(self, k: list[One]) -> Query[One]: ...\n"
    "    @overload\n    def at(self, k: float) -> Query[Two]: ...\n"
    "    def at(self, k):\n        return self.unknown(k)\n"
    "class Box(Generic[T]):\n"
    "    @overload\n    def get(self, k: str) -> T: ...\n"
    "    @overload\n    def get(self, k: int) -> list[T]: ...\n"
    "    def get(self, k):\n        return self.unknown(k)\n"
    "class Boxes(Box[One]): ...\n"
    "@overload\ndef make(k: type[T]) -> T: ...\n"
    "@overload\ndef make(k: str) -> Two: ...\n"
    "def make(k):\n    return unknown(k)\n"
)
_NAMES = "Any, App, Below, Box, Boxes, Key, One, Pick, Query, Session, Two, make"
_CHOICES = [
    ("s: Session", "s.query(One).first().go()", ["One"]),
    ("s: Session", "q = s.query(One)\n    q.first().go()", ["One"]),
    ("s: Session", "s.query(1).first().go()", []),
    ("a: App", "a[TKEY].go()", ["One"]),
    ("a: App, k: Key[One]", "a[k].go()", ["One"]),
    ("a: App", "a['x'].go()", []),
    ("p: Pick", "p.at(One()).go()", ["One"]),
    ("p: Pick", "p.at(Two()).go()", ["Two"]),
    ("p: Pick", "p.at(Below()).go()", ["One"]),
    ("p: Pick", "p.at([One()]).first().go()", ["One"]),
    ("p: Pick", "p.at([]).first().go()", ["One"]),
    ("p: Pick", "p.at(1).first().go()", ["Two"]),
    ("p: Pick, k: int", "p.at(k).first().go()", ["Two"]),
    ("p: Pick, k: One | Two", "p.at(k).go()", []),
    ("b: Box[One], k: str | None", "b.get(k).go()", ["One"]),
    ("p: Pick, k", "p.at(k).go()", []),
    ("p: Pick, k: Any", "p.at(k).go()", []),
    ("p: Pick, k: object", "p.at(k).go()", []),
    ("p: Pick, k: list", "p.at(k).first().go()", ["One"]),
    ("b: Box[One]", "b.get('a').go()", ["One"]),
    ("b: Box[One]", "b.get(0)[0].go()", ["One"]),
    ("b: Box", "b.get('a').go()", []),
    ("b: Boxes", "b.get('a').go()", ["One"]),
]


def _named(module: str, classes: list[str]) -> list[str]:
    return [f"{module}/{name}#" for name in classes]


def _use(module: str, params: str, body: str) -> str:
    return (
        f"from {module} import {_NAMES}\nTKEY: Key[One] = Key('k')\ndef f({params}):\n    {body}\n"
    )


@pytest.mark.parametrize(("params", "body", "classes"), _CHOICES)
def test_a_librarys_overload(tmp_path: Path, params: str, body: str, classes: list[str]):
    use = _use("shelf", params, body)
    assert _owners(tmp_path, "", use, "go", library=_SHELF)[0] == _named("shelf", classes)


@pytest.mark.parametrize(
    ("params", "body", "classes"),
    [
        *_CHOICES,
        ("", "make(One).go()", ["One"]),
        ("", "make('a').go()", ["Two"]),
        ("k", "make(k).go()", []),
    ],
)
def test_the_projects_own_overload(tmp_path: Path, params: str, body: str, classes: list[str]):
    use = _use("app.b", params, body)
    assert _owners(tmp_path, _SHELF, use, "go")[0] == _named("app/b", classes)


@pytest.mark.parametrize(
    ("params", "body", "classes"),
    [
        ("d: dict[str, list[One]]", "d.get('a', [])[0].go()", ["One"]),
        ("d: dict[str, list[One]]", "for x in d.get('a', []):\n        x.go()", ["One"]),
        ("d: dict[str, list[One]]", "for x in d.get('a', ()):\n        x.go()", ["One"]),
        ("d: dict[str, list[One]], k", "d.get(k, [])[0].go()", ["One"]),
        ("d: dict[str, list[One]]", "d.setdefault('a', [])[0].go()", ["One"]),
        ("d: dict[str, One], o: One", "d.get('a', o).go()", ["One"]),
        ("d: dict[str, One]", "d.get('a', One()).go()", ["One"]),
        ("d: dict[str, One]", "d.get('a', Two()).go()", ["One", "Two"]),
        ("d: dict[str, One]", "d.get('a', None).go()", ["One"]),
        ("d: dict[str, One]", "d.pop('a', None).go()", ["One"]),
        ("d: dict[str, One], o", "d.get('a', o).go()", []),
        ("d: dict", "d.get('a', One()).go()", []),
        ("d: dict[str, Any]", "d.get('a', One()).go()", []),
    ],
)
def test_a_dicts_default(tmp_path: Path, params: str, body: str, classes: list[str]):
    use = f"from typing import Any\nfrom app.a import One, Two\ndef f({params}):\n    {body}\n"
    assert _owners(tmp_path, "", use, "go")[0] == _named("app/a", classes)


def test_overloads_that_differ_in_what_self_is_written_as_give_no_answer(tmp_path: Path):
    hub = _SHELF.replace(
        "class Boxes(Box[One]): ...\n",
        "class Boxes(Box[One]):\n"
        "    @overload\n    def kept(self: Box[One]) -> One: ...\n"
        "    @overload\n    def kept(self: Box[Two]) -> Two: ...\n"
        "    def kept(self):\n        return self.unknown()\n",
    )
    use = _use("app.b", "b: Boxes", "b.kept().go()")
    assert _owners(tmp_path, hub, use, "go")[0] == []


def test_two_overloads_that_may_fit_and_give_two_classes_give_no_answer(tmp_path: Path):
    library = (
        "from typing import Protocol, overload\n"
        "class One:\n    def go(self): ...\nclass Two:\n    def go(self): ...\n"
        "class Runs(Protocol):\n    def run(self): ...\n"
        "class Item:\n    def run(self): ...\n"
        "class Pick:\n"
        "    @overload\n    def at(self, k: Runs) -> One: ...\n"
        "    @overload\n    def at(self, k: Item) -> Two: ...\n"
        "    def at(self, k):\n        return self.unknown(k)\n"
    )
    use = "from shelf import Item, Pick\ndef f(p: Pick):\n    p.at(Item()).go()\n"
    assert _owners(tmp_path, "", use, "go", library=library)[0] == []


@pytest.mark.parametrize(
    ("call", "classes"),
    [("h.pick(One())", ["One"]), ("h.pick(Two())", ["Two"]), ("h.pick(x)", ["One", "Two"])],
)
def test_the_chosen_overload_bounds_what_the_body_gives(
    tmp_path: Path, call: str, classes: list[str]
):
    hub = (
        "from typing import overload\n"
        "class Hub:\n    a: dict[str, One]\n    b: dict[str, Two]\n"
        "    @overload\n    def pick(self, k: One) -> One: ...\n"
        "    @overload\n    def pick(self, k: Two) -> Two: ...\n"
        "    def pick(self, k):\n"
        "        if isinstance(k, One):\n            return self.a['x']\n"
        "        return self.b['x']\n"
    )
    use = f"from app.a import One, Two\nfrom app.b import Hub\ndef f(h: Hub, x):\n    {call}.go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == _named("app/a", classes)


@pytest.mark.parametrize("module", ["shelf", "app.b"])
def test_an_overload_that_takes_a_protocol_is_not_out(tmp_path: Path, module: str):
    kinds = (
        "from typing import Protocol, overload\n"
        "class One:\n    def go(self): ...\nclass Two:\n    def go(self): ...\n"
        "class Runs(Protocol):\n    def run(self): ...\n"
        "class Item:\n    def run(self): ...\n"
        "class Pick:\n"
        "    @overload\n    def at(self, k: Runs) -> One: ...\n"
        "    @overload\n    def at(self, k: Two) -> Two: ...\n"
        "    def at(self, k):\n        return self.unknown(k)\n"
    )
    own = module == "app.b"
    use = f"from {module} import Item, Pick\ndef f(p: Pick):\n    p.at(Item()).go()\n"
    owners = _owners(tmp_path, kinds if own else "", use, "go", library=None if own else kinds)[0]
    assert owners == [f"{module.replace('.', '/')}/One#"]


_KEPT = """
from typing import Any, Callable, Generic, Self, TypeVar, overload
T = TypeVar('T')
class kept(Generic[T]):
    def __init__(self, wrapped: Callable[[Any], T]) -> None:
        self.wrapped = wrapped
    @overload
    def __get__(self, inst: None, owner: type | None = None) -> Self: ...
    @overload
    def __get__(self, inst: object, owner: type | None = None) -> T: ...
    def __get__(self, inst: Any, owner: type | None = None) -> T | Self:
        return self.wrapped(inst)
"""


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize(
    ("body", "owners"),
    [("h.one.go()", ["app/a/One#"]), ("h.many[0].go()", ["app/a/Two#"])],
)
def test_a_function_a_descriptor_wraps_is_read_as_the_overload_for_an_object(
    tmp_path: Path, own: bool, body: str, owners: list[str]
):
    hub = (
        "class Hub:\n    @kept\n    def one(self) -> One:\n        return self.unknown()\n"
        "    @kept\n    def many(self) -> list[Two]:\n        return self.unknown()\n"
    )
    hub = (_KEPT if own else "from shelf import kept\n") + hub
    use = f"from app.b import Hub\ndef f(h: Hub):\n    {body}\n"
    assert _owners(tmp_path, hub, use, "go", library=None if own else _KEPT)[0] == owners


_LINK = """
from typing import Any, Self, overload
class One:
    def go(self): ...
class Link:
    @overload
    def __get__(self, inst: None, owner: type) -> Self: ...
    @overload
    def __get__(self, inst: object, owner: type) -> One: ...
    def __get__(self, inst: Any, owner: type) -> One | Self:
        return self.unknown(inst)
    def go(self): ...
class Model:
    link: Link
    @property
    def itself(self) -> Link:
        return self.unknown()
"""


@pytest.mark.parametrize(("name", "owner"), [("link", "shelf/One#"), ("itself", "shelf/Link#")])
def test_a_library_attribute_written_as_a_descriptor_gives_what_it_gives_an_object(
    tmp_path: Path, name: str, owner: str
):
    use = f"from shelf import Model\ndef f(m: Model):\n    m.{name}.go()\n"
    assert _owners(tmp_path, "", use, "go", library=_LINK)[0] == [owner]


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        # Text is no index of a text or a list: only the item of the `dict` is left, and its type,
        # which names itself, is not read.
        ("load(k)['a']", []),
        ("load(k)['a']['b']", []),
        ("load(k)[0]", ["str"]),
        ("load(k)[0][1]", ["str"]),
        ("load(k)[k]", ["str"]),
        ("load(k)[1:2]", ["str"]),
    ],
)
def test_a_call_no_overload_accepts_gives_nothing(tmp_path: Path, read: str, expected: list[str]):
    hub = "type J = dict[str, J] | list[J] | str\ndef load(k) -> J:\n    return unknown(k)\n"
    use = f"from app.b import load\ndef f(k):\n    held = {read}\n    held.upper()\n"
    assert _owners(tmp_path, hub, use, "upper")[0] == _named("builtins", expected)


_TAKES = (
    "from typing import overload\nclass One:\n    def go(self): ...\nclass Two: ...\n"
    "class Pick:\n    def one(self, k: str) -> One: ...\n"
    "    @overload\n    def at(self, k: str) -> One: ...\n"
    "    @overload\n    def at(self, k: int) -> One: ...\n"
)


@pytest.mark.parametrize(
    ("call", "expected"),
    [("p.at(k)", ["One"]), ("p.at(1)", ["One"]), ("p.at(None)", []), ("p.one(1)", ["One"])],
)
def test_only_a_literal_no_overload_accepts_refuses_the_call(
    tmp_path: Path, call: str, expected: list[str]
):
    # A type the code writes for a value (`k: Two`) may be wrong where nothing checked it against
    # the library's parameter: the library still gives what it is written to give.
    use = f"from shelf import Pick, Two\ndef f(p: Pick, k: Two):\n    {call}.go()\n"
    assert _owners(tmp_path, "", use, "go", library=_TAKES)[0] == _named("shelf", expected)


def test_a_builtin_a_module_class_extends_refuses_a_text_key_too(tmp_path: Path):
    hub = (
        "class Name(str):\n    def go(self): ...\n"
        "type J = dict[str, J] | list[J] | str\ndef load(k) -> J:\n    return unknown(k)\n"
    )
    use = "from app.b import load\ndef f(k):\n    load(k)['a'].upper()\n"
    assert _owners(tmp_path, hub, use, "upper")[0] == []
