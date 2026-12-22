"""The functions a send or a signature stands for: the receiver of a call, walked as the
receiver binder walks it, through any view call it is the result of (`cleanup.s(1)`)."""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.resolve.base.value_index import Trail, ValueIndex
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.rows import called_function
from sextant.application.resolve.values.terms import RECEIVER
from sextant.application.resolve.values.walking import PRODUCER_CALLED_OBJECT


def sent_functions(
    index: ValueIndex,
    site: Mapping[str, Any],
    views: set[str],
    seen: set[tuple[str, int]],
) -> Iterator[tuple[str, Trail]]:
    """The functions `site`'s receiver is, each with the path it was reached by."""
    caller = str(site["caller"])
    ordinals = index.edges.producers.get((caller, int(str(site["receiver"]))), ())
    made = [index.calls.sites.get((caller, ordinal)) for ordinal in ordinals]
    viewed = [m for m in made if m and m.get("name") in views and m.get("receiver") is not None]
    for view in viewed:
        key = (caller, int(str(view["ordinal"])))
        if key not in seen:
            seen.add(key)
            yield from sent_functions(index, view, views, seen)
    if viewed:
        return
    for producer, path in producer_paths(index, site, RECEIVER, PRODUCER_CALLED_OBJECT):
        ended = producer.ended_at
        function = None if ended is None else called_function(ended)
        if function is not None:
            yield function, path.trail
