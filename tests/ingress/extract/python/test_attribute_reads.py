"""`PythonScanner`: an attribute read on a value of a known class is a read of the field the
class declares (plan 3 ruling R23, fact schema 15).

`s.url` with `s: Service` writes `{"kind": "field", "symbol": "app/run/Service#url."}`, the
DEFINING class's field (a JVM GETFIELD names it the same way). Its `source` is the read of
`url` on `s`, a site marked `read`: what the attribute holds is what that object holds.
A module-level name another file of the module writes from one class's construction
(`settings = Settings()`) holds that class, for a read of its fields; a write in a third file
is not seen, as for `ProjectHeaders.class_object` (R17). Every tree is built in `tmp_path`;
nothing is imported or run."""

from pathlib import Path

from test_generics import _owner_of, _sites, _write

from sextant.application.ports.scanner import ScanRequest
from sextant.domain.factfile import read_fact_tree
from sextant.ingress.extract.python.scanner import PythonScanner


def _scan(tmp_path: Path, files: dict[str, str]):
    root = tmp_path / "src"
    for name, text in files.items():
        _write(root / name, text)
    out = tmp_path / "facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates="shop",
            version="1.0.0",
            classes_dir=root,
            out_dir=out,
        )
    )
    return read_fact_tree(out)


def _argument(tree, caller: str, name: str):
    (site,) = [site for site in _sites(tree, caller) if site.target.name == name]
    return site.arguments[0]


_CLASSES = (
    "def send(x): ...\n"
    "def other(x): ...\n"
    "def third(x): ...\n"
    "class Base:\n"
    "    url: str = 'https://base.example'\n"
    "class Service(Base):\n"
    "    name: str\n"
    "    def __init__(self):\n"
    "        self.extra = 1\n"
)


def test_an_attribute_a_class_declares_is_a_read_of_its_defining_field(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/run.py": _CLASSES + "def f(s: Service):\n"
            "    send(s.name)\n"
            "    other(s.url)\n"
            "    third(s.extra)\n"
        },
    )
    name = _argument(tree, "app/run#f", "send")
    assert (name.kind, name.symbol) == ("field", "app/run/Service#name.")
    (read,) = [site for site in _sites(tree, "app/run#f") if site.target.name == "name"]
    assert (read.read, read.result, read.receiver_parameter) == (True, name.source, 0)
    # Inherited: the class that declares it, as the lookup finds it.
    url = _argument(tree, "app/run#f", "other")
    assert (url.kind, url.symbol) == ("field", "app/run/Base#url.")
    # Assigned in `__init__` only, declared in no class body: not read as a field.
    assert _argument(tree, "app/run#f", "third").kind == "unresolved"


def test_a_variable_another_file_constructs_once_holds_that_class(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES + "settings = Service()\n",
            "app/run.py": "from app.conf import settings, send\n"
            "def f():\n"
            "    send(settings.url)\n"
            "    settings.reload()\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/conf/Base#url.")
    # A call's owner stays the resolver's (design 2026-11-06 §3b: a third file may write the
    # name; `bound_receivers` settles it from every write).
    assert _owner_of(tree, "app/run#f", "reload") == [None]


def _typed_return(tmp_path: Path, factory: str, tail: str = ""):
    return _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES + factory + "settings = get_settings()\n" + tail,
            "app/run.py": "from app.conf import settings, send\ndef f():\n    send(settings.url)\n",
        },
    )


def test_a_variable_from_a_typed_return_call_holds_the_class(tmp_path: Path):
    tree = _typed_return(
        tmp_path,
        "from functools import lru_cache\n@lru_cache\ndef get_settings() -> Service:\n    return Service()\n",
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/conf/Base#url.")


def test_an_unannotated_factory_leaves_the_variable_untyped(tmp_path: Path):
    tree = _typed_return(tmp_path, "def get_settings():\n    return Service()\n")
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"


def test_a_class_returning_factory_is_not_an_instance(tmp_path: Path):
    tree = _typed_return(tmp_path, "def get_settings() -> type[Service]:\n    return Service\n")
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"


def test_a_class_returning_factory_in_the_same_file_is_not_an_instance(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES
            + "def get_settings() -> type[Service]:\n    return Service\n"
            + "settings = get_settings()\n"
            + "def f():\n    send(settings.url)\n",
        },
    )
    assert _argument(tree, "app/conf#f", "send").kind == "unresolved"


def test_a_reassigned_variable_stays_untyped(tmp_path: Path):
    tree = _typed_return(
        tmp_path,
        "def get_settings() -> Service:\n    return Service()\n",
        "settings = None\n",
    )
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"


def test_a_call_of_a_call_through_def_anywhere_is_typed_by_its_return(tmp_path: Path):
    # The wrapper returns what the def returns, so a call inside a function is typed too.
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES
            + "from functools import lru_cache\n"
            + "@lru_cache\ndef get_settings() -> Service:\n    return Service()\n",
            "app/run.py": "from app.conf import get_settings, send\n"
            "def f():\n"
            "    x = get_settings()\n"
            "    send(x.url)\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/conf/Base#url.")


def test_a_call_form_decorator_leaves_the_return_unread(tmp_path: Path):
    tree = _typed_return(
        tmp_path,
        "from functools import lru_cache\n"
        "@lru_cache(maxsize=None)\ndef get_settings() -> Service:\n    return Service()\n",
    )
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"


def test_a_variable_written_from_two_classes_holds_neither(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES + "settings = Service()\nif flag:\n    settings = Base()\n",
            "app/run.py": "from app.conf import settings, send\n"
            "def f():\n"
            "    send(settings.url)\n"
            "    settings.reload()\n",
        },
    )
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"
    assert _owner_of(tree, "app/run#f", "reload") == [None]


def test_a_guard_names_the_field_each_typed_read_of_its_test_is(tmp_path: Path):
    # R27: `guards[].fields` maps a read's text to the field symbol the same read would be as a
    # call argument; a read the scanner cannot type is absent from it.
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/conf.py": _CLASSES + "settings = Service()\n",
            "app/run.py": "from app.conf import settings, send\n"
            "import os\n"
            "if settings.url and os.name and unknown.x:\n"
            "    send(1)\n",
        },
    )
    (site,) = [s for s in _sites(tree, "app/run#<clinit>") if s.target.name == "send"]
    (guard,) = site.guards
    # `os.name` is a library module's variable, read as the call argument reads it.
    assert guard.fields == {"settings.url": "app/conf/Base#url.", "os.name": "os#name."}


_MODELS = "class Service:\n    url: str = 'https://x.example'\n"
_READ = "from app.pkg import {0}\ndef send(x): ...\ndef f(s: {0}):\n    send(s.url)\n"


def _starred(tmp_path: Path, files: dict[str, str], name: str = "Service"):
    """`app/run.py` reads `name` from the package `app/pkg`, whose files are `files`."""
    return _argument(
        _scan(
            tmp_path,
            {
                "app/__init__.py": "",
                **{f"app/pkg/{name}": text for name, text in files.items()},
                "app/run.py": _READ.format(name),
            },
        ),
        "app/run#f",
        "send",
    )


def test_a_name_a_package_star_re_exports_is_the_class_it_defines(tmp_path: Path):
    url = _starred(tmp_path, {"__init__.py": "from .models import *\n", "models.py": _MODELS})
    assert (url.kind, url.symbol) == ("field", "app/pkg/models/Service#url.")


def test_a_star_exports_only_what_all_lists(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .models import *\n",
            "models.py": "__all__ = ['Other']\nclass Other: ...\n" + _MODELS,
        },
    )
    assert url.kind == "unresolved"


def test_a_star_carries_a_name_all_lists(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .models import *\n",
            "models.py": "__all__ = ['Service']\n" + _MODELS,
        },
    )
    assert url.kind == "field"


def test_a_star_leaves_a_leading_underscore_name_behind(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .models import *\n",
            "models.py": _MODELS.replace("Service", "_Service"),
        },
        "_Service",
    )
    assert url.kind == "unresolved"


def test_a_star_carries_a_leading_underscore_name_all_lists(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .models import *\n",
            "models.py": "__all__ = ['_Service']\n" + _MODELS.replace("Service", "_Service"),
        },
        "_Service",
    )
    assert (url.kind, url.symbol) == ("field", "app/pkg/models/_Service#url.")


def test_an_explicit_binding_beats_a_star_name(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .models import *\nfrom .own import Service\n",
            "models.py": _MODELS.replace("url", "star_url"),
            "own.py": _MODELS,
        },
    )
    assert (url.kind, url.symbol) == ("field", "app/pkg/own/Service#url.")


def test_a_later_star_wins_over_an_earlier_one(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .first import *\nfrom .second import *\n",
            "first.py": _MODELS.replace("url", "first_url"),
            "second.py": _MODELS,
        },
    )
    assert (url.kind, url.symbol) == ("field", "app/pkg/second/Service#url.")


def test_a_star_chain_is_followed_to_the_definition(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .middle import *\n",
            "middle.py": "from .models import *\n",
            "models.py": _MODELS,
        },
    )
    assert (url.kind, url.symbol) == ("field", "app/pkg/models/Service#url.")


def test_a_star_cycle_ends_with_the_name_unresolved(tmp_path: Path):
    url = _starred(
        tmp_path,
        {
            "__init__.py": "from .a import *\n",
            "a.py": "from .b import *\n",
            "b.py": "from .a import *\n",
        },
    )
    assert url.kind == "unresolved"


def test_an_imported_call_through_factory_types_the_variable(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/factory.py": _CLASSES
            + "from functools import lru_cache\n"
            + "@lru_cache\ndef get_settings() -> Service:\n    return Service()\n",
            "app/conf.py": "from app.factory import get_settings\nsettings = get_settings()\n",
            "app/run.py": "from app.conf import settings\n"
            "from app.factory import send\n"
            "def f():\n"
            "    send(settings.url)\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/factory/Base#url.")


def test_a_call_through_factory_returning_a_star_re_exported_class(tmp_path: Path):
    # The mealie shape: the return names a class the package only star-re-exports, and
    # another file binds the variable from the imported factory.
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/pkg/__init__.py": "from .models import *\n",
            "app/pkg/models.py": _MODELS,
            "app/factory.py": "from functools import lru_cache\nfrom app.pkg import Service\n"
            "@lru_cache\ndef get_settings() -> Service:\n    return Service()\n",
            "app/conf.py": "from app.factory import get_settings\nsettings = get_settings()\n",
            "app/run.py": "from app.conf import settings\n"
            "def send(x): ...\n"
            "def f():\n"
            "    send(settings.url)\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/pkg/models/Service#url.")


def test_a_same_file_variable_from_an_imported_typed_factory_holds_the_class(tmp_path: Path):
    # The mealie/app.py shape: the file binds the variable from an imported factory and reads it.
    tree = _scan(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/factory.py": _CLASSES + "def get_settings() -> Service:\n    return Service()\n",
            "app/run.py": "from app.factory import get_settings, send\n"
            "settings = get_settings()\n"
            "def f():\n"
            "    send(settings.url)\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/factory/Base#url.")


def test_a_same_file_variable_written_twice_from_typed_calls_stays_untyped(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/run.py": _CLASSES + "def get_settings() -> Service:\n    return Service()\n"
            "settings = get_settings()\n"
            "settings = None\n"
            "def f():\n"
            "    send(settings.url)\n",
        },
    )
    assert _argument(tree, "app/run#f", "send").kind == "unresolved"


def test_a_same_file_variable_from_a_plain_typed_def_holds_the_class(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/run.py": _CLASSES + "def get_settings() -> Service:\n    return Service()\n"
            "settings = get_settings()\n"
            "def f():\n"
            "    send(settings.url)\n",
        },
    )
    url = _argument(tree, "app/run#f", "send")
    assert (url.kind, url.symbol) == ("field", "app/run/Base#url.")


def test_an_attribute_read_on_a_parameter_of_unknown_class_is_an_ownerless_call(tmp_path: Path):
    """`request.method` with `request` a parameter whose class is not known (approved
    2026-11-23, spec 2026-11-23-python-django-redesign §2 item 13): the call fact a known
    class's attribute read writes, named as the attribute, on that parameter, with no owner
    and no arguments, marked `read`. The value read stays `unresolved`. A read on what a call
    gave is the same call on that value; an unknown attribute of `self` writes none."""
    tree = _scan(
        tmp_path,
        {
            "app/run.py": "def send(x): ...\n"
            "class C:\n"
            "    def m(self, request):\n"
            "        send(self.thing)\n"
            "        return request.method == 'POST'\n"
            "def f(request):\n"
            "    local = make()\n"
            "    send(local.method)\n"
            "    send(request.method)\n"
        },
    )

    reads = [
        (site.target.owner, site.receiver_parameter, site.arguments, site.read)
        for site in _sites(tree, "app/run#f(")
        if site.target.name == "method"
    ]
    assert reads == [(None, None, [], True), (None, 0, [], True)]
    assert [
        (site.target.owner, site.receiver_parameter)
        for site in _sites(tree, "app/run/C#m(")
        if site.target.name in ("method", "thing")
    ] == [(None, 0)]
    (_, sent) = [site for site in _sites(tree, "app/run#f(") if site.target.name == "send"]
    assert sent.arguments[0].kind == "unresolved"


def test_a_read_of_a_method_writes_no_call(tmp_path: Path):
    """`s.reload` handed on is the class's function, whichever object it is read on. Any other
    attribute is a read on the object: of the class, where its body declares the attribute, else
    ownerless, and the resolver binds it."""
    tree = _scan(
        tmp_path,
        {
            "app/run.py": _CLASSES + "    def reload(self): ...\n"
            "def f(s: Service):\n    send(s.name)\n    send(s.extra)\n    send(s.reload)\n"
        },
    )

    assert [
        (site.target.owner, site.target.name)
        for site in _sites(tree, "app/run#f(")
        if site.target.name in ("name", "extra", "reload")
    ] == [("app/run/Service#", "name"), (None, "extra")]


def test_a_member_read_on_a_typed_local_is_a_field(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/main.py": "def g(x): ...\n"
            "class B:\n"
            "    def m(self): ...\n"
            "def f():\n"
            "    r = B()\n"
            "    g(r.m)\n"
        },
    )
    argument = _argument(tree, "app/main#f", "g")
    assert (argument.kind, argument.symbol) == ("field", "app/main/B#m.")


def test_a_member_read_names_the_receivers_class(tmp_path: Path):
    """A member read names the receiver's static class (the JVM qualifying type, R12): `r: Base`
    is `Base#m.` and `r = Sub()` is `Sub#m.`; a class that only inherits `m` is named itself."""
    files = {
        "app/main.py": "def g(x): ...\n"
        "class Base:\n"
        "    def m(self): ...\n"
        "class Sub(Base):\n"
        "    def m(self): ...\n"
        "def f(r: Base):\n"
        "    g(r.m)\n"
        "def h():\n"
        "    r = Sub()\n"
        "    g(r.m)\n"
    }
    tree = _scan(tmp_path, files)
    assert _argument(tree, "app/main#f", "g").symbol == "app/main/Base#m."
    assert _argument(tree, "app/main#h", "g").symbol == "app/main/Sub#m."
    tree = _scan(
        tmp_path / "inherited",
        {
            "app/main.py": "def g(x): ...\n"
            "class Base:\n    def m(self): ...\n"
            "class Left(Base): ...\n"
            "def f():\n    l = Left()\n    g(l.m)\n"
        },
    )
    assert _argument(tree, "app/main#f", "g").symbol == "app/main/Left#m."


def test_a_member_read_on_an_unknown_value_is_the_result_of_its_read(tmp_path: Path):
    tree = _scan(tmp_path, {"app/main.py": "def g(x): ...\ndef f(x):\n    g(x.handler)\n"})
    argument = _argument(tree, "app/main#f", "g")
    (read,) = [
        fact for fact in _sites(tree, "app/main#f") if fact.read and fact.target.name == "handler"
    ]
    assert (argument.kind, argument.source) == ("unresolved", read.result)


def test_a_property_read_keeps_its_fact(tmp_path: Path):
    """A `@property` or `cached_property` is read by running its getter, so the read is not
    the member's field (the fact it had before D2: no value)."""
    tree = _scan(
        tmp_path,
        {
            "app/main.py": "from functools import cached_property\n"
            "def g(x): ...\n"
            "class F:\n"
            "    @property\n"
            "    def urls(self): ...\n"
            "    @cached_property\n"
            "    def lazy(self): ...\n"
            "def f():\n"
            "    r = F()\n"
            "    g(r.urls)\n"
            "def h():\n"
            "    r = F()\n"
            "    g(r.lazy)\n"
        },
    )
    for caller in ("app/main#f", "app/main#h"):
        argument = _argument(tree, caller, "g")
        # The value is what the getter's site gave, and names no field.
        assert (argument.kind, argument.symbol) == ("unresolved", None)
        assert argument.source is not None


def test_a_class_body_write_member_is_a_field(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/main.py": "def g(x): ...\nclass C:\n    url = 'a'\ndef f():\n    c = C()\n    g(c.url)\n"
        },
    )
    argument = _argument(tree, "app/main#f", "g")
    assert (argument.kind, argument.symbol) == ("field", "app/main/C#url.")


def test_a_member_of_a_class_in_another_file_is_a_field(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/models.py": "class B:\n    def m(self): ...\n",
            "app/main.py": "from app.models import B\n"
            "def g(x): ...\n"
            "def f():\n    r = B()\n    g(r.m)\n",
        },
    )
    argument = _argument(tree, "app/main#f", "g")
    assert (argument.kind, argument.symbol) == ("field", "app/models/B#m.")


def test_a_decorated_def_that_is_no_property_is_a_field(tmp_path: Path):
    tree = _scan(
        tmp_path,
        {
            "app/main.py": "import functools\n"
            "def g(x): ...\n"
            "class B:\n"
            "    @staticmethod\n"
            "    def s(): ...\n"
            "    @functools.cache\n"
            "    def c(self): ...\n"
            "def f():\n    r = B()\n    g(r.s)\n"
            "def h():\n    r = B()\n    g(r.c)\n"
        },
    )
    assert _argument(tree, "app/main#f", "g").symbol == "app/main/B#s."
    assert _argument(tree, "app/main#h", "g").symbol == "app/main/B#c."


# -- the mark `read` (fact schema 32, approved 2026-12-23) -----------------------------------


def _body(tmp_path: Path, body: str, caller: str = "app/a#f(sig_dd69782a)."):
    tree = _scan(tmp_path, {"app/a.py": body})
    return [(c.target.name, c.read, c.receiver, c.result) for c in _sites(tree, caller)]


def test_a_read_is_marked_and_a_call_is_not(tmp_path: Path):
    calls = _body(tmp_path, "def f(h):\n    h.x\n    h.x()\n")
    assert [(name, read) for name, read, _, _ in calls] == [("x", True), ("x", None)]


def test_each_read_of_a_chain_is_a_read_on_the_one_before(tmp_path: Path):
    calls = _body(tmp_path, "def f(h):\n    h.a.b.go()\n")
    assert [(name, read) for name, read, _, _ in calls] == [("a", True), ("b", True), ("go", None)]
    assert calls[1][2] == calls[0][3]
    assert calls[2][2] == calls[1][3]


def test_a_read_on_what_a_call_gives_and_on_an_attribute_of_self(tmp_path: Path):
    calls = _body(tmp_path, "def make(): ...\ndef f():\n    x = make()\n    x.a.go()\n")
    assert [(name, read) for name, read, _, _ in calls] == [
        ("make", None),
        ("a", True),
        ("go", None),
    ]
    source = "class C:\n    def f(self):\n        self.h.a.go()\n"
    calls = _body(tmp_path / "2", source, "app/a/C#f(sig_dd69782a).")
    assert [(name, read) for name, read, _, _ in calls] == [("a", True), ("go", None)]


def test_a_property_of_self_is_a_read_of_its_getter(tmp_path: Path):
    source = (
        "class P:\n    @property\n    def x(self):\n        return 1\n"
        "class C(P):\n    def f(self):\n        return self.x\n"
    )
    calls = _body(tmp_path, source, "app/a/C#f(sig_dd69782a).")
    assert [(name, read) for name, read, _, _ in calls] == [("x", True)]
