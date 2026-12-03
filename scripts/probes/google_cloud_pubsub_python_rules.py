"""google-cloud-pubsub's client rules, measured (the Pub/Sub client catalog).

Run as `fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/google_cloud_pubsub_python_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
The last rules run against the Pub/Sub emulator: the script starts the official image in Docker
(`gcr.io/google.com/cloudsdktool/google-cloud-cli:emulators`) on port 8085 and removes it at the end.
"""

import inspect
import os
import socket
import subprocess
import time
from importlib.metadata import version

from google.cloud import pubsub_v1
from google.cloud.pubsub_v1 import publisher, subscriber
from google.pubsub_v1.services.publisher import client as generated_publisher
from google.pubsub_v1.services.subscriber import client as generated_subscriber

print("google-cloud-pubsub", version("google-cloud-pubsub"))


def rule(text: str) -> None:
    print("RULE:", text)


def defined_on(cls: type, name: str) -> str:
    owner = next(k for k in cls.__mro__ if name in k.__dict__)
    return f"{owner.__module__}.{owner.__qualname__}"


def params(fn) -> str:
    return ", ".join(inspect.signature(fn).parameters)


# --- Defining symbols ---------------------------------------------------------------------
assert (
    defined_on(pubsub_v1.PublisherClient, "publish")
    == "google.cloud.pubsub_v1.publisher.client.Client"
)
assert (
    defined_on(pubsub_v1.SubscriberClient, "subscribe")
    == "google.cloud.pubsub_v1.subscriber.client.Client"
)
assert (
    defined_on(pubsub_v1.SubscriberClient, "pull")
    == "google.pubsub_v1.services.subscriber.client.SubscriberClient"
)
assert (
    defined_on(pubsub_v1.PublisherClient, "topic_path")
    == "google.pubsub_v1.services.publisher.client.PublisherClient"
)
assert (
    defined_on(pubsub_v1.SubscriberClient, "subscription_path")
    == "google.pubsub_v1.services.subscriber.client.SubscriberClient"
)
assert pubsub_v1.PublisherClient.__bases__ == (publisher.Client,)
assert pubsub_v1.SubscriberClient.__bases__ == (subscriber.Client,)
assert issubclass(publisher.Client, generated_publisher.PublisherClient)
assert issubclass(subscriber.Client, generated_subscriber.SubscriberClient)
assert pubsub_v1.PublisherClient.__module__ == "google.cloud.pubsub_v1"
rule(
    "Defining symbols: publish on google.cloud.pubsub_v1.publisher.client.Client; subscribe on "
    "google.cloud.pubsub_v1.subscriber.client.Client; pull and subscription_path on "
    "google.pubsub_v1.services.subscriber.client.SubscriberClient; topic_path on "
    "google.pubsub_v1.services.publisher.client.PublisherClient; pubsub_v1.PublisherClient and "
    "pubsub_v1.SubscriberClient are subclasses of publisher.Client and subscriber.Client, so the "
    "three calls are inherited methods"
)

# --- Parameter names and positions ----------------------------------------------------------
sig = {
    "publish": params(pubsub_v1.PublisherClient.publish),
    "subscribe": params(pubsub_v1.SubscriberClient.subscribe),
    "pull": params(pubsub_v1.SubscriberClient.pull),
    "topic_path": params(pubsub_v1.PublisherClient.topic_path),
    "subscription_path": params(pubsub_v1.SubscriberClient.subscription_path),
}
assert sig["publish"] == "self, topic, data, ordering_key, retry, timeout, attrs", sig
assert sig["subscribe"] == (
    "self, subscription, callback, flow_control, scheduler, use_legacy_flow_control, "
    "await_callbacks_on_shutdown"
), sig
assert sig["pull"] == (
    "self, request, subscription, return_immediately, max_messages, retry, timeout, metadata"
), sig
assert sig["topic_path"] == "project, topic" and sig["subscription_path"] == "project, subscription"
p = inspect.signature(pubsub_v1.SubscriberClient.pull).parameters
assert p["subscription"].kind is inspect.Parameter.KEYWORD_ONLY
assert p["request"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
assert (
    inspect.signature(pubsub_v1.PublisherClient.publish).parameters["attrs"].kind
    is inspect.Parameter.VAR_KEYWORD
)
for name, text in sig.items():
    rule(f"Parameters: {name}({text})")
rule("pull: request is positional (0); subscription and everything after it are keyword-only")

# --- Path helpers ---------------------------------------------------------------------------
assert pubsub_v1.PublisherClient.topic_path("p", "t") == "projects/p/topics/t"
assert pubsub_v1.SubscriberClient.subscription_path("p", "s") == "projects/p/subscriptions/s"
assert isinstance(inspect.getattr_static(pubsub_v1.PublisherClient, "topic_path"), staticmethod)
assert isinstance(
    inspect.getattr_static(pubsub_v1.SubscriberClient, "subscription_path"), staticmethod
)
rule(
    'topic_path("p", "t") == "projects/p/topics/t"; subscription_path("p", "s") == "projects/p/subscriptions/s"; both are static methods (callable on the class)'
)

# --- The emulator ---------------------------------------------------------------------------
IMAGE = "gcr.io/google.com/cloudsdktool/google-cloud-cli:emulators"
NAME = "sextant-pubsub-probe"
subprocess.run(["docker", "rm", "-f", NAME], capture_output=True, check=False)
subprocess.run(
    [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        NAME,
        "-p",
        "8085:8085",
        IMAGE,
        "gcloud",
        "beta",
        "emulators",
        "pubsub",
        "start",
        "--host-port=0.0.0.0:8085",
    ],
    check=True,
    capture_output=True,
)
try:
    deadline = time.time() + 120
    while True:
        try:
            socket.create_connection(("localhost", 8085), 1).close()
            break
        except OSError:
            assert time.time() < deadline, "emulator did not start"
            time.sleep(1)
    time.sleep(3)  # the port opens before the service answers
    os.environ["PUBSUB_EMULATOR_HOST"] = "localhost:8085"
    publisher_client = pubsub_v1.PublisherClient()
    subscriber_client = pubsub_v1.SubscriberClient()
    topic = publisher_client.topic_path("probe", "orders")
    publisher_client.create_topic(request={"name": topic})
    received = []
    for name in ("push", "pulled"):
        subscriber_client.create_subscription(
            request={"name": subscriber_client.subscription_path("probe", name), "topic": topic}
        )
    streaming = subscriber_client.subscribe(
        subscriber_client.subscription_path("probe", "push"),
        lambda message: (received.append(message.data), message.ack()),
    )
    publisher_client.publish(topic, b"hello", kind="x").result(timeout=30)
    deadline = time.time() + 30
    while not received and time.time() < deadline:
        time.sleep(0.2)
    streaming.cancel()
    assert received == [b"hello"], received
    rule(
        "subscribe(path, callback) alone starts the stream: a message published afterwards reaches the callback with no further start call (the returned future is only for cancel)"
    )
    response = subscriber_client.pull(
        subscription=subscriber_client.subscription_path("probe", "pulled"), max_messages=5
    )
    assert [m.message.data for m in response.received_messages] == [b"hello"]
    rule("pull(subscription=path, max_messages=n) returns the published message")
finally:
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True, check=False)
print("OK")
