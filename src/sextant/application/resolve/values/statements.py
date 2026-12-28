"""Reads what the catalogs state a library call returns (`Catalog.returns_arguments`)."""

from collections.abc import Mapping
from typing import Any

from sextant.application.resolve.base.argument_slots import argument_slot
from sextant.application.resolve.base.settings_fields import CONFIG_MODEL_FORM
from sextant.application.resolve.base.value_index import Code
from sextant.application.resolve.values.terms import (
    ENVIRONMENT_READ,
    INHERITED_FORMS,
    KEY_READ,
    RETURNS_NEW,
)


class StatedReturns:
    """What a stated library call does with one of its arguments, the keys a deployment sets
    that a call or an object reads, and the module's config model, as the catalogs state them
    (`Code.stated`). A fold of `Code`: it reads nothing a binding round changes, so its tables
    stay for as long as the `Code`."""

    def __init__(self, code: Code) -> None:
        returns_arguments = code.stated.returns_arguments
        # What a stated library call does with one of its arguments (`Catalog.returns_arguments`,
        # design 2026-11-06-reading-decorators §3d/§3e), `(owner, name)` -> `(form, position)`:
        # `returns`, `result_returns` or `result_calls` of its argument at that position. Read
        # by `StatedValues.stated_value`; empty, nothing is stated and the walk reads as before.
        self.by_call = {
            (str(entry["owner"]), str(entry["method"])): (str(entry["form"]), int(entry["arg"]))
            for entry in returns_arguments
            if entry["form"] not in (ENVIRONMENT_READ, KEY_READ, CONFIG_MODEL_FORM)
        }
        # The method names `by_call` has an entry for.
        self.names = frozenset(
            str(entry["method"]) for entry in returns_arguments if entry["form"] in INHERITED_FORMS
        )
        # The method names of every `by_call` entry (`StatedValues.named`).
        self.methods = frozenset(method for _, method in self.by_call)
        # `returns: { arg, element }`: the element of a written tuple argument the call returns.
        self.elements = {
            (str(entry["owner"]), str(entry["method"])): int(entry["element"])
            for entry in returns_arguments
            if entry.get("element") is not None
        }
        # The two-use entries (`returns_argument` stating `result_calls` and `result_returns` of
        # one argument, ruling R5/A1 of 2026-11-25): the form of a call that does not write the
        # argument `by_call` names (`of`).
        self.unwritten = {
            (str(entry["owner"]), str(entry["method"])): str(entry["unwritten"])
            for entry in returns_arguments
            if entry.get("unwritten") is not None
        }
        # `returns_new`: the type of the new object the call returns (ruled 2026-11-30).
        self.new = {
            (str(entry["owner"]), str(entry["method"])): str(entry["new"])
            for entry in returns_arguments
            if entry["form"] == RETURNS_NEW
        }
        # The calls that read a deployment-set key (`environment_reads` in `value-models/`),
        # `(owner, name)` -> `(key reference, default reference or None)`. Read by
        # `StatedValues.environment_read`; a literal default renders into the expression.
        self.environment_reads: Mapping[tuple[str, str], tuple[Any, Any]] = {
            (str(entry["owner"]), str(entry["method"])): (entry["arg"], entry.get("default"))
            for entry in returns_arguments
            if entry["form"] == ENVIRONMENT_READ
        }
        self.environment_names = frozenset(name for _, name in self.environment_reads)
        # The objects whose attribute read is the configuration key of that name (`key_reads` in
        # `value-models/`), by the descriptor the facts give the object. Read by `Walk.entry`
        # before any write of the field: the deployment selects what gives the value.
        self.key_reads = frozenset(
            str(entry["owner"]) for entry in returns_arguments if entry["form"] == KEY_READ
        )
        # The module's config model, as `config.with_config_model` hands it over (plan 3 Task 5),
        # None where it has none. Its `placeholders` are the delimiters: an environment read's
        # literal default renders after its `default_separator` (plan 3 ruling R25), so
        # `resolved_peers` reads it back with the same rule.
        self.model: Mapping[str, Any] | None = next(
            (entry for entry in returns_arguments if entry["form"] == CONFIG_MODEL_FORM), None
        )

    @property
    def placeholders(self) -> Mapping[str, Any] | None:
        """The delimiters of `model` (D02 §2i), None where the module has no config model."""
        return None if self.model is None else self.model["placeholders"]

    def of(self, row: Mapping[str, Any]) -> tuple[str, int] | None:
        """What a value model states the call `row` does with one of its arguments
        (`by_call`), `(form, position)`. An entry of two uses is read by the call: the form of
        a call that does not write that argument where this one does not."""
        key = (str(row.get("owner")), str(row["name"]))
        own = self.by_call.get(key)
        unwritten = self.unwritten.get(key)
        if own is None or unwritten is None:
            return own
        written = argument_slot(row["arguments"] or [], own[1])
        return (unwritten, own[1]) if written is None else own
