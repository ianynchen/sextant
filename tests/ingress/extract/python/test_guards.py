"""`PythonScanner`: the tests a call runs under within its own body (D00 §5 `call_site.guards`,
OI-368, plan 2026-11-08-python-fastapi-inbound Task 10b, approved by the user 2026-11-09).

Each guard is an `if` test (or a conditional expression's) that the scanner does not decide: its
text, which arm the call is in (`holds`), and the names it reads. A call after an arm that always
returns runs only where that arm's test went the other way; an arm that always raises guards
nothing, since its test only decides whether the program goes on. A test the
language decides (a constant, `typing.TYPE_CHECKING`) writes nothing. Every tree is built in
`tmp_path`; nothing is imported or run."""

from pathlib import Path

from test_flow import _scan, _sites

from sextant.domain.facts import CallArgument, CallSiteFact, FieldWriteFact, MethodReturnFact


def _guards(sites) -> dict[str, list[tuple[str, bool, list[str]]] | None]:
    return {
        name: None
        if site.guards is None
        else [(guard.test, guard.holds, list(guard.reads)) for guard in site.guards]
        for name, site in sites.items()
    }


def test_each_arm_and_an_early_return_guard_the_calls_under_them(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "def f(flag, s):\n"
        "    a()\n"
        "    if s.ENV != 'prod':\n"
        "        b()\n"
        "    else:\n"
        "        c()\n"
        "    if flag:\n"
        "        return\n"
        "    d()\n"
        "    e() if s.X else g()\n",
    )

    enter = ("s.ENV != 'prod'", True, ["s.ENV"])
    stay = ("flag", False, ["flag"])
    # `s.ENV` and `s.X` read attributes of the parameter `s`: each read is an ownerless call
    # on it (fact schema 21), named as the attribute; the calls this test is about are the rest.
    reads = [
        f.target.name
        for f in facts
        if isinstance(f, CallSiteFact) and f.target.name in ("ENV", "X")
    ]
    assert sorted(reads) == ["ENV", "X"]
    facts = [
        f for f in facts if not (isinstance(f, CallSiteFact) and f.target.name in ("ENV", "X"))
    ]
    assert _guards(_sites(facts)) == {
        "a": None,
        "b": [enter],
        "c": [("s.ENV != 'prod'", False, ["s.ENV"])],
        "d": [stay],
        "e": [stay, ("s.X", True, ["s.X"])],
        "g": [stay, ("s.X", False, ["s.X"])],
    }


def test_an_elif_is_under_the_test_before_it_too(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "def f(x, y):\n"
        "    if x:\n"
        "        a()\n"
        "    elif y and not x:\n"
        "        b()\n"
        "    if run(x):\n"
        "        return\n"
        "    c()\n",
    )

    sites = _sites(facts)
    assert _guards({name: sites[name] for name in ("a", "b", "c")}) == {
        "a": [("x", True, ["x"])],
        "b": [("x", False, ["x"]), ("y and (not x)", True, ["y", "x"])],
        "c": [("run(x)", False, ["run", "x"])],
    }


def test_a_test_whose_arm_raises_guards_nothing(tmp_path: Path):
    """`if bad: raise ...` decides only whether the program goes on (polar's
    `add_versioned_routers` validates its default version so): the code after it, and the arm
    beside a raising one, run wherever the program runs, so neither carries the test."""
    facts = _scan(
        tmp_path,
        "def f(x, y):\n"
        "    if run(x):\n"
        "        raise ValueError\n"
        "    a()\n"
        "    if y:\n"
        "        b()\n"
        "    else:\n"
        "        raise KeyError()\n",
    )

    sites = _sites(facts)
    assert _guards({name: sites[name] for name in ("a", "b")}) == {"a": None, "b": None}


def test_a_test_the_language_decides_guards_only_the_arm_that_never_runs(tmp_path: Path):
    """The arm that runs is under no test. The arm that never runs (OI-562) is under the test
    with its written value (`value`: false, `when`: true), which the resolver decides false."""
    facts = _scan(
        tmp_path,
        "import typing\n"
        "def f():\n"
        "    if typing.TYPE_CHECKING:\n"
        "        a()\n"
        "    else:\n"
        "        b()\n"
        "    if True:\n"
        "        c()\n"
        "    if not False:\n"
        "        d()\n",
    )

    sites = _sites(facts)
    assert _guards(sites) == {
        "a": [("typing.TYPE_CHECKING", True, [])],
        "b": None,
        "c": None,
        "d": None,
    }
    (dead,) = sites["a"].guards
    assert (dead.value.kind, dead.value.value, dead.when) == ("boolean", False, "true")


def test_a_nested_function_starts_with_no_guard(tmp_path: Path):
    """A function defined under a test runs when it is called: its calls carry their own body's
    tests only, the caller's being the resolver's to follow."""
    facts = _scan(
        tmp_path,
        "def f(flag):\n    if flag:\n        def inner():\n            a()\n        inner()\n",
    )

    inner = [
        site
        for site in facts
        if getattr(site, "kind", None) == "call_site" and site.target.name == "a"
    ]
    assert [site.guards for site in inner] == [None]
    assert list(_guards(_sites(facts)).values()) == [[("flag", True, ["flag"])]]


def test_a_narrowing_test_guards_both_arms(tmp_path: Path):
    """An `isinstance` test narrows a local in each arm, and each arm's calls carry the test."""
    facts = _scan(
        tmp_path,
        "class A:\n"
        "    pass\n"
        "def f(x):\n"
        "    if isinstance(x, A):\n"
        "        a(x)\n"
        "    else:\n"
        "        b(x)\n",
    )

    sites = _sites(facts)
    assert _guards({name: sites[name] for name in ("a", "b")}) == {
        "a": [("isinstance(x, A)", True, ["isinstance", "x", "A"])],
        "b": [("isinstance(x, A)", False, ["isinstance", "x", "A"])],
    }


def test_a_raise_inside_with_or_try_finally_always_raises(tmp_path: Path):
    """Review Minor 8: an arm whose raise sits in a `with` or a `try ... finally` always raises,
    as `_falls_through` reads it, so it guards nothing either."""
    facts = _scan(
        tmp_path,
        "def f(x, y):\n"
        "    if not x:\n"
        "        with g():\n"
        "            raise ValueError\n"
        "    a()\n"
        "    if not y:\n"
        "        try:\n"
        "            raise KeyError\n"
        "        finally:\n"
        "            h()\n"
        "    b()\n",
    )

    sites = _sites(facts)
    assert _guards({name: sites[name] for name in ("a", "b")}) == {"a": None, "b": None}


def test_the_main_block_test_guards_nothing(tmp_path: Path):
    """Ruled 2026-11-09 (review Major 2): `__name__ == "__main__"` is an entry point."""
    facts = _scan(
        tmp_path,
        "def f():\n"
        "    if __name__ == '__main__':\n"
        "        a()\n"
        "    if '__main__' != __name__:\n"
        "        return\n"
        "    b()\n",
    )

    sites = _sites(facts)
    assert _guards({name: sites[name] for name in ("a", "b")}) == {"a": None, "b": None}


def test_a_field_write_carries_the_tests_it_runs_under(tmp_path: Path):
    """D00 §5 `field_write.guards` (fact schema 23, ruling R1 of 2026-11-25, OI-508, OI-509):
    a write to a name carries the tests it runs under within its own body, outermost first, by
    the rules of a call's. A write under none, and one under a test the language decides,
    carries none."""
    facts = _scan(
        tmp_path,
        "import os\n"
        "from typing import TYPE_CHECKING\n"
        "A = ['a']\n"
        "if os.environ:\n"
        "    A += ['b']\n"
        "    if os.sep:\n"
        "        B = 1\n"
        "else:\n"
        "    C = 2\n"
        "if not TYPE_CHECKING:\n"
        "    D = 3\n"
        "def f(flag):\n"
        "    global E\n"
        "    if flag:\n"
        "        return\n"
        "    E = 4\n"
        "class K:\n"
        "    def __init__(self, flag):\n"
        "        if flag:\n"
        "            self.x = 5\n",
    )

    written = [
        (
            fact.field.rsplit("#", 1)[1],
            None
            if fact.guards is None
            else [(guard.test, guard.holds, list(guard.reads)) for guard in fact.guards],
        )
        for fact in facts
        if isinstance(fact, FieldWriteFact)
    ]
    outer = ("os.environ", True, ["os.environ"])
    assert written == [
        ("A.", None),
        ("A.", [outer]),
        ("B.", [outer, ("os.sep", True, ["os.sep"])]),
        ("C.", [("os.environ", False, ["os.environ"])]),
        ("D.", None),
        ("E.", [("flag", False, ["flag"])]),
        ("x.", [("flag", True, ["flag"])]),
    ]


def test_a_return_carries_the_tests_it_runs_under(tmp_path: Path):
    """D00 §5 `method_return.guards` (fact schema 24, ruling R5 of 2026-11-25, OI-532): a
    `return` carries the tests it runs under within its own body, by the rules of a call's:
    the return after an arm that always returns is under that arm's test, the other way."""
    facts = _scan(
        tmp_path,
        "def d(function=None, x=1):\n"
        "    if function:\n"
        "        return wrap(function)\n"
        "    return wrap\n"
        "def plain():\n"
        "    return 1\n",
    )

    returned = {
        (fact.method.rsplit("#", 1)[1].split("(")[0], fact.ordinal): None
        if fact.guards is None
        else [(guard.test, guard.holds) for guard in fact.guards]
        for fact in facts
        if isinstance(fact, MethodReturnFact)
    }
    assert returned == {
        ("d", 0): [("function", True)],
        ("d", 1): [("function", False)],
        ("plain", 0): None,
    }


def test_a_test_of_one_value_states_the_value_and_when_it_is_true(tmp_path: Path):
    """D00 §5 `guards[].value` and `when` (fact schema 24, ruling R2 of 2026-11-25): a test
    that is one value (`x`), its negation (`not x`), or its comparison with `None` by `is`
    states the value it reads, in the argument grammar, and what of it makes the test true.
    Every other form states neither."""
    facts = _scan(
        tmp_path,
        "FLAG = True\n"
        "def f(p, q):\n"
        "    if p:\n"
        "        a()\n"
        "    if not q:\n"
        "        b()\n"
        "    if p is None:\n"
        "        c()\n"
        "    if q is not None:\n"
        "        d()\n"
        "    if FLAG:\n"
        "        e()\n"
        "    if p == 1:\n"
        "        g()\n"
        "    if p and q:\n"
        "        h()\n"
        "    if p in (1, 2):\n"
        "        k()\n",
    )

    stated = {
        name: [
            (guard.when, None if guard.value is None else (guard.value.kind, guard.value.value))
            for guard in site.guards
        ]
        for name, site in _sites(facts).items()
    }
    assert stated["a"] == [("true", ("parameter", 0))]
    assert stated["b"] == [("false", ("parameter", 1))]
    assert stated["c"] == [("null", ("parameter", 0))]
    assert stated["d"] == [("not_null", ("parameter", 1))]
    assert stated["e"] == [("true", ("field", None))]
    assert stated["g"] == stated["h"] == stated["k"] == [(None, None)]


def test_a_test_that_compares_a_read_with_texts_names_the_read(tmp_path: Path):
    """D00 §5 `guards[].value` and `when` (fact schema 33, approved 2026-12-26): a test
    that is one comparison of a read with written texts, or its negation, names the read's
    result and says whether the test is true where the value is one of the texts. The
    statements after an arm that always returns carry it with `holds` false. A test of two
    parts names the read with no `when`. A comparison with a name is named too, and its
    read carries the value (`compared_to`, fact schema 28)."""
    facts = _scan(
        tmp_path,
        "P = 'POST'\n"
        "def f(r):\n"
        "    if r.one == 'POST':\n"
        "        a()\n"
        "    if not r.two == 'POST':\n"
        "        b()\n"
        "    if r.three not in ('GET', 'HEAD'):\n"
        "        return c()\n"
        "    if r.four != 'POST' and r.body:\n"
        "        d()\n"
        "    if r.five == P:\n"
        "        e()\n"
        "    g()\n",
    )
    sites = _sites(facts)
    reads = {site.result: name for name, site in sites.items()}

    assert {
        name: [
            (guard.value and reads.get(guard.value.source), guard.when, guard.holds)
            for guard in site.guards
        ]
        for name, site in sites.items()
        if name in "abcdeg" and site.guards
    } == {
        "a": [("one", "one_of", True)],
        "b": [("two", "not_one_of", True)],
        "c": [("three", "not_one_of", True)],
        # One part of two: the test reads it, not decided (fact schema 28).
        "d": [("three", "not_one_of", False), ("four", None, True)],
        # A comparison with a name: the read carries `compared_to`.
        "e": [("three", "not_one_of", False), ("five", "one_of", True)],
        "g": [("three", "not_one_of", False)],
    }
    assert sites["five"].compared_to == CallArgument(kind="field", symbol="app/m#P.")


def _arms(argument: CallArgument) -> list[tuple[str, object, list[tuple[str, bool]] | None]]:
    """A `merge`'s candidates as (kind, value, guards)."""
    assert argument.kind == "merge", argument
    return [
        (
            c.kind,
            c.value,
            None if c.guards is None else [(g.test, g.holds) for g in c.guards],
        )
        for c in argument.candidates or []
    ]


def test_or_in_a_call_argument_guards_each_candidate(tmp_path: Path):
    """D00 §5 `merge` candidate `guards` (fact schema 29, D1): `a or b` reads `a` where
    `a` is true and `b` where it is false."""
    facts = _scan(tmp_path, "def f(o):\n    url = o or 'https://d.example/p'\n    use(url)\n")

    argument = _sites(facts)["use"].arguments[0]
    assert _arms(argument) == [
        ("parameter", 0, [("o", True)]),
        ("string", "https://d.example/p", [("o", False)]),
    ]


def test_and_and_ifexp_arms(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "def f(p, q, r, x, y):\n    use(p and q)\n    make(x if r else y)\n    run(p or q or r)\n",
    )

    sites = _sites(facts)
    assert _arms(sites["use"].arguments[0]) == [
        ("parameter", 0, [("p", False)]),
        ("parameter", 1, [("p", True)]),
    ]
    assert _arms(sites["make"].arguments[0]) == [
        ("parameter", 3, [("r", True)]),
        ("parameter", 4, [("r", False)]),
    ]
    assert _arms(sites["run"].arguments[0]) == [
        ("parameter", 0, [("p", True)]),
        ("parameter", 1, [("p", False), ("q", True)]),
        ("parameter", 2, [("p", False), ("q", False)]),
    ]


def test_a_field_write_of_or_is_one_write_per_arm(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "D = 'https://d.example/p'\n"
        "class C:\n"
        "    def __init__(self, u):\n"
        "        self.url = u or D\n",
    )

    writes = [f for f in facts if isinstance(f, FieldWriteFact) and f.field.endswith("/C#url.")]
    assert [
        (w.from_parameter, w.value.kind if w.value else None, [(g.test, g.holds) for g in w.guards])
        for w in writes
    ] == [(0, None, [("u", True)]), (None, "field", [("u", False)])]


def test_a_return_of_or_is_one_return_per_arm(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "DEFAULT = 'x'\nclass C:\n    def g(self):\n        return self._u or DEFAULT\n",
    )

    returns = [f for f in facts if isinstance(f, MethodReturnFact) and "/C#g(" in f.method]
    assert [
        (r.ordinal, r.value.symbol, [(g.test, g.holds) for g in r.guards]) for r in returns
    ] == [
        (0, "app/m/C#_u.", [("self._u", True)]),
        (1, "app/m#DEFAULT.", [("self._u", False)]),
    ]


def test_a_name_set_in_both_if_arms(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "def f(c):\n    if c:\n        n = 'a'\n    else:\n        n = 'b'\n    setup(n)\n",
    )

    assert _arms(_sites(facts)["setup"].arguments[0]) == [
        ("string", "a", [("c", True)]),
        ("string", "b", [("c", False)]),
    ]


def test_a_merge_with_no_test_has_no_guards(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "def f():\n    try:\n        n = 'a'\n    except Exception:\n        n = 'b'\n    setup(n)\n",
    )

    assert _arms(_sites(facts)["setup"].arguments[0]) == [
        ("string", "a", None),
        ("string", "b", None),
    ]


def test_fact_schema_is_35():
    from sextant.domain.version import FACT_SCHEMA_VERSION

    assert FACT_SCHEMA_VERSION == 35


def test_one_value_under_both_arms_of_one_test_is_one_value(tmp_path: Path):
    """`x if c else x` is `x`, no test chose; `x if c else y if d else x` keeps both `x`."""
    facts = _scan(
        tmp_path,
        "def f(c, d, x, y):\n    use(x if c else x)\n    make(x if c else y if d else x)\n",
    )

    sites = _sites(facts)
    assert sites["use"].arguments[0] == CallArgument(kind="parameter", value=2)
    assert [(kind, value, guards) for kind, value, guards in _arms(sites["make"].arguments[0])] == [
        ("parameter", 2, [("c", True)]),
        ("merge", None, [("c", False)]),
    ]


def test_a_module_name_and_a_class_body_name_are_one_write_per_arm(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "import os\n"
        "URL = os.environ.get('U') or 'https://d.example'\n"
        "class K:\n"
        "    T = os.environ.get('T') or 'x'\n",
    )

    writes = [
        (
            f.field.rsplit("#", 1)[1],
            f.value.kind,
            [(g.test.split("'")[1], g.holds) for g in f.guards],
        )
        for f in facts
        if isinstance(f, FieldWriteFact) and f.field.startswith("app/m")
    ]
    assert writes == [
        ("URL.", "unresolved", [("U", True)]),
        ("URL.", "string", [("U", False)]),
        ("T.", "unresolved", [("T", True)]),
        ("T.", "string", [("T", False)]),
    ]


def test_a_write_inside_an_if_has_its_tests_then_the_arms(tmp_path: Path):
    facts = _scan(
        tmp_path,
        "class C:\n"
        "    def __init__(self, flag, u):\n"
        "        if flag:\n"
        "            self.url = u or 'd'\n",
    )

    writes = [f for f in facts if isinstance(f, FieldWriteFact) and f.field.endswith("/C#url.")]
    assert [[(g.test, g.holds) for g in w.guards] for w in writes] == [
        [("flag", True), ("u", True)],
        [("flag", True), ("u", False)],
    ]


def test_an_f_string_element_is_a_guarded_merge(tmp_path: Path):
    facts = _scan(tmp_path, "def f(o):\n    use(f\"{o or 'a'}/x\")\n")

    sites = [s for s in facts if isinstance(s, CallSiteFact) and s.target.name == "format"]
    assert _arms(sites[0].arguments[0]) == [
        ("parameter", 0, [("o", True)]),
        ("string", "a", [("o", False)]),
    ]


def test_an_isinstance_test_names_its_value_and_its_classes(tmp_path: Path):
    """`classes`, approved by the user 2026-12-26: the role of Java's `instanceof`."""
    facts = _scan(
        tmp_path,
        "class One: ...\n"
        "class Two: ...\n"
        "def f(x, y):\n"
        "    if isinstance(x, One):\n"
        "        a()\n"
        "    if not isinstance(x, (One, Two)):\n"
        "        b()\n"
        "    got = run()\n"
        "    if isinstance(got, One | Two):\n"
        "        return\n"
        "    c()\n"
        "def g(x, y):\n"
        "    if isinstance(x, One) and y:\n"
        "        d()\n"
        "    if isinstance(x, y):\n"
        "        e()\n",
    )

    sites = {f.target.name: f for f in facts if isinstance(f, CallSiteFact)}
    run = sites["run"].result
    read = {
        name: [
            (
                g.value and (g.value.kind, g.value.value, g.value.source),
                g.when,
                g.holds,
                g.classes,
            )
            for g in sites[name].guards or ()
        ]
        for name in "abcde"
    }
    prefix = (read["a"][0][3] or [""])[0].removesuffix("One#")
    one, two = f"{prefix}One#", f"{prefix}Two#"
    assert read == {
        "a": [(("parameter", 0, None), "one_of", True, [one])],
        "b": [(("parameter", 0, None), "not_one_of", True, [one, two])],
        "c": [(("unresolved", None, run), "one_of", False, [one, two])],
        "d": [(None, None, True, None)],
        "e": [(None, None, True, None)],
    }


def test_a_comprehensions_if_guards_what_is_read_past_it(tmp_path: Path):
    """An `if` of a comprehension is the `if` of the loop it is: the tests after it, the
    `for`s after it and the element are read only where it holds; what is before it, and
    what follows the comprehension, is not under it."""
    facts = _scan(
        tmp_path,
        "def f(xs, p, q):\n    [a() for x in xs() if p if b() if q for y in c()]\n    d()\n",
    )

    p, b, q = ("p", True, ["p"]), ("b()", True, ["b"]), ("q", True, ["q"])
    named = [f for f in facts if isinstance(f, CallSiteFact) and f.target.name in "abcd"]
    assert _guards({site.target.name: site for site in named}) == {
        "a": [p, b, q],
        "b": [p],
        "c": [p, b, q],
        "d": None,
    }
