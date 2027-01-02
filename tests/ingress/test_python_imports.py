"""A library that the code imports is one the module uses, declared or not (spec 2027-01-01 §5a):
what supplies it is outside the repository, as the server supplies a Maven `provided` jar."""

import time
from pathlib import Path

from test_python_library_copy import _copy, _distribution, _module, _project, _site, _write

from sextant.ingress.detect.python import PythonDetector


def _given(project: Path, copy: Path) -> tuple[str, ...]:
    return _module(project, copy)[0].dependency_coordinates


def test_a_library_the_code_imports_and_nobody_declares_is_read_from_the_copy(
    tmp_path: Path,
) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "app.py", "import os\n\nfrom webkit.routing import Router\n")

    module, notes = _module(project, copy)

    # With what it requires, as a declared one.
    assert module.dependency_coordinates == ("webkit", "wire")
    assert [one.coordinate for one in module.dependency_archives] == ["webkit", "wire"]
    assert module.dependency_versions == {}
    said = "webkit is in no build file that was read, but shop/app.py:3 imports it: read from Sextant's copy of 3.1"
    assert [note for note in notes if "webkit" in note] == [said]
    assert not any("wire" in note for note in notes)


def test_an_import_in_a_function_or_under_another_name_counts(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "app.py", "def send():\n    import webkit as w\n    w.Router()\n")

    assert _given(project, copy) == ("webkit", "wire")


def test_a_library_that_is_declared_or_installed_is_not_called_undeclared(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path, "webkit")
    _distribution(_site(project), "extra-wire", "0.9", {"extra_wire/__init__.py": ""})
    _write(project / "shop" / "app.py", "import webkit\nimport wire\nimport extra_wire\n")

    module, notes = _module(project, copy)

    assert not any("not declared" in note for note in notes)
    assert module.dependency_versions == {"extra-wire": "0.9"}


def test_an_import_of_another_library_in_a_shared_folder_names_no_library(tmp_path: Path) -> None:
    copy, project = tmp_path / "copy", _project(tmp_path)
    _distribution(copy, "cloud-topics", "1", {"cloud/topics/__init__.py": "class Client: ...\n"})
    _write(project / "shop" / "app.py", "from cloud import files\nimport cloud.files\n")
    assert _given(project, copy) == ()

    _write(project / "shop" / "more.py", "from cloud import files, topics\n")
    assert _given(project, copy) == ("cloud-topics",)


def test_a_file_of_the_module_with_the_librarys_name_is_the_modules_own(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "webkit.py", "class Router: ...\n")
    _write(project / "wire" / "deep" / "base.py", "")
    _write(project / "shop" / "app.py", "from webkit import Router\nimport wire.deep.base\n")

    assert _given(project, copy) == ()


def test_a_relative_import_names_no_library(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "webkit.py", "class Router: ...\n")
    _write(project / "shop" / "app.py", "from .webkit import Router\nfrom . import webkit\n")

    assert _given(project, copy) == ()


def test_an_import_in_test_code_is_no_use(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "tests" / "helpers.py", "import webkit\n")
    _write(project / "shop" / "test_app.py", "import webkit\n")

    assert _given(project, copy) == ()


def test_a_file_that_is_no_python_stops_nothing(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "broken.py", "import webkit\nprint 'x'\n")
    (project / "shop" / "gone.py").symlink_to(project / "nowhere.py")
    _write(project / "shop" / "later.py", "import wire\n")

    assert _given(project, copy) == ("wire",)


def test_each_module_is_asked_for_its_own_files(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "worker" / "pyproject.toml", '[project]\nname = "worker"\nversion = "1"\n')
    _write(project / "worker" / "main.py", "import wire\n")

    modules = PythonDetector(copy).detect(project).modules
    assert {one.module_id: one.dependency_coordinates for one in modules} == {
        "shop": (),
        "worker": ("wire",),
    }


def test_a_module_the_library_has_not_is_not_the_library(tmp_path: Path) -> None:
    """A project's own `webkit/worker.py` is no evidence; what a plain module of the library
    makes at run time (`requests.packages.urllib3`) is."""
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "app.py", "from webkit.worker import run\n")
    assert _given(project, copy) == ()

    _write(project / "shop" / "app.py", "from webkit.routing.made.late import run\n")
    assert _given(project, copy) == ("webkit", "wire")


def test_the_libraries_come_in_one_order_whichever_file_imports_first(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "app.py", "import wire\n")
    _write(project / "shop" / "base.py", "import webkit\n")
    first = [library.coordinate for library in _module(project, copy)[0].dependency_archives]

    _write(project / "shop" / "aaa.py", "import webkit\n")
    then = [library.coordinate for library in _module(project, copy)[0].dependency_archives]

    assert first == then


def test_a_long_line_of_text_costs_nothing(tmp_path: Path) -> None:
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "shop" / "app.py", f"TEXT = '{'from import ' * 20_000}'\nimport webkit\n")

    started = time.monotonic()
    assert _given(project, copy) == ("webkit", "wire")
    assert time.monotonic() - started < 5


def test_a_folder_of_the_program_with_the_librarys_name_is_the_programs_own(tmp_path: Path) -> None:
    """The program starts in `service/`, so `webkit/routing.py` there is what the line reads."""
    copy, project = _copy(tmp_path), _project(tmp_path)
    _write(project / "service" / "webkit" / "routing.py", "class Router: ...\n")
    _write(project / "service" / "main.py", "from webkit.routing import Router\n")
    assert _given(project, copy) == ()

    # Only where it has each member the line takes.
    _write(project / "service" / "webkit" / "routing.py", "class Route: ...\n")
    assert _given(project, copy) == ("webkit", "wire")
