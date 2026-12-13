"""Reads the prefix one mount gives on one path."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.shapes.inbound_routes import (
    TRAILING_SLASH,
    UNROOTED_PATH,
    is_unrooted,
)
from sextant.application.resolve.value_index import EXPRESSION, LITERAL, STRING, Answer
from sextant.application.resolve.values import Path


def _read_as(answer: Answer) -> str:
    """What an argument not read whole read as, in words: its text with the holes unfilled,
    or why the walk gave no value."""
    if answer.kind == EXPRESSION or answer.inexact:
        return f"`{answer.value}`"
    if answer.kind == LITERAL:
        return f"`{answer.value}`, not a string"
    return f"no value ({answer.reason or answer.kind})"


def _prefix_refusal(refuses: frozenset[str], text: str, whole: bool) -> str | None:
    """The word a framework's refusal of a PREFIX is filed under (plan 2026-11-08 N7, ruling
    R4), or None. The empty prefix is no prefix and is never refused here. `unrooted`: one not
    starting with `/`, decided where its first character was read (`is_unrooted`);
    `trailing_slash`: one ending in `/`, a lone `/` included (a text whose last piece is unread
    ends in its hole, never in `/`)."""
    if not text:
        return None
    if "unrooted" in refuses and is_unrooted(text, whole):
        return UNROOTED_PATH
    if "trailing_slash" in refuses and text.endswith("/"):
        return TRAILING_SLASH
    return None


def _joined_text(
    parts: Sequence[Any], read: Sequence[tuple[str, bool] | None]
) -> tuple[str, bool] | None:
    """The text a held prefix's parts give, joined (`prefix_default`): each text as written,
    each argument as `read` in its order; whole where every argument was read whole. None
    where an argument read as nothing."""
    texts: list[str] = []
    whole = True
    arguments = iter(read)
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
            continue
        text = next(arguments)
        if text is None:
            return None
        texts.append(text[0])
        whole = whole and text[1]
    return "".join(texts), whole


def _text_of(answer: Answer) -> tuple[str, bool] | None:
    """A mount path's text and whether it was read whole: an exact string literal (True), a
    template with its holes unfilled (False); None where nothing was read."""
    if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact:
        return str(answer.value), True
    if answer.kind == EXPRESSION and isinstance(answer.value, str):
        return answer.value, False
    return None


def _stated(answer: Answer, on: Path) -> Answer:
    """`answer` read on `on`, not `narrowed` where `on` names the test it was chosen under
    (`Path.written_under`): the row it gives states that test as its condition, so it is that
    arm's value exactly (ruling R18 (b), as `fluent`'s url reader)."""
    if answer.narrowed and on.written_under():
        return replace(answer, narrowed=False)
    return answer
