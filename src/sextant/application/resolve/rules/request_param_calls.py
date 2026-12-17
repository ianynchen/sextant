"""Reads what a call of the catalog's `request_params` makes of a parameter."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.rules.request_params import ALL_STRINGS, FLAG, CallParam
from sextant.application.resolve.shapes.arguments import all_string_channels, arg_at
from sextant.application.resolve.shapes.marker_keys import RequiredWhen
from sextant.application.resolve.shapes.request_body import RequestBody
from sextant.application.resolve.values.parameter_markers import Marker


def request_param_rows(
    entry: CallParam,
    arguments: list[dict[str, Any]],
    parameters: frozenset[str] | None,
) -> list[tuple[str, str | None, str | None, str]]:
    """`(kind, name, requirement, resolution)` of each input one decorator call an entry names
    declares, read off its own arguments (design 2026-11-06-reading-decorators §3d, §3f):

    - **the names.** With `name_arg` a reference, the string literal there, else NULL at
      `unresolved` (§5b's rule). With `name_arg: all_strings`, every string the call writes
      positionally (`shapes.arguments.all_string_channels`, the one reader of the rule),
      less each that is one of the handler's own `parameters`: such a string names the
      parameter the value lands in, which nobody types. Every other string is a spelling, one
      row each (an enumerable set is exact), and a positional argument not read as a string
      adds one row with no name, `unresolved`. `parameters` None is a handler that takes
      `**kwargs`: any string may name where a value lands, so none can be told to be a
      spelling, and the input is one row with no name, `unresolved`, its requirement as read;
    - **the requirement**, first answer wins: a `required_arg` written as a literal boolean
      (one written as anything else is not read, NULL); `optional_when`'s argument written
      with its value, `optional` (written with no literal value, not read, NULL); a
      `default_arg` that is written, `optional`; else the entry's default;
    - `kind` is `flag` where `flag_arg` is written as the literal `True`: the input takes no
      value."""
    names: list[str | None]
    if entry.name_arg == ALL_STRINGS:
        names = (
            [None]
            if parameters is None
            else [
                name
                for _, name, _ in all_string_channels(arguments)
                if name is None or name not in parameters
            ]
        )
    else:
        names = [literal(arg_at(arguments, entry.name_arg), "string")]
    requirement = requirement_of_call(entry, arguments)
    kind = entry.kind
    if literal(arg_at(arguments, entry.flag_arg), "boolean") is True:
        kind = FLAG
    return [
        (kind, name, requirement, "resolved" if name is not None else "unresolved")
        for name in dict.fromkeys(names)
    ]


def requirement_of_call(entry: CallParam, arguments: list[dict[str, Any]]) -> str | None:
    """`request_param_rows`' requirement, in its order of precedence."""
    required = arg_at(arguments, entry.required_arg)
    if required is not None:
        stated = literal(required, "boolean")
        return None if stated is None else ("required" if stated else "optional")
    when = entry.optional_when
    if when is not None:
        written = arg_at(arguments, when.arg)
        if written is not None:
            value = written.get("value") if written.get("kind") in OPTIONAL_VALUE_KINDS else None
            if value is None:
                return None
            if type(value) is type(when.equals) and value == when.equals:
                return "optional"
    return (
        _stated_requirement(entry.required_when, entry.default_arg, arguments) or entry.requirement
    )


def _stated_requirement(
    required_when: RequiredWhen | None, default_arg: Sequence[Any], arguments: list[dict[str, Any]]
) -> str | None:
    """What a marker call's arguments say: `required` where `required_when`'s is written as its
    field, else `optional` where any `default_arg` is written, else None."""
    if required_when is not None:
        written = arg_at(arguments, required_when.arg)
        if (
            written is not None
            and written.get("kind") == "field"
            and written.get("symbol") == required_when.field
        ):
            return "required"
    if any(arg_at(arguments, reference) is not None for reference in default_arg):
        return "optional"
    return None


def body_field_requirement(
    body: RequestBody, marker: Marker | None, parameter: Mapping[str, Any]
) -> str:
    """Whether one field of an embedded body is required (FastAPI's `analyze_param`, as for a
    request parameter): unmarked, `optional` where the parameter declares a default; marked in
    `Annotated` (`request_body.annotated_default: parameter`), the same; otherwise the marker's
    own arguments by `request_body.required_when` and `.default_arg` (`Body(None)` is
    optional, `Body()` and `Body(...)` required)."""
    defaulted = "optional" if parameter.get("declares_default") is True else "required"
    if marker is None:
        return defaulted
    if (
        marker.where == "annotation"
        and body.annotated_default
        and parameter.get("declares_default") is True
    ):
        return "optional"
    arguments = list(marker.site.get("arguments") or [])
    return _stated_requirement(body.required_when, body.default_arg, arguments) or "required"


# The literal kinds (D00 §5) an `optional_when` value is read from.
OPTIONAL_VALUE_KINDS = frozenset({"string", "int", "long", "float", "double", "boolean"})


def literal(argument: Mapping[str, Any] | None, kind: str) -> Any:
    """The value of an argument written as a literal of `kind` (D00 §5), else None."""
    if argument is None or argument.get("kind") != kind:
        return None
    return argument.get("value")
