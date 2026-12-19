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
