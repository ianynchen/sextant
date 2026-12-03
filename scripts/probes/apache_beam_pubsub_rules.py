"""Apache Beam's Pub/Sub transform rules, measured (the Beam Pub/Sub catalog).

Run as `fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/apache_beam_pubsub_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
No pipeline runs and there is no network: the rules read the classes and their constructors.
"""

import inspect
import logging
from importlib.metadata import version

logging.disable(logging.CRITICAL)  # Beam warns about optional libraries on import

import apache_beam as beam
from apache_beam.io.gcp import pubsub

print("apache-beam", version("apache-beam"))


def rule(text: str) -> None:
    print("RULE:", text)


def params(fn) -> str:
    return ", ".join(inspect.signature(fn).parameters)


# --- Defining symbols ---------------------------------------------------------------------
assert beam.io.ReadFromPubSub is pubsub.ReadFromPubSub
assert beam.io.WriteToPubSub is pubsub.WriteToPubSub
assert beam.io.gcp.pubsub.ReadFromPubSub is pubsub.ReadFromPubSub
assert pubsub.ReadFromPubSub.__module__ == "apache_beam.io.gcp.pubsub"
assert pubsub.WriteToPubSub.__module__ == "apache_beam.io.gcp.pubsub"
rule(
    "Defining symbols: ReadFromPubSub and WriteToPubSub are classes of apache_beam.io.gcp.pubsub; "
    "beam.io.ReadFromPubSub and beam.io.WriteToPubSub are the same objects"
)

# --- Parameter names and positions ----------------------------------------------------------
read = params(pubsub.ReadFromPubSub.__init__)
write = params(pubsub.WriteToPubSub.__init__)
assert read == "self, topic, subscription, id_label, with_attributes, timestamp_attribute", read
assert write == (
    "self, topic, with_attributes, id_label, timestamp_attribute, publish_with_ordering_key"
), write
rule(f"Parameters: ReadFromPubSub({read})")
rule(f"Parameters: WriteToPubSub({write})")

# --- One of topic and subscription ----------------------------------------------------------
TOPIC = "projects/my-project/topics/orders"
SUBSCRIPTION = "projects/my-project/subscriptions/orders-sub"
pubsub.ReadFromPubSub(TOPIC)
pubsub.ReadFromPubSub(subscription=SUBSCRIPTION)
pubsub.ReadFromPubSub(topic=TOPIC)
for kwargs in ({}, {"topic": TOPIC, "subscription": SUBSCRIPTION}):
    try:
        pubsub.ReadFromPubSub(**kwargs)
        raise AssertionError("accepted")
    except ValueError as error:
        assert "topic" in str(error) and "subscription" in str(error), error
        message = str(error)
    rule(f"ReadFromPubSub({', '.join(kwargs) or 'neither'}) raises ValueError: {message}")
assert pubsub.ReadFromPubSub(TOPIC)._source.topic_name == "orders"
rule(
    "ReadFromPubSub(topic) takes the topic at position 0, ReadFromPubSub(subscription=s) the subscription by keyword"
)

# --- Full names -----------------------------------------------------------------------------
for build in (
    lambda: pubsub.ReadFromPubSub("t"),
    lambda: pubsub.ReadFromPubSub(subscription="s"),
    lambda: pubsub.WriteToPubSub("t"),
):
    try:
        build()
        raise AssertionError("accepted")
    except ValueError as error:
        message = str(error)
    rule(f"a short name raises ValueError at construction: {message}")
pubsub.WriteToPubSub(TOPIC)
rule("the full form projects/<p>/topics/<t> and projects/<p>/subscriptions/<s> is accepted")
print("OK")
