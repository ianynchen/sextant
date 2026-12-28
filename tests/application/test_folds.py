"""`Code.fold` and `ValueIndex.fold` (`resolve/base/value_index.py`): a table a reader builds at
its first ask, and what a round of the receiver binding does to it."""

import gc
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from weakref import ref

import pytest
import test_fastapi_routes
from indexes import index_of
from test_fastapi_routes import _resolved

from fixture_python import FIXTURES
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import Code, ValueIndex
from sextant.application.resolve.passes import receiver_binding
from sextant.application.resolve.values import (
    Walk,
    index_build,
    parameters,
    resolve_site,
    root_walks,
    shared_index,
    value_index,
)
from sextant.application.resolve.values import parameter_markers as markers
from sextant.application.resolve.values.hand_offs import _read_hand_offs
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

libraries = test_fastapi_routes.libraries


@contextmanager
def _made() -> Iterator[tuple[list[ref], list[ref]]]:
    """Weak references to every index made inside, and to the `Code` of each, in order."""
    indexes: list[ref] = []
    codes: list[ref] = []
    built = ValueIndex.__init__

    def recorded(self, *args, **named):
        built(self, *args, **named)
        indexes.append(ref(self))
        codes.append(ref(self.code))

    with patch.object(ValueIndex, "__init__", recorded):
        yield indexes, codes


def _alive(made: list[ref]) -> list[int]:
    return [at for at, one in enumerate(made) if one() is not None]


def _orders(tmp_path: Path, libraries) -> Resolve:
    """A run over `fixtures/orders-fastapi`, resolved once, with the shipped catalogs."""
    source = FIXTURES / "orders-fastapi" / "app"
    files = {one.name: one.read_text(encoding="utf-8") for one in source.glob("*.py")}
    return Resolve(_resolved(tmp_path, libraries, files), YamlCatalogSource(catalogs_dir()).load())


def test_a_fold_is_built_once_for_each_index():
    index, other = index_of(), index_of()
    asked: list[object] = []

    def table(held):
        asked.append(held)
        return [held]

    assert index.fold(table) is index.fold(table)
    assert index.code.fold(table) is index.code.fold(table)
    other.fold(table)

    assert asked == [index, index.code, other]


def test_an_index_refuses_a_write_after_it_is_built():
    """A round makes a new index (`after_round`); one built is never changed in place."""
    index = index_of()

    with pytest.raises(AttributeError):
        index.calls = index.calls
    with pytest.raises(AttributeError):
        index._folds = {}


def test_the_stated_words_are_a_frozen_copy_of_the_catalog():
    """A write into a stated word fails at once, and never reaches the catalog (OI-629)."""
    catalog = SimpleNamespace(
        not_hand_offs=("n",),
        hand_off_effects=({"owner": "a", "hands_to": [{"owner": "b"}]},),
        returns_arguments=({"form": "f", "owner": "o", "method": "m", "arg": 0},),
        bean_models={"m": {"recipe_calls": [{"owner": "x"}]}},
        value_annotations=("v",),
    )

    stated = index_build._stated(SimpleNamespace(catalogs=[catalog]), frozenset())

    assert stated.bean_models["m"]["recipe_calls"] == ({"owner": "x"},)
    with pytest.raises(TypeError):
        stated.bean_models["m"]["k"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        stated.hand_off_effects[0]["hands_to"][0]["owner"] = "c"
    with pytest.raises(TypeError):
        stated.returns_arguments[0]["form"] = "g"  # type: ignore[index]
    assert catalog.bean_models == {"m": {"recipe_calls": [{"owner": "x"}]}}
    assert stated.bean_models["m"] is not catalog.bean_models["m"]
    assert stated.hand_off_effects[0] is not catalog.hand_off_effects[0]


def test_an_index_builds_no_table_that_nobody_asked_for(tmp_path: Path, libraries):
    """A table is built at the first ask. The index alone has none, and the walk of a written
    text does not read the hand-offs, one pass over every call site: the walk of a value does,
    because a call the value is handed to may change it. The shipped catalogs state a hand-off
    that `hands_to` a listener, whose bodies are read off the hand-offs too: at the first stated
    hand-off a walk meets, not when the index is built."""
    program = {
        "main.py": "def keep(v):\n    return v\n"
        "def run():\n    keep('/a')\n    made = open('b')\n    keep(made)\n"
    }
    catalogs = YamlCatalogSource(catalogs_dir()).load()
    run = Resolve(_resolved(tmp_path, libraries, program), catalogs)
    index = shared_index(run)
    text, value = (site for site in index.calls.rows if site["name"] == "keep")

    assert any(effect.get("hands_to") for effect in catalogs[0].hand_off_effects)
    assert (index._folds, index.code._folds) == ({}, {})

    assert resolve_site(index, text)[0].slots[0].value == "/a"
    assert _read_hand_offs not in index.code._folds

    resolve_site(index, value)
    assert _read_hand_offs in index.code._folds


def test_a_round_keeps_the_folds_of_the_code_and_drops_those_of_the_index():
    index = index_of()
    of_the_code, of_the_index = index.code.fold(lambda code: []), index.fold(_table)

    after, _ = index.after_round(index.call_edges, frozenset({"read"}))

    assert after.code is index.code
    assert list(after.code._folds.values()) == [of_the_code]
    assert after.fold(_table) is not of_the_index


def _table(index: ValueIndex) -> list[object]:
    return []


def test_a_new_table_is_one_function():
    """An addition is one place: a table over the call sites and a table over the call edges are
    each one function in this file, asked through `fold`. A round builds the second again, and
    the first stays the same object."""
    index = index_of(sites={("a", 0): {"name": "f"}}, reached=frozenset({("a", 0)}))

    def by_name(code: Code) -> dict[str, tuple[str, int]]:
        return {str(row["name"]): key for key, row in code.calls.sites.items()}

    built: list[ValueIndex] = []

    def reached_count(of: ValueIndex) -> int:
        built.append(of)
        return len(of.call_edges.reached)

    sites, edges = index.code.fold(by_name), index.fold(reached_count)
    after, _ = index.after_round(index.call_edges, frozenset())

    assert (sites, edges) == ({"f": ("a", 0)}, 1)
    assert after.code.fold(by_name) is sites
    assert after.fold(reached_count) == 1
    assert after.call_edges is index.call_edges
    assert built == [index, after]


def test_a_round_carries_a_fold_that_says_how():
    """`carried` gets the table and what the round changed, and gives the next index's: in the
    round after that one too."""
    index = index_of()

    def carried(table: list[object], changed: frozenset[object]) -> list[object]:
        return [*table, changed]

    index.fold(_table, carried=carried)
    second, _ = index.after_round(index.call_edges, frozenset({1}))
    third, _ = second.after_round(index.call_edges, frozenset({2}))

    assert index.fold(_table) == []
    assert second.fold(_table) == [frozenset({1})]
    assert third.fold(_table) == [frozenset({1}), frozenset({2})]


def test_a_round_compares_a_fold_that_says_how():
    """`compared` gets this index's table and the one the round builds for the next index, and
    what it answers is part of what the round changed. The next index reads that table: one
    build for each index."""
    index = index_of()
    built: list[int] = []

    def table(of: ValueIndex) -> int:
        built.append(1)
        return len(built)

    index.fold(table, compared=lambda old, new: frozenset({(old, new)}))
    after, changed = index.after_round(index.call_edges, frozenset({"edge"}))

    assert changed == {"edge", (1, 2)}
    assert after.fold(table) == 2
    assert len(built) == 2


def test_a_fold_is_carried_or_compared_not_both():
    """A round compares a fold on the next index's own build and carries one from this index's
    table: one table cannot be both, so a fold that says both is refused at the first ask."""
    index = index_of()

    with pytest.raises(AssertionError, match="carried or compared"):
        index.fold(_table, carried=lambda table, changed: table, compared=lambda old, new: set())


def test_an_index_is_free_when_it_is_dropped(tmp_path: Path, libraries):
    """`analyze` raises the thresholds of the garbage collector, so an index in a reference
    circle stays in memory for as long as the collector does not run. With it off, the index
    of a round is gone when the next round starts, and nothing is left of the last one when
    the binding is over."""
    run = _orders(tmp_path, libraries)
    walk, at_start = receiver_binding._walk, []

    def walked(*args):
        at_start.append(len(_alive(indexes)))
        return walk(*args)

    gc.collect()
    gc.disable()
    try:
        with _made() as (indexes, codes), patch.object(receiver_binding, "_walk", walked):
            receiver_binding.bind_until_settled(run)
    finally:
        gc.enable()

    assert at_start == [1, 1]
    assert (_alive(indexes), _alive(codes)) == ([], [])


def test_the_markers_are_asked_while_they_are_built(tmp_path: Path, libraries):
    """`marked`'s default is a parameter of the function that writes it, so the walk that reads
    its marker reaches that parameter, which asks for its own markers. That ask gets none and
    starts no second build: each parameter is read once, and has its marker afterwards."""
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
    index = value_index(run)
    held = index.fold(markers.markers_read)
    asked, read = [], []

    def asking(walk, held, key):
        asked.append((key, held.building, found := markers_of(walk, held, key)))
        return found

    def reading(walk, body, values, *rest):
        read.append(values)
        return read_one(walk, body, values, *rest)

    markers_of, read_one = markers.markers_of, markers._read
    with patch.object(parameters, "markers_of", asking), patch.object(markers, "_read", reading):
        found = root_walks.parameter_markers(index)

    named = {key[0].split("#", 1)[1].split("(")[0]: key for key in found}
    assert asked == [(named["outer"], True, ())]
    assert len(read) == len(markers.parameter_values(index.code)) == 2
    assert [len(found[key]) for key in named.values()] == [1, 1]
    assert markers.markers_of(Walk(index, deps=[]), held, named["outer"]) == found[named["outer"]]


def test_a_fold_of_the_code_reads_facts_alone(tmp_path: Path, libraries):
    """The binding writes the derived tables again between two asks, so a table of the `Code`
    that read one would hold another binding than its records. `Workspace.once` refuses such a
    read, and builds again each table a resolve asked for."""
    asked: dict[tuple[Code, object], None] = {}
    fold = Code.fold

    def recorded(self, build):
        asked[self, build] = None
        return fold(self, build)

    with patch.object(Code, "fold", recorded):
        _orders(tmp_path, libraries)

    assert {build.__name__ for _, build in asked} == {
        "AttributeStores",
        "ClassReads",
        "Overloads",
        "StatedReturns",
        "PossibleClasses",
        "TypeReads",
        "_constructed",
        "_own_calls",
        "Getters",
        "_hands_on",
        "_heirs",
        "_injected",
        "_never_return",
        "_parameter_values",
        "_read_hand_offs",
        "_recipe_calls",
        "_settings_fields",
        "_stated_hand_offs",
        "_yielded_values",
    }
    for code, build in asked:
        code.workspace.once(lambda _, code=code, build=build: build(code))
    with pytest.raises(ValueError, match="not a query over facts"):
        code.workspace.once(lambda _: code.workspace.query("bound_receivers"))
