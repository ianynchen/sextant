"""Reads the module facts that the route search walks over."""

import json
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.conditions import enclosing_type_of
from sextant.application.resolve.rules.effective_annotations import composed_mapping_rows
from sextant.domain.symbols import bare_descriptor, method_name, type_descriptor

# The JVM's own name for a constructor, which a member descriptor carries verbatim.
_CONSTRUCTOR = "<init>"


def effective_index(
    workspace: Workspace,
    index: dict[str, list[tuple[str, dict[str, Any]]]],
    annotation_types: set[str],
    seeds: set[str],
) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    """`index` plus, for every use of an annotation that is meta-annotated by one of `seeds`
    (transitively, through module-local annotation types and dependency types whose header
    was read), a row naming the seed itself with the composition's arguments folded under
    the use site's — `composed_mapping_rows`' own fold, run once per seed so a composed type
    carrying two (a stereotype AND a condition) contributes both."""
    headers = [
        {
            "target": str(row["target"]),
            "annotation": bare_descriptor(str(row["annotation"])),
            "args": json.loads(str(row["args"])) if row["args"] is not None else {},
        }
        for row in workspace.query("type_header_annotations")
    ]
    header_types = {row["target"] for row in headers}
    # A seed is decided by its own model, never through what it is built on: the header of
    # `@ConditionalOnProperty` records `@Conditional(OnPropertyCondition)`, and composing
    # through it would add an unevaluated `other` row to every direct use.
    composing = {
        symbol for symbol in annotation_types | header_types if bare_descriptor(symbol) not in seeds
    }
    names = {bare_descriptor(symbol) for symbol in composing}
    # Only rows a composition can touch: a declaration ON an annotation type, or a USE of one.
    rows = [
        row
        for row in (
            *(
                {"target": target, "annotation": bare_descriptor(annotation), "args": args}
                for target, uses in index.items()
                for annotation, args in uses
            ),
            *headers,
        )
        if row["target"] in composing or row["annotation"] in names
    ]
    effective = {target: list(uses) for target, uses in index.items()}
    for seed in sorted(seeds):
        for row in composed_mapping_rows(rows, composing, {seed}):
            # A composing type's own declaration row comes back too; it is no bean's use.
            if row["target"] in composing:
                continue
            effective.setdefault(str(row["target"]), []).append(
                (str(row["annotation"]), dict(row["args"]))
            )
    return effective


def lambdas_created_by(workspace: Workspace) -> dict[str, list[str]]:
    """Creating method -> the synthetic bodies (lambdas) its `dynamic` call sites create.
    `synthetic` is the compiler's own mark on a lambda body (D00 §5a); a method REFERENCE
    names a method someone wrote, which belongs to its own class, not to the creator."""
    synthetic = set()
    for row in workspace.query("method_declarations"):
        modifiers = row.get("modifiers")
        if isinstance(modifiers, dict) and modifiers.get("synthetic"):
            synthetic.add(str(row["symbol"]))
    created: dict[str, list[str]] = {}
    for row in workspace.query("lambda_edges"):
        if str(row["callee"]) in synthetic:
            created.setdefault(str(row["caller"]), []).append(str(row["callee"]))
    return created


def created_from(method: str, created: dict[str, list[str]]) -> list[str]:
    """Every lambda body `method` creates, and every one those create in turn."""
    found: list[str] = []
    pending = list(created.get(method, ()))
    while pending:
        body = pending.pop()
        if body in found:
            continue
        found.append(body)
        pending.extend(created.get(body, ()))
    return sorted(found)


def constructed_by(workspace: Workspace) -> dict[str, list[str]]:
    """Calling method -> the module classes its body constructs, each the owner of the
    constructor body the edge reaches — the full symbol `symbols.enclosing` spells it in."""
    constructed: dict[str, list[str]] = {}
    for row in workspace.query("constructor_edges"):
        owner = enclosing_type_of(str(row["callee"]))
        if owner is not None:
            constructed.setdefault(str(row["caller"]), []).append(owner)
    return constructed


def ancestors_of(workspace: Workspace) -> dict[str, list[str]]:
    """Bare type -> its direct supertypes, bare (`type_hierarchy`, the JVM's search order)."""
    found: dict[str, list[str]] = {}
    for row in workspace.query("type_hierarchy"):
        found.setdefault(str(row["child"]), []).append(str(row["ancestor"]))
    return found


def assignable(child: str, declared: str, ancestors: dict[str, list[str]]) -> bool:
    """Whether `child` (bare) is `declared` (bare) or a subtype of it."""
    seen: set[str] = set()
    pending = [child]
    while pending:
        current = pending.pop()
        if current == declared:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(ancestors.get(current, ()))
    return False


def supertype_closure(bare: str, ancestors: dict[str, list[str]]) -> set[str]:
    """`bare` and every type it is a subtype of (`type_hierarchy`, transitively)."""
    seen: set[str] = set()
    pending = [bare]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(ancestors.get(current, ()))
    return seen


def registered_interfaces(
    interfaces: list[str],
    entries: list[dict[str, Any]],
    annotated: dict[str, frozenset[str]],
    ancestors: dict[str, list[str]],
) -> list[str]:
    """The module's interfaces the framework registers as beans (CP-46): one assignable to an
    entry's `supertypes` (row 4), or carrying its `annotation` on itself or an interface it
    extends (row 2) — never one carrying `excluded_by` itself (rows 2, 3). Composed
    annotations count, as for classes. **Stated limits:** whether scanning runs, and from
    which packages, is the module's configuration and not read; a nested interface is not
    refused; an annotation on a DEPENDENCY interface it extends is not read."""
    if not entries:
        return []
    found: list[str] = []
    for interface in interfaces:
        bare = bare_descriptor(interface)
        above = supertype_closure(bare, ancestors)
        own = annotated.get(bare, frozenset())
        for entry in entries:
            excluded = entry.get("excluded_by")
            if excluded and type_descriptor(str(excluded)) in own:
                continue
            marker = entry.get("annotation")
            if any(type_descriptor(str(name)) in above for name in entry["supertypes"]) or (
                marker and any(type_descriptor(str(marker)) in annotated.get(t, ()) for t in above)
            ):
                found.append(interface)
                break
    return sorted(set(found))


def delegates(caller: str, built: str, ancestors: dict[str, list[str]]) -> bool:
    """Whether `caller` is a constructor handing off to `built`'s — `this(…)` in the same
    class or `super(…)` from a subclass. The same `invokespecial` a `new` compiles to, and it
    constructs nothing: read as a route, every conditional base class with a subclass would
    turn `unresolved`."""
    if method_name(bare_descriptor(caller)) != _CONSTRUCTOR:
        return False
    owner = enclosing_type_of(caller)
    return owner is not None and assignable(
        bare_descriptor(owner), bare_descriptor(built), ancestors
    )
