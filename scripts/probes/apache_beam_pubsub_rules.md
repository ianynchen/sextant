# Apache Beam Pub/Sub transform rules

Measured by `apache_beam_pubsub_rules.py`, run as
`fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/apache_beam_pubsub_rules.py`.
Every rule below is an `assert` in the script. The rules read the classes and construct the
transforms; no pipeline runs and there is no network.

**Version scope.** apache-beam 2.78.0, pinned in the fixture's `uv.lock`. The running process
prints the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
apache-beam 2.78.0
RULE: Defining symbols: ReadFromPubSub and WriteToPubSub are classes of apache_beam.io.gcp.pubsub; beam.io.ReadFromPubSub and beam.io.WriteToPubSub are the same objects
RULE: Parameters: ReadFromPubSub(self, topic, subscription, id_label, with_attributes, timestamp_attribute)
RULE: Parameters: WriteToPubSub(self, topic, with_attributes, id_label, timestamp_attribute, publish_with_ordering_key)
RULE: ReadFromPubSub(neither) raises ValueError: Either a topic or subscription must be provided.
RULE: ReadFromPubSub(topic, subscription) raises ValueError: Only one of topic or subscription should be provided.
RULE: ReadFromPubSub(topic) takes the topic at position 0, ReadFromPubSub(subscription=s) the subscription by keyword
RULE: a short name raises ValueError at construction: PubSub topic must be in the form "projects/<project>/topics/<topic>" (got 't').
RULE: a short name raises ValueError at construction: PubSub subscription must be in the form "projects/<project>/subscriptions/<subscription>" (got 's').
RULE: a short name raises ValueError at construction: PubSub topic must be in the form "projects/<project>/topics/<topic>" (got 't').
RULE: the full form projects/<p>/topics/<t> and projects/<p>/subscriptions/<s> is accepted
OK
```

## Observations

| Check | 2.78.0 |
|---|---|
| Assertions in `scripts/probes/apache_beam_pubsub_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 10 |

The `2.78.0` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-pubsub/.venv`), not the version the
fixture's `pyproject.toml` asked for.
