"""Python SQS: the catalogs `boto3-sqs` (the client) and `boto3-sqs-queue` (a queue object).

Each test writes one program, a function for each form, and runs the real pipeline with the
shipped catalogs (`test_fastapi_routes._resolved`), against the boto3 `fixtures/orders-kafka-sqs`
locks. Every expected row is the library's own, measured in `scripts/probes/boto3_sqs_rules.md`.
"""

import pytest
from test_fastapi_routes import _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_LOCKED = {"boto3": "1.45.9"}
_URL = "https://sqs.us-east-1.amazonaws.com/1/orders"


@pytest.fixture(scope="module")
def libraries(orders_kafka_sqs_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-kafka-sqs" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED.items())


def _rows(tmp_path, libraries, functions: dict[str, str], more: str = "") -> dict[str, list]:
    """The SQS rows of each function: its name to the (direction, path, resolution) of each."""
    body = "".join(f"def {name}():\n    {code}\n" for name, code in functions.items())
    workspace = _resolved(
        tmp_path,
        libraries,
        {"main.py": f"import os\nimport boto3\nURL = '{_URL}'\n{more}{body}"},
        locked=_LOCKED,
    )
    found: dict[str, list] = {}
    for row in workspace.query("endpoints"):
        if row["protocol"] == "sqs":
            method = str(_bare(row["handler"] or row["caller"])).split("(")[0].split("#")[1]
            found.setdefault(method, []).append((row["direction"], row["path"], row["resolution"]))
    return found


def test_a_client_call_is_one_row_named_by_its_queue_url(tmp_path, libraries):
    calls = {
        "send": "boto3.client('sqs').send_message(QueueUrl=URL, MessageBody='b')",
        "send_batch": "boto3.client('sqs').send_message_batch(QueueUrl=URL, Entries=[])",
        "receive": "boto3.client('sqs').receive_message(QueueUrl=URL)",
    }
    assert _rows(tmp_path, libraries, calls) == {
        "send": [("outbound", _URL, "resolved")],
        "send_batch": [("outbound", _URL, "resolved")],
        "receive": [("inbound", _URL, "resolved")],
    }


_MAKERS = {
    "queue": ("Queue(URL)", _URL),
    "queue_by_name": ("Queue(url=URL)", _URL),
    "found": ("get_queue_by_name(QueueName='orders')", "orders"),
    "created": ("create_queue(QueueName='orders')", "orders"),
}
_USES = {
    "send": ("send_message(MessageBody='b')", "outbound"),
    "send_batch": ("send_messages(Entries=[])", "outbound"),
    "receive": ("receive_messages()", "inbound"),
}


def test_a_call_on_a_queue_is_named_by_the_call_that_made_it(tmp_path, libraries):
    calls = {
        f"{made}_{used}": f"boto3.resource('sqs').{maker}.{use}"
        for made, (maker, _) in _MAKERS.items()
        for used, (use, _) in _USES.items()
    }
    assert _rows(tmp_path, libraries, calls) == {
        f"{made}_{used}": [(direction, path, "resolved")]
        for made, (_, path) in _MAKERS.items()
        for used, (_, direction) in _USES.items()
    }


def test_a_client_and_a_queue_a_field_holds_are_read_where_they_are_made(tmp_path, libraries):
    sender = (
        "class Sender:\n"
        "    def __init__(self):\n"
        "        self.sqs = boto3.client('sqs')\n"
        "        self.queue = boto3.resource('sqs').get_queue_by_name(QueueName=os.environ['Q'])\n"
        "    def by_client(self):\n"
        "        self.sqs.send_message(QueueUrl=os.environ['QUEUE_URL'], MessageBody='b')\n"
        "    def by_queue(self):\n        self.queue.send_message(MessageBody='b')\n"
    )
    assert _rows(tmp_path, libraries, {}, sender) == {
        "by_client": [("outbound", "${QUEUE_URL}", "resolved")],
        "by_queue": [("outbound", "${Q}", "resolved")],
    }


@pytest.mark.declines("boto3-sqs")
@pytest.mark.declines("boto3-sqs-queue")
@pytest.mark.pins("single_call.call-site-owner")
def test_another_class_with_the_same_methods_and_another_service_are_no_rows(tmp_path, libraries):
    methods = ("send_message", "send_message_batch", "receive_message")
    methods += ("send_messages", "receive_messages")
    own = "class Own:\n" + "".join(
        f"    def {name}(self, **given):\n        return given\n" for name in methods
    )
    calls = {name: f"Own().{name}(QueueUrl=URL)" for name in methods}
    calls["another"] = "boto3.client('sns').publish(TopicArn='t', Message='m')"
    assert _rows(tmp_path, libraries, calls, own) == {}
