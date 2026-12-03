# Python Google Cloud Pub/Sub: the client library and Apache Beam

Date: 2026-12-02. State: approved by the user, 2026-12-02, with §5 option A.

## 1. Why

The Python messaging plan (ruled 2026-12-02) starts with Pub/Sub; Celery, Kafka, SQS, AMQP,
Dramatiq and RQ follow. Today a Python program that sends or receives a Pub/Sub message gives
no row: the system graph does not show the topic, the sender or the function that handles the
message. This design gives one row for each send and each receive, with the topic or
subscription name where the code holds it, and the true handler.

## 2. Rulings that bind this design

- **Scope (user, 2026-12-02):** the `google-cloud-pubsub` client (`publish`, `subscribe`,
  `pull`) and Apache Beam's `ReadFromPubSub` and `WriteToPubSub`. Kombu (Celery's transport)
  goes with the Celery item and the AMQP item; it is one API for every broker, and the
  connection address selects the broker. Cloud Functions that Pub/Sub starts have no call in
  Python (the topic is in the deploy files); not in this item.
- **The handler is the function that runs for each message (user, 2026-12-02):** "follow the
  call and generate the truth". For `subscriber.subscribe(path, callback=handle)` the handler
  is `handle`, not the method that calls `subscribe`.
- **No new word, catalog form or concept** unless the existing ones cannot do it, with the
  reason stated (user, 2026-12-02). §5 lists the one point that needs the user.
- **Tell the truth, follow the code** (2026-11-02): a wrong `resolved` row is a lie.
- **No model of a library method** (rule 4, OI-143): `topic_path`'s body is not modelled.
- **A call inside library code is the library's row** (R9, 2026-11-25), published only when
  the project names the library in `extract_libraries`. Unchanged.

## 3. What was measured

### 3a. The client library (google-cloud-pubsub 2.44.0, source read)

| Call | Defined in | Arguments |
|---|---|---|
| `publish` | `google/cloud/pubsub_v1/publisher/client.py:285`, class `Client` | `topic, data, ordering_key="", retry, timeout, **attrs` |
| `subscribe` | `google/cloud/pubsub_v1/subscriber/client.py:170`, class `Client` | `subscription, callback, flow_control, scheduler, use_legacy_flow_control, await_callbacks_on_shutdown` |
| `pull` | `google/pubsub_v1/services/subscriber/client.py:1581`, class `SubscriberClient` (the generated client; `subscriber.client.Client` extends it) | `request=None, *, subscription=None, return_immediately, max_messages, retry, timeout, metadata` |
| `topic_path`, `subscription_path` | static methods of the generated `PublisherClient` and `SubscriberClient` | `(project, topic)` → `"projects/{project}/topics/{topic}".format(...)` |

`pubsub_v1.PublisherClient` and `pubsub_v1.SubscriberClient` are subclasses declared in
`google/cloud/pubsub_v1/__init__.py:21,25`. So a program's receiver is a subclass, and
`publish`, `subscribe` and `pull` are inherited methods.

### 3b. Apache Beam (master, source read)

- `ReadFromPubSub(topic=None, subscription=None, id_label=None, with_attributes=False,
  timestamp_attribute=None)`: exactly one of `topic` (position 0) and `subscription`
  (position 1).
- `WriteToPubSub(topic, with_attributes=False, id_label=None, timestamp_attribute=None,
  publish_with_ordering_key=False)`.
- The names must be the full form, `projects/<p>/topics/<t>` or
  `projects/<p>/subscriptions/<s>`; another form raises `ValueError` at construction
  (`parse_topic`, `apache_beam/io/gcp/pubsub.py:486`).
- Inside Beam, the write ends in the same `PublisherClient.publish` (`pubsub.py:688`), and
  the direct runner's read in the same `pull` (`runners/direct/transform_evaluator.py:747`).
  On Dataflow in streaming mode the runner replaces that code with its own sink
  (`runners/dataflow/ptransform_overrides.py:26`). The catalog reads the program's call, as
  the Flask catalog reads `route`, so neither fact changes a row.

### 3c. Use (GitHub code search, 2026-12-02, approximate)

`PublisherClient` 12,576 files; `SubscriberClient` 8,064; `ReadFromPubSub` 2,238;
Celery or kombu on Pub/Sub (`"gcpubsub://"`) 309. Cloud Functions triggers: `--trigger-topic`
5,920, Terraform `event_trigger` with `pubsub_topic` 1,138.

### 3d. Real projects and the forms they write

| Project | Forms |
|---|---|
| Zentral (Django, 894 stars) | `subscriber_client.subscribe(self.subscription_path, self.callback)` (positional, a bound method); `pubsub_v1.SubscriberClient.subscription_path(...)` on the class; `client.pull(request={"subscription": ...})`; `publisher_client.publish(topic, message, **attributes)`; topics from configuration |
| Antenna (Mozilla) | `self.publisher = PublisherClient(...)`; `self.topic_path = self.publisher.topic_path(self.project_id, self.topic_name)`; `publish(self.topic_path, data)`; names from configuration |
| Socorro (Mozilla) | `self.subscriber.pull(subscription=subscription_path, ...)`; publisher in a field |
| Tecken (Mozilla) | `with pubsub_v1.SubscriberClient() as subscriber:` then `subscription_path(...)` and `subscribe(path, callback=callback)` |
| Timesketch (Google) | local `SubscriberClient()`, `subscribe(path, callback=callback)`, names from command-line arguments |
| Home Assistant (pinned) | local publisher, `topic_path(project_id, topic_name)` from user configuration |
| Saleor | `client.publish(...)`, the topic from a webhook address in the database |
| clean-chat (Google, Beam) | `beam.io.ReadFromPubSub(topic)` positional; `beam.io.WriteToPubSub(known_args.x)`; client publishers |
| rag-playground (Google, Beam) | `ReadFromPubSub(subscription=...)`, `WriteToPubSub(...)`, a client publisher |
| radio-transcription (Beam) | `ReadFromPubSub`; a client publisher held in a field |

In most of them the names come from configuration, arguments or the database. Such rows are
`unresolved` with the reason the walk gives, or name the configuration key where the walk
reaches one ("trace the value to its source").

### 3e. The engine today (a throwaway trial, then the code; the trial is deleted)

A trial catalog with `channel_arg` and `channel_via` found all seven call forms of §3d
(literal, local, `with`, field, class-level static call, `pull` with a keyword). The names
behind `topic_path(...)` and `subscription_path(...)` were not read, for one cause:

- The call match accepts a call made through a subclass that inherits the method
  (`Dispatch.heirs`), and a call on a receiver with no written type takes the owner the
  receiver binding gives (`bound_positions`): `engines/single_call.py:467-506`;
  `shapes/chains.py:610` and `engines/fluent.py:2806` do the same.
- The value walk finds the producer of a value by the EXACT owner the facts write:
  `values.py:6855`, `row["owner"] != owner`. The facts write the subclass
  (`google/cloud/pubsub_v1/PublisherClient#`), or no owner for a field receiver
  (`self.publisher.topic_path`) and for a call on the class (`PublisherClient.topic_path`),
  whose owners the binding found (`bound_receivers`, `resolved`).

## 4. Design

### 4a. The engine fix: one rule for "this call is that method"

`_identity_matches` (`values.py:6824`) matches a producer call on an entry's `owner` with
the rule the call match uses: the call's owner, or the owner the receiver binding gives where
the facts write none, is the entry's owner or one of its `Dispatch.heirs` for the method.
The walk already builds `dispatch_of` (`values.py:1523`), and `bound_receivers` is filled
before any engine runs (`pipeline.py:234-237`; the table is emptied first, so the binding
rounds read nothing stale).

This is a fix of existing code, not a feature of Pub/Sub: every `channel_via`, `url_via` and
value-model `identified_by` entry on an inherited method, or on a field receiver, is read
from now. It needs the full suite and all 16 field pins.

### 4b. The client: two catalogs, existing forms only

**`subscribe` in a `fluent` catalog**, the form of Flask's `add_url_rule`: one root that is
also the terminal, with the handler captured from the call.

```yaml
roots:
  - { owner: google.cloud.pubsub_v1.subscriber.client.Client, method: subscribe,
      captures: { channel: { arg: 0, keyword: subscription },
                  handler: { arg: 1, keyword: callback } },
      channel_via: [{ owner: <the generated SubscriberClient>, method: subscription_path, arg: 1 }] }
terminal: [subscribe]
```

Direction inbound. The handler is followed as a Flask view is (decorators, a bound method,
`functools.partial` where a value model states it).

**`publish` and `pull` in a `single_call` catalog**, the form of `spring-pubsub.yml`:
`publish` outbound with `channel_arg: { arg: 0, keyword: topic }`; `pull` with
`direction: inbound` and `channel_arg: { keyword: subscription }`. The handler of a `pull`
row is the method that calls `pull`, which is true: that method receives the messages. Both
with `channel_via` on `topic_path` / `subscription_path` argument 1, as
`google-pubsub-publisher.yml:37` reads `TopicName.of` argument 1.

One `single_call` catalog holds both, with the two owners as a list (as `aiohttp.yml`
lists two). (Builder's call.)

Why two catalogs: `single_call` has no handler capture, and its inbound handler is the
calling method, which is false for `subscribe`. `fluent` has the handler capture. Putting
`publish` and `pull` in the fluent catalog too is not needed; the single-call form is the
Java precedent for both and is known to work on the forms of §3d.

### 4c. Beam: one `single_call` catalog

The constructors, as `akka-pubsub-subscribe.yml` reads `Subscribe.<init>` with `channel_arg`:

- `WriteToPubSub.<init>`: outbound, `channel_arg: { arg: 0, keyword: topic }`.
- `ReadFromPubSub.<init>`: inbound, the name is `topic` (position 0) or `subscription`
  (position 1), whichever the call writes. **This needs §5.** The handler is the method that
  builds the pipeline (no callback exists; the steps after the read run on the workers).

### 4d. The name of a topic

The names are published as the code writes them. `topic_path("p", "orders")` gives
`orders` (argument 1, the Java precedent); a literal and every Beam name give the full form
`projects/p/topics/orders`. Links match on the exact text (`stitch/links.py:271`), so a
client row and a Beam row of one topic do not link. One form would need the body of
`topic_path` (library code: opt-in only) or a new word that joins two arguments; this
design proposes neither. A send to a topic and a receive from a subscription do not link in
any case: which subscription reads which topic is decided outside these calls
(`create_subscription`, Terraform), as on the JVM.

### 4e. Probes and pins

- Probe (DR-6): `scripts/probes/google_cloud_pubsub_python_rules.py` and `.md`, and
  `apache_beam_pubsub_rules.py` and `.md`: the defining symbols, the argument names and
  positions, the full-form check, and the behaviour of each call where it differs from a
  plain call (for example, `subscribe` starts receiving at once, with no start call as Java's
  `Subscriber.startAsync`; the probe measures this against the Pub/Sub emulator in Docker).
- Field pins: one project per form of §3d that the builder can install. Candidates: Zentral
  (subscribe with a bound method, pull with `request=`), Antenna (field publisher,
  `topic_path` from configuration), Tecken (`with`), clean-chat or rag-playground (Beam).
  Home Assistant (pinned) gains one row.
- Tests the build must run first (builder check, 2026-12-02), each with a failing test before
  the code: the fluent engine follows a nested local `callback` function as the handler
  (Tecken and Timesketch write it); and the cost of the heirs check in §4a, measured on the
  largest pin (home-assistant) before and after.
- The Beam handler is the method that builds the pipeline, as `kafka-streams.yml`'s handler is
  the method that builds the topology (an inbound `single_call` on a dataflow source).

## 5. The one point that needs the user (ruled 2026-12-02: A, the list form)

`ReadFromPubSub` takes `topic` OR `subscription`. A `single_call` row reads one
`channel_arg` position (`shapes/arguments.py:519`). The engine already reads a LIST of
keyword forms for `body_arg`, "the first the call writes" (ruling R11, plan 3;
`single_call.py:2346`, `_body_of`). The proposal: the same list form, read the same way, for
`channel_arg`:

```yaml
- { name: <init>, direction: inbound,
    channel_arg: [{ arg: 0, keyword: topic }, { arg: 1, keyword: subscription }] }
```

No existing form does it: two `<init>` rows are told apart only by arity or JVM descriptor,
and the two Beam calls have the same arity. Without it, a `ReadFromPubSub(subscription=...)`
row has no name (rag-playground's form).

## 6. Goals, non-goals

- Goal: one row per `publish`, `subscribe`, `pull`, `ReadFromPubSub` and `WriteToPubSub`
  call in the pinned projects; zero wrong `resolved` rows; the handler of a `subscribe` row
  is the callback.
- Goal: no new word other than §5, if approved.
- Not in this item: kombu and Celery on Pub/Sub (the Celery item); Cloud Functions; the
  generated client's own `publish(request=..., topic=..., messages=...)`; the async
  generated clients; a name inside `request={...}` (Zentral's `pull`; a lookup by key, ruled
  not supported); `streaming_pull`. Each is a gap with its count in the COVERAGE row.

## 7. Done when

- The probes are written and their RULE lines quoted in the catalogs.
- The pins: every call of §3d gives its row, with the names as §4d says and the handler as
  §4b says; the 16 existing pins lose no row; the counts change only where §4a reads a name
  that was unread before, each such change read and judged true.
- `scripts/check.sh` green; the vocabulary test passes with §5's approval entry and no other.
- COVERAGE Pub/Sub cell for Python, `docs/value-reading-scenarios.md` rows for §4a and §5,
  CHANGELOG.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role" and the value rows), and the
Java catalogs named below.

| Shape | Row of the reference | Mechanism |
|---|---|---|
| A call that sends to a destination | `spring-pubsub.yml` publish; scenarios "value behind a producer call" | `single_call`, `channel_arg`, `channel_via` |
| A function handed to a registration call | Flask `add_url_rule` `handler: { arg, keyword }`; Java `google-pubsub-subscriber.yml` (the receiver is the handler) | `fluent` root and terminal |
| A receive loop | `spring-pubsub.yml` pull | `single_call`, `direction: inbound` |
| A framework object built with its destination | `akka-pubsub-subscribe.yml` `<init>` | `single_call` |
| A destination one of two arguments holds | `body_arg` list form (R11) | §5 |
| A value behind an inherited or field-held producer | the call match's `Dispatch.heirs` and `bound_positions` | §4a |

| Rule | How the design follows it |
|---|---|
| Follow the call, tell the truth | the `subscribe` handler is the callback; names as written; unread names stay `unresolved` |
| One rule, not one parser per method | `topic_path` not modelled; argument 1 by the existing `channel_via` |
| No new concept without the user | §5 only |
| Measured first | §3 |

New concepts proposed: none. One existing form extended to one more capture (§5), for the
user's decision.
