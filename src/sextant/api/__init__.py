"""Sextant as a library (2N Task 5, spec §5b): the verbs the CLI's own
`module analyze`/`render`/`enrich`/`export`/`diff` commands are thin wrappers
over — `analyze`, `render`, `enrich`/`enrich_async`, `export`, `diff` — each a
plain, synchronous function returning a small frozen result object, never
printing anything and never raising `SystemExit`. `system_analyze` wraps
`system analyze`; `observability` (which boundary kinds an analysis could see)
and `query` (six module-scope questions about a symbol) have no command of
their own. Group H (spec 2026-10-22-boundary-vocabulary-and-diff, FR-21–FR-24)
added `diff`, `observability`, `query` and the two options objects,
`AnalyzeOptions` and `DiffOptions`.

**Built by extraction, not duplication.** Every composition that used to live
inline inside a `click` command body in `cli/app.py` — the reactor loop
`module analyze` walks, the tool-jail and door logic `module enrich`
composes, the read-back-and-reassemble `render`/`export` share — moved into
this package, its OWN observable behavior held fixed (nothing a `click`
command printed moved earlier or later, no message text changed), so
`cli/app.py`'s own commands could shrink to: parse flags, call one function
of this package, translate a `SextantError` into a `click.ClickException`
carrying the SAME message, then print the result. The existing CLI test suite, untouched, is the proof
(2M's own discipline, restated for this task): a refactor is safe when the
pins around it never moved. Fix round 1's own MAJOR-1 restored one such pin
this extraction had actually MOVED (a report `cli/app.py` used to print
before a later step could still fail, left printing only after that step —
see `enrich_outcome_of`'s own docstring) — the claim above is the target this
package is now held to, not a claim that the first pass got there untested.

**The v1 contract, stated plainly:**

- **Synchronous.** `enrich_async` is the one exception (see below); every
  other verb blocks until its work is done and returns.
- **Quiet.** No progress callbacks, no `rich` console output — that stays a
  `cli`-only concern (`RichProgress`, injected into the CLI's own calls
  through the same `Progress` port `application.stages.analyze` already
  defines, never imported by this package).
- **Not thread-safe per module.** One workspace (`<module>/.sextant`) is one
  file tree; two calls against the same module at the same time are
  undefined, the same "one module, one workspace, one command" rule M00
  already states for the CLI.
- **Embedded `enrich` defaults to `auth="api-key"`.** The CLI's own default
  is `subscription` (a developer's logged-in machine); a library host is a
  service with no login to hand Tradewind, so the facade's own default is
  the opposite one, deliberately — see `enrich`'s own docstring.

**`enrich_async`.** Task 4's own adapter review carried this forward
(ledgered there, implemented here): `TradewindAgent.run` is `asyncio.run`
wrapping the whole client/session/turn lifecycle, and `asyncio.run` raises
when called from a thread that already has a running event loop — exactly
the thread an async service's own request handler runs on. `enrich_async`
awaits the very same `enrich` composition, run on a worker thread
(`asyncio.to_thread`) — a thread with no event loop of its own, so the
adapter's own `asyncio.run` succeeds there — rather than re-driving Tradewind
through some second, parallel async code path this package would then have to
keep in sync with the sync one by hand. Calling the plain, synchronous
`enrich` FROM a running loop is left to fail exactly as it already does:
`TradewindAgent.run`'s own `except Exception` wraps `asyncio.run`'s
`RuntimeError` into an `EnrichmentAgentError`, which this package turns into
an `EnrichmentError` the same way every other agent failure becomes one — no
special-casing needed, and no `nest_asyncio` dependency added.

**`enrich_async`'s own two real costs (fix round 1, MODERATE-4) — neither
free, both worth stating plainly rather than leaving this read as pure
upside over the sync `enrich`.** First, `asyncio.to_thread` runs the call on
the default executor's own thread pool: one thread sits blocked for the
FULL duration of a real run — a live model call, potentially minutes — for
every concurrent `enrich_async` call, so a service issuing many at once can
exhaust that pool (sized by `ThreadPoolExecutor`'s own default,
`min(32, os.cpu_count() + 4)`) well before it exhausts anything else, and
every call queued behind a full pool simply waits. Second, it is not
cancellable in the way a native coroutine is: cancelling the `await` (a
timeout, a client disconnect) does not stop the underlying thread — Python
gives no API to interrupt one — so the worker keeps running to completion
regardless, including writing the overlay and both rendered documents to
disk, unseen by the caller that already gave up on it. Accepted for v1 as
stated (review round 1): the real fix is a native async entry point on the
`EnrichmentAgent` port itself (a `run_async` alongside `run`), ledgered as
future work, not this task's.

**The `SextantError` family.** The spec asks for "a typed `SextantError`
family", not naming the members — this package defines five (`errors.py`),
grouped by what a caller could sensibly want to catch and retry or report differently, not one
subclass per refusal site:

- `DetectionError` — `analyze`'s own refusals: a detector could not read the
  repository (a malformed `pom.xml`, a `<modules>` cycle), a multi-module
  root was asked for a single `--workspace`, or one module inside a reactor
  walk failed (named, the walk stopped).
- `NotAnalyzedError` — `render`/`enrich`/`export`/`query`, pointed at a
  workspace `analyze` never wrote to, at a multi-module root instead of one of
  its modules, or at one whose recorded stamps say a different Sextant build
  derived it (D01 §7's re-derivation rule, enforced at the read gate); also
  `diff` and `observability`, given a path that is neither a workspace nor a
  bundle.
- `ConfigurationError` — Sextant's own on-disk artifacts written wrong: a
  malformed `.sextant.yml` (`redact:`, `enrich:`), a malformed
  `.sextant-enrichment.json` overlay, or a `redact:` rule that breaks a
  claim's own schema when rendering. Also a call this package cannot honour as
  asked: `query` naming a question that is not one of the six or a symbol the
  workspace does not hold, and `analyze` given both its flag and an options
  object.
- `EnrichmentError` — everything specific to `enrich`'s own run: the
  mutually-exclusive doors, a workspace with no rendered document, the tool
  jail's own setup, an unknown `--agent` name, a missing model, the agent's
  own construction or run failing, or an answer that will not validate.
- `DiffRefusedError` — `diff`'s own refusal to compare: a stamp absent on one
  side, a schema or vocabulary version that differs, two different modules, or
  a producer change (Sextant version, catalog hash, redaction rule set) the
  caller did not allow with `DiffOptions(allow_producer_change=True)`. The
  message names the stamps and both values.

Every one of these carries the exact string the CLI already prints for the
same refusal — this package raises it; `cli/app.py` is the only place that
still turns it into a `click.ClickException`.
"""

from sextant.api.analysis import FirstAccepting, analyze, analyze_with_progress
from sextant.api.boundary_diff import diff
from sextant.api.bundles import export, export_from_workspace
from sextant.api.enrichment import enrich, enrich_async, enrich_outcome_of
from sextant.api.errors import (
    ConfigurationError,
    DetectionError,
    DiffRefusedError,
    EnrichmentError,
    NotAnalyzedError,
    SextantError,
)
from sextant.api.observability_map import observability
from sextant.api.questions import QUESTIONS, query
from sextant.api.rendering import render, render_from_workspace
from sextant.api.results import (
    AnalyzeOptions,
    AnalyzeResult,
    DiffOptions,
    DiffResult,
    EnrichOptions,
    EnrichResult,
    ExportResult,
    ModuleOutcome,
    RenderResult,
    SystemResult,
)
from sextant.api.system import DEFAULT_ENVIRONMENT, system_analyze

# The public names (structure refactor, Global Constraints). `cli/app.py` calls
# `analyze_with_progress`, `render_from_workspace`, `export_from_workspace` and
# `enrich_outcome_of`: each is what its verb above wraps, with the hooks, folders and flags
# of the command. The v1 contract above is the contract of the verbs.
__all__ = [
    "DEFAULT_ENVIRONMENT",
    "QUESTIONS",
    "AnalyzeOptions",
    "AnalyzeResult",
    "ConfigurationError",
    "DetectionError",
    "DiffOptions",
    "DiffRefusedError",
    "DiffResult",
    "EnrichOptions",
    "EnrichResult",
    "EnrichmentError",
    "ExportResult",
    "FirstAccepting",
    "ModuleOutcome",
    "NotAnalyzedError",
    "RenderResult",
    "SextantError",
    "SystemResult",
    "analyze",
    "analyze_with_progress",
    "diff",
    "enrich",
    "enrich_async",
    "enrich_outcome_of",
    "export",
    "export_from_workspace",
    "observability",
    "query",
    "render",
    "render_from_workspace",
    "system_analyze",
]
