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
