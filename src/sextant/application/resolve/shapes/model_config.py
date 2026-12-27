"""Merges a model's configuration over its bases (R2)."""

from dataclasses import dataclass, replace
from typing import Any

from sextant.application.resolve.base.class_names import makes_an_object
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.model_class_facts import (
    UNREAD,
    ClassFacts,
    argument_of,
    literal_of,
    written_closure_of,
)
from sextant.application.resolve.shapes.model_naming import Naming
from sextant.application.resolve.values import (
    PRODUCER,
    held_at_end,
    producer_paths,
)
from sextant.application.resolve.values.parameter_markers import call_ended_at, constructions

# The reader's key in the index's shared upward paths (`producer_paths(..., shared=)`): one per
# stop set, since a path's end depends on it.
_CONFIG_READER = "model_fields:config"

# A model's generator, as its configuration states it: none set, a known strategy word, a
# function no entry names, or a configuration not read.
NONE = ("none",)
_UNKNOWN = ("unknown",)
NOT_READ = ("not_read",)


@dataclass(frozen=True)
class _Config:
    """One class's configuration merged over its bases (R2): its generator, absent where no
    class on the way sets one, and whether a field is read under its name too (`by_name`,
    None where not read)."""

    generator: tuple[str, ...] | None
    by_name: bool | None
    # `open_when`'s argument: None where no class on the way writes it, True or False where
    # the last one writing it writes a listed literal or another, `UNREAD` where it is not
    # read (task 9c).
    opened: Any = None


class ModelConfig:
    """Merges a model's configuration over its bases (R2), each class folded once per pass.

    One per `ModelNames`, built from its naming, its index and its class facts."""

    def __init__(self, naming: Naming, index: ValueIndex, facts: ClassFacts) -> None:
        self.naming = naming
        self.index = index
        self.facts = facts
        self._configs: dict[str, _Config] = {}

    def generator(self, model: str, holder: str) -> tuple[str, ...] | None:
        """The first generator set on the way from `model` to `holder` (`model_fields`
        module docstring)."""
        for current in written_closure_of(model, self.facts.parents()):
            generator = self.config(current).generator
            if generator is not None and generator != NONE:
                return generator
            if current == holder:
                break
        return None

    def config(self, symbol: str) -> _Config:
        """`symbol`'s configuration merged over its written bases, the last base winning, then
        its own (R2). Folded once per class."""
        remembered = self._configs.get(symbol)
        if remembered is not None:
            return remembered
        # A cycle cannot be written in a language that runs; held while it is folded anyway.
        self._configs[symbol] = _Config(None, False)
        generator: tuple[str, ...] | None = None
        by_name: bool | None = False
        opened: Any = None
        for parent, _, _ in self.facts.parents().get(symbol, []):
            inherited = self.config(parent)
            if inherited.generator is not None:
                generator = inherited.generator
            by_name = inherited.by_name if inherited.by_name is not False else by_name
            if inherited.opened is not None:
                opened = inherited.opened
        # The class's own `model_config`, then its class-statement keywords, which pydantic
        # merges last (`pydantic_field_sets.md` §13, task 9c review C1).
        keywords = self.facts.keywords().get(symbol)
        for own in (
            self._own_config(symbol),
            None if keywords is None else self._config_call(keywords),
        ):
            if own is None:
                continue
            if own.generator is not None:
                generator = own.generator
            if own.by_name is not False:
                by_name = own.by_name
            if own.opened is not None:
                opened = own.opened
        merged = _Config(generator, by_name, opened)
        self._configs[symbol] = merged
        return merged

    def _own_config(self, symbol: str) -> _Config | None:
        """What `symbol`'s own class body sets in its configuration: None where it writes none,
        a generator `None` where it sets none, `by_name` False where it sets it to nothing."""
        name = self.naming.config_field
        if name is None:
            return None
        written = self.facts.class_body_writes().get(f"{symbol}{name}.")
        if not written:
            return None
        readings: list[_Config] = []
        for writer, value in written:
            for producer, _ in producer_paths(
                self.index,
                held_at_end(writer, value),
                0,
                replace(PRODUCER, declared=constructions(self.index)),
                shared=_CONFIG_READER,
            ):
                site = call_ended_at(self.index, producer)
                if site is None or not makes_an_object(site, self.index.dispatch):
                    readings.append(_Config(NOT_READ, None, UNREAD))
                    continue
                readings.append(self._config_call(list(site.get("arguments") or [])))
        if not readings or any(reading != readings[0] for reading in readings[1:]):
            return _Config(NOT_READ, None, UNREAD)
        return readings[0]

    def _config_call(self, arguments: list[Any]) -> _Config:
        """One configuration call's generator and `by_name`, read off its arguments."""
        if any(entry.get("keyword") == "**" for entry in arguments):
            return _Config(NOT_READ, None, UNREAD)
        written = argument_of(arguments, self.naming.generator_arg)
        generator: tuple[str, ...] | None
        if written is None:
            generator = None
        elif written.get("kind") == "null":
            generator = NONE
        elif written.get("kind") == "field" and str(written.get("symbol")) in self.naming.functions:
            generator = (self.naming.functions[str(written.get("symbol"))],)
        else:
            generator = _UNKNOWN
        by_name: bool | None = False
        for reference in self.naming.by_name_args:
            value = literal_of(argument_of(arguments, reference))
            if value is UNREAD or (value is not None and not isinstance(value, bool)):
                by_name = None
            elif value is True and by_name is not None:
                by_name = True
        opened: Any = None
        if self.naming.open_when is not None:
            literal = literal_of(argument_of(arguments, self.naming.open_when.arg))
            opened = (
                literal
                if literal is None or literal is UNREAD
                else literal == self.naming.open_when.equals
            )
        return _Config(generator, by_name, opened)

    def opened(self, model: str) -> bool:
        """Whether `model` may carry keys no field declares (`open_when`, task 9c): its merged
        configuration writes a listed literal, or writes the argument as one not read, or is
        not read itself."""
        if self.naming.open_when is None:
            return False
        opened = self.config(model).opened
        return opened is True or opened is UNREAD
