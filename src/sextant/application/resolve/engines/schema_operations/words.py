"""Reads what a `schema_operations` catalog says (D02 §2): the record the engine runs on, or
the refusal of a catalog whose words cannot be honoured."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError

_OPERATIONS = "schema_operations"


@dataclass(frozen=True)
class SchemaOperations:
    """The `schema_operations` block: which facts the catalog speaks for, and what each root
    of their schema is called."""

    # Selects which declared shapes this catalog speaks for: the gate that makes the catalog's
    # declared `protocol` true of the rows it derives.
    schema_format: str
    # Each root operation role to the `method` column value it derives (D01's root-operation
    # identity). The roles are deliberately unchecked against a closed set: a role no fact
    # ever carries simply matches nothing, which is the same "unmapped value is a gap, not a
    # guess" answer `config_join` gives an unknown binder name — and D00's role vocabulary
    # lives on the fact model, not in a set this layer could compare against without
    # duplicating it. Every value except `"operation"`'s own (the engine's comment beside its
    # `operations.get` call) is written straight into the `method` column, where a typo is
    # indistinguishable from an observation. `"operation"`'s value is still required to be a
    # non-empty string — nothing here excuses it from the rule — it is simply never read past
    # that check.
    operations: Mapping[str, str]


@dataclass(frozen=True)
class SchemaOperationsWords:
    """What one catalog of the style says."""

    operations: SchemaOperations


def words_of(catalog: Catalog) -> SchemaOperationsWords:
    """Refuses a broken catalog before anything is read (the `config_join` precedent)."""
    block = catalog.matches.get(_OPERATIONS)
    if not isinstance(block, dict):
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` declares no `{_OPERATIONS}` "
            f"block — a `{_OPERATIONS}` catalog declares D02 §2's one vocabulary"
        )
    if not isinstance(block.get("schema_format"), str) or not block["schema_format"]:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_OPERATIONS}.schema_format` must name "
            f"the schema format whose roots this catalog's protocol serves (2H design §3)"
        )
    operations: Any = block.get("operations")
    valid = (
        isinstance(operations, dict)
        and bool(operations)
        and all(isinstance(value, str) and value for value in operations.values())
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_OPERATIONS}.operations` must be a "
            f"non-empty mapping of operation root to the `method` column value it "
            f"derives (D01's root-operation identity), got {operations!r}"
        )
    return SchemaOperationsWords(
        SchemaOperations(schema_format=block["schema_format"], operations=dict(operations))
    )
