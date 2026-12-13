"""Checks the capture words of one root or step at load."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.arguments import valid_via_arity
from sextant.application.resolve.shapes.chain_words import (
    _ARG_REFERENCE,
    _ARGUMENT_FIELDS,
    _BEAN_VIA,
    _CHANNEL_NAME_FIELDS,
    _HANDLER_NONE,
    _VERB_CASES,
    _WHEN_KEYS,
    CLASS_PATH,
    HANDLER_THROUGH,
    NARROWED_BY,
    _capture_reference,
    _is_verb_list,
    _valid_bean_via,
    _valid_verb_list,
)
from sextant.application.resolve.shapes.class_paths import class_label_rules
from sextant.application.resolve.shapes.rooting import _catalog_symbol, catalog_symbols


def _validate_captures(
    entries: list[dict[str, Any]], catalog: Catalog, *, allow_when: bool
) -> None:
    """Refuses a catalog whose `url`/`body`/`response`/`channel`/`host`/`port` capture does
    not name a call-site position (`ports/catalogs.py`'s own discipline
    again: an unchecked value does not stay in the file).

    These four fields address an argument by position, and anything that is
    not `argN` — a typo, a bare number, a field name — silently captures
    nothing: the row still derives, with the payload column NULL and the url
    unresolved, which is indistinguishable from a call site that genuinely
    carries neither. A capture out of *range* is a different answer and
    cannot be checked here, because the range belongs to each matched call
    site rather than to the catalog; ruling I1 already covers it at derive
    time, where the site is known.

    `url`/`channel` exclusivity is NOT checked here, per entry — that is
    `validate_url_channel_exclusivity`'s own job, over the UNION of every
    root's and every step's own captures (fix round 1: a per-entry-only
    check let `channel` on one step and `url` on a DIFFERENT step load with
    no error at all, silently discarding the url capture at derive time —
    mutation-proven against a real okhttp-shaped probe).

    `when` (D02 §2's `fluent` style) is a STEP's own guard — a root starts
    the chain, with no prior capture a guard could ever condition, so
    `allow_when=False`
    (roots) refuses ANY declared `when` outright, well-formed or not;
    `allow_when=True` (steps) instead checks the guard is exactly `{arg:
    int, equals: str}`. Both checked here, at the same load-time pass,
    rather than only discovered the first time a call site reaches a
    misplaced or malformed guard."""
    for entry in entries:
        for field, value in entry["captures"].items():
            # N8's list form: a reference beside `absent` and `case`, each checked, because a
            # misspelt one would load and read every row as GET.
            if field == "http_method" and _is_verb_list(value) and not _valid_verb_list(value):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`http_method: {value!r}` — a verb list reads `{{keyword: name}}` or "
                    f"`{{arg: N, keyword: name}}` beside `absent: <verb>` and `case: "
                    f"{'|'.join(_VERB_CASES)}` (D02 §2's `fluent` style)"
                )
            # `{bean_via: argN}` is a position too (spec 2026-09-21 §4): the
            # argument at it is read as a bean reference rather than as the
            # value itself — the container hop, `channel: {bean_via: arg0}`.
            if field in _ARGUMENT_FIELDS and not (
                _capture_reference(value) is not None or _valid_bean_via(value)
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`{field}: {value}`, which is not a call-site position — an argument "
                    f"capture reads `argN`, `{{keyword: name}}`, `{{arg: N, keyword: name}}` "
                    f"or `{{{_BEAN_VIA}: argN}}` (D02 §4's fluent style)"
                )
            # Spec 2026-09-21 §4: the two consumer captures, each `argN` or its
            # one literal spelling — anything else is a typo that would
            # silently capture nothing, the same reason the check above exists.
            if field == "handler" and not (
                _capture_reference(value) is not None or value == _HANDLER_NONE
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`handler: {value}` — a handler reads `argN` or is the literal "
                    f"`{_HANDLER_NONE}` (spec 2026-09-21 §5's `discard`)"
                )
            if field in _CHANNEL_NAME_FIELDS and not (
                _ARG_REFERENCE.match(str(value)) or _valid_bean_via(value)
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`{field}: {value!r}` — a channel name reads `argN` or "
                    f"`{{{_BEAN_VIA}: argN}}` (spec 2026-09-21 §4, §5)"
                )
        when = entry.get("when")
        if when is None:
            continue
        if not allow_when:
            raise CatalogError(
                f"loading catalog {catalog.source}: root `{entry['method']}` declares "
                f"`when` — `when` guards steps only; a root has no prior chain to guard "
                f"(D02 §2's `fluent` style)"
            )
        if not _valid_when(when):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` declares "
                f"`when: {when!r}`, which must be `{{arg: int, equals: str}}` exactly "
                f"(D02 §2's `fluent` style, the value-guarded step)"
            )


def _valid_when(when: Any) -> bool:
    """Whether a declared `when` guard is exactly `{arg: int, equals:
    str}` — no missing key, no extra key, no wrong-typed value."""
    return (
        isinstance(when, dict)
        and set(when) == _WHEN_KEYS
        and isinstance(when.get("arg"), int)
        and isinstance(when.get("equals"), str)
    )


def _validated_compose(
    root: dict[str, Any], catalog: Catalog
) -> tuple[str, tuple[str, ...], str] | None:
    """A root's `compose:` as `(field, halves, join)` (spec 2026-09-21 §4):
    exactly one field naming a non-empty list of halves, beside a `join`
    string — or None for the root that declares none. Refused otherwise,
    because a malformed composition would derive `path` NULL on every chain
    from the root with nothing saying why."""
    compose = root.get("compose")
    if compose is None:
        return None
    fields = [key for key in compose if key != "join"] if isinstance(compose, dict) else []
    halves = compose.get(fields[0]) if len(fields) == 1 else None
    if (
        halves is None
        or not isinstance(compose.get("join"), str)
        or not isinstance(halves, list)
        or not halves
        or not all(isinstance(half, str) for half in halves)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root['method']}` declares "
            f"`compose: {compose!r}`, which must be `{{<field>: [half, …], join: str}}` "
            f"exactly (spec 2026-09-21 §4)"
        )
    return str(fields[0]), tuple(str(half) for half in halves), str(compose["join"])


def _validated_method_annotation(
    root: dict[str, Any], catalog: Catalog
) -> tuple[str, str, str] | None:
    """A root's `method_annotation:` as `(annotation descriptor, arg, into)`
    (spec 2026-09-21 §4): the constructing method's own annotation, the
    attribute to read and the capture field it fills — exactly those three
    strings, or None for the root that declares none. `annotation` is
    converted to the SCIP form the annotation index is keyed in, once here."""
    declared = root.get("method_annotation")
    if declared is None:
        return None
    if (
        not isinstance(declared, dict)
        or set(declared) != {"annotation", "arg", "into"}
        or not all(isinstance(declared[key], str) and declared[key] for key in declared)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root.get('method')}` declares "
            f"`method_annotation: {declared!r}`, which must be `{{annotation, arg, into}}` "
            f"exactly (spec 2026-09-21 §4)"
        )
    return _catalog_symbol(declared["annotation"]), declared["arg"], declared["into"]


# The two linked-call ladders an entry may declare, each keyed to the capture
# it reads for: `channel_via` resolves `channel` (Task 12), `url_via` resolves
# `url` (A2 Task 8) — one grammar, `{owner, method, arg}`, two positions.
_VIA_KEYS = {"channel_via": "channel", "url_via": "url"}


def _merged_captures(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry's own `captures` plus its `channel_via`/`url_via` ladder,
    when declared — folded into the SAME dict `_resolve_captures`/
    `_step_captures` already fold forward chain-wide, so a root's own
    `channel_via` forms travel alongside its `channel` capture through
    every later step exactly like `http_method`/`response_is` already do
    (neither is an `argN` position, so both take the same literal
    pass-through branch in `_resolve_captures`). Only ever called on an
    entry `_validate_channel_via_entries` already checked, at `run` start —
    `_channel_via_forms`'s own `_catalog_symbol` conversion is safe here."""
    captures = dict(entry.get("captures", {}))
    for key in _VIA_KEYS:
        if key in entry:
            captures[key] = _channel_via_forms(entry, key)
    return captures


def _with_narrowing(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root that captures a handler, with the catalog's `annotations` under
    `NARROWED_BY` (design 2026-11-23 §4b): a decorator on the handler states the methods it
    serves, as an annotation on a handler does (`spring-mvc.yml`). Each entry is `{fqn,
    method: [verbs]}` or `{fqn, method_from: {arg: N, keyword: name}}`, the list form read as
    written. Unchanged where the catalog declares none or the root captures no handler."""
    entries = catalog.matches.get("annotations")
    if entries is None or "handler" not in captures:
        return captures
    where = f"{catalog.source}: annotations"
    if not isinstance(entries, list) or not entries:
        raise CatalogError(f"loading catalog {where}: a non-empty list of entries is required")
    narrowing = []
    for entry in entries:
        fqn = entry.get("fqn") if isinstance(entry, Mapping) else None
        verbs = entry.get("method") if isinstance(entry, Mapping) else None
        read = entry.get("method_from") if isinstance(entry, Mapping) else None
        if (
            not isinstance(fqn, str)
            or "." not in fqn
            or set(entry) not in ({"fqn", "method"}, {"fqn", "method_from"})
            or (
                verbs is not None
                and not (
                    isinstance(verbs, list)
                    and verbs
                    and all(isinstance(v, str) and v for v in verbs)
                )
            )
            or (
                read is not None
                and not (
                    isinstance(read, Mapping)
                    and (_capture_reference(dict(read)) is not None or _valid_verb_list(read))
                )
            )
        ):
            raise CatalogError(
                f"loading catalog {where}: `{entry!r}` — an entry is `{{fqn, method: [verbs]}}` "
                f"or `{{fqn, method_from: {{arg: N, keyword: name}}}}`"
            )
        owner, _, name = fqn.rpartition(".")
        narrowing.append(
            {
                "owners": catalog_symbols(owner, where),
                "method": name,
                "http_method": list(verbs) if verbs is not None else dict(read or {}),
            }
        )
    return {**captures, NARROWED_BY: tuple(narrowing)}


def class_field(template: str) -> str | None:
    """The field a `class_path` template's one `{field:<name>}` names; None where it names
    none, or more than one."""
    found = re.findall(r"\{field:([A-Za-z_][A-Za-z0-9_]*)\}", template)
    return found[0] if len(found) == 1 else None


def _with_class_path(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root whose `url` capture reads a class (`{arg, keyword, class_path,
    case}`): the reference stays the `url` capture, and the template and the case go under
    `CLASS_PATH`. The template holds `{name}`, the class's name, or `{field:<name>}`, the value
    of that field of the class (`url = "/api/"`, read by the value walk, 2026-12-02), and may
    hold `{label}`, read by the catalog's `class_label`; `case: lower` respells the name. A
    list of such templates is one reading per template (Home Assistant's `url` and each member
    of `extra_urls`). Unchanged for every other capture."""
    url = captures.get("url")
    if not isinstance(url, Mapping) or "class_path" not in url:
        return captures
    template, case = url["class_path"], url.get("case")
    templates = template if isinstance(template, list) else [template]
    if (
        not templates
        or not all(isinstance(each, str) for each in templates)
        or any("{name}" not in each and class_field(each) is None for each in templates)
        or case not in (None, "lower")
        or any(("{label}" in each) != ("class_label" in catalog.matches) for each in templates)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: {where} `class_path` is a text, or a list of "
            f"texts, that holds "
            f"`{{name}}` or one `{{field:<name>}}`, beside `case: lower` or none, and holds "
            f"`{{label}}` exactly where "
            f"the catalog declares `class_label` (D02 §2's `fluent` style)"
        )
    class_label_rules(catalog.matches, catalog.source)
    reference = {key: value for key, value in url.items() if key not in ("class_path", "case")}
    # A position with no keyword (`*models`) is the spelled form, `argN`.
    return {
        **captures,
        "url": reference if "keyword" in reference else f"arg{reference.get('arg', 0)}",
        CLASS_PATH: (tuple(templates), case),
    }


@dataclass(frozen=True)
class HandlerClass:
    """`matches.supertype` of a catalog that declares `dispatch` (the servlet catalog's word):
    the framework class whose subclasses answer by the names of their methods."""

    owners: tuple[str, ...]
    # The class the framework uses where the handler argument is not written (the handler
    # capture's `absent`), None where the catalog states none.
    absent: str | None = None


def _with_handler_through(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root that captures a handler, with the catalog's `supertype` under
    `HANDLER_THROUGH`: a handler value that is a class below it is read by the catalog's
    `dispatch` table. A handler capture `{arg, keyword, absent: <class>}` names the class
    the framework uses where the argument is not written; the reference stays the capture.
    Unchanged where the catalog declares none."""
    declared = catalog.matches.get("supertype")
    if declared is None or "handler" not in captures:
        return captures
    owners = catalog_symbols(declared, f"{catalog.source}: supertype")
    handler, absent = captures["handler"], None
    if isinstance(handler, Mapping) and "absent" in handler:
        if not isinstance(handler["absent"], str):
            raise CatalogError(
                f"loading catalog {catalog.source}: {where} `handler.absent` is one class name"
            )
        (absent,) = catalog_symbols(handler["absent"], f"{catalog.source}: {where} handler.absent")
        handler = {key: value for key, value in handler.items() if key != "absent"}
    return {
        **captures,
        "handler": handler,
        HANDLER_THROUGH: HandlerClass(tuple(owners), absent),
    }


def _validate_channel_via_entries(entries: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `channel_via` or `url_via` ladder before any call
    site is matched, on the RAW (pre-`_catalog_symbol`) `roots`/`steps`
    entries — the same two-phase discipline `single_call.catalog_words.validate_methods`
    keeps for its own `channel_via` (shape checked here; `_channel_via_forms`'s
    symbol conversion only ever runs on an entry this already passed).
    A ladder without the capture it reads for (`channel_via` without
    `channel`, `url_via` without `url`) is missing the position it
    describes — the same `single_call` rule, `_merged_captures` never
    reaches it because this raises first."""
    for entry in entries:
        for key, field in _VIA_KEYS.items():
            # `url_via` reads ONE position: a URL is one string, where a topic
            # list is several — so `all_strings` is `channel_via`'s alone.
            arg_forms = 'int|"all_strings"' if key == "channel_via" else "int"
            for form in _channel_via_entries(entry, key):
                valid = (
                    isinstance(form, dict)
                    and isinstance(form.get("owner"), str)
                    and isinstance(form.get("method"), str)
                    and (
                        isinstance(form.get("arg"), int)
                        or (key == "channel_via" and form.get("arg") == "all_strings")
                    )
                    # `arity` is optional, and an int when declared: the linked
                    # call's argument count, which tells a one-string constructor from the
                    # four-argument constructor once owner and method agree.
                    and valid_via_arity(form)
                    # `descriptor` is optional too, and a string when declared: the
                    # linked call's whole JVM descriptor (spec 2026-09-21 §5), which
                    # tells `ContainerProperties(String...)` from `(Pattern)` where
                    # arity cannot — both take one argument.
                    and ("descriptor" not in form or isinstance(form["descriptor"], str))
                )
                if not valid:
                    raise CatalogError(
                        f"loading catalog {catalog.source}: `{entry.get('method')}` declares "
                        f"a `{key}` entry that must be `{{owner, method, arg: {arg_forms}, "
                        f"arity?: int, descriptor?: str}}`, "
                        f"got {form!r}"
                    )
            if key in entry and field not in entry.get("captures", {}):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry.get('method')}` declares "
                    f"`{key}` without a `{field}` capture — `{key}` says how to read an "
                    f"instance already named by `{field}`, never a position on its own "
                    f"(D02 §2's `fluent` style, mirroring single_call's own rule)"
                )


def _channel_via_entries(entry: dict[str, Any], key: str = "channel_via") -> list[Any]:
    """`channel_via`'s (or `url_via`'s — `key`) `{owner, method, arg}` |
    `[{...}, ...]` grammar, normalized to a list without touching the
    entries themselves — the `single_call`/`interface_implementation`
    precedent, shared in spirit rather than in code (this module owns its
    own root/step shape, never a `methods`/`registration` row)."""
    via = entry.get(key)
    if via is None:
        return []
    return via if isinstance(via, list) else [via]


def _channel_via_forms(entry: dict[str, Any], key: str = "channel_via") -> list[dict[str, Any]]:
    """`channel_via` (or `url_via` — `key`) entries, each declared `owner`
    converted to the SCIP symbol form once — only ever called on an entry
    `_validate_channel_via_entries` already passed, at `run` start."""
    return [
        {
            "owner": _catalog_symbol(form["owner"]),
            "method": form["method"],
            "arg": form["arg"],
            **({"arity": form["arity"]} if "arity" in form else {}),
            **({"descriptor": form["descriptor"]} if "descriptor" in form else {}),
        }
        for form in _channel_via_entries(entry, key)
    ]
