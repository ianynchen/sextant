"""A call that reads a deployment-set key by name is the expression `${KEY}` (plan 3 Task 3,
approved N1; rulings R16, R17): `os.getenv("HOST")`, `os.environ["HOST"]` and
`os.environ.get("HOST", "d")` (`value-models/python-environment.yml`). A literal default the
call carries renders as `${KEY:-default}`; a key that is no literal is `non_enumerable`.

Each test scans a small program with the real Python scanner and reads the outbound row's
address, as `test_python_outbound` does."""

import pytest
from resolving import value_index
from test_python_outbound import _CLIENTS, _outbound, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot
from sextant.application.resolve.values.core import Walk
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir


@pytest.fixture(scope="module")
def libraries(orders_fastapi_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-fastapi" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _CLIENTS.items())


_HEAD = "import os\nimport requests\ndef call(var: str) -> None:\n"


def _addresses(tmp_path, libraries, body: str) -> list[tuple[object, ...]]:
    """(peer, path, resolution) of each outbound row of `call`."""
    rows = _outbound(tmp_path, libraries, _HEAD + body)
    return [(row[1], row[2], row[4]) for row in rows]


@pytest.mark.parametrize(
    "read",
    [
        "os.getenv('HOST')",
        "os.getenv('HOST', 'localhost')",
        "os.getenv(key='HOST')",
        "os.getenv('HOST', default='localhost')",
        "os.environ['HOST']",
        "os.environ.get('HOST')",
        "os.environ.get('HOST', 'localhost')",
        "os.environ.get(key='HOST', default='localhost')",
    ],
)
def test_an_environment_read_in_a_url_is_the_key_expression(tmp_path, libraries, read):
    """Every spelling reads `${HOST}`, a literal default
    rendered inside it after the model's separator (plan 3 ruling R25)."""
    key = "HOST:-localhost" if "localhost" in read else "HOST"
    assert _addresses(tmp_path, libraries, f"    requests.get(f'http://{{{read}}}/x')\n") == [
        (None, f"http://${{{key}}}/x", "resolved")
    ]


@pytest.mark.parametrize("read", ["os.getenv('U')", "os.environ['U']", "os.environ.get('U', 'd')"])
def test_an_environment_read_is_the_whole_address(tmp_path, libraries, read):
    """R17: an argument that is a call's result resolves through the same walk as any value."""
    key = "U:-d" if "'d'" in read else "U"
    assert _addresses(tmp_path, libraries, f"    requests.get({read})\n") == [
        (None, f"${{{key}}}", "resolved")
    ]


@pytest.mark.parametrize("read", ["os.getenv(var)", "os.environ[var]", "os.environ.get(var, 'd')"])
def test_a_key_that_is_no_literal_is_unresolved(tmp_path, libraries, read):
    rows = _addresses(tmp_path, libraries, f"    requests.get(f'http://{{{read}}}/x')\n")
    assert all(resolution != "resolved" for _, _, resolution in rows)
    assert all("${" not in str(path) for _, path, _ in rows)


def test_a_default_after_or_is_the_value_where_the_read_is_false(tmp_path, libraries):
    """`os.getenv("K") or "d"` carries no default in the read: the key's expression never
    takes `d` (`${K}`, not `${K:-dflt}`). The `or` is a test (design 2026-12-03 §4c.1, ruled
    2026-12-03): the host is the read where `K` is set and not empty, and `dflt` where it is
    not, each on its own path; a deployment decides which, so both rows stay, each one of two
    values: `narrowed` (ruling R17)."""
    rows = _addresses(
        tmp_path,
        libraries,
        "    requests.get('http://' + (os.getenv('K') or 'dflt') + '/x')\n",
    )
    assert rows == [("dflt", "/x", "narrowed"), (None, "http://${K}/x", "narrowed")]


# --- The entry form --------------------------------------------------------------------------


def _loaded(directory, text: str):
    from sextant.ingress.catalogs.yaml_source import YamlCatalogSource

    (directory / "value-models").mkdir()
    (directory / "value-models" / "invented.yml").write_text(text, encoding="utf-8")
    return YamlCatalogSource(directory).environment_reads()


def test_a_text_parameter_joined_into_another_text_is_still_read(tmp_path, libraries):
    """Rule 7 in Python (ruled 2026-11-26): no call can change a `str`, so `key + "_FILE"`
    handed to a call before the read is no hand-off of `key` (healthchecks' `envsecret`)."""
    body = (
        "    requests.get(read('U'))\n"
        "def read(key: str) -> str | None:\n"
        "    os.getenv(key + '_FILE')\n"
        "    return os.getenv(key)\n"
    )
    assert _addresses(tmp_path, libraries, body) == [(None, "${U}", "resolved")]


def test_the_shipped_entries_read_as_the_typeshed_symbols():
    from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
    from sextant.resources import catalogs_dir

    found = {
        (entry["owner"], entry["method"])
        for entry in YamlCatalogSource(catalogs_dir()).environment_reads()
    }
    assert found == {
        ("os#", "getenv"),
        ("os/_Environ#", "__getitem__"),
        ("os/_Environ#", "get"),
        ("os/_Environ#", "setdefault"),
        *(
            (f"environs/{owner}#", method)
            for owner in ("Env", "FileAwareEnv")
            for method in ("__call__", "str", "bool", "int", "float", "list", "json")
        ),
    }


@pytest.mark.parametrize(
    "entry",
    [
        "{ owner: os, method: getenv, by: x.md }",  # no name_arg
        "{ owner: os, method: getenv, name_arg: first, by: x.md }",  # not a reference
        "{ owner: os, method: getenv, name_arg: 0, default_arg: -1, by: x.md }",
        "{ owner: os, method: getenv, name_arg: 0 }",  # no probe
        "{ owner: os, method: getenv, name_arg: 0, value: 1, by: x.md }",  # unknown key
    ],
)
def test_a_malformed_environment_read_is_refused(tmp_path, entry):
    from sextant.application.ports.catalogs import CatalogError

    with pytest.raises(CatalogError, match="environment_reads"):
        _loaded(tmp_path, f"id: invented\nenvironment_reads:\n  - {entry}\n")


def test_a_call_stated_twice_is_refused(tmp_path):
    from sextant.application.ports.catalogs import CatalogError

    row = "{ owner: os, method: getenv, name_arg: 0, by: x.md }"
    with pytest.raises(CatalogError, match="twice"):
        _loaded(tmp_path, f"id: invented\nenvironment_reads:\n  - {row}\n  - {row}\n")


def test_a_call_that_reads_no_environment_starts_no_walk(tmp_path, libraries):
    """The object of a call is walked for its class only where the class can say the call is an
    environment read: not for a name no such read has, nor where the binding found the class."""
    program = (
        "class Part:\n    def get(self, name):\n        return name\n"
        "class Held:\n    def __init__(self):\n        self.part = Part()\n"
        "def call(held):\n    held.part.get('a')\n    held.part.items()\n"
        "call(Held())\n"
    )
    index = value_index(
        _resolved(tmp_path, libraries, {"main.py": program}, locked=_CLIENTS),
        returns_arguments=YamlCatalogSource(catalogs_dir()).load()[0].returns_arguments,
    )
    asked = [(site, row) for site, row in index.calls.sites.items() if row["name"] in _READ_ON]

    assert {row["name"] for _, row in asked if row["owner"] is None} == _READ_ON
    for site, row in asked:
        walk = Walk(index, deps=[])
        assert walk.stated.environment_read(site, row, (), ()) is None
        assert walk.computes == 0


_READ_ON = {"get", "items"}
