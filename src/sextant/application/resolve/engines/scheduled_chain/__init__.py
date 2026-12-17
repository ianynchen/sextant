"""`scheduled_chain` engine (D02 §2's `scheduled_chain` style; Quartz spec 2026-10-28 §3a,
§3b, §3d).

The second shape of evidence for `scheduled_work`, beside the annotation engine
(`engines/scheduled_work/engine.py`): a schedule BUILT in code rather than declared on a method. A
style is a shape of evidence, not a framework, so this engine names no framework type —
every owner, method and kind word is the catalog's.

**It is built only on machinery that already exists** (§3d, ruling 6). The trigger chain is
the chain walk every builder catalog uses (`shapes/chains.py`): the catalog's `roots`,
`steps` and `terminal`, with three capture fields this engine reads — `name` and `group`
(the trigger's key) and `schedule` (the builder handed to it). Each chain end is one entry
(ruling 3): two triggers built alike are two rows, and nothing here collapses them. The
schedule builder is a nested chain, the ARGUMENT of a step (§2b), so it is followed with
the value walk's chain reader (`values.producer_paths(..., along_receivers=True)`): every
builder call that built it, back along `receiver` links to its root, across returns, helpers
and parameters, in the path's own calling contexts. A cron handed in
as a configured field or parameter reads through the field ladder (`shapes/field_ladder.py`),
a non-cron chain is written by `shapes/chain_text.py`, and a placeholder is told by the
resolve's config model (`config.placeholder_rule`), never by a hard-coded opener.

**What a row says** (§3b):
- `trigger` — the kind, `kinds[...]` of the schedule chain's root owner, or of the first
  builder call found where no root is; where the walk reaches no builder call (a factory in
  a jar), of the type the call that produced the builder is DECLARED to return, which the
  compiler wrote; else NULL.
- `expression` — for the `literal_expression` root, its argument as the walk finds it:
  a string literal verbatim (`resolved`), or a `${…}` placeholder (`unresolved`). For any
  other root, the chain as written (ruling 4). NULL where the code does not hold it, with
  `expression_source` naming the call the walk stopped at (ruling 2): the row stays,
  `partial`, rather than being dropped. A trigger handed no schedule at all runs on the
  catalog's `default_schedule` (Quartz's `build()` uses `simpleSchedule()`), written as
  that call.
- `name` — `group.name`, where both are constants; a key written with no group is in the
  catalog's `default_group`.

- `handler` — the body Quartz runs for the trigger's job (§3c), or NULL where the job is
  not found.

**The job** is found from whatever pairs it with the trigger, as Quartz pairs them, and
every pairing is machinery that already exists:
- a pairing call (`scheduleJob(job, trigger)`) is the chain walk's execute-join: the catalog's
  `pairing` entries become a `terminal_via_argument` join on the trigger chain, so the chain
  end lists every such call the value walk traces the built trigger to (`ChainEnd
  .consumers`), across returns and parameters; the walk from that call's job argument
  reaches the `build()` of a job chain;
- `forJob(JobDetail)` is the walk from its argument, and where that argument is a `@Bean`
  method's own parameter, the bean the container injects there (`beans.injected_bean`);
- `forJob(name[, group])` and `forJob(JobKey)` name the job chain anywhere in the module
  whose key is that key, a name with no group in the default group.

A job chain is the same chain walk again, from the catalog's `job_root`, and its class is
the value walk's answer for the root's class argument — several classes on one branch
arrive `narrowed`, one answer each (ruling 7).

**The handler** is the body the JVM's dispatch rule picks for the job class's
`entry_method` (`dispatch.Dispatch.resolve`), never a walk of superclasses here. Where that
body is in a jar, the type the search left the workspace at (`Dispatch.boundary`) is looked
up in `supertype_dispatch`: a framework template the catalog says calls a subclass method
hands the handler to that method, resolved the same way; any other unread body gives none.
Several job classes reaching ONE body are one row, at the row's own resolution; several
bodies from one branch are a row each, `narrowed` (§3c).

**A row is `resolved` only from ONE binding.** The key, the literal root's argument and the
job root's class are read in one `values.resolve_positions` call, WITHIN the path the
schedule took to `withSchedule` and the path the trigger and the job took to the call that
paired them (`values.producer_paths`): each row holds the values one path gives.
`addJob(jobClass, cron)` called twice is two rows, never four, and a trigger built in a
helper and scheduled by each caller keeps each caller's cron with that caller's job. A
trigger and a job that reached the pairing call through different callers are no pairing;
a pairing no one path holds only because each passed through one helper on its own call is
read part by part, `partial`, and a part no binding ties to
the row — the name, the cron, the job's class — is kept only where every path agrees on it,
else NULL; rows equal but for their resolution are one, at the weaker word. A job named by a
key a `job_key` call builds is paired on the path to that call.

**`resolution`** (§3a): `resolved` with handler and expression both known and no
placeholder; `unresolved` where the only gap is a placeholder; `narrowed` where the only gap
is a branch; `partial` otherwise. A chain whose job and kind are both unknown says nothing
and is not derived.
"""

from sextant.application.resolve.engines.scheduled_chain.engine import ENGINE, entries, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "entries", "run"]
