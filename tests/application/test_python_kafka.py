"""Python Kafka: the catalogs `confluent-kafka`, `aiokafka` and `kafka-python`.

Each test writes one program, a function for each form, and runs the real pipeline with the
shipped catalogs (`test_fastapi_routes._resolved`), against the libraries
`fixtures/orders-kafka-sqs` locks. Every expected row is the library's own, measured in
`scripts/probes/confluent_kafka_rules.md`, `aiokafka_rules.md` and `kafka_python_rules.md`.
"""

import pytest
from test_fastapi_routes import _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_LOCKED = {"confluent-kafka": "2.16.2", "aiokafka": "0.15.0", "kafka-python": "3.0.13"}
_IMPORTS = """import os
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from confluent_kafka import Consumer, DeserializingConsumer, Producer, SerializingProducer
from confluent_kafka.aio import AIOConsumer, AIOProducer
from kafka import KafkaConsumer, KafkaProducer
"""


@pytest.fixture(scope="module")
def libraries(orders_kafka_sqs_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-kafka-sqs" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED.items())


def _rows(tmp_path, libraries, functions: dict[str, str], more: str = "") -> dict[str, list]:
    """The Kafka rows of each function: its name to the (direction, path, resolution) of each."""
    body = "".join(f"def {name}():\n    {code}\n" for name, code in functions.items())
    workspace = _resolved(
        tmp_path, libraries, {"main.py": f"{_IMPORTS}{more}{body}"}, locked=_LOCKED
    )
    found: dict[str, list] = {}
    for row in workspace.query("endpoints"):
        if row["protocol"] == "kafka":
            method = str(_bare(row["handler"] or row["caller"])).split("(")[0].split("#")[1]
            found.setdefault(method, []).append((row["direction"], row["path"], row["resolution"]))
    return {name: sorted(rows, key=str) for name, rows in found.items()}


def test_a_send_is_one_outbound_row(tmp_path, libraries):
    sends = {
        "confluent": "Producer({}).produce('orders', b'x')",
        "confluent_by_name": "Producer({}).produce(topic='orders')",
        "confluent_batch": "Producer({}).produce_batch('orders', [])",
        "confluent_serializing": "SerializingProducer({}).produce('orders', value=1)",
        "confluent_async": "AIOProducer({}).produce('orders', b'x')",
        "aiokafka": "AIOKafkaProducer().send('orders', b'x')",
        "aiokafka_wait": "AIOKafkaProducer().send_and_wait(topic='orders')",
        "aiokafka_batch": "AIOKafkaProducer().send_batch(None, 'orders', partition=0)",
        "kafka_python": "KafkaProducer().send('orders', b'x')",
    }
    assert _rows(tmp_path, libraries, sends) == {
        name: [("outbound", "orders", "resolved")] for name in sends
    }


def test_a_subscribe_is_one_inbound_row_for_each_topic(tmp_path, libraries):
    """A consumer made with no topic gives no row of its own. Each function reads topics of its
    own: two catalogs' inbound rows of one topic merge (D02 §5)."""
    made = {
        "confluent": "Consumer({})",
        "confluent_deserializing": "DeserializingConsumer({})",
        "confluent_async": "AIOConsumer({})",
        "aiokafka": "AIOKafkaConsumer(group_id='g')",
        "kafka_python": "KafkaConsumer(group_id='g')",
    }
    reads = {name: f"{new}.subscribe(['{name}', '{name}.dlq'])" for name, new in made.items()}
    reads["by_name"] = "KafkaConsumer().subscribe(topics=('by_name', 'by_name.dlq'))"
    assert _rows(tmp_path, libraries, reads) == {
        name: [("inbound", name, "resolved"), ("inbound", f"{name}.dlq", "resolved")]
        for name in reads
    }


def test_a_subscribe_by_a_pattern_is_one_unresolved_row(tmp_path, libraries):
    """The role of Java's `subscribe(Pattern)`: it reads from topics the call does not name."""
    reads = {
        "aiokafka": "AIOKafkaConsumer(group_id='g').subscribe(pattern='^orders-.*')",
        "kafka_python": "KafkaConsumer(group_id='g').subscribe(pattern='^orders-.*')",
    }
    assert _rows(tmp_path, libraries, reads) == {
        name: [("inbound", None, "unresolved")] for name in reads
    }


def test_a_consumer_made_with_topics_is_one_inbound_row_for_each(tmp_path, libraries):
    reads = {
        "aiokafka": "return AIOKafkaConsumer(AUDIT, os.environ['ORDERS'], group_id='g')",
        "kafka_python": "return KafkaConsumer('stock', os.environ['PRICES'], group_id='g')",
    }
    assert _rows(tmp_path, libraries, reads, "AUDIT = 'audit'\n") == {
        "aiokafka": [("inbound", "${ORDERS}", "resolved"), ("inbound", "audit", "resolved")],
        "kafka_python": [("inbound", "${PRICES}", "resolved"), ("inbound", "stock", "resolved")],
    }


@pytest.mark.declines("aiokafka")
@pytest.mark.declines("aiokafka-consumer")
@pytest.mark.declines("confluent-kafka")
@pytest.mark.declines("kafka-python")
@pytest.mark.declines("kafka-python-consumer")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_class_of_the_project_with_the_same_methods_is_no_row(tmp_path, libraries):
    methods = ("produce", "produce_batch", "send", "send_and_wait", "send_batch", "subscribe")
    own = "class Own:\n    def __init__(self, *topics):\n        self.topics = topics\n" + "".join(
        f"    def {name}(self, *given):\n        return given\n" for name in methods
    )
    calls = {name: f"Own().{name}('orders', 'audit')" for name in methods}
    assert _rows(tmp_path, libraries, calls | {"made": "return Own('orders')"}, own) == {}
