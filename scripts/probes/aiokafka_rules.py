"""aiokafka's client rules, measured (the aiokafka catalogs).

Run as `fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/aiokafka_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
No broker is needed: a consumer states what it is subscribed to before it connects.
"""

import asyncio
import inspect
from importlib.metadata import version

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

print("aiokafka", version("aiokafka"))


def rule(text: str) -> None:
    print("RULE:", text)


def defined_on(cls: type, name: str) -> str:
    owner = next(k for k in cls.__mro__ if name in k.__dict__)
    return f"{owner.__module__}.{owner.__qualname__}"


def params(fn) -> str:
    return ", ".join(inspect.signature(fn).parameters)


# --- Defining symbols ---------------------------------------------------------------------
PRODUCER = "aiokafka.producer.producer.AIOKafkaProducer"
CONSUMER = "aiokafka.consumer.consumer.AIOKafkaConsumer"
for method in ("send", "send_and_wait", "send_batch"):
    assert defined_on(AIOKafkaProducer, method) == PRODUCER
for method in ("__init__", "subscribe"):
    assert defined_on(AIOKafkaConsumer, method) == CONSUMER
rule(
    f"Defining symbols: send, send_and_wait and send_batch on {PRODUCER}; __init__ and subscribe "
    f"on {CONSUMER}"
)

# --- Parameter names and positions ----------------------------------------------------------
sent = "self, topic, value, key, partition, timestamp_ms, headers"
assert params(AIOKafkaProducer.send) == params(AIOKafkaProducer.send_and_wait) == sent
rule(f"Parameters: send({sent}); send_and_wait takes the same")
assert params(AIOKafkaProducer.send_batch) == "self, batch, topic, partition"
rule("Parameters: send_batch(self, batch, topic, *, partition)")
assert params(AIOKafkaConsumer.subscribe) == "self, topics, pattern, listener"
rule("Parameters: subscribe(self, topics, pattern, listener)")
built = inspect.signature(AIOKafkaConsumer.__init__).parameters
assert built["topics"].kind is inspect.Parameter.VAR_POSITIONAL
assert all(
    one.kind is inspect.Parameter.KEYWORD_ONLY
    for name, one in built.items()
    if name not in ("self", "topics")
)
rule(
    "AIOKafkaConsumer(*topics, ...): every positional argument is a topic, every setting a keyword"
)


async def subscribed() -> None:
    consumer = AIOKafkaConsumer("orders", "audit")
    assert consumer.subscription() == {"orders", "audit"}
    rule('AIOKafkaConsumer("orders", "audit") is subscribed to both topics with no further call')
    empty = AIOKafkaConsumer(group_id="g")
    assert not empty.subscription()
    rule("AIOKafkaConsumer(group_id=...) is subscribed to nothing")
    empty.subscribe(["orders"])
    assert empty.subscription() == {"orders"}
    named = AIOKafkaConsumer()
    named.subscribe(topics=("audit",))
    assert named.subscription() == {"audit"}
    rule("subscribe(topics) reads each member of the list or tuple as a topic")


asyncio.run(subscribed())
print("OK")
