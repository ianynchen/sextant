"""Receiver binding (spec 2026-11-06 §3b): the owner of a call one file cannot know.

A Python call on a value names its receiver's value id and the method name, and leaves the
owner out (D00 §5): the type of the value is decided in another file, by what produced it.
This pass follows the receiver back on the EXISTING value walk (`resolve/values/`,
`producer_paths`) — a construction to its class, a call to its callee's returns
(`return_flows`, and `Returns.bound_returns` for a callee bound here), a parameter to the
arguments at its callers, a field to its `field_write`s — and writes the type it reaches on
each path into `bound_receivers`. It never writes a fact: `call_edges` reads a site's owner
as the fact's where it names one and as these rows' where it does not, one edge per owner.
One site's walk is `receiver_paths.py`, the grading of its ends into rows `receiver_ends.py`,
and the functions the module hands on as values `handed_on_values.py`; this file runs the
rounds.

**Per path, never combined (ruling M-1).** A parameter whose callers pass a `Session` on one
path and a `Client` on another is two rows, each on its own path. Several types from a closed
set are `narrowed`; a path the walk ends without a type is a row of its own, with one reason
of the general list and a detail for a person, and the site's bound rows are then `partial`.
A receiver that is a parameter whose written type is a union is each member of the union, one
row each, `narrowed` (carried item (c)): the written type is the closed list.

**A `__call__` on a function value runs that function** (ruling R29): the walk asks what a
call of the value runs (`producer_paths(..., functions=True)`), and a path that ends at a
function value (`lambda`) names its body, as a JVM functional interface's method on a lambda
reaches the lambda's body. No owner is written for it: the path is an edge to that body
(`call_edges`), per path, beside the owners other paths bound, and it counts toward the
site's tier as one more thing the call may run.

**Which callers count** is the walk's rule: a call in the scanned code whose edge `call_edges`
holds. No caller is `external`. A function the module hands on as a value (a `lambda`
argument, or a name of it read as a module field) is called by whoever received it, so a
receiver that is its parameter is `escapes`, and so is one more path of a receiver whose path
crossed out of such a function: its other callers are not in the module.

**Rounds.** A call bound here becomes an edge, and an edge is a caller: `r.run(s)` is an edge
only once `r` is bound, and `Runner.run`'s parameter has a caller only then. So binding runs
in rounds until one binds no new owner (`bind_until_settled`), at most `ROUNDS`. After the
first round only a site whose walk read something a new edge changes is walked again (R25):
the callers of a method a newly bound call reaches, or the callees of a newly bound call, as
the walk records reading them, its nested walks' reads included (`value_index.Kept`). The new
callers are added to the walk's index directly, from the same dispatch answer `call_edges`
draws, so the edges are drawn once, after the last round. Where the last round still bound
something, every receiver it left unbound says so: it may be bound by a round not run.
"""

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.dispatch import VIRTUAL
from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.base.value_index import Kept, ValueIndex, suffixes_kept
from sextant.application.resolve.passes.call_edges import FunctionCalls, record_call_edges
from sextant.application.resolve.passes.handed_on_values import (
    handed_on_as_values,
    stated_calls_of,
    unread_sites,
)
from sextant.application.resolve.passes.receiver_ends import (
    FUNCTION_MARK,
    Walked,
    site_rows_of,
    tier,
)
from sextant.application.resolve.passes.receiver_paths import (
    Context,
    calls_a_library_wrapper,
    declared_unions,
    paths,
    wrapped,
)
from sextant.application.resolve.values import (
    BINDING_LEAVES_OUT,
    NOT_READABLE,
    READ_CALLED_AT,
    READ_CALLEES,
    READ_CALLERS,
    READ_REACHED,
    bind_by_name,
    value_index,
)
from sextant.domain.symbols import ANY_TYPE, method_descriptor

_log = logging.getLogger(__name__)

# The spec's bound on rounds (§5: "its pass count is bounded by the depth of producer
# chains"); the brief's eight.
ROUNDS = 8


def bind_until_settled(resolve: Resolve, *, incremental: bool = True) -> tuple[int, ...]:
    """The rounds (the module docstring), at most `ROUNDS`. `call_edges` must already hold
    the edges of every call the facts give an owner. Returns each round's count of sites
    that gained an owner; each round's count and time are logged at INFO, as a pipeline pass
    is (`pipeline._timed`). `incremental` False walks every site each round over an index
    rebuilt from `call_edges` redrawn after every round — the reference the R25 rule is
    proved against; the table it leaves is the same."""
    if not incremental:
        return _every_round_whole(resolve)
    started = time.perf_counter()
    index = value_index(resolve, BINDING_LEAVES_OUT)
    context = _context(resolve, index)
    walked: dict[tuple[str, int], Walked] = {}
    changed: frozenset[Any] | None = None
    counts: list[int] = []
    capped = False
    for round_number in range(1, ROUNDS + 1):
        before = {key: one.reached for key, one in walked.items()}
        walked.update(_walk(index, context, changed, walked))
        newly = [key for key, one in walked.items() if one.reached - before.get(key, frozenset())]
        counts.append(len(newly))
        _log.info(
            "bind_receivers round %d  %d newly bound  %.2fs",
            round_number,
            len(newly),
            time.perf_counter() - started,
        )
        started = time.perf_counter()
        if not newly:
            break
        if round_number == ROUNDS:
            capped = True
            break
        index, changed = _with_new_callers(index, newly, before, walked)
    _write(resolve, index, walked, capped)
    if any(counts):
        started = time.perf_counter()
        record_call_edges(resolve.workspace, resolve.catalogs, _functions(walked))
        _log.info("record_call_edges after binding  %.1fs", time.perf_counter() - started)
    # Every index a later pass asks for is built from the edges as they now stand.
    resolve.bindings_changed()
    return tuple(counts)


def _every_round_whole(resolve: Resolve) -> tuple[int, ...]:
    counts: list[int] = []
    walked: dict[tuple[str, int], Walked] = {}
    for round_number in range(1, ROUNDS + 1):
        started = time.perf_counter()
        before = {key: one.reached for key, one in walked.items()}
        index = value_index(resolve, BINDING_LEAVES_OUT)
        walked = _walk(index, _context(resolve, index), None, {})
        newly = sum(1 for key, one in walked.items() if one.reached - before.get(key, frozenset()))
        counts.append(newly)
        _write(resolve, index, walked, capped=round_number == ROUNDS and newly > 0)
        _log.info(
            "bind_receivers round %d  %d newly bound  %.1fs (whole)",
            round_number,
            newly,
            time.perf_counter() - started,
        )
        if newly == 0:
            break
        record_call_edges(resolve.workspace, resolve.catalogs, _functions(walked))
    resolve.bindings_changed()
    return tuple(counts)


def _functions(walked: Mapping[tuple[str, int], Walked]) -> dict[tuple[str, int], FunctionCalls]:
    """Each site a path of which ended at a function value: its bodies, and its tier."""
    return {
        key: FunctionCalls(one.functions, tier(one)) for key, one in walked.items() if one.functions
    }


def _context(resolve: Resolve, index: ValueIndex) -> Context:
    workspace = resolve.workspace
    open_types = {ANY_TYPE} | ({index.dispatch.root} if index.dispatch is not None else set())
    return Context(
        frozenset(
            handed_on_as_values(index, unread_sites(workspace), stated_calls_of(resolve.catalogs))
        ),
        declared_unions(workspace, frozenset(open_types)),
        frozenset(
            method_descriptor(str(site["owner"]), str(site["name"]), str(site["descriptor"]))
            for site in index.calls.sites.values()
            if site.get("owner") is not None and site.get("name") is not None
        ),
        index.never_return,
    )


def _walk(
    index: ValueIndex,
    context: Context,
    changed: frozenset[Any] | None,
    previous: Mapping[tuple[str, int], Walked],
) -> dict[tuple[str, int], Walked]:
    """Every call the facts leave without an owner, walked — or, with `changed` set (the last
    round's new edges, as reads), only those whose previous walk read one of them, or is not
    known not to."""
    walked: dict[tuple[str, int], Walked] = {}
    for key, site in index.calls.sites.items():
        wrapper = calls_a_library_wrapper(index, key, site)
        if not wrapper and (site.get("owner") is not None or site.get("invoke_kind") != VIRTUAL):
            continue
        if changed is not None:
            depends_on = previous[key].depends_on
            if depends_on is not None and depends_on.isdisjoint(changed):
                continue
        walked[key] = wrapped(index, site) if wrapper else paths(index, site, context)
    return walked


def _with_new_callers(
    index: ValueIndex,
    newly: Sequence[tuple[str, int]],
    before: Mapping[tuple[str, int], frozenset[str]],
    walked: Mapping[tuple[str, int], Walked],
) -> tuple[ValueIndex, frozenset[Any]]:
    """`index` as `value_index` would build it once `call_edges` held the edges of every
    owner `newly` gained, and the methods those edges reach: each new owner's bodies, by the
    dispatch answer `call_edges` draws them with, as callers of their parameters and as the
    bodies the site reaches. With it, what the round changed, as a walk records reading it."""
    dispatch = index.dispatch
    assert dispatch is not None
    edges: list[dict[str, object]] = []
    callees = {key: list(value) for key, value in index.callees.items()}
    for key in newly:
        site = index.calls.sites[key]
        gained_here = walked[key].reached - before.get(key, frozenset())
        bodies = [
            callee
            for mark in sorted(gained_here)
            if mark.startswith(FUNCTION_MARK)
            for callee in dispatch.bodies.get(mark[len(FUNCTION_MARK) :], ())
        ]
        for callee in bodies:
            if callee not in callees.get(key, ()):
                callees.setdefault(key, []).append(callee)
                edges.append(
                    {
                        "caller": key[0],
                        "ordinal": key[1],
                        "callee": callee,
                        "invoke_kind": site["invoke_kind"],
                    }
                )
        for owner in sorted(walked[key].owners - before.get(key, frozenset())):
            for callee in dispatch.candidates({**site, "owner": owner}):
                if callee in callees.get(key, ()):
                    continue
                callees.setdefault(key, []).append(callee)
                edges.append(
                    {
                        "caller": key[0],
                        "ordinal": key[1],
                        "callee": callee,
                        "invoke_kind": site["invoke_kind"],
                    }
                )
    callers = {key: list(value) for key, value in index.callers.items()}
    if index.rules.arguments_by_name:
        bind_by_name(
            callers,
            edges,
            index.calls.sites,
            index.declared.call_parameters,
            index.declared.instance_methods,
            index.calls.class_receivers,
        )
    else:
        for edge in edges:
            site = index.calls.sites[(str(edge["caller"]), int(str(edge["ordinal"])))]
            for slot in range(len(site["arguments"] or [])):
                callers.setdefault((str(edge["callee"]), slot), []).append(
                    (str(edge["caller"]), int(str(edge["ordinal"])), slot)
                )
    writing = (
        {method for entries in index.edges.writers.values() for method, _ in entries}
        | {str(writer) for entries in index.constants.values() for writer, _ in entries if writer}
        | {writer for entries in index.produced.values() for writer, _ in entries}
    )
    called_at = {key: list(value) for key, value in index.called_at.items()}
    for edge in edges:
        if edge["callee"] in writing:
            called_at.setdefault(str(edge["callee"]), []).append(
                (str(edge["caller"]), int(str(edge["ordinal"])))
            )
    new_callers = {key: tuple(value) for key, value in callers.items()}
    new_callees = {key: tuple(value) for key, value in callees.items()}
    new_called_at = {key: tuple(value) for key, value in called_at.items()}
    reached = index.reached | {(str(e["caller"]), int(str(e["ordinal"]))) for e in edges}
    # What the round changed, as a walk records reading it (`value_index.suffixes_kept`): an upward
    # path that read none of it is what it was, and is kept rather than walked again.
    changed = frozenset(
        {
            (READ_CALLERS, key[0])
            for key, value in new_callers.items()
            if index.callers.get(key) != value
        }
        | {
            (READ_CALLEES, key)
            for key, value in new_callees.items()
            if index.callees.get(key) != value
        }
        | {
            (READ_CALLED_AT, writer)
            for writer, value in new_called_at.items()
            if index.called_at.get(writer) != value
        }
        | {(READ_REACHED, site) for site in reached - index.reached}
    )
    patched = replace(
        index,
        callers=new_callers,
        callees=new_callees,
        called_at=new_called_at,
        reached=reached,
        objects=Kept(),
        suffixes=suffixes_kept(index, changed),
        markers=[],
        markers_kept=Kept(),
        recipes_read=Kept(),
    )
    return patched, changed


def _write(
    resolve: Resolve,
    index: ValueIndex,
    walked: Mapping[tuple[str, int], Walked],
    capped: bool,
) -> None:
    """`bound_receivers`, whole. `capped`: the last round still bound something, so a round
    not run might bind what it left, and no reason the walk gave a path is known to hold."""
    rows: list[dict[str, object]] = []
    for (caller, ordinal), one in sorted(walked.items()):
        found = list(one.found)
        if capped:
            name = str(index.calls.sites[(caller, ordinal)]["name"])
            found = [
                end
                if end[1] is not None
                else (
                    end[0],
                    None,
                    NOT_READABLE,
                    f"receiver of {name} not followed after {ROUNDS} rounds",
                )
                for end in found
            ]
        rows.extend(site_rows_of(caller, ordinal, list(dict.fromkeys(found)), one.functions))
    resolve.workspace.derive("bound_receivers_reset")
    if rows:
        resolve.workspace.derive("bound_receivers_insert", rows=rows)
    resolve.bindings_changed()


def _bind(resolve: Resolve) -> None:
    bind_until_settled(resolve)


PASS = Pass(
    "bind_receivers",
    _bind,
    after=(
        After(
            "record_call_edges",
            "a receiver is read through its callers, and an owner bound here can be the caller "
            "another receiver needs: the edges are drawn first, and again after the binding",
        ),
    ),
)
