"""Checks the argument references of a catalog call entry."""

from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError


def _is_argument_reference(value: Any) -> bool:
    """A position, or `{keyword: name}` / `{arg: N, keyword: name}` (`_check_argument_references`'
    form)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value >= 0
    if not isinstance(value, dict) or not set(value) <= _REFERENCE_KEYS:
        return False
    keyword, position = value.get("keyword"), value.get("arg", 0)
    return (
        isinstance(keyword, str)
        and keyword.isidentifier()
        and isinstance(position, int)
        and not isinstance(position, bool)
        and position >= 0
    )


# The styles whose engines read an argument written in a keyword form (`{keyword: name}`,
# `{arg: N, keyword: name}`, design 2026-11-06-reading-decorators §3a), and the keys whose
# every reader there takes such a reference (`value_index.argument_slot`, `arg_at`): `single_call`'s
# own `methods` positions, a `mount`'s four (`router_arg`, `prefix_arg`, `dependencies_arg`,
# `host_arg`),
# a `router_holds` entry's two, a call-naming `request_params` entry's, and `request_body`'s
# `embed_arg` (plan 2026-11-08 Task 7, on a `fluent` catalog). Every
# other `*_arg` key is read as an integer somewhere (`client_arg`, `class_arg`, `value_arg`,
# `block_arg`, `options_arg`, `handler_arg`, `payload_arg`, `receiver_arg`, …), and so is
# `channel_arg` on a catalog that declares `dispatch` (`dispatch_hops`), so a mapping there
# would fail at run time: it is refused at load.
_KEYWORD_ARGUMENT_STYLES = ("fluent", "single_call")
_REFERENCE_ARGUMENT_KEYS = frozenset(
    {
        "url_arg",
        "channel_arg",
        "body_arg",
        "response_arg",
        "record_arg",
        "method_arg",
        "lambda_arg",
        "address_arg_2",
        "router_arg",
        "parent_arg",
        "prefix_arg",
        "dependencies_arg",
        "host_arg",
        "name_arg",
        "required_arg",
        "default_arg",
        "flag_arg",
        "embed_arg",
        "base_arg",
    }
)
# The `*_arg` keys that may hold a LIST of argument references: a `single_call` row's
# `body_arg` (plan 3 ruling R11, the body keywords a library takes in its own precedence) and
# `channel_arg` (ruled 2026-12-02, option A). `url_arg` takes none: that form was not approved.
_LIST_ARGUMENT_KEYS = frozenset({"body_arg", "channel_arg"})
# `annotation_arg` names an annotation attribute's condition (`protocol_hint`, `wrappers`), a
# mapping by design and no argument of a call.
_NOT_AN_ARGUMENT = frozenset({"annotation_arg"})
_REFERENCE_KEYS = frozenset({"arg", "keyword"})


# `request_body`'s keys that name the CALLS a framework marks a parameter with, and how it
# embeds a body (plan 2026-11-08 N4, Task 7): read only by the `fluent` engine, which matches
# a handler's parameters against its markers; an `annotation_driven` catalog reads annotations.
_BODY_CALL_KEYS = ("marker_calls", "bound_by_calls", "embed_arg", "name_arg", "embed_markers")


def _check_request_body(raw: dict[str, Any], path: Path) -> None:
    """`request_body`'s call keys only on a `fluent` catalog, and `bound_by_calls` never beside
    `fallback: sole_unannotated` (which reads no binding): either would be read as nothing."""
    body = (raw.get("matches") or {}).get("request_body")
    if not isinstance(body, dict):
        return
    misplaced = [key for key in _BODY_CALL_KEYS if key in body]
    if misplaced and raw.get("style") != "fluent":
        raise CatalogError(
            f"loading catalog {path}: `request_body` keys {misplaced} name the calls a `fluent` "
            f"catalog's handlers carry; a `{raw.get('style')}` catalog reads annotations"
        )
    if "bound_by_calls" in body and body.get("fallback") == "sole_unannotated":
        raise CatalogError(
            f"loading catalog {path}: `request_body.bound_by_calls` belongs to `fallback: "
            f"sole_unbound`, not `sole_unannotated`"
        )


def _check_argument_references(node: Any, style: Any, path: Path, dispatch: bool = False) -> None:
    """Every mapping a `*_arg` key in the catalog holds is an argument reference: exactly
    `{keyword: name}` or `{arg: N, keyword: name}`, a keyword that is an identifier and a
    position that is a non-negative integer, on a key whose every reader takes one in a style
    that reads it (`_REFERENCE_ARGUMENT_KEYS`). A mapping in another shape, on another key or
    on another style is refused naming the file, since its reader would read it as nothing,
    as half of what it says, or fail at run time."""
    if isinstance(node, dict) and dispatch is False and "dispatch" in node and "style" in node:
        dispatch = True
    if isinstance(node, list):
        for item in node:
            _check_argument_references(item, style, path, dispatch)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key == "url_arg" and isinstance(value, list):
            raise CatalogError(
                f"loading catalog {path}: `url_arg: {value!r}` — `url_arg` is one argument "
                f"reference; only `body_arg` and `channel_arg` take a list"
            )
        if key in _LIST_ARGUMENT_KEYS and isinstance(value, list):
            if (
                style != "single_call"
                or not value
                or not all(_is_argument_reference(one) for one in value)
            ):
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — a list of argument "
                    f"references is read on a single_call row only, a non-empty list, each a "
                    f"position or `{{keyword: name}}` / `{{arg: N, keyword: name}}`"
                )
            continue
        if (
            isinstance(key, str)
            and key.endswith("_arg")
            and key not in _NOT_AN_ARGUMENT
            and isinstance(value, dict)
        ):
            keyword, position = value.get("keyword"), value.get("arg", 0)
            valid = (
                set(value) <= _REFERENCE_KEYS
                and isinstance(keyword, str)
                and keyword.isidentifier()
                and isinstance(position, int)
                and not isinstance(position, bool)
                and position >= 0
            )
            if not valid or style not in _KEYWORD_ARGUMENT_STYLES:
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — an argument is a position, "
                    f"or `{{keyword: name}}` / `{{arg: N, keyword: name}}` on a "
                    f"{' or '.join(_KEYWORD_ARGUMENT_STYLES)} catalog"
                )
            if key not in _REFERENCE_ARGUMENT_KEYS or (dispatch and key == "channel_arg"):
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — `{key}` is read as an "
                    f"argument position only; the keyword forms are read on "
                    f"{', '.join(sorted(_REFERENCE_ARGUMENT_KEYS))}"
                )
        _check_argument_references(value, style, path, dispatch)
