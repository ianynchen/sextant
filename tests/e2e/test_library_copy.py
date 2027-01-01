"""The program in `fixtures/library-copy` declares 18 libraries and has none installed: every
endpoint of it is found from Sextant's copy of them (spec 2026-12-31), as with an installation, and
also where the program declares none and only imports them (spec 2027-01-01)."""

import shutil
from collections import Counter
from pathlib import Path

import pytest

from fixture_python import FIXTURES
from sextant import api
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_VIEWSET = "/r/drf-viewset/"
EXPECTED = {
    ("celery", "inbound"): ["celery-shared", "celery-task"],
    ("http", "inbound"): [
        *["/aiohttp-server", "/django-path/", "/drf-view/", "/fastapi-app", "/flask-app"],
        *["/flask-restful", "/flask-restx", "/v1/fastapi-router", "/v1/flask-bp"],
        *[_VIEWSET] * 2,
        *[f"{_VIEWSET}<pk>/"] * 4,
    ],
    ("http", "outbound"): [
        *["${URL:-http://x/pydantic-settings}", "/aiohttp-get", "/httpx-client", "/httpx-get"],
        *["/requests-get", "/requests-session", "/urllib3"],
    ],
    ("kafka", "inbound"): ["aiokafka-in", "confluent-in", "kafkapython-in"],
    ("kafka", "outbound"): ["aiokafka-out", "confluent-out", "kafkapython-out"],
    ("pubsub", "inbound"): ["projects/p/subscriptions/pubsub-in", "projects/p/topics/beam-in"],
    ("pubsub", "outbound"): ["projects/p/topics/beam-out", "projects/p/topics/pubsub-out"],
    ("sqs", "outbound"): ["http://x/sqs-client", "http://x/sqs-resource"],
}


@pytest.mark.parametrize("declared", [True, False])
def test_each_library_is_read_where_none_is_installed(tmp_path: Path, declared: bool) -> None:
    project = tmp_path / "library-copy"
    shutil.copytree(FIXTURES / "library-copy", project, ignore=shutil.ignore_patterns(".*"))
    if not declared:
        (project / "pyproject.toml").write_text('[project]\nname = "app"\nversion = "1"\n')

    api.analyze(project, options=api.AnalyzeOptions(workspace_dir=tmp_path / "workspace"))

    found: dict[tuple[str, str], list[str]] = {}
    workspace = DuckDbWorkspace(tmp_path / "workspace" / "workspace.duckdb")
    rows = [(r["protocol"], r["direction"], r["path"]) for r in workspace.query("endpoints")]
    workspace.close()
    for protocol, direction, path in rows:
        found.setdefault((protocol, direction), []).append(path)
    assert {key: Counter(paths) for key, paths in found.items()} == {
        key: Counter(paths) for key, paths in EXPECTED.items()
    }


def test_a_library_beside_the_copy_in_a_shared_folder_keeps_its_written_types(
    tmp_path: Path,
) -> None:
    """`google/` holds many libraries. One comes from the copy; the other is in neither place, so
    a type written from it is the class it says, as where nothing of `google/` is read."""
    project = tmp_path / "shop"
    (project / "shop").mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "shop"\nversion = "1"\ndependencies = ["google-cloud-pubsub"]\n'
    )
    (project / "shop" / "__init__.py").write_text("")
    (project / "shop" / "main.py").write_text(
        "from google.cloud import pubsub_v1, speech\n"
        "def send():\n    pubsub_v1.PublisherClient().publish('projects/p/topics/t', b'')\n"
        "class Voice:\n    def __init__(self, client: speech.Client):\n"
        "        self._client = client\n"
        "    def say(self):\n        self._client.speak()\n"
        "Voice(speech.Client.make()).say()\n"
    )

    api.analyze(project, options=api.AnalyzeOptions(workspace_dir=tmp_path / "workspace"))

    workspace = DuckDbWorkspace(tmp_path / "workspace" / "workspace.duckdb")
    say = [row for row in workspace.query("bound_receivers") if "#say(" in str(row["caller"])]
    workspace.close()
    assert [row["owner"] for row in say] == ["google/cloud/speech/Client#"]
