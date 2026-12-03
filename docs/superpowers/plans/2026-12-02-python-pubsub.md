# Python Pub/Sub (client library and Apache Beam) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One row for each Pub/Sub send and receive that a Python program writes through
`google-cloud-pubsub` or Apache Beam, with the name where the code holds it and the true handler.

**Architecture:** Three catalogs with existing forms (`single_call` for `publish`/`pull` and for
Beam's constructors, `fluent` for `subscribe` with its callback as the handler), one engine fix
(the value walk finds a producer call by the call match's rule), and one form extension
(`channel_arg` takes the list form `body_arg` takes).

**Tech Stack:** Python 3.12+, `ast` scanner, DuckDB workspace, pytest, uv; google-cloud-pubsub
2.44.0, apache-beam (version fixed by Task 1).

**Spec:** `docs/superpowers/specs/2026-12-02-python-pubsub-design.md` (approved 2026-12-02, §5 A).

## Global Constraints

- No new catalog word, form or concept beyond spec §5 (`channel_arg` list form). If a task needs
  one, STOP and report; do not build it.
- The `subscribe` handler is the callback; a `pull` row's handler and a Beam row's handler are
  the calling method; a `publish` row's caller is the calling method.
- Names as written: `topic_path(p, "orders")` gives `orders`; a literal and every Beam name stay
  the full form. No model of `topic_path`'s body (rule 4).
- A call inside library code stays the library's row (R9); no change to `drop_borrowed_endpoints`.
- Test code in the scanned program is not read; tests write programs under `tmp_path`.
- Timebox (memory rule): full suite about 7.5 min, kill at 20 min; all field pins about 75 min,
  kill at 150 min; the probe's emulator start, kill at 10 min.
- Each task: failing test first, then code, then `scripts/check.sh --lint`, then commit with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never `git add .serena/`.

## Review Focus

1. A name from configuration or the environment (`os.environ["TOPIC"]`, a Django setting): the row
   must say what the walk says (a config key or `unresolved`), never a `resolved` guess. Test in
   Task 2.
2. A `ReadFromPubSub` that writes neither argument as a literal (`ReadFromPubSub(topic=args.t)`):
   one row, `unresolved`, not two rows and not a dropped row. Test in Task 5.
3. A callback that is a `lambda` or a `functools.partial`: the row exists; the handler is what
   the fluent engine already answers for a Flask view in that form, never the calling method.
   Test in Task 4.
4. The engine fix of Task 3 changing rows of other catalogs: every changed row on the 16 pins is
   read and judged true before the counts are recorded. Task 6.
5. A Beam construction inside the pipeline operators (`p | "Read" >> beam.io.ReadFromPubSub(...)`)
   must give its row like a plain call. Test in Task 5.

---

### Task 1: Fixture environment and probes

**Files:**
- Create: `fixtures/orders-pubsub/pyproject.toml`, `fixtures/orders-pubsub/uv.lock`,
  `fixtures/orders-pubsub/.gitignore` (`.venv/`), `fixtures/orders-pubsub/README.md`,
  and `fixtures/orders-pubsub/.python-version` only if apache-beam has no wheels for 3.14
- Modify: `tests/fixture_python.py` (`PRIMED_PYTHON_FIXTURES` gains `"orders-pubsub"`),
  `tests/conftest.py` (fixture `orders_pubsub_env`, as `orders_flask_env`), `.sextantignore`
  (the fixture path)
- Create: `scripts/probes/google_cloud_pubsub_python_rules.py` and `.md`,
  `scripts/probes/apache_beam_pubsub_rules.py` and `.md` (follow
  `scripts/probes/aiohttp_server_rules.py/.md`: RULE lines, "Defining symbols", the version
  the running process reports)

**Interfaces:**
- Produces: `orders_pubsub_env` (session fixture, returns the interpreter path); the site-packages
  path `fixtures/orders-pubsub/.venv/lib/python*/site-packages`; the locked versions of every
  distribution the tests need as LibraryRoots (read from `uv.lock`).

- [ ] **Step 1:** `pyproject.toml` with `google-cloud-pubsub==2.44.0` and the newest
  `apache-beam` release that `uv lock` and `uv sync` install with wheels on the fixture's
  Python (try the repository default 3.14 first, then 3.13, then 3.12; write `.python-version`
  only if needed). `requires-python = ">=3.12"`, `[tool.uv] package = false`.
- [ ] **Step 2:** `uv lock` then `python tests/fixture_python.py`; expected: all primed fixtures
  sync without error.
- [ ] **Step 3:** The client probe, run with the fixture's interpreter, prints RULE lines for:
  the defining class of `publish`, `subscribe`, `pull`, `topic_path`, `subscription_path` (as the
  spec §3a table; confirm or correct each); every parameter name and position; that
  `topic_path("p", "t") == "projects/p/topics/t"`; and, against the Pub/Sub emulator in Docker
  (`gcr.io/google.com/cloudsdktool/google-cloud-cli:emulators`,
  `gcloud beta emulators pubsub start`, `PUBSUB_EMULATOR_HOST`), that a message published after
  `subscribe(path, callback)` reaches the callback with no further start call, and that `pull`
  returns it.
- [ ] **Step 4:** The Beam probe prints RULE lines for: the defining symbols of `ReadFromPubSub`
  and `WriteToPubSub` (and that `beam.io.ReadFromPubSub` is the same object); their parameter
  names and positions; that `ReadFromPubSub` with both or neither of `topic`/`subscription`
  raises, and which error; that a short name raises `ValueError` at construction.
- [ ] **Step 5:** If any RULE line contradicts spec §3, STOP and report before Task 2.
- [ ] **Step 6:** Run `scripts/check.sh --lint` and the architecture tests
  (`.venv/bin/python -m pytest tests/architecture -q`); expected: pass (the probe-format tests
  included). Commit.

### Task 2: The client's `publish` and `pull` (single_call)

**Files:**
- Create: `src/sextant/catalogs/google-cloud-pubsub.yml` (id `google-cloud-pubsub`, style
  `single_call`, protocol `pubsub`, direction `outbound`, `detect.coordinates:
  [google-cloud-pubsub]`, `measured` from Task 1's probe)
- Create: `tests/application/test_python_pubsub.py`
- Modify: `tests/application/test_shadow_mode.py` (the new catalog's counts and the total)

**Interfaces:**
- Consumes: `orders_pubsub_env`; `test_fastapi_routes._resolved(tmp_path, libraries, files,
  locked=...)`, `_bare`.
- Produces: in the test file, `libraries` (module fixture, LibraryRoots from the fixture's
  site-packages, as `test_aiohttp_server.libraries`), `_LOCKED_PUBSUB` (dict of the locked
  versions), and `_rows(tmp_path, libraries, body, catalog_id) -> list[tuple]` giving
  `(direction, path, handler-or-caller bare symbol, resolution)` sorted.

Catalog rows (owners as Task 1 confirms):

```yaml
owner: [google.cloud.pubsub_v1.publisher.client.Client,
        google.pubsub_v1.services.subscriber.client.SubscriberClient]
methods:
  - { name: publish, channel_arg: { arg: 0, keyword: topic },
      channel_via: [{ owner: google.pubsub_v1.services.publisher.client.PublisherClient, method: topic_path, arg: 1 }] }
  - { name: pull, direction: inbound, channel_arg: { keyword: subscription },
      channel_via: [{ owner: google.pubsub_v1.services.subscriber.client.SubscriberClient, method: subscription_path, arg: 1 }] }
```

- [ ] **Step 1: Failing tests**
  - `test_a_publish_to_a_written_topic_is_one_outbound_row`: `pubsub_v1.PublisherClient().publish("projects/p/topics/t", b"x")` in `def send()` → `[("outbound", "projects/p/topics/t", "app/main#send", "resolved")]`.
  - `test_a_publish_naming_its_topic_by_keyword_is_read`: `publish(topic="projects/p/topics/t", data=b"x")` → same row.
  - `test_a_pull_is_one_inbound_row_handled_by_the_method_that_pulls`: `def receive(): client.pull(subscription="projects/p/subscriptions/s", max_messages=1)` → `[("inbound", "projects/p/subscriptions/s", "app/main#receive", "resolved")]`.
  - `test_a_pull_given_a_request_mapping_has_no_name`: `client.pull(request={"subscription": "projects/p/subscriptions/s"})` → one inbound row, path `None`, `unresolved`.
  - `test_a_topic_read_from_the_environment_is_never_resolved` (Review Focus 1): `publish(os.environ["TOPIC"], b"x")` → one row whose resolution is not `resolved`; assert the path the walk gives (record it in the test after reading it, with a one-line reason).
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/application/test_python_pubsub.py -q`;
  expected: FAIL (no rows).
- [ ] **Step 3:** Write the catalog, with comments quoting the probe's RULE lines.
- [ ] **Step 4:** Run the file; expected: PASS. Update `test_shadow_mode.py`; run it; PASS.
- [ ] **Step 5:** Lint, commit.

### Task 3: The value walk finds a producer by the call match's rule (spec §4a)

**Files:**
- Modify: `src/sextant/application/resolve/values.py` (`ValueIndex` fields; `value_index`;
  `_Walk._identity_matches` at about line 6824)
- Test: `tests/application/test_python_pubsub.py`

**Interfaces:**
- Produces: `ValueIndex.bound_owners: Mapping[tuple[str, int], str]` (default empty; the owner
  `bound_positions(workspace)` gives each `(caller, ordinal)` whose facts name none) and
  `ValueIndex.heirs: Callable[[str, str], Sequence[str]]` (default: no heirs; `value_index` sets
  it to `dispatch_of(workspace).heirs`, cached per `(owner, name)`).
- `_identity_matches` keeps its signature. Its owner test becomes: the site's owner is
  `row["owner"]`, else `bound_owners.get(site)`; it matches an entry's `owner` when equal, or when
  it is in `heirs(owner, row["name"])`.

- [ ] **Step 1: Failing tests**
  - `test_a_topic_built_by_topic_path_is_its_second_argument`: `publisher = pubsub_v1.PublisherClient(); publisher.publish(publisher.topic_path("p", "orders"), b"x")` → path `"orders"`, `resolved`.
  - `test_a_topic_built_on_a_client_held_in_a_field_is_read` (Antenna): a class whose `__init__(self, project, name)` sets `self.publisher = PublisherClient()` and `self.topic_path = self.publisher.topic_path(project, name)`, `send` publishes `self.topic_path`; module code calls `Crash("p", "crashes").send(b"x")` → path `"crashes"`, `resolved`, caller `app/main/Crash#send`.
  - `test_a_topic_built_by_a_call_on_the_class_is_read` (Zentral): `PublisherClient.topic_path("p", "static")` as the argument → `"static"`.
  - `test_a_subscription_built_in_a_with_block_is_read` (Tecken): `with pubsub_v1.SubscriberClient() as s: s.pull(subscription=s.subscription_path("p", "sub"))` → inbound `"sub"`.
- [ ] **Step 2:** Run; expected: the four FAIL with path `None`.
- [ ] **Step 3:** Implement the two fields and the owner test. `bound_positions` is read only
  after binding (`pipeline.py:234-237` empties `bound_receivers` first, and binding builds its own
  index), so `value_index` may read it unconditionally.
- [ ] **Step 4:** Run the file; PASS. Run the full suite (timebox above); expected: no new
  failure. Any changed expectation in another test is read, judged true, and named in the
  commit message.
- [ ] **Step 5:** Cost: run the home-assistant pin's `analyze` on `main` and on this commit
  (`.venv/bin/python scripts/field_check.py py-home-assistant`); record both resolve times in
  the commit message. If the increase is over 10%, STOP and report.
- [ ] **Step 6:** Lint, commit.

### Task 4: `subscribe`, with the callback as the handler (fluent)

**Files:**
- Create: `src/sextant/catalogs/google-cloud-pubsub-subscribe.yml` (id
  `google-cloud-pubsub-subscribe`, style `fluent`, protocol `pubsub`, direction `inbound`)
- Test: `tests/application/test_python_pubsub.py`; modify `test_shadow_mode.py`

```yaml
matches:
  roots:
    - { owner: google.cloud.pubsub_v1.subscriber.client.Client, method: subscribe,
        captures: { channel: { arg: 0, keyword: subscription },
                    handler: { arg: 1, keyword: callback } },
        channel_via: [{ owner: google.pubsub_v1.services.subscriber.client.SubscriberClient, method: subscription_path, arg: 1 }] }
  terminal: [subscribe]
```

- [ ] **Step 1: Failing tests**
  - `test_the_callback_is_the_handler_of_a_subscribe_row`: `def handle(m): ...`; `def main(): s = pubsub_v1.SubscriberClient(); s.subscribe(s.subscription_path("p", "orders-sub"), callback=handle)` → `[("inbound", "orders-sub", "app/main#handle", "resolved")]`.
  - `test_a_positional_callback_is_the_handler`: `s.subscribe(path, handle)` → handler `handle`.
  - `test_a_bound_method_callback_is_the_handler` (Zentral): `class Consumer: def callback(self, m): ...; def run(self): self.client.subscribe(self.path, self.callback)` with `self.client = pubsub_v1.SubscriberClient()` in `__init__` → handler `app/main/Consumer#callback`.
  - `test_a_nested_callback_is_the_handler` (Tecken, Timesketch): `def main(): def callback(m): ...; s.subscribe(path, callback=callback)` → handler is the nested function's symbol.
  - `test_a_lambda_callback_is_never_the_calling_method` (Review Focus 3): `callback=lambda m: handle(m)` → one row; its handler is not `app/main#main`; assert the exact value the fluent engine gives (read it first, then write it in the test with a one-line reason).
- [ ] **Step 2:** Run; expected: FAIL (no rows).
- [ ] **Step 3:** Write the catalog. If the nested or the lambda form gives no handler, or the
  calling method, STOP and report with the test output: it is a gap of the fluent engine, not
  something to build here.
- [ ] **Step 4:** Run; PASS. Shadow-mode counts; PASS. Lint, commit.

### Task 5: `channel_arg` list form (spec §5) and the Beam catalog

**Files:**
- Modify: `src/sextant/application/resolve/engines/single_call.py` (where `channel_arg` is read,
  about lines 275 and the main loop's `url_argument`; `_validate_methods` at about 1395)
- Create: `src/sextant/catalogs/apache-beam-pubsub.yml` (id `apache-beam-pubsub`, style
  `single_call`, protocol `pubsub`)
- Test: `tests/application/test_python_pubsub.py`, `tests/application/test_call_engines.py`
  (validation); modify `test_shadow_mode.py`
- Docs: `docs/components/D02-catalog-schema.md` (`channel_arg`: the list form, "the first the
  call writes", as `body_arg`, ruled 2026-12-02 A)

**Interfaces:**
- Produces: a `channel_arg` that is a list of argument references, read with `_body_of`'s rule
  (the first reference the call writes; none written gives no argument, read as an unread name,
  so the row is `unresolved`, not dropped). A list on `channel_arg` with `channel_via` or
  `channel_arg_2` on the same row is refused at load, as `url_arg` with `channel_arg` is.

```yaml
owner: [apache_beam.io.gcp.pubsub.ReadFromPubSub, apache_beam.io.gcp.pubsub.WriteToPubSub]
methods:
  - { name: <init>, owner: ...WriteToPubSub, channel_arg: { arg: 0, keyword: topic } }
  - { name: <init>, owner: ...ReadFromPubSub, direction: inbound,
      channel_arg: [{ arg: 0, keyword: topic }, { arg: 1, keyword: subscription }] }
```

If `single_call` cannot bind a `methods` row to one of two owners of the same method name,
use two catalog files (`apache-beam-pubsub-read.yml`, `apache-beam-pubsub-write.yml`), as the
Akka catalogs split by owner.

- [ ] **Step 1: Failing tests**
  - `test_a_beam_write_is_one_outbound_row`: `def run(p): p | beam.io.WriteToPubSub("projects/p/topics/out")` → `("outbound", "projects/p/topics/out", "app/main#run", "resolved")`.
  - `test_a_beam_read_of_a_topic_is_one_inbound_row`: `ReadFromPubSub("projects/p/topics/in")` → inbound, that path, handler `app/main#run`.
  - `test_a_beam_read_of_a_subscription_is_one_inbound_row`: `ReadFromPubSub(subscription="projects/p/subscriptions/s")` → inbound, that path.
  - `test_a_beam_step_inside_the_pipeline_operators_is_read` (Review Focus 5): `p | "Read" >> beam.io.ReadFromPubSub(subscription="projects/p/subscriptions/s")` → the same row.
  - `test_a_beam_read_from_an_argument_is_one_unresolved_row` (Review Focus 2): `ReadFromPubSub(topic=args.t)` with `args` from `argparse` → exactly one inbound row, path `None`, not `resolved`.
  - In `test_call_engines.py`: `test_a_channel_arg_list_beside_channel_via_is_refused` → `CatalogError` at load.
- [ ] **Step 2:** Run; expected: FAIL.
- [ ] **Step 3:** Implement the list read and the validation; write the catalog with the probe's
  RULE lines.
- [ ] **Step 4:** Run the file and `test_call_engines.py`; PASS. Shadow-mode counts; PASS.
- [ ] **Step 5:** Run `tests/architecture` (vocabulary ratchet): expected PASS with no new
  entry (the list is a value form of an existing key). If it flags a word, STOP and report.
- [ ] **Step 6:** Lint, commit.

### Task 6: Field pins, documents, full gate

**Files:**
- Create: `scripts/field-expectations/<pin>.json` (and a `.uv.lock` sidecar where the upstream
  commits none) for two upstreams: one client project and one Beam project. First choices:
  Zentral (`zentralopensource/zentral`: `subscribe` with a bound method, `pull(request=...)`,
  `publish`) and rag-playground (`google/rag-playground`: `ReadFromPubSub(subscription=...)`,
  `WriteToPubSub`, a client publisher). If one does not install with `uv` within 30 minutes,
  take the next: Antenna, Tecken; clean-chat, radio-transcription. Clone under `examples/`.
- Modify: every existing expectation whose counts change (Task 3), each change read first.
- Modify: `docs/COVERAGE.md` (Python Pub/Sub cell of table 2b; the `google-cloud-pubsub
  (Python)` row of §5.11, now shipped; a row for Apache Beam; the gaps of spec §6 with counts:
  Zentral's `pull(request=...)`, the generated client's own `publish`, async clients, Cloud
  Functions); regenerate with `python scripts/coverage_matrix.py` and check with `--check`.
- Modify: `docs/value-reading-scenarios.md` (rows: "A value behind an inherited or field-held
  producer call" → Task 3; "A destination one of two arguments holds" → `channel_arg` list;
  "A function handed to a subscribe call" → the fluent `handler` capture), `CHANGELOG.md`
  (Added: Python Pub/Sub client and Beam; Fixed: the value walk's producer owner).

- [ ] **Step 1:** For each new pin, read the project's Pub/Sub code and write down by hand the
  rows Sextant must give (direction, name or `None`, handler or caller). Then run
  `.venv/bin/python scripts/field_check.py <pin>`, compare row by row, and record the counts.
  A difference is a finding: fix it if it is a Critical or Major (a wrong `resolved` row, a
  missing row of a form the catalogs cover), else record it.
- [ ] **Step 2:** Run all pins (timebox above). Every changed count is read and judged true;
  record them.
- [ ] **Step 3:** Documents as listed; `python scripts/coverage_matrix.py --check` passes.
- [ ] **Step 4:** Full gate: `scripts/check.sh` (lint, types, full suite). Expected: pass, except
  the 3 known local Java message failures on JDK 27.
- [ ] **Step 5:** Independent review of the branch (per-item loop); fix Critical and Major;
  record the rest in Plane (next OI-590 = SEXTANT-583) and in `docs/open-issues.md`.
- [ ] **Step 6:** Commit; push; open the PR (body ends with the Claude Code line); link it.

## Principles check

Reference: `docs/value-reading-scenarios.md`, and the spec's own Principles check
(`docs/superpowers/specs/2026-12-02-python-pubsub-design.md`), which maps each code shape to its
row and its existing mechanism. This plan adds no shape the spec does not list.

| Rule | How the plan follows it |
|---|---|
| No new concept without the user | Global Constraints: stop on any new word; only spec §5 (approved) |
| Follow the call, tell the truth | Task 4 tests the callback as the handler; Review Focus 1-2 forbid a guessed `resolved` |
| Measured first | Task 1 probes before any catalog |
| Field pins catch what the suite cannot | Task 3 and Task 6 run the pins |

---

## Added 2026-12-02 by the controller (Task 6 Step 1 findings; run before Task 6 resumes)

Ruling: both findings are faults of existing code against approved rules, Major, and no new
concept; per "never descope Critical or Major" they are fixed in this branch before the pins.

### Task 7: A field typed from a constructor parameter or a fallback (receiver typing)

Real shapes (radio-transcription, `backend/pipeline/`), each a `publish` that gives no row today:
`self.publisher = publisher` with `publisher: pubsub_v1.PublisherClient`;
`self.publisher = publisher or pubsub_v1.PublisherClient()`;
`self.publisher.get_publisher().publish(...)` with `publisher: PubSubClient` (a project class whose
`get_publisher` returns `pubsub_v1.PublisherClient`); and `common/gcp_helper.py:470`, where the
parameter's class is imported under `if TYPE_CHECKING:` with `from __future__ import annotations`
(cause not isolated; the same shape with a plain import gives its row).

**Files:** find the cause first (superpowers:systematic-debugging): the Python scanner
(`src/sextant/ingress/extract/python/`, field writes and annotations) or the receiver binding
(`src/sextant/application/resolve/receiver_binding.py`). Test: `tests/application/test_python_pubsub.py`
for the four rows; a scanner or binding test beside the existing ones for the general rule.

- [ ] **Step 1: Failing tests**, one per shape, each asserting the exact outbound row
  (`("outbound", None, "app/main/<Class>#<method>", "unresolved")` where the name is a constructor
  argument the test does not pass as a literal; a literal where it does).
- [ ] **Step 2:** Run; expected FAIL (no row).
- [ ] **Step 3:** Find each cause and fix it with the rule the scanner or binding already uses for a
  field built in place (`self.publisher = pubsub_v1.PublisherClient()` gives its row today): a
  parameter's written annotation is the type of the value it holds; `a or b` holds either; a project
  method's written return annotation is its result's type; an import under `TYPE_CHECKING` names the
  same class for annotations. If any of these needs a new rule the reader does not have (a new
  concept), STOP and report.
- [ ] **Step 4:** Run the file and the full suite; PASS. Record whether the aiohttp "route added on
  a field" shape (`self.app.router.add_get(...)`, about 46 sites in 9 projects) now gives rows (a
  count only; it is not a requirement of this task).
- [ ] **Step 5:** Lint, commit.

### Task 8: A folder whose `setup.py` is dropped is tested for its `requirements*.txt`

`src/sextant/ingress/detect/python.py` `kind()` returns only the strongest build file; when the
`setup.py` is dropped ("inside a package", design 2026-11-06 §3e), the folder's
`requirements*.txt` is never tested, although §3e says such a list marks a module when its folder
holds Python code of its own. Real shape: rag-playground `backend/data_processing_pipeline_beam/`
(`setup.py`, `__init__.py`, `requirements.txt`, Beam code).

**Files:** `src/sextant/ingress/detect/python.py`; test in the detector's test file
(`tests/ingress/test_python_detector.py` or the file that tests `kind()`).

- [ ] **Step 1: Failing test:** a tree with a package folder holding `__init__.py`, `setup.py`,
  `requirements.txt` and a `.py` file is a module (by its `requirements.txt`); the same folder
  without `requirements.txt` is not (the §3e `setup.py` rule stands).
- [ ] **Step 2:** Run; FAIL.
- [ ] **Step 3:** When the `setup.py` kind is dropped, the folder is tested for the next kind
  (`requirements`), by the existing rules. No other rule changes.
- [ ] **Step 4:** Run the detector tests and the full suite; PASS. Lint, commit.
