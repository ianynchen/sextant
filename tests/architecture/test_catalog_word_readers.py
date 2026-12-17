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
