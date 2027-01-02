"""An import folder below the import root (spec 2027-01-01 §5b, §5c): the program is started in a
folder of the module, so its files import each other from there. The import line proves the
folder, as a `package` line proves a Java source root. Nothing is imported or run."""

import json
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import CallSiteFact, SymbolFact
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.extract.python.scanner import PythonScanner

_STORE = "class Store:\n    def put(self):\n        return 1\n"
_USE = "from common.store import Store\n\n\ndef run(store: Store):\n    return store.put()\n"


def _write(repository: Path, files: dict[str, str]) -> None:
    (repository / "pyproject.toml").parent.mkdir(parents=True, exist_ok=True)
    (repository / "pyproject.toml").write_text('[project]\nname = "shop"\nversion = "1"\n')
    for relative, text in files.items():
        path = repository / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _scan(tmp_path: Path, files: dict[str, str], previous=(), **given):
    repository, out = tmp_path / "repo", tmp_path / "facts"
    _write(repository, files)
    report = PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates="shop",
            version="1",
            classes_dir=repository,
            out_dir=out,
            ignore=IgnoreRules.load(repository),
            previous=tuple(previous),
            **given,
        )
    )
    return report, read_fact_tree(out)


def _classes(tree) -> set[str]:
    return {
        bare_descriptor(fact.symbol)
        for _, document, facts in tree
        if not document.header_only
        for fact in facts
        if isinstance(fact, SymbolFact) and fact.construct_kind == "class"
    }


def _owner_of(tree, name: str) -> str | None:
    (call,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, CallSiteFact) and fact.target.name == name
    ]
    return call.target.owner


def test_a_file_is_named_from_the_folder_its_importers_start_in(tmp_path: Path):
    _, tree = _scan(tmp_path, {"api/common/store.py": _STORE, "api/main.py": _USE})

    assert _classes(tree) == {"common/store/Store#"}
    assert _owner_of(tree, "put") == "common/store/Store#"


def test_a_name_at_the_import_root_is_the_roots(tmp_path: Path):
    _, tree = _scan(
        tmp_path,
        {"common/store.py": _STORE, "api/common/store.py": _STORE, "api/main.py": _USE},
    )

    assert _classes(tree) == {"common/store/Store#", "api/common/store/Store#"}
    assert _owner_of(tree, "put") == "common/store/Store#"


def test_a_folder_without_the_member_does_not_hold_the_import(tmp_path: Path):
    """The project's own `api/common/store.py` has no `Store`: the line means another one."""
    _, tree = _scan(tmp_path, {"api/common/store.py": "OTHER = 1\n", "api/main.py": _USE})

    assert _owner_of(tree, "put") == "common/store/Store#"
    assert not _classes(tree)
    assert {d.relative_path for _, d, _ in tree} >= {"api/common/store.py"}
    assert "common/store/OTHER." not in _symbols(tree)


def _symbols(tree) -> set[str]:
    return {
        bare_descriptor(f.symbol) for _, _, facts in tree for f in facts if hasattr(f, "symbol")
    }


def test_a_file_does_not_prove_itself(tmp_path: Path):
    """`arangy.py` wraps the library of its own name: the member comes from the library."""
    text = "from arangy import Client\n\n\nclass Wrapper:\n    client = Client()\n"
    _, tree = _scan(tmp_path, {"db/arangy.py": text})

    assert _classes(tree) == {"db/arangy/Wrapper#"}


def test_a_package_is_an_import_folder_only_where_one_part_imports_another(tmp_path: Path):
    """`parts/lamp/` and a library `lamp` have one name and one member: the package's own files
    import the library. A package run from inside imports another of its parts."""
    lamp = {
        "parts/__init__.py": "",
        "parts/lamp/__init__.py": "class Lamp:\n    def on(self):\n        return 1\n",
        "parts/lamp/light.py": (
            "from lamp import Lamp\n\n\ndef run(lamp: Lamp):\n    return lamp.on()\n"
        ),
    }
    _, tree = _scan(tmp_path / "a", lamp)
    assert _owner_of(tree, "on") == "lamp/Lamp#"
    assert _classes(tree) == {"parts/lamp/Lamp#"}

    other = {"parts/room.py": "from lamp import Lamp\n\n\ndef go(x: Lamp):\n    return x.dim()\n"}
    _, tree = _scan(tmp_path / "b", {**lamp, **other})
    # The files of a package keep the long name.
    assert _classes(tree) == {"parts/lamp/Lamp#"}
    assert _owner_of(tree, "dim") == "parts/lamp/Lamp#"


def test_a_declared_or_installed_library_is_not_a_folder(tmp_path: Path):
    files = {"api/common/store.py": _STORE, "api/main.py": _USE}
    _, tree = _scan(tmp_path, files, declared_libraries=("common",))

    assert _classes(tree) == {"api/common/store/Store#"}


def test_a_folder_with_a_standard_library_name_is_a_folder_for_what_the_library_has_not(
    tmp_path: Path,
):
    files = {
        "api/statistics/store.py": _STORE,
        "api/main.py": "import statistics\n" + _USE.replace("common.", "statistics."),
    }
    _, tree = _scan(tmp_path, files)

    assert _owner_of(tree, "put") in _classes(tree)


def test_a_library_read_for_the_module_is_not_a_folder(tmp_path: Path):
    site = tmp_path / "copy"
    _write(site, {"common/__init__.py": "", "common/store.py": _STORE})
    info = site / "common_kit-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: common-kit\nVersion: 1.0\n")
    (info / "RECORD").write_text("common/__init__.py,,\ncommon/store.py,,\n")

    _, tree = _scan(
        tmp_path,
        {"api/common/store.py": _STORE, "api/main.py": _USE},
        dependency_archives=(LibraryRoot("common-kit", "1.0", site, copied=True),),
    )

    assert _classes(tree) == {"api/common/store/Store#"}


def test_a_file_elsewhere_uses_a_folder_that_is_proved(tmp_path: Path):
    files = {"server/common/store.py": _STORE, "jobs/nightly.py": _USE}
    _, tree = _scan(tmp_path / "a", files)
    assert _classes(tree) == {"server/common/store/Store#"}

    files["server/main.py"] = "from common.store import Store\n"
    _, tree = _scan(tmp_path / "b", files)
    assert _classes(tree) == {"common/store/Store#"}
    assert _owner_of(tree, "put") == "common/store/Store#"


def test_two_folders_for_one_import_are_no_answer_and_a_note(tmp_path: Path):
    files = {
        "a/common/store.py": _STORE,
        "a/main.py": "from common.store import Store\n",
        "b/common/store.py": _STORE,
        "b/main.py": "from common.store import Store\n",
        "jobs/nightly.py": _USE,
    }
    report, tree = _scan(tmp_path, files)

    assert _owner_of(tree, "put") == "common/store/Store#"
    assert _classes(tree) == {"a/common/store/Store#", "b/common/store/Store#"}
    assert [note for note in report.uncovered if "nightly" in note] == [
        "jobs/nightly.py:1 imports `common.store`: a, b hold it, so which one is not known"
    ]


def test_files_of_one_name_keep_the_long_name_and_each_import_reaches_its_own(tmp_path: Path):
    files = {
        "a/common/store.py": _STORE,
        "a/main.py": _USE,
        "b/common/store.py": _STORE.replace("put", "push"),
        "b/main.py": _USE.replace("put", "push"),
    }
    _, tree = _scan(tmp_path, files)

    assert _owner_of(tree, "put") == "a/common/store/Store#"
    assert _owner_of(tree, "push") == "b/common/store/Store#"


def test_a_file_that_is_also_imported_by_its_long_name_keeps_it(tmp_path: Path):
    """Both spellings lead to the one file."""
    files = {
        "api/common/store.py": _STORE,
        "api/main.py": _USE,
        "jobs.py": (
            "import api.common.store\n\n\n"
            "def go(store: api.common.store.Store):\n    return store.push()\n"
        ),
    }
    _, tree = _scan(tmp_path, files)

    assert _classes(tree) == {"api/common/store/Store#"}
    assert _owner_of(tree, "put") == "api/common/store/Store#"
    assert _owner_of(tree, "push") == "api/common/store/Store#"


def test_a_whole_module_imported_by_its_short_name_reaches_the_file(tmp_path: Path):
    files = {
        "api/common/__init__.py": "",
        "api/common/store.py": _STORE,
        "api/main.py": (
            "import common.store\nfrom common.store import Store\nimport settings\n\n\n"
            "def run(s: common.store.Store):\n    return s.put(settings.NAME)\n"
        ),
        "api/settings.py": "NAME = 'x'\n",
        "jobs.py": "from api.common.store import Store\n",
    }
    _, tree = _scan(tmp_path, files)

    assert _owner_of(tree, "put") == "api/common/store/Store#"


def test_a_relative_import_out_of_the_folder_keeps_the_long_name(tmp_path: Path):
    """`from ..shared import x` runs only where the folder above is the package."""
    files = {
        "app/shared.py": "NAME = 1\n",
        "app/api/common/store.py": _STORE,
        "app/api/main.py": "from ..shared import NAME\nfrom common.store import Store\n",
    }
    _, tree = _scan(tmp_path, files)

    assert "app/api/main#" in {s for s in _symbols(tree)} or any(
        s.startswith("app/api/main") for s in _symbols(tree)
    )
    assert _classes(tree) == {"common/store/Store#"}


def test_a_changed_name_reads_the_file_again_and_nothing_else_does(tmp_path: Path):
    files = {
        "api/common/store.py": _STORE,
        "api/main.py": "X = 1\n",
        "api/other.py": "Y = 1\n",
        "zero.py": "Z = 1\n",
    }
    first, tree = _scan(tmp_path, files)
    assert _classes(tree) == {"api/common/store/Store#"}

    second, tree = _scan(tmp_path, {"api/main.py": _USE}, first.records)
    assert _classes(tree) == {"common/store/Store#"}
    # Every file below `api` has a new name; `zero.py` has not.
    assert second.reused == 1

    third, again = _scan(tmp_path, {}, second.records)
    assert third.reused == 4
    assert json.dumps([str(one) for one in again]) == json.dumps([str(one) for one in tree])
