"""`LibraryFiles` finds where a library module's file comes from.

The scanned module's libraries are read from the `site-packages` folder the detector reports
for each (`ScanRequest.dependency_archives`: the project's installed environment, else Sextant's
own copy of the library, `sextant_libraries`), and from the pinned typeshed copy Sextant ships
(`resources/typeshed`), with the type packages it ships beside it (`resources/stubs`).

- **Which libraries:** each distribution the detector reports, found by its
  `*.dist-info/RECORD`; and the standard library, from typeshed's `stdlib`
  (its `VERSIONS` file says which modules the environment's Python has). A declared
  library that is neither installed nor in the copy has no symbols, so a name imported from it
  stays as the import line writes it (the detector says it is not installed). A library of the
  copy says no version in its symbols: the project's is not known. Its `origin` names the copy's.
- **Which files:** the source file, and beside it the type file (`Source.types`) that states
  its types: of a stub package the environment holds (`django-stubs`), else, for a distribution
  that ships no types (no `py.typed` marker), of the stub package Sextant ships for it
  (`requests`, `django`), else the library's own (`.pyi`). A module with a type file alone (the standard
  library, a compiled module) is read from that file.
"""

import hashlib
import posixpath
import re
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.domain.symbols import NOT_APPLICABLE, without_type_marker
from sextant.ingress.extract.python.name_sources import Target

# What the origin of a library read from Sextant's own copy says after its version.
_COPIED = ", Sextant's copy"
_TYPED_MARKER = "py.typed"
_STUB_METADATA = "METADATA.toml"
_SOURCE_SUFFIXES = (".py", ".pyi")
_TYPE_SUFFIXES = (".pyi",)
# The folder of a stub package for the import name `x` (PEP 561).
_STUB_FOLDER = "-stubs"
# One line of typeshed's `stdlib/VERSIONS`: `module: 3.7-` or `module: 3.0-3.11`.
_VERSIONS_LINE = re.compile(r"\s*([\w.]+)\s*:\s*(\d+\.\d+)\s*-\s*(\d+\.\d+)?")


@dataclass(frozen=True)
class Provider:
    """Where the files of one top-level import name come from, and what their facts
    record: the folder import paths are relative to, the `origin`, and the package and
    version that prefix their symbols and name their headers."""

    root: Path
    origin: str
    package: str
    version: str
    # The folder that holds the import name, where it is not of that name (`django-stubs`).
    folder: str | None = None


@dataclass(frozen=True)
class Source:
    module: str
    path: Path
    is_package: bool
    provider: Provider
    # The type file that states this source's types; None where there is none beside it.
    types: "Source | None" = None


class LibraryFiles:
    """Where the library modules of one scan (one environment) are read from, each found
    once."""

    def __init__(
        self,
        archives: Sequence[LibraryRoot],
        typeshed: Path,
        environment: Path | None,
        stubs: Path | None = None,
    ) -> None:
        self._typeshed = typeshed
        self._commit = (typeshed / "COMMIT").read_text(encoding="utf-8").strip()
        self._site = _site_packages(environment) or next(
            (library.archive for library in archives if not library.copied), None
        )
        self.python = _python_version(environment, self._site)
        # Its whole `sys.version_info` where the environment states it (task 4e review).
        self.release = _python_release(environment, self._site)
        self.stdlib = _stdlib_versions(typeshed / "stdlib" / "VERSIONS")
        self._beside = [] if stubs is None else _packages(stubs)
        self._stubs = {
            _normalize(folder.name): folder
            for folder in [*_packages(typeshed / "stubs"), *self._beside]
        }
        self._installed: dict[str, LibraryRoot] = {}
        self._copied: dict[str, Provider] = {}
        self._libraries = frozenset(archives)
        for library in archives:
            for top in top_level_names(library):
                if library.copied:
                    self._copied.setdefault(top, _provided(library))
                else:
                    self._installed.setdefault(top, library)
        self.declared = frozenset(self._installed) | frozenset(self._copied)
        # Every other distribution of the environment, by import name: read only where a
        # re-export of a declared one leads, and listed on first need.
        self._others: dict[str, LibraryRoot] | None = None
        self._providers: dict[str, Provider | None] = {}
        self._type_providers: dict[tuple[str, Provider], list[Provider]] = {}
        self._sources: dict[str, Source | None] = {}
        # The file names, and the folder names, in each folder a module was looked for in, read
        # once.
        self._listings: dict[tuple[Path, bool], frozenset[str]] = {}

    @property
    def identity(self) -> str:
        """What the header read reads: the declared distributions and their versions, the
        environment's Python, the typeshed commit and each type package beside it, one per
        line."""
        lines = [f"typeshed {self._commit}", f"python {self.python[0]}.{self.python[1]}"]
        lines += [f"types {_stub_origin(folder, self._commit)}" for folder in self._beside]
        lines += sorted(
            {
                f"{library.coordinate} {library.version}{_COPIED if library.copied else ''}"
                for library in self._libraries
            }
        )
        return "\n".join(lines)

    @property
    def fingerprint(self) -> str:
        """Everything a library answer of this scan can be read from, as one digest, for a
        later scan to compare (OI-325): `identity`'s lines, each declared distribution's
        folder, and every distribution of the environment, and of the copy where it is read, by its `*.dist-info` folder
        and the bytes of its `RECORD`, which lists each installed file with its hash. All of
        them, not only the declared ones: a re-export leads into any installed distribution
        (`_other_distributions`)."""
        digest = hashlib.sha256(self.identity.encode())
        digest.update(f"\npython release {self.release}".encode())
        for library in sorted(self._libraries, key=lambda one: one.coordinate):
            digest.update(f"\n{library.coordinate} {library.archive}".encode())
        sites = {library.archive for library in self._libraries if library.copied}
        sites |= {self._site} if self._site else set()
        for info in sorted(info for site in sites for info in site.glob("*.dist-info")):
            digest.update(f"\n{info.name}\n".encode())
            try:
                digest.update((info / "RECORD").read_bytes())
            except OSError:
                digest.update(b"no RECORD")
        return "sha256:" + digest.hexdigest()

    def target_of(self, symbol: str) -> Target | None:
        """The module or class a type symbol of a library names."""
        path = without_type_marker(symbol)
        if self.source(path) is not None:
            return Target(path)
        module, _, member = path.rpartition("/")
        if module and self.source(module) is not None:
            return Target(module, member.replace("$", "."))
        return None

    def source(self, module: str) -> Source | None:
        if module in self._sources:
            return self._sources[module]
        top = module.partition("/")[0]
        found = None
        provider = self.provider(top) if module else None
        if provider is not None and self._available(module, provider):
            found = self._read_from(module, provider)
        if found is None and top in self._copied and self._copied[top] != provider:
            # A folder libraries share (`google/`): installed for one, in the copy for another.
            found = self._read_from(module, self._copied[top])
        self._sources[module] = found
        return found

    def _read_from(self, module: str, provider: Provider) -> Source | None:
        found = self._file(module, provider, _SOURCE_SUFFIXES)
        types = next(
            (
                one
                for typing in self._typed_by(module.partition("/")[0], provider)
                if (one := self._file(module, typing, _TYPE_SUFFIXES)) is not None
            ),
            None,
        )
        if found is None or types is None or found.path.suffix in _TYPE_SUFFIXES:
            return types or found
        return replace(found, types=types)

    def _file(self, module: str, provider: Provider, suffixes: tuple[str, ...]) -> Source | None:
        base = provider.root / module
        if provider.folder is not None:
            base = provider.root / provider.folder / module.partition("/")[2]
        candidates = [(base.with_name(base.name + suffix), False) for suffix in suffixes]
        candidates += [(base / f"__init__{suffix}", True) for suffix in suffixes]
        for path, is_package in candidates:
            if self._is_file(path):
                return Source(module, path, is_package, provider)
        return None

    def _is_file(self, path: Path) -> bool:
        """Whether `path` is a file, its name and its folder's name matched exactly: on a
        file system that ignores case (macOS), `Child.py` must not find `child.py`, and
        `slack_bolt/App/__init__.py` must not find the package `slack_bolt/app` (a fix U5 kept)."""
        folder = path.parent
        return path.name in self._names(folder, files=True) and folder.name in self._names(
            folder.parent, files=False
        )

    def _names(self, folder: Path, *, files: bool) -> frozenset[str]:
        """The names of `folder`'s files, or of its folders, as the file system spells them."""
        if (folder, files) not in self._listings:
            try:
                self._listings[(folder, files)] = frozenset(
                    entry.name
                    for entry in folder.iterdir()
                    if (entry.is_file() if files else entry.is_dir())
                )
            except OSError:
                self._listings[(folder, files)] = frozenset()
        return self._listings[(folder, files)]

    def _available(self, module: str, provider: Provider) -> bool:
        """Whether the environment's Python has a standard library module (typeshed's
        `VERSIONS`); every other library module is there when its file is."""
        if provider.package != NOT_APPLICABLE:
            return True
        dotted = module.replace("/", ".")
        while dotted:
            if dotted in self.stdlib:
                low, high = self.stdlib[dotted]
                return low <= self.python and (high is None or self.python <= high)
            dotted = dotted.rpartition(".")[0]
        return False

    def provider(self, top: str) -> Provider | None:
        if top in self._providers:
            return self._providers[top]
        provider = None
        if top in self.stdlib:
            version = f"{self.python[0]}.{self.python[1]}"
            provider = Provider(
                self._typeshed / "stdlib",
                f"typeshed@{self._commit}/stdlib@{version}",
                NOT_APPLICABLE,
                NOT_APPLICABLE,
            )
        elif top in self._installed:
            provider = _provided(self._installed[top])
        elif (other := self._other_distributions().get(top)) is not None:
            provider = _provided(other)
        elif top in self._copied:
            provider = self._copied[top]
        else:
            provider = self._named_beside(top)
        self._providers[top] = provider
        return provider

    def _named_beside(self, top: str) -> Provider | None:
        """The provider of a name that only a type package Sextant ships defines (`types_x`, which
        its types of `x` import), where the library it types is installed."""
        self._providers[top] = None  # Two packages that define each other's name end here.
        for stub in self._beside:
            if _covers(stub, top) and (typed := self.provider(stub.name)) is not None:
                return replace(typed, root=stub, origin=_stub_origin(stub, self._commit))
        return None

    def _typed_by(self, top: str, provider: Provider) -> list[Provider]:
        """Where the type files of the import name `top` come from, the first first."""
        if provider.package == NOT_APPLICABLE:
            return []
        if (top, provider) in self._type_providers:
            return self._type_providers[top, provider]
        found: list[Provider] = []
        folder = top + _STUB_FOLDER
        if folder in self._names(provider.root, files=False):
            origin = _distribution_of(provider.root, folder) or folder
            found.append(replace(provider, origin=origin, folder=folder))
        stub = self._stubs.get(_normalize(provider.package))
        typed = (provider.root / top / _TYPED_MARKER).is_file()
        if stub is not None and not typed and _covers(stub, top):
            found.append(
                replace(
                    provider,
                    root=stub,
                    origin=_stub_origin(stub, self._commit),
                )
            )
        # Type files with no `py.typed` beside them are not the library's types (PEP 561): read
        # where nothing else states a module's.
        found.append(provider)
        self._type_providers[top, provider] = found
        return found

    def _other_distributions(self) -> dict[str, LibraryRoot]:
        """Every distribution of the environment the module does not declare, by import
        name, from each `*.dist-info` (`METADATA`'s name and version, `RECORD`'s files)."""
        if self._others is None:
            self._others = {}
            for info in sorted(self._site.glob("*.dist-info")) if self._site else []:
                name, version = _name_and_version(info)
                if name is None or version is None:
                    continue
                library = LibraryRoot(coordinate=name, version=version, archive=info.parent)
                for top in top_level_names(library):
                    if top not in self._installed:
                        self._others.setdefault(top, library)
        return self._others


def _provided(library: LibraryRoot) -> Provider:
    if library.copied:
        # Which version the project uses is not known: its symbols name none.
        origin = f"{library.coordinate}@{library.version}{_COPIED}"
        return Provider(library.archive, origin, library.coordinate, NOT_APPLICABLE)
    return Provider(library.archive, library.coordinate, library.coordinate, library.version)


def _distribution_of(site: Path, folder: str) -> str | None:
    """`name@version` of the distribution whose `RECORD` lists files of `folder`."""
    for info in sorted(site.glob("*.dist-info")):
        try:
            record = (info / "RECORD").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if record.startswith(folder + "/") or f"\n{folder}/" in record:
            name, version = _name_and_version(info)
            return f"{name}@{version}"
    return None


def _normalize(name: str) -> str:
    """PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _site_packages(environment: Path | None) -> Path | None:
    if environment is None:
        return None
    found = sorted((environment / "lib").glob("python*/site-packages"))
    return found[0] if found else None


def _python_version(environment: Path | None, site: Path | None) -> tuple[int, int]:
    """The environment's Python: `pyvenv.cfg`'s `version_info` (uv) or `version` (venv),
    else its `lib/python3.12/site-packages` path; the running one where there is no
    environment."""
    config = environment / "pyvenv.cfg" if environment is not None else None
    if config is not None and config.is_file():
        for line in config.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            found = re.match(r"\s*(\d+)\.(\d+)", value)
            if key.strip() in ("version_info", "version") and found is not None:
                return int(found.group(1)), int(found.group(2))
    if site is not None:
        found = re.fullmatch(r"python(\d+)\.(\d+)t?", site.parent.name)
        if found is not None:
            return int(found.group(1)), int(found.group(2))
    return sys.version_info.major, sys.version_info.minor


# `version_info = 3.12.4` (uv) or `version = 3.13.0rc2` (venv), as `pyvenv.cfg` writes it.
_RELEASE = re.compile(r"\s*(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?\s*$")
_LEVELS = {"a": "alpha", "b": "beta", "rc": "candidate"}


def _python_release(environment: Path | None, site: Path | None) -> tuple[int | str, ...] | None:
    """The environment's Python as its whole `sys.version_info` (`(3, 12, 4, "final", 0)`),
    where `_python_version` reads it from a statement of the full version: `pyvenv.cfg`'s,
    or the running Python's where there is no environment. None where only the minor
    version is known (a `pyvenv.cfg` without it, or the `site-packages` path)."""
    config = environment / "pyvenv.cfg" if environment is not None else None
    if config is not None and config.is_file():
        for line in config.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() not in ("version_info", "version"):
                continue
            found = _RELEASE.match(value)
            if found is None:
                return None
            major, minor, micro, level, serial = found.groups()
            return (
                int(major),
                int(minor),
                int(micro),
                _LEVELS[level] if level else "final",
                int(serial) if serial else 0,
            )
    if site is not None and re.fullmatch(r"python(\d+)\.(\d+)t?", site.parent.name):
        return None
    if config is not None and config.is_file():
        return None
    return tuple(sys.version_info)


def _stdlib_versions(path: Path) -> dict[str, tuple[tuple[int, int], tuple[int, int] | None]]:
    """typeshed's `VERSIONS`: each standard library module, the first Python that has it
    and the last, where it was removed."""
    found: dict[str, tuple[tuple[int, int], tuple[int, int] | None]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        # A comment line, or a blank one, does not match.
        written = _VERSIONS_LINE.match(line)
        if written is not None:
            module, low, high = written.groups()
            found[module] = (_version(low), _version(high) if high else None)
    return found


def _version(text: str) -> tuple[int, int]:
    major, _, minor = text.strip().partition(".")
    return int(major), int(minor)


def record_files(library: LibraryRoot) -> list[str] | None:
    """The `.py` files a distribution's `RECORD` lists, relative to its `site-packages`
    folder and sorted: exactly its own files, so a namespace folder another distribution
    shares (`google/`) gives none of the other's. None where the distribution has no
    `RECORD`, or one that cannot be read: its files are then not known."""
    coordinate = _normalize(library.coordinate)
    for info in sorted(library.archive.glob("*.dist-info")):
        if _normalize(info.name.removesuffix(".dist-info").rpartition("-")[0]) != coordinate:
            continue
        try:
            lines = (info / "RECORD").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return None
        files: set[str] = set()
        for line in lines:
            written = posixpath.normpath(line.partition(",")[0])
            # A script installed outside `site-packages` (`../../bin/x`) is not a module.
            if written.endswith(".py") and not written.startswith(("..", "/")):
                files.add(written)
        return sorted(files)
    return None


def top_level_names(library: LibraryRoot) -> list[str]:
    """The import names a distribution installs, from its `RECORD`: the first part of
    each `.py`, `.pyi` or package path it lists."""
    coordinate = _normalize(library.coordinate)
    for info in sorted(library.archive.glob("*.dist-info")):
        if _normalize(info.name.removesuffix(".dist-info").rpartition("-")[0]) != coordinate:
            continue
        record = info / "RECORD"
        if not record.is_file():
            return []
        names: set[str] = set()
        for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
            path = line.partition(",")[0]
            top, separator, _ = path.partition("/")
            if top.endswith(".dist-info") or top.startswith((".", "__pycache__")):
                continue
            if separator or path.endswith(_SOURCE_SUFFIXES):
                names.add(top.removesuffix(".pyi").removesuffix(".py"))
        return sorted(name for name in names if name.isidentifier())
    return []


def _name_and_version(info: Path) -> tuple[str | None, str | None]:
    """`Name` (PEP 503) and `Version` from a `*.dist-info/METADATA`."""
    headers: dict[str, str] = {}
    metadata = info / "METADATA"
    if metadata.is_file():
        for line in metadata.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                break
            key, _, value = line.partition(":")
            if key in ("Name", "Version") and key not in headers:
                headers[key] = value.strip()
    name = headers.get("Name")
    return (_normalize(name) if name else None), headers.get("Version")


def _covers(stub: Path, top: str) -> bool:
    return (stub / top).is_dir() or (stub / f"{top}.pyi").is_file()


def _packages(folder: Path) -> list[Path]:
    """The stub packages of `folder`, each named for the distribution it types."""
    return [one for one in sorted(folder.iterdir()) if (one / _STUB_METADATA).is_file()]


def _stub_origin(stub: Path, commit: str) -> str:
    """Where a stub package Sextant ships comes from, by its `METADATA.toml`: typeshed at
    `commit`, or the `distribution` it names."""
    with (stub / _STUB_METADATA).open("rb") as handle:
        metadata = tomllib.load(handle)
    version = metadata.get("version", NOT_APPLICABLE)
    distribution = metadata.get("distribution")
    return (
        f"typeshed@{commit}/{stub.name}@{version}"
        if distribution is None
        else f"{distribution}@{version}"
    )
