"""Move modules of `application/resolve/` into one of its packages, with every reference.

    python scripts/move_modules.py --to PACKAGE MODULE...

Each module is moved with `git mv`, and each reference to it in a tracked file is rewritten:
the dotted name (an import, a monkeypatch target), `from sextant.application.resolve import
<module>`, the path (`resolve/<module>.py`), and the path in parts (`"resolve" / "<module>.py"`).
Plans, research notes and the change log keep the paths of their day. Run `ruff check --select I
--fix` and `ruff format` after it: the new names sort elsewhere.
"""

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path

_RESOLVE = "src/sextant/application/resolve"
_HISTORY = ("docs/superpowers/", "docs/research/", "CHANGELOG.md")
_TEXT = ("*.py", "*.md", "*.toml", "*.yml", "*.sql", "*.sh", "*.java")
_FROM_RESOLVE = re.compile(
    r"^(?P<indent> *)from sextant\.application\.resolve import "
    r"(?:\((?P<many>[^)]*)\)|(?P<few>[^\n(]+))\n",
    re.MULTILINE,
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def move(repo: Path, package: str, moved: list[str]) -> Counter[str]:
    """Moves each module of `moved` and rewrites the references; the count of each form."""
    for module in moved:
        _git(repo, "mv", f"{_RESOLVE}/{module}.py", f"{_RESOLVE}/{package}/{module}.py")
    counts: Counter[str] = Counter()
    for name in _git(repo, "ls-files", *_TEXT).splitlines():
        if name.startswith(_HISTORY):
            continue
        path = repo / name
        old = path.read_text(encoding="utf-8")
        new = _rewritten(old, package, moved, counts)
        if new != old:
            path.write_text(new, encoding="utf-8")
    return counts


def _rewritten(text: str, package: str, moved: list[str], counts: Counter[str]) -> str:
    names = "|".join(map(re.escape, moved))
    for form, pattern, new in (
        ("dotted", rf"(\bsextant\.application\.resolve)\.({names})\b", rf"\1.{package}.\2"),
        ("path", rf"\bresolve/({names})\.py\b", rf"resolve/{package}/\1.py"),
        ("parts", rf'"resolve" / "({names})\.py"', rf'"resolve" / "{package}" / "\1.py"'),
    ):
        text, count = re.subn(pattern, new, text)
        counts[form] += count

    def split(found: re.Match[str]) -> str:
        taken = [one.strip() for one in (found["many"] or found["few"]).split(",") if one.strip()]
        gone = [one for one in taken if one.split(" as ")[0] in moved]
        if not gone:
            return found[0]
        counts["from"] += len(gone)
        lines = []
        if kept := [one for one in taken if one not in gone]:
            lines.append(f"from sextant.application.resolve import {', '.join(kept)}")
        lines.append(f"from sextant.application.resolve.{package} import {', '.join(gone)}")
        return "".join(f"{found['indent']}{line}\n" for line in lines)

    return _FROM_RESOLVE.sub(split, text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--to", required=True, metavar="PACKAGE")
    parser.add_argument("modules", nargs="+")
    asked = parser.parse_args()
    print(dict(move(Path(__file__).resolve().parents[1], asked.to, asked.modules)))
