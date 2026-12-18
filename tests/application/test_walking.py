"""`Reader`: the options of one kind of reader."""

from sextant.application.resolve.values.readers import (
    CALL,
    CHAIN,
    OBJECT_WALK,
    PRODUCER,
    PRODUCER_CALL,
    PRODUCER_CALLED_OBJECT,
    PRODUCER_OBJECT,
    TYPE,
    VALUE,
)
from sextant.application.resolve.values.walking import Reader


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
        "VALUE": (VALUE, set()),
        "CALL": (CALL, {"functions"}),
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
