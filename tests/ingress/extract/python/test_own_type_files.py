"""A type file of the project's own (`store.pyi` beside `store.py`): it states the types, and the
source says what exists and what runs."""

from pathlib import Path

from test_import_root import _write

from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import CallSiteFact, SymbolFact
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.extract.python.scanner import PythonScanner

_STORE = """class One:
    def go(self): ...


class Store:
    def get(self):
        return load()

    def plain(self):
        pass


Held = dict
"""
_TYPES = """from typing import TypeVar, overload
T = TypeVar("T")
class One: ...
class Store:
    @overload
    def get(self) -> One: ...
    @overload
    def get(self, at: int) -> str: ...
    def plain(self) -> One: ...
    def absent(self) -> One: ...
class Held(dict[str, T]): ...
def _check() -> None:
    Store().get().go()
"""


def _project(folder: Path, types: str = _TYPES) -> Path:
    _write(
        folder,
        {
            "pyproject.toml": '[project]\nname = "app"\nversion = "1"\n',
            "app/__init__.py": "",
            "app/store.py": _STORE,
            "app/store.pyi": types,
            "app/use.py": "from app.store import Store\ndef f(s: Store):\n    s.plain().go()\n",
        },
    )
    return folder


def _scan(repository: Path, out: Path, previous=()):
    request = ScanRequest(
        module_id="app",
        coordinates="app",
        version="1",
        classes_dir=repository,
        out_dir=out,
        previous=tuple(previous),
    )
    return PythonScanner().scan(request), read_fact_tree(out)


def _symbols(tree) -> dict[str, list[SymbolFact]]:
    found: dict[str, list[SymbolFact]] = {}
    for _, _, facts in tree:
        for fact in facts:
            if isinstance(fact, SymbolFact) and "app/store" in fact.symbol:
                found.setdefault(bare_descriptor(fact.symbol).split("(")[0], []).append(fact)
    return found


def test_the_type_file_types_what_the_source_defines(tmp_path: Path):
    _, tree = _scan(_project(tmp_path / "repo"), tmp_path / "facts")
    symbols = _symbols(tree)
    (plain,) = symbols["app/store/Store#plain"]
    assert plain.signature is not None and plain.signature.returns is not None
    assert plain.signature.returns.symbol == "app/store/One#"
    assert len(symbols["app/store/Store#get"]) == 3
    # A name the source gives a class of the language is the class the type file writes for it.
    assert "app/store/Held#" in symbols


def test_a_member_only_the_type_file_has_does_not_exist(tmp_path: Path):
    _, tree = _scan(_project(tmp_path / "repo"), tmp_path / "facts")
    assert "app/store/Store#absent" not in _symbols(tree)


def test_no_line_is_one_of_the_type_file_and_no_code_of_it_runs(tmp_path: Path):
    _, tree = _scan(_project(tmp_path / "repo"), tmp_path / "facts")
    last = len(_STORE.splitlines())
    lines = {name: [f.line_start for f in facts] for name, facts in _symbols(tree).items()}
    assert max(max(each) for each in lines.values()) <= last
    assert lines["app/store/Store#get"] == [6, 6, 6]
    assert lines["app/store/Held#"] == [13]
    callers = {
        bare_descriptor(fact.caller).split("(")[0]
        for _, document, facts in tree
        for fact in facts
        if isinstance(fact, CallSiteFact) and not document.header_only
    }
    assert "app/store#_check" not in callers


def test_a_change_of_the_type_file_reads_the_source_and_its_users_again(tmp_path: Path):
    repository = _project(tmp_path / "repo")
    first, _ = _scan(repository, tmp_path / "facts")
    same, _ = _scan(repository, tmp_path / "facts", first.records)
    assert same.reused == same.documents
    _project(repository, _TYPES.replace("def plain(self) -> One", "def plain(self) -> str"))
    second, tree = _scan(repository, tmp_path / "facts", first.records)
    assert second.reused == same.reused - 2
    (plain,) = _symbols(tree)["app/store/Store#plain"]
    assert plain.signature.returns.symbol == "builtins/str#"


def test_a_source_with_a_type_file_may_hold_an_expression_with_a_body(tmp_path: Path):
    """The `body` of `a if b else c` and of a lambda is one expression, not a list."""
    repository = _project(tmp_path / "repo")
    store = repository / "app" / "store.py"
    store.write_text(_STORE + "pick = lambda a: 1 if a else 2\n")
    _, tree = _scan(repository, tmp_path / "facts")
    assert "app/store/Store#plain" in _symbols(tree)
