"""Reads the catalog entries that state what a library call does."""

import re
from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.domain.closed_sets import TargetKind, TerminalKind
from sextant.domain.symbols import type_descriptor
from sextant.ingress.catalogs.argument_checks import _is_argument_reference
from sextant.ingress.catalogs.catalog_fields import _closed

# The three ways one `terminals` rule may name a callee (D02 §2j). Exactly one
# per rule: a rule naming none reaches nothing and would sit in the catalog
# looking like a rule, and a rule naming two says two different things about
# the same answer.
_TERMINAL_ROUTES = ("owner", "supertype", "scanned_by")


def _terminals(raw: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    """The `terminals` block, with every rule checked HERE (D02 §2j, W30).

    `kind` and `target` are written straight into closed columns of `call_edges`
    and out into the exported bundle, so they take the same check `protocol` and
    `direction` take and for the reason `_closed` gives: `kind: persistance`
    is not a new kind of terminal, it is a typo, and the file it came from is
    the last place naming it is cheap. Unchecked, it reached the column, the
    rendered `Reaches` cell and the bundle without a word.

    The route check is the same argument one level up. A rule naming none of
    the three matched nothing and said so nowhere; a missing `kind` raised a
    bare `KeyError` at resolve time, with no catalog path in it.
    """
    declared = raw.get("terminals", [])
    if not isinstance(declared, list):
        raise CatalogError(f"loading catalog {path}: `terminals` must be a list of rules")
    for rule in declared:
        if not isinstance(rule, dict):
            raise CatalogError(f"loading catalog {path}: each `terminals` rule must be a mapping")
        routes = [name for name in _TERMINAL_ROUTES if name in rule]
        if len(routes) != 1:
            raise CatalogError(
                f"loading catalog {path}: a `terminals` rule names "
                f"{', '.join(routes) or 'none'} — exactly one of "
                f"{', '.join(_TERMINAL_ROUTES)} is required (D02 §2j)"
            )
        _closed(rule, "kind", TerminalKind, path)
        if "target" in rule:
            _closed(rule, "target", TargetKind, path)
    return list(declared)


# The conditions a `hand_off_effects` entry may say a call refuses on (spec 2026-11-02 rule
# 7). A closed set: a condition the walk does not implement would read as never holding.
_REFUSALS = ("bound_elsewhere",)


def _hand_off_effect(entry: Any, path: Path) -> dict[str, Any]:
    """One `hand_off_effects` entry, checked and converted: the owner as a type symbol (the
    facts' spelling), each `argN` as its index."""
    where = f"loading value model {path}: a `hand_off_effects` entry"
    if not isinstance(entry, dict) or not all(
        entry.get(key) for key in ("owner", "method", "descriptor", "arg", "by")
    ):
        raise CatalogError(
            f"{where} needs `owner`, `method`, `descriptor`, `arg` and the `by` that measured "
            f"it, got {entry!r}"
        )
    unknown = set(entry) - {
        "owner",
        "method",
        "descriptor",
        "arg",
        "binds",
        "refuses",
        "hands_to",
        "by",
        "rows",
    }
    if unknown:
        raise CatalogError(f"{where} declares keys this loader does not read: {sorted(unknown)}")
    binds = entry.get("binds")
    if binds is not None and (
        not isinstance(binds, dict)
        or set(binds) != {"part", "to"}
        or not isinstance(binds["part"], str)
    ):
        raise CatalogError(f"{where}: `binds` is `{{part, to}}`, got {binds!r}")
    refuses = entry.get("refuses")
    if refuses is not None and (refuses not in _REFUSALS or binds is None):
        raise CatalogError(
            f"{where}: `refuses` is one of {list(_REFUSALS)} and needs `binds`, got {refuses!r}"
        )
    hands_to = entry.get("hands_to") or []
    if not isinstance(hands_to, list) or not all(
        isinstance(handed, dict)
        and set(handed) == {"owner", "method", "descriptor", "arg"}
        and all(handed.values())
        for handed in hands_to
    ):
        raise CatalogError(
            f"{where}: `hands_to` is a list of `{{owner, method, descriptor, arg}}`, "
            f"got {hands_to!r}"
        )
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "descriptor": str(entry["descriptor"]),
        "arg": _arg_index(entry["arg"], where),
        "hands_to": [
            {
                "owner": type_descriptor(str(handed["owner"])),
                "method": str(handed["method"]),
                "descriptor": str(handed["descriptor"]),
                "arg": _arg_index(handed["arg"], where),
            }
            for handed in hands_to
        ],
        "binds": None
        if binds is None
        else {"part": binds["part"], "to": _arg_index(binds["to"], where)},
        "refuses": refuses,
        "by": str(entry["by"]),
    }


# What a `returns_argument` entry may say a call does: three forms name its argument N, two
# (`returns_receiver`, `returns_new`) name none
# (design 2026-11-06-reading-decorators §3d, §3e).
_RETURNS_FORMS = ("returns", "result_returns", "result_calls", "returns_receiver", "returns_new")
# The two forms one entry may state together (ruling R5/A1 of 2026-11-25): a decorator usable
# bare or with arguments (`login_required(view)`, `login_required(login_url=...)(view)`).
# Where the call writes argument N, `result_calls`: the result runs it. Where it does not,
# `result_returns`: the result is a decorator that hands back what it is applied to.
_TWO_USES = ("result_returns", "result_calls")
# The form that names no argument: the call returns its receiver, written `returns_receiver:
# true` as a `fluent` step writes it (ruling 4, spec 2026-10-30; plan 3 R13).
_RETURNS_RECEIVER = "returns_receiver"
# The other form that names no argument: the call returns a new object of the type written,
# `returns_new: pkg.Type` (ruled 2026-11-30), for a library call whose body is not read.
_RETURNS_NEW = "returns_new"


def _returns_argument(entry: Any, path: Path) -> dict[str, Any]:
    """One `returns_argument` entry, checked and converted: the owner as a type symbol (the
    facts' spelling, a module's included: `click.decorators` is `click/decorators#`), the one
    form it states, and its `argN` as the position N. The two-use form (`_TWO_USES`) states
    `result_calls` and, under `unwritten`, `result_returns`."""
    where = f"loading value model {path}: a `returns_argument` entry"
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping, got {entry!r}")
    forms = [form for form in _RETURNS_FORMS if form in entry]
    unknown = sorted(set(entry) - {"owner", "method", "by", *_RETURNS_FORMS})
    two_uses = tuple(forms) == _TWO_USES
    if two_uses and entry[forms[0]] != entry[forms[1]]:
        raise CatalogError(
            f"{where}: `result_calls` and `result_returns` on one entry state the two uses of "
            f"ONE argument, written and not written, got {entry!r}"
        )
    if two_uses:
        forms = ["result_calls"]
    if (
        unknown
        or len(forms) != 1
        or not isinstance(entry.get("owner"), str)
        or not isinstance(entry.get("method"), str)
        or not str(entry["method"]).isidentifier()
        or not entry.get("by")
    ):
        raise CatalogError(
            f"{where} is `{{owner, method, <one of {', '.join(_RETURNS_FORMS)}>: <value>, by}}`, "
            f"got {entry!r}"
        )
    if forms[0] == _RETURNS_RECEIVER and entry[_RETURNS_RECEIVER] is not True:
        raise CatalogError(f"{where}: `{_RETURNS_RECEIVER}` is written `true`, got {entry!r}")
    if forms[0] == _RETURNS_NEW and not (
        isinstance(entry[_RETURNS_NEW], str)
        and "." in entry[_RETURNS_NEW]
        and all(part.isidentifier() for part in entry[_RETURNS_NEW].split("."))
    ):
        raise CatalogError(f"{where}: `{_RETURNS_NEW}` is a dotted type name, got {entry!r}")
    stated: Any = entry[forms[0]]
    # `{ arg: N, element: M }`: where the argument is a written tuple, its element M.
    element = None
    if forms[0] == "returns" and isinstance(stated, dict):
        if set(stated) != {"arg", "element"} or not all(
            isinstance(stated[key], int) and not isinstance(stated[key], bool) and stated[key] >= 0
            for key in stated
        ):
            raise CatalogError(
                f"{where}: `returns` is `argN` or `{{arg: N, element: M}}`, got {entry!r}"
            )
        stated, element = f"arg{stated['arg']}", stated["element"]
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "form": forms[0],
        # The receiver is no argument: the position is unused for that form.
        "arg": 0 if forms[0] in (_RETURNS_RECEIVER, _RETURNS_NEW) else _arg_index(stated, where),
        # `returns_new`: the type of the object the call returns, as a type symbol.
        "new": type_descriptor(stated) if forms[0] == _RETURNS_NEW else None,
        "element": element,
        # The two-use form: what the entry states of a call that does not write the argument.
        "unwritten": "result_returns" if two_uses else None,
        "by": str(entry["by"]),
    }


# The `returns_arguments` form an `environment_reads` entry is read as (`terms.ENVIRONMENT_READ`).
ENVIRONMENT_READ = "environment_read"


def _environment_read(entry: Any, path: Path) -> dict[str, Any]:
    """One `environment_reads` entry, checked and converted to a `returns_arguments` row."""
    where = f"loading value model {path}: an `environment_reads` entry"
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping, got {entry!r}")
    key = entry.get("key_arg")
    default = entry.get("default_arg")
    if (
        set(entry) - {"owner", "method", "key_arg", "default_arg", "by"}
        or not isinstance(entry.get("owner"), str)
        or not isinstance(entry.get("method"), str)
        or not str(entry["method"]).isidentifier()
        or not entry.get("by")
        or not _is_argument_reference(key)
        or (default is not None and not _is_argument_reference(default))
    ):
        raise CatalogError(
            f"{where} is `{{owner, method, key_arg, default_arg?, by}}` with each `*_arg` an "
            f"integer or `{{keyword: name}}`, got {entry!r}"
        )
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "form": ENVIRONMENT_READ,
        "arg": key,
        "default": default,
        "by": str(entry["by"]),
    }


def _arg_index(value: Any, where: str) -> int:
    """`argN` as `N`, refused otherwise."""
    if isinstance(value, str) and re.fullmatch(r"arg\d+", value):
        return int(value[3:])
    raise CatalogError(f"{where}: an argument is written `argN`, got {value!r}")
