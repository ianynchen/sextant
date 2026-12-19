"""`Catalog.matches` is a dictionary with no type, so a word read in two modules is checked in
one, or in none, and a change of it is a search through the code (SEXTANT-603).

`OWNERS` are the modules of `application` and `api` that read it: each reads its words, refuses
a broken one, and gives a typed record or a typed value, which every other module takes
(`test_words_have_types.py`). The `words.py` of an engine owns the words of its style. The other
owners hold what more than one style writes, or what a pass asks of any catalog. A module that
needs a word takes it from its owner; a new entry here is a new owner of words nobody has.

`shadow` owns none: it lists each argument position a catalog asks about, so it walks every word
of every style on purpose.
"""

import ast

from ratchet import REPO

OWNERS: set[str] = {
    "sextant.application.resolve.engines.annotation_driven.words",
    "sextant.application.resolve.engines.combinator.words",
    "sextant.application.resolve.engines.config_join.words",
    "sextant.application.resolve.engines.derived_resource.words",
    "sextant.application.resolve.engines.error_advice.words",
    "sextant.application.resolve.engines.fluent.words",
    "sextant.application.resolve.engines.injected_client.words",
    "sextant.application.resolve.engines.interface_implementation.words",
    "sextant.application.resolve.engines.scheduled_chain.words",
    "sextant.application.resolve.engines.scheduled_work.words",
    "sextant.application.resolve.engines.schema_operations.words",
    "sextant.application.resolve.engines.single_call.words",
    "sextant.application.resolve.engines.supertype_derived.words",
    "sextant.application.resolve.engines.supertype_dispatch.words",
    "sextant.application.resolve.rules.client_keys",
    "sextant.application.resolve.rules.config",
    "sextant.application.resolve.rules.mapping_words",
    "sextant.application.resolve.rules.request_params",
    "sextant.application.resolve.rules.request_reads",
    "sextant.application.resolve.passes.shadow",
    "sextant.application.resolve.shapes.call_words",
    "sextant.application.resolve.shapes.chain_capture_rules",
    "sextant.application.resolve.shapes.chain_entries",
    "sextant.application.resolve.shapes.client_base_key",
    "sextant.application.resolve.shapes.inbound_routes",
    "sextant.application.resolve.shapes.pass_through",
    "sextant.application.resolve.shapes.request_body",
    "sextant.application.resolve.shapes.made_by",
    "sextant.application.resolve.shapes.mount_rules",
    "sextant.application.stitch.gateway",
}


def _reads_matches(source: str) -> bool:
    """Whether `source` reads an attribute `matches`. A call `x.matches(...)` is a method of
    another object, because the dictionary is not called."""
    nodes = list(ast.walk(ast.parse(source)))
    called = {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    return any(
        isinstance(node, ast.Attribute) and node.attr == "matches" and id(node) not in called
        for node in nodes
    )


def test_only_the_owner_of_a_word_reads_the_catalog_dictionary():
    src = REPO / "src"
    found = {
        ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__")
        for group in ("application", "api")
        for path in (src / "sextant" / group).rglob("*.py")
        if _reads_matches(path.read_text(encoding="utf-8"))
    }

    assert found == OWNERS


def test_a_read_is_found_wherever_it_is_written():
    assert _reads_matches("def f(catalog):\n    return catalog.matches['url']\n")
    assert not _reads_matches("def f(found):\n    return found.match, matches\n")
    assert not _reads_matches("def f(rule, site):\n    return rule.matches(site)\n")
    assert _reads_matches("def f(catalog):\n    return catalog.matches.get('url')\n")


# One name that two styles spell with two meanings: a catalog has one style, so each catalog
# still has one reader of the word.
SAME_NAME_OTHER_STYLE: dict[str, set[str]] = {
    # The verbs a route reads where it reads none: `combinator`'s rule table, `config_join`'s index.
    "all_methods": {
        "sextant.application.resolve.engines.combinator.words",
        "sextant.application.resolve.engines.config_join.words",
    },
    # The class dispatch of a `fluent` root's handler (no overloads) and of a `supertype_dispatch`
    # catalog (with parameters).
    "bypassed_by": {
        "sextant.application.resolve.engines.fluent.words",
        "sextant.application.resolve.engines.supertype_dispatch.words",
    },
    "dispatch": {
        "sextant.application.resolve.engines.fluent.words",
        "sextant.application.resolve.engines.supertype_dispatch.words",
    },
    # The path of one item: a `fluent` class dispatch's, a `derived_resource` repository's.
    "item_segment": {
        "sextant.application.resolve.engines.derived_resource.words",
        "sextant.application.resolve.engines.fluent.words",
    },
    # The fixed member list each of the two supertype styles requires.
    "members": {
        "sextant.application.resolve.engines.supertype_derived.words",
        "sextant.application.resolve.engines.supertype_dispatch.words",
    },
    # The class a chain's handler is below (`fluent` chains) and the dispatching supertype of a
    # `supertype_dispatch` catalog.
    "supertype": {
        "sextant.application.resolve.engines.supertype_dispatch.words",
        "sextant.application.resolve.shapes.chain_entries",
    },
}


def _word_reads(source: str) -> set[str]:
    """The words `source` reads by a literal key from a name or an attribute called `matches`:
    `m["k"]`, `m.get("k")`, `"k" in m`. A parameter called `matches` counts too."""

    def is_matches(node: ast.expr) -> bool:
        return (isinstance(node, ast.Name) and node.id == "matches") or (
            isinstance(node, ast.Attribute) and node.attr == "matches"
        )

    words = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Subscript) and is_matches(node.value):
            key = node.slice
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and is_matches(node.func.value)
            and node.args
        ):
            key = node.args[0]
        elif (
            isinstance(node, ast.Compare)
            and isinstance(node.ops[0], ast.In | ast.NotIn)
            and is_matches(node.comparators[0])
        ):
            key = node.left
        else:
            continue
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            words.add(key.value)
    return words


def test_each_word_has_one_reader():
    src = REPO / "src"
    readers: dict[str, set[str]] = {}
    for group in ("application", "api"):
        for path in (src / "sextant" / group).rglob("*.py"):
            module = ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__")
            for word in _word_reads(path.read_text(encoding="utf-8")):
                readers.setdefault(word, set()).add(module)

    shared = {word: modules for word, modules in readers.items() if len(modules) > 1}

    assert shared == SAME_NAME_OTHER_STYLE


def test_a_word_read_is_found_through_a_parameter():
    assert _word_reads("def f(matches):\n    return matches.get('x')\n") == {"x"}
    assert _word_reads("def f(catalog):\n    return catalog.matches['y']\n") == {"y"}
    assert _word_reads("def f(catalog):\n    return 'z' in catalog.matches\n") == {"z"}
    assert _word_reads("def f(rule):\n    return rule.get('w')\n") == set()
