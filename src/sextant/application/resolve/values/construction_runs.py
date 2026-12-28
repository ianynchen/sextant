"""Finds how the construction of an object runs a method on that object.

    class Config:
        def __init__(self): self.load()
        def load(self): self.url = "http://a/"

`Config()` runs `load` on the object it makes, so what `load` writes is that object's.

A constructor the code does not write (a dataclass's) runs the object's `__post_init__`.
"""

from collections.abc import Mapping

from sextant.application.resolve.base.value_index import INIT, Code, Kept
from sextant.application.resolve.values import terms
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.terms import READ_CALLEES, Frames
from sextant.application.resolve.values.walking import Walking


def _own_calls(code: Code) -> dict[str, tuple[int, ...]]:
    """Each method's calls on its own object (`self.load()`, `super().__init__(url)`), by
    ordinal."""
    classes = code.fold(ClassReads)
    found: dict[str, list[int]] = {}
    for (method, ordinal), row in code.calls.sites.items():
        if not row.get("read") and (classes.calls_self(row) or classes.calls_super(row)):
            found.setdefault(method, []).append(ordinal)
    return {method: tuple(sorted(ordinals)) for method, ordinals in found.items()}


class ConstructionRuns:
    """One per walk: it reads the walk's index."""

    def __init__(self, walk: Walking) -> None:
        self._walk = walk
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._own_calls = walk.index.code.fold(_own_calls)
        self._below: Kept[tuple[str, str], Mapping[str, tuple[Frames, ...]]] = Kept()

    def of(self, built: tuple[str, int], made: str) -> Mapping[str, tuple[Frames, ...]]:
        """Each method the construction `built` of a `made` runs on the object it makes, with
        the calls that lead to it: the constructor, and what it calls on that object, at any
        depth."""
        found: dict[str, tuple[Frames, ...]] = {}
        for start in self._run_at(built, made):
            first: Frames = ((start, built),)
            below = self._below.get((start, made), self._walk.deps, self._run_below, start, made)
            for method, chains in ((start, ((),)), *below.items()):
                found[method] = (
                    *found.get(method, ()),
                    *((*first, *chain) for chain in chains),
                )
        return found

    def unwritten(
        self, built: tuple[str, int], run: Mapping[str, tuple[Frames, ...]]
    ) -> list[tuple[tuple[str, int], Frames]]:
        """Each call that runs a constructor the code does not write on the object made at
        `built`, with the calls that lead to it: `built` itself, or a `super().__init__(...)`
        of a constructor it runs (`run`, `of`'s answer)."""
        if self._names_none(built):
            return [(built, ())]
        return [
            ((method, ordinal), chain)
            for method, chains in run.items()
            for ordinal in self._own_calls.get(method, ())
            if self._index.calls.sites[method, ordinal]["name"] == INIT
            and self._names_none((method, ordinal))
            for chain in chains
        ]

    def _names_none(self, call: tuple[str, int]) -> bool:
        self._walk.depends((READ_CALLEES, call))
        return not self._index.call_edges.callees.get(call)

    def _run_at(self, call: tuple[str, int], made: str) -> tuple[str, ...]:
        """The methods `call` runs on the `made` it is made on: those it names, or the
        `__post_init__` of a constructor the code does not write. That one's parameters are
        filled by keyword alone: a position of the call is a field's."""
        self._walk.depends((READ_CALLEES, call))
        named = self._index.call_edges.callees.get(call, ())
        row = self._index.calls.sites[call]
        if named or row["name"] != INIT:
            return tuple(named)
        after = self._classes.run_after(made)
        placed = any(one.get("keyword") is None for one in row.get("arguments") or [])
        return () if after is None or placed else (after,)

    def _run_below(self, start: str, made: str) -> tuple[Mapping[str, tuple[Frames, ...]], bool]:
        """What `start`, run on a `made`, runs on that object, at most the path cap of ways
        each."""
        found: dict[str, tuple[Frames, ...]] = {}
        waiting: list[tuple[str, Frames]] = [(start, ())]
        on = frozenset((made,))
        while waiting:
            method, chain = waiting.pop()
            through = {start, *(callee for callee, _ in chain)}
            for ordinal in self._own_calls.get(method, ()):
                call = (method, ordinal)
                for callee in self._run_at(call, made):
                    held = found.get(callee, ())
                    if (
                        callee in through
                        or len(held) >= terms.PATH_CAP
                        or not self._classes.run_by(self._index.calls.sites[call], callee, on)
                    ):
                        continue
                    longer = (*chain, (callee, call))
                    found[callee] = (*held, longer)
                    waiting.append((callee, longer))
        return found, True
