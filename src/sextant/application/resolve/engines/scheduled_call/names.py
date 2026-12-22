"""The name argument of a claimed call, read by the value walk."""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.value_index import LITERAL, STRING, Trail, ValueIndex
from sextant.application.resolve.engines.scheduled_call.words import ScheduleCall
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.walking import PRODUCER


def names_of(
    index: ValueIndex, site: Mapping[str, Any], call: ScheduleCall
) -> Iterator[tuple[str | None, Trail]]:
    """The entry's name: `""` where the call writes none, NULL where it is not read."""
    slot = argument_slot(site["arguments"] or [], call.name)
    if slot is None:
        yield "", ()
        return
    if slot == UNPACKED_SLOT:
        yield None, ()
        return
    for producer, path in producer_paths(index, site, slot, PRODUCER):
        ended = producer.ended_at
        name = None
        if ended is not None and ended.kind == LITERAL and ended.literal_kind == STRING:
            name = str(ended.value)
        yield name, path.trail
