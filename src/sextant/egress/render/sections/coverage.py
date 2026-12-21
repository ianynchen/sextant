"""`## Coverage`: how much of the module the analysis read and understood, and what it left open."""

import json
from collections.abc import Sequence

from sextant.application.ports.detector import ModuleModel
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.document_model import MachineHeading, MachineList, Run, runs_of
from sextant.egress.render.section import CONFIG_LISTING, Built, Document, Section


def build(document: Document) -> Built:
    """The listing is one block, and a verdict on a configuration key lands right after it — the
    whole listing, not a per-row index, since the document prints those rows as one listing
    rather than one block apiece the way `## Open questions` does."""
    coverage, rows = document.report.coverage, document.rows
    items = [
        runs_of(f"Documents analysed: {coverage.get('documents', 0)}"),
        runs_of(f"Partial documents: {coverage.get('partial_documents', 0)}"),
        runs_of(f"Facts loaded: {document.report.facts_loaded}"),
        *_type_header_items(coverage, document.module),
        *_understanding_items(coverage),
        *_config_coverage_items(
            rows["resolved_config"], document.redactor, rows["config_existence"]
        ),
        *_unresolved_derivation_items(rows["endpoints"]),
        # Per-environment peer AUTHORITIES — one substituted address per
        # environment for a resolved outbound row — are the system-scope
        # document's material (M06 stitcher, M07 system scope): this module
        # document names the expression a row carries (`path`/`peer`), never the
        # per-environment values `resolved_peers` joins them against.
        runs_of(
            "Per-environment peer resolution is the system architecture "
            "document's material, not repeated per module here."
        ),
    ]
    return Built(
        (MachineHeading(2, "Coverage"), MachineList(tuple(items))), places=((CONFIG_LISTING, 2),)
    )


def _type_header_items(coverage: dict[str, object], module: ModuleModel) -> list[tuple[Run, ...]]:
    """Spec 2026-10-21 §3e: the dependency types the header read REACHED — the ones this
    module's classes name, plus every supertype the walk discovered from a header it did
    read — split into those whose header was read and those found in no dependency archive,
    and who answered for the dependency set, because the two halves mean different things
    under the two answers. "9 of 89" on the POM's declared set is a dependency set that was
    not the real one; the same figure on the build tool's own answer is the platform
    boundary and nothing else.

    Absent where no header read ran at all (the extractor was handed no dependency
    archives), the same way the understanding items are absent without a call graph: a line
    about zero reached types would read as a failure where nothing was looked for.
    """
    read = int(str(coverage.get("type_headers", 0) or 0))
    unlocated = int(str(coverage.get("type_headers_unlocated", 0) or 0))
    if read + unlocated == 0:
        return []
    # Every value other than `declared` names the build tool that resolved the set
    # (`maven`, `gradle`), and the line names that tool (Android outbound Task 7).
    source = (
        "the build file's declared set — "
        + (module.dependency_source_reason or "the build tool was not asked")
        if module.dependency_source == "declared"
        else f"resolved by {module.dependency_source.capitalize()}"
    )
    return [
        runs_of(
            f"Dependency types the header read reached: {read + unlocated} — header read "
            f"for {read}, found in no dependency archive {unlocated} (dependencies: {source})."
        )
    ]


def _understanding_items(coverage: dict[str, object]) -> list[tuple[Run, ...]]:
    """FR-17 clause 3 (F8 §9.5, W38): how much of the call graph was UNDERSTOOD, beside how
    many files were opened.

    **`reach` leads and `resolution` follows, because the second alone misleads.**
    `resolution` says whether dispatch settled a call, and it reads 100% `resolved` on two
    of the four measured corpora — naming the target a compiler wrote is easy, and reading
    its BODY is the work. A reader shown only that would take a blind analysis for a
    complete one, which is the corpus blindness this line exists to instrument.

    Absent where there is no call graph at all, rather than printed as `0 of 0`: a module
    with no edges has nothing to be understood, and a percentage of nothing reads as a
    failure (NFR-7's "looked and found nothing" is for things that were looked FOR).
    """
    reach = coverage.get("reach")
    if not isinstance(reach, dict) or not reach:
        return []
    read = int(reach.get("body_read", 0))
    total = read + int(reach.get("boundary", 0))
    if total == 0:
        return []
    items = [
        runs_of(
            f"Calls whose callee body this workspace read: {read} of {total} "
            f"({round(100 * read / total)}%). The rest end at a boundary — a library, the "
            "platform, a sibling module — which is what was measured, not what exists."
        )
    ]
    for key, unit, lead in (
        ("resolution", "call edges", "Dispatch"),
        ("method_resolution", "methods", "Method lookup"),
    ):
        distribution = coverage.get(key)
        if isinstance(distribution, dict) and distribution:
            counted = ", ".join(f"{name} {count}" for name, count in sorted(distribution.items()))
            items.append(runs_of(f"{lead}, by outcome ({unit}): {counted}."))
    return items


def _config_coverage_items(
    resolved_config: Sequence[dict[str, object]],
    redactor: Redactor,
    config_existence: Sequence[dict[str, object]] = (),
) -> list[tuple[Run, ...]]:
    """Coverage's own view of pass 2 (2F design §2): which profiles resolved,
    and which declared keys did not — named with their reason and
    environment, never just counted, so a reader can act on the same row
    `resolved_config` itself carries (spec §5). An empty answer is stated,
    never a section that silently has nothing to say (NFR-7). Items, not
    lines: the bullet's own leading `- ` is `MachineList`'s job now."""
    environments = list(dict.fromkeys(str(row["environment"]) for row in resolved_config))
    if environments:
        rendered = ", ".join(f"`{e}`" for e in environments)
        items = [runs_of(f"Environments resolved: {rendered}.")]
    else:
        items = [runs_of("Environments resolved: none.")]
    # A value with a part not read, and a key written only under a test the analysis does
    # not decide (ruled 2026-11-27): named, as an unresolved key is.
    for row in resolved_config:
        if row.get("value") is not None and row.get("unresolved_reason") is not None:
            items.append(
                runs_of(
                    f"Configuration key partial: {row['key']} — "
                    f"{row['unresolved_reason']}: "
                    f"{redactor.redact_text(str(row['unresolved_detail']))} "
                    f"(in {row['environment']})."
                )
            )
    tests: dict[tuple[str, str], dict[int, list[str]]] = {}
    for entry in config_existence:
        test = json.loads(str(entry["expression"]))
        said = f"`{test['test']}`" if test["holds"] else f"not `{test['test']}`"
        tests.setdefault((str(entry["environment"]), str(entry["key"])), {}).setdefault(
            int(str(entry["route"])), []
        ).append(redactor.redact_text(said))
    for (environment, key), routes in tests.items():
        when = " or ".join(" and ".join(said) for said in routes.values())
        items.append(
            runs_of(
                f"Configuration key set only under a test: {key} — when {when}, "
                f"not evaluated (in {environment})."
            )
        )
    unresolved = [row for row in resolved_config if row.get("value") is None]
    if not unresolved:
        items.append(runs_of("Configuration keys unresolved: none."))
        return items
    for row in unresolved:
        items.append(
            runs_of(
                f"Configuration key unresolved: {row['key']} — "
                f"{row['unresolved_reason']}: {redactor.redact_text(str(row['unresolved_detail']))} "
                f"(in {row['environment']})."
            )
        )
    return items


def _unresolved_derivation_items(endpoints: Sequence[dict[str, object]]) -> list[tuple[Run, ...]]:
    """Every endpoint row a catalog derived but could not address (`path`
    NULL, `resolution: unresolved`) — named by the catalog that derived it
    and the site it read, since neither is visible from the wire-identity
    tables below. Covers every `config_join` row this way (I-1, Task 7
    review): a missing binding key derives with `handler` set (the bean
    method exists) and no key to name, since the key was never declared in
    any file and so carries no `resolved_config` row of its own; a composed
    `pipeA|pipeB` selection names no single bean at all, and the composed
    expression itself is not a column any row carries — there is no
    engine-to-report channel, so it renders as what it is, not what it said.
    The same filter also catches an unresolved row from any OTHER engine
    (a computed base address, Task 8 D-4): the row carries no marker naming
    its deriving STYLE, only its catalog, so this is deliberately a superset
    rather than a filter this data cannot make honestly — and the lead-in
    line below says so on the page itself, not only in this docstring."""
    rows = [e for e in endpoints if e.get("path") is None and e.get("resolution") == "unresolved"]
    items = [
        runs_of(
            "Unresolved endpoint derivations — across every engine, whatever "
            "their evidence, not configuration alone:"
        )
    ]
    if not rows:
        items.append(runs_of("None."))
        return items
    for row in rows:
        catalog_id = row.get("catalog_id")
        catalog = "unresolved" if catalog_id is None else str(catalog_id)
        handler = row.get("handler")
        caller = row.get("caller")
        if handler is not None:
            site = f"handler `{bare_descriptor(str(handler))}`"
        elif caller is not None:
            site = f"caller `{bare_descriptor(str(caller))}`"
        else:
            site = "a composed selection expression"
        items.append(runs_of(f"Unresolved endpoint derivation: `{catalog}` — {site}."))
    return items


SECTION = Section(
    "coverage", reads=("config_existence", "endpoints", "resolved_config"), build=build
)
