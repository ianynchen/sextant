"""Makes `src/sextant_libraries`, the copy of the libraries Sextant reads where a scanned
project declares one and does not have it installed (spec 2026-12-31).

Usage, from the repository root (needs `uv`):

    uv pip compile --no-deps --generate-hashes --no-header --python-version 3.12 \
        src/sextant_libraries/libraries.in -o src/sextant_libraries/libraries.txt
    python scripts/copy_libraries.py

`libraries.in` names the libraries and `libraries.txt` their versions and wheel hashes. The
copy is laid out as a `site-packages` folder. Nothing in it is ever imported or run.
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

COPY = Path(__file__).resolve().parents[1] / "src" / "sextant_libraries"
_KEPT = re.compile(r"\.pyi?$|(^|/)py\.typed$|\.dist-info/(METADATA$|.*(LICEN[CS]E|COPYING|NOTICE))")
# Nothing a scanned project calls: tests, translations, and code a protobuf compiler made.
_LEFT_OUT = re.compile(r"(^|/)(tests|locale)/|_(test|pb2|pb2_grpc)\.pyi?$")


def _files(info: Path) -> list[str]:
    """The files the copy keeps of one distribution, from its `RECORD`."""
    record = (info / "RECORD").read_text(encoding="utf-8").splitlines()
    written = [line.partition(",")[0].strip('"') for line in record]
    return sorted(
        file
        for file in written
        if not file.startswith("..") and _KEPT.search(file) and not _LEFT_OUT.search(file)
    )


def main() -> None:
    for entry in COPY.iterdir():
        if entry.is_dir():
            shutil.rmtree(entry)
    with tempfile.TemporaryDirectory() as made:
        site = Path(made)
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--no-deps", "--require-hashes"]
            + ["--only-binary", ":all:", "--python-version", "3.12", "--target", str(site)]
            + ["--requirement", str(COPY / "libraries.txt")],
            check=True,
        )
        for info in sorted(site.glob("*.dist-info")):
            kept = _files(info)
            for file in kept:
                (COPY / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(site / file, COPY / file)
            listed = "".join(f"{file},,\n" for file in kept)
            (COPY / info.name / "RECORD").write_text(listed, encoding="utf-8")


if __name__ == "__main__":
    main()
