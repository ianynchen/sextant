"""A declared Python library that is not installed is read from Sextant's copy of it (spec
2026-12-31): which ones, and what the facts say of the version the project uses."""

import re
from pathlib import Path

import pytest

from sextant.application.ports.detector import ModuleModel
from sextant.ingress.detect.python import PythonDetector
from sextant.ingress.extract.python.library_files import LibraryFiles
from sextant.resources import libraries_dir, typeshed_dir

_LICENSE = re.compile(r"(^|/)(licen[cs]e|copying)", re.IGNORECASE)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _distribution(
    site: Path, name: str, version: str, files: dict[str, str], requires: tuple[str, ...] = ()
) -> None:
    for relative, text in files.items():
        _write(site / relative, text)
    info = site / f"{name}-{version}.dist-info"
    needs = "".join(f"Requires-Dist: {one}\n" for one in requires)
    _write(info / "METADATA", f"Name: {name}\nVersion: {version}\n{needs}\n")
    _write(info / "RECORD", "".join(f"{file},,\n" for file in files))


def _copy(tmp_path: Path) -> Path:
    """A copy that holds `webkit`, which requires `wire` always and `extra-wire` with an extra."""
    copy = tmp_path / "copy"
    requires = ("Wire (>=2)", 'extra-wire>=1; extra == "all"', "elsewhere")
    router = "from wire import Base\nclass Router(Base):\n    def add(self, path):\n        pass\n"
    _distribution(
        copy,
        "webkit",
        "3.1",
        {"webkit/__init__.py": "from .routing import Router\n", "webkit/routing.py": router},
        requires,
    )
    _distribution(copy, "wire", "2.5", {"wire/__init__.py": "class Base:\n    pass\n"})
    _distribution(copy, "extra-wire", "1.0", {"extra_wire/__init__.py": ""})
    return copy


def _project(tmp_path: Path, *declared: str) -> Path:
    project = tmp_path / "project"
    listed = ", ".join(f'"{one}"' for one in declared)
    _write(
        project / "pyproject.toml",
        f'[project]\nname = "shop"\nversion = "1"\ndependencies = [{listed}]\n',
    )
    _write(project / "shop" / "__init__.py", "")
    return project


def _site(project: Path) -> Path:
    _write(project / ".venv" / "pyvenv.cfg", "home = /usr/bin\nversion = 3.12.4\n")
    site = project / ".venv" / "lib" / "python3.12" / "site-packages"
    site.mkdir(parents=True)
    return site


def _module(project: Path, copy: Path) -> tuple[ModuleModel, tuple[str, ...]]:
    model = PythonDetector(copy).detect(project)
    (module,) = model.modules
    return module, model.notes


def test_a_declared_library_that_is_not_installed_is_read_from_the_copy(tmp_path: Path) -> None:
    copy = _copy(tmp_path)

    module, notes = _module(_project(tmp_path, "webkit>=2", "absent"), copy)

    given = [(one.coordinate, one.version, one.archive) for one in module.dependency_archives]
    # What `webkit` requires comes with it, as a jar's own dependencies do on a classpath; what
    # only an extra requires does not.
    assert given == [("webkit", "3.1", copy), ("wire", "2.5", copy)]
    assert all(one.copied for one in module.dependency_archives)
    # Each one is a library of the module, as a transitive jar is.
    assert module.dependency_coordinates == ("absent", "webkit", "wire")
    # Which version the project uses is not known.
    assert module.dependency_versions == {}
    assert "webkit is not installed: read from Sextant's copy of 3.1" in notes


def test_an_installed_library_wins_over_the_copy(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    project = _project(tmp_path, "webkit", "absent")
    site = _site(project)
    _distribution(site, "wire", "2.0", {"wire/__init__.py": ""})

    module, notes = _module(project, copy)

    given = [(one.coordinate, one.version, one.archive) for one in module.dependency_archives]
    assert given == [("wire", "2.0", site), ("webkit", "3.1", copy)]
    assert "absent is not installed in the scanned environment" in notes

    _distribution(site, "webkit", "2.0", {"webkit/__init__.py": ""})
    module, notes = _module(project, copy)

    given = [(one.coordinate, one.version, one.archive) for one in module.dependency_archives]
    assert given == [("webkit", "2.0", site), ("wire", "2.0", site)]
    assert module.dependency_versions == {"webkit": "2.0", "wire": "2.0"}
    assert not any(note.startswith("webkit") for note in notes)


@pytest.mark.parametrize(
    ("file", "text"),
    [
        ("pyproject.toml", '[project]\nname = "shop"\ndependencies = ["webkit[All, other]>=2"]\n'),
        (
            "pyproject.toml",
            '[tool.poetry]\nname = "shop"\n[tool.poetry.dependencies.webkit]\nextras = ["all"]\n',
        ),
        (
            "pyproject.toml",
            # One declaration for each Python.
            '[tool.poetry]\nname = "shop"\n[[tool.poetry.dependencies.webkit]]\nextras = ["all"]\n[[tool.poetry.dependencies.webkit]]\nversion = "^2"\n',
        ),
        ("Pipfile", '[packages]\nwebkit = { version = "*", extras = ["all"] }\n'),
        ("requirements.txt", "webkit\nwebkit [all] == 3.1  # both lines name it\n"),
        ("requirements.txt", "outer[full]\n"),
    ],
)
def test_what_an_extra_requires_comes_with_a_library_that_names_it(
    tmp_path: Path, file: str, text: str
) -> None:
    copy = _copy(tmp_path)
    needs = ("webkit[all]; python_version > '3' and extra == 'full'",)
    _distribution(copy, "outer", "1.0", {"outer/__init__.py": ""}, needs)
    project = tmp_path / "project"
    _write(project / file, text)
    _write(project / "shop" / "__init__.py", "")

    module, _ = _module(project, copy)

    given = [one.coordinate for one in module.dependency_archives if one.coordinate != "outer"]
    assert given == ["webkit", "wire", "extra-wire"]


def test_a_library_of_the_copy_says_its_version_as_origin_only(tmp_path: Path) -> None:
    module, _ = _module(_project(tmp_path, "webkit"), _copy(tmp_path))
    files = LibraryFiles(module.dependency_archives, typeshed_dir(), None)

    source = files.source("webkit/routing")

    assert source is not None
    provider = source.provider
    assert (provider.package, provider.version) == ("webkit", ".")
    assert provider.origin == "webkit@3.1, Sextant's copy"
    # A later scan reads the same facts only where the copy held the same version.
    assert "webkit 3.1, Sextant's copy" in files.identity.splitlines()


def test_the_copy_holds_each_listed_library_whole() -> None:
    copy = libraries_dir()
    listed = re.findall(
        r"^([\w.-]+)==(\S+)", (copy / "libraries.txt").read_text("utf-8"), re.MULTILINE
    )
    assert len(listed) == 22
    held = {
        info.name.removesuffix(".dist-info").lower().replace("_", "-"): info
        for info in copy.glob("*.dist-info")
    }
    assert sorted(held) == sorted(f"{name}-{version}" for name, version in listed)
    for info in held.values():
        record = [line.split(",") for line in (info / "RECORD").read_text().splitlines()]
        files = [file for file, _, _ in record]
        assert [file for file in files if not (copy / file).is_file()] == []
        # A later scan compares the copy by these.
        assert all(digest.startswith("sha256=") for _, digest, _ in record)
        assert any(file.endswith(".py") for file in files)
        assert (info / "METADATA").is_file()
        # The wheel of apache-beam names its license in `METADATA` and holds no file of it.
        licensed = any(_LICENSE.search(file) for file in files)
        assert licensed or info.name.startswith("apache_beam-")
    # Code of others inside a library keeps its own license beside it.
    assert (copy / "django" / "dispatch" / "license.txt").is_file()


def test_a_folder_two_libraries_share_is_read_from_both_places(tmp_path: Path) -> None:
    """`google/` holds the files of many libraries: one installed, another only in the copy."""
    copy = tmp_path / "copy"
    _distribution(
        copy, "cloud-queue", "2.0", {"cloud/queue/__init__.py": "class Queue:\n    pass\n"}
    )
    project = _project(tmp_path, "cloud-store", "cloud-queue")
    store = {"cloud/store/__init__.py": "class Store:\n    pass\n"}
    _distribution(_site(project), "cloud-store", "1.0", store)
    module, _ = _module(project, copy)
    files = LibraryFiles(module.dependency_archives, typeshed_dir(), module.environment)

    queue, store_file = files.source("cloud/queue"), files.source("cloud/store")

    assert queue is not None
    assert store_file is not None
    assert (queue.provider.package, queue.provider.version) == ("cloud-queue", ".")
    assert (store_file.provider.package, store_file.provider.version) == ("cloud-store", "1.0")
    assert "cloud-queue 2.0, Sextant's copy" in files.identity.splitlines()


def test_an_installed_library_no_one_declares_keeps_its_part_of_a_shared_folder(
    tmp_path: Path,
) -> None:
    """Another library brought `cloud-store`: it is installed, so the copy does not hide it."""
    copy = tmp_path / "copy"
    _distribution(copy, "cloud-queue", "2.0", {"cloud/queue/__init__.py": "", "cloud/a.py": ""})
    project = _project(tmp_path, "cloud-queue")
    _distribution(
        _site(project), "cloud-store", "1.0", {"cloud/store/__init__.py": "", "cloud/a.py": ""}
    )
    module, _ = _module(project, copy)
    files = LibraryFiles(module.dependency_archives, typeshed_dir(), module.environment)

    origins = {
        name: source.provider.package
        for name in ("cloud/store", "cloud/queue", "cloud/a")
        if (source := files.source(name)) is not None
    }

    assert origins == {
        "cloud/store": "cloud-store",
        "cloud/queue": "cloud-queue",
        "cloud/a": "cloud-store",
    }


def test_a_changed_file_of_the_copy_changes_the_fingerprint(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    module, _ = _module(_project(tmp_path, "webkit"), copy)

    def fingerprint() -> str:
        return LibraryFiles(module.dependency_archives, typeshed_dir(), None).fingerprint

    before = fingerprint()
    assert fingerprint() == before
    _write(copy / "webkit-3.1.dist-info" / "RECORD", "webkit/__init__.py,sha256=other,9\n")
    assert fingerprint() != before


def test_another_declared_library_of_a_shared_folder_changes_the_fingerprint(
    tmp_path: Path,
) -> None:
    """Who gives the name of `cloud/` is the one the project declares."""
    project = _project(tmp_path, "cloud-core")
    site = _site(project)
    _distribution(site, "cloud-core", "1.0", {"cloud/core/__init__.py": ""})
    _distribution(site, "cloud-store", "1.0", {"cloud/store/__init__.py": ""})

    def read() -> tuple[str, str]:
        module, _ = _module(project, tmp_path / "copy")
        files = LibraryFiles(module.dependency_archives, typeshed_dir(), module.environment)
        source = files.source("cloud/store")
        assert source is not None
        return source.provider.package, files.fingerprint

    package, before = read()
    assert package == "cloud-core"
    _project(tmp_path, "cloud-store")
    package, after = read()
    assert package == "cloud-store"
    assert after != before
