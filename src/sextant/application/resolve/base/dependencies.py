"""The dependency gate (D02 §1's `detect.coordinates`, 2O design §2a, ruling
R9) — split out from `endpoints` for the reason `capabilities` is: it is a
gate, not a derivation, and both gates answer before any engine runs.

**Why a gate at all, stated precisely, because the framing was challenged and
the challenge was right.** This is NOT a deployment check. Sextant never
observes a deployment — an `@GetMapping` row does not prove the controller was
scanned, the profile active or the application running — and every row it emits
is a claim about DECLARED CODE. The distinction that survives is whether the
module's own artifacts GROUND the claim. A framework rule of the form *if this
library is present, these routes exist* is CONDITIONAL, and deriving the
consequent without the antecedent applies a rule whose PRECONDITION is unmet.
DR-6 makes the precondition part of the rule. A dependency declared in a build
file is intention at exactly the tier an annotation is — just in a different
file, which this analysis already parses.

**Why only some styles.** Most catalogs derive from evidence that NAMES the
framework: an annotation only that framework defines, a call to a type only it
ships. There the dependency is implied by the match itself, and gating on the
coordinate as well would only ever subtract rows the evidence already earned.
A style like `derived_resource` is the opposite case — its evidence (an
interface extending a generic repository contract) mentions no HTTP anywhere,
so the framework's presence is the only thing that turns it into an API.

**Why "unanswerable" degrades visibly rather than either way.** The dependency
set's reach depends on WHO answered for it, and the module fact says who
(`dependency_source`, spec 2026-10-21 §3c). Where the build tool did — Gradle's
resolved compile classpath, or the file Maven's own `dependency:build-classpath`
wrote — the set is the real one, transitives included, and a framework absent
from it is absent: the skip says so plainly. Where this analysis read the build
file itself (Maven's labelled fallback: `mvn` not on `PATH`, nothing built, or
Maven refusing offline without `--allow-resolve`), the set is what the pom
declares plus what it inherits (F1) and reaches no transitive, so a framework
arriving only as another artifact's own dependency is "we could not tell".
*Until F1 the Maven side was direct declarations alone, which skipped every
module whose starter came from a company parent; until 2026-10-21 it was the
pom parse always, which skipped every module reaching the framework through a
starter — on `orders-service` that was Spring Integration, present and skipped.*
Deriving anyway would fabricate an API for every plain Spring Data JPA module;
omitting silently would leave a reader unable to tell "the framework is absent"
from "we could not tell". The catalog is therefore SKIPPED, through the same
channel and into the same manifest section an unmet capability already uses
(M04, FR-17), with the reason that matches who answered.
"""

import json

from sextant.application.boundary.observability import (
    SKIP_DEPENDENCIES_UNRECORDED,
    SKIP_FRAMEWORK_ABSENT,
)
from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.domain.symbols import type_descriptor

# The caveat rides BOTH messages, and on this one it is the load-bearing half
# (fix round 3, I-2): a coordinate absent from the recorded set is not proven
# absent from the classpath, so this message would otherwise read as a
# confident "the framework is not here". A reader who cannot tell that from
# real absence cannot act on the skip, which is the whole of what "SKIPPED with
# a reason" is for. Stated in the STRING rather than only in the documents that
# already say it, because the string is the only one a manifest reader sees.
#
# *The caveat used to name Maven's DIRECT declarations. F1 closed that half —
# an inherited starter is now recorded — and the sentence narrowed to what is
# still true rather than being deleted along with the case it covered.*
_NOT_DECLARED = (
    "a build declaration of one of {coordinates} — this module's build declares "
    "and inherits none of them (D02 `detect.coordinates`; the dependency set here "
    "is the build FILE's, so a dependency reaching this module only as another "
    "artifact's own transitive is absent from it and cannot be told apart from "
    "real absence)"
)

# The same gate where the BUILD TOOL answered for the set (spec 2026-10-21 §3c):
# transitives are in it, so an absence is a real absence and the message says
# so without the caveat — which is the whole point of knowing who answered.
_NOT_RESOLVED = (
    "a build declaration of one of {coordinates} — none is in this module's "
    "dependency set as the build tool resolved it, transitives included "
    "(D02 `detect.coordinates`)"
)

_NOT_RECORDED = (
    "a build declaration of one of {coordinates} — this analysis recorded no "
    "dependency coordinates for the module, so the question cannot be answered "
    "(a workspace whose facts predate the module fact records none)"
)


def unmet_dependency(workspace: Workspace, catalog: Catalog, style_gated: bool) -> str | None:
    """`dependency_gate`'s reason alone, for the callers that only ask whether the
    gate holds."""
    unmet = dependency_gate(workspace, catalog, style_gated)
    return None if unmet is None else unmet[1]


def dependency_gate(
    workspace: Workspace, catalog: Catalog, style_gated: bool
) -> tuple[str, str] | None:
    """What a dependency-gated catalog required of the module's build and did
    not get, as `(cause, reason)`, or `None` when the gate is satisfied or does
    not apply: neither the engine is gated (`style_gated`, `Engine.dependency_gated`)
    nor the catalog (`detect.required`). `cause` is one of `observability`'s `SKIP_` constants —
    `framework_absent` where a dependency set was recorded and holds none of the
    coordinates (whichever set it was: `dependency_source` says which, and the
    reason states it), `dependencies_unrecorded` where none was — so a reader
    acts on data, never on the message.

    Returns a REASON rather than a boolean because the two failing cases are
    not the same fact and a reader must be able to tell them apart: the
    framework is not declared here, versus nothing was recorded to check
    against.

    Raises `CatalogError` for a gated catalog that declares no coordinates at
    all — a `derived_resource` catalog with an empty `detect.coordinates` would
    derive every repository in every module unconditionally, which is the
    fabrication this gate exists to prevent, and silence about it is the worst
    way to find out.
    """
    # Per-CATALOG as well as per-style (F2 §3.6). Style was a proxy for "is this
    # catalog's evidence enough to name its framework", and `spring-stomp` /
    # `spring-rsocket` are the first pair where the proxy fails: they share
    # `@MessageMapping`, so neither can be told from the other by evidence at all.
    if not style_gated and not catalog.detect_required:
        return None
    if not catalog.detect_coordinates:
        raise CatalogError(
            f"loading catalog {catalog.source}: `style: {catalog.style}` derives rows from "
            f"evidence that names no framework, so it must declare `detect.coordinates` — "
            f"without them every module would derive them (2O design §2a, ruling R9)"
        )
    wanted = ", ".join(catalog.detect_coordinates)
    declared = declared_coordinates(workspace)
    if declared is not None and not declared.isdisjoint(catalog.detect_coordinates):
        return None
    # The build did not answer. An annotation only this framework defines does
    # (F2 §3.6, `Catalog.detect_satisfied_by`): `@ConnectMapping` is RSocket's
    # connection-setup annotation, STOMP has no counterpart, and a class carrying
    # one is running RSocket whether or not the recorded coordinates say so —
    # which matters where the set is a build FILE's — a starter's own transitives
    # are not in it and the gate's answer is "could not tell".
    #
    # Checked only AFTER the build has failed to answer, so the ordinary path is
    # unchanged and this query runs on the modules that would otherwise derive
    # nothing.
    if _carries_satisfying_annotation(workspace, catalog):
        return None
    if declared is None:
        return SKIP_DEPENDENCIES_UNRECORDED, _NOT_RECORDED.format(coordinates=wanted)
    if resolved_by_the_build_tool(workspace):
        return SKIP_FRAMEWORK_ABSENT, _NOT_RESOLVED.format(coordinates=wanted)
    return SKIP_FRAMEWORK_ABSENT, _NOT_DECLARED.format(coordinates=wanted)


def _carries_satisfying_annotation(workspace: Workspace, catalog: Catalog) -> bool:
    """Whether anything in the module carries one of the catalog's
    `detect.satisfied_by` annotations.

    Module-wide rather than per class, because that is what the rule says: the
    presence of an RSocket-only annotation ANYWHERE means the module runs
    RSocket, and the classes it then derives are the ones its own match finds.
    """
    if not catalog.detect_satisfied_by:
        return False
    # `type_descriptor` rather than a local spelling: the dotted-to-SCIP
    # conversion lives in `domain/symbols.py` and nowhere else
    # (`test_symbol_grammar_confinement.py`).
    wanted = {type_descriptor(name) for name in catalog.detect_satisfied_by}
    return any(str(row["annotation"]) in wanted for row in workspace.query("annotations"))


def declared_coordinates(workspace: Workspace) -> set[str] | None:
    """Every coordinate the module fact recorded, or `None` when there is no
    module fact to read at all.

    `None` and the empty set are different answers and both are real: a
    workspace with no module fact recorded nothing (older facts, or a test that
    built its own), while a module fact carrying an empty list is a build that
    declares no dependencies. Only the first is unanswerable; the second is an
    answer, and it is "no".

    A module fact whose payload carries no `dependency_coordinates` KEY at all
    reads as SQL NULL here and counts as the first case, not the second: it
    recorded nothing, so it answers nothing. Sextant's own emitter always
    writes the key (the field's `default_factory` on `ModuleFact`), so this
    degrades a hand-authored or third-party fact file at the same
    `fact_schema_version` rather than anything this codebase produces — and it
    degrades to the SKIPPED path this function exists to provide instead of
    aborting the whole resolve on a `JSONDecodeError` (fix round 3, M-1). That
    holds as long as the field stays required-with-a-default on the model; a
    schema in which the key is genuinely optional and MEANS "no dependencies"
    would need the two cases separated here rather than merged.

    More than one module fact in one workspace is not a case this collapses
    carefully — a workspace is one module (M00) — so the union is taken, which
    is the same answer for the one-module case and the only non-arbitrary one
    otherwise.
    """
    declared: set[str] = set()
    recorded_any = False
    for row in workspace.query("module_dependencies"):
        recorded = row["dependency_coordinates"]
        if recorded is None:
            continue
        recorded_any = True
        declared.update(str(entry) for entry in json.loads(str(recorded)))
    return declared if recorded_any else None


def resolved_by_the_build_tool(workspace: Workspace) -> bool:
    """Whether every module fact's dependency set is the build tool's own answer
    (`dependency_source` other than `declared`, spec 2026-10-21 §3c). A fact
    written before the field existed reads NULL and counts as `declared`: it was."""
    rows = workspace.query("module_dependencies")
    return bool(rows) and all(
        row["dependency_source"] is not None and str(row["dependency_source"]) != "declared"
        for row in rows
    )
