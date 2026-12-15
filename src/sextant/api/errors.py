"""Defines the errors the API raises."""

# The `SextantError` family (the docstring of `sextant.api` states the grouping).


class SextantError(RuntimeError):
    """Base of every refusal the verbs of `sextant.api` raise — never
    `SystemExit`, never a bare `ValueError`/`RuntimeError` from underneath.
    `str(error)` is always the exact message the CLI prints for the same
    refusal."""


class DetectionError(SextantError):
    """`analyze` could not detect, or could not walk, the repository at
    `path` — see the family summary in the docstring of `sextant.api`."""


class NotAnalyzedError(SextantError):
    """`render`/`enrich`/`export` were pointed at a workspace `analyze`
    never wrote, at a multi-module root instead of one of its modules, or at
    one a DIFFERENT Sextant build wrote (OI-24, D01 §7) — all three are the
    same answer to the caller: there is no analysis here this build can
    read, run `analyze`."""


class ConfigurationError(SextantError):
    """One of Sextant's own on-disk artifacts — `.sextant.yml`,
    `.sextant-enrichment.json` — is written in a way Sextant cannot
    read, or (renderer-side) a `redact:` rule collides with a claim's own
    schema; or a call's own arguments name nothing Sextant has (an
    unknown `query` question or symbol) or contradict each other (`analyze`
    given both `allow_resolve` and `options`)."""


class EnrichmentError(SextantError):
    """`enrich` could not complete: a door conflict, a missing rendered
    document, the tool jail's own setup, an unknown agent or missing model,
    the agent's own construction or run, or an answer that will not
    validate."""


class DiffRefusedError(SextantError):
    """`diff` refused to compare the two sides: a stamp absent on one, a
    schema or vocabulary version that differs, two different modules, or a
    producer change the caller did not allow. The message is the refusal's own
    text, which names the stamps."""
