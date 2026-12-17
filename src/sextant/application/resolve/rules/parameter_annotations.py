"""Reads what a handler's `request_params` annotations require of each parameter."""

import re
from typing import Any

from sextant.application.resolve.rules.request_params import AnnotatedParam


def name_of(parameter: dict[str, Any], args: dict[str, Any], entry: AnnotatedParam) -> str | None:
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
    for attribute in entry.name_attrs:
        written = args.get(attribute)
        if isinstance(written, str) and written:
            return written
    declared = parameter.get("name")
    if not (isinstance(declared, str) and declared):
        return None
    spelling = entry.fallback_spelling
    if spelling is not None and _respelled(declared, _fallback(declared, spelling), entry.kind):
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
    entry: AnnotatedParam,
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
    if entry.requirement == "optional":
        return "optional"
    if entry.required_attr is not None and args.get(entry.required_attr) is False:
        return "optional"
    if entry.default_attr is not None and entry.default_attr in args:
        return "optional"
    if erased in entry.optional_types:
        return "optional"
    if any(use["annotation"] in nullable for use in parameter.get("annotations", [])):
        return "optional"
    if parameter.get("declares_default") is True:
        return "optional"
    return "required"
