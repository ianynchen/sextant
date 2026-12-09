"""Test code by pytest's own collection rules (`pytest_collection.py`; plan 2, final review M1).

Each case is one of `scripts/probes/pytest_collection.py`'s projects: the settings file pytest
9.2.0 chose there, and the `python_files` it read, decide the test code here. Beyond what pytest
collects, every file in a `tests`/`test` folder is test code (our derivation of the user's rule
"do not parse test code"), so a helper beside the tests is too, unless non-test code imports it
(OI-595). Below `testpaths` alone is not test code: it only tells pytest where to look."""

from pathlib import Path

import pytest

from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import SymbolFact
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.extract.python.pytest_collection import PytestCollection
from sextant.ingress.extract.python.scanner import PythonScanner

_FILES = (
    "app/main.py",
    "app/test_inline.py",
    "app/inline_test.py",
    "app/check_names.py",
    "app/sub/conftest.py",
    "tests/helpers.py",
    "tests/test_api.py",
    "tests/conftest.py",
    "test/test_old.py",
    "spec/test_spec.py",
    "spec/deep/check_deep.py",
)
# Test code under every rule set: `conftest.py` and the `tests`/`test` folders.
_ALWAYS = {
    "app/sub/conftest.py",
    "tests/helpers.py",
    "tests/test_api.py",
    "tests/conftest.py",
    "test/test_old.py",
}


def _test_code(project: Path, top: Path | None = None) -> set[str]:
    for relative in _FILES:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    rules = PytestCollection.of(project, top or project)
    return {relative for relative in _FILES if rules.holds(project / relative)}


def _write(project: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def test_no_settings_takes_the_default_patterns(tmp_path: Path):
    assert _test_code(tmp_path) == _ALWAYS | {
        "app/test_inline.py",
        "app/inline_test.py",
        "spec/test_spec.py",
    }


def test_pyproject_testpaths_and_python_files(tmp_path: Path):
    """`python_files` replaces the default patterns; `testpaths` makes no file test code."""
    _write(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "p"\n\n[tool.pytest.ini_options]\n'
            'testpaths = ["spec"]\npython_files = "check_*.py"\n'
        },
    )

    assert _test_code(tmp_path) == _ALWAYS | {"app/check_names.py", "spec/deep/check_deep.py"}


def test_pyproject_native_toml_table(tmp_path: Path):
    _write(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "p"\n\n[tool.pytest]\npython_files = ["check_*.py"]\n'
        },
    )

    assert "spec/deep/check_deep.py" in _test_code(tmp_path)


def test_a_pyproject_with_no_pytest_table_is_passed_over_for_one_above(tmp_path: Path):
    """pytest goes on up past a `pyproject.toml` that holds no pytest settings."""
    _write(
        tmp_path,
        {
            "project/pyproject.toml": '[project]\nname = "p"\n',
            "pytest.ini": "[pytest]\npython_files = check_*.py\n",
        },
    )

    assert "spec/deep/check_deep.py" in _test_code(tmp_path / "project", tmp_path)


def test_the_search_stops_at_the_analysed_root(tmp_path: Path):
    _write(tmp_path, {"pytest.ini": "[pytest]\npython_files = check_*.py\n"})

    assert "spec/deep/check_deep.py" not in _test_code(tmp_path / "project")


def test_pytest_ini_comes_before_pyproject(tmp_path: Path):
    _write(
        tmp_path,
        {
            "pytest.ini": "[pytest]\npython_files = check_*.py\n",
            "pyproject.toml": '[tool.pytest.ini_options]\npython_files = "*_test.py"\n',
        },
    )

    assert _test_code(tmp_path) == _ALWAYS | {"app/check_names.py", "spec/deep/check_deep.py"}


def test_a_pytest_ini_with_no_section_is_still_the_settings_file(tmp_path: Path):
    """An empty `pytest.ini` is chosen, so a `setup.cfg` beside it is not read."""
    _write(
        tmp_path,
        {"pytest.ini": "[other]\nx = 1\n", "setup.cfg": "[tool:pytest]\npython_files = check_*\n"},
    )

    assert _test_code(tmp_path) == _ALWAYS | {
        "app/test_inline.py",
        "app/inline_test.py",
        "spec/test_spec.py",
    }


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("tox.ini", "[tox]\n\n[pytest]\npython_files = test_*.py check_*.py\n"),
        (
            "setup.cfg",
            "[metadata]\nname = p\n\n[tool:pytest]\npython_files =\n    test_*.py\n    check_*.py\n",
        ),
    ],
)
def test_tox_ini_and_setup_cfg_sections(tmp_path: Path, name: str, text: str):
    _write(tmp_path, {name: text})

    assert "spec/deep/check_deep.py" in _test_code(tmp_path)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("tox.ini", "[tox]\nenvlist = py\n"),
        ("setup.cfg", "[metadata]\nname = p\n"),
        ("pyproject.toml", "not toml ["),
    ],
)
def test_a_file_without_pytest_settings_gives_the_defaults(tmp_path: Path, name: str, text: str):
    _write(tmp_path, {name: text})

    assert "app/test_inline.py" in _test_code(tmp_path)


def test_a_python_files_pattern_with_a_separator_matches_the_whole_path(tmp_path: Path):
    _write(tmp_path, {"pytest.ini": "[pytest]\npython_files = spec/*/check_*.py test_*.py\n"})

    assert _test_code(tmp_path) == _ALWAYS | {
        "app/test_inline.py",
        "spec/test_spec.py",
        "spec/deep/check_deep.py",
    }


def _read(project: Path, files: dict[str, str], module: str = "") -> tuple[set[str], set[str]]:
    """The files a scan of `project`'s folder `module` reads, and the classes it names."""
    _write(project, files)
    out = project.parent / "facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="m",
            coordinates=".",
            version=".",
            classes_dir=project / module,
            out_dir=out,
            ignore=IgnoreRules.load(project),
        )
    )
    tree = read_fact_tree(out)
    return (
        {document.relative_path for _, document, _ in tree if not document.header_only},
        {
            bare_descriptor(fact.symbol)
            for _, _, facts in tree
            for fact in facts
            if isinstance(fact, SymbolFact) and fact.construct_kind == "class"
        },
    )


def test_testpaths_alone_does_not_make_test_code(tmp_path: Path):
    read, _ = _read(
        tmp_path / "repo",
        {
            "pytest.ini": "[pytest]\ntestpaths = pkg/\n",
            "pkg/service.py": "",
            "pkg/tests/test_x.py": "",
        },
    )

    assert read == {"pkg/service.py"}


def test_a_tests_folder_file_imported_by_production_is_read(tmp_path: Path):
    """A dev script runs the fixture it imports, and what that fixture imports in turn, and the
    packages above them; the tests beside them stay test code."""
    read, _ = _read(
        tmp_path / "repo",
        {
            "scripts/seed.py": "def main():\n    from tests.fixtures.data import ROWS\n",
            "tests/__init__.py": "",
            "tests/fixtures/__init__.py": "",
            "tests/fixtures/data.py": "from .helpers import make\nROWS = make()\n",
            "tests/fixtures/helpers.py": "def make():\n    return []\n",
            "tests/fixtures/unused.py": "",
            "tests/test_a.py": "",
        },
    )

    assert read == {
        "scripts/seed.py",
        "tests/__init__.py",
        "tests/fixtures/__init__.py",
        "tests/fixtures/data.py",
        "tests/fixtures/helpers.py",
    }


@pytest.mark.parametrize(
    "main", ["from app.test_utils import fake\n", "from . import conftest, test_utils\n"]
)
def test_a_test_named_file_imported_by_production_is_read(tmp_path: Path, main: str):
    """Review Focus 4: the name pytest collects by does not make an imported file test code."""
    read, _ = _read(
        tmp_path / "repo",
        {
            "app/__init__.py": "",
            "app/main.py": main,
            "app/test_utils.py": "def fake():\n    pass\n",
            "app/conftest.py": "",
            "app/test_main.py": "",
        },
    )

    assert "app/test_utils.py" in read
    assert ("app/conftest.py" in read) == ("conftest" in main)
    assert "app/test_main.py" not in read


def test_a_helper_only_tests_import_stays_test_code(tmp_path: Path):
    read, _ = _read(
        tmp_path / "repo",
        {
            "app/main.py": "",
            "tests/helpers.py": "",
            "tests/test_a.py": "from tests.helpers import h\n",
        },
    )

    assert read == {"app/main.py"}


def test_files_below_testpaths_give_the_import_prefix(tmp_path: Path):
    """Task 4's import root is read from the non-test files: below `testpaths` they are now
    among them, and a fixture they import is named from the same root."""
    member = "backend/pipeline/transcription"
    read, types = _read(
        tmp_path / "repo",
        {
            "backend/__init__.py": "",
            "backend/pipeline/__init__.py": "",
            f"{member}/pyproject.toml": '[project]\nname = "t"\nversion = "0"\n\n'
            "[tool.setuptools]\npackages = []\n\n[tool.pytest.ini_options]\ntestpaths = ['.']\n",
            f"{member}/main.py": "from backend.pipeline.transcription.processor import P\n"
            "from backend.pipeline.transcription.tests.fixtures import F\n",
            f"{member}/processor.py": "class P:\n    pass\n",
            f"{member}/tests/fixtures.py": "class F:\n    pass\n",
            f"{member}/tests/test_main.py": "",
        },
        member,
    )

    assert read == {"main.py", "processor.py", "tests/fixtures.py"}
    assert {f"{member}/processor/P#", f"{member}/tests/fixtures/F#"} <= types
