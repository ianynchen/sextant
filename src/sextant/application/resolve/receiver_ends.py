"""Grades one site's walked path ends into its `bound_receivers` rows."""

from dataclasses import dataclass
from typing import Any

from sextant.domain.closed_sets import Evidence, Resolution

# The detail of a path that ends at a `None` read through a test not decided (ruling R18 (c)).
_NONE_ON_A_BRANCH = "is None on this path, under a test not decided"
# One path's end: (path_id, owner, reason, detail), owner None exactly where reason is set,
# and the end's evidence where it is not the walk's own (`declared`, OI-324 part 2).
_Found = (
    tuple[str, str | None, str | None, str | None]
    | tuple[str, str | None, str | None, str | None, Evidence]
)


@dataclass(frozen=True)
class _Walked:
    """One site's walk: its ends, and what the walk read that a binding round can change, as
    the walk records it (`value_index.Kept`): a method's callers, a site's callees, whether a site
    reached a body, a writer's calls — every read, by the site's own positions and by every
    walk inside its walk, the reads `suffixes_kept` keeps an upward path on. None where that
    is not known (a path the walk could not hold), and the site is walked again every round.
    `functions` are the bodies, bare, of the function values a `__call__`'s paths ended at
    (ruling R29), in path order."""

    found: tuple[_Found, ...]
    depends_on: frozenset[Any] | None
    functions: tuple[str, ...] = ()

    @property
    def owners(self) -> frozenset[str]:
        return frozenset(owner for _, owner, *_ in self.found if owner is not None)

    @property
    def reached(self) -> frozenset[str]:
        """What a round counts as newly bound: each owner, and each function body."""
        return self.owners | frozenset(_FUNCTION_MARK + body for body in self.functions)


# What marks a function body among a site's owners when rounds compare what they bound.
_FUNCTION_MARK = "function:"


def _rows(
    caller: str, ordinal: int, found: list[_Found], functions: tuple[str, ...] = ()
) -> list[dict[str, object]]:
    """A site's rows, with the site's own resolution on each (D01's rule: the tier
    describes the site): `resolved` for one type on every path, `narrowed` for several, and
    `partial` where some path reached none. A path that ended at a function value has no
    row (it binds no owner) and counts as one more thing the call may run."""
    bound_tier = _tier(_Walked(tuple(found), None, functions))
    return [
        {
            "caller": caller,
            "ordinal": ordinal,
            "path_id": end[0],
            "owner": end[1],
            "evidence": str(end[4] if len(end) > 4 else Evidence.SYNTAX),
            "resolution": str(
                bound_tier
                if end[1] is not None
                else Resolution.NARROWED
                if _none_on_a_branch(end)
                else Resolution.UNRESOLVED
            ),
            "reason": end[2],
            "detail": end[3],
        }
        for end in found
    ]


def _tier(walked: _Walked) -> Resolution:
    """The site's tier over every path: owners and function bodies alike. A `None` under a
    test not decided is one more value the receiver may hold (ruling R18 (c))."""
    if any(end[1] is None and not _none_on_a_branch(end) for end in walked.found):
        return Resolution.PARTIAL
    if any(_none_on_a_branch(end) for end in walked.found):
        return Resolution.NARROWED
    if len(walked.owners) + len(walked.functions) > 1:
        return Resolution.NARROWED
    return Resolution.RESOLVED


def _none_on_a_branch(end: _Found) -> bool:
    """Whether a path ends at a `None` read through a test not decided."""
    return end[1] is None and str(end[3] or "").endswith(_NONE_ON_A_BRANCH)
