"""`Reader`: the options of one kind of reader."""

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
