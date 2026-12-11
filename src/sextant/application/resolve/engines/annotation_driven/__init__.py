"""Annotation-driven engine for endpoint derivation (D02 §2).

Framework knowledge — which annotation marks a controller, which annotation
maps to which HTTP method, where the path argument lives — is data, read
from `matches` and carried, unmodified, through to the derivation as bound
parameters. No framework name appears in this module's code.
"""

from sextant.application.resolve.engines.annotation_driven.catalog_words import metadata_from
from sextant.application.resolve.engines.annotation_driven.corroboration import gaps
from sextant.application.resolve.engines.annotation_driven.effective_uses import (
    effective_annotation_uses,
)
from sextant.application.resolve.engines.annotation_driven.engine import insert, run, stage
from sextant.application.resolve.engines.annotation_driven.registrations import (
    generic_parameter,
    registrations,
)

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = [
    "effective_annotation_uses",
    "gaps",
    "generic_parameter",
    "insert",
    "metadata_from",
    "registrations",
    "run",
    "stage",
]
