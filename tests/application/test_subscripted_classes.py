"""`Of[One](...)` constructs `Of`, as `Of(...)` does (ruling R37): the type arguments say what its
parameters are, never which constructor runs. The role of a Java `new Of<One>(...)`."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_A = (
    "from dataclasses import dataclass\nfrom enum import Enum\nfrom typing import Generic, TypeVar\n"
    "T = TypeVar('T')\n"
    "class One:\n    def go(self): ...\n"
    "@dataclass\nclass Of(Generic[T]):\n    held: T\n"
    "class New[S]:\n    kept: S\n"
    "class Own(Generic[T]):\n    def __init__(self, x: T): ...\n    def one(self) -> T:\n        return unknown()\n"
    "class Low(Own[T]): ...\n"
    "class Color(Enum):\n    RED = One\n"
)


def _targets(tmp_path: Path, use: str, *, same_file: bool = False) -> list[str]:
    files = (
        {"a.py": _A + use, "b.py": ""}
        if same_file
        else {"a.py": _A, "b.py": "from app.a import One, Of, New, Own, Low, Color\n" + use}
    )
    module = "app/a#f(" if same_file else "app/b#f("
    return [
        str(row["target"]).split("(")[0]
        for row in sorted(
            _resolved(tmp_path, files).query("call_edges"), key=lambda r: r["ordinal"]
        )
        if module in row["caller"]
    ]


@pytest.mark.parametrize("same_file", [False, True])
@pytest.mark.parametrize(
    ("written", "runs"),
    [
        ("Of[One](One())", "app/a/Of#<init>"),
        ("New[One]()", "app/a/New#<init>"),
        ("Own[One](One())", "app/a/Own#<init>"),
        ("Low[One](One())", "app/a/Own#<init>"),  # the constructor it inherits
    ],
)
def test_a_class_given_its_type_arguments_is_constructed(
    tmp_path: Path, written: str, runs: str, same_file: bool
):
    found = _targets(tmp_path, f"def f():\n    {written}\n", same_file=same_file)
    assert found[-1] == runs
    assert found[0] == f"app/a/{written.split('[')[0]}#__class_getitem__"


@pytest.mark.parametrize("same_file", [False, True])
@pytest.mark.parametrize(
    "written",
    [
        "Of[One](x).held.go()",
        "Own[One](x).one().go()",
        "Low[One](x).one().go()",
        "Own[Own[One]](x).one().one().go()",
        "Own[list[One]](x).one().pop().go()",
        "y = Own[One](x)\n    y.one().go()",
        "made().one().go()",
        "Holder().rows.one().go()",
    ],
)
def test_the_object_keeps_the_type_arguments(tmp_path: Path, written: str, same_file: bool):
    use = (
        "def made():\n    return Own[One](1)\n"
        "class Holder:\n    @property\n    def rows(self):\n        return Own[One](1)\n"
        f"def f(x):\n    {written}\n"
    )
    assert _targets(tmp_path, use, same_file=same_file)[-1] == "app/a/One#go"


def test_an_argument_that_names_no_class_gives_no_answer(tmp_path: Path):
    use = "def f(x):\n    Own[x](x).one().go()\n"
    assert _targets(tmp_path, use)[-1] == "None"


def test_the_object_of_a_library_class(tmp_path: Path):
    use = "def f():\n    list[One]().append(1)\n"
    assert _targets(tmp_path, use)[-1] == "builtins/list#append"


def test_an_item_of_an_enum_is_no_construction(tmp_path: Path):
    assert "app/a/Color#<init>" not in _targets(tmp_path, "def f():\n    Color['RED']()\n")


def test_a_class_handed_on_with_no_written_constructor(tmp_path: Path):
    """As `Of(x)` is: the constructor is the class's own, though no code writes it."""
    use = "def f(make):\n    make(1)\ndef g():\n    f(Of)\n    f(New)\n"
    assert set(_targets(tmp_path, use)) == {"app/a/Of#<init>", "app/a/New#<init>"}
