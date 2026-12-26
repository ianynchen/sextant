"""What a call or read gives, where a container holds one of several classes."""

from pathlib import Path

import pytest
from test_attribute_types import _ONE, _TWO, _owners

_USE = "from typing import Any\nfrom app.a import One, Two\n"


@pytest.mark.parametrize(
    ("params", "body"),
    [
        ("xs: list[One | Two]", "xs[0].go()"),
        ("xs: list[One | Two]", "for x in xs:\n        x.go()"),
        ("xs: list[One | Two]", "[x.go() for x in xs]"),
        ("xs: list[One | Two]", "x = xs[0]\n    x.go()"),
        ("xs: list[One | Two]", "xs.pop().go()"),
        ("d: dict[str, One | Two]", "d['a'].go()"),
        ("d: dict[str, One | Two]", "d.get('a').go()"),
        ("d: dict[str, One | Two]", "for x in d.values():\n        x.go()"),
        ("d: dict[str, list[One | Two]]", "d['a'][0].go()"),
        ("d: dict[str, One] | dict[str, Two]", "d['a'].go()"),
    ],
)
def test_an_item_of_one_of_two_classes_names_both(tmp_path: Path, params: str, body: str):
    use = f"{_USE}def f({params}):\n    {body}\n"
    assert _owners(tmp_path, "", use, "go") == ([_ONE, _TWO], {"narrowed"})


@pytest.mark.parametrize("body", ["xs[0].go()", "for x in xs:\n        x.go()"])
def test_a_union_with_any_gives_no_closed_answer(tmp_path: Path, body: str):
    use = f"{_USE}def f(xs: list[One | Any]):\n    {body}\n"
    assert not _owners(tmp_path, "", use, "go")[1] & {"resolved", "narrowed"}
