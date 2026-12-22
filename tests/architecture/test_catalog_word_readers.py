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
    "sextant.application.resolve.engines.scheduled_call.words",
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


# A name that two styles spell: each style's own module reads and checks it in that style's
# form, and a catalog has one style, so each catalog still has one reader of the word.
SAME_NAME_OTHER_STYLE: dict[str, set[str]] = {
    # The verbs a route reads where it reads none: `combinator`'s rule table, `config_join`'s index.
    "all_methods": {
        "sextant.application.resolve.engines.combinator.words",
        "sextant.application.resolve.engines.config_join.words",
    },
    # The calls that pass a class dispatch by: a `fluent` root's handler class names a method by
    # its name alone (Python has no overloads), a `supertype_dispatch` catalog with parameters.
    "bypassed_by": {
        "sextant.application.resolve.engines.fluent.words",
        "sextant.application.resolve.engines.supertype_dispatch.words",
    },
    # The class dispatch table itself, in the same two forms as `bypassed_by`.
    "dispatch": {
        "sextant.application.resolve.engines.fluent.words",
        "sextant.application.resolve.engines.supertype_dispatch.words",
    },
    # The kind of a schedule by what made it: a `scheduled_chain`'s by the type of the chain,
    # a `scheduled_call`'s by the class constructed (design 2026-12-21 §6 D9).
    "kinds": {
        "sextant.application.resolve.engines.scheduled_call.words",
        "sextant.application.resolve.engines.scheduled_chain.words",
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
    # The class whose subclasses the dispatch reads: below a `fluent` chain's handler (read by
    # the shared chain owner), or the whole `supertype_dispatch` catalog's.
    "supertype": {
        "sextant.application.resolve.engines.supertype_dispatch.words",
        "sextant.application.resolve.shapes.chain_entries",
    },
}


def _word_reads(source: str) -> set[str]:
    """The words `source` reads from the catalog dictionary: `m["k"]`, `m.get("k")`, `"k" in m`,
    where `m` is the attribute `matches`, a name that ends in `matches`, or a name set to
    `<x>.matches`; and `k` is a text, a name set to a text, or a loop name over texts."""
    nodes = list(ast.walk(ast.parse(source)))
    aliases: set[str] = set()
    texts: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [target.id for target in targets if isinstance(target, ast.Name)]
            if isinstance(node.value, ast.Attribute) and node.value.attr == "matches":
                aliases.update(names)
            elif isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                for name in names:
                    texts.setdefault(name, set()).add(node.value.value)
        elif (
            isinstance(node, ast.For | ast.comprehension)
            and isinstance(node.target, ast.Name)
            and isinstance(node.iter, ast.Tuple | ast.List | ast.Set)
            and all(
                isinstance(each, ast.Constant) and isinstance(each.value, str)
                for each in node.iter.elts
            )
        ):
            texts.setdefault(node.target.id, set()).update(
                each.value  # type: ignore[attr-defined]
                for each in node.iter.elts
            )

    def is_matches(node: ast.expr) -> bool:
        if isinstance(node, ast.Name):
            return node.id.endswith("matches") or node.id in aliases
        return isinstance(node, ast.Attribute) and node.attr == "matches"

    def keys(node: ast.expr) -> set[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        return texts.get(node.id, set()) if isinstance(node, ast.Name) else set()

    words: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Subscript) and is_matches(node.value):
            words |= keys(node.slice)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and is_matches(node.func.value)
            and node.args
        ):
            words |= keys(node.args[0])
        elif (
            isinstance(node, ast.Compare)
            and isinstance(node.ops[0], ast.In | ast.NotIn)
            and is_matches(node.comparators[0])
        ):
            words |= keys(node.left)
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
    assert _word_reads("def f(c):\n    m = c.matches\n    return m.get('a')\n") == {"a"}
    assert _word_reads("K = 'b'\ndef f(c):\n    return c.matches[K]\n") == {"b"}
    assert _word_reads("def f(c):\n    return [w in c.matches for w in ('c', 'd')]\n") == {
        "c",
        "d",
    }
    assert _word_reads("def f(own_matches):\n    return own_matches['e']\n") == {"e"}
