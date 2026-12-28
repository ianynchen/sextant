"""Finds how the construction of an object runs a method on that object.

    class Config:
        def __init__(self): self.load()
        def load(self): self.url = "http://a/"

`Config()` runs `load` on the object it makes, so what `load` writes is that object's.
"""

from collections.abc import Mapping

from sextant.application.resolve.base.value_index import Code, Kept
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
        self._walk.depends((READ_CALLEES, built))
        found: dict[str, tuple[Frames, ...]] = {}
        for start in self._index.call_edges.callees.get(built, ()):
            first: Frames = ((start, built),)
            below = self._below.get((start, made), self._walk.deps, self._run_below, start, made)
            for method, chains in ((start, ((),)), *below.items()):
                found[method] = (
                    *found.get(method, ()),
                    *((*first, *chain) for chain in chains),
                )
        return found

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
                self._walk.depends((READ_CALLEES, call))
                for callee in self._index.call_edges.callees.get(call, ()):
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
