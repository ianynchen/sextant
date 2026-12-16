"""A path of `application/resolve/` written as text names a file that is there.

A comment, a document, a guard or a test names a module by its path, and no import fails when
the module moves: the reader is sent to nothing, and a check that reads the file by its path can
pass with nothing to read. Plans, research notes and the issue register are records and keep the
paths of their day.
"""

import re
import subprocess

from ratchet import REPO

_PATH = re.compile(r"\bresolve/([a-z_0-9/]+\.py)\b")
_RECORDS = ("docs/superpowers/", "docs/research/", "docs/open-issues.md", "CHANGELOG.md")
# Files a test plants, which are in no checkout.
_PLANTED = {"engines/zz.py", "one.py", "two.py", "one_more.py", "base/one.py", "shapes/one.py"}


def test_every_path_of_resolve_written_as_text_exists():
    tracked = subprocess.run(
        ["git", "ls-files", "*.py", "*.md", "*.toml", "*.yml", "*.sql", "*.sh"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    resolve = REPO / "src" / "sextant" / "application" / "resolve"

    gone = [
        f"{name}:{number}: resolve/{path}"
        for name in tracked
        if not name.startswith(_RECORDS) and (REPO / name).is_file()
        for number, line in enumerate((REPO / name).read_text("utf-8").splitlines(), 1)
        for path in _PATH.findall(line)
        if path not in _PLANTED and not (resolve / path).is_file()
    ]

    assert gone == []
