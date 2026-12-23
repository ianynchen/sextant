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
