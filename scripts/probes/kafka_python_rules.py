"""kafka-python's client rules, measured (the kafka-python catalogs).

Run as `fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/kafka_python_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
No broker is needed: `api_version` stops the client from asking one.
"""

import inspect
from importlib.metadata import version

from kafka import KafkaConsumer, KafkaProducer

print("kafka-python", version("kafka-python"))


def rule(text: str) -> None:
    print("RULE:", text)


def defined_on(cls: type, name: str) -> str:
    owner = next(k for k in cls.__mro__ if name in k.__dict__)
    return f"{owner.__module__}.{owner.__qualname__}"


def params(fn) -> str:
    return ", ".join(inspect.signature(fn).parameters)


# --- Defining symbols ---------------------------------------------------------------------
PRODUCER, CONSUMER = "kafka.producer.kafka.KafkaProducer", "kafka.consumer.group.KafkaConsumer"
assert defined_on(KafkaProducer, "send") == PRODUCER
for method in ("__init__", "subscribe"):
    assert defined_on(KafkaConsumer, method) == CONSUMER
rule(f"Defining symbols: send on {PRODUCER}; __init__ and subscribe on {CONSUMER}")

# --- Parameter names and positions ----------------------------------------------------------
sent = "self, topic, value, key, headers, partition, timestamp_ms"
assert params(KafkaProducer.send) == sent, params(KafkaProducer.send)
rule(f"Parameters: send({sent})")
assert params(KafkaConsumer.subscribe) == "self, topics, pattern, listener"
rule("Parameters: subscribe(self, topics, pattern, listener)")
built = inspect.signature(KafkaConsumer.__init__).parameters
assert built["topics"].kind is inspect.Parameter.VAR_POSITIONAL
assert built["configs"].kind is inspect.Parameter.VAR_KEYWORD
rule(
    "KafkaConsumer(*topics, **configs): every positional argument is a topic, every setting a keyword"
)

SETTINGS = {"api_version": (2, 6), "bootstrap_servers": "127.0.0.1:1"}
consumer = KafkaConsumer("orders", "audit", **SETTINGS)
assert consumer.subscription() == {"orders", "audit"}
rule('KafkaConsumer("orders", "audit") is subscribed to both topics with no further call')
empty = KafkaConsumer(**SETTINGS)
assert not empty.subscription()
rule("KafkaConsumer(**settings) is subscribed to nothing")
empty.subscribe(["orders"])
assert empty.subscription() == {"orders"}
empty.unsubscribe()
empty.subscribe(topics=("audit",))
assert empty.subscription() == {"audit"}
rule("subscribe(topics) reads each member of the list or tuple as a topic")
print("OK")
