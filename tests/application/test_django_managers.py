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


_READS = {
    "models.py": (
        "from django.db import models, transaction\n"
        "class LiveMgr(models.Manager):\n"
        "    def live(self):\n        return self.filter(on=True)\n"
        "class TreeQS(models.QuerySet):\n"
        "    def filter(self, *a, **k):\n        return super().filter(*a, **k)\n"
        "    def roots(self):\n        return self.filter(p=None)\n"
        "    def opened(self):\n        return super().filter(o=1).roots()\n"
        "class TreeMgr(models.Manager):\n"
        "    def get_queryset(self):\n        return TreeQS(self.model)\n"
        "    def roots(self):\n        return self.get_queryset().roots()\n"
        "class Base(models.Model):\n"
        "    class Meta:\n        abstract = True\n"
        "    @classmethod\n    def not_written(cls):\n        cls.objects.live()\n"
        "    @classmethod\n    def common(cls):\n        cls.objects.filter(x=1)\n"
        "    @classmethod\n    def only_below(cls):\n        cls.live_objects.live()\n"
        "class Doc(Base):\n    objects = LiveMgr()\n    live_objects = LiveMgr()\n"
        "class Named(models.Model):\n    objects = TreeMgr()\n"
        "    @classmethod\n    def replaced(cls):\n        cls.objects.roots()\n"
        "class RootMgr(models.Manager):\n    def roots(self):\n        pass\n"
        "class NamedDoc(Named):\n    objects = RootMgr()\n"
        "class Node(models.Model):\n"
        "    objects = TreeMgr()\n"
        "    docs = models.ManyToManyField(Doc)\n"
        "    def go(self):\n        pass\n"
        "    def related(self):\n        self.docs.live()\n"
        "    def related_all(self):\n        self.docs.all()\n"
        "    def related_add(self):\n        self.docs.add(1)\n"
        "@transaction.atomic\n"
        "def create_node() -> Node:\n    return Node()\n"
        "def decorated():\n    create_node().go()\n"
    ),
    "use.py": (
        "from django.http import HttpRequest\n"
        "from app.models import Doc, Named, Node\n"
        "def tree():\n    Node.objects.roots().opened()\n"
        "def explicit():\n    Named.objects.roots()\n"
        "def not_listed():\n    Doc._default_manager.absent()\n"
        "def not_there():\n    Doc._default_manager.missing(on=True)\n"
        "def default():\n    Doc._default_manager.live()\n"
        "def posted(request: HttpRequest):\n    request.POST.get('x')\n"
        "def item(request: HttpRequest):\n    request.POST['x'].strip()\n"
    ),
}
_LIVE = "app/models/LiveMgr#live"
_ROOTS = "app/models/TreeMgr#roots"


@pytest.fixture(scope="module")
def reads(tmp_path_factory: pytest.TempPathFactory, libraries):
    files = {"urls.py": "urlpatterns = []\n", **_READS}
    workspace = _resolved(tmp_path_factory.mktemp("reads"), libraries, files)
    yield workspace
    workspace.close()


@pytest.mark.parametrize(
    ("caller", "name", "targets"),
    [
        # A decorator that hands the function back keeps its written return in its own file.
        ("models#decorated", "go", {"app/models/Node#go"}),
        ("models#decorated", "__call__", {"app/models#create_node"}),
        # `cls` is the class or one below it: a manager only a class below writes answers.
        ("models/Base#not_written", "live", {_LIVE}),
        ("models/Base#only_below", "live", {_LIVE}),
        ("models/Named#replaced", "roots", {"app/models/RootMgr#roots", _ROOTS}),
        ("use#explicit", "roots", {_ROOTS}),
        ("models/Base#common", "filter", {"app/models/LiveMgr#filter", "Manager#filter"}),
        # `Self` past `super()` is the class that calls it.
        ("models/TreeQS#opened", "roots", {"app/models/TreeQS#roots"}),
        ("use#tree", "opened", {"app/models/TreeQS#opened"}),
        # A method only a class below has is no target on the library type.
        ("models/Node#related", "live", set()),
        ("use#default", "live", set()),
        ("models/Node#related_add", "add", {"ManyRelatedManager#add"}),
        # With no class below that has it, the name may be an attribute an object holds.
        ("use#not_listed", "absent", {"Manager#absent"}),
        # A call that writes arguments reads no attribute, so it needs a method that exists.
        ("use#not_there", "missing", set()),
        # A class only the type checker sees is no target: the class it stands for is.
        ("models/Node#related_all", "all", {"Manager#all"}),
        ("use#posted", "get", {"QueryDict#get"}),
        ("use#item", "strip", {"builtins/str#strip"}),
    ],
)
def test_a_target_is_a_method_that_runs(reads, caller: str, name: str, targets: set[str]):
    site = next(
        (str(row["caller"]), int(row["ordinal"]))
        for row in reads.query("call_sites")
        if f"app/{caller}(" in row["caller"] and row["name"] == name
    )
    found = {
        str(row["target"]).split(_PREFIX)[-1].split("(")[0]
        for row in reads.query("call_edges")
        if (row["caller"], row["ordinal"]) == site and row["target"] is not None
    }
    assert {
        one if one.startswith(("app/", "builtins/")) else one.rsplit("/", 1)[-1] for one in found
    } == targets
