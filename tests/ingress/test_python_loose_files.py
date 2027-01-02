"""Python files that no project file claims are one module at the repository root, with no
coordinates (spec 2027-01-01 §5d; D00's `. .` for code with no build file)."""

from pathlib import Path

import pytest
from test_python_library_copy import _copy, _write

from sextant import api
from sextant.application.ports.detector import NO_BUILD_FILE, NoModulesFound
from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.domain.ignorefile import IgnoreRules
from sextant.ingress.detect.python import PythonDetector
from sextant.ingress.extract.python.scanner import PythonScanner

_PROJECT = '[project]\nname = "app"\nversion = "1"\n'


def test_a_repository_with_no_project_file_is_one_module(tmp_path: Path):
    repository = tmp_path / "shop"
    _write(repository / "functions" / "orders" / "app.py", "from webkit import Router\n")

    detector = PythonDetector(_copy(tmp_path))
    assert detector.accepts(repository)
    model = detector.detect(repository)

    (module,) = model.modules
    assert (module.module_id, module.coordinates, module.version) == ("shop", ".", ".")
    assert (module.root, module.kind) == (repository, NO_BUILD_FILE)
    assert module.source_roots == module.output_dirs == (repository,)
    # What it imports are its libraries: nothing declares them.
    assert module.dependency_coordinates == ("webkit", "wire")
    assert "python files in a folder with no project file: functions/orders" in model.notes


def test_the_files_beside_a_module_are_another_module(tmp_path: Path):
    _write(tmp_path / "backend" / "pyproject.toml", _PROJECT)
    _write(tmp_path / "backend" / "app" / "main.py", "A = 1\n")
    _write(tmp_path / "jobs" / "nightly.py", "B = 1\n")

    model = PythonDetector(tmp_path / "none").detect(tmp_path)

    app, jobs = sorted(model.modules, key=lambda module: module.root, reverse=True)
    assert (app.module_id, app.root, app.other_modules) == ("app", tmp_path / "backend", ())
    assert (jobs.module_id, jobs.root) == (tmp_path.name, tmp_path)
    assert jobs.other_modules == (tmp_path / "backend",)


def test_the_new_module_never_takes_the_id_of_one_that_a_project_file_marks(tmp_path: Path):
    repository = tmp_path / "app"
    _write(repository / "backend" / "pyproject.toml", _PROJECT)
    _write(repository / "backend" / "main.py", "A = 1\n")
    _write(repository / "jobs" / "nightly.py", "B = 1\n")

    model = PythonDetector(tmp_path / "none").detect(repository)

    assert sorted(module.module_id for module in model.modules) == ["app", "app@."]


def test_test_code_alone_makes_no_module(tmp_path: Path):
    _write(tmp_path / "tests" / "test_app.py", "A = 1\n")

    with pytest.raises(NoModulesFound):
        PythonDetector(tmp_path / "none").detect(tmp_path)


def test_a_tool_settings_file_at_the_root_marks_no_project_but_its_folder_is_read(tmp_path: Path):
    _write(tmp_path / "pyproject.toml", "[tool.ruff]\nline-length = 100\n")
    _write(tmp_path / "main.py", "A = 1\n")

    (module,) = PythonDetector(tmp_path / "none").detect(tmp_path).modules

    assert (module.kind, module.coordinates) == (NO_BUILD_FILE, ".")


def test_a_scan_reads_no_file_of_another_module(tmp_path: Path):
    _write(tmp_path / "repo" / "backend" / "main.py", "class Main:\n    pass\n")
    _write(tmp_path / "repo" / "jobs" / "nightly.py", "class Job:\n    pass\n")
    repository = tmp_path / "repo"

    PythonScanner().scan(
        ScanRequest(
            module_id="repo",
            coordinates=".",
            version=".",
            classes_dir=repository,
            out_dir=tmp_path / "facts",
            ignore=IgnoreRules.load(repository),
            other_modules=(repository / "backend",),
        )
    )

    read = {d.relative_path for _, d, _ in read_fact_tree(tmp_path / "facts") if not d.header_only}
    assert read == {"jobs/nightly.py"}


def test_a_src_folder_does_not_hide_the_files_beside_it(tmp_path: Path):
    repository = tmp_path / "shop"
    _write(repository / "src" / "api" / "main.py", "A = 1\n")
    _write(repository / "jobs" / "nightly.py", "B = 1\n")

    (module,) = PythonDetector(tmp_path / "none").detect(repository).modules

    assert module.source_roots == module.output_dirs == (repository,)


def test_each_file_of_a_repository_is_read_by_one_module(tmp_path: Path):
    """From the detector to the facts: the files no project file claims, and no file of another
    module."""
    repository = tmp_path / "shop"
    _write(repository / "src" / "app" / "pyproject.toml", _PROJECT)
    _write(repository / "src" / "app" / "main.py", "class Main:\n    pass\n")
    _write(repository / "jobs" / "nightly.py", "class Job:\n    pass\n")

    api.analyze(repository)

    read = {
        folder.parent.parent.relative_to(repository).as_posix(): {
            document.relative_path
            for _, document, _ in read_fact_tree(folder)
            if document.relative_path.endswith(".py")
        }
        for folder in repository.rglob("facts")
    }
    assert read == {".": {"jobs/nightly.py"}, "src/app": {"main.py"}}
