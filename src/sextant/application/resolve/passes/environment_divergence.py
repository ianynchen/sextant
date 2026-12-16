"""The `environment_divergence` hand-off (2G design §6's ledger, 2O design
§2b) — a derived route whose base path configuration answers differently per
environment.

**A separate pass, not written from inside `derive_endpoints`**, for the reason
`resolve/passes/service_identity.py` states for its own three engines: `open_questions`
is reset once, in the pipeline, AFTER `derive_endpoints` runs, so a write from
inside an engine's `run` would be erased by that later reset.

**Why the question rather than a row per environment.** One repository is one
resource; a prefix that differs between environments does not make it two. The
row keeps the identity with its prefix left as the configuration EXPRESSION
(D02's own treatment of an address it cannot resolve), and this ledger carries
the per-environment values a human — or 2K's enrichment seat — can settle it
with. `config_join`'s cross-environment rule, applied by analogy exactly as the
design asks.
"""

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.capabilities import missing_capabilities
from sextant.application.resolve.base.dependencies import unmet_dependency
from sextant.application.resolve.base.open_questions import record_open_questions
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines import derived_resource

# Keyed by STYLE, like `service_identity.py`'s own registry: which catalog ids
# exist is a property of the catalog directory, and a pass that named one would
# have to be edited every time a family gained a file.
_GAP_ENGINES = {"derived_resource": derived_resource.gaps}


def record_environment_divergence(
    resolve: Resolve, catalogs: list[Catalog], capabilities: set[str]
) -> None:
    """Files one question per derived resource whose base path configuration
    did not settle on a single value.

    **BOTH of `derive_endpoints`' gates are re-applied here**, unlike
    `resolve/passes/service_identity.py`'s unconditional read, and the difference is
    not an inconsistency: that pass's engines match on evidence that NAMES
    their framework, so a skipped catalog finds nothing anyway, while this
    style's evidence is a repository interface that names no framework at all.
    Ungated, a module with no Spring Data REST on its build would file
    questions about the base path of an API it does not serve — the same
    fabrication the gate exists to prevent, one table over.

    The CAPABILITY gate is the same argument, and only half of it was applied
    until fix round 3's I-4. A scan that did not report `generic_interfaces` or
    `annotation_args` leaves `derive_endpoints` skipping this catalog and
    deriving no route at all, while `gaps` re-walks the facts it does have and
    would file a question about `${spring.data.rest.base-path}/orders` — a
    route with nothing behind it, from a catalog the manifest already reports
    as skipped. Not reachable while every JVM scan declares all three
    capabilities from one constant, which is exactly why it has to be closed
    here: facts travel between machines and versions, and `generic_interfaces`
    (9.14) is new this phase, so an older extractor makes it live.
    """
    rows = [
        row
        for catalog in catalogs
        if catalog.style in _GAP_ENGINES
        and not missing_capabilities(catalog, capabilities)
        and unmet_dependency(resolve.workspace, catalog) is None
        for row in _GAP_ENGINES[catalog.style](resolve, catalog)
    ]
    record_open_questions(resolve.workspace, rows)
