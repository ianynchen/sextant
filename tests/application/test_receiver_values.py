"""The object before the dot is one of several values (`receiver_value`, D00 §5): the call runs
the method of each class it can be. The role of a Java `(c ? a : b).go()`."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_A = (
    "class Base:\n    def go(self):\n        return 1\n"
    "class One:\n    def go(self):\n        return 1\n"
    "    def next(self):\n        return Two()\n"
    "class Two:\n    def go(self):\n        return 2\n"
    "class Three:\n    def go(self):\n        return 3\n"
    "class Box:\n    def __init__(self, d: dict[str, One]):\n        self.d = d\n"
    "    def find(self, name):\n        return self.d[name]\n"
    "def one():\n    return One()\n"
    "def two():\n    return Two()\n"
)


def _runs(tmp_path: Path, body: str, name: str = "go") -> tuple[set[str], set[str]]:
    """What the last call `name` in `f` runs, and the resolutions of its rows."""
    use = "from app.a import Base, One, Two, Three, Box, one, two\n" + body
    workspace = _resolved(tmp_path, {"a.py": _A, "b.py": use})
    sites = [
        site
        for site in workspace.query("call_sites")
        if "app/b#f(" in site["caller"] and site["name"] == name
    ]
    last = max(sites, key=lambda site: site["ordinal"])
    rows = [
        row
        for row in workspace.query("call_edges")
        if row["caller"] == last["caller"] and row["ordinal"] == last["ordinal"]
    ]
    return (
        {str(row["target"]).split("(")[0].removeprefix("app/a/") for row in rows},
        {row["resolution"] for row in rows},
    )


_ONE, _TWO, _THREE = "One#go", "Two#go", "Three#go"


@pytest.mark.parametrize(
    ("body", "runs"),
    [
        ("def f(b):\n    x = one() if b else two()\n    x.go()\n", {_ONE, _TWO}),
        ("def f(b):\n    x = one() if b else Two()\n    x.go()\n", {_ONE, _TWO}),
        ("def f(b):\n    x = One() if b else Two()\n    x.go()\n", {_ONE, _TWO}),
        ("def f(b):\n    (one() if b else two()).go()\n", {_ONE, _TWO}),
        (
            "def f(b):\n    if b:\n        x = one()\n    else:\n        x = two()\n    x.go()\n",
            {_ONE, _TWO},
        ),
        (
            (
                "def f(b, c):\n    x = one()\n    if b:\n        x = two()\n"
                "    elif c:\n        x = Three()\n    x.go()\n"
            ),
            {_ONE, _TWO, _THREE},
        ),
        ("def f(b: Box, c):\n    x = b.find('a') if c else Two()\n    x.go()\n", {_ONE, _TWO}),
        (
            "def f(b):\n    try:\n        x = one()\n    except ValueError:\n        x = two()\n    x.go()\n",
            {_ONE, _TWO},
        ),
        (
            "def f(b):\n    x = one()\n    for i in b:\n        x = two()\n    x.go()\n",
            {_ONE, _TWO},
        ),
        (
            "def f(b):\n    x = one()\n    try:\n        x = x.next()\n    except ValueError:\n        pass\n    x.go()\n",
            {_ONE, _TWO},
        ),
    ],
)
def test_each_value_runs_its_own_method(tmp_path: Path, body: str, runs: set[str]):
    assert _runs(tmp_path, body) == (runs, {"narrowed"})


@pytest.mark.parametrize(
    "body",
    [
        "def f(d: dict[str, One], b):\n    x = d['a'] if b else None\n    x.go()\n",
        "def f(d: dict[str, One], b):\n    x = None\n    if b:\n        x = d['a']\n    x.go()\n",
        "def f(d: dict[str, One], b):\n    x = d['a'] if b else d['b']\n    x.go()\n",
        "def f(d: dict[str, One]):\n    x = d.get('b') or One()\n    x.go()\n",
        "def f(b):\n    x = b and one()\n    x.go()\n",
        "def f(b):\n    if (x := one() if b else None):\n        x.go()\n",
    ],
)
def test_one_class_beside_none(tmp_path: Path, body: str):
    assert _runs(tmp_path, body)[0] == {_ONE}


def test_a_value_not_known_stays_open(tmp_path: Path):
    """One known class beside a value nothing says: never `One` alone as the whole answer."""
    body = "def f(b, unknown):\n    x = one() if b else unknown()\n    x.go()\n"
    assert _runs(tmp_path, body)[1] != {"resolved"}


def test_one_of_two_classes_is_constructed(tmp_path: Path):
    body = "def f(b):\n    make = One if b else Two\n    make()\n"
    assert _runs(tmp_path, body, "__call__")[0] == {"One#<init>", "Two#<init>"}


def test_one_of_two_functions_is_called(tmp_path: Path):
    body = "def f(b):\n    make = one if b else two\n    make()\n    make().go()\n"
    assert _runs(tmp_path, body)[0] == {_ONE, _TWO}


def test_the_test_in_the_body_chooses_the_value(tmp_path: Path):
    """The caller passes `True`: only the first arm holds on its path."""
    body = "def f(b):\n    x = one() if b else two()\n    x.go()\ndef g():\n    f(True)\n"
    assert _runs(tmp_path, body)[0] == {_ONE}


def test_a_value_a_loop_makes_from_itself_stays_open(tmp_path: Path):
    """`x` in the loop is what the last turn made: not read, so the answer is not closed."""
    body = "def f(b):\n    x = one()\n    while b:\n        x = x.next()\n    x.go()\n"
    assert _runs(tmp_path, body) == ({_ONE}, {"partial"})


def test_what_a_method_of_each_value_gives(tmp_path: Path):
    body = "def f(b):\n    x = one() if b else two()\n    x.next().go()\n"
    assert _TWO in _runs(tmp_path, body)[0]
