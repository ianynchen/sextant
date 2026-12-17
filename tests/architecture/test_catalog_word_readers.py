"""`Catalog.matches` is a dictionary with no type, so a word read in two modules is checked in
one, or in none, and a change of it is a search through the code (SEXTANT-603).

A ratchet: the modules of `application` and `api` that read it today are in `READERS`. A new
one fails, and one that stops must leave the list. Part 3 of
docs/superpowers/specs/2026-12-16-coupling-design.md gives each word one owner, which reads it
into a typed record; then the list holds the owners, and `shadow`, which walks every word of
every style on purpose.
"""

import ast

from ratchet import REPO

READERS: set[str] = {
    "sextant.application.resolve.passes.dispatch_hops",
    "sextant.application.resolve.passes.dispatch_registrations",
    "sextant.application.resolve.engines.annotation_driven.catalog_words",
    "sextant.application.resolve.engines.annotation_driven.corroboration",
    "sextant.application.resolve.engines.annotation_driven.engine",
    "sextant.application.resolve.engines.annotation_driven.registrations",
    "sextant.application.resolve.engines.combinator.catalog_words",
    "sextant.application.resolve.engines.combinator.context",
    "sextant.application.resolve.engines.config_join.bindings",
    "sextant.application.resolve.engines.config_join.catalog_words",
    "sextant.application.resolve.engines.config_join.channels",
    "sextant.application.resolve.engines.config_join.engine",
    "sextant.application.resolve.engines.config_join.indexed",
    "sextant.application.resolve.engines.config_join.wiring",
    "sextant.application.resolve.engines.derived_resource.catalog_words",
    "sextant.application.resolve.engines.derived_resource.engine",
    "sextant.application.resolve.engines.derived_resource.repositories",
    "sextant.application.resolve.engines.error_advice",
    "sextant.application.resolve.engines.fluent.class_views",
    "sextant.application.resolve.engines.fluent.engine",
    "sextant.application.resolve.engines.fluent.parameters",
    "sextant.application.resolve.engines.fluent.served_paths",
    "sextant.application.resolve.engines.fluent.urls",
    "sextant.application.resolve.engines.injected_client",
    "sextant.application.resolve.engines.interface_implementation",
    "sextant.application.resolve.engines.scheduled_chain.catalog_words",
    "sextant.application.resolve.engines.scheduled_work",
    "sextant.application.resolve.engines.schema_operations",
    "sextant.application.resolve.engines.single_call.tables",
    "sextant.application.resolve.engines.supertype_derived.catalog_words",
    "sextant.application.resolve.engines.supertype_derived.matching",
    "sextant.application.resolve.engines.supertype_dispatch",
    "sextant.application.resolve.passes.format",
    "sextant.application.resolve.rules.client_keys",
    "sextant.application.resolve.rules.effective_uses",
    "sextant.application.resolve.rules.parameter_annotations",
    "sextant.application.resolve.rules.parameter_rules",
    "sextant.application.resolve.passes.protocol_hint",
    "sextant.application.resolve.rules.request_param_calls",
    "sextant.application.resolve.rules.request_reads",
    "sextant.application.resolve.passes.request_requirements",
    "sextant.application.resolve.passes.routing_conflicts",
    "sextant.application.resolve.passes.rpc_hops",
    "sextant.application.resolve.passes.settings_modules",
    "sextant.application.resolve.passes.shadow",
    "sextant.application.resolve.shapes.call_facts",
    "sextant.application.resolve.shapes.chain_capture_rules",
    "sextant.application.resolve.shapes.chain_entries",
    "sextant.application.resolve.shapes.chains",
    "sextant.application.resolve.shapes.request_body",
    "sextant.application.resolve.shapes.made_by",
    "sextant.api.system",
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


def test_no_new_module_reads_the_catalog_dictionary():
    src = REPO / "src"
    found = {
        ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__")
        for group in ("application", "api")
        for path in (src / "sextant" / group).rglob("*.py")
        if _reads_matches(path.read_text(encoding="utf-8"))
    }

    assert found == READERS


def test_a_read_is_found_wherever_it_is_written():
    assert _reads_matches("def f(catalog):\n    return catalog.matches['url']\n")
    assert not _reads_matches("def f(found):\n    return found.match, matches\n")
    assert not _reads_matches("def f(rule, site):\n    return rule.matches(site)\n")
    assert _reads_matches("def f(catalog):\n    return catalog.matches.get('url')\n")
