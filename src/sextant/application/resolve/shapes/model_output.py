"""Reads the fields a model writes on output only."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.model_class_facts import (
    UNREAD,
    ClassFacts,
    argument_of,
    literal_of,
    owner_and_name_of,
    written_closure_of,
)
from sextant.application.resolve.shapes.model_config import NONE, NOT_READ, ModelConfig
from sextant.application.resolve.shapes.model_naming import (
    PARTIAL,
    RESOLVED,
    STRATEGIES,
    UNRESOLVED,
    FieldName,
    Naming,
)
from sextant.application.resolve.values import (
    PRODUCER,
    RECEIVER,
    held_at_end,
    producer_paths,
)
from sextant.application.resolve.values.parameter_markers import call_ended_at

# The readers' keys in the index's shared upward paths (`producer_paths(..., shared=)`): one per
# stop set, since a path's end depends on it.
_OUTPUT_FIELD_READER = "model_fields:output_field"
_OUTPUT_OPEN_READER = "model_fields:output_open"
# The name the facts give a call of a value (`f(x)` on a value `f`, D00 §5): a decorator
# written as a call is applied by calling its result.
_CALL_OF_VALUE = "__call__"


class OutputNames:
    """Reads the fields a model writes on output only, each decorator read once per pass.

    One per `ModelNames`, built from its naming, its index, its class facts and its
    configuration."""

    def __init__(
        self, naming: Naming, index: ValueIndex, facts: ClassFacts, config: ModelConfig
    ) -> None:
        self.naming = naming
        self.index = index
        self.facts = facts
        self.config = config
        self._decorations: dict[
            tuple[str, str, frozenset[tuple[str, str]]],
            tuple[Mapping[str, Any], Mapping[str, Any] | None] | None,
        ] = {}

    def output_field(
        self, model: str, holder: str, name: str
    ) -> tuple[FieldName, Mapping[str, Any] | None] | None:
        """The class-level name `name` of `holder` as a field written on output only
        (`output_fields`, task 9c), with the type its method returns; None where no such
        decorator made it. Named by the decorator's argument, else the generator's name for
        it, as a field is; required unless the argument letting it be left out is written."""
        entries = {
            decorator: (named, absent) for decorator, named, absent in self.naming.output_fields
        }
        found = self._decorated(holder, name, frozenset(entries), _OUTPUT_FIELD_READER)
        if found is None:
            return None
        site, returns = found
        named, absent = entries[owner_and_name_of(site)]  # type: ignore[index]
        arguments = list(site.get("arguments") or [])
        resolution = RESOLVED
        if any(entry.get("keyword") in ("*", "**") for entry in arguments):
            resolution = PARTIAL
        written = literal_of(argument_of(arguments, named))
        generated: str | None = name
        generator = self.config.generator(model, holder)
        if generator is not None and generator != NONE:
            if generator[0] in STRATEGIES:
                generated = STRATEGIES[generator[0]](name)
            elif generator == NOT_READ:
                resolution = PARTIAL
            else:
                generated = None
        if written is UNREAD or (written is not None and not isinstance(written, str)):
            resolution = PARTIAL
        output = written if isinstance(written, str) else generated
        if output is None:
            resolution = UNRESOLVED
        required = absent is None or argument_of(arguments, absent) is None
        return FieldName(output, None, required, resolution, resolution), returns

    def output_opens(self, model: str) -> tuple[bool, bool]:
        """Whether `model`'s output, and its input, are built by something other than its
        fields (`output_open_when`, task 9c): a method on its way up carrying one of the
        decorators, or, for each method entry, the nearest declaration of that method on its
        way up where that is not the default one the entry names."""
        output = inputs = False
        closure = written_closure_of(model, self.facts.parents())
        decorators = self.naming.output_open_decorators
        if decorators and any(
            self._decorated(holder, name, decorators, _OUTPUT_OPEN_READER) is not None
            for holder in closure
            for name in self._decorated_names(holder)
        ):
            output = True
        for method, also_input, default in self.naming.output_open_methods:
            declarer = next(
                (holder for holder in closure if method in self.facts.members(holder)), None
            )
            if declarer is not None and declarer != default:
                output = True
                inputs = inputs or also_input
        return output, inputs

    def _decorated_names(self, holder: str) -> list[str]:
        """The functions `holder` defines whose name holds their decorators' result (D00
        §5a): those its body also writes as a name, a library class's as a module class's."""
        writes = self.facts.class_body_writes()
        return [name for name in self.facts.members(holder) if f"{holder}{name}." in writes]

    def _decorated(
        self, holder: str, name: str, stops: frozenset[tuple[str, str]], reader: str
    ) -> tuple[Mapping[str, Any], Mapping[str, Any] | None] | None:
        """The decorator call among `stops` that made `holder`'s name `name`, and what the
        decorated method returns; None where none did. Read through the walk from the value
        the class body writes the name, a library class's as a module class's: the decorator
        call itself, or the call of the value a decorator call returned (`@decorator(...)`)."""
        key = (holder, name, stops)
        if key in self._decorations:
            return self._decorations[key]
        found: tuple[Mapping[str, Any], Mapping[str, Any] | None] | None = None
        returns = self.facts.members(holder).get(name)
        for writer, value in self.facts.class_body_writes().get(f"{holder}{name}.", []):
            site = self._decorator_site(writer, value, stops, reader)
            if site is not None:
                found = (site, returns)
                break
        self._decorations[key] = found
        return found

    def _decorator_site(
        self, writer: str, value: Mapping[str, Any], stops: frozenset[tuple[str, str]], reader: str
    ) -> Mapping[str, Any] | None:
        """The decorator call among `stops` that made a class-body value: the walk's end, or,
        for a decorator written as a call (`@decorator(...)`), whose result the facts call as a
        value with no owner to walk through (`__call__`, D00 §5), the call that made that
        value, read from the call the value comes from."""
        for producer, _ in producer_paths(
            self.index,
            held_at_end(writer, value),
            0,
            replace(PRODUCER, declared=stops),
            shared=reader,
        ):
            site = call_ended_at(self.index, producer)
            if site is not None and owner_and_name_of(site) in stops:
                return site
        source = value.get("source")
        applied = None if source is None else self.index.calls.sites.get((writer, int(source)))
        if (
            applied is None
            or applied.get("result") != source
            or applied.get("name") != _CALL_OF_VALUE
            or applied.get("receiver") is None
        ):
            return None
        for producer, _ in producer_paths(
            self.index, applied, RECEIVER, replace(PRODUCER, declared=stops), shared=reader
        ):
            made = call_ended_at(self.index, producer)
            if made is not None and owner_and_name_of(made) in stops:
                return made
        return None
