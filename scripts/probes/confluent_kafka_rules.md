# confluent-kafka client rules

Measured by `confluent_kafka_rules.py`, run as
`fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/confluent_kafka_rules.py`.
Every rule below is an `assert` in the script. The last two rules run against librdkafka's own mock cluster
(`test.mock.num.brokers`), inside the probe's process: no broker and no network is needed.

**Version scope.** confluent-kafka 2.16.2, pinned in the fixture's `uv.lock`. The running process prints
the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
confluent-kafka 2.16.2
RULE: Defining symbols: produce and produce_batch on confluent_kafka.cimpl.Producer; subscribe on confluent_kafka.cimpl.Consumer, which DeserializingConsumer inherits (the C module names itself `cimpl`, and is imported as confluent_kafka.cimpl)
RULE: Defining symbols: SerializingProducer defines its own produce on confluent_kafka.serializing_producer.SerializingProducer; the async clients define theirs on confluent_kafka.aio.producer._AIOProducer.AIOProducer (produce) and confluent_kafka.aio._AIOConsumer.AIOConsumer (subscribe)
RULE: Parameters: produce(self, topic, ...) on SerializingProducer and AIOProducer
RULE: produce("orders", ...) and produce(topic="audit", ...) deliver to the topic they name
RULE: subscribe(["orders"]) and subscribe(topics=["batch"]) read the topics they list; produce_batch("batch", messages) sent the message the second one read
OK
```

## Observations

| Check | 2.16.2 |
|---|---|
| Assertions in `scripts/probes/confluent_kafka_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 5 |

The `2.16.2` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-kafka-sqs/.venv`), not the version the
fixture's `pyproject.toml` asked for.
