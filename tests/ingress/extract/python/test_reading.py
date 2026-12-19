"""The shared state of one reading of a file (`reading.FileState`), which the jobs of the body
reader write and read (SEXTANT-603, part 6)."""

import ast
from pathlib import Path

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


def _keeps(one: ast.AST, constructor: bool) -> bool:
    """An assignment of what a read replaces, in a constructor or to a field of `self`."""
    return (
        isinstance(one, ast.Assign)
        and isinstance(one.value, ast.Attribute)
        and one.value.attr in _REPLACED
        and (constructor or any(_on_self(target) for target in one.targets))
    )


def _on_self(target: ast.expr) -> bool:
    return isinstance(target, ast.Attribute) and ast.unparse(target.value) == "self"


def _source(module: str) -> ast.Module:
    import sextant.ingress.extract.python as package

    return ast.parse((Path(package.__file__).parent / f"{module}.py").read_text("utf-8"))


def test_no_job_keeps_what_a_read_replaces():
    """A job that keeps the hierarchy when it is built reads the one the reading started
    with: library classes are then ordered again in each file. Each job reads it from
    `FileState` each time."""
    kept = []
    for job in _JOBS:
        for node in ast.walk(_source(job)):
            if isinstance(node, ast.FunctionDef):
                constructor = node.name == "__init__"
                if constructor:
                    kept += [f"{job}: {a.arg}" for a in node.args.args if a.arg in _REPLACED]
                kept += [
                    f"{job}: {ast.unparse(one)}"
                    for one in ast.walk(node)
                    if _keeps(one, constructor)
                ]
    assert kept == []


def test_the_reader_hands_no_job_what_a_read_replaces():
    """What the reader hands a job when it builds it is read once: only a `lambda` reads it
    again at each use."""
    tree = _source("body_reader")
    late = {
        id(one) for node in ast.walk(tree) if isinstance(node, ast.Lambda) for one in ast.walk(node)
    }
    handed = [
        ast.unparse(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in _REPLACED
        and isinstance(node.ctx, ast.Load)
        and id(node) not in late
    ]
    assert handed == []


def test_each_form_goes_to_the_method_written_for_it():
    """The tables are typed loosely, so the type checker does not see a form sent to a method
    written for another one."""
    import typing

    from sextant.ingress.extract.python import expressions, statements

    wrong = []
    for table in (expressions._READS, statements._STATEMENTS):
        for form, method in table.items():
            written = typing.get_type_hints(method)["node"]
            if form not in (typing.get_args(written) or (written,)):
                wrong.append(f"{form.__name__} -> {method.__name__}")
    assert wrong == []


# Every form of an expression and of a statement the reader dispatches on, the nodes it
# builds itself included (`list(x)`, `x[i] += v`, `type X = v`, `del x[i]`).
_EVERY_FORM = """
import json
from os import path

G = 1


def f():
    return 1


def g():
    return 2


type X = f()


class C:
    url: str = "x"

    def m(self, a, b=f()):
        x = [1, 2, *a]
        x[f()] += g()
        y = list(a)
        z = (1, *a)
        d = {"k": f(), **b}
        s = {f(), 2}
        t = f"v{a}" + "w"
        u = "{}-{}".format(a, b)
        n = a + b
        neg = -1
        nt = not f()
        lam = lambda q: q + 1
        w = a if f() else b
        o = a or g()
        aa = a and isinstance(a, str) and a.upper()
        if (v := f()) > 1:
            pass
        lc = [i for i in a if i]
        dc = {i: i for i in a}
        sc = {i for i in a}
        ge = (i for i in a)
        sub = a[0]
        sl = a[1:2]
        self.url == "x"
        cmp = a.b == "z"
        ...
        with open(a) as fh:
            fh.read()
        for i in a:
            if i:
                break
            continue
        else:
            g()
        while f():
            g()
        try:
            f()
        except ValueError as e:
            raise RuntimeError() from e
        finally:
            g()
        try:
            f()
        except* ValueError:
            g()
        match a:
            case [1, q] if q:
                f()
            case _:
                g()
        assert f(), "m"
        del a[0], b
        global G
        return a.c

    async def am(self, a):
        await a.go()
        async for i in a:
            pass
        async with a as b:
            pass
        r = await f()

    def gen(self):
        yield f()
        yield
"""


def test_the_facts_of_every_form_keep_their_order():
    """The facts of `_EVERY_FORM` as `main` cee4f6c3 wrote them, in order (part 6 turned the
    two `isinstance` chains into tables)."""
    import ast
    import json
    from pathlib import Path

    from sextant.ingress.extract.python.structure import file_facts

    tree = ast.parse(_EVERY_FORM)
    read = file_facts(tree, _context(), len(_EVERY_FORM.splitlines()))
    expected = json.loads(
        (Path(__file__).parent / "expected" / "every_form.json").read_text("utf-8")
    )
    assert [fact.model_dump(mode="json") for fact in read.facts] == expected


def test_a_reading_is_free_when_it_is_dropped():
    """The jobs hold their reader weakly, so a file's reading is freed when it is dropped, not
    when the garbage collector next runs: on py-zulip a strong one raised the peak by 10%."""
    import gc
    import weakref

    gc.disable()
    try:
        reader = BodyReader(_context(), set(), None)
        held = weakref.ref(reader)
        del reader
        assert held() is None
    finally:
        gc.enable()
