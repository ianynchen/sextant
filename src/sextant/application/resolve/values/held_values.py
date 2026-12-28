"""Reads what one object holds in a field, once the object is known (`Objects`)."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.value_index import Reached, Step, Trail, ValueIndex
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.construction_runs import ConstructionRuns
from sextant.application.resolve.values.given_fields import GivenFields
from sextant.application.resolve.values.guards import narrowed
from sextant.application.resolve.values.paths import combine
from sextant.application.resolve.values.rows import constructs
from sextant.application.resolve.values.terms import (
    CLASS_BODY,
    READ_CALLED_AT,
    WRITE_OF,
    End,
    Frames,
    WriterCalls,
    Writes,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.symbols import method_descriptor, with_descriptor


class HeldValues:
    """What an object constructed at one place holds: what its constructor writes, what each
    method run on it writes, and what the construction itself gives it. One per walk."""

    def __init__(self, walk: Walking, writes: BindingWrites) -> None:
        self._walk = walk
        self._writes = writes
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._runs = ConstructionRuns(walk)
        self._given = GivenFields(walk, writes)

    def writes_on(
        self,
        symbol: str,
        built: tuple[str, int],
        made: str,
        entered: Trail,
        on_object: Trail,
        receiver: tuple[Any, ...],
        frames: "Frames",
        calls: WriterCalls,
    ) -> list[Reached]:
        """The values of the field `symbol` of the `made` constructed at `built`, reached by the
        path `entered`: read on the path `on_object` as the reading method holds it (`receiver`).
        `calls` are the calls that write the field, with the objects each was made on."""
        reached: list[Reached] = []
        constructed = self._index.calls.sites[built]
        constructor = with_descriptor(
            frames[-1][0],
            method_descriptor(
                str(constructed["owner"]),
                str(constructed["name"]),
                str(constructed["descriptor"]),
            ),
        )
        run = self._runs.of(built, made)
        written = self._written_for(symbol, made)
        named_in = {site[0] for site, *_ in calls.stores}
        given = self._given_to(symbol, built, made, on_object, receiver, frames, run, written)
        # Given a value, and written again under a test: it holds one of the two (ruling R17).
        again = bool(given) and any(writer in run for writer in written)
        reached.extend(narrowed(given) if again else given)
        for writer, writes in written.items():
            runs = () if writer is None else run.get(writer, ())
            for chain in runs:
                # What the constructor runs on the object it makes.
                call = chain[-1][1]
                at = "-" if call == built else f"{call[0]}@{call[1]}"
                held = (*frames, *chain[:-1])
                answers = self._written(
                    symbol, writer, at, writes, on_object, receiver, held, chain[-1]
                )
                reached.extend(narrowed(answers) if again else answers)
            if run and constructs(writer, symbol):
                # What this construction runs is known: any other constructor made another object.
                continue
            another = self._classes.on_another(writer, symbol)
            if another and writer in named_in:
                # The call beside that write names the object it is made on.
                continue
            if (
                writer is None
                or constructs(writer, symbol)
                or (CLASS_BODY in writer and not another)
            ):
                entered_by = (constructor, built)
                reached.extend(
                    self._written(
                        symbol, writer, "-", writes, on_object, receiver, frames, entered_by
                    )
                )
                continue
            self._walk.depends((READ_CALLED_AT, writer))
            if another or writer not in self._index.call_edges.called_at:
                # A write on an object the writer is handed (`hub.reg = v`), which its own
                # call does not name. Or called by nothing here, so by something outside
                # what was scanned, on an object nothing says: what a call on an unplaced
                # object writes.
                reached.extend(
                    (path, replace(answer, inexact=True))
                    for path, answer in self._written(
                        symbol, writer, "-", writes, on_object, receiver, frames, None
                    )
                )
                continue
            run_at = {chain[-1][1] for chain in runs}
            for called, call, ends in calls.setters:
                if called != writer or call in run_at:
                    continue
                for placed, merged in _made_on(ends, built, entered, on_object):
                    answers = self._written(
                        symbol,
                        writer,
                        f"{call[0]}@{call[1]}",
                        writes,
                        merged,
                        receiver,
                        frames,
                        (writer, call),
                    )
                    reached.extend(answers if placed else _not_exact(answers))
        if any(
            self._classes.on_another(writer, symbol) and writer not in named_in
            for writer in written
        ):
            # Which object such a write is made on is not said, nor when: it may be what this
            # one holds, and then no other value is.
            reached = _not_exact(reached)
        for site, slot, ends, named in calls.stores:
            for placed, merged in _made_on(ends, built, entered, on_object):
                step = Step((WRITE_OF, symbol, *receiver), f"{site[0]}@{site[1]}")
                here = combine(merged, (step,))
                if here is not None:
                    answers = self._walk.of_site(self._index.calls.sites[site], slot, here, frames)
                    reached.extend(answers if placed and named else _not_exact(answers))
        return reached

    def _given_to(
        self,
        symbol: str,
        built: tuple[str, int],
        made: str,
        on_object: Trail,
        receiver: tuple[Any, ...],
        frames: "Frames",
        run: Mapping[str, tuple[Frames, ...]],
        written: "Mapping[str | None, Writes]",
    ) -> list[Reached]:
        """What the field holds where no written constructor writes it (`GivenFields`): what the
        call that runs the generated one gives, else its default. Inexact where a method of the
        object nothing here calls writes it: what the generated constructor runs is not read."""
        reached: list[Reached] = []
        calls = self._runs.unwritten(built, run) or [(built, ())]
        for call, chain in calls:
            at = "-" if call == built else f"{call[0]}@{call[1]}"
            given = combine(on_object, (Step((WRITE_OF, symbol, *receiver), at),))
            if given is not None:
                reached.extend(self._given.answers(symbol, call, made, given, (*frames, *chain)))
        for writer in written if reached else ():
            if writer is None or writer in run or CLASS_BODY in writer:
                continue
            self._walk.depends((READ_CALLED_AT, writer))
            if writer not in self._index.call_edges.called_at:
                return [(path, replace(answer, inexact=True)) for path, answer in reached]
        return reached

    def _written_for(self, symbol: str, made: str) -> "dict[str | None, Writes]":
        """The writes of `symbol` an object of the class `made` can hold, by the method that makes
        them."""
        groups = writes_by(self._index, symbol)
        if not self._index.code.rules.attributes_by_name:
            return groups
        kept = self._classes.own_kept(symbol, frozenset((made,)))
        return writes_by(self._index, symbol, kept)

    def _written(
        self,
        symbol: str,
        writer: str | None,
        at: str,
        writes: "Writes",
        trail: Trail,
        receiver: tuple[Any, ...],
        frames: "Frames",
        entered_by: tuple[str, tuple[str, int]] | None,
    ) -> tuple[Reached, ...]:
        """One writing method's writes of `symbol`, on the step naming that write for this
        receiver, answered in the frame of the call that ran it (`entered_by`) where there
        is one: its parameter is the argument at that call."""
        step = Step((WRITE_OF, symbol, *receiver), f"{writer or '-'}@{at}")
        merged = combine(trail, (step,))
        if merged is None:
            return ()
        written, constants, produced = writes
        entered = frames if entered_by is None else frames + (entered_by,)
        return self._writes.binding_writes(written, constants, produced, symbol, merged, entered)


def _made_on(
    ends: Sequence[End], built: tuple[str, int], entered: Trail, on_object: Trail
) -> Iterator[tuple[bool, Trail]]:
    """Each path on which a call that ended at `ends` was made on the object constructed at
    `built`, joined to the path `on_object`, and whether it is known to be that object: a call
    on an object the walk cannot place may be made on any."""
    for target, called_on, called_entered, _ in ends:
        if target is not None and (target != built or combine(entered, called_entered) is None):
            continue
        merged = combine(on_object, called_on)
        if merged is not None:
            yield target is not None, merged


def _not_exact(reached: Iterable[Reached]) -> list[Reached]:
    return [(path, replace(answer, inexact=True)) for path, answer in reached]


def writes_by(
    index: ValueIndex, symbol: str, kept: tuple[tuple[int, ...], ...] | None = None
) -> "dict[str | None, Writes]":
    """Every write of `symbol`, by the method that made it (None for a write naming no
    method), in the three shapes `binding_writes` answers; with `kept` (`ClassReads.own_kept`),
    those at its places alone."""
    groups: dict[str | None, tuple[list[Any], list[Any], list[Any]]] = {}
    shapes: tuple[Sequence[tuple[str | None, Any]], ...] = (
        index.edges.writers.get(symbol, ()),
        index.writes.constants.get(symbol, ()),
        index.writes.produced.get(symbol, ()),
    )
    for shape, writes in enumerate(shapes):
        for at, (writer, entry) in enumerate(writes):
            if kept is None or at in kept[shape]:
                groups.setdefault(writer, ([], [], []))[shape].append((writer, entry))
    return {
        writer: (tuple(written), tuple(constants), tuple(produced))
        for writer, (written, constants, produced) in groups.items()
    }
