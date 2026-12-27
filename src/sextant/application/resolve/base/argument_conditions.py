"""Reads the one condition a catalog states about a call's argument: `{arg, equals}`."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.domain.symbols import type_descriptor

_LITERALS = frozenset({"string", "number", "boolean"})


@dataclass(frozen=True)
class WrittenAs:
    """`{arg, equals}`: the argument `arg` is written as `equals`, a literal, or a value the code
    names (`builtins.Ellipsis`, which is `...`)."""

    arg: Any
    equals: str | int | float | bool

    def written(self, arguments: list[Any]) -> bool:
        """Whether the call may write the argument, in an unpacked value too."""
        return argument_slot(arguments, self.arg) is not None

    def holds(self, arguments: list[Any]) -> bool | None:
        """Whether the call writes the argument as `equals`: False where it does not write it,
        None where what it writes is not read."""
        slot = argument_slot(arguments, self.arg)
        if slot is None:
            return False
        return None if slot == UNPACKED_SLOT else self.is_written(arguments[slot])

    def is_written(self, argument: Mapping[str, Any]) -> bool | None:
        """`holds`, for the argument itself."""
        kind, value = argument.get("kind"), argument.get("value")
        if kind == "null":
            return False
        if kind in _LITERALS:
            # A literal of the value's own kind: `1` is not `True`.
            return type(value) is type(self.equals) and value == self.equals
        return True if self.symbol is not None and argument.get("symbol") == self.symbol else None

    @property
    def symbol(self) -> str | None:
        """The symbol of the value `equals` names (D00 §5's `field` kind); None where `equals`
        can name none."""
        owner, _, name = self.equals.rpartition(".") if isinstance(self.equals, str) else ("",) * 3
        return f"{type_descriptor(owner)}{name}." if owner and name else None


def condition_of(declared: Mapping[str, Any] | None) -> WrittenAs | None:
    """A declared condition, whose form the loader has checked; None where none is declared."""
    return None if declared is None else WrittenAs(declared["arg"], declared["equals"])
