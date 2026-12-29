# boto3 SQS rules

Measured by `boto3_sqs_rules.py`, run as
`fixtures/orders-kafka-sqs/.venv/bin/python -I scripts/probes/boto3_sqs_rules.py`.
Every rule below is an `assert` in the script. No network is used: botocore's own `Stubber` answers each call and
checks the address the call was given.

**Version scope.** boto3 1.45.9, pinned in the fixture's `uv.lock`. The running process prints
the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
boto3 1.45.9
RULE: SendMessage, SendMessageBatch and ReceiveMessage each require QueueUrl
RULE: A client method takes keyword arguments only: send_message(QueueUrl=..., MessageBody=...)
RULE: sqs.Queue(url), by place or as url=, makes the queue at that URL; its send_message, send_messages and receive_messages go to it and are given no address
RULE: sqs.get_queue_by_name(QueueName=...) and sqs.create_queue(QueueName=...) give the queue of that name
OK
```

## Observations

| Check | 1.45.9 |
|---|---|
| Assertions in `scripts/probes/boto3_sqs_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 4 |

The `1.45.9` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-kafka-sqs/.venv`), not the version the
fixture's `pyproject.toml` asked for.
