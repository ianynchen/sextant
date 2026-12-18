"""A model field's names, read off the calls that make the field's value and the model's
configuration (D02 §2f; plan 2026-11-08-python-fastapi-inbound N12, N13; rulings R2, R3).

A shape model whose serialiser names a field by the CALL that made its class-body value
(`price: Decimal = Field(alias="Price")`) rather than by an annotation declares it in
`serialization`: `name_from` and `input_name_from` entries with a `call`, read in written
order, the first one written winning, `alias_priority`, `defaults`, `name_generator`,
`required: no_default` and `private_prefix`. Every rule is the serialiser's, quoted with
lines in `scripts/probes/pydantic_naming.md`; this module knows no serialiser by name.

**Each value is read through `values.producer_paths`**, the walk every reader takes, so a
helper returning the call and a module name holding it are followed; one producer read per
field with a class-body value, and one configuration fold per class, each kept for the pass.

- **The output name** is the first `name_from` entry written on the call, else the name the
  model's generator gives, else the field's name. **The input name** is the first
  `input_name_from` entry written, else the generator's, else the name. A literal
  `alias_priority` equal to `generator_wins` lets the generator replace both (R3).
- **The generator** is the class's configuration (`config_field`, made by a `config_call`)
  merged over its written bases, the last base winning, then the class's own (R2,
  `model_config.py`). A field takes the first generator set on its way from the model to the
  class declaring it, as pydantic keeps the alias a parent's generator gave an inherited
  field. A generator no `functions` entry names is not guessed at: the field's names are
  unresolved (§2g).
- **Resolution.** A field whose accepted input names differ from its output name is `partial`
  (N13 option B), as is one whose names the code does not let us read: an argument that is
  not a literal, an unpacked `**kwargs`, two paths that disagree, a configuration not read.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.model_class_facts import (
    NO_VALUE,
    UNREAD,
    VALUE_NOT_READ,
    ClassFacts,
    argument_of,
    first_of,
    literal_of,
    merged,
    owner_and_name_of,
    written_or_generated,
)
from sextant.application.resolve.shapes.model_config import NONE, NOT_READ, ModelConfig
from sextant.application.resolve.shapes.model_naming import (
    PARTIAL,
    RESOLVED,
    STRATEGIES,
    UNRESOLVED,
    FieldName,
    Naming,
    weaker,
)
from sextant.application.resolve.shapes.model_output import OutputNames
from sextant.application.resolve.values import (
    EXTERNAL,
    PRODUCER,
    held_at_end,
    producer_paths,
)
from sextant.application.resolve.values.parameter_markers import ANNOTATED_FORMS, call_ended_at

# The readers' keys in the index's shared upward paths (`producer_paths(..., shared=)`): one per
# stop set, since a path's end depends on it.
_VALUE_READER = "model_fields:value"
_FORM_READER = "model_fields:form"
# A default's state while the naming calls are merged (`ModelNames._required`).
_NONE_WRITTEN = "none_written"
_WRITTEN = "written"
_NOT_READ_DEFAULT = "not_read"
# The one `required` rule (N12): a field is required when it writes no default.
NO_DEFAULT = "no_default"


@dataclass
class ModelNames:
    """Every field name a shape model reads off calls, read on first ask and kept for the pass
    (module docstring). `index` is the walk's index (`index_build.shared_index`)."""

    workspace: Workspace
    naming: Naming
    index: ValueIndex
    _values: dict[str, list[Mapping[str, Any] | None] | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.facts = ClassFacts(self.workspace)
        self.config = ModelConfig(self.naming, self.index, self.facts)
        self.output = OutputNames(self.naming, self.index, self.facts, self.config)

    def is_private(self, name: str) -> bool:
        """Whether a declared name is no field at all (`private_prefix`)."""
        prefix = self.naming.private_prefix
        return bool(prefix) and name.startswith(str(prefix))

    def of(
        self, model: str, holder: str, name: str, annotation: Mapping[str, Any] | None = None
    ) -> FieldName:
        """Field `name`, declared by `holder`, as model `model` presents it. `annotation` is
        the field's annotation value where it is not a plain type (D00 §5a): the naming calls
        in its `Annotated` metadata are read before the class-body value's, as pydantic merges
        them (`FieldInfo.from_annotated_attribute`, `pydantic_naming.md` §5)."""
        generator = self.config.generator(model, holder)
        readings = [
            self._reading(
                name,
                [
                    *calls,
                    *(
                        [value]
                        if value is not None and owner_and_name_of(value) in self.naming.calls
                        else []
                    ),
                ],
                value,
                generator,
                model,
            )
            for calls in self._annotated(holder, name, annotation)
            for value in self._paths(f"{holder}{name}.")
        ]
        first = readings[0]
        if any(reading != first for reading in readings[1:]):
            agreed = all(one.excluded == first.excluded for one in readings)
            return FieldName(
                first.output,
                first.input,
                first.required,
                PARTIAL,
                PARTIAL,
                first.excluded if agreed else None,
            )
        return first

    def _reading(
        self,
        name: str,
        calls: list[Mapping[str, Any]],
        value: Mapping[str, Any] | None,
        generator: tuple[str, ...] | None,
        model: str,
    ) -> FieldName:
        """One path's reading: `calls` the naming calls that made the field's information in
        pydantic's merge order, each overriding what it writes; `value` where the class-body
        value ended (`_paths`)."""
        resolution = PARTIAL if value is VALUE_NOT_READ else RESOLVED
        output: Any = None
        given: Any = None
        level: Any = None
        excluded: Any = None
        for site in calls:
            arguments = list(site.get("arguments") or [])
            if any(entry.get("keyword") in ("*", "**") for entry in arguments):
                # Names in an unpacked value (`Field(**kwargs)`) are not written here (R3).
                resolution = PARTIAL
            call = owner_and_name_of(site)
            output = merged(output, first_of(arguments, call, self.naming.name_from))
            given = merged(given, first_of(arguments, call, self.naming.input_name_from))
            priority = self.naming.alias_priority
            if priority is not None and call == priority[0]:
                level = merged(level, literal_of(argument_of(arguments, priority[1])))
            if self.naming.excluded_when is not None:
                excluded = merged(
                    excluded, literal_of(argument_of(arguments, self.naming.excluded_when[0]))
                )
        generated: str | None = name
        if generator is not None and generator != NONE:
            if generator[0] in STRATEGIES:
                generated = STRATEGIES[generator[0]](name)
            elif generator == NOT_READ:
                resolution = weaker(resolution, PARTIAL)
            else:
                generated = None
            priority = self.naming.alias_priority
            if level is UNREAD:
                resolution = weaker(resolution, PARTIAL)
            elif priority is not None and level == priority[2]:
                output = given = None
        output_name = written_or_generated(output, generated)
        input_name = None if given is UNREAD else written_or_generated(given, generated)
        # What is read of each name alone: written as no literal, partial; not read at all (a
        # generator no entry names), unresolved.
        read_out = UNRESOLVED if output_name is None and output is None else RESOLVED
        if output is UNREAD:
            read_out = PARTIAL
        read_in = UNRESOLVED if input_name is None and given is None else RESOLVED
        if given is UNREAD:
            read_in = PARTIAL
        accepted = {input_name}
        by_name = self.config.config(model).by_name
        if input_name != name:
            if by_name is None:
                read_in = weaker(read_in, PARTIAL)
            elif by_name:
                accepted.add(name)
        if len(accepted) > 1:
            read_in = weaker(read_in, PARTIAL)
        required = self._required(calls, value)
        if required is None and self.naming.required == NO_DEFAULT:
            # Whether a default is written is not read (review M2): `required` is unknown.
            resolution = weaker(resolution, PARTIAL)
        # N13 B: a field read under names other than its output name is not wholly described
        # by that name.
        whole = weaker(resolution, weaker(read_out, read_in))
        if accepted != {output_name}:
            whole = weaker(whole, PARTIAL)
        return FieldName(
            output=output_name,
            input=input_name,
            required=required,
            resolution=whole,
            input_resolution=weaker(resolution, read_in),
            excluded=None
            if excluded is UNREAD
            else (
                self.naming.excluded_when is not None and excluded == self.naming.excluded_when[1]
            ),
        )

    def _required(
        self, calls: list[Mapping[str, Any]], value: Mapping[str, Any] | None
    ) -> bool | None:
        """`required: no_default`: required where no default is written. Each naming call in
        merge order writes one (a `default_arg`), writes none (`required_when`'s field, `...`)
        or leaves the earlier answer; a plain class-body value is one. None where it is not
        read: a default argument in an unpacked value, a value made by a call not read
        (review M2)."""
        if self.naming.required != NO_DEFAULT:
            return None
        state: str = _NONE_WRITTEN
        for site in calls:
            arguments = list(site.get("arguments") or [])
            call = owner_and_name_of(site)
            for declared, references, when, ellipsis in self.naming.defaults:
                if call != declared:
                    continue
                written = [argument_of(arguments, one) for one in references]
                guarded = argument_of(arguments, when) if when is not None else None
                if any(
                    one is not None and one.get("kind") == "unresolved" and "source" not in one
                    for one in [*written, guarded]
                ):
                    state = _NOT_READ_DEFAULT
                elif (
                    isinstance(guarded, dict)
                    and guarded.get("kind") == "field"
                    and guarded.get("symbol") == ellipsis
                ):
                    state = _NONE_WRITTEN
                elif any(one is not None for one in written):
                    state = _WRITTEN
        if value is VALUE_NOT_READ:
            state = _NOT_READ_DEFAULT
        elif value is None:
            state = _WRITTEN
        if state == _NOT_READ_DEFAULT:
            return None
        return state == _NONE_WRITTEN

    def _annotated(
        self, holder: str, name: str, annotation: Mapping[str, Any] | None
    ) -> list[list[Mapping[str, Any]]]:
        """Each path through the field's `Annotated` metadata: the naming calls among its
        elements, in written order (a nested `Annotated` first, as Python flattens it).
        `[[]]` where the field's annotation carries none."""
        body = self.facts.class_bodies().get(holder) if annotation is not None else None
        if body is None or annotation is None:
            return [[]]
        found: list[list[Mapping[str, Any]]] = []
        for producer, _ in producer_paths(
            self.index,
            held_at_end(body, annotation),
            0,
            replace(PRODUCER, declared=ANNOTATED_FORMS),
            shared=_FORM_READER,
        ):
            form = call_ended_at(self.index, producer)
            found.extend(
                self._metadata(form) if owner_and_name_of(form) in ANNOTATED_FORMS else [[]]
            )
        return found or [[]]

    def _metadata(self, form: Mapping[str, Any] | None) -> list[list[Mapping[str, Any]]]:
        """For one `Annotated` form, each path through its metadata, keeping the naming calls."""
        if form is None:
            return [[]]
        arguments = form.get("arguments") or []
        combined: list[list[Mapping[str, Any]]] = [
            nested
            for producer, _ in producer_paths(
                self.index,
                form,
                0,
                replace(PRODUCER, declared=ANNOTATED_FORMS),
                shared=_FORM_READER,
            )
            for nested in (
                self._metadata(call_ended_at(self.index, producer))
                if owner_and_name_of(call_ended_at(self.index, producer)) in ANNOTATED_FORMS
                else [[]]
            )
        ] or [[]]
        stops = self.naming.calls
        for slot in range(1, len(arguments)):
            made = [
                call_ended_at(self.index, producer)
                for producer, _ in producer_paths(
                    self.index, form, slot, replace(PRODUCER, declared=stops), shared=_VALUE_READER
                )
            ]
            kept: list[list[Mapping[str, Any]]] = [
                [one] if one is not None and owner_and_name_of(one) in stops else [] for one in made
            ] or [[]]
            combined = [chosen + one for chosen in combined for one in kept]
        return combined

    def _paths(self, symbol: str) -> list[Mapping[str, Any] | None]:
        """Each path of the field's class-body value: the naming call it ended at;
        `VALUE_NOT_READ` where it ended at another call, read or not (it may hand back field
        information of its own); None where it ended at any other value (a default); `[NO_VALUE]` where the class body
        writes no value. Read once per field."""
        if symbol in self._values:
            return self._values[symbol] or [NO_VALUE]
        written = self.facts.class_body_writes().get(symbol)
        ends: list[Mapping[str, Any] | None] | None = None
        if written:
            ends = []
            stops = self.naming.calls
            for writer, value in written:
                for producer, _ in producer_paths(
                    self.index,
                    held_at_end(writer, value),
                    0,
                    replace(PRODUCER, declared=stops),
                    shared=_VALUE_READER,
                ):
                    site = call_ended_at(self.index, producer)
                    if owner_and_name_of(site) in stops:
                        ends.append(site)
                    elif site is not None or producer.reason == EXTERNAL:
                        # A call not read may hand back field information of its own.
                        ends.append(VALUE_NOT_READ)
                    elif self._writes_none(producer, value):
                        # `x: int = ...`: the value that writes no default (re-review R2-3).
                        ends.append(NO_VALUE)
                    else:
                        # Any other value the class body writes is the field's default (a
                        # literal, a display such as `{}`, a name).
                        ends.append(None)
            # A value whose every path the walk left out is a value not read.
            ends = ends or [VALUE_NOT_READ]
        self._values[symbol] = ends
        return ends or [NO_VALUE]

    def _writes_none(self, producer: Any, value: Mapping[str, Any]) -> bool:
        """Whether a class-body value is the one a `defaults` entry's `required_when` names as
        writing no default (`...`), written directly or reached by the walk."""
        nothing = {ellipsis for *_, ellipsis in self.naming.defaults if ellipsis is not None}
        if value.get("kind") == "field" and value.get("symbol") in nothing:
            return True
        answer = producer.ended_at
        return answer is not None and answer.value in nothing

    def opened(self, model: str) -> bool:
        """`ModelConfig.opened`."""
        return self.config.opened(model)

    def output_field(
        self, model: str, holder: str, name: str
    ) -> tuple[FieldName, Mapping[str, Any] | None] | None:
        """`OutputNames.output_field`."""
        return self.output.output_field(model, holder, name)

    def output_opens(self, model: str) -> tuple[bool, bool]:
        """`OutputNames.output_opens`."""
        return self.output.output_opens(model)
