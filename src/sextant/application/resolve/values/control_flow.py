"""Orders the calls of one body on every path."""

from sextant.application.resolve.base.value_index import ValueIndex
from sextant.domain.symbols import method_descriptor


def dominators(index: ValueIndex, method: str, ordinal: int) -> frozenset[int] | None:
    """Every call in `method` that ran before the call at `ordinal` on EVERY path to it —
    its `dominator` chain (spec 2026-11-02 rule 9, D00 §5) — or None where the facts do not
    compute the call's position (no `on_every_exit`): undecided, never "every path"."""
    row = index.calls.sites.get((method, ordinal))
    if row is None or row.get("on_every_exit") is None:
        return None
    chain: list[int] = []
    above = row.get("dominator")
    while above is not None:
        chain.append(int(str(above)))
        row = index.calls.sites.get((method, chain[-1]))
        above = None if row is None else row.get("dominator")
    return frozenset(chain)


def post_dominators(index: ValueIndex, method: str, ordinal: int) -> list[int] | None:
    """Every call in `method` that runs after the call at `ordinal` on EVERY path from it to
    a normal return, nearest first — its `post_dominator` chain (rule 9, ruled by the user
    2026-11-03) — or None where the facts do not compute the call's position."""
    row = index.calls.sites.get((method, ordinal))
    if row is None or row.get("on_every_exit") is None:
        return None
    chain: list[int] = []
    below = row.get("post_dominator")
    while below is not None:
        chain.append(int(str(below)))
        row = index.calls.sites.get((method, chain[-1]))
        below = None if row is None else row.get("post_dominator")
    return chain


def never_returns(index: ValueIndex, method: str, ordinal: int) -> bool:
    """Whether the call at `(method, ordinal)` names a body this workspace read that has no
    normal return (review 3, m2): its static target, as the call site spells it. A virtual
    call whose override does return is read the same way, which errs towards `partial`."""
    row = index.calls.sites.get((method, ordinal))
    if row is None or not row.get("name") or not row.get("descriptor") or row["owner"] is None:
        return False
    target = method_descriptor(str(row["owner"]), str(row["name"]), str(row["descriptor"]))
    return target in index.never_return


def reaches_return(index: ValueIndex, method: str, ordinal: int) -> bool:
    """Whether every path from the call at `(method, ordinal)` ends at a normal return (rule 9,
    ruled by the user 2026-11-03, option A); False where the facts do not say."""
    row = index.calls.sites.get((method, ordinal))
    return row is not None and row.get("reaches_return") is True


def on_every_exit(index: ValueIndex, method: str, ordinal: int) -> bool:
    """Whether the call at `(method, ordinal)` runs on every path to a normal return (rule 9);
    False where the facts do not say."""
    row = index.calls.sites.get((method, ordinal))
    return row is not None and row.get("on_every_exit") is True
