"""`Reader`: the options of one kind of reader; `AskerFrames`: an object walk's own frames."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_fastapi_routes
from fixture_module import write_fixture_module_fact
from resolving import resolve_site, value_index
from test_fastapi_routes import _resolved
from test_values import _HELPER_A, _HELPER_B, _at, _document, _object_facts

from flow_facts import straight_line
from sextant.application.resolve import values
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import LITERAL, Answer, Reached, Trail
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.values import core
from sextant.application.resolve.values.asker_frames import AskerFrames
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.kept_decorators import KeptDecorators
from sextant.application.resolve.values.objects import Objects
from sextant.application.resolve.values.own_object import OwnObject
from sextant.application.resolve.values.parameter_markers import (
    markers_of,
    markers_read,
    parameter_values,
)
from sextant.application.resolve.values.returns import Returns
from sextant.application.resolve.values.terms import (
    PARAMETER,
    READ_CALLEES,
    READ_CALLERS,
    Frames,
    Position,
    Window,
)
from sextant.application.resolve.values.walking import (
    CALL_READER,
    CHAIN,
    OBJECT_WALK,
    PRODUCER,
    PRODUCER_CALL,
    PRODUCER_CALLED_OBJECT,
    PRODUCER_OBJECT,
    TYPE,
    TYPE_OF_BODIES,
    VALUE_READER,
    Reader,
    Walking,
)
from sextant.domain.factfile import write_fact_file
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

libraries = test_fastapi_routes.libraries


def test_a_default_reader_is_the_value_walk():
    reader = Reader()

    assert reader.identities == ()
    assert reader.declared == frozenset()
    assert reader.branches is True
    assert reader.along_receivers is False
    assert reader.past_accessors is None
    assert reader.which_object is False
    assert reader.configuring == frozenset()
    assert reader.stop_at_parameters_of == frozenset()
    assert reader.parameters_apart is False
    assert reader.counting is None
    assert reader.read_sites == frozenset()
    assert reader.functions is False
    assert reader.kept_functions is False
    assert reader.declared_sites == frozenset()
    assert reader.declared_types is False
    assert reader.written_first is False
    assert isinstance(Reader(declared={("a", "b")}).declared, frozenset)
    assert Reader(identities=[{"a": 1}]).identities == ({"a": 1},)


def test_every_set_option_is_held_as_a_frozenset():
    reader = Reader(
        configuring={("o", "n", "d")},
        stop_at_parameters_of={"m"},
        read_sites={("m", 1)},
        declared_sites={("m", 2)},
    )

    assert isinstance(reader.configuring, frozenset)
    assert isinstance(reader.stop_at_parameters_of, frozenset)
    assert isinstance(reader.read_sites, frozenset)
    assert isinstance(reader.declared_sites, frozenset)


def test_each_reader_kind_has_the_flags_its_callers_passed():
    """One constant per combination of flags the callers passed (measured on 89d58ddc): each
    flag it sets, and every other at its default."""
    flags = (
        "parameters_apart",
        "functions",
        "kept_functions",
        "which_object",
        "declared_types",
        "written_first",
        "along_receivers",
    )
    expected = {
        "VALUE_READER": (VALUE_READER, set()),
        "CALL_READER": (CALL_READER, {"functions", "kept_functions"}),
        "OBJECT_WALK": (OBJECT_WALK, {"which_object"}),
        "PRODUCER": (PRODUCER, {"parameters_apart"}),
        "PRODUCER_CALL": (PRODUCER_CALL, {"parameters_apart", "functions"}),
        "PRODUCER_OBJECT": (PRODUCER_OBJECT, {"parameters_apart", "which_object"}),
        "PRODUCER_CALLED_OBJECT": (
            PRODUCER_CALLED_OBJECT,
            {"parameters_apart", "functions", "kept_functions", "which_object"},
        ),
        "TYPE": (
            TYPE,
            {
                "parameters_apart",
                "functions",
                "kept_functions",
                "which_object",
                "declared_types",
                "written_first",
            },
        ),
        "TYPE_OF_BODIES": (
            TYPE_OF_BODIES,
            {"parameters_apart", "functions", "kept_functions", "which_object", "declared_types"},
        ),
        "CHAIN": (CHAIN, {"parameters_apart", "along_receivers"}),
    }

    for name, (reader, on) in expected.items():
        for flag in flags:
            assert getattr(reader, flag) is (flag in on), (name, flag)
        assert reader.branches is True, name
        assert reader == Reader(**{flag: True for flag in on}), name


@pytest.fixture
def objects(tmp_path: Path) -> DuckDbWorkspace:
    """The program of `test_values.py`'s `objects`."""
    facts = tmp_path / "facts"
    write_fact_file(facts / "objects.jsonl", _document(), straight_line(_object_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def test_an_object_walk_reads_its_own_frames(objects, monkeypatch):
    """`cronOf(r)` reads `r.getCron()`, and `helperA` and `helperB` call it on
    two rows (`test_one_getter_in_a_helper_reads_each_callers_own_object_on_one_index`). Each
    object walk keeps its own `AskerFrames`, `base` the depth of the frames it was started in,
    and the root walk's records no read of an asker's frames: it has none."""
    walks: list[core.Walk] = []
    # Per object walk: the count of walks built when it was asked for, and how many frames it was
    # started in.
    started: list[tuple[int, int]] = []
    built, walked = core.Walk.__init__, Objects._objects_walked

    def walk_init(self: core.Walk, *args: Any, **named: Any) -> None:
        walks.append(self)
        built(self, *args, **named)

    def objects_walked(self: Objects, owner: Any, site: Any, frames: Any, asking: Any) -> Any:
        started.append((len(walks), len(frames)))
        return walked(self, owner, site, frames, asking)

    monkeypatch.setattr(core.Walk, "__init__", walk_init)
    monkeypatch.setattr(Objects, "_objects_walked", objects_walked)
    index = value_index(objects)
    roots = [len(walks)]
    first = resolve_site(objects, _at(objects, _HELPER_A, 3), index)
    roots.append(len(walks))
    second = resolve_site(objects, _at(objects, _HELPER_B, 3), index)

    assert [binding.slots[0].value for binding in first] == ["A"]
    assert [binding.slots[0].value for binding in second] == ["B"]
    assert len(started) >= 2
    # The object walk of an ask is the first walk built after it whose reader is `OBJECT_WALK`
    # (it carries the stop set `declared` of its call).
    object_walks = [
        next(w for w in walks[at:] if replace(w.reader, declared=frozenset()) == OBJECT_WALK)
        for at, _ in started
    ]
    for walk, (_, depth) in zip(object_walks, started, strict=True):
        assert isinstance(walk.asker_frames, AskerFrames)
        assert walk.asker_frames.base == depth
    for at in roots:
        assert walks[at].asker_frames.base is None
        assert walks[at].asker_frames.reads == []
    held = [walk.asker_frames for walk in object_walks] + [walks[at].asker_frames for at in roots]
    assert len({id(frames) for frames in held}) == len(held)


def test_a_walk_started_inside_hands_its_reads_to_the_asker(tmp_path: Path, libraries):
    """A walk started inside a walk records its reads on the asker's stack. On the program of
    `test_folds.py`'s `test_the_markers_are_asked_while_they_are_built`: `marked`, a parameter
    of `inner`, names its recipe through its default, `given`: the walk that reads its marker
    is started inside the walk reading `marked`, reaches `given`, a parameter of `outer`, and
    reads the callers of `outer`. That read is the asker's too: a binding round that changes
    the callers of `outer` drops what `marked` answered."""
    program = {
        "main.py": "from fastapi import Depends\n"
        "def own():\n    return 1\n"
        "def handed():\n    return 2\n"
        "def outer(given=Depends(own)):\n"
        "    def inner(marked=given):\n        return marked\n"
        "    return inner\n"
        "made = outer(Depends(handed))\n"
    }
    run = Resolve(_resolved(tmp_path, libraries, program), YamlCatalogSource(catalogs_dir()).load())
    index = values.value_index(run)
    named = {key[0].split("#", 1)[1].split("(")[0]: key for key in parameter_values(index.code)}
    record: set[Any] = set()

    core.Walk(index, deps=[record]).resolve((PARAMETER, *named["outer$inner"]), (), ())

    assert (READ_CALLERS, named["outer"][0]) in record


def test_the_first_ask_for_markers_records_only_that_parameters_reads(tmp_path: Path, libraries):
    """The first ask for one parameter's markers builds every parameter's (`built_markers`):
    each keeps its own reads (`MarkersRead.kept`), and the asker records the reads of the
    parameter it asked for alone. `marked`'s markers read the callers of `outer`, `second`'s
    those of `other_outer`."""
    program = {
        "main.py": "from fastapi import Depends\n"
        "def own():\n    return 1\n"
        "def outer(given=Depends(own)):\n"
        "    def inner(marked=given):\n        return marked\n"
        "    return inner\n"
        "def other_outer(other=Depends(own)):\n"
        "    def other_inner(second=other):\n        return second\n"
        "    return other_inner\n"
        "made = outer(Depends(own))\n"
        "other_made = other_outer(Depends(own))\n"
    }
    run = Resolve(_resolved(tmp_path, libraries, program), YamlCatalogSource(catalogs_dir()).load())
    index = values.value_index(run)
    named = {key[0].split("#", 1)[1].split("(")[0]: key for key in parameter_values(index.code)}
    record: set[Any] = set()

    markers_of(core.Walk(index, deps=[record]), index.fold(markers_read), named["outer$inner"])

    assert (READ_CALLERS, named["outer"][0]) in record
    assert (READ_CALLERS, named["other_outer"][0]) not in record


class _StubWalk:
    """A `Walking` with no `Walk`: `resolve` answers `fixed`, `depends` records what it is
    handed. Every member of the Protocol is here, so a change of `Walking` shows in this class.
    The parts read three members of `index` when they are built or asked: `code.fold` (the
    tables a part folds in its constructor; the parts built here use none of them, so `{}`),
    `call_edges.callees` and `declared.coroutines` (what `Returns.runs_coroutines` reads)."""

    def __init__(self, index: Any, fixed: tuple[Reached, ...]) -> None:
        self._index, self._fixed = index, fixed
        self.read: list[Any] = []
        self.reader = VALUE_READER
        self.cuts = self.own_cycles = 0
        self.answers: tuple[str, int] | None = None
        self.asker_frames = AskerFrames()

    @property
    def index(self) -> Any:
        return self._index

    @property
    def deps(self) -> list[set[Any]]:
        return [set()]

    def resolve(self, position: Position, trail: Trail, frames: Frames) -> tuple[Reached, ...]:
        return self._fixed

    def entry(self, *args: Any) -> tuple[Reached, ...]:
        raise NotImplementedError

    def entered_window(self, callee: str, parameter: int) -> tuple[Window, ...]:
        raise NotImplementedError

    def not_kept(self, question: tuple[str, int] | None = None) -> None:
        raise NotImplementedError

    def depends(self, read: Any) -> None:
        self.read.append(read)

    def depended(self, site: tuple[str, int]) -> tuple[str, ...]:
        raise NotImplementedError

    def at(self, site: Any, slot: int | str) -> tuple[Reached, ...]:
        raise NotImplementedError

    def of_site(self, *args: Any) -> tuple[Reached, ...]:
        raise NotImplementedError

    def inside(self, reader: Reader, **named: Any) -> Walking:
        raise NotImplementedError


class _AsyncSource:
    """A part written in the test file alone: it takes a `Walking` and, by name, one part
    (`Returns`); it asks the walk what a position holds and the part whether a call runs
    coroutines."""

    def __init__(self, walk: Walking, returns: Returns) -> None:
        self._walk = walk
        self._returns = returns

    def of(self, position: Position, site: tuple[str, int]) -> tuple[Any, bool]:
        reached = self._walk.resolve(position, (), ())
        self._walk.depends(("async_source", site))
        return reached[0][1].value, self._returns.runs_coroutines(site)


def test_a_new_part_is_one_class():
    """The design's "An addition is one place", for the walk: a part defined in this file
    alone is built from a `Walking` and one existing part, and asked, with no `Walk`, no index
    build and nothing of `src` edited."""
    index = SimpleNamespace(
        code=SimpleNamespace(fold=lambda build: {}),
        call_edges=SimpleNamespace(
            callees={("m", 1): ("async_a", "async_b"), ("m", 2): ("async_a", "plain")}
        ),
        declared=SimpleNamespace(coroutines={"async_a", "async_b"}),
    )
    stub = _StubWalk(index, (((), Answer(kind=LITERAL, value="fixed")),))
    walk: Walking = stub
    # The annotation checks nothing at run time and mypy does not read tests: this does. The
    # Protocol's members are its public names (`typing.get_protocol_members` is 3.13+).
    wanted = {name for name in (*vars(Walking), *Walking.__annotations__) if name[0] != "_"}
    # `read` is the stub's own record, not a member of `Walking`.
    assert {name for name in dir(stub) if name[0] != "_"} - {"read"} == wanted
    decided, types = Decided(walk, AskerFrames()), AttributeTypes(walk)
    own = OwnObject.__new__(OwnObject)  # asked for no object here
    part = _AsyncSource(walk, Returns(walk, decided, types, KeptDecorators(walk), own))

    assert part.of((PARAMETER, "m", 0), ("m", 1)) == ("fixed", True)
    assert part.of((PARAMETER, "m", 0), ("m", 2)) == ("fixed", False)
    assert stub.read == [
        ("async_source", ("m", 1)),
        (READ_CALLEES, ("m", 1)),
        ("async_source", ("m", 2)),
        (READ_CALLEES, ("m", 2)),
    ]
