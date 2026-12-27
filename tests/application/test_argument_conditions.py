"""`{arg, equals}`: the one form in which a catalog states a condition on a call's argument."""

import pytest

from sextant.application.resolve.base.argument_conditions import WrittenAs


def _written(kind: str, value=None, symbol=None, keyword="mode"):
    return {"kind": kind, "value": value, "symbol": symbol, "keyword": keyword}


@pytest.mark.parametrize(
    ("equals", "arguments", "holds"),
    [
        ("open", [_written("string", "open")], True),
        ("open", [_written("string", "shut")], False),
        ("open", [], False),
        ("open", [_written("null")], False),
        # A name's value is not in the call; an unpacked mapping may hold the argument.
        ("open", [_written("field", symbol="app/a#MODE.")], None),
        ("open", [_written("unresolved", keyword="**")], None),
        # `1` is not `True`.
        (True, [_written("number", 1)], False),
        (True, [_written("boolean", True)], True),
        # A value the code names.
        ("lib.marks.Nothing", [_written("field", symbol="lib/marks#Nothing.")], True),
        ("lib.marks.Nothing", [_written("field", symbol="lib/marks#Other.")], None),
    ],
)
def test_a_condition_holds_where_the_argument_is_written_so(equals, arguments, holds):
    condition = WrittenAs({"keyword": "mode"}, equals)

    assert condition.holds(arguments) is holds
    assert condition.written(arguments) is bool(arguments)
