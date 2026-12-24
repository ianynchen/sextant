"""The types of a type file written into the source's tree (`type_overlay.py`)."""

import ast
from textwrap import dedent

from sextant.ingress.extract.python.type_overlay import with_types


def _merged(source: str, types: str, inherited=lambda path, name: False) -> str:
    tree = with_types(
        ast.parse(dedent(source)),
        ast.parse(dedent(types)),
        source_package="lib",
        types_package="lib",
        inherited=inherited,
    )
    return ast.unparse(tree)


def _written(text: str) -> str:
    return ast.unparse(ast.parse(dedent(text)))


def test_a_function_gets_its_types_and_keeps_its_body():
    assert _merged(
        "def get(klass, *args, limit=1, **kwargs):\n    return run(klass)\n",
        "def get(klass: type[T], *args: int, limit: int = ..., **kwargs: str) -> T: ...\n",
    ) == _written(
        "def get(klass: type[T], *args: int, limit: int = 1, **kwargs: str) -> T:\n"
        "    return run(klass)\n"
    )


def test_a_parameter_the_type_file_lacks_stays_untyped():
    assert _merged("def f(a, b):\n    return a\n", "def f(a: int) -> int: ...\n") == _written(
        "def f(a: int, b) -> int:\n    return a\n"
    )


def test_overloads_stand_before_the_implementation():
    merged = _merged(
        "def f(a):\n    return a\n",
        """
        from typing import overload
        @overload
        def f(a: int) -> int: ...
        @overload
        def f(a: str) -> str: ...
        """,
    )
    assert merged == _written(
        """
        from typing import overload
        @overload
        def f(a: int) -> int: ...
        @overload
        def f(a: str) -> str: ...
        def f(a):
            return a
        """
    )


def test_an_attribute_gets_its_type_and_keeps_its_value():
    assert _merged(
        "class C:\n    size = 3\n    def __init__(self):\n        self.name = 1\n",
        "class C:\n    size: int\n    name: str\n",
    ) == _written(
        "class C:\n    size: int = 3\n    def __init__(self):\n        self.name = 1\n"
        "    name: str\n"
    )


def test_a_class_gets_type_arguments_in_the_sources_order():
    assert _merged(
        "class C(Mixin, Base):\n    pass\n",
        "from typing import Generic, Iterable\nclass C(Base[T], Iterable[T], Generic[T]): ...\n",
    ).startswith(
        "from typing import Generic, Iterable\n\nclass C(Mixin, Base[T], Iterable[T], Generic[T]):"
    )


def test_a_parent_the_two_files_import_from_different_modules_is_one_parent():
    # requests' `compat` hands on `collections.abc`'s: a parent written twice has no order.
    merged = _merged(
        "from .compat import Mapping\nclass C(Mapping):\n    pass\n",
        "from collections.abc import Mapping\nclass C(Mapping[str, int]): ...\n",
    )
    assert "class C(_types_Mapping[str, int]):" in merged


def test_a_parent_that_is_a_call_is_the_type_files():
    assert _merged(
        "class Manager(BaseManager.from_queryset(QuerySet)):\n    pass\n",
        "class Manager(BaseManager[T]): ...\n",
    ).startswith("class Manager(BaseManager[T]):")


def test_a_method_only_the_type_file_has_is_added_unless_it_is_inherited():
    source = "class C(B):\n    x = 1\n"
    types = """
        class C(B):
            @type_check_only
            def made(self) -> int: ...
            def taken(self) -> int: ...
            @property
            def read(self) -> str: ...
        """
    merged = _merged(source, types, lambda path, name: (path, name) == ("C", "taken"))
    assert merged == _written(
        "class C(B):\n    x = 1\n    def made(self) -> int: ...\n    read: str\n"
    )


def test_a_name_the_two_files_bind_differently_does_not_mix():
    merged = _merged(
        "from datetime import datetime\ndef now():\n    return datetime.now()\n",
        "import datetime\ndef now() -> datetime.datetime: ...\n",
    )
    assert merged == _written(
        "import datetime as _types_datetime\n"
        "from datetime import datetime\n"
        "def now() -> _types_datetime.datetime:\n    return datetime.now()\n"
    )


def test_one_name_bound_to_one_thing_is_shared():
    """`from .query import Q` and `from lib.query import Q` are one name."""
    assert _merged(
        "from .query import Q\ndef f():\n    return Q()\n",
        "from lib.query import Q, R\ndef f() -> Q[R]: ...\n",
    ) == _written(
        "from lib.query import R\nfrom .query import Q\ndef f() -> Q[R]:\n    return Q()\n"
    )


def test_a_name_the_source_imports_stays_the_sources():
    """The type file defines `C` where the source imports it."""
    assert _merged("from .a import C\n", "class C:\n    def f(self) -> int: ...\n") == _written(
        "from .a import C\n"
    )


def test_a_definition_in_a_branch_gets_its_types():
    assert _merged(
        "try:\n    from fast import f\nexcept ImportError:\n    def f(a):\n        return a\n",
        "def f(a: int) -> int: ...\n",
    ) == _written(
        "try:\n    from fast import f\nexcept ImportError:\n"
        "    def f(a: int) -> int:\n        return a\n"
    )


def test_a_metaclass_only_the_type_file_writes_is_kept():
    assert _merged("class C:\n    pass\n", "class C(metaclass=M): ...\n").startswith(
        "class C(metaclass=M):"
    )


def test_a_definition_stands_for_a_name_the_source_makes_with_a_call():
    """regex's `Match = type(_pat.match(''))` and dateutil's `isoparse = PARSER.isoparse`: the
    type file says the name is a class or a function. `fatal = critical` names the source's own
    function, a constant is what it is, and `run = classmethod(run)` wraps the source's own."""
    merged = _merged(
        "Match = type(pat.match(''))\nparse = PARSER.parse\nfatal = critical\nhook = None\n"
        "def run(cls):\n    return 1\nrun = classmethod(run)\n",
        """
        class Match:
            def start(self) -> int: ...
        def parse(a: str) -> datetime: ...
        def fatal(a: str) -> None: ...
        def hook(a: str) -> None: ...
        def run(cls) -> int: ...
        """,
    )
    assert merged == _written(
        """
        class Match:
            def start(self) -> int: ...
        def parse(a: str) -> datetime: ...
        fatal = critical
        hook = None
        def run(cls) -> int:
            return 1
        run = classmethod(run)
        """
    )


def test_any_in_the_type_file_keeps_what_the_source_writes():
    assert _merged(
        "names: list[str] = ['a']\ndef f(a: int) -> str:\n    return a\n",
        "from typing import Any\nnames: Any\ndef f(a: Any) -> Any: ...\n",
    ) == _written(
        "from typing import Any\nnames: list[str] = ['a']\ndef f(a: int) -> str:\n    return a\n"
    )


def test_a_name_one_of_several_modules_gives_is_the_type_files():
    """rapidfuzz takes `extract` from a compiled module or from a Python one."""
    types = "def extract(a: str) -> list[str]: ...\ndef one() -> int: ...\n"
    merged = _merged(
        "if fast:\n    with suppress(ImportError):\n        from .c import extract\n"
        "else:\n    from .py import extract\nfrom .py import one\n",
        types,
    )
    assert merged.startswith("def extract(a: str) -> list[str]:")
    assert "import extract" not in merged
    assert "from .py import one" in merged and "def one" not in merged


def test_what_a_star_import_takes_is_what_either_file_lists():
    """regex adds to `__all__` with a call; its type file lists every name."""
    assert _merged("__all__ = ['a']\n__all__.append('b')\n", "__all__ = ['a', 'b']\n").endswith(
        "__all__ += ['a', 'b']"
    )
    assert "__all__" not in _merged("a = 1\n", "__all__ = ['a']\n")
