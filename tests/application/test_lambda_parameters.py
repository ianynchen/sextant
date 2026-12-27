"""A `lambda` writes no type for its parameters. The type of the place that takes it does
(`Callable[[One], str]`)."""

from pathlib import Path

import pytest
from test_attribute_types import _ONE, _TWO, _owners

_IN_F = "app/c#lambda$f$0(sig_dd69782a)."
_IN_MODULE = "app/c#lambda$static$0(sig_dd69782a)."
_HEAD = "from collections.abc import Callable\nfrom app.a import One, Two\n"
_DESC = (
    "from collections.abc import Callable\nfrom dataclasses import dataclass\n"
    "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
    "Shown = Callable[[One], str]\n"
    "@dataclass(frozen=True, kw_only=True)\nclass Desc:\n"
    "    plain: Callable[[One], str]\n    maybe: Callable[[One], str] | None = None\n"
    "    pair: Callable[[Two, One], str]\n    named: Shown\n    loose: Callable[..., str]\n"
    "    result: Callable[[One], 'Missing']\n"
    "@dataclass\nclass Low(Desc):\n    other: int = 0\n"
    "@dataclass\nclass Of(Generic[T]):\n    of: Callable[[T], str]\n"
    "@dataclass\nclass OfOne(Of[One]):\n    pass\n"
    "class Own:\n"
    "    def __init__(self, a: int, own: Callable[[One], str]):\n        self.own = own\n"
    "    def take(self, taken: Callable[[One], str]): ...\n"
    "def run(done: Callable[[One], str], n: int = 0): ...\n"
    "def each(xs: list[T], done: Callable[[T], str]): ...\n"
)


@pytest.mark.parametrize(
    "written",
    [
        "Desc(plain=lambda d: d.go())",
        "Desc(maybe=lambda d: d.go())",
        "Desc(pair=lambda t, d: d.go())",
        "Desc(named=lambda d: d.go())",
        "Desc(result=lambda d: d.go())",
        "Desc(plain=(lambda d: d.go()) if 1 else None)",
        "Desc(plain=lambda d, k=1: d.go())",
        "Low(plain=lambda d: d.go())",
        "OfOne(of=lambda d: d.go())",
        "Of[One](of=lambda d: d.go())",
        "Own(1, lambda d: d.go())",
        "Own(1, own=lambda d: d.go())",
        "o.take(lambda d: d.go())",
        "run(lambda d: d.go())",
        "run(n=1, done=lambda d: d.go())",
        "each(xs, lambda d: d.go())",
        "each(done=lambda d: d.go(), xs=xs)",
        "sorted(xs, key=lambda d: d.go())",
        "xs.sort(key=lambda d: d.go())",
        "max(xs, key=lambda d: d.go())",
        "map(lambda d: d.go(), xs)",
        "filter(lambda d: d.go(), xs)",
    ],
)
def test_a_lambda_takes_the_types_its_place_is_written_with(tmp_path: Path, written: str):
    use = (
        "from app.a import One, Two\nfrom app.b import Desc, Low, Of, OfOne, Own, each, run\n"
        f"def f(xs: list[One], o: Own):\n    {written}\n"
    )
    assert _owners(tmp_path, _DESC, use, "go", _IN_F) == ([_ONE], {"resolved"})


@pytest.mark.parametrize(
    "written",
    [
        "Desc(plain=lambda d: d.go())",
        "OfOne(of=lambda d: d.go())",
        "Own(1, lambda d: d.go())",
        "run(lambda d: d.go())",
        "each(xs, lambda d: d.go())",
    ],
)
def test_a_place_of_the_same_file(tmp_path: Path, written: str):
    use = f"from app.a import One, Two\n{_DESC}def f(xs: list[One], o: Own):\n    {written}\n"
    assert _owners(tmp_path, "", use, "go", _IN_F) == ([_ONE], {"resolved"})


@pytest.mark.parametrize(
    "written",
    [
        "X: Callable[[One], str] = lambda d: d.go()",
        "X: dict[str, Callable[[One], str]] = {'a': lambda d: d.go()}",
        "X: tuple[Callable[[One], str], ...] = (lambda d: d.go(),)",
        "X: list[Callable[[One], str]] = [lambda d: d.go()]",
        "X: tuple[int, Callable[[One], str]] = (1, lambda d: d.go())",
        "X: tuple[Of[One], ...] = (Of(of=lambda d: d.go()),)",
        "X: dict[str, list[Of[One]]] = {'a': [Of(of=lambda d: d.go())]}",
        "class C:\n    x: Callable[[One], str] = lambda d: d.go()",
    ],
)
def test_a_name_written_with_the_type(tmp_path: Path, written: str):
    caller = _IN_MODULE.replace("app/c#", "app/c/C#") if "class" in written else _IN_MODULE
    use = f"{_HEAD}from app.b import Of\n{written}\n"
    assert _owners(tmp_path, _DESC, use, "go", caller) == ([_ONE], {"resolved"})


@pytest.mark.parametrize(
    "written",
    [
        "def f() -> Callable[[One], str]:\n    return lambda d: d.go()",
        "def f():\n    x: Callable[[One], str] = lambda d: d.go()",
    ],
)
def test_a_function_that_makes_one(tmp_path: Path, written: str):
    use = f"{_HEAD}{written}\n"
    assert _owners(tmp_path, "", use, "go", _IN_F) == ([_ONE], {"resolved"})


def test_a_default_of_a_parameter(tmp_path: Path):
    use = f"{_HEAD}def f(x: Callable[[One], str] = lambda d: d.go()): ...\n"
    assert _owners(tmp_path, "", use, "go", _IN_MODULE) == ([_ONE], {"resolved"})


@pytest.mark.parametrize(
    "written",
    [
        "Desc(loose=lambda d: d.go())",
        "Of(of=lambda d: d.go())",
        "Desc(plain=lambda a, b: b.go())",
        "Desc(absent=lambda d: d.go())",
        "Desc(plain=lambda *d: d.go())",
        "g(lambda d: d.go())",
    ],
)
def test_a_place_that_states_no_type_gives_none(tmp_path: Path, written: str):
    use = f"from app.b import Desc, Of\ndef f(g):\n    {written}\n"
    assert _owners(tmp_path, _DESC, use, "go", _IN_F)[0] == []


def test_two_parameters_keep_their_order(tmp_path: Path):
    use = "from app.b import Desc\ndef f():\n    Desc(pair=lambda t, d: t.go())\n"
    assert _owners(tmp_path, _DESC, use, "go", _IN_F) == ([_TWO], {"resolved"})


def test_a_library_class_states_the_type(tmp_path: Path):
    library = (
        "from collections.abc import Callable\nclass One:\n    def go(self): ...\n"
        "class Box:\n    def __init__(self, on: Callable[[One], str]): ...\n"
        "    def each(self, on: Callable[[One], str]): ...\n"
    )
    for written in ("Box(lambda d: d.go())", "b.each(on=lambda d: d.go())"):
        use = f"from shelf import Box\ndef f(b: Box):\n    {written}\n"
        folder = tmp_path / str(len(written))
        folder.mkdir()
        assert _owners(folder, "", use, "go", _IN_F, library=library)[0] == ["shelf/One#"]


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("dict[str, Callable[[T], One]]", "x['a'](1).go()"),
        ("Callable[[T], One]", "x(1).go()"),
        ("Callable[[Two, T], One]", "x(1, 2).go()"),
        ("Callable[[], One]", "x().go()"),
        ("Callable[..., One]", "x().go()"),
    ],
)
def test_what_a_callable_gives_is_still_read(tmp_path: Path, written: str, read: str):
    """The result stays the last type, also where nothing fills a parameter's type variable."""
    use = f"{_HEAD}from typing import TypeVar\nT = TypeVar('T')\ndef f(x: {written}):\n    {read}\n"
    assert _owners(tmp_path, "", use, "go")[0] == [_ONE]


def test_a_second_name_fills_its_variables_in_the_order_written(tmp_path: Path):
    hub = (
        "from collections.abc import Callable\nfrom typing import TypeVar\n"
        "T = TypeVar('T')\nR = TypeVar('R')\nMade = Callable[[T], R]\n"
    )
    use = "from app.b import *\nfrom app.a import One, Two\nfrom app.b import Made\n"
    use += "def f(x: Made[Two, One]):\n    x(1).go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_ONE]
