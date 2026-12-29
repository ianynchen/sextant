"""The boto3 and SQS types Sextant ships (`resources/stubs/boto3`): what `boto3.client("sqs")`
gives in a project that installs no types, and the project's own type package first."""

from pathlib import Path

import pytest
from test_declared_receivers import _installed, _resolved_with, _rows

_BOTO3 = {
    "boto3/__init__.py": "def client(*args, **kwargs):\n    return _session().client(*args, **kwargs)\n"
    "def resource(*args, **kwargs):\n    return _session().resource(*args, **kwargs)\n"
}


def _owners(tmp_path: Path, libraries, body: str, name: str) -> set[str]:
    workspace = _resolved_with(
        tmp_path, libraries, {"a.py": f"import boto3\n{body}"}, locked={"boto3": "1.44.0"}
    )
    calls = [row for row in workspace.query("call_sites") if row["name"] == name]
    found = {
        str(owner)
        for row in calls
        for owner in [
            row["owner"],
            *(one for one, _, _ in _rows(workspace, (row["caller"], row["ordinal"]))),
        ]
        if owner
    }
    workspace.close()
    return {one.removesuffix("#") for one in found}


@pytest.mark.parametrize(
    ("body", "name", "owner"),
    [
        (
            "boto3.client('sqs').send_message(QueueUrl='u')\n",
            "send_message",
            "types_boto3_sqs/client/SQSClient",
        ),
        (
            "boto3.resource('sqs').Queue('u').send_message(MessageBody='b')\n",
            "send_message",
            "types_boto3_sqs/service_resource/Queue",
        ),
        (
            (
                "class Sender:\n    def __init__(self, **more):\n"
                "        self.sqs = boto3.client('sqs', **more)\n"
                "    def send(self):\n        self.sqs.send_message(QueueUrl='u')\n"
            ),
            "send_message",
            "types_boto3_sqs/client/SQSClient",
        ),
        # Named by the types, which do not come with Sextant for S3.
        ("boto3.client('s3').upload_file('f')\n", "upload_file", "types_boto3_s3/client/S3Client"),
    ],
)
def test_a_client_has_the_shipped_types(tmp_path: Path, body: str, name: str, owner: str):
    library = _installed(tmp_path / "site", "boto3", _BOTO3)
    assert _owners(tmp_path, (library,), body, name) == {owner}


def test_the_types_the_project_installs_come_first(tmp_path: Path):
    library = _installed(tmp_path / "site", "boto3", _BOTO3)
    _installed(
        tmp_path / "site",
        "boto3-stubs",
        {
            "boto3-stubs/__init__.pyi": "from typing import Literal\n"
            "from my_sqs import SQS\ndef client(name: Literal['sqs']) -> SQS: ...\n",
        },
    )
    _installed(
        tmp_path / "site",
        "my-sqs",
        {"my_sqs/__init__.pyi": "class SQS:\n    def send_message(self) -> None: ...\n"},
    )
    found = _owners(tmp_path, (library,), "boto3.client('sqs').send_message()\n", "send_message")
    assert found == {"my_sqs/SQS"}
