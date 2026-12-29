"""Which file states a library module's types, and the two files read together."""

from pathlib import Path

import pytest
from test_libraries import _argument, _install, _write

from sextant.ingress.extract.python.libraries import Libraries
from sextant.ingress.extract.python.library_files import LibraryFiles
from sextant.ingress.extract.python.name_sources import Target
from sextant.resources import typeshed_dir

_SOURCE = {"lib/__init__.py": "", "lib/m.py": "def f():\n    return 1\n"}


@pytest.fixture
def shipped(tmp_path: Path) -> Path:
    """A typeshed folder with a stub package for `lib`."""
    folder = tmp_path / "typeshed"
    folder.mkdir()
    (folder / "COMMIT").write_text("c0\n")
    (folder / "stdlib").symlink_to(typeshed_dir() / "stdlib")
    _write(folder / "stubs/lib/METADATA.toml", 'version = "1.0"\n')
    _write(folder / "stubs/lib/lib/__init__.pyi", "")
    _write(folder / "stubs/lib/lib/m.pyi", "def f() -> int: ...\n")
    _write(folder / "stubs/lib/lib/only.pyi", "def g() -> int: ...\n")
    return folder


def _files(library, typeshed: Path) -> LibraryFiles:
    return LibraryFiles((library,), typeshed, None)


def _types(files: LibraryFiles, module: str) -> str | None:
    source = files.source(module)
    assert source is not None
    return None if source.types is None else source.types.provider.origin


def test_the_shipped_copy_types_a_library_that_ships_none(tmp_path: Path, shipped: Path):
    files = _files(_install(tmp_path / "site", "lib", "2.0", _SOURCE), shipped)
    source = files.source("lib/m")
    assert source is not None and source.path.name == "m.py"
    assert source.provider.origin == "lib"
    assert _types(files, "lib/m") == "typeshed@c0/lib@1.0"


def test_a_library_that_ships_its_types_is_its_own(tmp_path: Path, shipped: Path):
    files = _files(
        _install(
            tmp_path / "site",
            "lib",
            "2.0",
            {**_SOURCE, "lib/py.typed": "", "lib/m.pyi": "def f() -> str: ...\n"},
        ),
        shipped,
    )
    assert _types(files, "lib/m") == "lib"
    assert _types(files, "lib") is None


def test_own_type_files_without_the_marker_come_after_the_shipped_copy(
    tmp_path: Path, shipped: Path
):
    """pycurl ships `_pycurl.pyi` with one line, `def __getattr__(name) -> Any`, and no
    `py.typed`: by PEP 561 its types are the stub package's."""
    placeholder = "from typing import Any\ndef __getattr__(name: str) -> Any: ...\n"
    library = _install(
        tmp_path / "site",
        "lib",
        "2.0",
        {**_SOURCE, "lib/only.pyi": placeholder, "lib/own.pyi": "def h() -> int: ...\n"},
    )
    files = _files(library, shipped)
    only, own = files.source("lib/only"), files.source("lib/own")
    assert only is not None and only.provider.origin == "typeshed@c0/lib@1.0"
    assert own is not None and own.provider.origin == "lib"


def test_an_installed_stub_package_comes_first(tmp_path: Path, shipped: Path):
    site = tmp_path / "site"
    library = _install(site, "lib", "2.0", {**_SOURCE, "lib/py.typed": ""})
    _install(site, "lib-stubs", "2.1", {"lib-stubs/m.pyi": "def f() -> bytes: ...\n"})
    files = _files(library, shipped)
    assert _types(files, "lib/m") == "lib-stubs@2.1"
    # A module the stub package lacks is typed by nothing here: the library ships its own.
    assert _types(files, "lib") is None


def test_a_module_only_the_type_file_has_is_read_from_it(tmp_path: Path, shipped: Path):
    files = _files(_install(tmp_path / "site", "lib", "2.0", _SOURCE), shipped)
    source = files.source("lib/only")
    assert source is not None and source.path.name == "only.pyi" and source.types is None


def test_the_types_and_the_body_are_read_together(tmp_path: Path, shipped: Path):
    """A call takes the written type, a function the type file lacks keeps what the source
    says, and a method the class inherits in the source is not hidden by the type file."""
    _write(
        shipped / "stubs/lib/lib/m.pyi",
        "class A:\n    def go(self) -> A: ...\nclass B(A):\n    def go(self) -> B: ...\n"
        "def f() -> A: ...\n",
    )
    library = _install(
        tmp_path / "site",
        "lib",
        "2.0",
        {
            "lib/__init__.py": "",
            "lib/m.py": "class A:\n    def go(self):\n        return self\n"
            "class B(A):\n    pass\n"
            "def f():\n    return load()\ndef g() -> B:\n    return load()\n",
        },
    )
    libraries = Libraries((library,), shipped)
    returned = {
        name: libraries.call_returns("lib/m#", name, []).types[0].symbol for name in ("f", "g")
    }
    assert returned == {"f": "lib/m/A#", "g": "lib/m/B#"}
    shape = libraries.shape_of("lib/m/B#")
    assert shape is not None and "go" not in shape.members


def test_a_type_package_beside_typeshed_types_its_library(tmp_path: Path, shipped: Path):
    """A shipped type package that typeshed does not hold (`django-stubs`): it states the types
    under its own name and version, and a new version is a new identity."""

    def beside(version: str) -> LibraryFiles:
        folder = tmp_path / f"stubs-{version}"
        _write(
            folder / "other/METADATA.toml",
            f'distribution = "other-stubs"\nversion = "{version}"\n',
        )
        _write(folder / "other/other/__init__.pyi", "")
        _write(folder / "other/other/m.pyi", "def f() -> int: ...\n")
        return LibraryFiles((library,), shipped, None, stubs=folder)

    library = _install(
        tmp_path / "site",
        "other",
        "2.0",
        {"other/__init__.py": "", "other/m.py": "def f():\n    return 1\n"},
    )
    assert _types(beside("1.0"), "other/m") == "other-stubs@1.0"
    assert beside("1.0").identity != beside("1.1").identity


def _beside(folder: Path, name: str, files: dict[str, str]) -> None:
    """A type package named `name` in `folder`, as Sextant ships one."""
    _write(folder / name / "METADATA.toml", f'distribution = "{name}-types"\nversion = "1.0"\n')
    for path, text in files.items():
        _write(folder / name / path, text)


def test_a_type_package_only_another_type_package_names_is_read(tmp_path: Path, shipped: Path):
    """The types of `shop` import `types_shop_queue`, a folder beside them that no installed
    distribution has: its classes are read where `shop` is installed, and only there."""
    stubs = tmp_path / "stubs"
    _beside(
        stubs,
        "shop",
        {
            "shop/__init__.pyi": "from types_shop_queue import Queue\ndef open() -> Queue: ...\n",
            "types_shop_queue/__init__.pyi": "class Queue:\n    def send(self) -> int: ...\n",
        },
    )
    shop = _install(
        tmp_path / "site", "shop", "2.0", {"shop/__init__.py": "def open():\n    return load()\n"}
    )
    libraries = Libraries((shop,), shipped, stubs=stubs)
    opened = libraries.call_returns("shop#", "open", [])
    assert opened is not None and [one.symbol for one in opened.types] == [
        "types_shop_queue/Queue#"
    ]
    shape = libraries.shape_of("types_shop_queue/Queue#")
    assert shape is not None and "send" in shape.members
    source = LibraryFiles((shop,), shipped, None, stubs=stubs).source("types_shop_queue")
    assert source is not None and source.provider.origin == "shop-types@1.0"
    other = _install(tmp_path / "other", "lib", "2.0", _SOURCE)
    assert LibraryFiles((other,), shipped, None, stubs=stubs).source("types_shop_queue") is None


def test_a_type_package_that_asks_for_its_own_provider_ends(tmp_path: Path, shipped: Path):
    """Two type packages, each with the other's name in it, and neither library installed."""
    stubs = tmp_path / "stubs"
    _beside(stubs, "one", {"one/__init__.pyi": "", "two/__init__.pyi": ""})
    _beside(stubs, "two", {"one/__init__.pyi": "", "two/__init__.pyi": ""})
    files = LibraryFiles((_install(tmp_path / "s", "lib", "2.0", _SOURCE),), shipped, None, stubs)
    assert files.source("one") is None and files.source("two") is None


def test_a_name_from_a_compiled_module_has_the_types_the_type_file_states(tmp_path: Path):
    """`bcrypt/__init__.py` takes `hashpw` from `_bcrypt.abi3.so`, which no reader reads, and
    `__init__.pyi` states it. A name from a module that is read stays that module's."""
    library = _install(
        tmp_path / "site",
        "crypt2",
        "1.0",
        {
            "crypt2/__init__.py": "from ._c import digest, version as __version__\n"
            "from .plain import other\n",
            "crypt2/__init__.pyi": "def digest(a: bytes) -> bytes: ...\n"
            "def other() -> bytes: ...\n",
            "crypt2/plain.py": "def other() -> str:\n    return ''\n",
            "crypt2/py.typed": "",
        },
    )
    libraries = Libraries((library,), typeshed_dir(), None)
    digested = libraries.call_returns("crypt2#", "digest", [_argument("unresolved")])
    assert digested is not None and [one.symbol for one in digested.types] == ["builtins/bytes#"]
    assert libraries.defining("crypt2", "other", set()) == (Target("crypt2/plain", "other"),)
