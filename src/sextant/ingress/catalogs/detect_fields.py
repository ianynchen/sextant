"""Reads the detect block of a library catalog."""

import re
from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError


def detect_required(raw: dict[str, object], path: Path) -> bool:
    """`detect.required` — whether the coordinates are a conjunct (F2 §3.6).

    Refused unless the catalog also declares coordinates: a catalog requiring a
    dependency it does not name would gate on nothing and derive nothing, which
    is the silent-disable shape rather than a strict one.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return False
    required = detect.get("required", False)
    if not isinstance(required, bool):
        raise CatalogError(f"loading catalog {path}: `detect.required` must be true or false")
    if required and not detect.get("coordinates"):
        raise CatalogError(
            f"loading catalog {path}: `detect.required: true` with no `detect.coordinates` "
            f"gates on nothing and would derive nothing at all"
        )
    return required


def detect_satisfied_by(raw: dict[str, object], path: Path) -> tuple[str, ...]:
    """`detect.satisfied_by` — the annotations that answer the dependency
    question on their own (F2 §3.6, `Catalog.detect_satisfied_by`).

    Refused unless the catalog also declares `required`: on an ungated catalog
    the key would describe a bypass of a gate that is not there, which reads to
    the next author as a rule and is not one.

    Shape-checked here for `coordinates_of`' reason — a fully-qualified name
    written wrong matches nothing while looking exactly like an annotation
    nobody wrote.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return ()
    declared = detect.get("satisfied_by")
    if declared is None:
        return ()
    if not isinstance(declared, list) or not all(isinstance(v, str) and v for v in declared):
        raise CatalogError(
            f"loading catalog {path}: `detect.satisfied_by` must be a list of "
            f"fully-qualified annotation names"
        )
    if not detect.get("required"):
        raise CatalogError(
            f"loading catalog {path}: `detect.satisfied_by` without `detect.required: true` "
            f"names a bypass of a gate this catalog does not have"
        )
    for name in declared:
        if "." not in name:
            raise CatalogError(
                f"loading catalog {path}: `detect.satisfied_by` entry {name!r} is not a "
                f"fully-qualified annotation name"
            )
    return tuple(declared)


_SLICE_KINDS = ("method_names", "annotation_names", "type_names")


def slice_outside(raw: dict[str, object], path: Path) -> tuple[dict[str, object], ...]:
    """D02's `slice.outside` (F2 §3.8), shape-checked here like every other value.

    Every entry names an `owner`, a `why`, and exactly ONE of `method_names`,
    `annotation_names` or `type_names`.

    **`method_names`, not `methods`, and the name is load-bearing.**
    `tests/architecture/test_catalog_descriptor_coverage.py` walks every catalog for
    any `methods:` key ANYWHERE and requires each row under one to declare a
    `descriptor:` — deliberately unfiltered, because "the one thing this rule must
    not do is stop seeing a row". A slice's list is bare names and not match rows, so
    reusing the key made all 109 of them read as undeclared match rows and broke that
    audit. Renaming here rather than teaching that walker an exception keeps it
    unfiltered, which is the property it exists for. The
    `why` is refused when absent rather than defaulted, because an entry without
    one records that a method is unread and not why — and "we do not model this"
    and "this is not a boundary" are different claims that a reader has to be able
    to tell apart.
    """
    declared = raw.get("slice")
    if declared is None:
        return ()
    if not isinstance(declared, dict):
        raise CatalogError(f"loading catalog {path}: `slice` must be a mapping")
    outside = declared.get("outside")
    if not isinstance(outside, list) or not outside:
        raise CatalogError(
            f"loading catalog {path}: `slice.outside` must be a non-empty list — a slice "
            f"that names nothing outside it is not a slice"
        )
    for entry in outside:
        if not isinstance(entry, dict):
            raise CatalogError(f"loading catalog {path}: each `slice.outside` entry is a mapping")
        missing = [key for key in ("owner", "why") if not entry.get(key)]
        if missing:
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` entry for "
                f"{entry.get('owner', '(no owner)')!r} declares no {', '.join(missing)}"
            )
        kinds = [key for key in _SLICE_KINDS if entry.get(key)]
        if len(kinds) != 1:
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` entry for {entry['owner']!r} must "
                f"declare exactly one of {', '.join(_SLICE_KINDS)} — it declares "
                f"{len(kinds)}. A method, an annotation and a type are checked against "
                f"different enumerations, so an entry naming none is unverifiable and one "
                f"naming two is ambiguous"
            )
        names = entry[kinds[0]]
        if not isinstance(names, list) or not all(isinstance(m, str) and m for m in names):
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` `{kinds[0]}` must be a list of names"
            )
    return tuple(outside)


# A Python module's coordinate (D00 §5's `dependency_coordinates`): the distribution name as
# PEP 503 normalizes it, which is how the Python detector records it
# (`detect/python_build_files.py`'s `normalize_name`) — lower case, each run of `-`, `_` and
# `.` one `-`. Any other spelling matches nothing the detector writes.
_DISTRIBUTION_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def coordinates_of(raw: dict[str, Any], path: Path) -> tuple[str, ...]:
    """D02 §1's `detect.coordinates`, checked here for the reason every other
    catalog value is: it reaches a comparison against the coordinates a
    module's build declared, and a coordinate written in the wrong shape
    matches nothing while looking exactly like a framework that is absent.

    Optional, and an absent block is an empty tuple — every catalog that
    declares `detect: {coordinates: []}` says the same thing explicitly: the
    evidence for this framework is not a dependency. The value is read by the
    two styles in `resolve/base/dependencies.py`'s `DEPENDENCY_GATED` and by any
    catalog setting `detect.required`, so a catalog declaring coordinates that
    neither applies to is not an error; it was the state of every one of the 41
    catalogs shipping when this was written, and it is the state of 48 of
    today's 57. **This function is a SHAPE check, not the gate**: it refuses a
    coordinate written in the wrong form for all 57 and compares none of them,
    so citing it as the consumer of `detect.coordinates` would satisfy
    GUIDELINES §5.3 falsely. The consumer is `dependencies.py`'s
    `unmet_dependency`.
    """
    detect = raw.get("detect", {})
    if not isinstance(detect, dict):
        raise CatalogError(
            f"loading catalog {path}: `detect` must be a mapping with `coordinates` "
            f"— got {detect!r} (D02 §1)"
        )
    declared = detect.get("coordinates", [])
    # A distribution name is a Python build's coordinate only where the catalog's rule was read
    # out of that distribution (`measured[].artifact`): a JVM catalog's group-less
    # `spring-boot-starter-web` is shaped like one and is still the missing-group typo.
    measured = raw.get("measured")
    distributions = {
        str(row.get("artifact"))
        for row in (measured if isinstance(measured, list) else [])
        if isinstance(row, dict)
    }
    valid = isinstance(declared, list) and all(
        isinstance(entry, str)
        and (
            entry.count(":") == 1
            or (_DISTRIBUTION_NAME.fullmatch(entry) is not None and entry in distributions)
        )
        for entry in declared
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {path}: `detect.coordinates` must be a list of "
            f"`groupId:artifactId` coordinates, or PEP 503 distribution names the catalog's "
            f"`measured` rows read its rule from — got {declared!r} (D02 §1)"
        )
    return tuple(declared)


def detect_superseded_by(raw: dict[str, Any], path: Path) -> tuple[str, ...]:
    """`detect.superseded_by` — `detect.coordinates`' negative twin
    (`Catalog.detect_superseded_by`, B/C Task 10 fix round 1): the coordinates
    whose presence in the module's build means another catalog is the real
    implementation of this catalog's rule.

    Refused unless the catalog also declares `detect.coordinates` — a catalog
    that YIELDS to something must say what it is FOR, the same reason
    `detect.satisfied_by` is refused without `detect.required`. Shape-checked
    the same way `coordinates_of` is: a `groupId:artifactId` written wrong
    matches nothing while looking exactly like a real coordinate.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return ()
    declared = detect.get("superseded_by")
    if declared is None:
        return ()
    valid = isinstance(declared, list) and all(
        isinstance(entry, str) and entry.count(":") == 1 for entry in declared
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {path}: `detect.superseded_by` must be a list of "
            f"`groupId:artifactId` coordinates — got {declared!r}"
        )
    if not detect.get("coordinates"):
        raise CatalogError(
            f"loading catalog {path}: `detect.superseded_by` without `detect.coordinates` "
            f"names what this catalog yields to without saying what it is FOR"
        )
    return tuple(declared)
