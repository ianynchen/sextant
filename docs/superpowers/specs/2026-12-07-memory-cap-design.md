# A memory cap for `sextant module analyze`

**Status:** built 2026-12-21 (`docs/superpowers/plans/2026-12-21-memory-cap.md`; the measured numbers are in `docs/performance.md`). Approved by the user 2026-12-07 ("Approve, start after this branch"): plan now; build on its own branch from `main` after `fix/python-written-types` merges. Builds on OI-493 (`--memory-limit`, PR #106).

## Intent

The user sets one memory cap. Sextant finishes inside it on any repository, slower if it must,
never killed, with the same rows as a run with no cap.

## What the user decided (2026-12-06)

- No flag: no limit (today's behaviour, byte-identical).
- `--memory-limit` with no value: 2048 MiB.
- `--memory-limit <MiB>`: that cap; higher values allowed.
- No time constraint. Only memory.

- If a repository cannot fit even with every step built: **finish, then warn** (ruled 2026-12-07). The cap is a budget: every lever works to stay inside it; if the run still goes over, it finishes with the same rows and prints the measured peak and which part went over. Never killed, never a lost result.

## My proposals (in the approved design; the user can still correct them)

- A value below 2048 is refused with a message naming the minimum (today the flag takes 64).
- The cap covers the whole run: the Python process, DuckDB inside it, the JVM extractor child.
- Measure = macOS `peak memory footprint` (counts compressed pages; RSS moves with memory
  pressure — same code read 6.64 and 8.14 GB).
- Gate: a test runs py-home-assistant with `--memory-limit` and checks footprint <= 2 GB and rows
  equal to the uncapped run.

## Measured today (py-home-assistant, footprint 8.9 GB at the peak, in `bind_until_settled`)

| Holder | Size | Can it shrink without changing rows? |
|---|---|---|
| DuckDB query results kept as Python lists of dicts for the whole resolve (`_effective` 0.88, `value_index` 0.65, `_bound_owners` 0.64 GB, …) | 2.7 GB | yes: tuples, and read again when needed |
| DuckDB native memory (default limit 80% of host, 10 threads) | 1.1 GB | yes: its own limit + 2 threads + spill to disk |
| All facts loaded into Python (`load_facts`), kept after DuckDB has them | 0.7 GB | yes: release after the load |
| JSON decoding of fact columns | 0.46 GB | yes: decode per row, do not keep |
| Parsed ASTs (library cache, headers, scan) | 0.5 GB | partly (OI-493: sibling caches held them) |
| Walk state (`receiver_binding._paths`, the walk memo) | ~0.6 GB | NO by eviction: `WALK_BUDGET` counts computes, so dropping a memo entry changes rows. Only a smaller representation |
| Scan step alone (before resolve) | 2.56 GB RSS | Python does not give freed memory back, so this high point stays for the whole run |

Also measured: today's `--memory-limit 2048` FAILS on HA (DuckDB out of memory at 768 MiB with 10
threads, `CREATE TABLE fact_call_sites`). With 2 threads it loads in 6 s, but the process uses
~1.4 GB at that moment.

## Approaches

1. **Smaller copies + caches that obey the cap (chosen).** Always on: rows as tuples, release
   loaded facts, decode JSON per row. Under the flag: data caches (query results, ASTs) take a
   share of the cap and are read again on a miss; DuckDB gets its share, 2 threads, a temp
   directory to spill; the scan runs in a child process that exits before the resolve. Rows are the
   same; time goes up.
2. **Ask DuckDB per key.** The hardest bound, but a rewrite of the main readers, and DuckDB is slow
   at millions of single-key lookups (estimate 10x or more). Rejected: cost.
3. **An OS limit (ulimit / RLIMIT).** macOS does not enforce RSS limits, and where a limit is
   enforced the process is killed. Rejected: the user's goal is "never killed".

## The design (approach 1), in build order, each step measured on HA

1. **DuckDB under the flag:** `memory_limit` share, `threads = 2`, `temp_directory` in the
   workspace. Fixes today's failure. Measure the floor on HA.
2. **The scan in a child process.** The scan already writes its facts as JSONL files; the parent
   starts the scan as a child, waits, and reads the files. The child's 2.56 GB high point is gone
   before the resolve starts. The child gets the cap too (it is not running beside the resolve).
3. **Release what is loaded:** the Python list of facts after `load_facts`; decode JSON per row.
4. **Query results as tuples, not dicts** (`_run_named`), always on. Then, under the flag, the
   large cached reads (`_effective`, `value_index` inputs, `_bound_owners`) keep at most their share
   and read again from DuckDB on a miss. Never the walk memos.
5. **Measure.** If HA is <= 2 GB footprint: done. If not: the remainder is the walk state and the
   indexes; their compact form (interned strings, tuples, `__slots__`) is the next step, sized by
   what is left. If even that cannot reach 2 GB on HA, I report the measured floor to the user
   before going on.

## Non-goals and anti-goals

- No time limit. No change to rows under the cap (anti-goal: a cap that drops or changes a row).
- No cap on other commands than `module analyze` (render, export, query) in this work.

## Constraints

- Rows byte-identical with and without the flag (the gate checks it on HA and the pins).
- No walk memo is evicted (WALK_BUDGET counts computes).
- Per-file reuse keeps working; the child scan writes the same reuse record.
- Own branch from `main`, after `fix/python-written-types` merges (that branch changes the walk).

## Calls I made after the builder check (correct any)

- **The scan child must fit too.** Add step 2b: measure the child's footprint on HA; bound the
  library AST cache under the flag (OI-493's lever — it failed in-process because sibling caches
  kept the ASTs alive; in a child they die with it). If the child still does not fit, it is part
  of the step-5 floor report.
- **"Whole run" = the peak of the sum of the processes alive at the same time.** The JVM extractor
  keeps its `-Xmx` share (OI-493); it runs during extraction, not beside the resolve. A JVM pin is
  also run with the flag.
- **Entry points:** the CLI and `api.analyze` (which already takes `memory_limit_mb`); the child
  scan is used whenever a cap is set.
- **The gate** is a manual script / `field_check` run with the flag (HA is not in CI), not a CI
  job. The uncapped baseline is taken from `main` after `fix/python-written-types` merges.
- **Tests that pass values below 2048** move to 2048 (if the user keeps the refusal).
- **The flag always switches the capped paths on,** small repo or not (simpler, and the rows are
  the same).

## Left to the builder

- Shares of the cap between DuckDB, the caches and the walk (start from the measured sizes).
- The cache eviction order (least recently used is the default).

## Amendments of 2026-12-21 (proposed with the new plan; `main` b8893e92, after the refactoring)

The rulings do not change. The code and the numbers did:

1. **The peak is 9.1 GB, and it is in the writes after the receiver binding**, not in the binding. The scan is 1.8 GB (was 2.56).
2. **Step 1:** 768 MiB with 2 threads does not load Home Assistant any more; 1024 MiB does. DuckDB does not give memory back in the same process, not even when it is closed, so **the fact load runs in a child process too**, and the resolve opens the database with 384 MiB.
3. **Step 2b is not needed:** the scan child stays under 2 GB.
4. **Step 3 is dropped:** `load_facts` holds no Python list; it runs inside DuckDB.
5. **Step 4, the row form:** a `dict` that shares its keys, with each repeated text and each repeated decoded value kept once, in place of tuples. It is as small as a tuple row (340 against 324 bytes), reads faster, and no reader changes. The largest queries go from 2.8 GB to 1.2 GB.
6. **New, always on:** the two largest tables are written in slices (2.6 GB of the peak).
7. **"Never a lost result" covers DuckDB:** a statement that runs out of memory under the cap runs again with a larger share, in place of today's error.
8. **Only the Python scan gets a child process of its own;** the JVM extractor is one already.
9. **The expected floor on Home Assistant is near 3 GB, not 2 GB.** The run then finishes with the warning. A smaller value index is a later decision, as the design says.

## Principles check

As in the plan (`docs/superpowers/plans/2026-12-21-memory-cap.md`): the design adds no catalog word, fact, kind or truth rule, and reads no code shape. **Looked up:** `docs/value-reading-scenarios.md` "Find it by role", searched "memory", "cache", "limit": no row. What a user of the command meets is new and ruled 2026-12-07: the flag's value 2048 where none is written, its minimum, and the warning.
