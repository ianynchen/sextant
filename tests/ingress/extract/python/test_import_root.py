"""The derived import root (spec 2026-11-06 §3e, D3; research G4 §A15): a module folder whose
build files name no import root, and whose files import each other by the module's full path
from an ancestor folder (`backend.pipeline.transcription.processor`), is run from that ancestor,
so its files are named from there. Every tree is built in `tmp_path`; nothing is imported or
run."""

from pathlib import Path

from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import CallSiteFact, SymbolFact
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.extract.python.scanner import PythonScanner

_MEMBER = "backend/pipeline/transcription"
_PYPROJECT = (
    '[project]\nname = "transcription"\nversion = "0.1.0"\n\n[tool.setuptools]\npackages = []\n'
)
_PROCESSOR = "class P:\n    def go(self):\n        return 1\n"
_MAIN = (
    "from backend.pipeline.transcription.processor import P\n"
    "\n"
    "\n"
    "def run(p: P):\n"
    "    return p.go()\n"
)


def _write(repository: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = repository / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _tree(repository: Path, main: str = _MAIN) -> None:
    _write(
        repository,
        {
            "backend/__init__.py": "",
            "backend/pipeline/__init__.py": "",
            f"{_MEMBER}/pyproject.toml": _PYPROJECT,
            f"{_MEMBER}/main.py": main,
            f"{_MEMBER}/processor.py": _PROCESSOR,
        },
    )


def _scan(repository: Path, out: Path, previous=()):
    report = PythonScanner().scan(
        ScanRequest(
            module_id="transcription",
            coordinates=".",
            version=".",
            classes_dir=repository / _MEMBER,
            out_dir=out,
            ignore=IgnoreRules.load(repository),
            previous=tuple(previous),
        )
    )
    return report, read_fact_tree(out)


def _types(tree) -> set[str]:
    return {
        bare_descriptor(fact.symbol)
        for _, _, facts in tree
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


def test_full_path_self_imports_give_the_prefix(tmp_path: Path):
    _tree(tmp_path / "repo")

    report, tree = _scan(tmp_path / "repo", tmp_path / "facts")

    assert "backend/pipeline/transcription/processor/P#" in _types(tree)
    assert _owner_of(tree, "go") == "backend/pipeline/transcription/processor/P#"
    assert not any("two names" in note for note in report.uncovered)


def test_mixed_self_imports_keep_the_root(tmp_path: Path):
    """Review Focus 3: a short-name self-import beside a full-path one says the module is run
    in two ways, so the root stays the module folder and a note says why."""
    _tree(tmp_path / "repo", "import processor\n" + _MAIN)

    report, tree = _scan(tmp_path / "repo", tmp_path / "facts")

    assert "processor/P#" in _types(tree)
    assert not any(symbol.startswith("backend/") for symbol in _types(tree))
    assert [note for note in report.uncovered if "two names" in note] == [
        (
            f"{_MEMBER}/main.py:1 imports `processor`, {_MEMBER}/main.py:2 imports "
            "`backend.pipeline.transcription.processor.P`: the module's own files by two names, "
            "so the module folder stays its import root"
        )
    ]


def test_a_library_with_the_same_first_name_is_not_a_root(tmp_path: Path):
    """The import spells the module's own path, or its first folder, but what follows is no
    file of the module: a library that shares the name, never a self-import."""
    _tree(
        tmp_path / "repo",
        "import backend.other\nfrom backend.pipeline.transcription.missing import X\n",
    )

    _, tree = _scan(tmp_path / "repo", tmp_path / "facts")

    assert "processor/P#" in _types(tree)
    assert not any(symbol.startswith("backend/") for symbol in _types(tree))


def test_the_prefix_is_part_of_the_reuse_key(tmp_path: Path):
    """`processor.py` does not change, but its name does when the prefix appears: it is read
    again, never kept under its old name."""
    repository = tmp_path / "repo"
    _tree(repository, "import processor\n" + _MAIN)
    first, _ = _scan(repository, tmp_path / "facts")

    _write(repository, {f"{_MEMBER}/main.py": _MAIN})
    second, tree = _scan(repository, tmp_path / "facts", first.records)

    assert second.reused == 0
    assert "backend/pipeline/transcription/processor/P#" in _types(tree)
    assert "processor/P#" not in _types(tree)
