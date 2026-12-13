"""Django REST Framework: viewsets on a router, class views and `@api_view` functions.

`router.register('users', Users)` gives one row for each action method the viewset class
defines (`list`, `create` at the registered path; `retrieve`, `update`, `partial_update`,
`destroy` at the item path) and for each `@action` method, below the Django prefixes the
router's `urls` are mounted at. Each test writes a small program and runs the real pipeline
with the shipped catalogs (`test_django_routes._resolved`), against the Django REST Framework
that `fixtures/orders-django` locks. The rules are measured in `scripts/probes/django_rules.md`,
section "Django REST Framework".
"""

from pathlib import Path

import pytest
import test_django_routes
from test_django_routes import _resolved

from fixture_python import FIXTURES
from sextant.application.ports.catalogs import CatalogError
from sextant.application.ports.detector import LibraryRoot
from sextant.application.resolve.engines import fluent
from sextant.application.resolve.shapes.chain_words import HANDLER_THROUGH
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

orders_django_env = test_django_routes.orders_django_env

_LOCKED = {**test_django_routes._LOCKED, "djangorestframework": "3.18.3"}
_HEAD = (
    "from django.urls import include, path\n"
    "from rest_framework import generics, mixins, routers, views, viewsets\n"
    "from rest_framework.decorators import action, api_view\n"
    "from rest_framework.response import Response\n"
)
_PLAIN = (
    "class Plain(viewsets.ViewSet):\n"
    "    def list(self, request):\n        return Response()\n"
    "    def destroy(self, request, pk=None):\n        return Response()\n"
    "    def helper(self):\n        return 1\n"
)
_MOUNTED = "urlpatterns = [path('api/', include(router.urls))]\n"


@pytest.fixture(scope="module")
def libraries(orders_django_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-django" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED.items())


@pytest.fixture(autouse=True)
def _locked(monkeypatch):
    monkeypatch.setattr(test_django_routes, "_LOCKED", _LOCKED)


def _rows(tmp_path: Path, libraries, files: dict[str, str] | str) -> list[tuple[object, ...]]:
    """Every row, as method, path, the handler's class and method, and the resolution."""
    if isinstance(files, str):
        files = {"urls.py": _HEAD + files}
    workspace = _resolved(tmp_path, libraries, files)
    return sorted(
        (
            str(row["method"]),
            str(row["path"]),
            None
            if row["handler"] is None
            else str(row["handler"]).rsplit("/", 1)[-1].split("(")[0],
            row["resolution"],
        )
        for row in workspace.query("endpoints")
    )


def test_a_class_view_serves_the_methods_it_defines(tmp_path: Path, libraries):
    """`APIView.dispatch` looks the method up as `View.dispatch` does: a subclass serves the
    method functions it has, a generic view those of the library class."""
    rows = _rows(
        tmp_path,
        libraries,
        "class V(views.APIView):\n"
        "    def get(self, request):\n        return Response()\n"
        "    def post(self, request):\n        return Response()\n"
        "class L(generics.ListCreateAPIView):\n    queryset = None\n"
        "urlpatterns = [path('v/', V.as_view()), path('l/', L.as_view())]\n",
    )

    assert rows == [
        ("GET", "/l/", "ListCreateAPIView#get", "resolved"),
        ("GET", "/v/", "V#get", "resolved"),
        ("POST", "/l/", "ListCreateAPIView#post", "resolved"),
        ("POST", "/v/", "V#post", "resolved"),
    ]


def test_an_api_view_function_serves_the_methods_its_decorator_lists(tmp_path: Path, libraries):
    """`@api_view(['GET', 'PUT'])` serves those; `@api_view()` serves GET (probe)."""
    rows = _rows(
        tmp_path,
        libraries,
        "@api_view(['GET', 'PUT'])\ndef two(request):\n    return Response()\n"
        "@api_view()\ndef bare(request):\n    return Response()\n"
        "@api_view(http_method_names=['post'])\ndef lower(request):\n    return Response()\n"
        "urlpatterns = [path('two/', two), path('bare/', bare), path('lower/', lower)]\n",
    )

    assert rows == [
        ("GET", "/bare/", "urls#bare", "resolved"),
        ("GET", "/two/", "urls#two", "resolved"),
        ("POST", "/lower/", "urls#lower", "resolved"),
        ("PUT", "/two/", "urls#two", "resolved"),
    ]


_USERS = (
    "class Users(viewsets.ModelViewSet):\n"
    "    queryset = None\n"
    "    @action(detail=True, methods=['post', 'delete'], url_path='set-password')\n"
    "    def set_password(self, request, pk=None):\n        return Response()\n"
    "    @action(detail=False)\n"
    "    def recent(self, request):\n        return Response()\n"
)


def test_a_viewset_on_a_router_is_one_row_for_each_action(tmp_path: Path, libraries):
    """Probe (`SimpleRouter`): `users/` serves `list` and `create`, `users/<pk>/` the four item
    actions, and each `@action` method its own path, below the item where `detail=True`."""
    rows = _rows(
        tmp_path,
        libraries,
        _USERS + "router = routers.DefaultRouter()\n"
        "router.register('users', Users, basename='user')\n" + _MOUNTED,
    )

    assert rows == [
        ("DELETE", "/api/users/<pk>/", "DestroyModelMixin#destroy", "resolved"),
        ("DELETE", "/api/users/<pk>/set-password/", "Users#set_password", "resolved"),
        ("GET", "/api/users/", "ListModelMixin#list", "resolved"),
        ("GET", "/api/users/<pk>/", "RetrieveModelMixin#retrieve", "resolved"),
        ("GET", "/api/users/recent/", "Users#recent", "resolved"),
        ("PATCH", "/api/users/<pk>/", "UpdateModelMixin#partial_update", "resolved"),
        ("POST", "/api/users/", "CreateModelMixin#create", "resolved"),
        ("POST", "/api/users/<pk>/set-password/", "Users#set_password", "resolved"),
        ("PUT", "/api/users/<pk>/", "UpdateModelMixin#update", "resolved"),
    ]


def test_a_viewset_serves_only_the_actions_it_has(tmp_path: Path, libraries):
    """Probe: a route whose actions the class does not have is not made. A viewset registered
    at the empty path serves the mount path itself and `<pk>/` below it."""
    rows = _rows(
        tmp_path,
        libraries,
        _PLAIN + "router = routers.SimpleRouter()\n"
        "router.register('plain', Plain, basename='plain')\n"
        "router.register('', Plain, basename='empty')\n" + _MOUNTED,
    )

    assert rows == [
        ("DELETE", "/api/<pk>/", "Plain#destroy", "resolved"),
        ("DELETE", "/api/plain/<pk>/", "Plain#destroy", "resolved"),
        ("GET", "/api/", "Plain#list", "resolved"),
        ("GET", "/api/plain/", "Plain#list", "resolved"),
    ]


def test_an_action_of_a_base_class_and_one_below_another_decorator_are_routes(
    tmp_path: Path, libraries
):
    """An `@action` method a project base class defines is the subclass's route; a decorator
    written above or below `@action` leaves it one."""
    rows = _rows(
        tmp_path,
        libraries,
        "def marked(function):\n    return function\n"
        "class Base(viewsets.GenericViewSet):\n"
        "    @action(detail=True, methods=['get', 'post'])\n"
        "    def notes(self, request, pk=None):\n        return Response()\n"
        "class Child(mixins.CreateModelMixin, Base):\n"
        "    @marked\n"
        "    @action(detail=False)\n"
        "    def above(self, request):\n        return Response()\n"
        "    @action(detail=False)\n"
        "    @marked\n"
        "    def below(self, request):\n        return Response()\n"
        "router = routers.SimpleRouter()\nrouter.register('c', Child, basename='c')\n" + _MOUNTED,
    )

    assert rows == [
        ("GET", "/api/c/<pk>/notes/", "Base#notes", "resolved"),
        ("GET", "/api/c/above/", "Child#above", "resolved"),
        ("GET", "/api/c/below/", "Child#below", "resolved"),
        ("POST", "/api/c/", "CreateModelMixin#create", "resolved"),
        ("POST", "/api/c/<pk>/notes/", "Base#notes", "resolved"),
    ]


def test_an_action_whose_methods_are_not_read_names_no_method(tmp_path: Path, libraries):
    rows = _rows(
        tmp_path,
        libraries,
        "import os\n"
        "class Odd(viewsets.GenericViewSet):\n"
        "    @action(detail=False, methods=os.environ['M'].split())\n"
        "    def odd(self, request):\n        return Response()\n"
        "router = routers.SimpleRouter()\nrouter.register('o', Odd, basename='o')\n" + _MOUNTED,
    )

    assert rows == [("None", "/api/o/odd/", "Odd#odd", "unresolved")]


def test_a_class_that_sets_its_lookup_field_is_partial(tmp_path: Path, libraries):
    """Probe: `lookup_field = 'slug'` makes the item path `<slug>/`. The field is not read, so
    no row of the class is surer than `partial`."""
    rows = _rows(
        tmp_path,
        libraries,
        "class RO(viewsets.ReadOnlyModelViewSet):\n    queryset = None\n"
        "    lookup_field = 'slug'\n"
        "router = routers.SimpleRouter()\nrouter.register('ro', RO, basename='ro')\n" + _MOUNTED,
    )

    assert rows == [
        ("GET", "/api/ro/", "ListModelMixin#list", "partial"),
        ("GET", "/api/ro/<pk>/", "RetrieveModelMixin#retrieve", "partial"),
    ]


_ROUTERS = (
    "from rest_framework.routers import DefaultRouter\n"
    "class Changed(DefaultRouter):\n"
    "    def get_lookup_regex(self, viewset, lookup_prefix=''):\n        return 'x'\n"
    "class Bare(DefaultRouter):\n    pass\n"
)


def test_the_layouts_a_router_is_put_below_a_list_by(tmp_path: Path, libraries):
    """`urlpatterns = router.urls` in a module another list includes, `include(router.urls)`
    in a nested module, and `include((router.urls, 'app'), namespace=...)`: each is below
    every prefix on the way from the root. A router of a project class that defines a method
    gives `partial` rows (it may change the routes); one of an empty subclass does not."""
    rows = _rows(
        tmp_path,
        libraries,
        {
            "urls.py": "from django.urls import include, path\n"
            "urlpatterns = [path('api/d/', include('app.api.urls')),"
            " path('api/w/', include('app.w'))]\n",
            "routers.py": _ROUTERS,
            "api/__init__.py": "",
            "api/views.py": "from rest_framework import viewsets\n"
            "from rest_framework.response import Response\n" + _PLAIN,
            "api/urls.py": "from app.routers import Changed\nfrom . import views\n"
            "router = Changed()\nrouter.register('plain', views.Plain, basename='p')\n"
            "urlpatterns = router.urls\n",
            "w.py": "from django.urls import include, path\n"
            "from rest_framework.routers import SimpleRouter\n"
            "from app.api.views import Plain\nfrom app.routers import Bare\n"
            "router = SimpleRouter()\nrouter.register('p', Plain, basename='p')\n"
            "bare = Bare()\nbare.register('b', Plain, basename='b')\n"
            "urlpatterns = [path('v1/', include(router.urls)),"
            " path('v2/', include((router.urls, 'app'), namespace='x')),"
            " path('v3/', include(bare.urls))]\n",
        },
    )

    assert rows == [
        ("DELETE", "/api/d/plain/<pk>/", "Plain#destroy", "partial"),
        ("DELETE", "/api/w/v1/p/<pk>/", "Plain#destroy", "resolved"),
        ("DELETE", "/api/w/v2/p/<pk>/", "Plain#destroy", "resolved"),
        ("DELETE", "/api/w/v3/b/<pk>/", "Plain#destroy", "resolved"),
        ("GET", "/api/d/plain/", "Plain#list", "partial"),
        ("GET", "/api/w/v1/p/", "Plain#list", "resolved"),
        ("GET", "/api/w/v2/p/", "Plain#list", "resolved"),
        ("GET", "/api/w/v3/b/", "Plain#list", "resolved"),
    ]


def test_a_router_no_list_holds_is_behind_the_hole(tmp_path: Path, libraries):
    """A router whose `urls` no list that the root reaches holds serves nothing that is read:
    behind `<prefix>`, `partial`, as a Django list no root reaches."""
    rows = _rows(
        tmp_path,
        libraries,
        _PLAIN + "router = routers.SimpleRouter()\n"
        "router.register('plain', Plain, basename='plain')\nurlpatterns = []\n",
    )

    assert rows == [
        ("DELETE", "/<prefix>plain/<pk>/", "Plain#destroy", "partial"),
        ("GET", "/<prefix>plain/", "Plain#list", "partial"),
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('  item_segment: "<pk>"\n', ""),
        ("item_from: { arg: 1, keyword: detail } }", "item_from: detail }"),
        ("{ name: retrieve, method: GET, item: true }", "{ name: retrieve, method: GET, item: 1 }"),
    ],
    ids=["an item entry with no item segment", "a member route part", "an item that is no flag"],
)
def test_a_class_dispatch_table_that_is_not_well_formed_is_refused(old: str, new: str):
    source = YamlCatalogSource(catalogs_dir())
    (catalog,) = (c for c in source.load() if c.id == "django-rest-framework")
    text = (catalogs_dir() / "django-rest-framework.yml").read_text(encoding="utf-8")
    assert old in text
    import yaml

    matches = yaml.safe_load(text.replace(old, new))["matches"]
    with pytest.raises(CatalogError, match="`fluent` style"):
        fluent.catalog_words.class_dispatch_of(
            matches, catalog, [{"captures": {HANDLER_THROUGH: 1}}]
        )


def test_the_arguments_of_an_action_are_read_by_position_too(tmp_path: Path, libraries):
    """`action(methods=None, detail=None, url_path=None, ...)`: `@action(['post'], True)` is
    POST below the item. An empty `url_path` is the method's name."""
    rows = _rows(
        tmp_path,
        libraries,
        "class A(viewsets.GenericViewSet):\n"
        "    @action(['post'], True, 'run-it')\n"
        "    def run(self, request, pk=None):\n        return Response()\n"
        "    @action(detail=False, url_path='')\n"
        "    def named(self, request):\n        return Response()\n"
        "router = routers.SimpleRouter()\nrouter.register('a', A, basename='a')\n" + _MOUNTED,
    )

    assert rows == [
        ("GET", "/api/a/named/", "A#named", "resolved"),
        ("POST", "/api/a/<pk>/run-it/", "A#run", "resolved"),
    ]


@pytest.mark.parametrize(
    "router",
    [
        "router = routers.SimpleRouter(trailing_slash=False)\n",
        "class Own(routers.SimpleRouter):\n    routes = []\nrouter = Own()\n",
    ],
    ids=["a router built with an argument", "a router class that writes a field"],
)
def test_a_router_the_catalog_does_not_describe_gives_partial_rows(
    tmp_path: Path, libraries, router: str
):
    """Probe: `trailing_slash=False` leaves the `/` out; a subclass that writes `routes` has
    another rule table. Neither is read, so no row is surer than `partial`."""
    rows = _rows(
        tmp_path,
        libraries,
        _PLAIN + router + "router.register('p', Plain, basename='p')\n" + _MOUNTED,
    )

    assert {row[3] for row in rows} == {"partial"}


@pytest.mark.declines("django-rest-framework")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_register_on_anything_but_a_router_derives_nothing(tmp_path: Path, libraries):
    """A `register` call on the module's own class is a call on no router type."""
    rows = _rows(
        tmp_path,
        libraries,
        _PLAIN + "class Registry:\n    def register(self, prefix, viewset):\n        return None\n"
        "registry = Registry()\nregistry.register('plain', Plain)\nurlpatterns = []\n",
    )

    assert rows == []


@pytest.mark.parametrize(
    ("imports", "made"),
    [
        ("from rest_framework.routers import DefaultRouter\n", "DefaultRouter()"),
        ("from rest_framework import routers\n", "routers.DefaultRouter()"),
    ],
    ids=["the class by its name", "the class as a member of its module"],
)
def test_a_router_built_in_another_file_is_below_the_mount_of_its_urls(
    tmp_path: Path, libraries, imports: str, made: str
):
    """`from app.api import router`, `include(router.urls)`: the name holds the router its
    file builds (R23), so the read of `urls` is that router."""
    rows = _rows(
        tmp_path,
        libraries,
        {
            "api.py": "from rest_framework import viewsets\n"
            "from rest_framework.response import Response\n"
            + imports
            + _PLAIN
            + f"router = {made}\nrouter.register('p', Plain, basename='p')\n",
            "urls.py": "from django.urls import include, path\nfrom app.api import router\n"
            "urlpatterns = [path('api/', include(router.urls))]\n",
        },
    )

    assert rows == [
        ("DELETE", "/api/p/<pk>/", "Plain#destroy", "resolved"),
        ("GET", "/api/p/", "Plain#list", "resolved"),
    ]


def test_a_viewset_action_has_the_query_values_it_reads(tmp_path: Path, libraries):
    """`request.query_params` is Django's `GET` (probe, "Request reads"); the action's
    `request` parameter has no written class."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HEAD + "class Plain(viewsets.ViewSet):\n"
            "    def list(self, request):\n"
            "        request.query_params.get('q')\n        request.query_params['page']\n"
            "        return Response()\n"
            "router = routers.SimpleRouter()\nrouter.register('plain', Plain, basename='plain')\n"
            + _MOUNTED
        },
    )

    assert sorted(
        (row["kind"], row["name"], row["requirement"])
        for row in workspace.query("endpoint_metadata")
        if row["direction"] == "inbound" and row["kind"] == "query"
    ) == [("query", "page", "required"), ("query", "q", None)]


def test_a_viewset_action_has_the_django_reads_too(tmp_path: Path, libraries):
    """The DRF request hands `GET` and `headers` on to the Django request."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HEAD + "class Plain(viewsets.ViewSet):\n"
            "    def list(self, request):\n"
            "        request.GET.get('q')\n        request.headers['X-A']\n"
            "        return Response()\n"
            "router = routers.SimpleRouter()\nrouter.register('plain', Plain, basename='plain')\n"
            + _MOUNTED
        },
    )

    assert sorted(
        (row["kind"], row["name"], row["requirement"])
        for row in workspace.query("endpoint_metadata")
        if row["direction"] == "inbound"
    ) == [("header", "X-A", "required"), ("query", "q", None)]
