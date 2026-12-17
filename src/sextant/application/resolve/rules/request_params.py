"""Reads a catalog's `request_params`: what makes a handler's parameter a request parameter, an
annotation on it or a call that marks it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.marker_keys import (
    RequiredWhen,
    check_requirement_keys,
    references_of,
    required_when_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.values import argument_reference

# The styles whose `request_params` entries name a call (design 2026-11-06-reading-decorators
# §3d, approved): a decorator's own arguments say what the parameter is.
CALL_STYLES = frozenset({"fluent"})
# D01 §3's inbound `kind` set: `param` only for an API that cannot tell query from form
# (Spring's `@RequestParam`), said on the entry.
KINDS = frozenset({"header", "query", "cookie", "param"})
# `absent` is a route-tree word (§5c), never an annotation's: an annotation binds a value
# and cannot demand its absence.
_REQUIREMENTS = frozenset({"binder", "optional"})
# `hyphenated` is `NameUtils.hyphenate(name)`; `hyphenated-capitalized` is
# `hyphenate(capitalize(name), false)`, the header binder's override (CP-25 row 18).
_FALLBACK_SPELLINGS = frozenset({"hyphenated", "hyphenated-capitalized"})
# Every key an entry naming an annotation may carry (spec 2026-09-19 §5b): what each says is at
# `AnnotatedParam`. `default_annotation` is JAX-RS's separate `@DefaultValue`, informational.
_ANNOTATED_KEYS = frozenset(
    {
        "annotation",
        "kind",
        "name_attrs",
        "requirement",
        "required_attr",
        "default_attr",
        "default_annotation",
        "optional_types",
        "skip_types",
        "skip_path_variables",
        "fallback_spelling",
    }
)
# The keys only an entry matched on a handler parameter's markers reads (plan
# 2026-11-08-python-fastapi-inbound N3); a decorator's own entry (click) never writes them.
_MARKER_KEYS = frozenset({"required_when", "annotated_default", "spelling"})
# The keys an entry naming a call carries.
_CALL_KEYS = _MARKER_KEYS | {
    "owner",
    "method",
    "kind",
    "name_arg",
    "requirement",
    "required_arg",
    "default_arg",
    "flag_arg",
    "optional_when",
}
# The keys of the one `unmarked` entry (N4).
_UNMARKED_KEYS = frozenset({"unmarked", "kind", "requirement", "scalar_only"})
# `name_arg`'s rule form (D02 §1f, §2): every string the call writes positionally.
ALL_STRINGS = "all_strings"
FLAG = "flag"
# What a command-line parameter is (D01 §3's inbound `kind` set, design §3d, approved): a
# positional word, a named value, or a named switch that takes no value. What an HTTP request
# parameter a marker call declares is (N3), on a catalog of routes: a header, a query parameter
# or a cookie (`_PARAMETER_KINDS`).
_CALL_KINDS = frozenset({"argument", "option", FLAG})
_PARAMETER_KINDS = frozenset({"header", "query", "cookie"})
# The framework's default for an entry naming a call: it rejects a command line without the
# parameter, or it does not. `binder` is an annotation word, and `absent` a route-tree one.
_CALL_REQUIREMENTS = frozenset({"required", "optional"})


@dataclass(frozen=True)
class AnnotatedParam:
    """An entry that names an annotation on a handler's parameter (spec 2026-09-19 §5b)."""

    kind: str
    # The attributes that may write the name, the first that does wins.
    name_attrs: tuple[str, ...]
    # `binder`, or `optional` for a framework that serves the request without it.
    requirement: str
    # The binder's two attributes (Spring declares both, Micronaut only the second).
    required_attr: str | None
    default_attr: str | None
    # The binder's optional-value container, and the whole-map bindings §5b skips: TYPE names, so
    # both live on the catalog, because `rules` names no language's types
    # (`tests/architecture/test_language_confinement.py`). Symbols, as the facts spell them.
    optional_types: frozenset[str]
    skip_types: frozenset[str]
    # For an annotation whose read serves path and query parameters alike (reactive routes'
    # `@Param`): a name that is one of the row's own path variables is a path parameter, not a
    # query, and gets no row.
    skip_path_variables: bool
    # The binder's SECOND spelling of an unwritten name — the one it retries with when the
    # parameter's own name finds nothing (CP-25 row 18): a declared name the fallback respells
    # is a name with two accepted spellings, and the row names nothing rather than one of them.
    fallback_spelling: str | None


@dataclass(frozen=True)
class WrittenAs:
    """`{arg, equals}`: the argument `arg` is written as the literal `equals`."""

    arg: Any
    equals: str | int | float | bool


@dataclass(frozen=True)
class Spelling:
    """How a parameter's own name is written on the wire: each key of `replace` with its value,
    unless `unless` holds."""

    replace: Mapping[str, str]
    unless: WrittenAs | None


@dataclass(frozen=True)
class CallParam:
    """An entry that names a call (design 2026-11-06-reading-decorators §3d, approved): a
    decorator a command passed, or a marker call a route handler's parameter carries (N3). Each
    `*_arg` is an argument reference: a position, `{keyword: name}` or `{arg: N, keyword:
    name}`."""

    kind: str
    # `ALL_STRINGS` too.
    name_arg: Any
    # The framework's default, where no argument below says another thing.
    requirement: str
    required_arg: Any
    # Any of them written is a default (N3: `default` and `default_factory`).
    default_arg: tuple[Any, ...]
    flag_arg: Any
    optional_when: WrittenAs | None
    required_when: RequiredWhen | None
    # A marker written in `Annotated` takes the parameter's own default.
    annotated_default: bool
    spelling: Spelling | None


@dataclass(frozen=True)
class UnmarkedParam:
    """The `unmarked` entry (N4): what a parameter carrying none of the catalog's marker calls
    is."""

    kind: str
    requirement: str
    scalar_only: bool


@dataclass(frozen=True)
class RequestParams:
    """`matches.request_params`, checked. The catalog's style says which form its entries have:
    in `CALL_STYLES` they name calls, and in any other an annotation."""

    # By the annotation's symbol.
    annotated: Mapping[str, AnnotatedParam]
    # By the `(owner, method)` of the call.
    calls: Mapping[tuple[str, str], CallParam]
    unmarked: UnmarkedParam | None


def request_params_of(catalog: Catalog) -> RequestParams | None:
    """A catalog's `request_params`, checked, or None where it declares none. A closed
    vocabulary, because a misspelt key read as absent turns the rule the author wrote into a
    different one silently — `requried_attr` would make every `required = false` parameter
    `required`."""
    declared = catalog.matches.get("request_params")
    if declared is None:
        return None
    where = f"loading catalog {catalog.source}: `request_params`"
    if not isinstance(declared, list):
        raise CatalogError(f"{where} must be a list of entries, got {declared!r}")
    if catalog.style not in CALL_STYLES:
        annotated = dict(_annotated(entry, where) for entry in declared)
        return RequestParams(annotated=annotated, calls={}, unmarked=None)
    # A catalog of commands names the decorators a command passed (click); any other names the
    # marker calls a route handler's parameters carry (N3), with their own kinds and keys.
    commands = catalog.root_kind is not None
    calls: dict[tuple[str, str], CallParam] = {}
    unmarked: list[UnmarkedParam] = []
    for entry in declared:
        if not commands and isinstance(entry, dict) and "unmarked" in entry:
            unmarked.append(_unmarked(entry, where))
            continue
        call, param = _call(entry, where, commands)
        if call in calls:
            raise CatalogError(f"{where} names `{entry['owner']}.{entry['method']}` twice")
        calls[call] = param
    if len(unmarked) > 1:
        raise CatalogError(f"{where} declares `unmarked` twice")
    return RequestParams(annotated={}, calls=calls, unmarked=unmarked[0] if unmarked else None)


def _annotated(entry: Any, where: str) -> tuple[str, AnnotatedParam]:
    """An entry naming an annotation, by the annotation's symbol."""
    if not isinstance(entry, dict) or not set(entry) <= _ANNOTATED_KEYS:
        raise CatalogError(
            f"{where} entries carry only {'/'.join(sorted(_ANNOTATED_KEYS))}, got {entry!r}"
        )
    for key in ("annotation", "kind", "name_attrs", "requirement"):
        if key not in entry:
            raise CatalogError(f"{where} entry lacks `{key}`: {entry!r}")
    if entry["kind"] not in KINDS:
        raise CatalogError(f"{where} `kind` must be one of {sorted(KINDS)}, got {entry['kind']!r}")
    if entry["requirement"] not in _REQUIREMENTS:
        raise CatalogError(
            f"{where} `requirement` must be one of {sorted(_REQUIREMENTS)}, "
            f"got {entry['requirement']!r}"
        )
    if not isinstance(entry["name_attrs"], list) or not all(
        isinstance(attribute, str) for attribute in entry["name_attrs"]
    ):
        raise CatalogError(f"{where} `name_attrs` must be a list of attribute names: {entry!r}")
    skip_variables = entry.get("skip_path_variables", False)
    if not isinstance(skip_variables, bool):
        raise CatalogError(f"{where} `skip_path_variables` must be true or false: {entry!r}")
    if "fallback_spelling" in entry and entry["fallback_spelling"] not in _FALLBACK_SPELLINGS:
        raise CatalogError(
            f"{where} `fallback_spelling` must be one of {sorted(_FALLBACK_SPELLINGS)}, "
            f"got {entry['fallback_spelling']!r}"
        )
    optional_types, skip_types = (
        _types(entry, key, where) for key in ("optional_types", "skip_types")
    )
    return catalog_symbol(str(entry["annotation"])), AnnotatedParam(
        kind=entry["kind"],
        name_attrs=tuple(entry["name_attrs"]),
        requirement=entry["requirement"],
        required_attr=entry.get("required_attr"),
        default_attr=entry.get("default_attr"),
        optional_types=optional_types,
        skip_types=skip_types,
        skip_path_variables=skip_variables,
        fallback_spelling=entry.get("fallback_spelling"),
    )


def _types(entry: Mapping[str, Any], key: str, where: str) -> frozenset[str]:
    declared = entry.get(key, [])
    if not isinstance(declared, list):
        raise CatalogError(f"{where} `{key}` must be a list of type names: {entry!r}")
    return frozenset(catalog_symbol(str(name)) for name in declared)


def _call(entry: Any, where: str, commands: bool) -> tuple[tuple[str, str], CallParam]:
    """An entry naming a call, by the call's `(owner, method)`."""
    keys = _CALL_KEYS - _MARKER_KEYS if commands else _CALL_KEYS
    kinds = _CALL_KINDS if commands else _PARAMETER_KINDS
    if not isinstance(entry, dict) or not set(entry) <= keys:
        raise CatalogError(
            f"{where} entries that name a call carry only {'/'.join(sorted(keys))}, got {entry!r}"
        )
    for key in ("owner", "method", "kind", "name_arg", "requirement"):
        if key not in entry:
            raise CatalogError(f"{where} entry lacks `{key}`: {entry!r}")
    if entry["kind"] not in kinds:
        raise CatalogError(f"{where} `kind` must be one of {sorted(kinds)}, got {entry['kind']!r}")
    if entry["requirement"] not in _CALL_REQUIREMENTS:
        raise CatalogError(
            f"{where} `requirement` must be one of {sorted(_CALL_REQUIREMENTS)}, "
            f"got {entry['requirement']!r}"
        )
    default_arg = references_of(entry["default_arg"]) if "default_arg" in entry else []
    for key in ("name_arg", "required_arg", "default_arg", "flag_arg"):
        if key not in entry or (key == "name_arg" and entry[key] == ALL_STRINGS):
            continue
        references = default_arg if key == "default_arg" else [entry[key]]
        if not references or any(
            argument_reference(each, spelled=False) is None for each in references
        ):
            raise CatalogError(
                f"{where} `{key}` is a position, `{{keyword: name}}` or "
                f"`{{arg: N, keyword: name}}`, got {entry[key]!r}"
            )
    when = entry.get("optional_when")
    if when is not None and not _is_written_as(when):
        raise CatalogError(
            f"{where} `optional_when` is `{{arg: <reference>, equals: <literal>}}`, got {when!r}"
        )
    check_requirement_keys(entry, where)
    return (catalog_symbol(str(entry["owner"])), str(entry["method"])), CallParam(
        kind=entry["kind"],
        name_arg=entry["name_arg"],
        requirement=entry["requirement"],
        required_arg=entry.get("required_arg"),
        default_arg=tuple(default_arg),
        flag_arg=entry.get("flag_arg"),
        optional_when=None if when is None else WrittenAs(**when),
        required_when=required_when_of(entry),
        annotated_default="annotated_default" in entry,
        spelling=_spelling(entry.get("spelling"), where),
    )


def _is_written_as(declared: Any) -> bool:
    return (
        isinstance(declared, dict)
        and set(declared) == {"arg", "equals"}
        and argument_reference(declared["arg"], spelled=False) is not None
        and isinstance(declared["equals"], str | int | float | bool)
    )


def _spelling(declared: Any, where: str) -> Spelling | None:
    """`spelling: {replace: {<from>: <to>}, unless?: {arg: <reference>, equals: <literal>}}`."""
    if declared is None:
        return None
    replace = declared.get("replace") if isinstance(declared, dict) else None
    unless = declared.get("unless") if isinstance(declared, dict) else None
    if not (
        isinstance(declared, dict)
        and set(declared) <= {"replace", "unless"}
        and isinstance(replace, dict)
        and replace
        and all(isinstance(key, str) and isinstance(to, str) for key, to in replace.items())
        and (unless is None or _is_written_as(unless))
    ):
        raise CatalogError(
            f"{where} `spelling` is `{{replace: {{<from>: <to>}}, unless?: {{arg: <reference>, "
            f"equals: <literal>}}}}`, got {declared!r}"
        )
    return Spelling(replace=replace, unless=None if unless is None else WrittenAs(**unless))


def _unmarked(entry: Mapping[str, Any], where: str) -> UnmarkedParam:
    """The `unmarked` entry: `{unmarked: true, kind, requirement, scalar_only?}`, `kind` a
    request parameter's and `requirement` a call entry's."""
    scalar_only = entry.get("scalar_only", False)
    if (
        not set(entry) <= _UNMARKED_KEYS
        or entry.get("unmarked") is not True
        or entry.get("kind") not in _PARAMETER_KINDS
        or entry.get("requirement") not in _CALL_REQUIREMENTS
        or not isinstance(scalar_only, bool)
    ):
        raise CatalogError(
            f"{where} the `unmarked` entry is `{{unmarked: true, kind, requirement, "
            f"scalar_only?}}`, got {entry!r}"
        )
    return UnmarkedParam(entry["kind"], entry["requirement"], scalar_only)
