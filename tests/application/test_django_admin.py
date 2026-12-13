"""Django admin: model admin classes registered on the site.

`admin.site.register(Model, AdminClass)` and `@admin.register(Model)` give the six routes
Django builds for a model, below `<app label>/<model name>/`. Each test writes a small
program and runs the real pipeline with the shipped catalogs (`test_django_routes._resolved`),
against the Django that `fixtures/orders-django` locks. The rules are measured in
`scripts/probes/django_admin_rules.md`.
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
from sextant.application.resolve.shapes.class_paths import class_label_rules
from sextant.application.resolve.shapes.rooting import router_object_of
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

orders_django_env = test_django_routes.orders_django_env

_MODELS = (
    "from django.db import models\n"
    "class Check(models.Model):\n    name = models.CharField(max_length=9)\n"
)
_ADMIN = (
    "from django.contrib import admin\n"
    "from app.api.models import Check\n"
    "@admin.register(Check)\n"
    "class ChecksAdmin(admin.ModelAdmin):\n    list_display = ('name',)\n"
)
_URLS = (
    "from django.contrib import admin\n"
    "from django.urls import path\n"
    "urlpatterns = [path('admin/', admin.site.urls)]\n"
)


@pytest.fixture(scope="module")
def libraries(orders_django_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-django" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(
        LibraryRoot(name, version, site) for name, version in test_django_routes._LOCKED.items()
    )


def _rows(tmp_path: Path, libraries, files: dict[str, str]) -> list[tuple[object, ...]]:
    """Every row, as method kind, path, the handler's class and method, and the resolution."""
    workspace = _resolved(tmp_path, libraries, {"urls.py": _URLS, **files})
    return sorted(
        (
            str(row["path"]),
            row["method"] or row["method_kind"],
            None
            if row["handler"] is None
            else str(row["handler"]).rsplit("/", 1)[-1].split("(")[0],
            row["resolution"],
        )
        for row in workspace.query("endpoints")
    )


_SIX = [
    ("{}/", "any", "{}#changelist_view"),
    ("{}/<path:object_id>/", "any", None),
    ("{}/<path:object_id>/change/", "any", "{}#change_view"),
    ("{}/<path:object_id>/delete/", "any", "{}#delete_view"),
    ("{}/<path:object_id>/history/", "any", "{}#history_view"),
    ("{}/add/", "any", "{}#add_view"),
]


def _six(path: str, resolution: str = "resolved", owner: str = "ModelAdmin"):
    """The six rows of one model at `path`, the handlers methods of `owner`."""
    return [
        (route.format(path), method, None if handler is None else handler.format(owner), resolution)
        for route, method, handler in _SIX
    ]


# The row the Django catalog gives the mount call itself, which it reads as a route.
_MOUNT = ("/admin/", "any", None, "partial")


def test_a_decorated_admin_class_gives_the_six_routes_of_its_model(tmp_path: Path, libraries):
    """`@admin.register(Check)` on an admin class: the six routes `ModelAdmin.get_urls`
    builds, below the app label and the model name, where `admin.site.urls` is mounted. Each
    serves any method; the redirect route names no handler."""
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": _ADMIN})

    assert rows == sorted([_MOUNT, *_six("/admin/api/check")])


def test_a_registration_on_the_site_names_the_methods_the_class_defines(tmp_path: Path, libraries):
    """`admin.site.register(Model, AdminClass)` is the same registration; a view method the
    class defines is the handler of its route."""
    admin = (
        "from django.contrib import admin\n"
        "from app.api.models import Check\n"
        "class ChecksAdmin(admin.ModelAdmin):\n"
        "    def change_view(self, request, object_id, form_url='', extra_context=None):\n"
        "        return super().change_view(request, object_id)\n"
        "admin.site.register(Check, ChecksAdmin)\n"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": admin})

    expected = [
        row if row[2] != "ModelAdmin#change_view" else (*row[:2], "ChecksAdmin#change_view", row[3])
        for row in _six("/admin/api/check")
    ]
    assert rows == sorted([_MOUNT, *expected])


@pytest.mark.parametrize(
    ("files", "label"),
    [
        # The `label` of the config class whose `name` starts the model's module.
        (
            {
                "api/models.py": _MODELS,
                "api/apps.py": "from django.apps import AppConfig\n"
                "class ApiConfig(AppConfig):\n    name = 'app.api'\n    label = 'shop_api'\n",
            },
            "shop_api",
        ),
        # A config class that writes no label: the last part of its name. The model is in no
        # `models` module.
        (
            {
                "api/things.py": _MODELS,
                "api/apps.py": "from django.apps import AppConfig\n"
                "class ApiConfig(AppConfig):\n    name = 'app.api'\n",
            },
            "api",
        ),
        # `Meta.app_label` on the model wins.
        (
            {
                "api/models.py": _MODELS + "    class Meta:\n        app_label = 'other'\n",
                "api/apps.py": "from django.apps import AppConfig\n"
                "class ApiConfig(AppConfig):\n    name = 'app.api'\n    label = 'shop_api'\n",
            },
            "other",
        ),
        # No config class: the package that holds the `models` package.
        ({"api/models/check.py": _MODELS}, "api"),
    ],
)
def test_the_app_label_is_read_where_the_code_writes_it(
    tmp_path: Path, libraries, files: dict[str, str], label: str
):
    (module,) = (name for name in files if "class Check" in files[name])
    dotted = "app." + module.removesuffix(".py").replace("/", ".")
    admin = _ADMIN.replace("app.api.models", dotted)
    rows = _rows(tmp_path, libraries, {**files, "api/admin.py": admin})

    assert rows == sorted([_MOUNT, *_six(f"/admin/{label}/check")])


def test_a_model_with_no_readable_app_has_a_hole_for_the_label(tmp_path: Path, libraries):
    """No `Meta.app_label`, no config class and no `models` module in the path: the label is
    not read, so the path holds the hole and the rows are `partial`."""
    admin = _ADMIN.replace("app.api.models", "app.things")
    rows = _rows(tmp_path, libraries, {"things.py": _MODELS, "admin.py": admin})

    assert rows == sorted([_MOUNT, *_six("/admin/<label>/check", "partial")])


def test_a_model_of_a_library_is_the_class_its_import_names(tmp_path: Path, libraries):
    """`from django.contrib.auth.models import User`: the module is not read, so the name is
    taken as the class of that name in that module."""
    admin = (
        "from django.contrib import admin\n"
        "from django.contrib.auth.models import User\n"
        "@admin.register(User)\n"
        "class UsersAdmin(admin.ModelAdmin):\n    pass\n"
    )
    rows = _rows(tmp_path, libraries, {"api/admin.py": admin})

    assert rows == sorted([_MOUNT, *_six("/admin/auth/user")])


def test_a_site_that_is_not_mounted_serves_behind_the_hole(tmp_path: Path, libraries):
    rows = _rows(
        tmp_path,
        libraries,
        {"api/models.py": _MODELS, "api/admin.py": _ADMIN, "urls.py": "urlpatterns = []\n"},
    )

    assert rows == _six("/<prefix>api/check", "partial")


def test_a_site_the_program_builds_is_served_where_it_is_mounted(tmp_path: Path, libraries):
    """`site = admin.AdminSite()` is a router object as any other: its registrations are
    served where its `urls` are mounted."""
    urls = (
        "from django.contrib import admin\n"
        "from django.urls import path\n"
        "from app.api.models import Check\n"
        "class ChecksAdmin(admin.ModelAdmin):\n    pass\n"
        "site = admin.AdminSite()\n"
        "site.register(Check, ChecksAdmin)\n"
        "urlpatterns = [path('own/', site.urls)]\n"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "urls.py": urls})

    assert rows == sorted([("/own/", "any", None, "partial"), *_six("/own/api/check")])


def test_a_decorator_that_names_a_site_gives_partial_rows(tmp_path: Path, libraries):
    """`@admin.register(Model, site=other)` registers on `other`, which is not read here."""
    admin = _ADMIN.replace("register(Check)", "register(Check, site=other)").replace(
        "@admin", "other = admin.AdminSite()\n@admin"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": admin})

    assert rows == sorted([_MOUNT, *_six("/admin/api/check", "partial")])


def test_a_site_the_program_puts_in_place_of_the_library_site_gives_partial_rows(
    tmp_path: Path, libraries
):
    """`sites.site = admin.site = OwnSite()`: the registrations are made on an object of a
    class the program writes, which may change the routes, by whichever call registers."""
    own = (
        "from django.contrib import admin\n"
        "from django.contrib.admin import sites\n"
        "class OwnSite(admin.AdminSite):\n"
        "    def each_context(self, request):\n        return {}\n"
        "def patch():\n    sites.site = admin.site = OwnSite()\n"
    )
    rows = _rows(
        tmp_path,
        libraries,
        {"api/models.py": _MODELS, "api/admin.py": _ADMIN, "api/sites.py": own},
    )

    assert rows == sorted([_MOUNT, *_six("/admin/api/check", "partial")])


def test_a_registration_with_no_admin_class_gives_the_routes_of_model_admin(
    tmp_path: Path, libraries
):
    """`admin.site.register(Check)`: Django uses `ModelAdmin` (the handler capture's
    `absent`), so the rows are the six of that class, `resolved`."""
    admin = (
        "from django.contrib import admin\n"
        "from app.api.models import Check\n"
        "admin.site.register(Check)\n"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": admin})

    # No class of the program extends `ModelAdmin` here, so its methods are not read and no
    # row names a handler.
    assert rows == sorted([_MOUNT, *((*row[:2], None, row[3]) for row in _six("/admin/api/check"))])


def test_an_admin_class_that_is_not_read_gives_partial_rows_of_model_admin(
    tmp_path: Path, libraries
):
    """An admin class from a library that was not read (weblate's
    `WeblateApplicationAdmin(ApplicationAdmin)`): the six routes are served, and which methods
    the class replaces is not known, so each row is `partial`."""
    admin = (
        "from django.contrib import admin\n"
        "from oauth2_provider.admin import ApplicationAdmin\n"
        "from app.api.models import Check\n"
        "class ChecksAdmin(ApplicationAdmin):\n    list_display = ('name',)\n"
        "admin.site.register(Check, ChecksAdmin)\n"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": admin})

    assert rows == sorted(
        [_MOUNT, *((*row[:2], None, row[3]) for row in _six("/admin/api/check", "partial"))]
    )


@pytest.mark.declines("django-admin")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_register_on_anything_but_a_site_derives_nothing(tmp_path: Path, libraries):
    """A `register` call on the program's own class is a call on no admin site."""
    registry = (
        "from app.api.models import Check\n"
        "class Registry:\n    def register(self, model, handler=None):\n        return None\n"
        "registry = Registry()\nregistry.register(Check)\n"
    )
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": registry})

    assert rows == [_MOUNT]


@pytest.mark.parametrize(
    "matches",
    [
        {"class_label": [{"nested_class": "Meta"}]},
        {"class_label": [{"package_after": "models"}]},
        {"router_object": {"name": "django.contrib.admin.sites.site"}},
        {"router_object": {"name": "site", "type": "django.contrib.admin.sites.AdminSite"}},
    ],
    ids=["no field", "an unknown entry", "no type", "a name with no module"],
)
def test_a_class_label_or_router_object_that_is_not_well_formed_is_refused(matches: dict):
    reader = class_label_rules if "class_label" in matches else router_object_of
    with pytest.raises(CatalogError):
        reader(matches, "x.yml")


def _own_urls(body: str) -> str:
    return (
        "from django.contrib import admin\nfrom django.urls import path\n"
        "from app.api.models import Check\n"
        "@admin.register(Check)\nclass ChecksAdmin(admin.ModelAdmin):\n"
        "    def dash(self, request):\n        return None\n"
        f"    def get_urls(self):\n        {body}\n"
    )


@pytest.mark.parametrize(
    "body",
    ["return [path('dash/', self.dash)] + super().get_urls()", "return [path('dash/', self.dash)]"],
    ids=["adds to its parent's", "replaces them"],
)
def test_an_admin_class_that_defines_get_urls_gives_partial_rows(
    tmp_path: Path, libraries, body: str
):
    """`get_urls` on a class of the program builds the routes itself: it can add to the six
    or replace them, so no row of the table is surer than `partial` (`changed_by`). The
    routes it adds are not read (OI-587)."""
    rows = _rows(tmp_path, libraries, {"api/models.py": _MODELS, "api/admin.py": _own_urls(body)})

    # The Django catalog reads the `path()` call in `get_urls` as a route of its own.
    added = ("/<prefix>dash/", "any", "ChecksAdmin#dash", "partial")
    assert rows == sorted([_MOUNT, added, *_six("/admin/api/check", "partial")])


def test_a_changed_by_that_is_not_well_formed_is_refused():
    source = YamlCatalogSource(catalogs_dir())
    (catalog,) = (c for c in source.load() if c.id == "django-admin")
    matches = {**catalog.matches, "changed_by": ["get_urls"]}
    with pytest.raises(CatalogError, match="changed_by"):
        fluent.catalog_words.class_dispatch_of(
            matches, catalog, [{"captures": {HANDLER_THROUGH: 1}}]
        )
