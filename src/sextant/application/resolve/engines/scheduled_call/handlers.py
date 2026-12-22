"""The handler argument of a claimed call: the function the signature stands for, through the
catalog's `views` (`shapes/sent_functions.py`), or the task handed over itself. A signature
that reaches none gives no handler, never a guessed one.
"""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.resolve.base.value_index import Trail, ValueIndex
from sextant.application.resolve.engines.scheduled_call.words import ScheduledCallWords
from sextant.application.resolve.shapes.sent_functions import sent_functions
from sextant.application.resolve.values.paths import combine
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.rows import called_function
from sextant.application.resolve.values.walking import PRODUCER_CALLED_OBJECT


def handlers_of(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int,
    words: ScheduledCallWords,
    reader: Any,
) -> Iterator[tuple[str, Trail]]:
    """The functions the signature argument stands for: the view call that made it, then that
    call's receiver; or the task handed over itself (Celery reads its name)."""
    for producer, path in producer_paths(index, site, slot, reader):
        if producer.caller is None or producer.ordinal is None:
            continue
        view = index.calls.sites[(producer.caller, producer.ordinal)]
        if view.get("receiver") is None:
            continue
        for function, trail in sent_functions(index, view, set(words.views), set()):
            if (both := combine(path.trail, trail)) is not None:
                yield function, both
    for producer, path in producer_paths(index, site, slot, PRODUCER_CALLED_OBJECT):
        ended = producer.ended_at
        if ended is not None and (task := called_function(ended)) is not None:
            yield task, path.trail
