"""Reads a shape model's naming rules from the catalog."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.shapes.rooting import _catalog_symbol
from sextant.domain.closed_sets import Resolution

RESOLVED = str(Resolution.RESOLVED)
PARTIAL = str(Resolution.PARTIAL)
UNRESOLVED = str(Resolution.UNRESOLVED)
# The three a field's naming can reach, strongest first.
_STRENGTH = (RESOLVED, PARTIAL, UNRESOLVED)


def weaker(one: str, other: str) -> str:
    """The weaker of two of a field's resolution words. Not `mount_places.weaker`, which ranks
    four words (`narrowed` between resolved and partial) and raises on any other: here only the
    three rank, and any other word ranks as partial, so on that tie the first wins
    (`weaker("narrowed", "partial")` is `narrowed` here, `partial` there)."""
    return max(one, other, key=lambda word: _STRENGTH.index(word) if word in _STRENGTH else 1)


def _pascal(name: str) -> str:
    """pydantic 2.14's `alias_generators.to_pascal`, verbatim."""
    camel = name.title()
    return re.sub("([0-9A-Za-z])_(?=[0-9A-Z])", lambda m: m.group(1), camel)


def _camel(name: str) -> str:
    """pydantic 2.14's `alias_generators.to_camel`, verbatim."""
    if re.match("^[a-z]+[A-Za-z0-9]*$", name) and not re.search(r"\d[a-z]", name):
        return name
    return re.sub("(^_*[A-Z])", lambda m: m.group(1).lower(), _pascal(name))


_HUMPS_UNDERSCORE = re.compile(r"(?<=[^\-_])[\-_]+[^\-_]")


def _humps_camelize(name: str) -> str:
    """pyhumps 3.8's `humps.main.camelize` on a string, verbatim (`humps_camelize.md`): it
    differs from `to_camel` on a digit after an underscore, an upper-case word and a doubled
    underscore (plan 2 final review M2)."""
    text = re.sub(r"\s+", "", name)
    if text.isupper() or text.isnumeric():
        return name
    if len(text) != 0 and not text[:2].isupper():
        text = text[0].lower() + text[1:]
    return _HUMPS_UNDERSCORE.sub(lambda m: m.group(0)[-1].upper(), text)


# N12's strategy words, each a generator function exactly. A `functions` entry naming
# another is refused by the loader.
STRATEGIES: dict[str, Callable[[str], str]] = {
    "camel": _camel,
    "pascal": _pascal,
    "humps_camelize": _humps_camelize,
}


@dataclass(frozen=True)
class Naming:
    """A shape model's call-read naming (module docstring), every dotted name converted.

    `name_from`/`input_name_from` are `(call, argument reference)` in written order; `defaults`
    `(call, default references, required_when reference, equals field symbol)`; `functions` a
    generator function's field symbol to its strategy word."""

    name_from: tuple[tuple[tuple[str, str], Any], ...]
    input_name_from: tuple[tuple[tuple[str, str], Any], ...]
    alias_priority: tuple[tuple[str, str], Any, int] | None
    defaults: tuple[tuple[tuple[str, str], tuple[Any, ...], Any, str | None], ...]
    config_field: str | None
    config_calls: frozenset[tuple[str, str]]
    generator_arg: Any
    by_name_args: tuple[Any, ...]
    functions: Mapping[str, str]
    required: str | None
    private_prefix: str | None
    # `excluded_when` (task 9 review M4, ruled 2026-11-09): the argument of a naming call, and
    # the literal it is written as, that drops the field from output. None where not declared.
    excluded_when: tuple[Any, Any] | None = None
    # `open_when` (task 9c, approved 2026-11-09): the configuration argument, and the literals
    # it may be written as, that let a model take keys no field declares. None where not
    # declared.
    open_when: tuple[Any, frozenset[str]] | None = None
    # `output_fields`: each decorator whose method is a field written on output and never read,
    # with the argument naming it and the one whose presence lets it be left out.
    output_fields: tuple[tuple[tuple[str, str], Any, Any], ...] = ()
    # `output_open_when`: the decorators whose method writes the output itself, and the methods
    # that build the schema (`(name, also_input, declared_by_default)`: whether the input is
    # built too, and the class whose own declaration is the default no one overrides).
    output_open_decorators: frozenset[tuple[str, str]] = frozenset()
    output_open_methods: tuple[tuple[str, bool, str | None], ...] = ()

    @property
    def calls(self) -> frozenset[tuple[str, str]]:
        """Every call a field's value is read at: the walk's stops."""
        return frozenset(
            [call for call, _ in self.name_from]
            + [call for call, _ in self.input_name_from]
            + [call for call, *_ in self.defaults]
            + ([self.alias_priority[0]] if self.alias_priority else [])
        )


def _call(dotted: str) -> tuple[str, str]:
    owner, _, method = dotted.rpartition(".")
    return (_catalog_symbol(owner), method)


def _function(dotted: str) -> str:
    """A module-level function's field symbol (D00 §5's `field` kind)."""
    owner, _, name = dotted.rpartition(".")
    return f"{_catalog_symbol(owner)}{name}."


def naming_of(serialization: Mapping[str, Any]) -> Naming | None:
    """The call-read naming a `serialization` block declares, None where it declares none, as
    every annotation-read model does (the loader checks each key's form)."""
    calls = [entry for entry in serialization.get("name_from", []) if "call" in entry]
    generator = serialization.get("name_generator") or {}
    if not (
        calls
        or generator
        or "required" in serialization
        or "private_prefix" in serialization
        or "input_name_from" in serialization
        or "excluded_when" in serialization
        or "open_when" in serialization
        or "output_fields" in serialization
        or "output_open_when" in serialization
    ):
        return None
    priority = serialization.get("alias_priority")
    excluded = serialization.get("excluded_when")
    opened = serialization.get("open_when")
    config_calls = generator.get("config_call", [])
    hooks = serialization.get("output_open_when", [])
    return Naming(
        name_from=tuple((_call(entry["call"]), entry["arg"]) for entry in calls),
        input_name_from=tuple(
            (_call(entry["call"]), entry["arg"])
            for entry in serialization.get("input_name_from", [])
        ),
        alias_priority=None
        if priority is None
        else (_call(priority["call"]), priority["arg"], int(priority["generator_wins"])),
        defaults=tuple(_defaults(entry) for entry in serialization.get("defaults", [])),
        config_field=generator.get("config_field"),
        config_calls=frozenset(
            _call(call)
            for call in ([config_calls] if isinstance(config_calls, str) else config_calls)
        ),
        generator_arg=generator.get("arg"),
        by_name_args=tuple(generator.get("by_name") or []),
        functions={
            _function(entry["function"]): str(entry["strategy"])
            for entry in generator.get("functions", [])
        },
        required=serialization.get("required"),
        private_prefix=serialization.get("private_prefix"),
        excluded_when=None
        if excluded is None
        else ({"keyword": excluded["keyword"]}, excluded["value"]),
        open_when=None
        if opened is None
        else (opened["arg"], frozenset(str(value) for value in opened["values"])),
        output_fields=tuple(
            (_call(entry["decorator"]), entry.get("name_from"), entry.get("absent_when"))
            for entry in serialization.get("output_fields", [])
        ),
        output_open_decorators=frozenset(
            _call(entry["decorator"]) for entry in hooks if "decorator" in entry
        ),
        output_open_methods=tuple(
            (
                str(entry["method"]),
                bool(entry.get("also_input", False)),
                _catalog_symbol(entry["except_declared_by"])
                if "except_declared_by" in entry
                else None,
            )
            for entry in hooks
            if "method" in entry
        ),
    )


def _defaults(entry: Mapping[str, Any]) -> tuple[tuple[str, str], tuple[Any, ...], Any, str | None]:
    """One `defaults` entry: its call, its default references, and its `required_when`
    reference with the field symbol that makes the call write none."""
    when = entry.get("required_when") or {}
    return (
        _call(entry["call"]),
        tuple(entry.get("default_arg") or []),
        when.get("arg"),
        _function(str(when["equals_field"])) if when else None,
    )


@dataclass(frozen=True)
class FieldName:
    """One field as the shape model names it: `output` its name on the wire out (None where it
    is not read), `input` the name a request is read under first (None likewise), `required`
    whether a request must carry it (None where the model has no `required` rule); `resolution`
    the field's (its output name, and
    N13's agreement of the input names with it), `input_resolution` the input name's alone."""

    output: str | None
    input: str | None
    required: bool | None
    resolution: str
    input_resolution: str
    # Whether an output option drops the field (`excluded_when`): None where that option is
    # written as no literal.
    excluded: bool | None = False
