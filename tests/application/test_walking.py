"""`Reader`: the options of one kind of reader; `AskerFrames`: an object walk's own frames."""

from pathlib import Path
from typing import Any

import pytest
from fixture_module import write_fixture_module_fact
from resolving import resolve_site, value_index
from test_values import _HELPER_A, _HELPER_B, _at, _document, _object_facts

from flow_facts import straight_line
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.values import core
from sextant.application.resolve.values.asker_frames import AskerFrames
from sextant.application.resolve.values.objects import Objects
from sextant.application.resolve.values.walking import (
    CALL_READER,
    CHAIN,
    OBJECT_WALK,
    PRODUCER,
    PRODUCER_CALL,
    PRODUCER_CALLED_OBJECT,
    PRODUCER_OBJECT,
    TYPE,
    VALUE_READER,
    Reader,
)
from sextant.domain.factfile import write_fact_file
from sextant.storage.duckdb.workspace import DuckDbWorkspace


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
    assert reader.declared_sites == frozenset()
    assert reader.declared_types is False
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
    flags = ("parameters_apart", "functions", "which_object", "declared_types", "along_receivers")
    expected = {
        "VALUE_READER": (VALUE_READER, set()),
        "CALL_READER": (CALL_READER, {"functions"}),
        "OBJECT_WALK": (OBJECT_WALK, {"which_object"}),
        "PRODUCER": (PRODUCER, {"parameters_apart"}),
        "PRODUCER_CALL": (PRODUCER_CALL, {"parameters_apart", "functions"}),
        "PRODUCER_OBJECT": (PRODUCER_OBJECT, {"parameters_apart", "which_object"}),
        "PRODUCER_CALLED_OBJECT": (
            PRODUCER_CALLED_OBJECT,
            {"parameters_apart", "functions", "which_object"},
        ),
        "TYPE": (TYPE, {"parameters_apart", "functions", "which_object", "declared_types"}),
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
    """Review Focus 2. `cronOf(r)` reads `r.getCron()`, and `helperA` and `helperB` call it on
    two rows (`test_one_getter_in_a_helper_reads_each_callers_own_object_on_one_index`). Each
    object walk keeps its own `AskerFrames`, `base` the depth of the frames it was started in,
    and the root walk's records no read of an asker's frames: it has none."""
    walks: list[core.Walk] = []
    # Per object walk: its place in `walks`, and how many frames it was started in.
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
    for at, depth in started:
        assert isinstance(walks[at].asker_frames, AskerFrames)
        assert walks[at].asker_frames.base == depth
    for at in roots:
        assert walks[at].asker_frames.base is None
        assert walks[at].asker_frames.reads == []
    held = [walks[at].asker_frames for at, _ in started] + [walks[at].asker_frames for at in roots]
    assert len({id(frames) for frames in held}) == len(held)
