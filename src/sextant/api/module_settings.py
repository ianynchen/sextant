"""Reads the settings a module's `.sextant.yml` declares."""

from pathlib import Path

from sextant.api.errors import ConfigurationError
from sextant.domain.redaction import RedactionError, Redactor
from sextant.ingress.detect.sextant_config import (
    EnrichDefaults,
    SextantConfigError,
    read_enrich_defaults,
    read_redaction_rules,
)


def _redactor_for(path: Path) -> Redactor:
    """The redactor both EXITS use (2K design §1): the built-in rule set,
    widened by this module's own `.sextant.yml`. Built at the composition root
    so render and export mask by one set and the manifest can name it.

    Both refusals become the message a caller reads, the same way
    `_analyzed` turns a malformed `.sextant.yml` into one: a `redact:`
    section written wrong is a mistake in the analysed repository, and a
    stack trace would report it as a crash in the tool."""
    try:
        return Redactor.from_rules(read_redaction_rules(path))
    except (SextantConfigError, RedactionError) as refused:
        raise ConfigurationError(str(refused)) from refused


def _enrich_defaults_for(path: Path) -> EnrichDefaults:
    """This module's `enrich:` defaults (2K design §3), or a message a
    caller reads instead of a stack trace — the same turn `_redactor_for`
    gives a bad `redact:` section, for the same reason (D04 §2a's
    refusal)."""
    try:
        return read_enrich_defaults(path)
    except SextantConfigError as refused:
        raise ConfigurationError(str(refused)) from refused
