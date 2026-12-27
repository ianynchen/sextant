"""The schedule argument of a claimed call, read by the value walk. A number is the kind `kinds` gives `number`.
A call the catalog's `kinds` names is that kind, written as the code writes it
(`shapes/chain_text.py`); a part not read is written `<not read>` and the row is `partial`.
Anything else is no kind and no expression: `unresolved` where a call made it, else `partial`.
"""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.resolve.base.value_index import (
    LITERAL,
    NUMBER,
    STRING,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.engines.scheduled_call.words import ScheduledCallWords
from sextant.application.resolve.shapes.chain_text import chain_text
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.terms import Producer
from sextant.application.resolve.values.walking import PRODUCER
from sextant.domain.symbols import method_descriptor, short_class_name

_HOLE = "<not read>"
_RESOLVED, _PARTIAL, _UNRESOLVED = "resolved", "partial", "unresolved"
# One reading of the schedule: `(trigger, expression, expression_source, resolution)`.
Schedule = tuple[str | None, str | None, str | None, str]


def schedules_of(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    words: ScheduledCallWords,
    reader: Any,
) -> Iterator[tuple[Schedule, Trail]]:
    for producer, path in producer_paths(index, site, slot, reader):
        yield schedule_of(index, producer, words) or _unread(index, site, slot), path.trail


def schedule_of(
    index: ValueIndex, producer: Producer, words: ScheduledCallWords
) -> Schedule | None:
    """The schedule at the end of one path, or None where it is neither a call of a known kind
    nor a number."""
    if producer.caller is not None and producer.ordinal is not None:
        return _built(index, producer.caller, producer.ordinal, words)
    ended = producer.ended_at
    if (
        ended is not None
        and ended.kind == LITERAL
        and (kind := words.literal_kinds.get(str(ended.literal_kind))) is not None
        and not ended.inexact
    ):
        return kind, str(ended.value), None, _RESOLVED
    return None


def _built(index: ValueIndex, caller: str, ordinal: int, words: ScheduledCallWords) -> Schedule:
    """The schedule a call of a known kind makes, written as the code writes it. A nested call
    is a part not read: `effective` is empty, so no receiver is guessed."""
    made = index.calls.sites[(caller, ordinal)]
    owner = str(made["owner"])
    kind = words.kinds[(owner, str(made["name"]))]
    written = {**made, "name": short_class_name(owner), "arguments": _arguments(index, made)}
    text = chain_text([written], {}, hole=_HOLE)
    assert text is not None  # with a hole every argument has a text
    return kind, text, None, _PARTIAL if _HOLE in text else _RESOLVED


def _arguments(index: ValueIndex, made: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """`made`'s arguments, a name that holds one number or text on every path written as it."""
    written: list[Mapping[str, Any]] = []
    for slot, entry in enumerate(made["arguments"]):
        if entry.get("kind") == "field":
            values = {
                (ended.literal_kind, ended.value)
                if (ended := producer.ended_at) is not None
                and ended.kind == LITERAL
                and ended.literal_kind in (NUMBER, STRING)
                and not ended.inexact
                else None
                for producer, _ in producer_paths(index, made, slot, PRODUCER)
            }
            if len(values) == 1 and (read := values.pop()) is not None:
                entry = {"kind": read[0], "value": read[1], "keyword": entry.get("keyword")}
        written.append(entry)
    return written


def _unread(index: ValueIndex, site: Mapping[str, Any], slot: int) -> Schedule:
    """No kind and no expression. Where a call of this method made the argument, it is named."""
    source = site["arguments"][slot].get("source")
    caller = str(site["caller"])
    ordinals = (
        index.edges.producers.get((caller, int(str(source))), ()) if source is not None else ()
    )
    made = index.calls.sites.get((caller, min(ordinals))) if ordinals else None
    if made is None or not made.get("owner"):
        return None, None, None, _PARTIAL if made is None else _UNRESOLVED
    symbol = method_descriptor(
        str(made["owner"]), str(made["name"]), str(made.get("descriptor") or "()")
    )
    return None, None, symbol, _UNRESOLVED
