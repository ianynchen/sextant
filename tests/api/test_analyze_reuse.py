"""A re-run reuses what did not change (OI-325; D00 §2: "the source file is the unit of
incremental reuse"; D01 §7). Every case analyses one project twice into one workspace, the
second time after a change, and compares that workspace with a fresh analysis of the changed
project: the fact files byte for byte, every table, and `metadata.json`. A reused fact must be
what a fresh scan writes, or the reuse is a wrong value (user ruling 2026-11-02).

Which files were reused is read off the fact files' modification times: a file the second run
kept is the first run's file, untouched. Whether the resolve ran is counted at the stage.

The project is built in `tmp_path`: a `pyproject.toml`, four module files, and a `.venv`
holding the one library it declares, `greet`. `shop/api.py` imports `shop.util`, which does
not exist at first: `from shop import util` is then the member `util` of `shop`, and once
`shop/util.py` exists it is the module, so adding that file changes `shop/api.py`'s facts
without touching its bytes.
"""

import json
import shutil
from pathlib import Path

import duckdb
import pytest

from sextant import api, resources
from sextant.api import analysis
from sextant.application.stages import analyze as stage

_FILES = {
    "shop/__init__.py": "",
    "shop/models.py": "class Order:\n    def total(self) -> int:\n        return 1\n",
    "shop/api.py": (
        "from greet import hello\n"
        "from shop import util\n"
        "from shop.models import Order\n"
        "\n"
        "\n"
        "def handle():\n"
        "    hello()\n"
        "    util.ping()\n"
        "    return Order().total()\n"
    ),
    "shop/service.py": "from shop.api import handle\n\n\ndef run():\n    return handle()\n",
}
# The workspace tables that say how the workspace was built, not what the module is: the
# second run's and a fresh run's may differ there and nowhere else.
_HOW_IT_WAS_BUILT = {"scan_reuse", "resolve_stamp"}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _install(
    site: Path, version: str, source: str = "def hello() -> str:\n    return 'hi'\n"
) -> None:
    """`greet` as an installer leaves it: its file, and a `.dist-info` whose `RECORD`
    lists it."""
    for old in site.glob("greet-*.dist-info"):
        for file in old.iterdir():
            file.unlink()
        old.rmdir()
    info = site / f"greet-{version}.dist-info"
    _write(info / "METADATA", f"Metadata-Version: 2.1\nName: greet\nVersion: {version}\n\n")
    _write(site / "greet" / "__init__.py", source)
    _write(site / "greet" / "py.typed", "")
    record = ["greet/__init__.py,sha256=x,1", "greet/py.typed,,"]
    record += [f"{info.name}/METADATA,,", f"{info.name}/RECORD,,"]
    _write(info / "RECORD", "\n".join(record) + "\n")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    _write(
        root / "pyproject.toml",
        '[project]\nname = "shop"\nversion = "1.0.0"\ndependencies = ["greet"]\n',
    )
    for relative, text in _FILES.items():
        _write(root / relative, text)
    _write(root / ".venv" / "pyvenv.cfg", "home = /usr/bin\nversion_info = 3.12.4\n")
    _install(root / ".venv" / "lib" / "python3.12" / "site-packages", "1.0")
    return root


@pytest.fixture
def resolves(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry per resolve the stage ran."""
    ran: list[int] = []
    real = stage.resolve

    def counted(*args, **kwargs):
        ran.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(stage, "resolve", counted)
    return ran


def _analyze(project: Path, workspace: Path) -> None:
    api.analyze(project, options=api.AnalyzeOptions(workspace_dir=workspace))


def _fact_files(workspace: Path) -> dict[str, bytes]:
    facts = workspace / "facts"
    return {
        path.relative_to(facts).as_posix(): path.read_bytes()
        for path in sorted(facts.rglob("*"))
        if path.is_file()
    }


def _modified(workspace: Path) -> dict[str, int]:
    facts = workspace / "facts"
    return {
        path.relative_to(facts).as_posix(): path.stat().st_mtime_ns
        for path in sorted(facts.rglob("*.jsonl"))
    }


def _tables(workspace: Path) -> dict[str, list[tuple[object, ...]]]:
    connection = duckdb.connect(str(workspace / "workspace.duckdb"), read_only=True)
    try:
        names = [
            str(name)
            for (name,) in connection.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' ORDER BY table_name"
            ).fetchall()
        ]
        tables: dict[str, list[tuple[object, ...]]] = {}
        for name in names:
            if name in _HOW_IT_WAS_BUILT:
                continue
            columns = {
                str(column)
                for (column,) in connection.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
                    [name],
                ).fetchall()
            }
            if "seq" in columns:
                # `seq` is the rowid a load gave a fact (`schema.sql`'s `symbols`), and a
                # workspace loaded twice numbers on from its first load: its ORDER is the
                # contract, so the rows are compared in that order without the number.
                rows = connection.execute(f"SELECT * EXCLUDE (seq) FROM {name} ORDER BY seq")
                tables[name] = rows.fetchall()
            else:
                rows = connection.execute(f"SELECT * FROM {name}")
                tables[name] = sorted(rows.fetchall(), key=repr)
        return tables
    finally:
        connection.close()


def _assert_same_as_fresh(project: Path, warm: Path, tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    _analyze(project, fresh)
    assert _fact_files(warm) == _fact_files(fresh)
    assert _tables(warm) == _tables(fresh)
    assert json.loads((warm / "metadata.json").read_text()) == json.loads(
        (fresh / "metadata.json").read_text()
    )


def _rewritten(before: dict[str, int], after: dict[str, int]) -> set[str]:
    """The fact files the second run wrote: new ones, and old ones whose time moved."""
    return {name for name, when in after.items() if before.get(name) != when}


_MODULE_DOCUMENTS = {"module.jsonl", "__type_headers__.jsonl"}


def test_no_change_reuses_every_file_and_keeps_the_resolve(
    project: Path, tmp_path: Path, resolves: list[int]
):
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) <= _MODULE_DOCUMENTS
    assert len(resolves) == 1
    _assert_same_as_fresh(project, warm, tmp_path)


def test_one_file_edited_rereads_that_file_alone(
    project: Path, tmp_path: Path, resolves: list[int]
):
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(project / "shop" / "service.py", "def run():\n    return 2\n")
    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {"shop/service.py.jsonl"}
    assert len(resolves) == 2
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_file_another_imports_edited_in_a_body_rereads_that_file_alone(
    project: Path, tmp_path: Path
):
    """`shop/api.py` imports `Order` from `shop/models.py` and reads that file's HEADER
    (round 1, user choice A) and nothing of its bodies, so changing a body leaves
    `shop/api.py`'s facts as they were — which the comparison with a fresh run proves rather
    than assumes."""
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(
        project / "shop" / "models.py",
        "class Order:\n    def total(self) -> int:\n        return 2\n",
    )
    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {"shop/models.py.jsonl"}
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_file_another_imports_edited_in_its_header_rereads_its_importers(
    project: Path, tmp_path: Path
):
    """A signature `shop/api.py` read changes (`total`'s declared return): every file that
    read that header is read again, and the result is a fresh run's."""
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(
        project / "shop" / "models.py",
        "class Order:\n    def total(self) -> str:\n        return 'a'\n",
    )
    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {
        "shop/models.py.jsonl",
        "shop/api.py.jsonl",
    }
    _assert_same_as_fresh(project, warm, tmp_path)


# A module-level type alias in `shop/models.py` and a parameter annotated with it in
# `shop/service.py` (plan 2026-11-08 N2): the parameter's type and annotation value are read
# through `shop/models.py`'s header.
_ALIASED_MODELS = (
    "from typing import Annotated\n"
    "class Order:\n    def total(self) -> int:\n        return 1\n"
    "class Invoice:\n    pass\n"
    "OrderRef = Annotated[Order, 'ref']\n"
)
_ALIASED_SERVICE = "from shop.models import OrderRef\n\n\ndef run(o: OrderRef):\n    return 1\n"


def test_editing_an_alias_rereads_the_files_that_import_it(project: Path, tmp_path: Path):
    """`OrderRef` changes what it is an alias of: `shop/service.py`, whose parameter is typed
    by it, is read again, and its facts are a fresh run's."""
    _write(project / "shop" / "models.py", _ALIASED_MODELS)
    _write(project / "shop" / "service.py", _ALIASED_SERVICE)
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(
        project / "shop" / "models.py",
        _ALIASED_MODELS.replace("Annotated[Order, ", "Annotated[Invoice, "),
    )
    _analyze(project, warm)

    rewritten = _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS
    assert {"shop/models.py.jsonl", "shop/service.py.jsonl"} <= rewritten
    assert "Invoice#" in (warm / "facts" / "shop" / "service.py.jsonl").read_text()
    _assert_same_as_fresh(project, warm, tmp_path)


def test_editing_an_alias_rereads_a_file_that_reads_it_through_another_alias(
    project: Path, tmp_path: Path
):
    """`shop/service.py` imports `Ref` from `shop/more.py`, an alias of `shop/models.py`'s
    `OrderRef`: editing `OrderRef` alone re-reads `shop/service.py`, whose parameter's type
    the chain ends at."""
    _write(project / "shop" / "models.py", _ALIASED_MODELS)
    _write(
        project / "shop" / "more.py",
        "from typing import Annotated\nfrom shop.models import OrderRef\n"
        "Ref = Annotated[OrderRef, 'more']\n",
    )
    _write(
        project / "shop" / "service.py",
        "from shop.more import Ref\n\n\ndef run(o: Ref):\n    return 1\n",
    )
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(
        project / "shop" / "models.py",
        _ALIASED_MODELS.replace("Annotated[Order, ", "Annotated[Invoice, "),
    )
    _analyze(project, warm)

    assert "shop/service.py.jsonl" in _rewritten(before, _modified(warm))
    assert "Invoice#" in (warm / "facts" / "shop" / "service.py.jsonl").read_text()
    _assert_same_as_fresh(project, warm, tmp_path)


def test_editing_a_factorys_class_rereads_the_files_that_call_its_name(
    project: Path, tmp_path: Path
):
    """`shop/routing.py` binds `Made` to a call of `shop/kit.py`'s factory, written to return
    `type[Order]`, and `shop/service.py` constructs `Made`. Editing the factory's return to
    `type[Invoice]` re-reads `shop/service.py`, whose construction then names `Invoice`
    (ruling R17), as a fresh run does."""
    _write(project / "shop" / "models.py", _ALIASED_MODELS)
    _write(
        project / "shop" / "kit.py",
        "from shop.models import Invoice, Order\n\n\ndef make() -> type[Order]:\n"
        "    return Order\n",
    )
    _write(project / "shop" / "routing.py", "from shop.kit import make\n\nMade = make()\n")
    _write(
        project / "shop" / "service.py",
        "from shop.routing import Made\n\n\ndef run():\n    return Made()\n",
    )
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)
    assert "shop/models/Order#" in (warm / "facts" / "shop" / "service.py.jsonl").read_text()

    _write(
        project / "shop" / "kit.py",
        "from shop.models import Invoice, Order\n\n\ndef make() -> type[Invoice]:\n"
        "    return Invoice\n",
    )
    _analyze(project, warm)

    assert "shop/service.py.jsonl" in _rewritten(before, _modified(warm))
    written = (warm / "facts" / "shop" / "service.py.jsonl").read_text()
    assert "shop/models/Invoice#" in written
    assert "shop/models/Order#" not in written
    _assert_same_as_fresh(project, warm, tmp_path)


def test_editing_a_body_beside_an_alias_rereads_only_that_file(project: Path, tmp_path: Path):
    """A body of `shop/models.py` changes and its alias does not: only that file is read
    again."""
    _write(project / "shop" / "models.py", _ALIASED_MODELS)
    _write(project / "shop" / "service.py", _ALIASED_SERVICE)
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(project / "shop" / "models.py", _ALIASED_MODELS.replace("return 1", "return 2"))
    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {"shop/models.py.jsonl"}
    _assert_same_as_fresh(project, warm, tmp_path)


def test_one_file_added_rereads_it_and_every_file_whose_import_it_changes(
    project: Path, tmp_path: Path
):
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _write(project / "shop" / "util.py", "def ping():\n    pass\n")
    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {
        "shop/util.py.jsonl",
        "shop/api.py.jsonl",
    }
    _assert_same_as_fresh(project, warm, tmp_path)


def test_one_file_deleted_takes_its_facts_with_it(project: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _write(project / "shop" / "util.py", "def ping():\n    pass\n")
    _analyze(project, warm)

    (project / "shop" / "util.py").unlink()
    _analyze(project, warm)

    assert "shop/util.py.jsonl" not in _fact_files(warm)
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_library_version_changed_in_the_environment_rereads_every_file(
    project: Path, tmp_path: Path
):
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    _install(project / ".venv" / "lib" / "python3.12" / "site-packages", "2.0")
    _analyze(project, warm)

    assert set(_rewritten(before, _modified(warm))) >= {f"{name}.jsonl" for name in _FILES}
    _assert_same_as_fresh(project, warm, tmp_path)


@pytest.mark.parametrize("stamp", ["SEXTANT_VERSION", "FACT_SCHEMA_VERSION"])
def test_a_version_bump_rereads_every_file_and_resolves_again(
    project: Path, tmp_path: Path, resolves: list[int], monkeypatch: pytest.MonkeyPatch, stamp: str
):
    from sextant.egress.render import metadata
    from sextant.ingress.extract.python import scanner

    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    # Every module that stamps the version, as a release moves them all.
    bumped = "9.9.9" if stamp == "SEXTANT_VERSION" else 99
    for module in (scanner, stage, metadata):
        monkeypatch.setattr(module, stamp, bumped)
    _analyze(project, warm)

    assert set(_rewritten(before, _modified(warm))) >= {f"{name}.jsonl" for name in _FILES}
    assert len(resolves) == 2
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_file_newly_ignored_is_dropped_as_a_fresh_run_drops_it(project: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(project, warm)

    _write(project / ".sextantignore", "shop/service.py\n")
    _analyze(project, warm)

    assert "shop/service.py.jsonl" not in _fact_files(warm)
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_catalog_model_edited_resolves_again(
    project: Path, tmp_path: Path, resolves: list[int], monkeypatch: pytest.MonkeyPatch
):
    """Every file under the catalogs is knowledge the resolve reads: a model folder beside
    the catalogs (`server-models/`) edited must re-run it (OI-325 fix round 1)."""
    catalogs = tmp_path / "catalogs"
    shutil.copytree(resources.catalogs_dir(), catalogs)
    monkeypatch.setattr(analysis, "catalogs_dir", lambda root=None: catalogs)
    warm = tmp_path / "warm"
    _analyze(project, warm)

    model = catalogs / "server-models" / "spring-boot.yml"
    model.write_text(model.read_text() + "# edited\n")
    _analyze(project, warm)

    assert len(resolves) == 2
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_code_file_changed_rereads_every_file_and_resolves_again(
    project: Path, tmp_path: Path, resolves: list[int], monkeypatch: pytest.MonkeyPatch
):
    """The code digest is in both keys (`resources.code_identity`, which every file of the
    package moves: `tests/test_sextant_resources.py`), so a changed code file — a
    derivation's `.sql` as much as a `.py` — re-reads every file and resolves again."""
    from sextant.ingress.extract.python import scanner

    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)

    for module in (analysis, scanner):
        monkeypatch.setattr(module, "code_identity", lambda: "sha256:another build")
    _analyze(project, warm)

    assert set(_rewritten(before, _modified(warm))) >= {f"{name}.jsonl" for name in _FILES}
    assert len(resolves) == 2
    _assert_same_as_fresh(project, warm, tmp_path)


def test_a_record_that_cannot_be_read_rereads_its_file(project: Path, tmp_path: Path):
    """A record whose detail is not what this build writes — a damaged row, or an older
    format — is not a reason to stop: its file is read again (OI-325 fix round 1)."""
    warm = tmp_path / "warm"
    _analyze(project, warm)
    before = _modified(warm)
    connection = duckdb.connect(str(warm / "workspace.duckdb"))
    try:
        connection.execute("UPDATE scan_reuse SET detail = 'not json' WHERE target LIKE '%api%'")
        connection.execute("UPDATE scan_reuse SET detail = '{}' WHERE target LIKE '%models%'")
    finally:
        connection.close()

    _analyze(project, warm)

    assert _rewritten(before, _modified(warm)) - _MODULE_DOCUMENTS == {
        "shop/api.py.jsonl",
        "shop/models.py.jsonl",
    }
    _assert_same_as_fresh(project, warm, tmp_path)


# The type-header pass (D01 §7 "Reuse", ruling R19): `greet` declares classes, and a module
# file names one, so the header document holds library types and their bases.
_GREET_CLASSES = (
    "class Base:\n    pass\n\n\n"
    "class Other:\n    pass\n\n\n"
    "class Greeter(Base):\n    pass\n\n\n"
    "class Waver(Other):\n    pass\n\n\n"
    "def hello() -> str:\n    return 'hi'\n"
)
_HEADERS = "__type_headers__.jsonl"


@pytest.fixture
def typed(project: Path) -> Path:
    """The project with `greet` declaring classes and `shop/greeting.py` naming one."""
    _install(project / ".venv" / "lib" / "python3.12" / "site-packages", "1.0", _GREET_CLASSES)
    _write(
        project / "shop" / "greeting.py",
        "from greet import Greeter\n\n\ndef make() -> Greeter:\n    return Greeter()\n",
    )
    return project


@pytest.fixture
def library_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One entry per library module a scan reads: each module the libraries look up for the
    first time, whatever then reads it (a header, a name, a signature)."""
    from sextant.ingress.extract.python import libraries

    read: list[str] = []
    real = libraries.Libraries.table

    def counted(self, module):
        if module not in self._tables:
            read.append(module)
        return real(self, module)

    monkeypatch.setattr(libraries.Libraries, "table", counted)
    return read


def _header_symbols(workspace: Path) -> list[str]:
    lines = (workspace / "facts" / _HEADERS).read_text().splitlines()[1:]
    return [
        json.loads(line)["symbol"] for line in lines if json.loads(line)["kind"] == "type_header"
    ]


def test_a_warm_run_reads_no_library_file(typed: Path, tmp_path: Path, library_reads: list[str]):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    assert library_reads, "the first run reads the library's headers"
    assert any("Greeter" in symbol for symbol in _header_symbols(warm))
    library_reads.clear()

    _analyze(typed, warm)

    assert library_reads == []


def test_an_edit_naming_no_new_type_keeps_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)

    # A body edit: the file names the same types as before.
    _write(
        typed / "shop" / "service.py",
        "from shop.api import handle\n\n\ndef run():\n    handle()\n    return handle()\n",
    )
    _analyze(typed, warm)

    assert "shop/service.py.jsonl" in _rewritten(before, _modified(warm))
    assert _HEADERS not in _rewritten(before, _modified(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_reused_headers_equal_a_fresh_run(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)

    _analyze(typed, warm)

    assert _HEADERS not in _rewritten(before, _modified(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_a_library_upgrade_rereads_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)

    # 2.0 moves `Greeter` onto another base: its header must say so.
    _install(
        typed / ".venv" / "lib" / "python3.12" / "site-packages",
        "2.0",
        _GREET_CLASSES.replace("class Greeter(Base)", "class Greeter(Other)"),
    )
    _analyze(typed, warm)

    assert _HEADERS in _rewritten(before, _modified(warm))
    assert any("Other" in symbol for symbol in _header_symbols(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_a_newly_named_library_type_rereads_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    assert not any("Waver" in symbol for symbol in _header_symbols(warm))
    before = _modified(warm)

    _write(
        typed / "shop" / "service.py",
        "from greet import Waver\n\n\ndef run() -> Waver:\n    return Waver()\n",
    )
    _analyze(typed, warm)

    assert _HEADERS in _rewritten(before, _modified(warm))
    assert any("Waver" in symbol for symbol in _header_symbols(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_a_header_record_that_cannot_be_read_rereads_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)
    connection = duckdb.connect(str(warm / "workspace.duckdb"))
    try:
        connection.execute(f"UPDATE scan_reuse SET detail = '{{}}' WHERE target = '{_HEADERS}'")
    finally:
        connection.close()

    _analyze(typed, warm)

    assert _HEADERS in _rewritten(before, _modified(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_deleting_the_file_that_names_a_type_rereads_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)

    (typed / "shop" / "greeting.py").unlink()
    _analyze(typed, warm)

    assert _HEADERS in _rewritten(before, _modified(warm))
    assert not any("Greeter" in symbol for symbol in _header_symbols(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_an_edit_that_stops_naming_a_type_rereads_the_headers(typed: Path, tmp_path: Path):
    warm = tmp_path / "warm"
    _analyze(typed, warm)
    before = _modified(warm)

    _write(typed / "shop" / "greeting.py", "def make() -> int:\n    return 1\n")
    _analyze(typed, warm)

    assert _HEADERS in _rewritten(before, _modified(warm))
    assert not any("Greeter" in symbol for symbol in _header_symbols(warm))
    _assert_same_as_fresh(typed, warm, tmp_path)


def test_a_scan_that_dies_leaves_no_reuse_record_and_the_next_run_rereads_everything(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The crash-safety of reuse rests on an ORDER nothing else pins: records
    cleared before the scan, written back after it. Reversed, a killed scan
    would keep stale records vouching for fact files it never finished, and
    the next run would silently keep them."""
    from sextant.ingress.extract.python.scanner import PythonScanner

    warm = tmp_path / "warm"
    _analyze(project, warm)
    connection = duckdb.connect(str(warm / "workspace.duckdb"), read_only=True)
    try:
        (recorded,) = connection.execute("SELECT count(*) FROM scan_reuse").fetchone()
    finally:
        connection.close()
    assert recorded > 0, "the first run must record something, or the emptiness below is vacuous"

    def dies(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("killed mid-scan")

    monkeypatch.setattr(PythonScanner, "scan", dies)
    with pytest.raises(RuntimeError):
        _analyze(project, warm)
    monkeypatch.undo()

    connection = duckdb.connect(str(warm / "workspace.duckdb"), read_only=True)
    try:
        assert connection.execute("SELECT count(*) FROM scan_reuse").fetchone() == (0,)
    finally:
        connection.close()

    before = _modified(warm)
    _analyze(project, warm)
    assert _rewritten(before, _modified(warm)) == set(_modified(warm))
    _assert_same_as_fresh(project, warm, tmp_path)
