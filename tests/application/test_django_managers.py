"""Calls on what Django's managers, querysets and relation fields give (plan 2026-12-23 Task 9).

Django writes no types and ships none: the `django-stubs` copy in Sextant states them, beside
the source of the Django the project has (`library_files.py`). Each caller below reaches the
model's own method."""

import pytest
import test_django_routes
from test_declared_receivers import _callees, _site
from test_django_routes import _resolved
from test_receiver_binding import _PREFIX

orders_django_env = test_django_routes.orders_django_env
libraries = test_django_routes.libraries

_MODELS = (
    "from django.db import models\n"
    "class Project(models.Model):\n"
    "    def rename(self):\n        pass\n"
    "class Check(models.Model):\n"
    "    project = models.ForeignKey(Project, models.CASCADE)\n"
    "    maybe = models.ForeignKey(Project, models.SET_NULL, null=True, related_name='+')\n"
    "    one = models.OneToOneField(Project, on_delete=models.CASCADE, related_name='+')\n"
    "    code = models.CharField(max_length=50)\n"
    "    def flip(self):\n        pass\n"
    "    def on_self(self):\n        self.project.rename()\n"
    "class Channel(models.Model):\n"
    "    checks = models.ManyToManyField(Check)\n"
    "class Alert(Check):\n"
    "    @classmethod\n"
    "    def newest(cls):\n        cls.objects.latest().flip()\n"
)
_FLIPS = {
    "get": "Check.objects.get(pk=1).flip()",
    "shortcut": "get_object_or_404(Check, pk=1).flip()",
    "of_queryset": "get_object_or_404(Check.objects.all(), pk=1).flip()",
    "default_manager": "Check._default_manager.get(pk=1).flip()",
    "select_for_update": "Check.objects.select_for_update().get(pk=1).flip()",
    "first": "Check.objects.filter(pk=1).first().flip()",
    "indexed": "Check.objects.order_by('code')[0].flip()",
    "created": "Check.objects.create().flip()",
    "loop": "for c in Check.objects.all():\n        c.flip()",
    "filtered_loop": "for c in Check.objects.filter(pk=1):\n        c.flip()",
    "unpacked": "c, made = Check.objects.get_or_create(pk=1)\n    c.flip()",
    "many": "Channel.objects.get(pk=1).checks.get(pk=2).flip()",
    "many_loop": "for c in Channel.objects.get(pk=1).checks.all():\n        c.flip()",
}
_RENAMES = {
    "related": "Check.objects.get(pk=1).project.rename()",
    "nullable": "Check.objects.get(pk=1).maybe.rename()",
    "one_to_one": "Check.objects.get(pk=1).one.rename()",
}


def _program(calls: dict[str, str]) -> str:
    return (
        "from django.shortcuts import get_object_or_404\n"
        "from app.models import Channel, Check, Project\n"
    ) + "".join(f"def {name}():\n    {body}\n" for name, body in calls.items())


@pytest.fixture(scope="module")
def managers(tmp_path_factory: pytest.TempPathFactory, libraries):
    workspace = _resolved(
        tmp_path_factory.mktemp("managers"),
        libraries,
        {
            "urls.py": "urlpatterns = []\n",
            "models.py": _MODELS,
            "use.py": _program(_FLIPS | _RENAMES),
        },
    )
    yield workspace
    workspace.close()


@pytest.mark.parametrize("caller", [*_FLIPS, *_RENAMES])
def test_a_call_on_a_queryset_or_a_relation_reaches_the_model(managers, caller: str):
    name, owner = ("flip", "Check") if caller in _FLIPS else ("rename", "Project")
    site = _site(managers, f"app/use#{caller}(sig_dd69782a).", name)
    assert _callees(managers, site) == [f"{_PREFIX}app/models/{owner}#{name}(sig_dd69782a)."]


@pytest.mark.parametrize(
    ("caller", "name", "owner"),
    [("Check#on_self", "rename", "Project"), ("Alert#newest", "flip", "Check")],
)
def test_a_call_in_the_model_itself_reaches_the_model(managers, caller, name, owner):
    site = _site(managers, f"app/models/{caller}(sig_dd69782a).", name)
    assert _callees(managers, site) == [f"{_PREFIX}app/models/{owner}#{name}(sig_dd69782a)."]


_OWN = (
    "from django.db import models\n"
    "class Mgr(models.Manager):\n    def zap(self):\n        pass\n"
    "class Own(models.Model):\n    objects = Mgr()\n"
    "class Sub(Own):\n"
    "    @classmethod\n    def on_cls(cls):\n        cls.objects.zap()\n"
)
_ZAPS = {"own": "Own.objects.zap()", "sub": "Sub.objects.zap()"}


def test_a_manager_of_the_project_is_read_on_its_model(tmp_path, libraries):
    """`objects = Mgr()`: `__get__` of a manager gives the manager itself for a read on the
    model, in the file that writes it and in another."""
    zaps = "".join(f"def {name}():\n    {body}\n" for name, body in _ZAPS.items())
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": "urlpatterns = []\n",
            "own.py": _OWN + zaps,
            "use.py": "from app.own import Own, Sub\n" + zaps,
        },
    )
    reached = {
        (row["caller"].split(_PREFIX)[-1].split("(")[0], (row["target"] or "").split("(")[0])
        for row in workspace.query("call_edges")
        if "Mgr#zap" in (row["target"] or "")
    }
    workspace.close()
    assert len(reached) == 5, reached


def test_a_manager_a_library_model_declares_is_read_on_the_model(tmp_path, libraries):
    """`Site.objects` is the `SiteManager` that `Site` declares, not its parent's `Manager`."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": "urlpatterns = []\n",
            "use.py": "from django.contrib.sites.models import Site\n"
            "def current():\n    Site.objects.get_current().natural_key()\n",
        },
    )
    targets = {
        (row["target"] or "").split(" ")[-1].split("(")[0]
        for row in workspace.query("call_edges")
        if "#current(" in row["caller"]
    }
    workspace.close()
    assert targets == {
        "django/contrib/sites/models/SiteManager#get_current",
        "django/contrib/sites/models/Site#natural_key",
    }
