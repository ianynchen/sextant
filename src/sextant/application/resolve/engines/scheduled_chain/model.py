"""Holds what the engine's other modules share: its constants, the records its steps pass on."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import BeanTable
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.call_facts import FieldFacts
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.values import CYCLE, ESCAPES, NON_ENUMERABLE, Path

KINDS = "kinds"
LITERAL_EXPRESSION = "literal_expression"
DEFAULT_GROUP = "default_group"
DEFAULT_SCHEDULE = "default_schedule"
# The capture fields this engine reads off a chain end — the catalog's steps name the
# argument each one reads (`argN`), and the chain walk folds them, last wins.
NAME = "name"
GROUP = "group"
SCHEDULE = "schedule"
# The job keys (spec §3c), each its own catalog key.
JOB_ROOT = "job_root"
JOB_IDENTITY_STEP = "job_identity_step"
FOR_JOB = "for_job"
JOB_KEY = "job_key"
PAIRING = "pairing"
ENTRY_METHOD = "entry_method"
SUPERTYPE_DISPATCH = "supertype_dispatch"
# The capture fields the `for_job` steps write on the trigger chain: the `JobDetail` handed
# over, a key's name and group, a `JobKey`.
JOB_DETAIL = "job_detail"
JOB_NAME = "job_name"
JOB_GROUP = "job_group"
JOB_KEY_FIELD = "job_key"
ARG = re.compile(r"^arg(\d+)$")
# The two positions read with the trigger's key on each path (`_on_paths`): the literal
# root's argument and the job root's class.
VALUE = "value"
CLASS = "class"

# The path that constrains nothing: a value read on it may be on any path.
ANY_PATH = Path()
# The reasons a window path ENDS with (spec 2026-11-02 rules 1-2): something the walk could not
# follow may have changed the value (`escapes`), or the walk met a call it is already reading
# (`cycle`), or the walk passed the path cap (`non_enumerable`, review 3 re-review m-A). Each
# way the part is unknown on that path, and rule 4 keeps the path's row with that part unknown —
# never drops it (review 2, M3).
UNREAD_ENDS = (ESCAPES, CYCLE, NON_ENUMERABLE)

RESOLVED = "resolved"
UNRESOLVED = "unresolved"
PARTIAL = "partial"
NARROWED = "narrowed"


@dataclass(frozen=True)
class TriggerEntry:
    """One `scheduled_work` row and the method whose `newTrigger()`-style chain it came
    from — the row carries no location of its own, and a reader asking which trigger is
    which needs one."""

    caller: str
    row: dict[str, Any]


@dataclass(frozen=True)
class Method:
    """A method a catalog names: its name and the JVM descriptor `dispatch.py` resolves."""

    name: str
    descriptor: str


@dataclass(frozen=True)
class Pairing:
    """A call that pairs a built job with a built trigger, and the argument each is."""

    owners: tuple[str, ...]
    method: str
    descriptor: str
    job: int
    trigger: int


@dataclass(frozen=True)
class KeyBuilder:
    """A call that builds a job key, and the argument each half of the key is."""

    owners: tuple[str, ...]
    method: str
    name: int
    group: int | None


@dataclass(frozen=True)
class JobRules:
    root: Mapping[str, Any]  # `{owner, method}`, as the chain walk reads a root
    class_arg: int
    identity_step: Mapping[str, Any]
    for_job: tuple[Mapping[str, Any], ...]
    key_builders: tuple[KeyBuilder, ...]
    pairing: tuple[Pairing, ...]
    entry: Method
    # The bare supertype -> the method its template calls on the subclass.
    templates: Mapping[str, Method]


@dataclass(frozen=True)
class Context:
    workspace: Workspace
    catalog: Catalog
    index: ValueIndex
    # Builder owner (the call site's own `owner` spelling) -> the kind word.
    kinds: Mapping[str, str]
    # `{owners, method, descriptor, arg}`, the owners converted.
    literal: Mapping[str, Any]
    default_group: str
    # The schedule a trigger built with no `withSchedule` runs on, as a row writes it.
    default_schedule: "Schedule"
    opener: str
    field_sources: FieldFacts | None
    every_call: frozenset[tuple[str, str]]
    builder_calls: frozenset[tuple[str, str]]
    configuring: frozenset[tuple[str, str, str]]
    rules: JobRules
    job_ends: list[ChainEnd]
    built: frozenset[tuple[str, str]]
    dispatch: Dispatch
    beans: BeanTable | None
    # `group.name` -> the job chains with that key, in walk order.
    jobs_by_key: Mapping[str, list[ChainEnd]] | None = None


@dataclass(frozen=True)
class Schedule:
    """One schedule handed to a trigger: its kind, and its expression where that is known
    whatever path reached it."""

    kind: str | None
    expression: str | None = None
    resolution: str = PARTIAL
    source: str | None = None
    # The `literal_expression` root whose argument IS the expression, read on each path
    # together with the trigger's key and the job's class (`_on_paths`); None where the
    # expression above is already the answer.
    literal: tuple[str, int] | None = None
    # The path the walk took from `withSchedule` to the builder chain: the trigger's key
    # and the literal's argument are read within it.
    path: Path = ANY_PATH
