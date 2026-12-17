"""Annotation-driven engine for endpoint derivation (D02 §2).

Framework knowledge — which annotation marks a controller, which annotation
maps to which HTTP method, where the path argument lives — is data, read
from `matches` and carried, unmodified, through to the derivation as bound
parameters. No framework name appears in this module's code.
"""

from sextant.application.resolve.engines.annotation_driven.corroboration import gaps
from sextant.application.resolve.engines.annotation_driven.engine import ENGINE, insert, stage
from sextant.application.resolve.engines.annotation_driven.registrations import (
    generic_parameter,
    registrations,
)
from sextant.application.resolve.engines.annotation_driven.words import (
    QualifyingAttribute,
    metadata_words,
)

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = [
    "ENGINE",
    "QualifyingAttribute",
    "gaps",
    "generic_parameter",
    "insert",
    "metadata_words",
    "registrations",
    "stage",
]
