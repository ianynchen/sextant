"""`PythonScanner`: what the module's own code declares (OI-324 part 2).

A function or method of the file that declares its return (`def load() -> list[User]`) types
what the scanner reads OFF its result through a library's signature: an element, a part, an
entered value. The call made directly on the result keeps its owner to the resolver, which
follows the body's returns first (`tests/application/test_declared_types.py`). Every tree is
built in `tmp_path`; nothing is imported or run."""

from pathlib import Path

from test_generics import _owner_of, _scan, _sites

from sextant.domain.facts import SymbolFact

USER = "app/models/User#"
CLIENT = "app/models/Client#"
LIST = "builtins/list#"
DICT = "builtins/dict#"
_MODELS = "from app.models import User, Client\n"


def test_a_declared_list_return_types_its_elements_not_the_call_on_it(tmp_path: Path):
    """`load() -> list[User]`: iterating its result gives `User`s, so `u.save()` is owned; the
    `__iter__` on the result itself is left to the resolver, which reads the body first."""
    tree = _scan(
        tmp_path,
        _MODELS + "def load() -> list[User]:\n"
        "    return fetch()\n"
        "def f():\n"
        "    for u in load():\n"
        "        u.save()\n"
        "    load().append(User())\n",
    )
    assert _owner_of(tree, "app/run#f", "__iter__") == [None]
    assert _owner_of(tree, "app/run#f", "__next__") == ["typing/Iterator#"]
    assert _owner_of(tree, "app/run#f", "save") == [USER]
    assert _owner_of(tree, "app/run#f", "append") == [None]


def test_a_method_of_this_file_declares_through_self_and_a_typed_local(tmp_path: Path):
    """`self.items()` and `repo.items()` on a `repo: Repo` both find `Repo.items`, whose
    declared `dict[str, Client]` makes `.values()` elements `Client`s."""
    tree = _scan(
        tmp_path,
        _MODELS + "class Repo:\n"
        "    def items(self) -> dict[str, Client]:\n"
        "        return self._items\n"
        "    def go(self):\n"
        "        for c in self.items().values():\n"
        "            c.send()\n"
        "def f(repo: Repo):\n"
        "    for c in repo.items().values():\n"
        "        c.send()\n",
    )
    assert _owner_of(tree, "app/run/Repo#go", "values") == [None]
    assert _owner_of(tree, "app/run/Repo#go", "send") == [CLIENT]
    assert _owner_of(tree, "app/run#f", "send") == [CLIENT]


def test_a_generic_class_of_this_file_fills_its_declared_type_variable(tmp_path: Path):
    """`class Box(Generic[T])` with `def all(self) -> list[T]`: on a `Box[User]` the elements
    are `User`s; on a bare `Box` the variable is unfilled and nothing is typed."""
    tree = _scan(
        tmp_path,
        _MODELS + "from typing import Generic, TypeVar\n"
        "T = TypeVar('T')\n"
        "class Box(Generic[T]):\n"
        "    def all(self) -> list[T]:\n"
        "        return self._all\n"
        "def f(box: Box[User], bare: Box):\n"
        "    box.all()[0].save()\n"
        "    bare.all()[0].save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER, None]


def test_a_protocol_method_with_no_body_declares_the_only_answer(tmp_path: Path):
    """A `Protocol` method has no body to follow: its declared `Iterator[dict[str, int]]`
    types each row, so `row.get` is owned by `dict`."""
    tree = _scan(
        tmp_path,
        "from typing import Iterator, Protocol\n"
        "class Store(Protocol):\n"
        "    def rows(self) -> Iterator[dict[str, int]]: ...\n"
        "def f(store: Store):\n"
        "    for row in store.rows():\n"
        "        row.get('a')\n",
    )
    assert _owner_of(tree, "app/run#f", "get") == [DICT]


def test_a_declared_tuple_is_taken_apart_by_position(tmp_path: Path):
    """`pair() -> tuple[User, Client]`: `a, b = pair()` gives each name its part."""
    tree = _scan(
        tmp_path,
        _MODELS + "def pair() -> tuple[User, Client]:\n"
        "    return make()\n"
        "def f():\n"
        "    a, b = pair()\n"
        "    a.save()\n"
        "    b.send()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER]
    assert _owner_of(tree, "app/run#f", "send") == [CLIENT]


def test_two_definitions_declaring_differently_declare_nothing(tmp_path: Path):
    """A name defined on two branches with two declared returns names no one type."""
    tree = _scan(
        tmp_path,
        _MODELS + "if flag:\n"
        "    def load() -> list[User]:\n"
        "        return a()\n"
        "else:\n"
        "    def load() -> list[Client]:\n"
        "        return b()\n"
        "def f():\n"
        "    load()[0].save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [None]


def test_a_declared_class_object_is_constructed_when_called(tmp_path: Path):
    """`kind() -> type[User]`: calling the result constructs a `User` (R37); subscripting it
    is no element read."""
    tree = _scan(
        tmp_path,
        _MODELS + "def kind() -> type[User]:\n    return User\ndef f():\n    kind()().save()\n",
    )
    sites = _sites(tree, "app/run#f")
    assert [(s.target.owner, s.target.name, s.invoke_kind) for s in sites][1:] == [
        (USER, "<init>", "virtual"),
        (USER, "save", "virtual"),
    ]


def test_a_decorated_function_declares_nothing_for_its_call(tmp_path: Path):
    """A decorated name holds what its decorator made: its declaration says nothing of it."""
    tree = _scan(
        tmp_path,
        _MODELS + "def deco(f):\n"
        "    return f\n"
        "@deco\n"
        "def load() -> list[User]:\n"
        "    return a()\n"
        "def f():\n"
        "    load()[0].save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [None]


# -- container literals (step 2) ------------------------------------------------------------


def test_a_container_literal_is_its_class_with_its_elements_types(tmp_path: Path):
    """`[u, u]` is a `list[User]`, `{'a': c}` a `dict[str, Client]`, `{u}` a `set[User]` and
    `(u, c)` a `tuple[User, Client]`; an element read off each is typed."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(u: User, c: Client):\n"
        "    [u, u][0].save()\n"
        "    {'a': c}['a'].send()\n"
        "    for x in {u}:\n"
        "        x.save()\n"
        "    (u, c)[1].send()\n",
    )
    assert _owner_of(tree, "app/run#f", "__getitem__") == [LIST, DICT, "builtins/tuple#"]
    assert _owner_of(tree, "app/run#f", "__iter__") == ["builtins/set#"]
    assert _owner_of(tree, "app/run#f", "save") == [USER, USER]
    assert _owner_of(tree, "app/run#f", "send") == [CLIENT, CLIENT]


def test_mixed_elements_are_a_closed_list_never_one_of_them(tmp_path: Path):
    """`[u, c]` holds a `User | Client`: a call on an element has no one owner."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(u: User, c: Client):\n    [u, c][0].save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [None]


def test_a_local_literal_keeps_its_class_after_it_is_handed_out(tmp_path: Path):
    """`found = []`: every call on `found` is a `list`'s, at every read; its elements are not
    known once it was handed out (it may have been written to), so `found[0]` is untyped."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(u: User):\n"
        "    found = []\n"
        "    found.append(u)\n"
        "    found.append(u)\n"
        "    found[0].save()\n"
        "    names = {'a': u}\n"
        "    names['b'] = Client()\n"
        "    names['b'].save()\n",
    )
    assert _owner_of(tree, "app/run#f", "append") == [LIST, LIST]
    assert _owner_of(tree, "app/run#f", "__getitem__") == [LIST, DICT]
    assert _owner_of(tree, "app/run#f", "save") == [None, None]


def test_a_comprehension_is_its_class_with_its_elements_type(tmp_path: Path):
    """`[u for _ in xs]` is a `list[User]`; `{k: c for k in ks}` a dict."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(xs, ks, u: User, c: Client):\n"
        "    users = [u for _ in xs]\n"
        "    users[0].save()\n"
        "    clients = {k: c for k in ks}\n"
        "    clients.values()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER]
    assert _owner_of(tree, "app/run#f", "values") == [DICT]


def test_a_literal_writes_the_facts_it_wrote_before(tmp_path: Path):
    """The element types are the scanner's own: the facts still read `array` and `merge`."""
    tree = _scan(
        tmp_path,
        _MODELS + "def g(*a):\n"
        "    return a\n"
        "def f(c):\n"
        "    xs = [1] if c else [2]\n"
        "    g(xs, {'a': 1})\n",
    )
    (call,) = [s for s in _sites(tree, "app/run#f") if s.target.name == "g"]
    assert call.arguments[0].kind == "merge"
    assert [a.kind for a in call.arguments[0].candidates or []] == ["array", "array"]
    assert call.arguments[1].kind == "unresolved"


# -- attributes declared in a class body (step 3) ------------------------------------------

_SERVICE = (
    "from dataclasses import dataclass\n"
    "class HttpClient:\n"
    "    def get(self):\n"
    "        return 1\n"
    "@dataclass\n"
    "class Service:\n"
    "    client: HttpClient\n"
    "    clients: list[HttpClient]\n"
    "    def run(self):\n"
    "        self.client.get()\n"
    "        for c in self.clients:\n"
    "            c.get()\n"
)
_HTTP = "app/run/HttpClient#"


def test_an_attribute_read_on_a_value_takes_its_class_body_declaration(tmp_path: Path):
    """`s.client` with `s: Service` is the `HttpClient` the class body declares (PEP 526), for
    any class: no framework is named. An element of `s.clients` is one too."""
    tree = _scan(
        tmp_path,
        _SERVICE + "def f(s: Service):\n"
        "    s.client.get()\n"
        "    for c in s.clients:\n"
        "        c.get()\n",
    )
    assert _owner_of(tree, "app/run#f", "get") == [_HTTP, _HTTP]


def test_an_attribute_of_self_leaves_its_owner_to_the_writes_and_types_its_elements(
    tmp_path: Path,
):
    """`self.client` is what the object's writes hold (the resolver reads them, ruling R33):
    no owner here; an element of `self.clients` is read off the declaration."""
    tree = _scan(tmp_path, _SERVICE)
    assert _owner_of(tree, "app/run/Service#run", "get") == [None, _HTTP]
    assert _owner_of(tree, "app/run/Service#run", "__iter__") == [None]


# -- isinstance narrowing (step 4) -----------------------------------------------------------


def test_isinstance_narrows_inside_its_branch_only(tmp_path: Path):
    """`isinstance(x, User)` makes `x` a `User` in the body; after the `if`, where the other
    path joins, `x` is what it was."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x):\n    if isinstance(x, User):\n        x.save()\n    x.save()\n",
    )
    saves = [s for s in _sites(tree, "app/run#f") if s.target.name == "save"]
    assert [(s.target.owner, s.receiver_parameter) for s in saves] == [(USER, 0), (None, 0)]


def test_an_early_exit_on_the_negated_test_narrows_the_rest(tmp_path: Path):
    """`if not isinstance(x, User): return` leaves only the path where `x` is a `User`."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x: object):\n"
        "    if not isinstance(x, User):\n"
        "        raise TypeError(x)\n"
        "    x.save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER]


def test_a_tuple_of_classes_is_a_closed_list(tmp_path: Path):
    """`isinstance(x, (User, Client))` makes `x` one of them: no one owner."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x):\n    if isinstance(x, (User, Client)):\n        x.save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [None]


def _one_of(site) -> list[str] | None:
    """The classes a type test leaves the receiver of `site`, where they are several."""
    value = site.receiver_value
    if value is None or any(one.kind != "instance" for one in value.candidates):
        return None
    return [one.symbol for one in value.candidates]


def test_a_test_of_several_classes_writes_them_on_the_call(tmp_path: Path):
    """U6: `isinstance(x, (User, Client))` or `isinstance(x, User | Client)` on a local or a
    parameter, and on `self.s`, writes the call with no owner and `receiver_value` = an object of one
    of both classes;
    the narrowing ends at a write of the name and where the branches join, as A14's one-class
    narrowing does."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x):\n    if isinstance(x, (User, Client)):\n        x.save()\n"
        "def g(x: User | Client | int):\n    if isinstance(x, User | Client):\n        x.save()\n"
        "    x.save()\n"
        "def h(x):\n    if isinstance(x, User | Client):\n        x = make()\n        x.save()\n"
        "class S:\n    def m(self):\n        if isinstance(self.s, (User, Client)):\n"
        "            self.s.save()\n",
    )

    def narrowed(caller: str) -> list[list[str] | None]:
        return [_one_of(site) for site in _sites(tree, caller) if site.target.name == "save"]

    assert narrowed("app/run#f") == [[USER, CLIENT]]
    assert narrowed("app/run#g") == [[USER, CLIENT], None]
    assert narrowed("app/run#h") == [None]
    assert narrowed("app/run/S#m") == [[USER, CLIENT]]
    assert _owner_of(tree, "app/run#f", "save") == [None]


def test_a_class_ruled_out_by_a_test_is_left_out_after_it(tmp_path: Path):
    """R33, narrowing by elimination: past `if isinstance(x, C): return` (or `raise`,
    `continue`, `break`), and in the `else` of a positive test, `x` is its type minus C. One
    member left is the owner; several are the call's `receiver_value`; none left narrows nothing."""
    tree = _scan(
        tmp_path,
        _MODELS + "def e(x: User | Client):\n    if isinstance(x, User):\n        return\n"
        "    x.send()\n"
        "def f(x: User | Client | int):\n    if isinstance(x, User):\n        pass\n"
        "    else:\n        x.send()\n"
        "def g(x):\n    if not isinstance(x, (User, Client)):\n        raise TypeError(x)\n"
        "    if isinstance(x, User):\n        raise TypeError(x)\n    x.send()\n"
        "def h(xs: list[User | Client]):\n    for x in xs:\n        if isinstance(x, User):\n"
        "            continue\n        x.send()\n"
        "def k(x: User):\n    if isinstance(x, User):\n        return\n    x.send()\n",
    )

    def called(caller: str) -> list[tuple[str | None, list[str] | None]]:
        return [
            (site.target.owner, _one_of(site))
            for site in _sites(tree, caller)
            if site.target.name == "send"
        ]

    assert called("app/run#e") == [(CLIENT, None)]
    assert called("app/run#f") == [(None, [CLIENT, "builtins/int#"])]
    assert called("app/run#g") == [(CLIENT, None)]
    assert called("app/run#h") == [(CLIENT, None)]
    assert called("app/run#k") == [(USER, None)]


def test_a_narrowing_ends_at_a_join_and_the_value_stays(tmp_path: Path):
    """R33: a narrowing made in one arm (`if c: if isinstance(x, Client): return`) ends where
    the arms join; `x` is then the value it was, not a value the scanner lost, so a later test
    narrows it again and a read off it is written (zulip's `do_update_message`)."""
    tree = _scan(
        tmp_path,
        "from dataclasses import dataclass\n"
        "@dataclass\nclass S:\n    orig: int\n    def go(self): ...\n"
        "@dataclass\nclass D:\n    other: int\n"
        "def f(x: S | D, c: bool):\n    if c:\n"
        "        if isinstance(x, D):\n            return\n"
        "    assert isinstance(x, S)\n    x.orig\n    x.go()\n",
    )
    assert [
        (site.target.owner, site.target.name)
        for site in _sites(tree, "app/run#f")
        if site.target.name in ("orig", "go")
    ] == [("app/run/S#", "orig"), ("app/run/S#", "go")]


def test_a_member_left_by_elimination_keeps_its_type_arguments(tmp_path: Path):
    """R33: `instr: str | Iterable[User]` past `if isinstance(instr, str): return` is an
    `Iterable[User]`, so iterating it gives `User`s (HA `_async_string_to_lower_list`)."""
    tree = _scan(
        tmp_path,
        "from collections.abc import Iterable\n" + _MODELS + "def f(instr: str | Iterable[User]):\n"
        "    if isinstance(instr, str):\n        return\n"
        "    for one in instr:\n        one.save()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER]


def test_an_exact_type_test_narrows_and_names_what_it_ruled_out(tmp_path: Path):
    """U7 (R34): `type(x) is C` / `type(x) == C` makes `x` exactly a C in its body; past
    `if type(x) is C: return`, `x` is its type minus C, and the call names C in
    `narrowed_exact`, so the resolver can put C back where a subclass of C passes the test
    false. The narrowing holds past a join of a later test's arm."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x: User | Client):\n    if type(x) is User:\n        return\n"
        "    x.send()\n"
        "def g(x: User | Client):\n    if type(x) == User:\n        x.send()\n"
        "def h(x: User | Client, c: bool):\n    if type(x) is User:\n        return\n"
        "    if c:\n        assert isinstance(x, Client)\n    x.send()\n",
    )

    def called(caller: str) -> list[tuple[str | None, list[str] | None, list[str] | None]]:
        return [
            (site.target.owner, _one_of(site), site.narrowed_exact)
            for site in _sites(tree, caller)
            if site.target.name == "send"
        ]

    assert called("app/run#f") == [(None, [CLIENT], [USER])]
    assert called("app/run#g") == [(USER, None, None)]
    assert called("app/run#h") == [(None, [CLIENT], [USER])]


_ABC = (
    "class A:\n    def m(self): ...\n"
    "class SubA(A):\n    def m(self): ...\n"
    "class B:\n    def m(self): ...\n"
    "class C:\n    def m(self): ...\n"
)


def _m(tree, caller: str) -> list[tuple[str | None, list[str] | None]]:
    return [
        (site.target.owner, _one_of(site))
        for site in _sites(tree, caller)
        if site.target.name == "m"
    ]


def _exact(tree, caller: str) -> list[tuple[str | None, list[str] | None, list[str] | None]]:
    return [
        (site.target.owner, _one_of(site), site.narrowed_exact)
        for site in _sites(tree, caller)
        if site.target.name == "m"
    ]


def test_an_exact_elimination_holds_through_a_later_test(tmp_path: Path):
    """U7 (R34) with R33: past `type(x) is A`, a later `isinstance(x, B)` or `type(x) is B`
    takes B out too, and the call still names A in `narrowed_exact`, since a `SubA` passes
    `type(x) is A` false and reaches the call (R29 review)."""
    tree = _scan(
        tmp_path,
        _ABC + "def f(x: A | B | C):\n    if type(x) is A:\n        pass\n"
        "    elif isinstance(x, B):\n        pass\n    else:\n        x.m()\n"
        "def g(x: A | B | C):\n    if type(x) is A:\n        pass\n"
        "    elif type(x) is B:\n        pass\n    else:\n        x.m()\n",
    )
    assert _exact(tree, "app/run#f") == [(None, ["app/run/C#"], ["app/run/A#"])]
    assert _exact(tree, "app/run#g") == [(None, ["app/run/C#"], ["app/run/A#", "app/run/B#"])]


def test_elimination_takes_out_a_member_below_the_tested_class(tmp_path: Path):
    """R33: past `if isinstance(x, A): return`, a member that is a subclass of A (`SubA`) is
    ruled out with A."""
    tree = _scan(
        tmp_path,
        _ABC + "def f(x: A | SubA | B):\n    if isinstance(x, A):\n        return\n    x.m()\n",
    )
    assert _m(tree, "app/run#f") == [("app/run/B#", None)]


def test_a_test_narrows_nothing_in_the_right_operand_of_an_or(tmp_path: Path):
    """R33: `isinstance(x, A) or x.m()` runs `x.m()` only where the test is false, so `x` is
    not an `A` there: not narrowed to A."""
    tree = _scan(
        tmp_path,
        _ABC + "def f(x: A | B):\n    isinstance(x, A) or x.m()\n",
    )
    ((owner, narrowed),) = _m(tree, "app/run#f")
    assert owner != "app/run/A#" and narrowed != ["app/run/A#"]


def test_a_test_narrows_the_operands_after_it_in_an_and(tmp_path: Path):
    """R33: `isinstance(k, User) and k.save()` makes `k` a `User` in the right operand (the
    user's 2026-12-03 ruling reads `a and b` as a test); past the expression `k` is as before."""
    tree = _scan(
        tmp_path,
        _MODELS + "def a(k: User | Client):\n"
        "    if (isinstance(k, int) and k > 0) or (isinstance(k, User) and k.save()):\n"
        "        pass\n"
        "    k.save()\n",
    )
    assert [
        (site.target.owner, _one_of(site))
        for site in _sites(tree, "app/run#a")
        if site.target.name == "save"
    ] == [(USER, None), (None, None)]


def test_no_narrowing_survives_a_reassignment(tmp_path: Path):
    """`x = make()` inside the branch: `x` is the new value, not the tested one."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(x):\n"
        "    if not isinstance(x, User):\n"
        "        return\n"
        "    x = make()\n"
        "    x.save()\n"
        "    y = x\n"
        "    if isinstance(y, Client):\n"
        "        y = make()\n"
        "        y.send()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [None]
    assert _owner_of(tree, "app/run#f", "send") == [None]


def test_and_narrows_each_name_it_tests(tmp_path: Path):
    """`isinstance(a, User) and isinstance(b, Client)` narrows both in the body."""
    tree = _scan(
        tmp_path,
        _MODELS + "def f(a, b):\n"
        "    if isinstance(a, User) and isinstance(b, Client):\n"
        "        a.save()\n"
        "        b.send()\n",
    )
    assert _owner_of(tree, "app/run#f", "save") == [USER]
    assert _owner_of(tree, "app/run#f", "send") == [CLIENT]


# -- a generic class's written parents (step 6) --------------------------------------------


def test_a_class_writes_its_generic_parents_and_its_parameters(tmp_path: Path):
    """`class Repo(Base[User], Mixin[User, int])` keeps each parent's type arguments (D00 §5a
    `supertype`, `generic_interfaces`); `class Base(Generic[T])` its parameter `T`."""
    from sextant.domain.facts import SymbolFact

    tree = _scan(
        tmp_path,
        _MODELS + "from typing import Generic, TypeVar\n"
        "T = TypeVar('T')\n"
        "K = TypeVar('K')\n"
        "class Base(Generic[T]):\n    pass\n"
        "class Mixin(Generic[T, K]):\n    pass\n"
        "class Plain:\n    pass\n"
        "class Repo(Base[User], Plain, Mixin[User, int]):\n    pass\n",
    )
    classes = {
        fact.symbol.split(" ")[-1]: fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and fact.construct_kind == "class"
    }
    base, repo = classes["app/run/Base#"], classes["app/run/Repo#"]
    assert [p.name for p in base.type_parameters] == ["T"]
    assert repo.supertype is not None
    assert (repo.supertype.symbol, [a.symbol for a in repo.supertype.arguments]) == (
        "app/run/Base#",
        [USER],
    )
    assert [(g.symbol, [a.symbol for a in g.arguments]) for g in repo.generic_interfaces] == [
        ("app/run/Mixin#", [USER, "builtins/int#"])
    ]


def test_a_bare_qualifier_gives_no_type_and_a_wrapped_one_its_argument(tmp_path: Path):
    """`limit: Final = 3` says how the name is bound, not its type: no owner and no field type
    naming `typing/Final#`; `client: Final[Client]` and `ClassVar[Client]` are `Client`."""
    from sextant.domain.facts import SymbolFact

    tree = _scan(
        tmp_path,
        "from typing import ClassVar, Final\n"
        "class Client:\n    def send(self):\n        return 1\n"
        "class Box:\n"
        "    limit: Final = 3\n"
        "    client: Final[Client]\n"
        "    shared: ClassVar[Client]\n"
        "def f(b: Box):\n"
        "    b.limit.bit_length()\n"
        "    b.client.send()\n"
        "    b.shared.send()\n",
    )
    fields = {
        fact.symbol.split(" ")[-1]: fact.signature.returns.symbol
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and fact.construct_kind == "field" and fact.signature
        if fact.signature.returns is not None
    }
    assert fields["app/run/Box#limit."] != "typing/Final#"
    assert _owner_of(tree, "app/run#f", "bit_length") == [None]
    assert _owner_of(tree, "app/run#f", "send") == ["app/run/Client#", "app/run/Client#"]


def test_a_return_written_self_is_kept_as_written(tmp_path: Path):
    """`def make(cls) -> Self` writes `Self` as its return (D00 §5a), not the defining class."""
    from sextant.domain.facts import SymbolFact

    tree = _scan(
        tmp_path,
        "from typing import Self\nclass Repo:\n"
        "    @classmethod\n    def make(cls) -> Self:\n        return cls()\n",
    )
    (make,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and "#make(" in fact.symbol
    ]
    assert make.signature is not None and make.signature.returns is not None
    assert make.signature.returns.symbol == "Self"


# -- the headers of the files a file imports (round 1, item 2) ---------------------------


def _scan_files(tmp_path: Path, files: dict[str, str]):
    from sextant.application.ports.scanner import ScanRequest
    from sextant.domain.factfile import read_fact_tree
    from sextant.ingress.extract.python.scanner import PythonScanner

    root = tmp_path / "src"
    for name, text in files.items():
        path = root / "app" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    out = tmp_path / "facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="shop", coordinates="shop", version="1.0.0", classes_dir=root, out_dir=out
        )
    )
    return read_fact_tree(out)


_OTHER = (
    "from typing import Iterator\n"
    "class Client:\n    def send(self):\n        return 1\n"
    "class User:\n    def save(self):\n        return 1\n"
    "def rows() -> Iterator[dict[str, int]]:\n    return fetch()\n"
    "class Svc:\n    client: Client\n    users: list[User]\n"
    "class Users(list[User]):\n    pass\n"
)


def test_another_files_declared_return_types_what_is_read_off_its_result(tmp_path: Path):
    """`rows() -> Iterator[dict[str, int]]` in `a.py`: in `b.py`, each row is a `dict`."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER,
            "b.py": "from app.a import rows\ndef f():\n    for r in rows():\n        r.get('x')\n",
        },
    )
    assert _owner_of(tree, "app/b#f", "get") == [DICT]
    assert _owner_of(tree, "app/b#f", "__iter__") == [None]


def test_another_files_class_body_types_an_attribute_read_on_a_value(tmp_path: Path):
    """`s.client` with `s: Svc` from `a.py` is the `Client` its body declares; an element of
    `s.users` a `User`; and a library method inherited by a class of `a.py` is read there."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER,
            "b.py": "from app.a import Svc, Users\n"
            "def f(s: Svc, u: Users):\n"
            "    s.client.send()\n"
            "    for x in s.users:\n        x.save()\n"
            "    u.pop().save()\n",
        },
    )
    assert _owner_of(tree, "app/b#f", "send") == ["app/a/Client#"]
    assert _owner_of(tree, "app/b#f", "save") == ["app/a/User#", "app/a/User#"]


def test_a_class_re_exported_by_a_package_is_read_from_where_it_is_defined(tmp_path: Path):
    """`from app.pkg import Svc`, where `app/pkg/__init__.py` re-exports it from `.svc`: the
    header of the file that defines it answers."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER,
            "pkg/__init__.py": "from .svc import Svc\n",
            "pkg/svc.py": "from app.a import Client\nclass Svc:\n    client: Client\n",
            "b.py": "from app.pkg import Svc\ndef f(s: Svc):\n    s.client.send()\n",
        },
    )
    assert _owner_of(tree, "app/b#f", "send") == ["app/a/Client#"]


def test_an_attribute_whose_declared_class_is_a_descriptor_is_what_its_get_gives(
    tmp_path: Path,
):
    """`price: Typed[Client]` where `Typed` defines `__get__`: reading `obj.price` runs it, so
    the attribute is never a `Typed` (a library descriptor gives what its `__get__` is written
    to return; this one's is a body of the module, not read here); a class whose methods are
    not read may be a descriptor, so its declaration gives nothing."""
    tree = _scan(
        tmp_path,
        "from typing import Generic, TypeVar, overload\n"
        "T = TypeVar('T')\n"
        "class Client:\n    def send(self):\n        return 1\n"
        "class Typed(Generic[T]):\n"
        "    def __get__(self, instance: object, owner: object) -> T: ...\n"
        "    def send(self):\n        return 2\n"
        "class Box:\n    price: Typed[Client]\n" + _MODELS + "class Other:\n    user: User\n"
        "def f(b: Box, o: Other):\n    b.price.send()\n    o.user.save()\n",
    )
    assert _owner_of(tree, "app/run#f", "send") == [None]
    assert _owner_of(tree, "app/run#f", "save") == [None]


def test_another_files_alias_of_a_type_is_that_type_and_names_no_class_itself(tmp_path: Path):
    """`SaveFixture = Callable[...]` in `a.py` is a second name for that type: written as a
    type in `b.py` it is what `Callable[...]` written there is, never the path
    `app/a/SaveFixture#`; a name of a plain value is no type. A `NewType` of a class is that
    class, whose methods its values have."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER
            + "from typing import Callable, NewType\n"
            + "SaveFixture = Callable[[int], None]\nCOUNT = len('abc')\n"
            + "ClientId = NewType('ClientId', Client)\n",
            "b.py": "from typing import Callable\nfrom app.a import COUNT, SaveFixture, ClientId\n"
            "def f(save: SaveFixture, c: ClientId):\n    save(1)\n    c.send()\n"
            "def g(save: Callable[[int], None]):\n    save(1)\n"
            "def h(save: COUNT):\n    save(1)\n",
        },
    )
    assert _owner_of(tree, "app/b#f", "__call__") == _owner_of(tree, "app/b#g", "__call__")
    assert _owner_of(tree, "app/b#h", "__call__") == [None]
    assert _owner_of(tree, "app/b#f", "send") == ["app/a/Client#"]


def test_calling_a_newtype_hands_back_its_argument(tmp_path: Path):
    """`ClientId(c)`, `ClientId = NewType("ClientId", Client)`, is no construction: at run time
    it hands `c` back, so no call is written and the value is `c` (round 2, item 3)."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER + "from typing import NewType\nClientId = NewType('ClientId', Client)\n",
            "b.py": "from app.a import ClientId, Client\n"
            "def f(c: Client):\n    ClientId(c).send()\n",
        },
    )
    sites = _sites(tree, "app/b#f")
    # The receiver is the parameter `c` itself, which the resolver follows.
    assert [(s.target.name, s.receiver_parameter) for s in sites] == [("send", 0)]


def test_a_newtype_of_a_newtype_is_still_the_class_it_wraps(tmp_path: Path):
    """polar's `AsyncReadSession = NewType(..., _AsyncSession)` then `AsyncSession =
    NewType(..., AsyncReadSession)`: a parameter written `AsyncSession` holds the class."""
    tree = _scan_files(
        tmp_path,
        {
            "a.py": _OTHER + "from typing import NewType\n"
            "ReadClient = NewType('ReadClient', Client)\n"
            "WriteClient = NewType('WriteClient', ReadClient)\n",
            "b.py": "from app.a import WriteClient\ndef f(c: WriteClient):\n    c.send()\n",
        },
    )
    assert _owner_of(tree, "app/b#f", "send") == ["app/a/Client#"]


def test_a_type_of_x_value_keeps_its_form(tmp_path: Path):
    """`c: type[Client]` declares `c` as the class object, the scanner's `builtins/type#`
    holding `Client` (A11), not as an instance of `Client`."""
    tree = _scan(tmp_path, _MODELS + "def f(c: type[Client]):\n    c()\n")
    declared = [
        fact.signature.parameters[0].type
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and "app/run#f(" in fact.symbol
    ]
    assert [(t.symbol, [a.symbol for a in t.arguments]) for t in declared] == [
        ("builtins/type#", [CLIENT])
    ]


# -- written types, part 1 (plan 2026-12-06 Task 8: A13, A14) -------------------------------


def test_cast_gives_its_type(tmp_path: Path):
    """A13: typeshed writes `cast(typ: type[_T], val: Any) -> _T`, so `cast(Client, v)` is a
    `Client`, as a JVM `checkcast` names the owner of the next call."""
    tree = _scan(
        tmp_path,
        _MODELS + "from typing import cast\n"
        "def f(u):\n"
        "    c = cast(Client, make())\n"
        "    c.get(u)\n",
    )
    assert _owner_of(tree, "app/run#f", "get") == [CLIENT]


def test_assert_isinstance_narrows(tmp_path: Path):
    """A14: `assert isinstance(s, Session)` is `if not isinstance(s, Session): raise`, so past
    it `s` is a `Session`."""
    tree = _scan(
        tmp_path,
        "from app.models import Session\n"
        "def f(s, u):\n"
        "    assert isinstance(s, Session)\n"
        "    s.get(u)\n",
    )
    assert _owner_of(tree, "app/run#f", "get") == ["app/models/Session#"]


def test_isinstance_on_a_field_holds_until_written_or_a_self_call(tmp_path: Path):
    """A14 (controller's call 3): `isinstance(self.s, Session)` makes `self.s` a `Session` in
    the body until the method writes `self.s` or calls a method on `self`; past the `if`, where
    the other path joins, it is what the writes hold (no owner)."""
    tree = _scan(
        tmp_path,
        "from app.models import Session\n"
        "class W:\n"
        "    def run(self, u):\n"
        "        if isinstance(self.s, Session):\n"
        "            self.s.get(u)\n"
        "            self.s = other()\n"
        "            self.s.get(u)\n"
        "        if isinstance(self.s, Session):\n"
        "            self.s.get(u)\n"
        "            self.reset()\n"
        "            self.s.get(u)\n"
        "        self.s.get(u)\n",
    )
    session = "app/models/Session#"
    assert _owner_of(tree, "app/run/W#run", "get") == [session, None, session, None, None]


def test_a_field_narrowing_ends_where_a_loop_or_a_handler_may_have_ended_it(tmp_path: Path):
    """A loop whose body writes `self.s` runs again after the write, so the narrowing does not
    hold at the top of the body; a handler starts from any point of its `try`, so a narrowing
    the `try` made holds there only where it held before the `try`."""
    tree = _scan(
        tmp_path,
        "from app.models import Session\n"
        "class W:\n"
        "    def run(self, xs):\n"
        "        if isinstance(self.s, Session):\n"
        "            for x in xs:\n"
        "                self.s.get(x)\n"
        "                self.s = other()\n"
        "        if isinstance(self.s, Session):\n"
        "            for x in xs:\n"
        "                self.s.get(x)\n"
        "        try:\n"
        "            if not isinstance(self.s, Session):\n"
        "                raise ValueError()\n"
        "            self.s.get(1)\n"
        "        except ValueError:\n"
        "            self.s.get(2)\n",
    )
    session = "app/models/Session#"
    assert _owner_of(tree, "app/run/W#run", "get") == [None, session, session, None]


def test_an_assert_narrowing_does_not_outlive_a_try_a_loop_or_a_with(tmp_path: Path):
    """`assert isinstance(self.s, Session)` narrows past it, but a handler may start before it
    ran (`except AssertionError`), a loop may run no pass, and a `with` may swallow the error:
    after each, `self.s` is what the writes hold (review of Task 8, Minor 3)."""
    tree = _scan(
        tmp_path,
        "from app.models import Session\n"
        "class W:\n"
        "    def run(self, xs, lock):\n"
        "        try:\n"
        "            assert isinstance(self.s, Session)\n"
        "            self.s.get(1)\n"
        "        except AssertionError:\n"
        "            self.s.get(2)\n"
        "        self.s.get(3)\n"
        "        for x in xs:\n"
        "            assert isinstance(self.s, Session)\n"
        "        self.s.get(4)\n"
        "        with lock:\n"
        "            assert isinstance(self.s, Session)\n"
        "        self.s.get(5)\n",
    )
    session = "app/models/Session#"
    assert _owner_of(tree, "app/run/W#run", "get") == [session, None, None, None, None]


def test_cast_reads_its_type_as_an_annotation_is_read(tmp_path: Path):
    """A13: `cast(Client | None, v)` and `cast(Optional[Client], v)` name `Client`, as the
    annotation reader reads them (review of Task 8, Minor 4)."""
    tree = _scan(
        tmp_path,
        _MODELS + "from typing import Optional, cast\n"
        "def f(u):\n"
        "    cast(Client | None, make()).get(u)\n"
        "    cast(Optional[Client], make()).get(u)\n",
    )
    assert _owner_of(tree, "app/run#f", "get") == [CLIENT, CLIENT]
