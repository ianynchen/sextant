"""Reads the media types one endpoint column holds."""

import json


def mime_list(column: object) -> list[str]:
    """The MIME strings one media column holds.

    The column is a JSON array of strings, or NULL (D01 §3): every writer of
    it goes through `to_json`/`json.dumps`, so the array is a contract rather
    than a hope. NULL is the only absence this reads — a column holding text
    that is not JSON raises `JSONDecodeError` out of this pass, and a column
    holding a JSON scalar returns no MIME strings. Neither is handled,
    deliberately: both mean a writer broke the column's contract, which is a
    defect to see rather than an emptiness to absorb."""
    if column is None:
        return []
    parsed = json.loads(str(column))
    return [str(entry) for entry in parsed] if isinstance(parsed, list) else []
