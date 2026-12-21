"""JSON texts read together, so that equal parts of them are one object."""

import json
from collections.abc import Iterable
from typing import Any


def decoded(texts: Iterable[str]) -> dict[str, Any]:
    """Each text's value. `json` shares equal keys within one call alone, so all are read in
    one: Home Assistant's call arguments repeat eight keys 440,000 times, 178MB of its
    resolve (measured 2026-12-21). The values are shared too: read, never written into."""
    distinct = list(dict.fromkeys(texts))
    return dict(zip(distinct, json.loads(f"[{','.join(distinct)}]")))
