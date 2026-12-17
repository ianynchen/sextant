"""The records the value index holds (`value_index.Code`, `value_index.ValueIndex`): what was
read of a module's calls, value edges, declarations, field writes and returns, and the call
edges a binding round changes. Each value is final, a tuple, a frozenset or a mapping of such:
the readers (`values/index_reads.py`) convert, and nothing writes to a record once it is made."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CallSites:
    """The projected call sites (`effective_call_sites`), keyed by `(method, ordinal)`."""

    # Every call site AS THE ENGINES SEE IT, by (method, ordinal) — the site's identity
    # everywhere in D01, and `effective_call_sites` keeps both columns.
    sites: Mapping[tuple[str, int], Mapping[str, Any]]
    # (method, value id) -> the ordinals of calls made ON that value, for `escapes`.
    receivers: Mapping[tuple[str, int], tuple[int, ...]]
    # (method, parameter index) -> the ordinals of calls made ON that parameter
    # (`receiver_parameter`): the calls a body the value was handed to makes on it.
    parameter_receivers: Mapping[tuple[str, int], tuple[int, ...]]
    # The projected rows themselves, in the query's order: the order `sites` was filled in.
    rows: tuple[Mapping[str, Any], ...]
    # The calls made through a class rather than an instance (`class_receivers_of`): such a
    # call to one of `Declarations.instance_methods` hands `self` as its first argument
    # (`call_slots`).
    class_receivers: frozenset[tuple[str, int]]
    # The call match's rule for "this call is that method" (spec 2026-12-02 §4a), read by
    # `CallIdentity._identity_matches`: the owner the receiver binding gives each call whose
    # facts name none (`settled_owners`), by `(caller, ordinal)`; beside it `ValueIndex.heirs`,
    # the types a call through which runs an owner's method. Read when the index is built and
    # never later: the binding a later read sees can be another than the one the index holds.
    bound_owners: Mapping[tuple[str, int], str]
