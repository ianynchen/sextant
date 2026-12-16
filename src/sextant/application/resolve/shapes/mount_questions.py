"""Writes the open-question rows of unread prefixes."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.shapes.mount_places import Prefix

# The `open_questions` kind that says why a row's path holds it (`resolve/base/open_questions.py`
# owns the closed set).
MOUNT_PREFIX = "mount_prefix"


def file_unread_prefix(
    unread: dict[tuple[str, str | None, str], dict[str, Any]],
    *,
    protocol: str,
    method: str | None,
    method_kind: str | None,
    path: str,
    path_kind: str | None,
    prefix: Prefix,
    caller: str,
) -> None:
    """Notes why a row's path holds `<prefix>` (`mount_prefix`, D01), one candidate per
    unread mount, against the row's identity; written by `unread_prefix_rows`."""
    row = unread.setdefault(
        (protocol, method, path),
        {"method_kind": method_kind, "path_kind": path_kind, "candidates": []},
    )
    for entry in prefix.unread:
        candidate = {
            "mount": entry.mount,
            "mount_ordinal": entry.mount_ordinal,
            "at": entry.at,
            "at_ordinal": entry.at_ordinal,
            "argument": entry.argument,
            "read": entry.read,
            "caller": caller,
        }
        if candidate not in row["candidates"]:
            row["candidates"].append(candidate)


def unread_prefix_rows(
    unread: Mapping[tuple[str, str | None, str], dict[str, Any]],
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The `open_questions` rows of the unread prefixes, for the rows the run kept, in a
    stable order."""
    kept = {(row["protocol"], row["method"], row["path"]) for row in rows}
    found = []
    for key in sorted(unread, key=lambda k: (k[0], k[1] or "", k[2])):
        if key not in kept:
            continue
        candidates = sorted(unread[key]["candidates"], key=lambda c: json.dumps(c, sort_keys=True))
        found.append(
            {
                "protocol": key[0],
                "method": key[1],
                "path": key[2],
                "method_kind": unread[key]["method_kind"],
                "path_kind": unread[key]["path_kind"],
                "question": MOUNT_PREFIX,
                "candidates": json.dumps(candidates, sort_keys=True, separators=(",", ":")),
                "evidence": "; and ".join(sorted({str(c["mount"]) for c in candidates})),
            }
        )
    return found
