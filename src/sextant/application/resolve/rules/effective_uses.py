"""Composes the annotation uses a catalog matched."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.rules.effective_annotations import (
    TypeHierarchy,
    composed_mapping_rows,
    folded_rows,
    inherited_rows_over,
    type_hierarchy,
)
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.domain.symbols import bare_descriptor

# The `mapping.annotations` entry key naming the container annotation whose
# `value` array holds uses of that annotation (`OI-36`). Read in Python only —
# the folded uses reach the query as ordinary synthetic annotation rows, so
# there is no container in the SQL at all.
#
# Usually javac's, and not necessarily: CP-17 rows 2a/2b, 3a/3b and 6a/6b
# measured `@PulsarListeners`, an author-written container for an annotation
# that is NOT `@Repeatable`, whose post-processor registers the union of the
# direct use and every member. The class file is the same shape either way, so
# this reads them the same way and asks whose it is nowhere.
CONTAINER = "container"


def synthetic_annotations(
    workspace: Workspace,
    catalog: Catalog,
    mapping_fqns: set[str],
    prefix_fqns: list[str] | None,
    type_annotation_fqns: list[str] | None,
) -> list[dict[str, Any]]:
    """The bound-parameter form `derive_endpoints.sql`'s `annotations_effective`
    CTE expects (D02 §2, §3): every row `folded_rows`, `composed_mapping_rows`
    and, where `run_inheritance`, `inherited_rows` derive, `args` re-serialized
    to JSON text — DuckDB's `STRUCT(... VARCHAR)` binding shape carries a
    string, not a nested JSON value, the same way every other JSON-typed bound
    parameter in this engine already does.

    **The FOLDING pass runs first, and everything downstream reads its output**
    (`OI-36`). A repeated annotation reaches the class file as its container and
    not as N annotations (JLS 9.7.5), so unfolding is not a widening of what the
    catalog matches — it is reading the shape javac actually wrote. Running it
    ahead of the other two is what lets a folded use compose and inherit exactly
    as a written one does, and it is why there is no container in the SQL at
    all: by the time the query runs, a folded use IS an ordinary annotation row.

    It is NOT restricted to method targets, and that is the framework's answer
    rather than a widening: the two listener annotations CP-16 measured are
    `@Target`-legal on a TYPE as well (rows 2a/2e), so a class carrying two
    class-level listeners folds identically and the prefix join composes both.
    `derive_endpoints.handler-is-a-method` is still what stops a type-level use
    minting a row of its own.

    Task 7's inheritance walk runs over the COMPOSED universe (real rows
    plus Task 6's own synthetic ones), not just the real `annotations`
    table — the fixture's composed-and-inherited case
    (`OrdersApi#composed`'s `@ApiGet`) only has anything to inherit once §2
    has already turned it into a real `@RequestMapping` on the interface
    method.

    `run_inheritance` is `True` exactly when the catalog declares its own
    `type_annotation` (Task 7 review, Critical finding C1). Spec §3's own
    scope is the handler-side OpenAPI-generator pattern — mappings on an
    interface, `@RestController` on the class that implements it — and
    every gated HTTP catalog matches that shape. A GATELESS catalog
    (Retrofit, `spring-http-interface`, `spring-jms`, `spring-kafka`,
    `spring-sqs`) has no such implementer role at all: the annotated
    interface method IS the client call or the listener identity `mappings`
    already joins on directly, so synthesizing a row onto some OTHER class
    that merely happens to implement that interface mints a caller/handler
    for a type nobody declared as a client — a Retrofit interface is itself
    the client, not a contract some unrelated implementer fulfills.
    *This paragraph also said "and a messaging listener annotation is never
    interface-inherited by its own framework either", and CP-16 row 4e
    FALSIFIES that: spring-rabbit 3.1.4 searches
    `MergedAnnotations.from(element, SearchStrategy.TYPE_HIERARCHY)`, with the
    strategy arriving as a constant the probe could read. The claim is deleted
    rather than corrected in place, because the gate does not rest on it — the
    reason above stands on its own — and because a rationale that has quietly
    become false is worse than none (§9). What the falsification costs is
    `OI-37`, which stays open: the OTHER two searches carry no strategy
    constant and are unmeasured, and the rule needs a second answer nobody has
    measured (whether the ancestor's own declaration still derives, and which
    symbol handles it), so a walk here would be deriving on half a measured
    rule.* Left ungated, one declared route produced three rows
    (the real interface row plus a synthesized row per implementer in the
    hierarchy) in the reviewer's own repro; `test_a_gateless_catalog_never_
    synthesizes_onto_an_implementing_class` (`test_endpoints.py`) pins the
    fix. `composed_mapping_rows` carries no such scope limit — meta-annotation
    composition is a same-target rewrite, never a cross-type join, so it
    still runs for every catalog regardless of `run_inheritance`."""
    # Decoded once per load and shared (`Workspace.once`): every row below is
    # read from the shared list, and the lists built from it are new lists.
    annotation_rows = workspace.once(_annotation_rows)
    folded = folded_rows(annotation_rows, _containers(catalog))
    annotation_rows = [*annotation_rows, *folded]
    scanned_targets = {str(row["symbol"]) for row in workspace.query("interface_symbols")}
    # The type-level GATE composes exactly as a method-level mapping does
    # (`A-C7`), so it seeds the same closure rather than a second one. Spring's
    # own handler test is `AnnotatedElementUtils.hasAnnotation(beanType,
    # Controller.class)` — measured identical across four Spring minors, CP-11
    # Q2 — and that predicate is meta-annotation aware, so a controller wearing
    # a module-local `@MyApi` composed from `@RestController` IS a handler. The
    # catalogs encoded string equality against one FQN, which matched it not at
    # all and deleted the controller's whole surface.
    #
    # The synthesized row targets the CLASS and carries the gate's own fqn, so
    # `derive_endpoints.sql`'s `controllers` CTE finds it with no second code
    # path — the same trick the mapping half already uses. It cannot leak into
    # `mappings`, which joins `construct_kind IN ('method', 'function')`.
    composed = composed_mapping_rows(
        annotation_rows,
        scanned_targets,
        mapping_fqns | (set(type_annotation_fqns) if type_annotation_fqns is not None else set()),
    )
    run_inheritance = type_annotation_fqns is not None
    inherited = (
        inherited_rows_over(
            workspace.once(_type_hierarchy),
            [*annotation_rows, *composed],
            mapping_fqns,
            prefix_fqns,
            sibling_fqns=_inherited_sibling_fqns(catalog),
            inherit_unoverridden=catalog.matches["mapping"].get("inherit_unoverridden") is True,
        )
        if run_inheritance
        else []
    )
    # `inherited` says WHICH pass wrote a row, and it is carried because one
    # rule has to tell them apart (spec 2026-09-22 §2c): a gate carried across
    # a type boundary by the INHERITANCE walk is a gate the type does not
    # declare, while a folded or composed row is the very annotation the author
    # wrote on that type, read out of the shape javac stored it in (`OI-36`) or
    # through the stereotype it was composed into (`A-C7`). `catalog_id` cannot
    # answer this: all three passes write it. Every consumer but the one that
    # asks reads this column not at all, so the other rules are unchanged.
    #
    # `gate_type` is the class an inherited, non-overridden mapping is served
    # under (ruling 8): the row's target stays the declaring method, which is
    # what runs, and the SQL takes the prefix and the gate from this class
    # instead of from the method's enclosing one. NULL on every other row, so
    # the SQL's `coalesce(gate_type, enclosing)` reads them as it always did.
    # Every row carries every key, or the struct stops binding as one value.
    return [
        {
            "target": row["target"],
            "annotation": row["annotation"],
            "args": json.dumps(row["args"]),
            "inherited": inherited_pass,
            "gate_type": row.get("gate_type"),
        }
        for rows, inherited_pass in ((folded, False), (composed, False), (inherited, True))
        for row in rows
    ]


def _inherited_sibling_fqns(catalog: Catalog) -> frozenset[str]:
    """The catalog's declared SIBLINGS — every annotation its sibling lists and
    its `protocol_hint.hint_annotations` name — for the walk to carry with an
    inherited mapping, all or nothing (spec 2026-09-18 §3b word 3); and EMPTY
    unless the catalog opts in with `mapping.inherit_siblings: all_or_nothing`
    (`_INHERIT_SIBLINGS`), which leaves the walk mapping-only for every other
    catalog — a sibling list alone says where a name lives, not how the
    framework inherits. `hint_annotations` counts as a sibling here because
    §3.6's own-check is "any JAX-RS annotation", and `quarkus-rest.yml` writes
    the key; the hint pass itself reads raw facts only (`OI-92`)."""
    mapping = catalog.matches["mapping"]
    if mapping.get("inherit_siblings") is None:
        return frozenset()
    return frozenset(
        catalog_symbol(str(source["annotation"]))
        for key in ("path_from_siblings", "produces_from_siblings", "consumes_from_siblings")
        for source in (mapping.get(key) or [])
    ) | frozenset(
        catalog_symbol(name) for name in (catalog.protocol_hint.get("hint_annotations") or [])
    )


def _containers(catalog: Catalog) -> dict[str, str]:
    """Container fqn -> the member fqn it folds, for every `mapping.annotations`
    entry that declares one (`OI-36`).

    Empty for every catalog that declares none, which is every catalog written
    before the word — and `folded_rows` then reads no annotation row at all, so
    the pass costs nothing where nothing asked for it. Both sides are converted
    to the `annotations` view's own symbol form here, once, so nothing
    downstream compares a catalog spelling against a fact spelling.
    """
    return {
        catalog_symbol(entry[CONTAINER]): catalog_symbol(entry["fqn"])
        for entry in catalog.matches["mapping"]["annotations"]
        if entry.get(CONTAINER) is not None
    }


def _annotation_rows(workspace: Workspace) -> list[dict[str, Any]]:
    """`annotations`'s rows with `args` decoded — the form `folded_rows`,
    `composed_mapping_rows` and `inherited_rows` read. Built once per load
    (`Workspace.once`): the decode ran once per catalog, thirty times over the same
    text on `mall-admin`. Shared, so read and never written into."""
    return [
        {
            "target": row["target"],
            "annotation": row["annotation"],
            "args": json.loads(str(row["args"])) if row["args"] is not None else {},
        }
        for row in workspace.query("annotations")
    ]


def _type_hierarchy(workspace: Workspace) -> TypeHierarchy:
    """The inheritance walk's `TypeHierarchy`, from the three reads below — built
    once per load (`Workspace.once`) and read by every catalog's walk."""
    return type_hierarchy(
        _implementation_rows(workspace),
        _superclass_rows(workspace),
        _method_declaration_rows(workspace),
        (str(row["symbol"]) for row in workspace.query("abstract_types")),
    )


def _implementation_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`implementations`'s rows, `interfaces` decoded — Task 7's own read of
    D00 §5a's `implemented_interfaces` capability (`resolve/rules/effective_annotations.py`)."""
    return [
        {"symbol": row["symbol"], "interfaces": json.loads(str(row["interfaces"]))}
        for row in workspace.query("implementations")
    ]


def _superclass_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`superclasses`'s rows — capability 9.13's erased `superclass` field,
    two plain string columns, module-prefixed on both sides.

    This replaced a read of `supertypes` (`A-C4`). That query carries D00
    §5a's parameterized-type reference, which the extractor emits only where
    the superclass declares type ARGUMENTS, so an ordinary `class Child
    extends Base` produced no inheritance edge at all and the child published
    its methods without the base's prefix. `supertypes` is still the right
    read for what it IS — `shapes/call_facts.py`'s `supertype_reference_by_type` keeps it —
    just never for "does this class have a superclass".
    """
    return [
        {"symbol": row["symbol"], "superclass": row["superclass"]}
        for row in workspace.query("superclasses")
    ]


def _method_declaration_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`method_declarations`'s rows, `signature` and `modifiers` decoded — the
    one named query 2E-prep's `method_symbols` cannot serve, since the
    inheritance walk needs `enclosing` to place a method within its declaring
    type at all, and needs a candidate's own parameter/return types.

    `modifiers` carries D00 §5a's `synthetic`, which is how the walk tells a
    method a human wrote from the bridge javac generates beside it (OI-47).
    This function used to rebuild each row column by column, and a column added
    to the query and not rebuilt here reached nothing: the walk fell back to
    inferring a bridge from its shape, silently, and every assertion about the
    fixed behaviour still passed because they hand-build their own rows. That is
    exactly what happened, and passing the rows through is what closes it.

    Both columns arrive decoded from the workspace (`_DECODED_COLUMNS`), which is
    what lets `"synthetic" in modifiers` mean membership rather than substring
    search over JSON text. They arrived as text and were decoded HERE, once per
    catalog, until P-1b measured that as 2.6 million `json.loads` calls on
    `mall-admin`; the rows are now shared across every catalog and read only."""
    return workspace.query("method_declarations")


def effective_annotation_uses(
    workspace: Workspace, catalog: Catalog
) -> dict[str, list[dict[str, Any]]]:
    """Every annotation use one catalog's endpoint derivation actually MATCHED
    ON, keyed by bare target — the `annotations` view widened by exactly the
    pre-pass `derive_endpoints.sql`'s `annotations_effective` CTE reads.

    A pass that asks a question ABOUT a derived endpoint row must read the same
    annotation set the row was derived from, and W28 shipped reading the raw
    view instead. The two differ in three ways that all point the same
    direction — a module-local composed annotation (`@ApiGet` meta-annotated
    `@GetMapping(params = "v=1")`), a repeatable container javac folded, and a
    mapping declared on an interface method the class does not repeat — and in
    each the endpoint row derives while its attributes read as absent. For a
    conflict detector that is a finding named against code the framework starts
    happily, which NFR-2 rates the worst outcome available.

    Recomputed per catalog rather than cached, because the closure is seeded by
    THIS catalog's own mapping fqns and there is no set that serves two: the
    same walk `synthetic_annotations` performs, over the same rows, through the
    same functions.
    """
    real = [
        {
            "target": bare_descriptor(str(row["target"])),
            "annotation": bare_descriptor(str(row["annotation"])),
            "args": {} if row["args"] is None else json.loads(str(row["args"])),
        }
        for row in workspace.query("annotations")
    ]
    mapping = catalog.matches.get("mapping")
    synthetic: list[dict[str, Any]] = []
    if mapping is not None:
        type_annotation = catalog.matches.get("type_annotation")
        synthetic = synthetic_annotations(
            workspace,
            catalog,
            {catalog_symbol(m["fqn"]) for m in mapping["annotations"]},
            None
            if mapping["prefix_annotation"] is None
            else list(
                catalog_symbols(
                    mapping["prefix_annotation"], f"{catalog.source}: mapping.prefix_annotation"
                )
            ),
            None
            if type_annotation is None
            else list(catalog_symbols(type_annotation, f"{catalog.source}: type_annotation")),
        )
    uses: dict[str, list[dict[str, Any]]] = {}
    for row in (
        *real,
        *(
            {
                "target": bare_descriptor(str(row["target"])),
                "annotation": bare_descriptor(str(row["annotation"])),
                "args": json.loads(str(row["args"])),
            }
            for row in synthetic
            # A ruling-8 row repeats, for another class, an annotation its
            # target already carries — written there or synthesized there — so
            # it adds no use of its own, and a second copy is a second use.
            if row["gate_type"] is None
        ),
    ):
        uses.setdefault(str(row["target"]), []).append(row)
    return uses
