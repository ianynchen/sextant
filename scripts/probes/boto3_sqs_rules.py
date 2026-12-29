"""boto3's SQS rules, measured (the boto3-sqs catalogs).

Run as `fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/boto3_sqs_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
No network is used: botocore's own `Stubber` answers each call and checks what it was given.
"""

from importlib.metadata import version

import boto3
from botocore.stub import Stubber

print("boto3", version("boto3"))
URL = "https://sqs.us-east-1.amazonaws.com/1/orders"
SESSION = {"region_name": "us-east-1", "aws_access_key_id": "x", "aws_secret_access_key": "x"}


def rule(text: str) -> None:
    print("RULE:", text)


client = boto3.client("sqs", **SESSION)
shape = client.meta.service_model.operation_model
for operation in ("SendMessage", "SendMessageBatch", "ReceiveMessage"):
    assert "QueueUrl" in shape(operation).input_shape.required_members
rule("SendMessage, SendMessageBatch and ReceiveMessage each require QueueUrl")
try:
    client.send_message(URL, "body")
except TypeError as refused:
    assert "only accepts keyword arguments" in str(refused)
else:
    raise AssertionError("a positional argument was taken")
rule("A client method takes keyword arguments only: send_message(QueueUrl=..., MessageBody=...)")

RECEIPT = {"MessageId": "1", "MD5OfMessageBody": "841a2d689ad86bd1611447453c22c6fc"}
BATCH = {"Successful": [{"Id": "1", "MessageId": "1", "MD5OfMessageBody": "x"}], "Failed": []}


def used(make, *found: tuple[str, dict, dict]) -> None:
    """The three calls of a queue `make` gives, each checked to be sent to `URL`."""
    sqs = boto3.resource("sqs", **SESSION)
    with Stubber(sqs.meta.client) as stub:
        for operation, given, answer in found:
            stub.add_response(operation, answer, given)
        entries = [{"Id": "1", "MessageBody": "body"}]
        stub.add_response("send_message", RECEIPT, {"QueueUrl": URL, "MessageBody": "body"})
        stub.add_response("send_message_batch", BATCH, {"QueueUrl": URL, "Entries": entries})
        stub.add_response("receive_message", {"Messages": []}, {"QueueUrl": URL})
        queue = make(sqs)
        assert queue.url == URL
        queue.send_message(MessageBody="body")
        queue.send_messages(Entries=entries)
        queue.receive_messages()
        stub.assert_no_pending_responses()


used(lambda sqs: sqs.Queue(URL))
used(lambda sqs: sqs.Queue(url=URL))
rule(
    "sqs.Queue(url), by place or as url=, makes the queue at that URL; its send_message, "
    "send_messages and receive_messages go to it and are given no address"
)
named = {"QueueName": "orders"}
used(lambda sqs: sqs.get_queue_by_name(**named), ("get_queue_url", named, {"QueueUrl": URL}))
used(lambda sqs: sqs.create_queue(**named), ("create_queue", named, {"QueueUrl": URL}))
rule(
    "sqs.get_queue_by_name(QueueName=...) and sqs.create_queue(QueueName=...) give the queue of that name"
)
print("OK")
