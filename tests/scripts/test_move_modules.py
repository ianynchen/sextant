"""The tool that moves modules of `resolve/` into its packages (SEXTANT-603, part 1): it moves
the file and rewrites each reference to it. A form it does not know leaves a monkeypatch, a
guard or a comment that names a file which is gone, so each form is pinned here.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "move_modules.py"
_spec = importlib.util.spec_from_file_location("move_modules", _SCRIPT)
assert _spec is not None and _spec.loader is not None
move_modules = importlib.util.module_from_spec(_spec)
sys.modules["move_modules"] = move_modules
_spec.loader.exec_module(move_modules)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with `resolve/one.py`, `resolve/two.py` and `resolve/one_more.py`."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("one", "two", "one_more"):
        _write(tmp_path, f"src/sextant/application/resolve/{name}.py", "x = 1\n")
    _write(tmp_path, "src/sextant/application/resolve/base/__init__.py", "")
    return tmp_path


def _write(repo: Path, name: str, text: str) -> Path:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", name], check=True)
    return path


def test_the_file_moves_and_each_form_of_a_reference_is_rewritten(repo):
    forms = {
        "from sextant.application.resolve.one import x\n": (
            "from sextant.application.resolve.base.one import x\n"
        ),
        'patch("sextant.application.resolve.one.x")\n': (
            'patch("sextant.application.resolve.base.one.x")\n'
        ),
        "# `resolve/one.py:12` and src/sextant/application/resolve/one.py\n": (
            "# `resolve/base/one.py:12` and src/sextant/application/resolve/base/one.py\n"
        ),
        'SRC / "application" / "resolve" / "one.py"\n': (
            'SRC / "application" / "resolve" / "base" / "one.py"\n'
        ),
        "from sextant.application.resolve import one\n": (
            "from sextant.application.resolve.base import one\n"
        ),
    }
    reader = _write(repo, "tests/test_reader.py", "".join(forms))

    move_modules.move(repo, "base", ["one"])

    assert reader.read_text() == "".join(forms.values())
    assert (repo / "src/sextant/application/resolve/base/one.py").read_text() == "x = 1\n"
    assert not (repo / "src/sextant/application/resolve/one.py").exists()


def test_an_import_of_modules_that_part_is_split(repo):
    reader = _write(
        repo,
        "tests/test_reader.py",
        "from sextant.application.resolve import (\n    one,\n    two as other,\n)\n",
    )

    move_modules.move(repo, "base", ["one"])

    assert reader.read_text() == (
        "from sextant.application.resolve import two as other\n"
        "from sextant.application.resolve.base import one\n"
    )


def test_a_longer_name_is_left_alone(repo):
    text = "import sextant.application.resolve.one_more\n# resolve/one_more.py, resolve/shapes/one.py\n"
    reader = _write(repo, "tests/test_reader.py", text)

    move_modules.move(repo, "base", ["one"])

    assert reader.read_text() == text


def test_history_is_left_alone(repo):
    text = "`resolve/one.py`\n"
    plan = _write(repo, "docs/superpowers/plans/old.md", text)
    log = _write(repo, "CHANGELOG.md", text)
    essay = _write(repo, "docs/coverage/python.md", text)

    move_modules.move(repo, "base", ["one"])

    assert (plan.read_text(), log.read_text()) == (text, text)
    assert essay.read_text() == "`resolve/base/one.py`\n"
