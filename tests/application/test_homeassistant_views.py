"""Home Assistant view classes (`catalogs/homeassistant-views.yml`): `register_view(V)` gives
one row for each method function of `V`, at the path its field `url` holds, and at each member
of `extra_urls`.

Each test writes a small program with the two Home Assistant classes the catalog names, cut
down to what the rules read, and runs the real pipeline (`test_fastapi_routes._resolved`).
"""

import pytest
from test_fastapi_routes import _bare, _resolved
from test_python_outbound import _CLIENTS

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_HELPERS = (
    "from aiohttp import web\n"
    "class HomeAssistantView:\n"
    "    url: str | None = None\n"
    "    extra_urls: list[str] = []\n"
    "    def register(self, hass, app, router):\n"
    "        pass\n"
)
_SERVER = (
    "class HomeAssistantHTTP:\n"
    "    def register_view(self, view):\n"
    "        if isinstance(view, type):\n"
    "            view = view()\n"
    "        view.register(None, None, None)\n"
)
_HEAD = (
    "from homeassistant.helpers.http import HomeAssistantView\n"
    "from homeassistant.components.http.server import HomeAssistantHTTP\n"
    "from homeassistant.const import URL_API\n"
    "http = HomeAssistantHTTP()\n"
)


@pytest.fixture(scope="module")
def libraries(orders_fastapi_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-fastapi" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _CLIENTS.items())


def _rows(tmp_path, libraries, body: str) -> list[tuple[object, ...]]:
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "__init__.py": "",
            "helpers/__init__.py": "",
            "helpers/http.py": _HELPERS,
            "components/__init__.py": "",
            "components/http/__init__.py": "",
            "components/http/server.py": _SERVER,
            "const.py": "URL_API = '/api/'\n",
            "views.py": _HEAD + body,
        },
        locked=_CLIENTS,
        package="homeassistant",
    )
    return sorted(
        (
            row["method"] or "",
            row["path"],
            _bare(row["handler"]) if row["handler"] else None,
            row["resolution"],
        )
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "homeassistant-views"
    )


def test_a_view_class_is_one_row_for_each_method_function_at_its_url(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        "class Status(HomeAssistantView):\n"
        "    url = '/api/status'\n"
        "    def get(self, request):\n"
        "        return 1\n"
        "    async def post(self, request):\n"
        "        return 2\n"
        "    def helper(self):\n"
        "        return 3\n"
        "http.register_view(Status)\n",
    ) == [
        ("GET", "/api/status", "homeassistant/views/Status#get(sig_", "resolved"),
        ("POST", "/api/status", "homeassistant/views/Status#post(sig_", "resolved"),
    ]


def test_a_view_object_is_its_class(tmp_path, libraries):
    """`register_view` makes an object from a class, so an object gives the same rows."""
    assert _rows(
        tmp_path,
        libraries,
        "class Calendars(HomeAssistantView):\n"
        "    url = '/api/calendars'\n"
        "    def __init__(self, component):\n"
        "        self.component = component\n"
        "    async def get(self, request):\n"
        "        return 1\n"
        "http.register_view(Calendars(None))\n",
    ) == [("GET", "/api/calendars", "homeassistant/views/Calendars#get(sig_", "resolved")]


def test_the_url_is_read_through_a_name_and_from_a_base_class(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        "class Api(HomeAssistantView):\n"
        "    url = URL_API\n"
        "    def get(self, request):\n"
        "        return 1\n"
        "class Base(HomeAssistantView):\n"
        "    url = '/api/flow'\n"
        "class Flow(Base):\n"
        "    def post(self, request):\n"
        "        return 2\n"
        "http.register_view(Api)\n"
        "http.register_view(Flow)\n",
    ) == [
        ("GET", "/api/", "homeassistant/views/Api#get(sig_", "resolved"),
        ("POST", "/api/flow", "homeassistant/views/Flow#post(sig_", "resolved"),
    ]


def test_each_extra_url_is_one_more_path(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        "class Camera(HomeAssistantView):\n"
        "    url = '/api/camera/{entity_id}'\n"
        "    extra_urls = ['/api/camera_old/{entity_id}', '/api/cam/{entity_id}']\n"
        "    def get(self, request, entity_id):\n"
        "        return 1\n"
        "http.register_view(Camera)\n",
    ) == [
        ("GET", "/api/cam/{entity_id}", "homeassistant/views/Camera#get(sig_", "resolved"),
        ("GET", "/api/camera/{entity_id}", "homeassistant/views/Camera#get(sig_", "resolved"),
        ("GET", "/api/camera_old/{entity_id}", "homeassistant/views/Camera#get(sig_", "resolved"),
    ]


def test_a_url_with_a_part_not_read_is_partial(tmp_path, libraries):
    rows = _rows(
        tmp_path,
        libraries,
        "import os\n"
        "class Hook(HomeAssistantView):\n"
        "    url = f\"/api/hook/{os.environ['HOOK']}\"\n"
        "    def post(self, request):\n"
        "        return 1\n"
        "http.register_view(Hook)\n",
    )
    assert [(method, resolution) for method, _, _, resolution in rows] == [("POST", "partial")]


def test_a_view_with_a_generic_base_keeps_its_methods(tmp_path, libraries):
    """`class _Base(HomeAssistantView, Generic[T])`: `Generic` adds no methods and is no
    parent the scanner writes, so the order holds no class that was not read."""
    assert _rows(
        tmp_path,
        libraries,
        "from typing import Generic, TypeVar\n"
        "T = TypeVar('T')\n"
        "class Base(HomeAssistantView, Generic[T]):\n"
        "    def __init__(self, manager: T):\n"
        "        self.manager = manager\n"
        "class Flow(Base[int]):\n"
        "    url = '/api/flow'\n"
        "    async def post(self, request):\n"
        "        return 1\n"
        "http.register_view(Flow(1))\n",
    ) == [("POST", "/api/flow", "homeassistant/views/Flow#post(sig_", "resolved")]


@pytest.mark.declines("homeassistant-views")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_register_view_on_another_class_derives_nothing(tmp_path, libraries):
    """`register_view` on a class of the module that is not Home Assistant's server."""
    assert (
        _rows(
            tmp_path,
            libraries,
            "class Status(HomeAssistantView):\n"
            "    url = '/api/status'\n"
            "    def get(self, request):\n"
            "        return 1\n"
            "class Other:\n"
            "    def register_view(self, view):\n"
            "        return None\n"
            "Other().register_view(Status)\n",
        )
        == []
    )


def test_a_view_has_its_own_url_not_a_subclass_or_a_parents(tmp_path, libraries):
    """Review of 2026-12-02 (Critical): the url of a class is the one its own class body
    writes, or the nearest parent's; never a subclass's, and a subclass's never its parent's."""
    assert _rows(
        tmp_path,
        libraries,
        "class Upload(HomeAssistantView):\n"
        "    url = '/api/backup/upload'\n"
        "    async def post(self, request):\n"
        "        return 1\n"
        "class OnboardingUpload(Upload):\n"
        "    url = '/api/onboarding/backup/upload'\n"
        "http.register_view(Upload)\n"
        "http.register_view(OnboardingUpload())\n",
    ) == [
        ("POST", "/api/backup/upload", "homeassistant/views/Upload#post(sig_", "resolved"),
        (
            "POST",
            "/api/onboarding/backup/upload",
            "homeassistant/views/Upload#post(sig_",
            "resolved",
        ),
    ]


def test_a_url_written_per_object_is_not_read(tmp_path, libraries):
    """Review of 2026-12-02 (Major): `self.url = ...` in `__init__` is a value per object; it
    is not read here, so no other registration's value is given."""
    rows = _rows(
        tmp_path,
        libraries,
        "class Edit(HomeAssistantView):\n"
        "    url = '/api/default'\n"
        "    def __init__(self, component):\n"
        "        self.url = f'/api/config/{component}'\n"
        "    async def get(self, request):\n"
        "        return 1\n"
        "http.register_view(Edit('a'))\n"
        "http.register_view(Edit('b'))\n",
    )
    assert {(method, path, resolution) for method, path, _, resolution in rows} == {
        ("GET", None, "unresolved")
    }
