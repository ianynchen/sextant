# aiokafka client rules

Measured by `aiokafka_rules.py`, run as
`fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/aiokafka_rules.py`.
Every rule below is an `assert` in the script. No broker is needed: a consumer states what it is subscribed to
before it connects.

**Version scope.** aiokafka 0.15.0, pinned in the fixture's `uv.lock`. The running process prints
the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
aiokafka 0.15.0
RULE: Defining symbols: send, send_and_wait and send_batch on aiokafka.producer.producer.AIOKafkaProducer; __init__ and subscribe on aiokafka.consumer.consumer.AIOKafkaConsumer
RULE: Parameters: send(self, topic, value, key, partition, timestamp_ms, headers); send_and_wait takes the same
RULE: Parameters: send_batch(self, batch, topic, *, partition)
RULE: Parameters: subscribe(self, topics, pattern, listener)
RULE: AIOKafkaConsumer(*topics, ...): every positional argument is a topic, every setting a keyword
RULE: AIOKafkaConsumer("orders", "audit") is subscribed to both topics with no further call
RULE: AIOKafkaConsumer(group_id=...) is subscribed to nothing
RULE: subscribe(topics) reads each member of the list or tuple as a topic
OK
```

## Observations

| Check | 0.15.0 |
|---|---|
| Assertions in `scripts/probes/aiokafka_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 8 |

The `0.15.0` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-kafka-sqs/.venv`), not the version the
fixture's `pyproject.toml` asked for.
