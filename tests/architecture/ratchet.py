"""The size ratchet `test_file_size.py` and `test_function_size.py` share: a measure over a limit
is listed with its size, may shrink and never grow, and leaves the list once it is under.

The measure is `scripts/code_lines.py`, the one the structure refactor's measurements used.
`scripts/` carries no package `__init__.py` and sits outside `pythonpath`, so it is loaded from
its file path.
"""

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("code_lines", REPO / "scripts" / "code_lines.py")
assert _spec is not None and _spec.loader is not None
code_lines = importlib.util.module_from_spec(_spec)
sys.modules["code_lines"] = code_lines
_spec.loader.exec_module(code_lines)


def ratchet(
    sizes: dict[str, int], listed: dict[str, int], limit: int, upper: float = float("inf")
) -> list[str]:
    """What breaks the ratchet for one band (`limit` < size <= `upper`): a size in the band
    that is not listed, a listed size that grew, and a listed entry now at or under `limit`."""
    found = [
        f"{name}: {size} code lines, over {limit}, and not listed"
        for name, size in sorted(sizes.items())
        if limit < size <= upper and name not in listed
    ]
    for name, most in sorted(listed.items()):
        size = sizes.get(name, 0)
        if size <= limit:
            found.append(f"{name}: {size} code lines, at most {limit}: remove it from the list")
        elif size > most:
            found.append(f"{name}: {size} code lines, grew from {most}")
    return found
