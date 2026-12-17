"""Asks the corroboration questions."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dependencies import unmet_dependency
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.domain.symbols import bare_descriptor, owner_of

# D02 §2's `corroborates` block: an optional, catalog-declared list of
# CLASS-LEVEL annotations that mark a class as serving something without
# naming what it serves (2O design §1b, fix round 2's I-2). Absent on every
# catalog written before it, and inert while absent — `gaps` returns an empty
# list and no derived row changes.
_HANDLER_PROTOCOL = "handler_protocol"
_UNRESOLVABLE_FRAMEWORK = (
    "this module's build does not settle whether it declares one of {coordinates}, so the "
    "annotation this class carries — claimed by more than one framework — leaves which wire "
    "it serves unread"
)
_CORROBORATES = "corroborates"
_CLASS_ANNOTATIONS = "class_annotations"

# Why a corroborated class earns an open question rather than a row. Stated
# in terms of what is MISSING — an identity — rather than of any framework:
# the annotation is real evidence that this class serves something, and it is
# the only evidence, because whatever else would have named the address was
# not readable in this workspace (2O design §1b's published-dependency case).
_UNCORROBORATED = (
    "the annotation marks this class as serving a declared contract but names "
    "no address of its own, and no endpoint of this protocol names any of its "
    "methods as a handler — the identity the other style reads off the "
    "generated supertype's own facts never reached this workspace, so the "
    "class is visible and its wire identity is not"
)


def gaps(resolve: Resolve, catalog: Catalog, words: Catalog) -> list[dict[str, Any]]:
    """The `service_identity` open questions a CORROBORATION catalog earns
    (2O design §1b, fix round 2's I-2) — one per annotated class that no
    endpoint of this catalog's protocol names as a handler.

    **Corroboration cannot mint identity, and that is the whole design.** The
    annotation carries no address, so a class it flags is either already
    derived by the style that CAN read one — in which case this adds nothing
    and files nothing — or it is not, in which case the honest answer is a
    question naming the class, not an endpoint row with an invented address
    and not silence. Silence is what the unshipped version of this cost: a
    class whose generated supertype lives in a dependency the workspace never
    scanned produced no row and no question at all (2O design §1b: "silence is
    not an outcome").

    Read back off `endpoints` rather than by re-walking another engine's
    match, unlike `supertype_derived.gaps`/`injected_client.gaps`: the
    question this asks is literally "did ANY style derive this class's
    methods", which is a property of the finished table and of no single
    engine's own walk. `resolve/passes/service_identity.py` runs this after
    `derive_endpoints`, so the table is complete when it is read.
    """
    workspace = resolve.workspace
    unresolvable = _unresolvable_framework_questions(workspace, catalog)
    declared = corroboration(catalog)
    if declared is None:
        return unresolvable
    flagged = {catalog_symbol(fqn) for fqn in declared}
    served = [
        str(row["handler"])
        for row in workspace.query("endpoints")
        if row["handler"] is not None and str(row["protocol"]) == catalog.protocol
    ]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for annotation in workspace.query("annotations"):
        if str(annotation["annotation"]) not in flagged:
            continue
        target = str(annotation["target"])
        if target in seen:
            continue
        seen.add(target)
        # A handler symbol is `<class symbol><method>(<signature>).` (D00
        # §5a), so a class this protocol already serves through is a prefix of
        # at least one of them. Prefix rather than an owner split: the symbol
        # grammar's own parsing lives in `domain/symbols.py` and a prefix test
        # needs none of it.
        if any(handler.startswith(target) for handler in served):
            continue
        rows.append(
            {
                "protocol": catalog.protocol,
                "method": None,
                "path": bare_descriptor(target),
                "question": "service_identity",
                "candidates": json.dumps(
                    [{"class": target, "reason": _UNCORROBORATED}],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": _UNCORROBORATED,
            }
        )
    return rows


def _unresolvable_framework_questions(
    workspace: Workspace, catalog: Catalog
) -> list[dict[str, Any]]:
    """One `handler_protocol` question per class this catalog would have claimed,
    where the module's build cannot say whether this catalog's framework is the
    one serving it (F2 §3.6).

    **Both failing branches of the gate, not just one.** An earlier version fired
    only where NO module fact was recorded, reasoning that "a build that records
    coordinates and names neither library has said something". It has not, and
    `dependencies.py`'s own `_NOT_DECLARED` message says so in the same breath:
    where the set is a build FILE's, a dependency reaching this module only as another
    artifact's own transitive is absent from the recorded set and *cannot be told apart from
    real absence here*. The case that reasoning lost is ordinary — a Maven module
    whose STOMP dependency arrives through a company aggregate artifact derived
    its five rows before W16 and afterwards derived nothing and asked nothing.

    **Only classes this catalog's match would actually have claimed.** The
    mapping annotation is not the whole rule: `A-C1` added the
    `type_annotation` conjunct precisely so a bare `@MessageMapping` method could
    not mint a declaration, and a question filed without it asks which wire is
    served by a class neither framework's handler would scan.

    **Only classes nothing derived a row for.** Where the sibling catalog's gate
    WAS satisfied the class is already published on a protocol, and a question
    asking which wire it serves is noise beside an answer. This is a property of
    the finished `endpoints` table, which is why `record_service_identity_gaps`
    runs every `gaps` after `derive_endpoints` rather than during it.

    The question's `protocol` is NULL. Naming one would answer the question the
    row exists to ask.
    """
    if not catalog.detect_required:
        return []
    if unmet_dependency(workspace, catalog, style_gated=False) is None:
        return []
    mapping = catalog.matches.get("mapping") or {}
    wanted = {catalog_symbol(str(entry["fqn"])) for entry in mapping.get("annotations") or []}
    if not wanted:
        return []
    # The `type_annotation` conjunct, in the same form `engine.params_for` reads it.
    declared_type_annotation = catalog.matches.get("type_annotation")
    gate = (
        None
        if declared_type_annotation is None
        # `catalog_symbols` already returns the `a/b/C#` form the table holds.
        else set(catalog_symbols(declared_type_annotation, f"{catalog.source}: type_annotation"))
    )
    # `method_declarations`, not `method_symbols`: the latter selects the symbol
    # alone, and the enclosing TYPE is what a question about a handler class has
    # to name.
    enclosing = {
        str(row["symbol"]): str(row["enclosing"] or "")
        for row in workspace.query("method_declarations")
    }
    annotations = list(workspace.query("annotations"))
    gated_classes = (
        None
        if gate is None
        else {str(row["target"]) for row in annotations if str(row["annotation"]) in gate}
    )
    # A class already published on some wire is answered, not open.
    # `owner_of` rather than slicing the symbol here: the grammar lives in one
    # module (`test_symbol_grammar_confinement.py`, which matches the offending
    # spelling in comments too, so this one describes it instead of writing it).
    # It answers `None` for an ownerless
    # descriptor, which is a real answer here — a free function is not a handler
    # class — so those drop out rather than being coerced.
    published = {
        owner
        for row in workspace.query("endpoints")
        if row["handler"] is not None
        for owner in [owner_of(str(row["handler"]))]
        if owner is not None
    }
    found: dict[str, str] = {}
    for row in annotations:
        annotation = str(row["annotation"])
        if annotation not in wanted:
            continue
        target = str(row["target"])
        owner = enclosing.get(target) or target
        if gated_classes is not None and owner not in gated_classes:
            continue
        if owner in published:
            continue
        found.setdefault(owner, annotation)
    return [
        {
            "protocol": None,
            "method": None,
            "path": owner,
            "question": _HANDLER_PROTOCOL,
            "candidates": json.dumps(
                # The catalog's own `protocol` is what makes two catalogs' rows
                # for one class distinguishable to a reader: the question is
                # "which of these wires", and without them both rows render as
                # the same sentence twice.
                [{"class": owner, "annotation": annotation, "protocol": catalog.protocol}],
                sort_keys=True,
                separators=(",", ":"),
            ),
            "evidence": _UNRESOLVABLE_FRAMEWORK.format(
                coordinates=", ".join(catalog.detect_coordinates)
            ),
        }
        for owner, annotation in sorted(found.items())
    ]


def corroboration(catalog: Catalog) -> list[str] | None:
    """This catalog's declared corroboration annotations, or `None` where it
    declares none — which is every catalog but the one this block was added
    for. Refused rather than ignored when malformed, the
    `validate_naming` precedent: an unread key is indistinguishable from a
    typo, and a typo here would silently restore the silence I-2 removes."""
    declared = catalog.matches.get(_CORROBORATES)
    if declared is None:
        return None
    annotations = declared.get(_CLASS_ANNOTATIONS) if isinstance(declared, dict) else None
    if (
        not isinstance(annotations, list)
        or not annotations
        or not all(isinstance(fqn, str) and fqn for fqn in annotations)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_CORROBORATES}.{_CLASS_ANNOTATIONS}` must be "
            f"a non-empty list of class-level annotation fqns (2O design §1b), got {annotations!r}"
        )
    return [str(fqn) for fqn in annotations]
