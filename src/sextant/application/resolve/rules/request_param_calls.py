"""Reads the catalog's request-parameter call vocabulary."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.arguments import all_string_channels, arg_at
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.values import argument_reference
from sextant.application.resolve.values.parameter_markers import Marker

# The keys an entry naming a call carries (`parameter_annotations._CALL_STYLES`).
# `required_when`, `annotated_default` and `spelling` are read on an entry matched on a handler
# parameter's markers (plan 2026-11-08-python-fastapi-inbound N3); a decorator's own entry
# (click) never writes them.
_REQUEST_PARAM_CALL_KEYS = frozenset(
    {
        "owner",
        "method",
        "kind",
        "name_arg",
        "requirement",
        "required_arg",
        "default_arg",
        "flag_arg",
        "optional_when",
        "required_when",
        "annotated_default",
        "spelling",
    }
)
# The keys of the one `unmarked` entry (N4): what a parameter carrying none of the catalog's
# marker calls is.
_UNMARKED_KEYS = frozenset({"unmarked", "kind", "requirement", "scalar_only"})
# `annotated_default`'s one word: a marker written in `Annotated` takes the parameter's own
# default (FastAPI's `field_info.default = value`).
PARAMETER_DEFAULT = "parameter"
# `name_arg`'s rule form (D02 §1f, §2): every string the call writes positionally.
ALL_STRINGS = "all_strings"
# What a command-line parameter is (D01 §3's inbound `kind` set, design §3d, approved): a
# positional word, a named value, or a named switch that takes no value. What an HTTP request
# parameter a marker call declares is (N3), on a catalog of routes: a header, a query parameter
# or a cookie (`_PARAMETER_KINDS`).
_CALL_KINDS = frozenset({"argument", "option", "flag"})
_PARAMETER_KINDS = frozenset({"header", "query", "cookie"})
# The keys only an entry matched on a parameter's markers reads.
_MARKER_KEYS = frozenset({"required_when", "annotated_default", "spelling"})
FLAG = "flag"
# The framework's default for an entry naming a call: it rejects a command line without the
# parameter, or it does not. `binder` is an annotation word, and `absent` a route-tree one.
_CALL_REQUIREMENTS = frozenset({"required", "optional"})


def request_param_calls(catalog: Catalog) -> dict[tuple[str, str], dict[str, Any]]:
    """A chain catalog's `request_params` entries, by the `(owner, method)` of the call each
    names (design 2026-11-06-reading-decorators §3d, approved): `{owner, method, kind,
    name_arg, requirement, required_arg?, default_arg?, flag_arg?}`, each `*_arg` an argument
    reference (a position, `{keyword: name}` or `{arg: N, keyword: name}`). On a catalog of
    routes the entries name the marker calls a handler's parameters carry (plan
    2026-11-08-python-fastapi-inbound N3): `kind` a request parameter's, `default_arg` one
    reference or a list, and `required_when`, `annotated_default`, `spelling` beside them; its
    `unmarked` entry is checked here and read by `unmarked_request_param`. Validated here,
    for the reason `request_params` gives: a misspelt key read as absent turns the rule into
    another one silently. Empty where the catalog declares none."""
    declared = catalog.matches.get("request_params")
    if declared is None:
        return {}
    where = f"loading catalog {catalog.source}: `request_params`"
    if not isinstance(declared, list):
        raise CatalogError(f"{where} must be a list of entries, got {declared!r}")
    # A catalog of commands names the decorators a command passed (click); any other names the
    # marker calls a route handler's parameters carry (N3), with their own kinds and keys.
    commands = catalog.root_kind is not None
    kinds = _CALL_KINDS if commands else _PARAMETER_KINDS
    keys = _REQUEST_PARAM_CALL_KEYS - _MARKER_KEYS if commands else _REQUEST_PARAM_CALL_KEYS
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in declared:
        if not commands and isinstance(entry, dict) and "unmarked" in entry:
            _check_unmarked(entry, where)
            continue
        if not isinstance(entry, dict) or not set(entry) <= keys:
            raise CatalogError(
                f"{where} entries that name a call carry only "
                f"{'/'.join(sorted(keys))}, got {entry!r}"
            )
        for key in ("owner", "method", "kind", "name_arg", "requirement"):
            if key not in entry:
                raise CatalogError(f"{where} entry lacks `{key}`: {entry!r}")
        if entry["kind"] not in kinds:
            raise CatalogError(
                f"{where} `kind` must be one of {sorted(kinds)}, got {entry['kind']!r}"
            )
        if entry["requirement"] not in _CALL_REQUIREMENTS:
            raise CatalogError(
                f"{where} `requirement` must be one of {sorted(_CALL_REQUIREMENTS)}, "
                f"got {entry['requirement']!r}"
            )
        for key in ("name_arg", "required_arg", "default_arg", "flag_arg"):
            if key == "name_arg" and entry[key] == ALL_STRINGS:
                continue
            # `default_arg` may name several arguments, any of which written is a default
            # (N3: `default` and `default_factory`).
            references = (
                entry[key]
                if key == "default_arg" and isinstance(entry.get(key), list)
                else [entry.get(key)]
            )
            if key in entry and (
                not references
                or any(argument_reference(each, spelled=False) is None for each in references)
            ):
                raise CatalogError(
                    f"{where} `{key}` is a position, `{{keyword: name}}` or "
                    f"`{{arg: N, keyword: name}}`, got {entry[key]!r}"
                )
        when = entry.get("optional_when")
        if when is not None and not (
            isinstance(when, dict)
            and set(when) == {"arg", "equals"}
            and argument_reference(when["arg"], spelled=False) is not None
            and isinstance(when["equals"], str | int | float | bool)
        ):
            raise CatalogError(
                f"{where} `optional_when` is `{{arg: <reference>, equals: <literal>}}`, "
                f"got {when!r}"
            )
        check_marker_keys(entry, where)
        call = (catalog_symbol(str(entry["owner"])), str(entry["method"]))
        if call in entries:
            raise CatalogError(f"{where} names `{entry['owner']}.{entry['method']}` twice")
        entries[call] = dict(entry)
    return entries


def request_param_rows(
    entry: Mapping[str, Any],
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
    if entry["name_arg"] == ALL_STRINGS:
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
        names = [literal(arg_at(arguments, entry["name_arg"]), "string")]
    requirement = requirement_of_call(entry, arguments)
    kind = str(entry["kind"])
    if "flag_arg" in entry and literal(arg_at(arguments, entry["flag_arg"]), "boolean") is True:
        kind = FLAG
    return [
        (kind, name, requirement, "resolved" if name is not None else "unresolved")
        for name in dict.fromkeys(names)
    ]


def requirement_of_call(entry: Mapping[str, Any], arguments: list[dict[str, Any]]) -> str | None:
    """`request_param_rows`' requirement, in its order of precedence."""
    if "required_arg" in entry:
        required = arg_at(arguments, entry["required_arg"])
        if required is not None:
            stated = literal(required, "boolean")
            return None if stated is None else ("required" if stated else "optional")
    when = entry.get("optional_when")
    if when is not None:
        written = arg_at(arguments, when["arg"])
        if written is not None:
            value = written.get("value") if written.get("kind") in OPTIONAL_VALUE_KINDS else None
            if value is None:
                return None
            if type(value) is type(when["equals"]) and value == when["equals"]:
                return "optional"
    required_when = entry.get("required_when")
    if required_when is not None:
        written = arg_at(arguments, required_when["arg"])
        if written is not None and _is_field(written, required_when["equals_field"]):
            return "required"
    if "default_arg" in entry and any(
        arg_at(arguments, reference) is not None
        for reference in references_of(entry["default_arg"])
    ):
        return "optional"
    return str(entry["requirement"])


def references_of(declared: Any) -> list[Any]:
    """A `*_arg` key's references: the list `default_arg` may be, else the one."""
    return list(declared) if isinstance(declared, list) else [declared]


def _is_field(argument: Mapping[str, Any], dotted: str) -> bool:
    """Whether an argument is written as the static field `dotted` names (`<owner>.<name>`, D00
    §5's `field` kind: `builtins.Ellipsis` is `...`)."""
    owner, _, name = dotted.rpartition(".")
    return argument.get("kind") == "field" and argument.get("symbol") == (
        f"{catalog_symbol(owner)}{name}."
    )


def check_marker_keys(entry: Mapping[str, Any], where: str) -> None:
    """The three keys an entry matched on a parameter's markers reads (N3), each in its one
    form: `required_when: {arg: <reference>, equals_field: <owner>.<name>}`, `annotated_default:
    parameter`, and `spelling: {replace: {<from>: <to>}, unless?: {arg: <reference>, equals:
    <literal>}}`."""
    when = entry.get("required_when")
    if when is not None and not (
        isinstance(when, dict)
        and set(when) == {"arg", "equals_field"}
        and argument_reference(when["arg"], spelled=False) is not None
        and isinstance(when["equals_field"], str)
        and "." in when["equals_field"]
    ):
        raise CatalogError(
            f"{where} `required_when` is `{{arg: <reference>, equals_field: <owner>.<name>}}`, "
            f"got {when!r}"
        )
    if "annotated_default" in entry and entry["annotated_default"] != PARAMETER_DEFAULT:
        raise CatalogError(
            f"{where} `annotated_default` is `{PARAMETER_DEFAULT}`, got "
            f"{entry['annotated_default']!r}"
        )
    spelling = entry.get("spelling")
    if spelling is None:
        return
    replace = spelling.get("replace") if isinstance(spelling, dict) else None
    unless = spelling.get("unless") if isinstance(spelling, dict) else None
    if not (
        isinstance(spelling, dict)
        and set(spelling) <= {"replace", "unless"}
        and isinstance(replace, dict)
        and replace
        and all(isinstance(key, str) and isinstance(to, str) for key, to in replace.items())
        and (
            unless is None
            or (
                isinstance(unless, dict)
                and set(unless) == {"arg", "equals"}
                and argument_reference(unless["arg"], spelled=False) is not None
                and isinstance(unless["equals"], str | int | float | bool)
            )
        )
    ):
        raise CatalogError(
            f"{where} `spelling` is `{{replace: {{<from>: <to>}}, unless?: {{arg: <reference>, "
            f"equals: <literal>}}}}`, got {spelling!r}"
        )


def _check_unmarked(entry: Mapping[str, Any], where: str) -> None:
    """The `unmarked` entry (N4), checked: `{unmarked: true, kind, requirement, scalar_only?}`,
    `kind` a request parameter's and `requirement` a call entry's."""
    if (
        not set(entry) <= _UNMARKED_KEYS
        or entry.get("unmarked") is not True
        or entry.get("kind") not in _PARAMETER_KINDS
        or entry.get("requirement") not in _CALL_REQUIREMENTS
        or not isinstance(entry.get("scalar_only", False), bool)
    ):
        raise CatalogError(
            f"{where} the `unmarked` entry is `{{unmarked: true, kind, requirement, "
            f"scalar_only?}}`, got {entry!r}"
        )


def unmarked_request_param(catalog: Catalog) -> Mapping[str, Any] | None:
    """The catalog's one `unmarked` entry (N4), or None; checked by `request_param_calls`, which
    every reader calls first. Two are refused."""
    found = [
        entry
        for entry in catalog.matches.get("request_params") or []
        if isinstance(entry, dict) and "unmarked" in entry
    ]
    if len(found) > 1:
        raise CatalogError(
            f"loading catalog {catalog.source}: `request_params` declares `unmarked` twice"
        )
    return found[0] if found else None


def body_field_requirement(
    declared: Mapping[str, Any], marker: Marker | None, parameter: Mapping[str, Any]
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
        and declared.get("annotated_default") == PARAMETER_DEFAULT
        and parameter.get("declares_default") is True
    ):
        return "optional"
    entry = {
        "requirement": "required",
        **{key: declared[key] for key in ("required_when", "default_arg") if key in declared},
    }
    return str(requirement_of_call(entry, list(marker.site.get("arguments") or [])))


# The literal kinds (D00 §5) an `optional_when` value is read from.
OPTIONAL_VALUE_KINDS = frozenset({"string", "int", "long", "float", "double", "boolean"})


def literal(argument: Mapping[str, Any] | None, kind: str) -> Any:
    """The value of an argument written as a literal of `kind` (D00 §5), else None."""
    if argument is None or argument.get("kind") != kind:
        return None
    return argument.get("value")
