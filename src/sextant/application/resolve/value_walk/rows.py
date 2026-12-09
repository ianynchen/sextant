"""Reads one fact row into the names the value walk uses."""

import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from sextant.application.resolve.dispatch import Dispatch
from sextant.application.resolve.value_index import (
    _UNPACKED_MAPPING,
    _UNPACKED_SEQUENCE,
    LITERAL,
    SYMBOL,
    Answer,
)
from sextant.application.resolve.value_walk.terms import (
    _END_OF_BODY,
    _LAMBDA,
    _NAMED_AFTER,
    _TUPLE,
    RECEIVER,
)
from sextant.application.resolve.written_types import bound_owner
from sextant.domain.symbols import (
    bare_descriptor,
    field_type,
    method_name,
    owner_of,
    with_method_name,
)


def unpacked_may_fill(arguments: Sequence[Mapping[str, Any]], kind: str | None) -> bool:
    """Whether a call's unpacked argument may fill a parameter of `kind` that no written
    argument fills (`parameter_slots`' `UNFILLED`), by Python's calling rule: a `*` value fills
    positional places, so a `positional_only` or `positional` parameter; a `**` mapping fills
    names, so a `positional` or `keyword_only` one. Where one may, the call does not leave the
    parameter to its default."""
    keywords = {entry.get("keyword") for entry in arguments}
    by_place = kind in ("positional_only", "positional") and _UNPACKED_SEQUENCE in keywords
    by_name = kind in ("positional", "keyword_only") and _UNPACKED_MAPPING in keywords
    return by_place or by_name


def held_at_end(body: str, entry: Mapping[str, Any]) -> Mapping[str, Any]:
    """A call row holding one argument, `entry`, a value of `body`'s frame, at the end of
    `body`, where no call of it sits: for a reader of a value no call is handed, such as a
    parameter's default (`parameter_markers`), to read it through `producer_paths`. A `def`
    runs after its defaults are made, so the `escapes` window is the rest of the body, as
    `_Walk._default` reads the same value."""
    return {"caller": body, "ordinal": _END_OF_BODY, "arguments": [entry]}


def defining_body(symbol: str, declared: AbstractSet[str]) -> str | None:
    """The method whose body runs the `def` of method `symbol`, and so evaluates its default
    and its annotation (D00 §5a, ruling R15), read from the naming rule D00 §5a and M03 state:

    - a name with no `$` is a module function or a method: its owner's `<clinit>` (the module
      or the class body);
    - `outer$inner` is a function nested in `outer`: `outer`;
    - `lambda$<method>$<n>` is a lambda in `<method>`: `<method>`.

    A Python name holds no `$`, so the split is exact. `static` and `new` name a body
    (`<clinit>`, `<init>`), and a function may also be named `static` or `new`: where both
    are `declared`, the body is not known and the answer is None."""
    if owner_of(bare_descriptor(symbol)) is None:
        return None
    name = method_name(symbol)
    if name.startswith(_LAMBDA):
        outer = name.removeprefix(_LAMBDA).rpartition("$")[0]
    elif "$" in name:
        outer = name.rpartition("$")[0]
    else:
        return with_method_name(symbol, "<clinit>")
    named = [
        with_method_name(symbol, one)
        for one in dict.fromkeys((_NAMED_AFTER.get(outer, outer), outer))
    ]
    found = [one for one in named if one in declared]
    return found[0] if len(found) == 1 else None


def argument_reference(value: Any, *, spelled: bool) -> Any:
    """`value` if it is an argument reference a catalog may write, else None: `argN` where
    `spelled` (a capture's spelling) or an integer where not (a `*_arg` key's), or either
    mapping form `{keyword: name}` / `{arg: N, keyword: name}` (design
    2026-11-06-reading-decorators §3a). A mapping with any other key, a keyword that is not an
    identifier, or a position that is not a non-negative integer is no reference."""
    if isinstance(value, Mapping):
        keyword, position = value.get("keyword"), value.get("arg", 0)
        if (
            set(value) <= {"arg", "keyword"}
            and isinstance(keyword, str)
            and keyword.isidentifier()
            and isinstance(position, int)
            and not isinstance(position, bool)
            and position >= 0
        ):
            return value
        return None
    if spelled:
        return value if isinstance(value, str) and re.fullmatch(r"arg\d+", value) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _named(bare: str) -> tuple[str, str]:
    """A field or a method as `(owner, name)`, the name a `def` binds."""
    return (str(owner_of(bare)), method_name(bare))


def named_type(symbol: str, dispatch: Dispatch | None) -> str | None:
    """`_Walk._named_type`'s rule, for a reader with no walk: the type a binding declared as
    no field names, where it names one the workspace declares or holds a header for."""
    bare = bare_descriptor(symbol)
    if dispatch is None or bare in dispatch.scanned:
        return None
    named = field_type(bare)
    if named is None or (named not in dispatch.scanned and named not in dispatch.headers):
        return None
    return named


def _is_tuple(entry: Mapping[str, Any]) -> bool:
    """Whether an argument-grammar entry is a written tuple (D00 §5 `array`, its class)."""
    return entry.get("kind") == "array" and entry.get("symbol") == _TUPLE


def _slots_of(site: Mapping[str, Any]) -> list[int | str]:
    """Which positions this site HAS. The arguments by index, and the receiver where the
    facts name one — `receiver` is the value id it came from and `receiver_parameter` the
    enclosing method's parameter index when it is one (D00 §5); a call that names neither
    has no receiver to resolve, and a static call never does. A `getstatic` receiver carries
    both its id and `receiver_field`, so it needs no test of its own here."""
    arguments = site["arguments"] or []
    slots: list[int | str] = list(range(len(arguments)))
    if site.get("receiver") is not None or site.get("receiver_parameter") is not None:
        slots.append(RECEIVER)
    return slots


def _call_of(row: Mapping[str, Any]) -> tuple[str, str, str]:
    """A site's call as `configuring` names it: owner, name and descriptor, so one overload
    declared to return its receiver never stands for another."""
    return (str(row.get("owner")), str(row["name"]), str(row.get("descriptor")))


def called_function(answer: Answer) -> str | None:
    """The body a call of a function value runs (ruling R29): a `symbol` literal naming a
    METHOD, which only the call reader (`producer_paths(..., functions=True)`) answers a
    function value with. None for anything else, a type among them."""
    if answer.kind != LITERAL or answer.literal_kind != SYMBOL:
        return None
    named = str(answer.value)
    # A method descriptor ends with its parameter list: `app/a#f(sig_…).`.
    return named if named.endswith(").") else None


def _callable(answer: Answer) -> bool:
    """Whether a call of the value runs a body the walk names: a function (`called_function`)
    or a class (`class_object`, ruling R37)."""
    return called_function(answer) is not None or (
        answer.class_object and bound_owner(answer) is not None
    )


def _constructs(writer: str | None, field: str) -> bool:
    """Whether `writer` is a constructor of the type that declares `field`: a write there,
    made without a parameter, is what every instance of the type holds."""
    return (
        writer is not None
        and owner_of(bare_descriptor(writer)) == owner_of(field)
        and method_name(bare_descriptor(writer)) == "<init>"
    )
