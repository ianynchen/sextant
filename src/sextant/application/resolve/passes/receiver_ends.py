"""Grades one site's walked path ends into its `bound_receivers` rows."""

from dataclasses import dataclass
from typing import Any

from sextant.domain.closed_sets import Evidence, Resolution

# The detail of a path that ends at a `None` read through a test not decided (ruling R18 (c)).
NONE_ON_A_BRANCH = "is None on this path, under a test not decided"
# One path's end: (path_id, owner, reason, detail), owner None exactly where reason is set,
# and the end's evidence where it is not the walk's own (`declared`, OI-324 part 2).
Found = (
    tuple[str, str | None, str | None, str | None]
    | tuple[str, str | None, str | None, str | None, Evidence]
)


@dataclass(frozen=True)
class Walked:
    """One site's walk: its ends, and what the walk read that a binding round can change, as
    the walk records it (`value_index.Kept`): a method's callers, a site's callees, whether a site
    reached a body, a writer's calls — every read, by the site's own positions and by every
    walk inside its walk, the reads `suffixes_kept` keeps an upward path on. None where that
    is not known (a path the walk could not hold), and the site is walked again every round.
    `functions` are the bodies, bare, of the function values a `__call__`'s paths ended at
    (ruling R29), in path order. `of_class` are the owners every path names as the class itself
    (`Base.go(self)`): the call runs that class's method and no override of it."""

    found: tuple[Found, ...]
    depends_on: frozenset[Any] | None
    functions: tuple[str, ...] = ()
    of_class: frozenset[str] = frozenset()

    @property
    def owners(self) -> frozenset[str]:
        return frozenset(owner for _, owner, *_ in self.found if owner is not None)

    @property
    def reached(self) -> frozenset[str]:
        """What a round counts as newly bound: each owner, by whether it is the class itself,
        and each function body."""
        return (
            (self.owners - self.of_class)
            | frozenset(CLASS_MARK + owner for owner in self.of_class)
            | frozenset(FUNCTION_MARK + body for body in self.functions)
        )


# What marks a function body among a site's owners when rounds compare what they bound.
FUNCTION_MARK = "function:"
# And what marks an owner that is the class itself (`Walked.of_class`).
CLASS_MARK = "class:"


def site_rows_of(
    caller: str, ordinal: int, found: list[Found], functions: tuple[str, ...] = ()
) -> list[dict[str, object]]:
    """A site's rows, with the site's own resolution on each (D01's rule: the tier
    describes the site): `resolved` for one type on every path, `narrowed` for several, and
    `partial` where some path reached none. A path that ended at a function value has no
    row (it binds no owner) and counts as one more thing the call may run."""
    bound_tier = tier(Walked(tuple(found), None, functions))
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


def tier(walked: Walked) -> Resolution:
    """The site's tier over every path: owners and function bodies alike. A `None` under a
    test not decided is one more value the receiver may hold (ruling R18 (c))."""
    if any(end[1] is None and not _none_on_a_branch(end) for end in walked.found):
        return Resolution.PARTIAL
    if any(_none_on_a_branch(end) for end in walked.found):
        return Resolution.NARROWED
    if len(walked.owners) + len(walked.functions) > 1:
        return Resolution.NARROWED
    return Resolution.RESOLVED


def _none_on_a_branch(end: Found) -> bool:
    """Whether a path ends at a `None` read through a test not decided."""
    return end[1] is None and str(end[3] or "").endswith(NONE_ON_A_BRANCH)
