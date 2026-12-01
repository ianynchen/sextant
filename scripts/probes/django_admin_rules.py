"""Django admin's routing rules, measured (the `django-admin.yml` catalog).

Run as `fixtures/orders-django/.venv/bin/python -I scripts/probes/django_admin_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
"""

import importlib.metadata
import pathlib
import sys
import tempfile

import django
from django.conf import settings

settings.configure(
    INSTALLED_APPS=[
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.admin",
        "shop.api",
        "shop.auth.apps.ShopAuthConfig",
    ],
    ROOT_URLCONF=__name__,
)

# Two apps written to a temporary directory: `shop.api` with no config class, and `shop.auth`
# whose config class writes a label that is not the last part of its name.
root = pathlib.Path(tempfile.mkdtemp())
for name, text in {
    "shop/__init__.py": "",
    "shop/api/__init__.py": "",
    "shop/api/models.py": (
        "from django.db import models\n"
        "class Check(models.Model):\n    pass\n"
        "class Moved(models.Model):\n"
        "    class Meta:\n        app_label = 'shop_auth'\n"
    ),
    "shop/auth/__init__.py": "",
    "shop/auth/apps.py": (
        "from django.apps import AppConfig\n"
        "class ShopAuthConfig(AppConfig):\n"
        "    name = 'shop.auth'\n    label = 'shop_auth'\n"
    ),
    # Not a `models` module: the app is the one whose name starts the module's.
    "shop/auth/things.py": ("from django.db import models\nclass Role(models.Model):\n    pass\n"),
}.items():
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")
sys.path.insert(0, str(root))
django.setup()

from django.contrib import admin
from django.contrib.admin.sites import AdminSite
from shop.api.models import Check, Moved
from shop.auth.things import Role

print("django", importlib.metadata.version("django"))


def rule(text: str) -> None:
    print("RULE:", text)


class ChecksAdmin(admin.ModelAdmin):
    pass


def routes(site: AdminSite, start: str) -> dict[str, str]:
    """`{route: view name}` of the patterns of `site` whose route starts with `start`."""
    found = {}
    for pattern in site.get_urls():
        for inner in getattr(pattern, "url_patterns", ()):
            route = str(pattern.pattern) + str(inner.pattern)
            if route.startswith(start):
                found[route] = getattr(inner.callback, "__name__", "?")
    return found


site = AdminSite()
site.register(Check, ChecksAdmin)
assert routes(site, "api/check/") == {
    "api/check/": "changelist_view",
    "api/check/add/": "add_view",
    "api/check/<path:object_id>/history/": "history_view",
    "api/check/<path:object_id>/delete/": "delete_view",
    "api/check/<path:object_id>/change/": "change_view",
    "api/check/<path:object_id>/": "view",
}
rule("a registered model gives six routes below `<app label>/<model name>/`")
last = [p for p in ChecksAdmin(Check, site).get_urls() if str(p.pattern) == "<path:object_id>/"]
assert type(last[0].callback.view_class).__name__ == "type"
assert last[0].callback.view_class.__name__ == "RedirectView"
rule("the route `<path:object_id>/` is a library redirect view, no method of the admin class")

assert Check._meta.model_name == "check" and Check._meta.app_label == "api"
rule(
    "the model name is the class name in lower case; the label of an app with no config class is the last part of its package"
)
site.register(Role)
assert Role._meta.app_label == "shop_auth" and "shop_auth/role/" in routes(site, "shop_auth/")
rule(
    "the app of a model is the one whose name is the longest start of the model's module; a config class's `label` is the app label"
)
site.register(Moved)
assert "shop_auth/moved/" in routes(site, "shop_auth/")
rule("`Meta.app_label` on the model is the app label")
assert routes(site, "shop_auth/role/")["shop_auth/role/"] == "changelist_view"
rule("a registration with no admin class uses `ModelAdmin`: the same six routes")

for name in ("changelist_view", "add_view", "change_view", "delete_view", "history_view"):
    source = getattr(admin.ModelAdmin, name)
    assert "http_method_names" not in source.__code__.co_names
    assert "require_http_methods" not in source.__code__.co_names
wrapped = ChecksAdmin(Check, site).get_urls()[0].callback
assert not hasattr(wrapped, "http_method_names")
rule("no admin view tests the request method before it runs: each route serves any method")

assert admin.site is django.contrib.admin.sites.site
assert isinstance(admin.site, AdminSite)
registered = admin.register(Check)(ChecksAdmin)
assert registered is ChecksAdmin and admin.site.is_registered(Check)
rule(
    "`django.contrib.admin.site` is one site object; `@admin.register(Model)` registers on it and hands the class back"
)
other = AdminSite(name="other")
admin.register(Role, site=other)(type("RolesAdmin", (admin.ModelAdmin,), {}))
assert other.is_registered(Role) and not admin.site.is_registered(Role)
rule("`@admin.register(Model, site=s)` registers on `s`, not on the default site")
urls = admin.site.urls
assert urls[0] == admin.site.get_urls() or len(urls[0]) == len(admin.site.get_urls())
assert urls[1:] == ("admin", "admin")
rule(
    "`site.urls` is `(the site's routes, 'admin', the site's name)`, the value `path(prefix, site.urls)` takes"
)
site_routes = {str(p.pattern) for p in AdminSite().get_urls()}
assert {
    "",
    "login/",
    "logout/",
    "password_change/",
    "password_change/done/",
    "autocomplete/",
    "jsi18n/",
    "r/<path:content_type_id>/<path:object_id>/",
} <= site_routes
rule(
    "the site serves routes of its own (index, login, logout, password change, autocomplete, jsi18n, the shortcut), not stated by the catalog"
)


class OwnUrls(admin.ModelAdmin):
    def get_urls(self):
        return []


site.unregister(Check)
site.register(Check, OwnUrls)
assert routes(site, "api/check/") == {}
rule("an admin class that defines `get_urls` builds its own route list, not stated by the catalog")

print("OK")
