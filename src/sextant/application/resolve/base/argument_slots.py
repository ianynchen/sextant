"""Which argument of a call fills which parameter of its callee, by the module's calling rule
(ruling R2), and which written argument a catalog's argument reference names."""

from collections.abc import Mapping, Sequence
from typing import Any

# A parameter no argument of a call can be said to fill (`Code.argument_slots`).
UNFILLED = -1
# The `keyword` D00 §5 writes on an argument unpacked from a mapping (`f(**options)`) and
# from a sequence (`f(*items)`).
UNPACKED_MAPPING = "**"
UNPACKED_SEQUENCE = "*"


def parameter_slots(
    arguments: Sequence[Mapping[str, Any]],
    parameters: Sequence[tuple[str | None, str | None]],
) -> tuple[int, ...]:
    """Which argument slot fills each parameter, `(name, kind)` in order (ruling R2 and the
    user's ruling A of 2026-11-06), by Python's calling rule (D00 §5a `Parameter.kind`):

    - the positional arguments fill the `positional_only` and `positional` parameters in
      order, and the extra ones go to the `var_positional` parameter;
    - a keyword fills the `positional` or `keyword_only` parameter of its name, and one naming
      none goes to the `var_keyword` parameter;
    - after a `*` argument (an unpacked sequence) no later positional argument's place is
      known, and a `**` argument (an unpacked mapping) may fill any parameter not yet filled.

    `UNFILLED` for every parameter none of this decides: one left to its default, one only
    an unpacked argument may fill, and a `var_positional` or `var_keyword` parameter (it holds
    what is left over, not one argument). A parameter with no kind fills by place, as a JVM
    one does."""
    filled = [UNFILLED] * len(parameters)
    by_place = [
        position
        for position, (_, kind) in enumerate(parameters)
        if kind in (None, "positional_only", "positional")
    ]
    by_name = {
        name: position
        for position, (name, kind) in enumerate(parameters)
        if name is not None and kind in (None, "positional", "keyword_only")
    }
    placed = 0
    unpacked_sequence = False
    for slot, entry in enumerate(arguments):
        keyword = entry.get("keyword")
        if keyword == UNPACKED_SEQUENCE:
            unpacked_sequence = True
        elif keyword is None:
            if not unpacked_sequence and placed < len(by_place):
                filled[by_place[placed]] = slot
            placed += 1
        elif keyword != UNPACKED_MAPPING:
            position = by_name.get(str(keyword))
            if position is not None and filled[position] == UNFILLED:
                filled[position] = slot
    return tuple(filled)


# The slot an argument reference names where an unpacked `*`/`**` value may be the argument
# (`argument_slot`): no argument the code writes can be said to be it. Not `UNFILLED`'s
# value, so a slot read from one is never taken for the other (`parameter_of`).
UNPACKED_SLOT = -2
# What a read at `UNPACKED_SLOT` says, for the reader that reports it (design
# 2026-11-06-reading-decorators §3a).
UNPACKED_DETAIL = "the argument may come from an unpacked `*`/`**` value"


# The reference of a value that no argument is: the object the call is made on (approved
# 2026-12-28, D4).
ON_RECEIVER = "receiver"
# The reference of every argument a call writes by place, each a value of its own (D4).
EACH_ARGUMENT = "all_strings"


def argument_slot(arguments: Sequence[Mapping[str, Any]], reference: Any) -> int | None:
    """Which written argument a catalog's argument reference names (design
    2026-11-06-reading-decorators §3a, approved): its index in `arguments`, None where the
    call writes no such argument, or `UNPACKED_SLOT` where an unpacked value may be it.

    A reference is a position `N` (an integer, or the capture spelling `argN`), `{keyword:
    name}`, or `{arg: N, keyword: name}` — Python's rule for a parameter that is positional or
    named: position N where the call writes more than N positional arguments, else the keyword.

    - A position counts the POSITIONAL arguments only. The facts write a call's positional
      arguments first, then its keyword ones (ruling R27), so counting every argument read
      `True` for `arg1` of `option("--dry-run", is_flag=True)`. A JVM argument has no
      `keyword`, so there a position is the index, as before.
    - A `*` argument at or before the position may hold it, and a missing keyword may be in a
      `**` argument: `UNPACKED_SLOT` for both.
    - `ON_RECEIVER` and `EACH_ARGUMENT` name no one argument."""
    if reference in (ON_RECEIVER, EACH_ARGUMENT):
        return None
    position, keyword = _reference_parts(reference)
    if position is not None:
        placed = 0
        for slot, entry in enumerate(arguments):
            written = entry.get("keyword")
            if written == UNPACKED_SEQUENCE:
                return UNPACKED_SLOT
            if written is None:
                if placed == position:
                    return slot
                placed += 1
        if keyword is None:
            return None
    if keyword is None:
        return None
    mapping = False
    for slot, entry in enumerate(arguments):
        written = entry.get("keyword")
        if written == keyword:
            return slot
        mapping = mapping or written == UNPACKED_MAPPING
    return UNPACKED_SLOT if mapping else None


def _reference_parts(reference: Any) -> tuple[int | None, str | None]:
    """`(position, keyword)` of a reference already checked at load (`argument_reference`)."""
    if isinstance(reference, Mapping):
        position = reference.get("arg")
        return (None if position is None else int(position)), str(reference["keyword"])
    if isinstance(reference, str):
        return int(reference.removeprefix("arg")), None
    return int(reference), None


def call_slots(
    arguments: Sequence[Mapping[str, Any]],
    parameters: Sequence[tuple[str | None, str | None]],
    through_class: bool,
) -> tuple[int, ...]:
    """`parameter_slots` for one call. A method called THROUGH ITS CLASS — `Base.__init__(self,
    x)`, `H.use(h, x)` — is handed its `self` as the first positional argument, which the
    declaration does not list (the receiver takes it on an instance call): so the call fills
    a leading `self` first, and the rest of the rule is unchanged."""
    if through_class:
        return parameter_slots(arguments, ((None, "positional_only"), *parameters))[1:]
    return parameter_slots(arguments, parameters)
