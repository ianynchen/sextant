"""An `isinstance` test rules classes out of the value it reads (`guards[].classes`, D00 §5),
also where only the resolver knows the value's class. The role of a Java `instanceof`."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_A = (
    "class One:\n    def go(self):\n        return 1\n"
    "class Below(One):\n    def go(self):\n        return 1\n"
    "class Two:\n    def go(self):\n        return 2\n"
    "class Three:\n    def go(self):\n        return 3\n"
    "class Maker:\n    def make(self) -> One | Two:\n        return load()\n"
    "    def three(self) -> One | Two | Three:\n        return load()\n"
    "    def low(self) -> Below | Two:\n        return load()\n"
)
_ONE, _TWO, _THREE = "One#go", "Two#go", "Three#go"


def _runs(tmp_path: Path, body: str) -> set[str]:
    """What the last call of `go` in `app/b` runs."""
    use = "from app.a import One, Below, Two, Three, Maker\n" + body
    workspace = _resolved(tmp_path, {"a.py": _A, "b.py": use})
    sites = [
        site
        for site in workspace.query("call_sites")
        if "app/b#" in site["caller"] and site["name"] == "go"
    ]
    last = max(sites, key=lambda site: (site["caller"], site["ordinal"]))
    return {
        str(row["target"]).split("(")[0].removeprefix("app/a/")
        for row in workspace.query("call_edges")
        if (row["caller"], row["ordinal"]) == (last["caller"], last["ordinal"])
        and row["target"] is not None
    }


@pytest.mark.parametrize(
    ("body", "runs"),
    [
        # Past an arm that returns.
        (
            "def f(m):\n    x = m.make()\n    if isinstance(x, One):\n        return x\n    x.go()\n",
            {_TWO},
        ),
        # The `else` arm, and a test turned round.
        (
            "def f(m):\n    x = m.make()\n    if isinstance(x, One):\n        pass\n    else:\n        x.go()\n",
            {_TWO},
        ),
        ("def f(m):\n    x = m.make()\n    if not isinstance(x, One):\n        x.go()\n", {_TWO}),
        # Several classes, written both ways, and two tests one after the other.
        (
            "def f(m):\n    x = m.three()\n    if isinstance(x, (One, Two)):\n        return\n    x.go()\n",
            {_THREE},
        ),
        (
            "def f(m):\n    x = m.three()\n    if isinstance(x, One | Two):\n        return\n    x.go()\n",
            {_THREE},
        ),
        (
            (
                "def f(m):\n    x = m.three()\n    if isinstance(x, One):\n        return\n"
                "    if isinstance(x, Two):\n        return\n    x.go()\n"
            ),
            {_THREE},
        ),
        # A class below the tested one is ruled out with it; a class above it is not.
        (
            "def f(m):\n    x = m.low()\n    if isinstance(x, One):\n        return\n    x.go()\n",
            {_TWO},
        ),
        (
            "def f(m):\n    x = m.make()\n    if isinstance(x, Below):\n        return\n    x.go()\n",
            {_ONE, _TWO},
        ),
        # The test of another value, or one part of a test, says nothing.
        (
            "def f(m, y):\n    x = m.make()\n    if isinstance(y, One):\n        return\n    x.go()\n",
            {_ONE, _TWO},
        ),
        (
            (
                "def f(m, y):\n    x = m.make()\n    if isinstance(x, One) and y:\n"
                "        return\n    x.go()\n"
            ),
            {_ONE, _TWO},
        ),
        # A name written again after the test holds another value.
        (
            (
                "def f(m):\n    x = m.make()\n    if isinstance(x, One):\n        return\n"
                "    x = m.make()\n    x.go()\n"
            ),
            {_ONE, _TWO},
        ),
        # A value one arm of an `if` replaces.
        (
            "def f(m):\n    x = m.make()\n    if isinstance(x, One):\n        x = Three()\n    x.go()\n",
            {_TWO, _THREE},
        ),
        # A parameter whose callers give the class.
        (
            "def f(x):\n    if isinstance(x, One):\n        return\n    x.go()\ndef a():\n    f(One())\n    f(Two())\n",
            {_TWO},
        ),
    ],
)
def test_a_class_the_test_rules_out_is_not_called(tmp_path: Path, body: str, runs: set[str]):
    body = body.replace("def f(m", "def f(m: Maker")
    # `m` has a written type, `x` has none: only the resolver knows what `make` gives.
    assert _runs(tmp_path, body) == runs


def test_a_value_handed_on_past_the_test_keeps_what_the_test_ruled_out(tmp_path: Path):
    body = (
        "def f(m: Maker):\n    x = m.make()\n    if isinstance(x, One):\n        return\n    run(x)\n"
        "def run(y):\n    y.go()\n"
    )
    assert _runs(tmp_path, body) == {_TWO}


def test_a_value_returned_past_the_test_keeps_what_the_test_ruled_out(tmp_path: Path):
    body = (
        "def f(m: Maker):\n    x = m.make()\n    if isinstance(x, One):\n        return None\n"
        "    return x\n"
        "def run(m: Maker):\n    f(m).go()\n"
    )
    assert _runs(tmp_path, body) == {_TWO}


def test_a_class_object_is_no_object_of_the_class(tmp_path: Path):
    body = (
        "def f(x):\n    if isinstance(x, One):\n        return\n    x().go()\n"
        "def a():\n    f(One)\n    f(Two)\n"
    )
    assert _runs(tmp_path, body) == {_ONE, _TWO}


@pytest.mark.parametrize(
    ("body", "runs"),
    [
        # Handed on in the arm where the test is true: the value is one of the tested classes,
        # as a Java cast says after `instanceof`.
        (
            "def f(x):\n    if isinstance(x, Two):\n        run(x)\ndef run(y):\n    y.go()\n",
            {_TWO},
        ),
        (
            "def f(x):\n    if isinstance(x, (One, Two)):\n        run(x)\ndef run(y):\n    y.go()\n",
            {_ONE, _TWO},
        ),
        # The class a caller gives is kept where it is below the tested one, and nothing of
        # another class is.
        (
            (
                "def a():\n    f(Below())\n    f(Two())\n"
                "def f(x):\n    if isinstance(x, One):\n        run(x)\n"
                "def run(y):\n    y.go()\n"
            ),
            {"Below#go"},
        ),
        # Both arms of a conditional expression.
        ("def f(x):\n    y = x.next if isinstance(x, One) else Three()\n    y.go()\n", {_THREE}),
        ("def f(x):\n    y = x if isinstance(x, One) else Three()\n    y.go()\n", {_ONE, _THREE}),
        ("def f(x):\n    return x.go() if isinstance(x, One) else None\n", {_ONE}),
        (
            "def g(x):\n    if isinstance(x, One):\n        return x\ndef z(x):\n    g(x).go()\n",
            {_ONE},
        ),
    ],
)
def test_past_a_test_that_holds_the_value_is_of_a_tested_class(
    tmp_path: Path, body: str, runs: set[str]
):
    assert _runs(tmp_path, body) == runs


def test_a_field_written_again_after_the_test_is_not_what_the_test_read(tmp_path: Path):
    body = (
        "class Holder:\n    def __init__(self, a):\n        self.a = a\n"
        "    def f(self):\n        if isinstance(self.a, One):\n            self.a = Two()\n"
        "            run(self.a)\n"
        "def run(y):\n    y.go()\n"
    )
    assert _TWO in _runs(tmp_path, body)


@pytest.mark.parametrize(
    ("inner", "runs"),
    [
        ("x.go() if isinstance(x, One) else None", {_ONE}),
        ("None if isinstance(x, One) else x.go()", {_TWO}),
        ("None if isinstance(x, (One, Two)) else x.go()", set()),
    ],
)
def test_a_test_below_one_that_leaves_several_classes_rules_out_too(
    tmp_path: Path, inner: str, runs: set[str]
):
    body = f"def f(x):\n    if isinstance(x, (One, Two)):\n        return {inner}\n"
    assert _runs(tmp_path, body) == runs
