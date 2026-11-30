"""Django REST Framework's routing rules, measured (the `django-rest-framework.yml` catalog).

Run as `fixtures/orders-django/.venv/bin/python -I scripts/probes/django_rest_framework_rules.py`.
Every rule is an `assert`; the run prints the versions, one `RULE:` line per rule, then `OK`.
"""

import importlib.metadata

import django
from django.conf import settings

settings.configure(
    INSTALLED_APPS=["django.contrib.contenttypes", "django.contrib.auth", "rest_framework"],
    ROOT_URLCONF=__name__,
)
django.setup()

from rest_framework import generics, mixins, routers, views, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.response import Response

print("djangorestframework", importlib.metadata.version("djangorestframework"))
print("django", importlib.metadata.version("django"))


class Users(viewsets.ModelViewSet):
    queryset = None

    @action(detail=True, methods=["post", "delete"], url_path="set-password")
    def set_password(self, request, pk=None):
        return Response()

    @action(detail=False)
    def recent(self, request):
        return Response()


class ReadOnly(viewsets.ReadOnlyModelViewSet):
    queryset = None
    lookup_field = "slug"


class Plain(viewsets.ViewSet):
    def list(self, request):
        return Response()

    def destroy(self, request, pk=None):
        return Response()


class Creates(mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = None


class V(views.APIView):
    def get(self, request):
        return Response()

    def post(self, request):
        return Response()


class L(generics.ListCreateAPIView):
    queryset = None


@api_view(["GET", "PUT"])
def two(request):
    return Response()


@api_view()
def bare(request):
    return Response()


def table(router) -> dict[str, dict[str, str]]:
    """Each route of `router` that is no format-suffix twin: its pattern -> {method: action}."""
    return {
        str(url.pattern): dict(sorted(url.callback.actions.items()))
        for url in router.urls
        if getattr(url.callback, "actions", None) and "format" not in str(url.pattern)
    }


def rule(text: str) -> None:
    print("RULE:", text)


simple = routers.SimpleRouter()
simple.register("users", Users, basename="user")
simple.register("ro", ReadOnly, basename="ro")
simple.register("plain", Plain, basename="plain")
simple.register("creates", Creates, basename="creates")
simple.register("", Plain, basename="empty")
routes = table(simple)

assert routes["^users/$"] == {"get": "list", "post": "create"}
assert routes["^users/(?P<pk>[^/.]+)/$"] == {
    "delete": "destroy",
    "get": "retrieve",
    "patch": "partial_update",
    "put": "update",
}
rule("list and create are at `{prefix}/`; retrieve, update, partial_update, destroy at the item")
assert routes["^users/(?P<pk>[^/.]+)/set-password/$"] == {
    "delete": "set_password",
    "post": "set_password",
}
assert routes["^users/recent/$"] == {"get": "recent"}
rule("an @action is at its url_path, or its name, below the item where detail=True; GET default")
assert routes["^plain/$"] == {"get": "list"}
assert routes["^plain/(?P<pk>[^/.]+)/$"] == {"delete": "destroy"}
assert routes["^creates/$"] == {"post": "create"}
assert not any(pattern.startswith("^creates/(") for pattern in routes)
rule("a route serves only the actions the class has; a route with none is not made")
assert routes["^ro/(?P<slug>[^/.]+)/$"] == {"get": "retrieve"}
rule("lookup_field names the item part")
assert routes["^$"] == {"get": "list"}
assert routes["^(?P<pk>[^/.]+)/$"] == {"delete": "destroy"}
rule("a viewset registered at the empty prefix serves `` and `{item}/`")

no_slash = routers.SimpleRouter(trailing_slash=False)
no_slash.register("plain", Plain, basename="plain")
assert set(table(no_slash)) == {"^plain$", "^plain/(?P<pk>[^/.]+)$"}
rule("trailing_slash=False leaves the `/` after each path out")

default = routers.DefaultRouter()
default.register("plain", Plain, basename="plain")
patterns = [str(url.pattern) for url in default.urls]
assert "^plain/$" in patterns and "^plain\\.(?P<format>[a-z0-9]+)/?$" in patterns
assert "" in patterns
rule("DefaultRouter adds a format-suffix twin of each route and the API root view at ``")

for view, served in ((V.as_view(), ["get", "post"]), (L.as_view(), ["get", "post"])):
    cls = view.cls
    assert [m for m in cls.http_method_names if hasattr(cls, m) and m != "options"] == served
rule("APIView.dispatch runs the method function of the request's method name, as View does")
assert sorted(two.cls.http_method_names) == ["get", "options", "put"]
assert sorted(bare.cls.http_method_names) == ["get", "options"]
rule("@api_view(methods) serves those methods and OPTIONS; @api_view() serves GET")

from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

read = Request(APIRequestFactory().get("/x/", {"q": "1"}))
assert read.query_params is read._request.GET and read.query_params.get("q") == "1"
assert read.query_params.get("absent") is None
try:
    read.query_params["absent"]
except KeyError:
    pass
else:
    raise AssertionError
rule("request.query_params is the Django request's GET: .get never raises, a subscript does")

print("OK")
