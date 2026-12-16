"""Reads what a handler's `request_params` annotations require of each parameter."""

import re
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import _catalog_symbol


def name_of(parameter: dict[str, Any], args: dict[str, Any], entry: dict[str, Any]) -> str | None:
    """The first of `name_attrs` written as a non-empty string literal, else the
    parameter's declared name, else None — a parameter compiled without names whose
    annotation wrote none binds something it does not name (§5b).

    A declared name is refused where the entry's `fallback_spelling` respells it: the
    binder that falls back from the parameter's own name to its hyphenated form (CP-25
    row 18, `AbstractArgumentBinder.doResolve`) serves a request carrying EITHER
    spelling, so `pageSize required` would demand a name the framework does not
    require by itself — the row keeps the requirement and names nothing. Where the two
    spellings coincide (`tenant`; a header's `Tenant`, header names comparing
    case-insensitively — the framework's own `CaseInsensitiveMutableHttpHeaders`, the
    same row) the declared name stands."""
    for attribute in entry["name_attrs"]:
        written = args.get(attribute)
        if isinstance(written, str) and written:
            return written
    declared = parameter.get("name")
    if not (isinstance(declared, str) and declared):
        return None
    spelling = entry.get("fallback_spelling")
    if spelling is not None and _respelled(declared, _fallback(declared, spelling), entry["kind"]):
        return None
    return declared


def _respelled(declared: str, fallback: str, kind: str) -> bool:
    """Whether the binder's fallback names a DIFFERENT request value than the declared
    name: exact for a query parameter or cookie, case-insensitive for a header."""
    if kind == "header":
        return declared.casefold() != fallback.casefold()
    return declared != fallback


def _fallback(name: str, spelling: str) -> str:
    """The binder's second spelling of a parameter name (CP-25 row 18):
    `hyphenated` is `NameUtils.hyphenate(name)` — `hyphenate(name, true)`; and
    `hyphenated-capitalized` is `hyphenate(capitalize(name), false)`, the header
    binder's override. Both mirrored from micronaut-core 4.7.6's bytecode below."""
    if spelling == "hyphenated-capitalized":
        return _hyphenate(_capitalize(name), lower_case=False)
    return _hyphenate(name, lower_case=True)


def _capitalize(name: str) -> str:
    """`NameUtils.capitalize`: a name whose first letter is lower-case and whose second
    is upper-case is returned unchanged (`xTenant`); otherwise the first character is
    upper-cased (`contentType` → `ContentType`, `tenant` → `Tenant`)."""
    rest = name[1:]
    if name[0].islower() and rest and rest[0].isupper():
        return name
    return name[0].upper() + rest


def _hyphenate(name: str, *, lower_case: bool) -> str:
    """`NameUtils.hyphenate(String, boolean)`: a name that is already lower-case letters,
    digits and `-` starting with a letter (`isHyphenatedLowerCase`) only has `_` and
    space replaced by `-`; any other has that replacement and then `separateCamelCase`
    with `-` as the separator."""
    replaced = re.sub(r"[_ ]", "-", name)
    if _is_hyphenated_lower_case(name):
        return replaced
    return _separate_camel_case(replaced, lower_case, "-")


def _is_hyphenated_lower_case(name: str) -> bool:
    return bool(name) and all(c.islower() or c in "0123456789-" for c in name) and name[0].isalpha()


def _separate_camel_case(name: str, lower_case: bool, separator: str) -> str:
    """`NameUtils.separateCamelCase(String, boolean, char)`, both loops as compiled.
    With `lowerCase` false: an upper-case character after a non-upper-case one gets the
    separator before it and case is kept (`xTenant` → `x-Tenant`, `ContentType` →
    `Content-Type`); a `.` restarts the word. With `lowerCase` true: every letter is
    lower-cased, and an upper-case character gets the separator before it unless it
    follows an upper-case character, a `.`, or a digit that itself follows an
    upper-case character or the separator (`pageSize` → `page-size`, `apiKEY` →
    `api-key`); a run of separators collapses to one in both."""
    out: list[str] = []
    if not lower_case:
        first = True
        last = "0"
        for c in name:
            if first:
                if c != separator:
                    out.append(c)
                first = False
            elif c.isupper() and not last.isupper():
                if c != separator:
                    out.append(separator)
                out.append(c)
            else:
                if c == ".":
                    first = True
                if c != separator:
                    if last == separator:
                        out.append(separator)
                    out.append(c)
            last = c
        return "".join(out)
    first = True
    last = "0"
    second_last = separator
    for i, c in enumerate(name):
        if c.islower() or not c.isalpha():
            first = False
            if c != separator:
                if last == separator:
                    out.append(separator)
                out.append(c)
        else:
            lower = c.lower()
            if first:
                first = False
                out.append(lower)
            elif (
                last.isupper()
                or last == "."
                or (last.isdecimal() and (second_last.isupper() or second_last == separator))
            ):
                out.append(lower)
            else:
                out.append(separator)
                out.append(lower)
        if i > 1:
            second_last = last
        last = c
    return "".join(out)


def requirement_of(
    parameter: dict[str, Any],
    args: dict[str, Any],
    entry: dict[str, Any],
    erased: str,
    nullable: frozenset[str],
) -> str:
    """`optional` always for an `optional` entry (JAX-RS, reactive routes: absent →
    null, CP-25 rows 9–12). For `binder` — Spring's `resolveArgument` and what
    `MethodParameter.isOptional()` reads (CP-25 rows 2–3, 5), Micronaut's route match
    minus the `required` attribute (rows 6–7) — `optional` when any disjunct holds,
    else `required`:

    - `required_attr` written as the literal `false` (the literal model, D00 §5a);
    - `default_attr` present in the annotation's `args` — a written `defaultValue`
      reaches the class file, an unwritten one does not (row 5);
    - the parameter's erased type is one of the entry's `optional_types` (the
      framework's optional-value container, named on the catalog because this module
      names no language's types);
    - a DECLARATION annotation on the parameter is one of the shape model's
      `nullability.nullable` spellings — Spring's `hasNullableAnnotation()` and the
      stereotype Micronaut maps its spellings onto; the type reference's own
      `nullable` flag is NOT read, because a language whose every reference type may
      be null records `true` there by rule (D00 §5) and the binder rejects such a
      parameter all the same;
    - the parameter `declares_default` (a declared default, R1).
    """
    if entry["requirement"] == "optional":
        return "optional"
    required_attr = entry.get("required_attr")
    if required_attr is not None and args.get(required_attr) is False:
        return "optional"
    default_attr = entry.get("default_attr")
    if default_attr is not None and default_attr in args:
        return "optional"
    if erased in entry["optional_types"]:
        return "optional"
    if any(use["annotation"] in nullable for use in parameter.get("annotations", [])):
        return "optional"
    if parameter.get("declares_default") is True:
        return "optional"
    return "required"


def request_params(catalog: Catalog) -> dict[str, dict[str, Any]]:
    """The catalog's `request_params` entries keyed by annotation descriptor, or
    empty where it declares none. Validated here, at the pass's first use, the way
    `request_body`'s block is where `shapes/request_body.py` reads it: a closed
    vocabulary, because a misspelt key read as absent turns the rule the author wrote
    into a different one silently — `requried_attr` would make every
    `required = false` parameter `required`."""
    declared = catalog.matches.get("request_params")
    # A chain catalog's entries name a CALL, not an annotation (`request_param_calls`), and
    # its engine reads them off the decorators a handler passed: nothing here applies.
    if declared is None or catalog.style in _CALL_STYLES:
        return {}
    where = f"loading catalog {catalog.source}: `request_params`"
    if not isinstance(declared, list):
        raise CatalogError(f"{where} must be a list of entries, got {declared!r}")
    entries: dict[str, dict[str, Any]] = {}
    for entry in declared:
        if not isinstance(entry, dict) or not set(entry) <= _REQUEST_PARAMS_KEYS:
            raise CatalogError(
                f"{where} entries carry only {'/'.join(sorted(_REQUEST_PARAMS_KEYS))}, "
                f"got {entry!r}"
            )
        for key in ("annotation", "kind", "name_attrs", "requirement"):
            if key not in entry:
                raise CatalogError(f"{where} entry lacks `{key}`: {entry!r}")
        if entry["kind"] not in KINDS:
            raise CatalogError(
                f"{where} `kind` must be one of {sorted(KINDS)}, got {entry['kind']!r}"
            )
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
        # The two type lists, converted once to the descriptor form the facts spell
        # (`_catalog_symbol`), and always present so the readers above index them.
        read = dict(entry)
        read["skip_path_variables"] = skip_variables
        for key in ("optional_types", "skip_types"):
            declared_types = entry.get(key, [])
            if not isinstance(declared_types, list):
                raise CatalogError(f"{where} `{key}` must be a list of type names: {entry!r}")
            read[key] = frozenset(_catalog_symbol(str(name)) for name in declared_types)
        entries[_catalog_symbol(str(entry["annotation"]))] = read
    return entries


# Every key a `request_params` entry may carry (spec 2026-09-19 §5b). `required_attr`,
# `default_attr` are the binder's two attributes (Spring declares both, Micronaut only the
# second); `default_annotation` is JAX-RS's separate `@DefaultValue`, informational.
# `optional_types` names the binder's optional-value container and `skip_types` the
# whole-map bindings §5b skips — both TYPE names, so both live on the catalog: this
# module names no language's types (`tests/architecture/test_language_confinement.py`).
# `skip_path_variables: true` is for an annotation whose read serves path and query
# parameters alike (reactive routes' `@Param`): a name that is one of the row's own path
# variables is a path parameter, not a query, and gets no row. `fallback_spelling` names
# the binder's SECOND spelling of an unwritten name — the one it retries with when the
# parameter's own name finds nothing (CP-25 row 18): a declared name the fallback respells
# is a name with two accepted spellings, and the row names nothing rather than one of them.
_REQUEST_PARAMS_KEYS = frozenset(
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
# `hyphenated` is `NameUtils.hyphenate(name)`; `hyphenated-capitalized` is
# `hyphenate(capitalize(name), false)`, the header binder's override (CP-25 row 18).
_FALLBACK_SPELLINGS = frozenset({"hyphenated", "hyphenated-capitalized"})


# D01 §3's inbound `kind` set: `param` only for an API that cannot tell query from form
# (Spring's `@RequestParam`), said on the entry.
KINDS = frozenset({"header", "query", "cookie", "param"})


# `absent` is a route-tree word (§5c), never an annotation's: an annotation binds a value
# and cannot demand its absence.
_REQUIREMENTS = frozenset({"binder", "optional"})


# The styles whose `request_params` entries name a call (design 2026-11-06-reading-decorators
# §3d, approved): a decorator's own arguments say what the parameter is.
_CALL_STYLES = frozenset({"fluent"})
