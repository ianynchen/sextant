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

_LOCKED_PUBSUB = {"google-cloud-pubsub": "2.44.0"}
_TOPIC, _SUB = "projects/p/topics/t", "projects/p/subscriptions/s"


@pytest.fixture(scope="module")
def libraries(orders_pubsub_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-pubsub" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED_PUBSUB.items())


def _rows(tmp_path, libraries, body: str, catalog_id: str = "google-cloud-pubsub"):
    workspace = _resolved(tmp_path, libraries, {"main.py": body}, locked=_LOCKED_PUBSUB)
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


def test_a_topic_read_from_the_environment_is_never_resolved(tmp_path, libraries):
    rows = _rows(
        tmp_path,
        libraries,
        _IMPORT
        + "def send():\n    pubsub_v1.PublisherClient().publish(os.environ['TOPIC'], b'x')\n",
    )
    # The deployment sets the variable, so the walk gives no path: the row is kept, unnamed.
    assert rows == [("outbound", None, "app/main#send", "unresolved")]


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
