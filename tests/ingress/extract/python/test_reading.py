"""The shared state of one reading of a file (`reading.FileState`), which the jobs of the body
reader write and read (SEXTANT-603, part 6)."""

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import SymbolFact
from sextant.ingress.extract.python.body_reader import BodyReader
from sextant.ingress.extract.python.calls import FileContext
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.reading import FileState


def _context() -> FileContext:
    return FileContext("app/m", False, ModuleIndex(frozenset()), "p ", "d")


def test_a_method_has_one_set_of_counters():
    state = FileState(_context())
    assert state.body("m") is state.body("m")
    assert state.body("n") is not state.body("m")


def test_a_symbol_is_written_with_its_whole_name():
    state = FileState(_context())
    state.symbol("app/m#C#", ConstructKind.CLASS, "app/m#", 1, 2)
    assert len(state.facts) == 1
    written = state.facts[0]
    assert isinstance(written, SymbolFact)
    assert written.symbol == "p app/m#C#"
    assert written.enclosing == "p app/m#"
    assert written.document_id == "d"


def test_each_reading_has_its_own_state():
    first, second = BodyReader(_context(), set(), None), BodyReader(_context(), set(), None)
    assert first.state is not second.state
    assert first.state.facts is not second.state.facts


# What a read replaces: `Declarations.module` sets the first five, `Guards` sets the flag.
_REPLACED = ("hierarchy", "local_classes", "own_returns", "own_fields", "rereading")
_JOBS = (
    "awaits",
    "body_imports",
    "branches",
    "call_sites",
    "callees",
    "containers",
    "declarations",
    "expressions",
    "function_bodies",
    "function_declarations",
    "guards",
    "module_types",
    "names",
    "protocols",
    "statements",
    "stores",
    "written_returns",
)


def test_no_job_keeps_what_a_read_replaces():
    """A job that keeps the hierarchy when it is built reads the one the reading started
    with: library classes are then ordered again in each file. Each job reads it from
    `FileState` each time."""
    import ast
    from pathlib import Path

    import sextant.ingress.extract.python as package

    kept = []
    for job in _JOBS:
        tree = ast.parse((Path(package.__file__).parent / f"{job}.py").read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "__init__":
                kept += [f"{job}: {a.arg}" for a in node.args.args if a.arg in _REPLACED]
                kept += [
                    f"{job}: {ast.unparse(one)}"
                    for one in ast.walk(node)
                    if isinstance(one, ast.Assign)
                    and isinstance(one.value, ast.Attribute)
                    and one.value.attr in _REPLACED
                ]
    assert kept == []
