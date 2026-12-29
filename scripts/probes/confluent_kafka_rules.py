"""confluent-kafka's client rules, measured (the confluent-kafka catalog).

Run as `fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/confluent_kafka_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
The broker is librdkafka's own mock cluster (`test.mock.num.brokers`), inside this process.
"""

import inspect
from importlib.metadata import version

import confluent_kafka as ck
from confluent_kafka.aio import AIOConsumer, AIOProducer

print("confluent-kafka", version("confluent-kafka"))


def rule(text: str) -> None:
    print("RULE:", text)


def defined_on(cls: type, name: str) -> str:
    owner = next(k for k in cls.__mro__ if name in k.__dict__)
    return f"{owner.__module__}.{owner.__qualname__}"


def params(fn) -> str:
    return ", ".join(inspect.signature(fn).parameters)


# --- Defining symbols ---------------------------------------------------------------------
assert defined_on(ck.Producer, "produce") == "cimpl.Producer"
assert defined_on(ck.Producer, "produce_batch") == "cimpl.Producer"
assert defined_on(ck.Consumer, "subscribe") == "cimpl.Consumer"
assert defined_on(ck.DeserializingConsumer, "subscribe") == "cimpl.Consumer"
assert ck.Producer is ck.cimpl.Producer and ck.Consumer is ck.cimpl.Consumer
rule(
    "Defining symbols: produce and produce_batch on confluent_kafka.cimpl.Producer; subscribe on "
    "confluent_kafka.cimpl.Consumer, which DeserializingConsumer inherits (the C module names "
    "itself `cimpl`, and is imported as confluent_kafka.cimpl)"
)
SERIALIZING = "confluent_kafka.serializing_producer.SerializingProducer"
assert defined_on(ck.SerializingProducer, "produce") == SERIALIZING
assert defined_on(AIOProducer, "produce") == "confluent_kafka.aio.producer._AIOProducer.AIOProducer"
assert defined_on(AIOConsumer, "subscribe") == "confluent_kafka.aio._AIOConsumer.AIOConsumer"
rule(
    f"Defining symbols: SerializingProducer defines its own produce on {SERIALIZING}; the async "
    "clients define theirs on confluent_kafka.aio.producer._AIOProducer.AIOProducer (produce) and "
    "confluent_kafka.aio._AIOConsumer.AIOConsumer (subscribe)"
)

# --- Parameter names and positions ----------------------------------------------------------
sent = params(ck.SerializingProducer.produce)
assert sent == "self, topic, key, value, partition, on_delivery, timestamp, headers", sent
sent = params(AIOProducer.produce)
assert sent == "self, topic, value, key, args, kwargs", sent
rule("Parameters: produce(self, topic, ...) on SerializingProducer and AIOProducer")

# --- Against the mock cluster ----------------------------------------------------------------
producer = ck.Producer({"test.mock.num.brokers": 1})
[broker] = producer.list_topics(timeout=10).brokers.values()
servers = f"{broker.host}:{broker.port}"
delivered: list[str] = []
producer.produce(
    "orders", b"1", on_delivery=lambda error, message: delivered.append(message.topic())
)
producer.produce(topic="audit", value=b"2", on_delivery=lambda e, m: delivered.append(m.topic()))
producer.produce_batch("batch", [{"value": b"3"}])
assert producer.flush(20) == 0
assert sorted(delivered) == ["audit", "orders"], delivered
rule('produce("orders", ...) and produce(topic="audit", ...) deliver to the topic they name')


def names(consumer: ck.Consumer) -> list[str]:
    message = consumer.poll(30)
    assert message is not None and message.error() is None, message
    return [message.topic()]


def reader(group: str) -> ck.Consumer:
    return ck.Consumer(
        {"bootstrap.servers": servers, "group.id": group, "auto.offset.reset": "earliest"}
    )


by_place, by_name = reader("g1"), reader("g2")
by_place.subscribe(["orders"])
by_name.subscribe(topics=["batch"])
assert names(by_place) == ["orders"] and names(by_name) == ["batch"]
rule(
    'subscribe(["orders"]) and subscribe(topics=["batch"]) read the topics they list; '
    'produce_batch("batch", messages) sent the message the second one read'
)
by_place.close()
by_name.close()
print("OK")
