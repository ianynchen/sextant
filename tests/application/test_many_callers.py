"""A parameter that many calls fill with objects of few classes: what it may be is those classes,
however many calls there are."""

from pathlib import Path

import pytest
from test_attribute_types import _owners

from sextant.application.resolve.values.terms import PATH_CAP

_HUB = "def take(x):\n    x.go()\n"


def _calls(made: list[str]) -> str:
    calls = "".join(f"def f{at}(given: {one}):\n    take(given)\n" for at, one in enumerate(made))
    return f"from app.a import One, Two\nfrom app.b import take\n{calls}"


@pytest.mark.parametrize(
    ("made", "expected"),
    [
        (["One"], (["app/a/One#"], {"resolved"})),
        (["One", "Two"], (["app/a/One#", "app/a/Two#"], {"narrowed"})),
    ],
)
def test_a_parameter_more_calls_fill_than_paths_are_kept(
    made: list[str], expected: tuple[list[str], set[str]], tmp_path: Path
) -> None:
    calls = _calls(made * (PATH_CAP + 1))
    caller = "app/b#take(sig_dd69782a)."
    assert _owners(tmp_path, _HUB, calls, "go", caller=caller) == expected


def test_one_caller_with_no_known_type_leaves_the_others_a_guess(tmp_path: Path) -> None:
    calls = _calls(["One"] * (PATH_CAP + 1)) + "def g(given):\n    take(given)\n"
    caller = "app/b#take(sig_dd69782a)."
    assert _owners(tmp_path, _HUB, calls, "go", caller=caller) == ([], {"unresolved"})


_EITHER = (
    "def pick(b, x, y):\n    z = x if b else y\n    return z\n"
    "def take(b, x, y):\n    pick(b, x, y).go()\n"
)


def _either(second: str) -> str:
    """Fewer callers than paths are kept; the two values of `z` together have more."""
    return "from app.b import take\nfrom app.a import One, Two\n" + "".join(
        f"def f{at}(b, one: One, other{second}):\n    take(b, one, other)\n"
        for at in range(PATH_CAP - 20)
    )


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        (": One", (["app/a/One#"], {"resolved"})),
        (": Two", (["app/a/One#", "app/a/Two#"], {"narrowed"})),
    ],
)
def test_two_values_whose_callers_are_too_many_only_together(
    second: str, expected: tuple[list[str], set[str]], tmp_path: Path
) -> None:
    """Every path is read: the same class on many of them is one answer."""
    caller = "app/b#take(sig_dd69782a)."
    assert _owners(tmp_path, _EITHER, _either(second), "go", caller=caller) == expected


def test_one_value_with_no_known_type_leaves_the_other_a_guess(tmp_path: Path) -> None:
    caller = "app/b#take(sig_dd69782a)."
    assert _owners(tmp_path, _EITHER, _either(""), "go", caller=caller) == ([], {"unresolved"})
