# Memory Cap Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `sextant module analyze --memory-limit [MiB]` runs the whole analysis inside a memory budget (2048 MiB when the flag has no value), slower if it must, with the same rows as an uncapped run, and warns when it cannot stay inside. Every run, with or without the flag, needs less memory than today.

**Architecture:** Two changes are always on, because they change no row and cost no time: query rows that share their keys and their texts, and large tables written in slices. The rest is on under the flag: DuckDB gets a share, 2 threads and a spill folder; the Python scan and the fact load each run in a child process, whose memory is gone when it ends; cached query results are bounded and read again on a miss. The composition root (`api/`) splits the cap and starts the child processes. No walk memo is dropped (`WALK_BUDGET` counts computes).

**Tech Stack:** Python 3.12+, DuckDB 1.5+, click, `subprocess`, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-07-memory-cap-design.md`, with its amendments of 2026-12-21.

## Global Constraints

- No flag: rows, files, documents and bundles byte-identical to `main` b8893e92.
- `--memory-limit` with no value is 2048 MiB. A value below 2048 is refused, naming 2048. A higher value is allowed.
- With the flag: rows byte-identical to the uncapped run.
- No time limit. A run over the cap finishes, exits 0 and prints a warning with the measured peak and the step that went over. It is never stopped by the cap.
- No walk memo is dropped: `Kept`, `Walk`'s memos, the folds of `Code` and `ValueIndex`.
- Memory is measured as macOS `peak memory footprint` (`/usr/bin/time -l`), on a machine with nothing else running.
- GUIDELINES §8: at most 800 lines per file, 100 per function, 8 parameters; no module state; no import circle. Import contracts kept.
- Every changed file passes `ruff check --no-cache`.
- A new catalog word, fact or rule: none in this plan (searched `docs/value-reading-scenarios.md`: no row; nothing here reads a code shape).

## Principles check

- **Instance of:** GUIDELINES §8.7, "compute once, read many" and "performance is a design input": the memory a run needs is decided here, not repaired afterwards.
- **Existing mechanisms reused:** `_fact_reads` (the one cache of query rows), `Rows(chunked=True)` and `_CHUNK_ROWS` (the one writer in slices), the `Scanner` and `Progress` ports, the JVM extractor's child process with `-Xmx` as the model of the two new child processes, and the shares `api/analysis.py` already splits a limit into.
- **Removing the cause beats detecting it:** rows no longer repeat their keys and texts, and tables are no longer one list. The warning is for what is left.
- **Looked up:** nothing here reads a code shape → `docs/value-reading-scenarios.md` "Find it by role": searched "memory", "cache", "limit": no row.
- **New concepts (GUIDELINES §8.9):** no catalog word, fact, kind or truth rule. For the user of the command: the flag's default value 2048, its minimum, and the warning, all three ruled 2026-12-07.
- **Measured first:** the two tables below.

## Measured 2026-12-21 on Home Assistant (`main` b8893e92)

| When | Footprint | What holds it |
|---|---|---|
| Scan | 1.8 GB at most | Python; about 0.4 GB of it stays for the rest of the run |
| Fact load | 2.3 GB | DuckDB; it does not give the memory back, not even when it is closed |
| End of the receiver binding | 6.8 GB | query rows 2.0, DuckDB 1.6, value index 1.2, walk results 0.5, other indexes 0.2, the rest is free space inside the process |
| The writes after the binding | **9.1 to 9.5 GB** | the same, and 1.1 GB for `bound_receivers` (521,410 rows) and 1.5 GB for `call_edges` (595,429 rows) |

Trials, each in a script outside the repository:

| Trial | Result |
|---|---|
| The eleven largest queries, rows as today | 2.8 GB footprint |
| The same, with shared keys and shared texts | 1.2 GB, not slower to read |
| One row of 25 columns: `dict` today / a row class / a `dict` with shared keys | 863 / 324 / 340 bytes; one read 0.019 / 0.033 / 0.017 µs |
| DuckDB load, 2 threads, 768 MiB | fails (the design said it completes; the facts grew since then) |
| DuckDB load, 2 threads, 1024 MiB | completes in 7 s, 1.7 GB at most |
| All fact queries after that load, 384 MiB | all complete |
| `--memory-limit 2048` today | fails after 131 s |

**Expected, not measured:** the uncapped peak goes from 9.1 GB to 5.5 GB or less. With the flag, Home Assistant ends near 3 GB, not at 2 GB: the value index, the walk results and the call sites need about 2.3 GB and cannot be dropped. Such a run finishes with a warning, as ruled. Task 8 measures the real number and stops there.

## Review Focus

1. A query whose rows a caller changes: today each result has its own nested objects; with shared texts, two rows share one decoded object. A caller that writes into it would change another row. Task 1: `test_no_reader_writes_into_a_shared_value`.
2. A second run into the same workspace under the cap: unchanged files are kept, and the load does not leave old rows. Task 5: `test_a_second_capped_run_keeps_unchanged_files`.
3. A child process that is killed or cannot start: the module fails with a message, never a hang or a half-loaded workspace. Task 5: `test_a_child_that_dies_is_an_error`.
4. `api.analyze` called from a script with no `if __name__ == "__main__"`: the child must not run the script again. Task 5: `test_a_caller_with_no_main_guard_runs_once`.
5. A repository with several modules: one warning, naming the module and the step. Task 7: `test_a_reactor_names_the_module_that_went_over`.

---

### Task 1: Query rows share their keys and their texts (always on)

**Files:**
- Modify: `src/sextant/storage/duckdb/named_sql.py` (`run_named`)
- Modify: `src/sextant/storage/duckdb/workspace.py` (`_read`, `load_facts`)
- Test: `tests/storage/test_named_sql.py` (create)

**Interfaces:**
- Produces: `run_named(connection, name, params, queries=NAMED_QUERIES, texts: dict[str, str] | None = None) -> list[dict[str, object]]`. Rows are real `dict`s in column order. Equal texts of one result are one `str`; with `texts`, across results. Equal texts of a decoded column (`_DECODED_COLUMNS`) are one decoded object. Rows are fetched in slices of 10,000 (`fetchmany`).
- `DuckDbWorkspace` passes one `texts` for its fact reads and clears it in `load_facts`. A read of a derived table passes none, so that its texts are free when its rows are.

- [ ] **Step 1: Failing tests**
  - `test_rows_of_one_query_share_their_keys`: `sys.getsizeof(row) < sys.getsizeof(dict(row)) / 2` for a 25-column query; `type(row) is dict`; `list(row)` equals the query's column order.
  - `test_equal_texts_are_one_object`: two rows with an equal text: `a["caller"] is b["caller"]`; across two fact queries of one workspace also.
  - `test_equal_decoded_columns_are_one_object`: two `call_sites` rows with equal `arguments` text share the decoded list.
  - `test_the_rows_are_what_they_were`: for every query in `NAMED_QUERIES` with no parameter, on the `orders-service` workspace, `run_named` equals `[dict(zip(columns, row))…]` with the old decoding.
  - `test_no_reader_writes_into_a_shared_value`: analyse `orders-service` and `orders-fastapi` with a workspace whose `query` keeps a deep copy of each result; at the end each result equals its copy.
- [ ] **Step 2:** Run them. Expected: the first three fail, the last two pass.
- [ ] **Step 3:** Implement. The key-sharing row is the `__dict__` of an instance of a class made for the one query; a comment gives the reason and the three measured sizes above.
- [ ] **Step 4:** `pytest tests/storage tests/application tests/egress tests/api` pass, on 3.14 and on 3.12.
- [ ] **Step 5:** `scripts/facts_diff.py --bundles` main against branch: 48 fixtures, py-weblate, `mall/mall-admin`: no difference except OI-633. Home Assistant footprint recorded. Commit `perf(storage): query rows share their keys and their texts`.

### Task 2: Large tables are written in slices (always on)

**Files:**
- Modify: `src/sextant/application/ports/workspace.py` (`derive`'s contract), `src/sextant/storage/duckdb/workspace.py` (`derive`)
- Modify: `src/sextant/application/resolve/passes/call_edges.py`, `passes/receiver_binding.py`
- Test: `tests/storage/test_workspace.py`, `tests/application/test_receiver_binding.py`

**Interfaces:**
- Produces: `derive(name, rows=...)` takes any iterable for a derivation declared `Rows(chunked=True)`; it holds one slice of `_CHUNK_ROWS` at a time, in one transaction. An empty iterable writes nothing.
- `record_call_edges` and `_write` hand over generators. `_record_resolution` takes an iterable of sites.
- `bind_until_settled` keeps only `_functions(walked)` after `_write`: the index and the walk results are free before the call edges are written again.
- The per-value retry (`_derive_once`) needs the rows a second time. A slice that raises `ConversionException` is retried by itself, per value, after the transaction starts again from the slices already written. No production builder takes this route (`test_pipeline.py` asserts it).

- [ ] **Step 1: Failing tests**
  - `test_a_chunked_derivation_reads_an_iterable_one_slice_at_a_time`: a generator of 25,000 rows that records how many it gave before each execute: 10,000, 20,000, 25,000; the table holds 25,000.
  - `test_a_failed_slice_leaves_the_table_as_it_was`: a generator that raises in its third slice; the table is as before.
  - `test_the_index_is_free_before_the_edges_are_written_again`: a `weakref` to the index is dead when `record_call_edges` runs.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** `pytest tests/storage tests/application` pass; the guards that edit these files are caught (`scripts/guard_check.py <ids>`).
- [ ] **Step 5:** `facts_diff.py --bundles` as Task 1. Home Assistant: footprint and instructions recorded; instructions at most +5% of 25.14 T. Commit `perf(resolve): the call edges and the bindings are written in slices`.

### Task 3: The flag

**Files:**
- Create: `src/sextant/api/memory.py`; Modify: `src/sextant/api/analysis.py`, `src/sextant/api/results.py` (doc), `src/sextant/cli/app.py`
- Test: `tests/api/test_memory.py` (create), `tests/cli/test_app.py`, `tests/api/test_composition.py`

**Interfaces:**
- Produces, in `api/memory.py`: `LEAST_MB = 2048`; `@dataclass(frozen=True) class Shares: extractor_heap_mb, load_mb, resolve_mb, cached_rows: int`; `shares_of(limit_mb: int) -> Shares`. For 2048: `Shares(1024, 1024, 384, 512_000)`. The heap and the load are `limit // 2`; `resolve_mb` is `max(384, limit // 8)`; `cached_rows` is `limit * 250`. Replaces `_memory_shares`; the unused AST-cache share goes.
- `api.analyze` and `analyze_with_progress` raise `ConfigurationError` naming 2048 for a smaller value.

- [ ] **Step 1: Failing tests**
  - `test_the_flag_with_no_value_is_2048` (`… analyze PATH --memory-limit`): `-Xmx1024m` on the extractor.
  - `test_a_memory_limit_below_the_floor_is_refused_at_the_flag`: `64`, `1024`, `2047`, `-5`, `abc`: exit 2, `2048` in the output, no workspace written.
  - `test_the_api_refuses_a_smaller_cap`: `AnalyzeOptions(memory_limit_mb=1024)`: `ConfigurationError`, `2048`.
  - `test_the_shares_of_a_cap`: 2048 as above; 8192: `Shares(4096, 4096, 1024, 2_048_000)`.
  - The existing tests that pass 64, 1024 or 768 take values from 2048.
- [ ] **Step 2:** Fail. **Step 3:** click `is_flag=False, flag_value=2048, type=click.IntRange(min=2048)`. The help says what the number covers, that a run over it finishes and warns, and that a flag with no value stands after PATH. **Step 4:** `tests/cli tests/api` pass.
- [ ] **Step 5:** Commit `feat(cli): --memory-limit alone is 2048 MiB, and less is refused`.

### Task 4: DuckDB under the cap

**Files:**
- Modify: `src/sextant/storage/duckdb/workspace.py`, `src/sextant/api/analysis.py`
- Test: `tests/storage/test_workspace.py`

**Interfaces:**
- `DuckDbWorkspace(path, memory_limit_mb=None, …)` keeps its form. With a limit: `threads = 2`, `temp_directory = <path>.spill`, removed by `close`. `preserve_insertion_order` stays on.
- Every statement goes through one method. With a limit, `OutOfMemoryException` doubles the limit and runs the statement again, up to DuckDB's own default; past that the error goes up as today. A chunked derivation starts its transaction again. So a share that is too small makes a run larger and never ends it ("finish, then warn").

- [ ] **Step 1: Failing tests**
  - `test_a_memory_limit_sets_two_threads_and_a_spill_folder`; `test_the_spill_folder_is_gone_after_close`; `test_no_memory_limit_leaves_the_duckdb_default` also asserts the threads.
  - `test_a_statement_that_runs_out_of_memory_runs_again_with_more`: limit 16 MiB, a sort of 500,000 wide rows: the right rows, and `current_setting('memory_limit')` above 16 MiB.
  - `test_a_slice_that_runs_out_of_memory_writes_each_row_once`.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** `tests/storage tests/api` pass.
- [ ] **Step 5:** Commit `feat(storage): DuckDB under the memory cap spills to disk, and takes more before it fails`.

### Task 5: The Python scan and the fact load in child processes

**Files:**
- Create: `src/sextant/api/child_process.py`; Modify: `src/sextant/api/analysis.py`, `src/sextant/storage/duckdb/workspace.py`, `docs/ARCHITECTURE.md`
- Test: `tests/api/test_child_process.py` (create), `tests/storage/test_workspace.py`

**Interfaces:**
- `in_child(function, *arguments) -> result`: runs `sys.executable -m sextant.api.child_process`, the call pickled on stdin, the result or the exception pickled in a temporary file; the child gets this process's `sys.path`. `function` is module-level. An exception of the child is raised here with its type and message; a child that dies raises `SextantError` with its exit code. (`multiprocessing` runs the caller's script again where it has no `__main__` guard; this does not.)
- `ScannedInChild(inner: Scanner)`, a `Scanner`: `scan` runs `inner.scan` through `in_child`, the rest is `inner`'s. Used under a cap for `PythonScanner` alone: the JVM extractor is a child process already.
- `load_into(path: Path, fact_root: Path, memory_limit_mb: int) -> int` in `storage/duckdb/workspace.py`: opens, loads, closes.
- `DuckDbWorkspace(…, load: Callable[[Path, Path], int] | None = None)`: with `load`, `load_facts` closes the connection, calls `load(path, fact_root)`, and opens it again with the resolve's share. `api/analysis.py` gives `load_into` through `in_child` with the load's share.

- [ ] **Step 1: Failing tests**
  - `test_the_work_runs_in_another_process`: `in_child(os.getpid) != os.getpid()`.
  - `test_an_error_of_the_child_is_raised_here`: a `ScanError("x")` arrives as `ScanError` with `x`.
  - `test_a_child_that_dies_is_an_error`: `in_child(os._exit, 3)`: `SextantError`, `3`.
  - `test_a_caller_with_no_main_guard_runs_once`: a script file with no guard that calls `api.analyze(…, memory_limit_mb=2048)` and prints one line: the line is printed once, exit 0.
  - `test_a_scan_in_a_child_is_the_same_scan`: `orders-fastapi`: equal `ScanReport`, byte-equal fact files.
  - `test_a_second_capped_run_keeps_unchanged_files`: the second scan reports every document reused, and the resolve is kept ("nothing changed").
  - `test_a_capped_run_writes_the_same_rows`: `orders-fastapi` and `orders-service`, with and without the cap: every table equal (`facts_diff._table_differences`).
- [ ] **Step 2:** Fail. **Step 3:** Implement; ARCHITECTURE states the two child processes, why, and that `api` alone starts them. **Step 4:** the full suite passes; lint passes.
- [ ] **Step 5:** Commit `feat(api): under the memory cap the Python scan and the fact load run in child processes`.

### Task 6: Cached query results obey the cap

**Files:** Modify `src/sextant/storage/duckdb/workspace.py`; Test `tests/storage/test_workspace.py`

**Interfaces:**
- `DuckDbWorkspace(…, cached_rows: int | None = None)`: `_fact_reads` holds at most `cached_rows` rows; the least recently used result goes first, and is read again when asked. A result a `once` builder read stays: what the builder made holds its rows, and a second read would be a second copy. `None`: every result stays, as today.
- The constructor has at most 8 parameters; if the options are more than three, they are one frozen record `Budget` in `storage/duckdb/workspace.py`.

- [ ] **Step 1: Failing tests**
  - `test_a_bounded_cache_reads_again_what_it_dropped`: bound below two results: the dropped one is read again (executions counted) and equal.
  - `test_what_a_fold_read_is_not_dropped`; `test_an_unbounded_cache_reads_once`.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** `tests/storage tests/application` pass. **Step 5:** Commit `feat(storage): under the memory cap cached query results are bounded`.

### Task 7: Finish, then warn

**Files:** Modify `src/sextant/api/memory.py`, `api/analysis.py`, `api/results.py`, `cli/app.py`; Test `tests/api/test_memory.py`, `tests/cli/test_app.py`

**Interfaces:**
- `peak_mb() -> int`: on macOS this process's lifetime peak footprint (`proc_pid_rusage`), elsewhere `ru_maxrss`; at least the largest child's peak (`RUSAGE_CHILDREN`).
- `PeakWatch(limit_mb, inner: Progress)`, a `Progress`: at each `finish` it reads the peak and keeps the first `(module, step)` that is over. No change in `application/`.
- `AnalyzeResult.memory_warning: str | None = None`. The CLI prints it on stderr. Text: `memory peak 3012 MiB is over --memory-limit 2048 (first in homeassistant, step resolve). The result is complete.`

- [ ] **Step 1: Failing tests**
  - `test_a_run_inside_the_cap_has_no_warning`; `test_a_run_over_the_cap_names_the_first_step`; `test_a_reactor_names_the_module_that_went_over` (a `peak_mb` that is given); `test_the_command_prints_the_warning_and_exits_0`; `test_no_flag_no_warning`.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** `tests/api tests/cli` pass. **Step 5:** Commit `feat(cli): a run over the memory cap finishes and warns`.

### Task 8: The gates, the documents, the measured floor

**Files:** Modify `scripts/facts_diff.py` (`--new-option TEXT`, repeatable: given to the new side's `analyze` alone), `tests/scripts/test_structure_tools.py`, `docs/components/M00*`, `docs/performance.md`, `CHANGELOG.md`, the spec's Status line

- [ ] **Step 1:** Failing test: `--new-option=--memory-limit=2048` reaches the new side's command and not the old side's. Implement.
- [ ] **Step 2:** Rows with the cap equal rows without it: `facts_diff.py --bundles SRC SRC --new-option=--memory-limit=2048` on the 48 fixtures, 12 Python pins, the 4 JVM pins and Home Assistant: no difference except OI-633.
- [ ] **Step 3:** Rows against `main`, no flag: the same set, no difference except OI-633. `field_check.py`: 19 of 19 ok.
- [ ] **Step 4:** Full suite on 3.14; `tests/storage tests/api tests/egress tests/cli tests/architecture` on 3.12; the full suite on DuckDB 2.0.1; the guards of the changed files.
- [ ] **Step 5:** Home Assistant with `/usr/bin/time -l`, no flag and `--memory-limit`: footprint, instructions, time. Three more: py-zulip, mall-admin, py-polar with the flag.
- [ ] **Step 6:** Documents; a fresh whole-branch review on the most capable model; Critical and Important findings fixed; the pull request. Delete every temporary file.
- [ ] **Step 7:** Report the measured numbers to the user. If Home Assistant is over 2048 MiB, the report lists what holds the memory, and what a smaller form of the value index and the walk results would save. That work is not in this plan: the user decides.
