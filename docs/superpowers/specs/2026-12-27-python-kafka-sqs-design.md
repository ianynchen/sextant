# Python: messages sent and received through a client object (Kafka, SQS)

Date: 2026-12-28. State: APPROVED by the user on 2026-12-28, with D1 to D6. The trial of
approach A (approved 2026-12-27) was throwaway; nothing of it is product code.

## 1. Goal

A Python service that sends to or reads from a Kafka topic or an SQS queue shows each such call
as a row, with the topic or queue name wherever the code or its configuration states it.

Not in this item: `aiobotocore`, `faust`, AMQP, Dramatiq/RQ, SNS.

## 2. What the trial showed

The trial ran on 12 real services: arroyo, azul, consoleme, eda, inventory, kafkautils, karapace,
mailer, repokid, streamalert, vulnerability, zentral. The calls were counted by reading the
source. Only calls on the library's own objects count, not calls on a service's own wrapper.

| | calls |
|---|---|
| in the source | 28 |
| found | 23 |
| found, with a name | 5, which give 10 names |
| found, no name | 18 |
| missed | 5 |
| wrong rows or wrong names | 0 |

Main finds none of them: it has no catalog for these libraries.

**The 5 missed calls.** Four are in consoleme: the client comes from `cloudaux`, which was not
installed in the trial, so nothing states its type. One is in eda: `aiobotocore`, whose installed
code writes no type for the client.

**The 18 calls with no name.** §4 gives the name for one of them, vulnerability's reader. For the
others the name is an argument of a published library function, comes from a file or a request at
run time, or goes through a construct Sextant does not follow today (a value cached by a
decorator, an item of a framework's `config` dict). They stay `unresolved`.

Three small-program shapes still fail in the trial: §4 items 6, 7 and 8. They are designed here and
not proven.

## 3. Approaches

- **A. General rules, then catalogs (picked for the trial).** Each missed shape is a rule that
  holds for any library. The catalogs hold only names: which class, which method, which argument.
- **B. One reader per library.** Quicker for the first library. Every library release can break
  it, and Java's rules would exist twice. Rejected: it is what the user ruled against.
- **C. Catalogs only.** No engine change. It finds Kafka calls, and finds SQS calls only where the
  code writes the client's type, because `boto3.client("sqs")` states its type through the value
  `"sqs"`. It also gives no name that comes from the environment.

## 4. The rules

Each has a role that Java already has. "Trial" says whether a program proved it.

| # | Shape | Role in Java or Kotlin | Rule | Trial |
|---|---|---|---|---|
| 1 | `boto3.client("sqs")`: the text chooses the type | an overload chosen by its argument types | the type facts keep the values of `Literal[...]`; the walk reads the argument; the overload that takes the value is the call's | proven |
| 2 | a topic from `os.environ` | `@Value("${orders.topic}")` on the topic field | the name is `${ORDERS_TOPIC}`, as an address and a listener's topic are already | proven |
| 3 | `queue.send_message()`: the queue object holds its address | a JMS `Queue` made by `createQueue("orders")` | `channel_via` read on the receiver as well as on an argument | proven |
| 4 | `super().subscribe(t)` in `class Own(Mixin, Consumer)` | `super.subscribe(t)`, which has one parent | the engine asks `Dispatch.next_owners`, which the call graph already uses | proven |
| 5 | `Consumer("a", "b")`: each argument is a topic | varargs `subscribe("a", "b")` | `all_strings` on `channel_arg`: one row for each | proven |
| 6 | `Consumer(*topics)` | an array given to varargs | each member of the list is one argument, as `subscribe(topics)` reads it | not proven |
| 7 | `if isinstance(topic, str): topic = [topic]` | Kotlin `if (topic is String)` | the test is decided on each caller's path where the value's class is known | not proven |
| 8 | `self.q = self.q or make()` | `if (q == null) q = make()` | the arm that reads the name itself adds no value; the other arm does | not proven |

If 6, 7 or 8 needs more than the rule above, it goes back to the user before it is built.

**Catalogs**, all with words that exist, plus items 3 and 5: `confluent-kafka`, `aiokafka`
(producer, consumer), `kafka-python` (producer, consumer), `boto3` SQS (client, queue object).
Each gets a probe against the installed library, as every catalog has. The trial's `measured`
entries are placeholders.

**The rows**
- A send is outbound. A `subscribe`, a consumer built with topics, and a receive are inbound; the
  handler is the method that makes the call, as a Pub/Sub `pull` is.
- An SQS row's path is the queue URL or the queue name, as the code gives it.
- A consumer built with no topic is no row. Its `subscribe` is.

**Cost.** Resolve on azul: 79.3 s on main, 89.8 s in the trial (+13 %, one run each). Part 1 must
bring this down or explain it: a call's argument is walked only where the overloads differ on it.
Home Assistant, the largest project, is measured before each commit that changes what is read.

**A fault the trial found.** A type package that asks for its own provider looped until the
recursion limit, on zentral. The product version has a test for it.

## 5. Decisions (approved 2026-12-28 as proposed)

- **D1. A new fact key, `literals`, on a written type**: the values a `Literal[...]` lists. Nothing
  in the facts holds them today, and item 1 needs them. The schema number goes up, so projects are
  scanned again once.
- **D2. Ship the type files of boto3's SQS part** (types-boto3, MIT, 904 KB, with its license).
  boto3 itself writes no types. Without them SQS works only in projects that install a type
  package.
- **D3. Publish `${ORDERS_TOPIC}` as a resolved name** (item 2). Today a Python test pins the
  opposite for Pub/Sub. Java already does it, so I propose to change the test.
- **D4. Two existing words in a new place**: `channel_arg: receiver` (item 3) and
  `channel_arg: all_strings` (item 5). A producer entry of `channel_via` may also name its argument
  by keyword. No new word.
- **D5. Decide an `isinstance` test** (item 7). The ruling R2 of 2026-11-25 lists it as not decided.
  It would be decided only where the value's class is known on the path.
- **D6. Names in a configuration file that the code loads itself.** repokid and mailer read the
  queue name this way: `CONFIG["dispatcher"]["to_rr_queue"]`, where `CONFIG` is `json.load(f)`. The
  file is not in the repository. By the rule for a value that leaves the repository, the name
  would be its key, `${dispatcher.to_rr_queue}`, as `${orders.topic}` of `application.yml` is.
  But the ruling of 2026-11-23 does not support a lookup by key in a dict. I propose to keep that
  ruling for dicts in code, to allow the lookup for a loaded file only, and to give it its own
  design after part 3: it serves every address, not only queues.

## 6. Parts

1. Items 1 and 4, and D2. They improve every call, not only messages.
2. Items 2, 3 and 5, and the catalogs.
3. Items 6, 7 and 8.

Each part is its own PR: failing tests first, with invented class names for the rules, and the same
role tested on the JVM where it exists there; then the 12 services and the pinned projects
against main.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role").

| Rule | How the design follows it |
|---|---|
| Correlate across languages first | §4 names the Java or Kotlin role of each item |
| Same facts, same reader | items 2 to 8 use the readers Java uses; item 1 completes the facts they read |
| No specific solutions | library names are only in catalogs |
| Tell the truth | an unread name stays `unresolved`; no wrong row in the trial |
| Research first | §2, on 12 services |
| No new concept without the user | §5 |
| Optimize early | §4, Cost |
