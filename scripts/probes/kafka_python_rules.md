# kafka-python client rules

Measured by `kafka_python_rules.py`, run as
`fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/kafka_python_rules.py`.
Every rule below is an `assert` in the script. No broker is needed: a consumer states what it is subscribed to
before it connects.

**Version scope.** kafka-python 3.0.13, pinned in the fixture's `uv.lock`. The running process prints
the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
kafka-python 3.0.13
RULE: Defining symbols: send on kafka.producer.kafka.KafkaProducer; __init__ and subscribe on kafka.consumer.group.KafkaConsumer
RULE: Parameters: send(self, topic, value, key, headers, partition, timestamp_ms)
RULE: Parameters: subscribe(self, topics, pattern, listener)
RULE: KafkaConsumer(*topics, **configs): every positional argument is a topic, every setting a keyword
RULE: KafkaConsumer("orders", "audit") is subscribed to both topics with no further call
RULE: KafkaConsumer(**settings) is subscribed to nothing
RULE: subscribe(topics) reads each member of the list or tuple as a topic
OK
```

## Observations

| Check | 3.0.13 |
|---|---|
| Assertions in `scripts/probes/kafka_python_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 7 |

The `3.0.13` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-kafka-sqs/.venv`), not the version the
fixture's `pyproject.toml` asked for.
