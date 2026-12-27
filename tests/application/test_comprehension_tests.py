"""An `isinstance` test in a comprehension's `if` tells the class of what it lets past, as
the `if` of a loop does (OI-649)."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_CLASSES = """\
class One:
    def go(self): ...
class Two:
    def go(self): ...
"""


def _targets(tmp_path: Path, body: str) -> set[tuple[str, str]]:
    """The class and the certainty of each target of the one call `go` in `f`."""
    workspace = _resolved(tmp_path, {"a.py": _CLASSES + body})
    (site,) = [
        (row["caller"], row["ordinal"])
        for row in workspace.query("call_sites")
        if row["name"] == "go"
    ]
    found = {
        (str(edge["target"]).partition("#")[0], edge["resolution"])
        for edge in workspace.query("call_edges")
        if (edge["caller"], edge["ordinal"]) == site
    }
    workspace.close()
    return found


@pytest.mark.parametrize(
    "body",
    [
        "def f(xs):\n    return [x.go() for x in xs if isinstance(x, One)]\n",
        "def f(xs: list[One | Two]):\n    return [x.go() for x in xs if isinstance(x, One)]\n",
        "def f(xs: list[One | Two]):\n    return {x.go() for x in xs if not isinstance(x, Two)}\n",
        "def f(xs):\n    return any(x.go() for x in xs if isinstance(x, One))\n",
        "def f(xs, b):\n    return {x.go(): x for x in xs if isinstance(x, One) and b}\n",
        "def f(xs):\n    return [x for x in xs if isinstance(x, One) if x.go()]\n",
        "def f(xs):\n    return [y for x in xs if isinstance(x, One) for y in x.go()]\n",
        "def f(xs):\n    for x in [x for x in xs if isinstance(x, One)]:\n        x.go()\n",
    ],
)
def test_what_a_comprehensions_test_lets_past_is_the_class_it_names(tmp_path: Path, body: str):
    assert _targets(tmp_path, body) == {("app/a/One", "resolved")}


def test_a_comprehensions_test_says_nothing_past_the_comprehension(tmp_path: Path):
    """`x` is the function's own again after it, whatever the comprehension tested."""
    body = (
        "def f(x: One | Two, xs):\n"
        "    ys = [x for x in xs if isinstance(x, One)]\n"
        "    ys += [y for y in xs if isinstance(x, One)]\n"
        "    x.go()\n"
    )

    assert _targets(tmp_path, body) == {("app/a/One", "narrowed"), ("app/a/Two", "narrowed")}


def test_an_attribute_a_comprehension_tests_is_its_own_again_after_it(tmp_path: Path):
    body = (
        "class K:\n"
        "    def __init__(self, s: One | Two):\n"
        "        self.s = s\n"
        "    def f(self, xs):\n"
        "        ys = [y for y in xs if isinstance(self.s, One)]\n"
        "        self.s.go()\n"
    )

    assert _targets(tmp_path, body) == {("app/a/One", "narrowed"), ("app/a/Two", "narrowed")}
