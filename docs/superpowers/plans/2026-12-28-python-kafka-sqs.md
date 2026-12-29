# Python Kafka and SQS: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native, one independent review at the end of each part) unless the user chooses another. Steps use checkbox (`- [ ]`) syntax.

**Goal:** a Python service that sends to or reads from a Kafka topic or an SQS queue shows each such call as a row, with the name wherever the code or its configuration states it.

**Architecture:** eight general rules in the present readers (`Overloads`, `WrittenResults`, `single_call`, `Decided`), then catalogs that hold only names. No second reader and no library name in engine code. Three parts, each its own PR.

**Tech Stack:** Python 3.12, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-27-python-kafka-sqs-design.md` (approved 2026-12-28, D1 to D7 and §4a)

## Global Constraints

- No library or framework name in `ingress/extract/python` or `application/resolve`. Tests of a rule use invented classes; a library appears only in the tests of its catalog.
- The only new fact key is `TypeRef.literals` (D1). The only new places for catalog words are those of D4. A need for more stops the work and goes to the user.
- A name that is not read stays `unresolved`. A wrong name is worse than no name.
- The trial code is a reference for where a rule goes. Product code is written from a failing test.
- One job per module; no file over 500 code lines, no function over 100, at most 8 parameters.
- `aiobotocore`, `faust`, AMQP, Dramatiq/RQ and SNS are out. D6 (files the code loads) is part of design §4a.

Paths below are under `src/sextant/`; `resolve/` is `application/resolve/`.

## The check after each task

- [ ] The task's tests failed before the change for the stated reason, and pass after it.
- [ ] `tests/application` and `tests/ingress`, ruff, format, mypy, import contracts pass. Commit.

## The check before each PR ("the projects")

- [ ] The 12 services: rows compared with main. Each added row is read in the source. One wrong row or name stops the PR.
- [ ] The pinned projects (`scripts/field_check.py`) and Home Assistant: each lost or changed row is explained.
- [ ] Home Assistant scan and resolve: time and memory within 10 % of main, two runs each. Outputs deleted as soon as they are read.
- [ ] Full suite on Python 3.12 and 3.14. One independent review; its Critical, Major and Low findings are fixed.

## Review Focus

Each line has a test in the task named.

- The text that chooses the type is different for two callers (`make("queue")`, `make("table")`): each caller's path has its own class, never both (Task 2).
- The text is not known (`make(name)` with no caller): no class, and no walk through several hundred overloads' types (Task 2).
- An environment name joined to a part that is not read (`f"{os.environ['ENV']}-{x}"`): stays `unresolved` (Task 5).
- One send where a branch chose the queue object: one row for each queue (Task 6).
- A consumer built only with keyword settings: no row, and its `subscribe` gives the row (Task 7).

---

# Part 1: the type of a call (branch `feat/python-kafka-sqs`)

### Task 1: the facts keep the values of `Literal[...]` (D1)

**Files:** Modify `domain/facts.py`, `domain/version.py` (`FACT_SCHEMA_VERSION = 35`), `ingress/extract/python/typing_rules.py`, `docs/components/D00-fact-schema.md`; test `tests/ingress/extract/python/test_type_files.py`, `tests/ingress/extract/python/test_guards.py::test_fact_schema_is_34` (renamed to 35).

**Produces:** `TypeRef.literals: list[str | int | bool | None] | None = None`, left out of the JSON where None.

- [ ] Failing test `test_a_literal_type_keeps_its_values`: a parameter `kind: Literal["queue", 3, True, None]` has `literals == ["queue", 3, True, None]`; `Literal[Color.RED]` has `literals is None`; `str` has no `literals` key in its JSON.
- [ ] `_subscripted` fills it for `typing.Literal`. One entry that is no plain value leaves the whole list None.
- [ ] The facts of three JVM fixtures are the same as before but for the schema number.

### Task 2: the value of an argument chooses the overload (item 1)

**Files:** Modify `resolve/base/overloads.py`, `resolve/base/written_types.py` (`same_type` compares `literals`), `resolve/values/written_results.py`, `resolve/values/returns.py`, `domain/type_solving.py` (`bind_arguments` with `*` and `**`), `ingress/extract/python/{library_overloads,place_types}.py`; test `tests/application/test_declared_receivers.py`.

**Consumes:** `TypeRef.literals`.
**Produces:** `Overloads.asks_values(listed: tuple[str, str], row: Mapping[str, Any]) -> tuple[int, ...]`; `WrittenResults.called(site, row, owner, trail, frames, arguments, *, on_class=False) -> tuple[Reached, ...]`.

A library class `Maker` with `make(kind: Literal["queue"]) -> Queue` and `make(kind: Literal["table"]) -> Table`:

- [ ] Failing tests, each asserting the owner of the call made on the result:
  - `test_a_written_text_chooses_the_overload`: `make("queue").go()` is on `Queue`; the same for `make(kind="queue")`.
  - `test_a_text_held_in_a_name_or_a_field_chooses_the_overload`.
  - `test_each_caller_chooses_its_own_overload`: two callers, two paths, one class on each.
  - `test_a_text_not_known_chooses_no_overload`: no owner.
  - `test_a_text_no_overload_takes_chooses_none`: `make("other")` has no owner.
  - `test_an_unpacked_mapping_beside_the_text_keeps_the_choice`: `make("queue", **options)` is on `Queue`.
  - `test_one_and_true_are_different_values`: `Literal[1]` does not take `True`.
- [ ] `test_an_unpacked_argument_leaves_every_overload` stays as it is.
- [ ] `asks_values` names an argument only where more than one overload is left after every other argument, those overloads return unlike types, and the argument's parameter is written `Literal[...]`. Else it is empty and nothing is walked.
- [ ] Cost test in `tests/application/test_walk_cost.py`: a call whose overloads return one type walks no argument.
- [ ] The kept answer (`_typed`) has the call's argument values in its key.
- [ ] azul resolve, three runs each of main and this commit, alone on the machine. More than 5 % slower: find the cause and fix it before Task 3.

### Task 3: a type package beside the library, and boto3's SQS types (D2)

**Files:** Modify `ingress/extract/python/library_files.py` (`provider`); create `resources/stubs/boto3/{LICENSE.md,METADATA.toml,boto3/,types_boto3_sqs/}`; modify `pyproject.toml` (package data, as django's), `docs/ARCHITECTURE.md`, `docs/REQUIREMENTS.md`; test `tests/ingress/extract/python/{test_libraries,test_structure}.py`.

- [ ] Failing test `test_a_type_package_only_another_type_package_names_is_read`: the types of `shop` import `types_shop_queue`, a folder beside them; its classes are read where `shop` is installed, and are not where it is not.
- [ ] Failing test `test_a_type_package_that_asks_for_its_own_provider_ends`: the loop the trial found on zentral.
- [ ] The files come from the types-boto3 and types-boto3-sqs wheels, unchanged. `METADATA.toml` states version, repository and the sha256 of each wheel, as django's does. `LICENSE.md` is the MIT text.
- [ ] `boto3.client("sqs").send_message(...)` and `boto3.resource("sqs").Queue(u).send_message(...)` have an owner in `types_boto3_sqs` in a project with boto3 and no type package. In a project that installs `types-boto3` or `boto3-stubs`, the installed files answer.
- [ ] The size of the wheel and of the scan of a boto3 project are in the PR text.

### Task 4: `super().m()` with more than one parent (item 4)

**Files:** Modify `resolve/engines/single_call/tables.py` (`start_run`); test `tests/application/test_single_call_words.py`.

**Consumes:** `Dispatch.next_owners(site)`, which the call graph uses.

- [ ] Failing test `test_a_super_call_past_a_mixin_is_the_library_call`: `class Own(Mixin, Sender)`, `super().send(t)` in `Own.send`, `Mixin` with no `send`: one row.
- [ ] `test_a_super_call_a_mixin_answers_is_no_library_call`: `Mixin` has its own `send` that calls nothing: no row.
- [ ] The same role on JVM facts: `super.send(t)` with one parent gives one row, as today.
- [ ] **PR 1** after "the projects". It has the design and this plan.

# Part 2: the names, and the catalogs (branch `feat/python-kafka-sqs-catalogs`, from main after PR 1)

### Task 5: a name the environment gives (item 2, D3)

**Files:** Modify `resolve/shapes/arguments.py` (`channel_of_answer` and its docstring), `docs/value-reading-scenarios.md`; test `tests/application/test_values.py`, `tests/application/test_python_pubsub.py`.

- [ ] Failing tests: `os.environ["ORDERS_TOPIC"]` gives `${ORDERS_TOPIC}`, `resolved`; `os.environ.get("T", "orders")` gives `${T:-orders}`; `f"{os.environ['ENV']}-orders"` gives `${ENV}-orders`; the same with a part not read stays `unresolved`; an inexact one stays `unresolved`.
- [ ] The same role on JVM facts: a topic field with `@Value("${orders.topic}")` read through the walk (`channel_via`) gives `${orders.topic}`.
- [ ] `test_a_topic_read_from_the_environment_is_never_resolved` becomes `test_a_topic_read_from_the_environment_is_its_key`.
- [ ] Every JVM row of the pinned projects that changes is read in the source: this rule is shared.

### Task 6: an address the receiver holds (item 3, D4)

**Files:** Modify `resolve/base/argument_slots.py`, `resolve/engines/single_call/{words,word_checks,destination}.py`, `resolve/values/identity.py`, `ingress/catalogs/entry_identities.py`, `docs/components/D02-catalog-schema.md`, `tests/architecture/vocabulary.yml`; test `tests/application/test_single_call_words.py`.

**Produces:** `channel_arg: receiver` (only with `channel_via`; refused at load without it); a `channel_via` entry's `arg` may be `{ keyword: name }`.

- [ ] Failing tests on an invented `Box` made by `shop.box("orders")` and by `shop.box_by_name(Name="orders")`: `box.send(m)` gives `orders` where the box is a local, a field, a parameter with a caller, and a value of the environment (`${BOX}`). A box a branch chose gives one row for each name. A box with no caller gives one `unresolved` row.
- [ ] The same role on JVM facts: a queue made by `session.createQueue("orders")` and used as the receiver.
- [ ] Load tests: `channel_arg: receiver` without `channel_via` is refused with its reason; so is an `arg` mapping with no `keyword`.

### Task 7: each argument is a name (item 5, D4)

**Files:** Modify `resolve/engines/single_call/{engine,words,word_checks,destination}.py`, `docs/components/D02-catalog-schema.md`; test `tests/application/test_single_call_words.py`.

**Produces:** `channel_arg: all_strings`. `_matched(per_run, position) -> list[Matched]`, one for each argument written by place.

- [ ] Failing tests on an invented `Reader(*names, **settings)`: `Reader("a", "b")` gives two rows; `Reader("a", os.environ["B"])` gives `a` and `${B}`; `Reader(group="g")` gives no row; `Reader(name)` with two callers gives one row for each.
- [ ] Failing tests on a list argument, `subscribe(["a", os.environ["B"]])` and a list held in a name, a parameter or a setting: one row for each member.
- [ ] The same role on JVM facts: varargs `subscribe("a", "b")`, one `array` argument, gives two rows, and an empty varargs call gives none.

### Task 8: the catalogs

**Files:** Create `catalogs/{confluent-kafka,aiokafka,aiokafka-consumer,kafka-python,kafka-python-consumer,boto3-sqs,boto3-sqs-queue}.yml`; `scripts/probes/{confluent_kafka,aiokafka,kafka_python,boto3_sqs}_rules.{py,md}`; `tests/application/test_python_kafka.py`, `tests/application/test_python_sqs.py`; fixture `fixtures/orders-kafka-sqs` with a lock file, as `orders-pubsub`. Modify `docs/COVERAGE.md` (Python Kafka and SQS cells; the text that says Python SQS has no static form is wrong), `CHANGELOG.md`, `docs/value-reading-scenarios.md`, `tests/application/test_endpoints.py`.

- [ ] Each probe runs against the installed library first and reports the defining class of each method, the parameters and their order. Every `RULE` line in a catalog quotes a line of its probe. `measured` has the version the probe ran on.
- [ ] Methods. Kafka send: `produce`; `send`, `send_and_wait`. Kafka read: `subscribe(topics)`, and the consumer's constructor for aiokafka and kafka-python. SQS client: `send_message`, `send_message_batch`, `receive_message` by `QueueUrl`. SQS queue object: `send_message`, `send_messages`, `receive_messages`, from `Queue(url)` and `get_queue_by_name(QueueName=...)`. The probe may add a method of the same role; the PR text names it.
- [ ] For each method, one test for the row (direction, path, handler, resolution), and one for a class of the project with the same method name: no row.
- [ ] A subscribe with a pattern gives one `unresolved` row, as Java's `subscribe(Pattern)`.
- [ ] The 12 services: at least 23 of the 28 calls, at least the 5 named calls of the trial, 0 wrong.
- [ ] **PR 2** after "the projects".

# Part 3: a value that something holds (branch `feat/python-argument-shapes`, from main after PR 2)

**Tasks for design §4a come first in this part.** They are written after the cause of azul's 3 calls and inventory's last one is known. Tasks 9 to 11 stay.

Stop rule: each of these tasks starts with a small program that shows the cause. If the rule as written in the design does not suffice, the task stops and goes to the user.

### Task 9: `Reader(*names)` (item 6)

**Files:** `resolve/engines/single_call/{engine,destination}.py`; test `tests/application/test_single_call_words.py`.

- [ ] Failing tests: `*names` of a list written in the method, held in a field, given by two callers: one row for each member. `Reader("a", *names)`: `a` and each member. A list that is not known: one `unresolved` row beside `a`.
- [ ] The value of a `*` argument is read as `subscribe(names)` is read (Task 7). No second reader.

### Task 10: a type test decided on each caller's path (item 7, D5)

**Files:** `resolve/values/{decided,type_tests}.py`; test `tests/application/test_values.py`; doc `docs/value-reading-scenarios.md` (R2 row, `isinstance`).

**Cause (read in the code):** `Decided.tested` decides a guard only by its value's truth (`WHEN`); a guard with `classes` is always kept as not decided.

- [ ] Failing tests on `if isinstance(name, str): name = [name]`: a caller with a text gives that text, a caller with a list gives its members, and neither gives the other's; `not isinstance(...)`; `isinstance(name, (list, tuple))`; a subclass of the tested class is of the class.
- [ ] Decided only where the walk gives the value one answer on the path and its class is known: a written text, number, truth value, `None`, list, or an object whose class is made in the code. A type that is only written (`name: str | list[str]`) decides nothing.
- [ ] `test_a_type_test_on_a_value_not_known_stays_not_decided`: the row keeps its condition.
- [ ] The class relation is `Overloads.is_a`, which `TypeTests` uses. JVM rows do not change: its facts give no such test.

### Task 11: `self.q = self.q or make()` (item 8)

**Files:** `resolve/values/merges.py`; test `tests/application/test_values.py`.

- [ ] Failing tests: the field gives what `make()` gives, with no second row; the same for a class attribute and for `if self.q is None: self.q = make()`; `self.q = self.r or make()` keeps both.
- [ ] An arm is left out only where it reads the very name the write writes. Any other cycle stays a `cycle`.
- [ ] The same role on JVM facts: `if (q == null) q = make()`.
- [ ] **PR 3** after "the projects".

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role"); the design's own check has the rule table.

- Looked up: "A map or dict as a value source, a lookup by key → RULED 2026-11-23: not supported": replaced by the user on 2026-12-28 (design §4a, D7), for Java and Python together, with one reader.
- Looked up: "Overloads that return different types give none": kept, but where the argument's value chooses one (Task 2). The role is a Java overload chosen by its argument types.
- Looked up: "`${KEY}` placeholder, environment read → `${KEY}`": reused for a channel (Task 5).
- Looked up: "A type test (`isinstance`) → Branches: `guards[].classes`": reused (Task 10).
- New for the user, all approved 2026-12-28: `literals` (D1), `channel_arg: receiver` and `all_strings` (D4), a decided type test (D5), the first value as `partial` (D7).
