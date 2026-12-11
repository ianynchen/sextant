"""Holds the run context and the catalog's typed rules."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.beans import BeanTable
from sextant.application.resolve.dispatch import Dispatch
from sextant.application.resolve.shapes.arguments import FieldFacts
from sextant.application.resolve.shapes.chains import ChainEnd
from sextant.application.resolve.value_index import ValueIndex
from sextant.application.resolve.values import CYCLE, ESCAPES, NON_ENUMERABLE, Path

_KINDS = "kinds"
_LITERAL_EXPRESSION = "literal_expression"
_DEFAULT_GROUP = "default_group"
_DEFAULT_SCHEDULE = "default_schedule"
# The capture fields this engine reads off a chain end — the catalog's steps name the
# argument each one reads (`argN`), and the chain walk folds them, last wins.
_NAME = "name"
_GROUP = "group"
_SCHEDULE = "schedule"
# The job keys (spec §3c), each its own catalog key.
_JOB_ROOT = "job_root"
_JOB_IDENTITY_STEP = "job_identity_step"
_FOR_JOB = "for_job"
_JOB_KEY = "job_key"
_PAIRING = "pairing"
_ENTRY_METHOD = "entry_method"
_SUPERTYPE_DISPATCH = "supertype_dispatch"
# The capture fields the `for_job` steps write on the trigger chain: the `JobDetail` handed
# over, a key's name and group, a `JobKey`.
_JOB_DETAIL = "job_detail"
_JOB_NAME = "job_name"
_JOB_GROUP = "job_group"
_JOB_KEY_FIELD = "job_key"
_ARG = re.compile(r"^arg(\d+)$")
# The two positions read with the trigger's key on each path (`_on_paths`): the literal
# root's argument and the job root's class.
_VALUE = "value"
_CLASS = "class"

# The path that constrains nothing: a value read on it may be on any path.
_ANY_PATH = Path()
# The reasons a window path ENDS with (spec 2026-11-02 rules 1-2): something the walk could not
# follow may have changed the value (`escapes`), or the walk met a call it is already reading
# (`cycle`), or the walk passed the path cap (`non_enumerable`, review 3 re-review m-A). Each
# way the part is unknown on that path, and rule 4 keeps the path's row with that part unknown —
# never drops it (review 2, M3).
_UNREAD_ENDS = (ESCAPES, CYCLE, NON_ENUMERABLE)

_RESOLVED = "resolved"
_UNRESOLVED = "unresolved"
_PARTIAL = "partial"
_NARROWED = "narrowed"


@dataclass(frozen=True)
class TriggerEntry:
    """One `scheduled_work` row and the method whose `newTrigger()`-style chain it came
    from — the row carries no location of its own, and a reader asking which trigger is
    which needs one."""

    caller: str
    row: dict[str, Any]


@dataclass(frozen=True)
class _Method:
    """A method a catalog names: its name and the JVM descriptor `dispatch.py` resolves."""

    name: str
    descriptor: str


@dataclass(frozen=True)
class _Pairing:
    """A call that pairs a built job with a built trigger, and the argument each is."""

    owners: tuple[str, ...]
    method: str
    descriptor: str
    job: int
    trigger: int


@dataclass(frozen=True)
class _KeyBuilder:
    """A call that builds a job key, and the argument each half of the key is."""

    owners: tuple[str, ...]
    method: str
    name: int
    group: int | None


@dataclass(frozen=True)
class _JobRules:
    root: Mapping[str, Any]  # `{owner, method}`, as the chain walk reads a root
    class_arg: int
    identity_step: Mapping[str, Any]
    for_job: tuple[Mapping[str, Any], ...]
    key_builders: tuple[_KeyBuilder, ...]
    pairing: tuple[_Pairing, ...]
    entry: _Method
    # The bare supertype -> the method its template calls on the subclass.
    templates: Mapping[str, _Method]


@dataclass(frozen=True)
class _Context:
    workspace: Workspace
    catalog: Catalog
    index: ValueIndex
    # Builder owner (the call site's own `owner` spelling) -> the kind word.
    kinds: Mapping[str, str]
    # `{owners, method, descriptor, arg}`, the owners converted.
    literal: Mapping[str, Any]
    default_group: str
    # The schedule a trigger built with no `withSchedule` runs on, as a row writes it.
    default_schedule: "_Schedule"
    opener: str
    field_sources: FieldFacts | None
    every_call: frozenset[tuple[str, str]]
    builder_calls: frozenset[tuple[str, str]]
    configuring: frozenset[tuple[str, str, str]]
    rules: _JobRules
    job_ends: list[ChainEnd]
    built: frozenset[tuple[str, str]]
    dispatch: Dispatch
    beans: BeanTable | None
    # `group.name` -> the job chains with that key, in walk order.
    jobs_by_key: Mapping[str, list[ChainEnd]] | None = None


@dataclass(frozen=True)
class _Schedule:
    """One schedule handed to a trigger: its kind, and its expression where that is known
    whatever path reached it."""

    kind: str | None
    expression: str | None = None
    resolution: str = _PARTIAL
    source: str | None = None
    # The `literal_expression` root whose argument IS the expression, read on each path
    # together with the trigger's key and the job's class (`_on_paths`); None where the
    # expression above is already the answer.
    literal: tuple[str, int] | None = None
    # The path the walk took from `withSchedule` to the builder chain: the trigger's key
    # and the literal's argument are read within it.
    path: Path = _ANY_PATH
