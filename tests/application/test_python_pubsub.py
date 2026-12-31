"""Python Pub/Sub, the client library (`catalogs/google-cloud-pubsub.yml`).

Each test writes a small program and runs the real pipeline with the shipped catalogs
(`test_fastapi_routes._resolved`), against the google-cloud-pubsub that `fixtures/orders-pubsub`
locks. Every expected row is the library's own, measured in
`scripts/probes/google_cloud_pubsub_python_rules.md`.
"""

import pytest
from test_fastapi_routes import _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_LOCKED_PUBSUB = {"google-cloud-pubsub": "2.44.0", "apache-beam": "2.78.0"}
_TOPIC, _SUB = "projects/p/topics/t", "projects/p/subscriptions/s"


@pytest.fixture(scope="module")
def libraries(orders_pubsub_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-pubsub" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED_PUBSUB.items())


def _rows(tmp_path, libraries, body: str | dict[str, str], catalog_id: str = "google-cloud-pubsub"):
    files = {"main.py": body} if isinstance(body, str) else body
    workspace = _resolved(tmp_path, libraries, files, locked=_LOCKED_PUBSUB)
    return sorted(
        (
            row["direction"],
            row["path"],
            str(_bare(row["handler"] or row["caller"])).split("(")[0],
            row["resolution"],
        )
        for row in workspace.query("endpoints")
        if row["catalog_id"] == catalog_id
    )


_IMPORT = "import os\nfrom google.cloud import pubsub_v1\n"


def test_a_publish_to_a_written_topic_is_one_outbound_row(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT + f"def send():\n    pubsub_v1.PublisherClient().publish('{_TOPIC}', b'x')\n",
    ) == [("outbound", _TOPIC, "app/main#send", "resolved")]


def test_a_publish_naming_its_topic_by_keyword_is_read(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + f"def send():\n    pubsub_v1.PublisherClient().publish(topic='{_TOPIC}', data=b'x')\n",
    ) == [("outbound", _TOPIC, "app/main#send", "resolved")]


def test_a_pull_is_one_inbound_row_handled_by_the_method_that_pulls(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def receive():\n    client = pubsub_v1.SubscriberClient()\n"
        + f"    client.pull(subscription='{_SUB}', max_messages=1)\n",
    ) == [("inbound", _SUB, "app/main#receive", "resolved")]


def test_a_pull_given_a_request_mapping_has_no_name(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def receive():\n    client = pubsub_v1.SubscriberClient()\n"
        + f"    client.pull(request={{'subscription': '{_SUB}'}})\n",
    ) == [("inbound", None, "app/main#receive", "unresolved")]


@pytest.mark.parametrize(
    ("topic", "path"),
    [
        ("os.environ['ORDERS_TOPIC']", "${ORDERS_TOPIC}"),
        ("os.environ.get('T', 'orders')", "${T:-orders}"),
        ("f\"{os.environ['ENV']}-orders\"", "${ENV}-orders"),
    ],
    ids=["the key", "with its default", "joined to a text"],
)
def test_a_topic_read_from_the_environment_is_its_key(tmp_path, libraries, topic, path):
    """The role of `@Value("${orders.topic}")` on a topic field: the deployment sets the value,
    so the name is its key."""
    body = _IMPORT + f"def send():\n    pubsub_v1.PublisherClient().publish({topic}, b'x')\n"
    assert _rows(tmp_path, libraries, body) == [("outbound", path, "app/main#send", "resolved")]


def test_a_topic_with_a_part_not_read_is_unresolved(tmp_path, libraries):
    body = (
        _IMPORT
        + "def send(x):\n"
        + "    pubsub_v1.PublisherClient().publish(f\"{os.environ['ENV']}-{x}\", b'x')\n"
    )
    assert _rows(tmp_path, libraries, body) == [("outbound", None, "app/main#send", "unresolved")]


_SENDER = (
    "class Mixin:\n    def {method}(self):\n        return 1\n"
    "class Own({parents}):\n"
    f"    def send(self):\n        super().publish('{_TOPIC}', b'x')\n"
)


@pytest.mark.parametrize(
    "parents",
    ["pubsub_v1.PublisherClient", "Mixin, pubsub_v1.PublisherClient"],
    ids=["one parent", "past a mixin"],
)
def test_a_super_call_is_the_library_call(tmp_path, libraries, parents):
    """`super().publish(t)` runs the first parent that has `publish`: a mixin before the client
    that has none does not hide it."""
    body = _IMPORT + _SENDER.replace("{method}", "log").replace("{parents}", parents)
    assert _rows(tmp_path, libraries, body) == [
        ("outbound", _TOPIC, "app/main/Own#send", "resolved")
    ]


def test_a_super_call_a_mixin_answers_is_no_library_call(tmp_path, libraries):
    body = _IMPORT + _SENDER.replace("{method}", "publish").replace(
        "{parents}", "Mixin, pubsub_v1.PublisherClient"
    )
    assert _rows(tmp_path, libraries, body) == []


def test_a_super_call_of_a_mixin_is_the_library_call_of_the_class_it_is_mixed_in(
    tmp_path, libraries
):
    """The mixin has no library parent; the class it is mixed in puts the client after it."""
    body = (
        _IMPORT
        + f"class Mixin:\n    def send(self):\n        super().publish('{_TOPIC}', b'x')\n"
        + "class Own(Mixin, pubsub_v1.PublisherClient):\n    pass\n"
    )
    assert _rows(tmp_path, libraries, body) == [
        ("outbound", _TOPIC, "app/main/Mixin#send", "resolved")
    ]


def test_a_topic_built_by_topic_path_is_its_second_argument(tmp_path, libraries):
    """`topic_path` is declared on the library's base class and called through the subclass
    `PublisherClient`: the walk finds the producer by the call match's rule (spec §4a)."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def send():\n    publisher = pubsub_v1.PublisherClient()\n"
        + "    publisher.publish(publisher.topic_path('p', 'orders'), b'x')\n",
    ) == [("outbound", "orders", "app/main#send", "resolved")]


def test_a_topic_built_on_a_client_held_in_a_field_is_read(tmp_path, libraries):
    """Antenna's form: the facts write no owner for `self.publisher.topic_path`; the receiver
    binding gives it."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class Crash:\n"
        + "    def __init__(self, project, name):\n"
        + "        self.publisher = pubsub_v1.PublisherClient()\n"
        + "        self.topic_path = self.publisher.topic_path(project, name)\n"
        + "    def send(self, data):\n"
        + "        self.publisher.publish(self.topic_path, data)\n"
        + "Crash('p', 'crashes').send(b'x')\n",
    ) == [("outbound", "crashes", "app/main/Crash#send", "resolved")]


def test_a_topic_built_by_a_call_on_the_class_is_read(tmp_path, libraries):
    """Zentral's form: `topic_path` called on the class, not on a client."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def send():\n    pubsub_v1.PublisherClient().publish(\n"
        + "        pubsub_v1.PublisherClient.topic_path('p', 'static'), b'x')\n",
    ) == [("outbound", "static", "app/main#send", "resolved")]


def test_a_subscription_built_in_a_with_block_is_read(tmp_path, libraries):
    """Tecken's form: the client is the `with` block's target."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def receive():\n    with pubsub_v1.SubscriberClient() as s:\n"
        + "        s.pull(subscription=s.subscription_path('p', 'sub'))\n",
    ) == [("inbound", "sub", "app/main#receive", "resolved")]


# ---- a client held in a field the code types (radio-transcription's forms; ruled 2026-12-02) ----

_PROCESSOR_INIT = (
    "class Processor:\n"
    "    def __init__(self, *, output_topic: str, publisher: {annotation}):\n"
    "        self.output_topic = output_topic\n"
    "        self.publisher = {value}\n"
)


def test_a_field_written_from_a_typed_parameter_holds_the_written_type(tmp_path, libraries):
    """`transcription/processor.py`: nothing in the module constructs the class; the
    parameter's written type is the field's type, as for a direct read of the parameter."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + _PROCESSOR_INIT.format(annotation="pubsub_v1.PublisherClient", value="publisher")
        + "    def send(self, data):\n        self.publisher.publish(self.output_topic, data)\n",
    ) == [("outbound", None, "app/main/Processor#send", "unresolved")]


def test_a_field_written_from_a_typed_parameter_or_a_construction_holds_both(tmp_path, libraries):
    """`normalization/processor.py`: `publisher or PublisherClient()`; the caller leaves the
    parameter at `None`, which `or` never hands on."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + _PROCESSOR_INIT.format(
            annotation="pubsub_v1.PublisherClient | None = None",
            value="publisher or pubsub_v1.PublisherClient()",
        )
        + "    def send(self, data):\n        self.publisher.publish(self.output_topic, data)\n"
        + "Processor(output_topic=os.environ['TOPIC']).send(b'x')\n",
    ) == [("outbound", "${TOPIC}", "app/main/Processor#send", "resolved")]


_PUBSUB_CLIENT = (
    "class PubSubClient:\n"
    "    def __init__(self) -> None:\n"
    "        self._publisher: pubsub_v1.PublisherClient | None = None\n"
    "    def get_publisher(self) -> pubsub_v1.PublisherClient:\n"
    "        if self._publisher is None:\n"
    "            self._publisher = pubsub_v1.PublisherClient()\n"
    "        return self._publisher\n"
)


def test_a_project_getter_on_a_typed_field_gives_its_written_return(tmp_path, libraries):
    """`evaluation/processor.py`: `self.publisher.get_publisher().publish(...)`, the field
    from a parameter typed with a project class whose lazy getter declares its return."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + _PUBSUB_CLIENT
        + _PROCESSOR_INIT.format(annotation="PubSubClient", value="publisher")
        + "    def send(self, data):\n"
        + "        self.publisher.get_publisher().publish(self.output_topic, data)\n",
    ) == [("outbound", None, "app/main/Processor#send", "unresolved")]


def test_a_getter_on_a_parameter_typed_under_type_checking_gives_its_written_return(
    tmp_path, libraries
):
    """`common/gcp_helper.py`: the parameter's class imported under `if TYPE_CHECKING:` from
    another file, its lazy getter read on an object nothing in the module constructs."""
    assert _rows(
        tmp_path,
        libraries,
        {
            "clients/__init__.py": "",
            "clients/pubsub_client.py": "from google.cloud import pubsub_v1\n" + _PUBSUB_CLIENT,
            "main.py": "from __future__ import annotations\n"
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from app.clients.pubsub_client import PubSubClient\n"
            "def publish_chunk(pubsub_client: PubSubClient, topic_path: str, data: bytes):\n"
            "    publisher = pubsub_client.get_publisher()\n"
            "    publisher.publish(topic_path, data)\n",
        },
    ) == [("outbound", None, "app/main#publish_chunk", "unresolved")]


def test_a_getter_wrapped_by_a_decorator_that_keeps_its_type_gives_its_written_return(
    tmp_path, libraries
):
    """`transcription/main.py`: the container's lazy getter is `@fork_checked`, written
    `(func: F) -> F`, so the call still returns what the getter declares."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "from typing import Any, Callable, cast\n"
        + "def fork_checked[F: Callable[..., Any]](func: F) -> F:\n"
        + "    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:\n"
        + "        return func(self, *args, **kwargs)\n"
        + "    return cast('F', wrapper)\n"
        + "class Container:\n"
        + "    def __init__(self):\n        self._publisher = None\n"
        + "    @fork_checked\n"
        + "    def get_publisher(self) -> pubsub_v1.PublisherClient:\n"
        + "        if self._publisher is None:\n"
        + "            self._publisher = pubsub_v1.PublisherClient()\n"
        + "        return self._publisher\n"
        + "    @fork_checked\n"
        + "    def get_processor(self):\n"
        + "        return Processor(output_topic=os.environ['TOPIC'], publisher=self.get_publisher())\n"
        + _PROCESSOR_INIT.format(annotation="pubsub_v1.PublisherClient", value="publisher")
        + "    def send(self, data):\n        self.publisher.publish(self.output_topic, data)\n"
        + "Container().get_processor().send(b'x')\n",
    ) == [("outbound", "${TOPIC}", "app/main/Processor#send", "resolved")]


# ---- Home Assistant's google_pubsub: a captured client, a library factory ----

_SETUP = (
    "def setup(project_id, topic_name):\n"
    "    publisher = pubsub_v1.PublisherClient()\n"
    "    topic_path = publisher.topic_path(project_id, topic_name)\n"
    "    def send(event):\n"
    "        publisher.publish(topic_path, data=b'x')\n"
    "    return send\n"
)


def test_a_client_captured_by_a_nested_function_gives_its_row(tmp_path, libraries):
    """The nested function's `publisher` is its enclosing function's binding; the topic's
    parts are parameters no caller passes, so the name is not read."""
    assert _rows(tmp_path, libraries, _IMPORT + _SETUP) == [
        ("outbound", None, "app/main#setup$send", "unresolved")
    ]


def test_a_topic_captured_by_a_nested_function_is_read_from_the_caller(tmp_path, libraries):
    assert _rows(tmp_path, libraries, _IMPORT + _SETUP + "setup('p', 'states')(None)\n") == [
        ("outbound", "states", "app/main#setup$send", "resolved")
    ]


def test_a_client_captured_by_a_nested_function_called_where_it_is_made_gives_its_row(
    tmp_path, libraries
):
    """`send(None)` in the body that defines `send`: the function is neither handed on nor
    returned, and what it captured is still its enclosing function's binding."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def setup():\n"
        + "    publisher = pubsub_v1.PublisherClient()\n"
        + "    def send(event):\n"
        + f"        publisher.publish('{_TOPIC}', b'x')\n"
        + "    send(None)\n",
    ) == [("outbound", _TOPIC, "app/main#setup$send", "resolved")]


_HANDED = (
    "def run(fn, client):\n"
    "    return fn(client)\n"
    "def send(publisher):\n"
    f"    publisher.publish('{_TOPIC}', b'x')\n"
)


def test_a_function_handed_only_to_module_code_the_walk_reads_does_not_escape(tmp_path, libraries):
    """`run(send, client)`: every receiver of the hand-on is read (`run` calls `fn`), so the
    client reaches `send`'s parameter from `main` alone (radio-transcription's
    `publish_audio_chunk`, handed to `retry_with_lease_check`)."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT + _HANDED + "def main():\n    run(send, pubsub_v1.PublisherClient())\n",
    ) == [("outbound", _TOPIC, "app/main#send", "resolved")]


def test_a_function_also_handed_to_a_library_call_escapes(tmp_path, libraries):
    """`atexit.register(send)` too: the library calls `send` with what the module does not
    show, so its parameter may hold anything. The client `main` hands on is still one path:
    the row stays, `partial` (B1, a known owner beside an open path)."""
    assert _rows(
        tmp_path,
        libraries,
        "import atexit\n"
        + _IMPORT
        + _HANDED
        + "def main():\n    run(send, pubsub_v1.PublisherClient())\n    atexit.register(send)\n",
    ) == [("outbound", _TOPIC, "app/main#send", "partial")]


@pytest.mark.parametrize("held", ["[fn]", "(fn,)"])
def test_a_function_a_module_method_writes_into_a_field_escapes(tmp_path, libraries, held):
    """`self.items = [fn]`: the registry keeps the function, and a library (`Thread`) runs it
    with a value the module does not show, so the hand-on to `add` is not read to its end.
    `main`'s own call with a client is one path: the row stays, `partial` (B1)."""
    assert _rows(
        tmp_path,
        libraries,
        "import threading\n"
        + _IMPORT
        + "def send(publisher):\n"
        + f"    publisher.publish('{_TOPIC}', b'x')\n"
        + "class Reg:\n"
        + f"    def add(self, fn):\n        self.items = {held}\n"
        + "    def fire(self, other):\n"
        + "        for f in self.items:\n"
        + "            threading.Thread(target=f, args=(other,)).start()\n"
        + "REG = Reg()\n"
        + "def main(other):\n"
        + "    REG.add(send)\n"
        + "    REG.fire(other)\n"
        + "    send(pubsub_v1.PublisherClient())\n",
    ) == [("outbound", _TOPIC, "app/main#send", "partial")]


def test_a_client_from_the_librarys_factory_alias_gives_its_row(tmp_path, libraries):
    """`from_service_account_json = from_service_account_file`, a class-attribute alias of a
    `classmethod` written `-> "Client"`: the written return is the result's type."""
    assert _rows(
        tmp_path,
        libraries,
        "from google.cloud.pubsub_v1 import PublisherClient\n"
        "def send():\n"
        "    publisher = PublisherClient.from_service_account_json('k.json')\n"
        f"    publisher.publish('{_TOPIC}', b'x')\n",
    ) == [("outbound", _TOPIC, "app/main#send", "resolved")]


def test_home_assistants_google_pubsub_gives_its_row(tmp_path, libraries):
    """Both forms in one function, as `components/google_pubsub/__init__.py` writes them."""
    assert _rows(
        tmp_path,
        libraries,
        "from google.cloud.pubsub_v1 import PublisherClient\n"
        "def setup(hass, yaml_config):\n"
        "    config = yaml_config['google_pubsub']\n"
        "    publisher = PublisherClient.from_service_account_json(config['credentials_json'])\n"
        "    topic_path = publisher.topic_path(config['project_id'], config['topic_name'])\n"
        "    def send_to_pubsub(event):\n"
        "        publisher.publish(topic_path, data=b'x')\n"
        "    hass.bus.listen('state_changed', send_to_pubsub)\n"
        "    return True\n",
    ) == [("outbound", None, "app/main#setup$send_to_pubsub", "unresolved")]


@pytest.mark.declines("google-cloud-pubsub")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_publish_and_pull_on_anything_but_the_clients_derive_nothing(tmp_path, libraries):
    """`publish` and `pull` on the module's own classes are calls on no Pub/Sub type."""
    assert (
        _rows(
            tmp_path,
            libraries,
            "class Bus:\n"
            "    def publish(self, topic, data): ...\n"
            "    def pull(self, subscription): ...\n"
            f"def send():\n    Bus().publish('{_TOPIC}', b'x')\n    Bus().pull(subscription='{_SUB}')\n",
        )
        == []
    )


# ---- subscribe: the callback is the handler (`catalogs/google-cloud-pubsub-subscribe.yml`) ----

_SUBSCRIBE = "google-cloud-pubsub-subscribe"


def _sub_rows(tmp_path, libraries, body: str):
    return _rows(tmp_path, libraries, _IMPORT + body, _SUBSCRIBE)


def test_the_callback_is_the_handler_of_a_subscribe_row(tmp_path, libraries):
    assert _sub_rows(
        tmp_path,
        libraries,
        "def handle(m): ...\n"
        "def main():\n    s = pubsub_v1.SubscriberClient()\n"
        "    s.subscribe(s.subscription_path('p', 'orders-sub'), callback=handle)\n",
    ) == [("inbound", "orders-sub", "app/main#handle", "resolved")]


def test_a_positional_callback_is_the_handler(tmp_path, libraries):
    assert _sub_rows(
        tmp_path,
        libraries,
        "def handle(m): ...\n"
        f"def main():\n    s = pubsub_v1.SubscriberClient()\n    s.subscribe('{_SUB}', handle)\n",
    ) == [("inbound", _SUB, "app/main#handle", "resolved")]


def test_a_bound_method_callback_is_the_handler(tmp_path, libraries):
    assert _sub_rows(
        tmp_path,
        libraries,
        "class Consumer:\n"
        "    def __init__(self):\n"
        "        self.client = pubsub_v1.SubscriberClient()\n"
        f"        self.path = '{_SUB}'\n"
        "    def callback(self, m): ...\n"
        "    def run(self):\n"
        "        self.client.subscribe(self.path, self.callback)\n",
    ) == [("inbound", _SUB, "app/main/Consumer#callback", "resolved")]


def test_a_nested_callback_is_the_handler(tmp_path, libraries):
    rows = _sub_rows(
        tmp_path,
        libraries,
        "def main():\n    s = pubsub_v1.SubscriberClient()\n"
        "    def callback(m): ...\n"
        f"    s.subscribe('{_SUB}', callback=callback)\n",
    )
    assert [r[:2] for r in rows] == [("inbound", _SUB)]
    assert rows[0][2] == "app/main#main$callback"  # the nested function's own symbol


def test_a_lambda_callback_is_never_the_calling_method(tmp_path, libraries):
    rows = _sub_rows(
        tmp_path,
        libraries,
        "def handle(m): ...\n"
        f"def main():\n    s = pubsub_v1.SubscriberClient()\n    s.subscribe('{_SUB}', callback=lambda m: handle(m))\n",
    )
    assert len(rows) == 1
    assert rows[0][2] != "app/main#main"
    # The engine names the lambda by its own symbol, the code that runs per message.
    assert rows[0][2] == "app/main#lambda$main$0"


@pytest.mark.declines("google-cloud-pubsub-subscribe")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_subscribe_on_anything_but_the_subscriber_client_derives_nothing(tmp_path, libraries):
    """`subscribe` on the module's own class is a call on no Pub/Sub type."""
    assert (
        _sub_rows(
            tmp_path,
            libraries,
            "class Bus:\n    def subscribe(self, subscription, callback): ...\n"
            "def handle(m): ...\n"
            f"def main():\n    Bus().subscribe('{_SUB}', handle)\n",
        )
        == []
    )


_BEAM = "import apache_beam as beam\n"
_BEAM_READ, _BEAM_WRITE = "apache-beam-pubsub-read", "apache-beam-pubsub-write"


def _beam(tmp_path, libraries, body: str, catalog_id: str):
    return _rows(tmp_path, libraries, _BEAM + body, catalog_id)


def test_a_beam_write_is_one_outbound_row(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        f"def run(p):\n    p | beam.io.WriteToPubSub('{_TOPIC}')\n",
        _BEAM_WRITE,
    ) == [("outbound", _TOPIC, "app/main#run", "resolved")]


def test_a_beam_read_of_a_topic_is_one_inbound_row(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        f"def run(p):\n    p | beam.io.ReadFromPubSub('{_TOPIC}')\n",
        _BEAM_READ,
    ) == [("inbound", _TOPIC, "app/main#run", "resolved")]


def test_a_beam_read_of_a_subscription_is_one_inbound_row(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        f"def run(p):\n    p | beam.io.ReadFromPubSub(subscription='{_SUB}')\n",
        _BEAM_READ,
    ) == [("inbound", _SUB, "app/main#run", "resolved")]


def test_a_beam_step_inside_the_pipeline_operators_is_read(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        f"def run(p):\n    p | 'Read' >> beam.io.ReadFromPubSub(subscription='{_SUB}')\n",
        _BEAM_READ,
    ) == [("inbound", _SUB, "app/main#run", "resolved")]


def test_a_beam_read_from_an_argument_is_one_unresolved_row(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        "import argparse\n"
        "def run(p):\n    args = argparse.ArgumentParser().parse_args()\n"
        "    p | beam.io.ReadFromPubSub(topic=args.t)\n",
        _BEAM_READ,
    ) == [("inbound", None, "app/main#run", "unresolved")]


@pytest.mark.declines("apache-beam-pubsub-read")
@pytest.mark.declines("apache-beam-pubsub-write")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_constructor_of_the_modules_own_class_derives_nothing(tmp_path, libraries):
    """A module's own `ReadFromPubSub` / `WriteToPubSub` is not Beam's."""
    body = (
        "class ReadFromPubSub:\n    def __init__(self, topic): ...\n"
        "class WriteToPubSub:\n    def __init__(self, topic): ...\n"
        f"def run():\n    ReadFromPubSub('{_TOPIC}')\n    WriteToPubSub('{_TOPIC}')\n"
    )
    for catalog in (_BEAM_READ, _BEAM_WRITE):
        assert _beam(tmp_path, libraries, body, catalog) == []


def test_a_beam_read_of_a_subscription_held_in_a_variable_is_read(tmp_path, libraries):
    assert _beam(
        tmp_path,
        libraries,
        f"def run(p):\n    sub = '{_SUB}'\n    p | beam.io.ReadFromPubSub(subscription=sub)\n",
        _BEAM_READ,
    ) == [("inbound", _SUB, "app/main#run", "resolved")]


def test_a_beam_read_writing_neither_topic_nor_subscription_is_one_unresolved_row(
    tmp_path, libraries
):
    assert _beam(
        tmp_path,
        libraries,
        "def run(p):\n    p | beam.io.ReadFromPubSub(with_attributes=True)\n",
        _BEAM_READ,
    ) == [("inbound", None, "app/main#run", "unresolved")]


def test_a_list_reference_with_no_written_slot_has_no_slot():
    from sextant.application.resolve.engines.single_call.arguments import written_slot

    site = {"arguments": [{"keyword": "x"}]}
    assert written_slot(site, [{"keyword": "topic"}, {"arg": 1, "keyword": "subscription"}]) is None


def test_a_class_attribute_is_not_read_where_both_arms_write_the_field(tmp_path, libraries):
    """`publisher = None` in the class body, then `self.publisher = publisher or Client()`
    in the constructor: both arms of the test write the field on every object, so the class
    attribute is never what an object holds, and the field is read from the constructor."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class Processor:\n"
        + "    publisher = None\n"
        + "    def __init__(self, *, output_topic: str, publisher: "
        + "pubsub_v1.PublisherClient | None = None):\n"
        + "        self.output_topic = output_topic\n"
        + "        self.publisher = publisher or pubsub_v1.PublisherClient()\n"
        + "    def send(self, data):\n        self.publisher.publish(self.output_topic, data)\n"
        + "Processor(output_topic=os.environ['TOPIC']).send(b'x')\n",
    ) == [("outbound", "${TOPIC}", "app/main/Processor#send", "resolved")]


_UNDER_A_TEST = (
    "class Sender:\n"
    "    def __init__(self, topic=None):\n"
    "        self.client = pubsub_v1.PublisherClient()\n"
    "        if topic is not None:\n"
    "            self.topic = topic\n"
    "    def send(self, data):\n"
    "        self.client.publish(self.topic, data)\n"
)


def test_a_parameter_written_under_a_test_a_caller_passes_a_value_for_is_read(tmp_path, libraries):
    """`if topic is not None: self.topic = topic`, called with a written topic: the test is
    decided true for that caller, so the parameter's value is the topic."""
    assert _rows(
        tmp_path, libraries, _IMPORT + _UNDER_A_TEST + f"Sender('{_TOPIC}').send(b'x')\n"
    ) == [("outbound", _TOPIC, "app/main/Sender#send", "resolved")]


def test_a_parameter_written_under_a_test_keeps_each_callers_path(tmp_path, libraries):
    """One caller passes a written topic (the test is decided true), one passes a value the
    deployment sets (not decided, so its key is one of two values): both rows stay, each on
    its own path."""
    body = (
        _IMPORT
        + _UNDER_A_TEST
        + f"Sender('{_TOPIC}').send(b'x')\n"
        + "Sender(os.environ['T']).send(b'y')\n"
    )
    workspace = _resolved(tmp_path, libraries, {"main.py": body}, locked=_LOCKED_PUBSUB)
    rows = sorted(
        (row["path"] or "", row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "google-cloud-pubsub"
    )
    assert rows == [("${T}", "narrowed"), (_TOPIC, "resolved")]


def test_writes_under_two_unrelated_tests_do_not_shadow_the_class_attribute(tmp_path, libraries):
    """`if a: ... ` and `if not b: ...` are not the two arms of one test: an object can hold
    neither write, so the class attribute stays what it holds there (`None`, a known value
    read where both tests go the other way). With both tests not decided the call is made on
    a client or on nothing, not known which: `narrowed` (ruling R18 (c); before, `partial`,
    ruling R7). `Processor(1, 2)` decides `a` true: the write runs on every object, the class
    attribute is read on no path (ruling R22), and the row is `resolved`."""
    program = (
        _IMPORT
        + "class Processor:\n"
        + "    publisher = None\n"
        + "    def __init__(self, a, b):\n"
        + "        if a:\n"
        + "            self.publisher = pubsub_v1.PublisherClient()\n"
        + "        if not b:\n"
        + "            self.publisher = pubsub_v1.PublisherClient()\n"
        + "    def send(self, data):\n        self.publisher.publish('t', data)\n"
    )
    assert _rows(
        tmp_path / "open",
        libraries,
        program + "Processor(os.environ.get('A'), os.environ.get('B')).send(b'x')\n",
    ) == [("outbound", "t", "app/main/Processor#send", "narrowed")]
    assert _rows(tmp_path / "decided", libraries, program + "Processor(1, 2).send(b'x')\n") == [
        ("outbound", "t", "app/main/Processor#send", "resolved")
    ]


@pytest.mark.parametrize(
    "held",
    [
        pytest.param(
            "def go(x, data):\n"
            f"    x.publish('{_TOPIC}', data)\n"
            "def send(c, data):\n"
            "    go(pubsub_v1.PublisherClient() if c else None, data)\n"
            "send(os.environ.get('C'), b'x')\n",
            id="handed-on",
        ),
        pytest.param(
            "class S:\n"
            "    def __init__(self, c):\n"
            "        self.x = pubsub_v1.PublisherClient() if c else None\n"
            f"    def go(self, data):\n        self.x.publish('{_TOPIC}', data)\n"
            "S(os.environ.get('C')).go(b'x')\n",
            id="field",
        ),
    ],
)
def test_ifexp_none_arm_stays_a_path(tmp_path, libraries, held):
    """A10: `PublisherClient() if c else None` with `c` a test no rule decides: where `c` is
    false the receiver is `None`, a known value, so the call is made on the client or on
    nothing, not known which: the row is `narrowed` (ruling R18 (c)); the `None` arm is never
    dropped as if `c` were known true."""
    caller = "app/main#go" if held.startswith("def") else "app/main/S#go"
    assert _rows(tmp_path, libraries, _IMPORT + held) == [("outbound", _TOPIC, caller, "narrowed")]


def test_a_write_under_one_test_beside_a_class_attribute_none_is_narrowed(tmp_path, libraries):
    """Ruling R7: `publisher = None` in the class body and `if a: self.publisher = Client()`
    in the constructor. The object built with `a` true publishes; where `a` is false the class
    attribute is what the object holds (`None`, a known value): `narrowed` (ruling R18 (c))."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class Processor:\n"
        + "    publisher = None\n"
        + "    def __init__(self, a):\n"
        + "        if a:\n"
        + "            self.publisher = pubsub_v1.PublisherClient()\n"
        + f"    def send(self, data):\n        self.publisher.publish('{_TOPIC}', data)\n"
        + "Processor(os.environ.get('A')).send(b'x')\n",
    ) == [("outbound", _TOPIC, "app/main/Processor#send", "narrowed")]


def test_a_none_handed_into_or_from_further_away_is_not_the_value(tmp_path, libraries):
    """`self.publisher = publisher or PublisherClient()`, the `None` handed in two calls away
    (`make(None)`): the test on `publisher` is decided on the value the walk gives it on that
    path (`None` is false), so the field holds the client built, and the row is `resolved`
    (before, the `None` arm stayed a path naming no owner: `partial`)."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class Processor:\n"
        + "    def __init__(self, publisher=None):\n"
        + "        self.publisher = publisher or pubsub_v1.PublisherClient()\n"
        + f"    def send(self, data):\n        self.publisher.publish('{_TOPIC}', data)\n"
        + "def make(x):\n    return Processor(x)\n"
        + "make(None).send(b'x')\n",
    ) == [("outbound", _TOPIC, "app/main/Processor#send", "resolved")]


def test_a_lazy_getter_with_a_written_return_gives_its_type(tmp_path, libraries):
    """`self._p = None` in the constructor, `if self._p is None: self._p = Client()` and
    `return self._p` in a getter written `-> PublisherClient`: the written return is the type
    (ruled 2026-12-02, "trust the written type"), so the row is `resolved`."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class S:\n"
        + "    def __init__(self):\n        self._p = None\n"
        + "    def publisher(self) -> pubsub_v1.PublisherClient:\n"
        + "        if self._p is None:\n            self._p = pubsub_v1.PublisherClient()\n"
        + "        return self._p\n"
        + f"    def send(self, data):\n        self.publisher().publish('{_TOPIC}', data)\n"
        + "S().send(b'x')\n",
    ) == [("outbound", _TOPIC, "app/main/S#send", "resolved")]


def test_a_written_return_answers_a_field_none_under_a_test(tmp_path, libraries):
    """Ruling R21: `self._p = None`, `if on: self._p = Client()` in the constructor, read by a
    getter written `-> PublisherClient`. The written return is the type (ruled 2026-12-02), so
    the field's `None` is not part of the answer: `resolved`."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "class S:\n"
        + "    def __init__(self, on):\n"
        + "        self._p = None\n"
        + "        if on:\n            self._p = pubsub_v1.PublisherClient()\n"
        + "    def publisher(self) -> pubsub_v1.PublisherClient:\n        return self._p\n"
        + f"    def send(self, data):\n        self.publisher().publish('{_TOPIC}', data)\n"
        + "S(os.environ.get('X')).send(b'x')\n",
    ) == [("outbound", _TOPIC, "app/main/S#send", "resolved")]


@pytest.mark.parametrize(
    "written", ["pubsub_v1.PublisherClient | None", "Optional[pubsub_v1.PublisherClient]"]
)
def test_a_written_return_that_admits_none_keeps_the_none_arm(tmp_path, libraries, written):
    """Ruling R21 holds only where the written return admits no `None`: a getter written
    `-> X | None` or `-> Optional[X]` says the field's `None` is part of the answer, so the
    owner beside a `None` arm under a test not decided stays `narrowed` (R18 (c))."""
    assert _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "from typing import Optional\n"
        + "class S:\n"
        + "    def __init__(self, on):\n"
        + "        self._p = None\n"
        + "        if on:\n            self._p = pubsub_v1.PublisherClient()\n"
        + f"    def publisher(self) -> {written}:\n        return self._p\n"
        + f"    def send(self, data):\n        self.publisher().publish('{_TOPIC}', data)\n"
        + "S(os.environ.get('X')).send(b'x')\n",
    ) == [("outbound", _TOPIC, "app/main/S#send", "narrowed")]
