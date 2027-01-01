"""What a module's import lines say of the libraries it uses (spec 2027-01-01 §5a).

A project file can leave a library out: what runs the module supplies it, as a server supplies a
Maven `provided` jar. The import line is then the evidence that the module uses it.
"""

import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.ingress.extract.python.import_roots import absolute_imports, module_path
from sextant.ingress.extract.python.library_files import record_files


def imported_libraries(
    files: Sequence[Path], import_roots: Sequence[Path], libraries: Iterable[LibraryRoot]
) -> dict[str, tuple[Path, int]]:
    """Each of `libraries` that one of a module's `files` imports, with the first file and line.

    An import names a library where a FILE of the library has that name: a folder that libraries
    share (`google/`) is no library's. A name at one of `import_roots` is the module's own."""
    held: dict[str, str] = {}
    for library in libraries:
        for file in record_files(library) or ():
            held.setdefault(module_path(file)[0].replace("/", "."), library.coordinate)
    own = {
        file.relative_to(root).parts[0].removesuffix(".py")
        for file in files
        for root in import_roots
        if file.is_relative_to(root)
    }
    held = {
        dotted: coordinate
        for dotted, coordinate in held.items()
        if dotted and dotted.partition(".")[0] not in own
    }
    found: dict[str, tuple[Path, int]] = {}
    if not held:
        return found
    # Only a file with an import line that holds a library's first name is parsed (GUIDELINES §8.7).
    tops = sorted({dotted.partition(".")[0].encode() for dotted in held})
    names = re.compile(
        rb"^[^#\n]*\b(?:from|import)\b[^#\n]*\b(?:%b)\b" % b"|".join(map(re.escape, tops)),
        re.MULTILINE,
    ).search
    for path in files:
        try:
            content = path.read_bytes()
        except OSError:
            # The scan says so.
            continue
        if not names(content):
            continue
        for dotted, line in absolute_imports(path, content):
            while dotted and dotted not in held:
                dotted = dotted.rpartition(".")[0]
            if dotted:
                found.setdefault(held[dotted], (path, line))
    return found
