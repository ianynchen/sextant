"""`PythonDetector` models the Python modules a repository holds.

It is the sibling of `MavenDetector` and `GradleDetector` for Python build files (Python
design §3e). `python_build_files.py` reads what one folder's build files declare;
`python_environments.py` finds the environment a module's libraries are installed in.

**What it reads.** Build files (M02): `pyproject.toml` and `Pipfile` with
`tomllib`, `setup.cfg` with `configparser`, `requirements*.txt` as lines, and the
`METADATA` file of each installed distribution. It never imports or runs
scanned code. A `setup.py` is a program, so only its NAME is evidence. A `.py` file is read
for two things: its import lines, which say the module uses a library that no build file
declares (`python_imports.py`, spec 2027-01-01), and a plain text search for a `sys.path`
change, in the files beside a build file, whose result is a note.

**Where it looks.** Python build files can be at any depth, so the whole tree is
walked once. Dependency folders (`node_modules`), version control (`.git`), Sextant's
own results (`.sextant`) and every virtual environment (any folder that holds
`pyvenv.cfg`) are not entered. Nor is another checkout: a folder below the given root
that holds `.git`, a folder (a clone, a submodule) or a file (a git worktree). It is
noted, not analysed. The given root is always read.

**What is a module (§3e).**
- A `pyproject.toml` with `[project]`, `[tool.poetry]`, `[build-system]` or
  `[dependency-groups]` (PEP 735; amended 2026-11-23, approved by the user: bookwyrm holds
  only that and tool settings), or a `setup.cfg` with `[metadata]`, marks a module wherever
  it is. A file that holds only tool settings (CTFd's `[nosetests]`) marks nothing.
- A uv workspace root (`[tool.uv.workspace]`) is a module only when it also marks one
  and has Python files of its own, outside its members.
- A `requirements*.txt` or a `Pipfile` marks a module only when its folder holds Python
  code of its own: code that is not inside a module below it. A list with no code of its
  own (a lint or test list at the root) marks nothing and is a note. A module above it
  does not matter: each service under a project is its own module.
- A `setup.py` marks a module only when no folder above it is already a module and it
  is not inside a package (no `__init__.py` beside it or above it). A `setup.py` that
  is dropped so leaves its folder to the next rule: the `requirements*.txt` beside it, if any.
- The Python files that are in no module are one module at the repository root, with no
  coordinates (spec 2027-01-01 §5d), where any of them is not test code. Each of their top
  folders is a note.
- A build file that cannot be read (not TOML, not UTF-8, a template with `{{ }}` in it)
  is a note, and its folder is not a module. Only the build file of the folder that was
  asked for is a refusal.
"""

import os
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pathspec

from sextant.application.ports.detector import (
    NO_BUILD_FILE,
    LibraryRoot,
    ModuleModel,
    NoModulesFound,
    RepositoryModel,
)
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.symbols import NOT_APPLICABLE
from sextant.ingress.detect.python_build_files import (
    PIPFILE,
    REQUIREMENTS,
    BuildFiles,
    UnreadableBuildFile,
    is_build_file,
)
from sextant.ingress.detect.python_environments import (
    ENVIRONMENT_MARKER,
    copied_libraries,
    environment_of,
    held_libraries,
    read_environment,
)
from sextant.ingress.detect.python_imports import imported_libraries
from sextant.ingress.detect.sextant_config import read_python_extract_libraries
from sextant.ingress.extract.python.library_files import record_files
from sextant.ingress.extract.python.pytest_collection import PytestCollection
from sextant.resources import libraries_dir

_PACKAGE_MARKER = "__init__.py"
# What makes a folder a checkout of its own: a `.git` folder (a clone, a submodule) or a
# `.git` file (a git worktree).
_CHECKOUT_MARKER = ".git"
_GITIGNORE = ".gitignore"

# Folders the walk does not enter. Every folder that holds `pyvenv.cfg` is skipped
# too, whatever its name.
_SKIPPED_FOLDERS = frozenset(
    {".git", "node_modules", ".sextant", "__pycache__", ".venv", ".tox", ".nox"}
)

_SYS_PATH_CHANGE = re.compile(r"\bsys\.path\.(?:insert|append)\(")

_LOOSE_FOLDER_NOTE = "python files in a folder with no project file: "
_LIST_ONLY_NOTE = "requirements with no python code of its own, not a module: "
_UNREADABLE_NOTE = "build file not read, so its folder is not a module: "
_OTHER_REPOSITORY_NOTE = "another repository, not analysed: "


def is_skipped_folder(parent: str, name: str) -> bool:
    """Whether the folder `name` under `parent` holds no code of a module: a tool cache,
    version control, installed packages, an environment (it holds `pyvenv.cfg`), or
    another checkout (`is_other_repository`). The detector and the scanner share this
    rule; the folder they are given is never one asked about."""
    folder = os.path.join(parent, name)
    return (
        name in _SKIPPED_FOLDERS
        or os.path.isfile(os.path.join(folder, ENVIRONMENT_MARKER))
        or is_other_repository(folder)
    )


def is_other_repository(folder: str) -> bool:
    """Whether `folder` is a checkout of its own: it holds `.git`, a folder (a clone, a
    submodule) or a file (a git worktree). Git's own boundary, so no folder name is
    listed."""
    return os.path.lexists(os.path.join(folder, _CHECKOUT_MARKER))


def _walk(root: Path, notes: list[str] | None = None) -> Iterator[tuple[Path, list[str]]]:
    """Every folder under `root` that the detector may read, with its file names, in
    sorted order. Skipped folders and environments are not entered, and neither is a
    path `.sextantignore` excludes (D04 §3) or a `.gitignore` file at or below `root`
    names: a git-ignored clone or worktree is not part of the project. `root` itself is
    always read. Each other checkout found is added to `notes`."""
    ignore = IgnoreRules.load(root)
    git: list[tuple[Path, pathspec.GitIgnoreSpec]] = []
    for current, folders, files in os.walk(root):
        here = Path(current)
        if _GITIGNORE in files:
            lines = (here / _GITIGNORE).read_text(encoding="utf-8", errors="replace")
            git.append((here, pathspec.GitIgnoreSpec.from_lines(lines.splitlines())))
        if notes is not None:
            notes.extend(
                f"{_OTHER_REPOSITORY_NOTE}{(here / folder).relative_to(root).as_posix()}"
                for folder in sorted(folders)
                if folder not in _SKIPPED_FOLDERS
                and is_other_repository(os.path.join(current, folder))
                and not _excluded(here / folder, root, ignore, git, folder=True)
            )
        folders[:] = sorted(
            folder
            for folder in folders
            if not is_skipped_folder(current, folder)
            and not _excluded(here / folder, root, ignore, git, folder=True)
        )
        yield here, sorted(name for name in files if not _excluded(here / name, root, ignore, git))


def _excluded(
    path: Path,
    root: Path,
    ignore: IgnoreRules,
    git: list[tuple[Path, "pathspec.GitIgnoreSpec"]],
    *,
    folder: bool = False,
) -> bool:
    suffix = "/" if folder else ""
    if ignore.matches(path.relative_to(root)):
        return True
    return any(
        spec.match_file(path.relative_to(base).as_posix() + suffix)
        for base, spec in git
        if path.is_relative_to(base)
    )


def _sys_path_notes(root: Path, folder: Path, files: list[str]) -> list[str]:
    """Each `sys.path.insert`/`append` in the `.py` files beside a build file, as text.
    The change is not followed (§3e); the note says where it is."""
    notes = []
    for name in files:
        if not name.endswith(".py"):
            continue
        text = (folder / name).read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if _SYS_PATH_CHANGE.search(line):
                relative = Path(os.path.relpath(folder / name, root)).as_posix()
                notes.append(f"{relative}:{number}: sys.path change, not followed: {line.strip()}")
    return notes


def _runtime_files(files: list[Path], import_roots: tuple[Path, ...], top: Path) -> list[Path]:
    """The `files` under an import root that are not test code, by the scanner's own rule."""
    found = []
    for root in import_roots:
        tests = PytestCollection.of(root, top)
        found += [file for file in files if file.is_relative_to(root) and not tests.holds(file)]
    return found


def _libraries_from_copy(
    declared: dict[str, frozenset[str]],
    installed: dict[str, str],
    copy: Path,
    files: list[Path],
    import_roots: tuple[Path, ...],
    top: Path,
) -> tuple[tuple[LibraryRoot, ...], list[str]]:
    """The libraries of Sextant's copy a module uses and has not installed, and a note for each
    one it asks for itself: it declares it, or `files` import it and something outside the
    repository supplies it (spec 2027-01-01 §5a)."""
    copied = copied_libraries(declared, installed, copy)
    known = {*declared, *installed, *(library.coordinate for library in copied)}
    others = [library for library in held_libraries(copy) if library.coordinate not in known]
    imported = imported_libraries(files, import_roots, others)
    if imported:
        asked = {**declared, **dict.fromkeys(imported, frozenset[str]())}
        copied = copied_libraries(asked, installed, copy)
    notes = []
    for library in copied:
        said = f"read from Sextant's copy of {library.version}"
        if library.coordinate in declared:
            notes.append(f"{library.coordinate} is not installed: {said}")
        elif library.coordinate in imported:
            file, line = imported[library.coordinate]
            where = f"{file.relative_to(top).as_posix()}:{line}"
            notes.append(
                f"{library.coordinate} is in no build file that was read, "
                f"but {where} imports it: {said}"
            )
    return copied, notes


def _with_the_rest(models: list[ModuleModel], others: tuple[Path, ...]) -> list[ModuleModel]:
    """The modules, the one of the files no project file claims told which folders are `others`',
    and never with the id of one of them."""
    ids = {model.module_id for model in models if model.kind != NO_BUILD_FILE}
    return [
        replace(
            model,
            other_modules=others,
            module_id=f"{model.module_id}@." if model.module_id in ids else model.module_id,
        )
        if model.kind == NO_BUILD_FILE
        else model
        for model in models
    ]


class PythonDetector:
    """Reads Python build files (Python design §3e). `accepts()` reads only file names,
    at any depth; `detect()` reads build files, installed `METADATA` and import lines.
    `allow_resolve` does nothing: nothing is ever downloaded. A library that is declared or
    imported and not installed is read from `copy`, Sextant's own (`resources.libraries_dir`)."""

    def __init__(self, copy: Path | None = None) -> None:
        self._copy = copy

    def accepts(self, path: Path) -> bool:
        return any(
            is_build_file(name) or name.endswith(".py")
            for _, files in _walk(path)
            for name in files
        )

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        notes: list[str] = []
        listing = dict(_walk(path, notes))
        has_python = {
            folder for folder, files in listing.items() if any(f.endswith(".py") for f in files)
        }
        build_files: dict[Path, BuildFiles] = {}
        for folder, files in listing.items():
            if not any(is_build_file(name) for name in files):
                continue
            try:
                build_files[folder] = BuildFiles(folder, files)
            except UnreadableBuildFile as unreadable:
                # The folder asked for must be read; a nested one is a note (a tool's
                # test data, a project template with `{{ }}` in it).
                if folder == path:
                    raise
                relative = Path(os.path.relpath(unreadable.path, path)).as_posix()
                notes.append(f"{_UNREADABLE_NOTE}{relative} ({unreadable.reason})")
        kinds = {folder: kind for folder, files in build_files.items() if (kind := files.kind())}
        workspaces = self._workspaces(build_files)

        # The strong kinds first, wherever they are; a workspace root keeps its place
        # only with Python files of its own.
        modules = {folder for folder, kind in kinds.items() if kind in ("pyproject", "setup_cfg")}
        # A `setup.py` that is dropped (below a module, inside a package) leaves the folder's
        # own requirements list, which is tested like any other list.
        for folder, kind in kinds.items():
            if (
                kind == "setup_py"
                and (
                    self._nearest(folder, modules) or self._inside_a_package(path, folder, listing)
                )
                and any(n == PIPFILE or REQUIREMENTS.fullmatch(n) for n in listing[folder])
            ):
                kinds[folder] = "requirements"
        for root in workspaces:
            if root in modules and not self._owns_code(root, modules, has_python):
                modules.discard(root)
        # Then each requirements list with code of its own. A list owns nothing that a
        # list below it owns, so all are added before any is tested.
        lists = {folder for folder, kind in kinds.items() if kind == "requirements"}
        modules |= lists
        for folder in sorted(lists):
            if not self._owns_code(folder, modules, has_python):
                modules.discard(folder)
                names = ", ".join(
                    Path(os.path.relpath(folder / name, path)).as_posix()
                    for name in listing[folder]
                    if name == PIPFILE or REQUIREMENTS.fullmatch(name)
                )
                notes.append(f"{_LIST_ONLY_NOTE}{names}")
        # Last, each `setup.py`, top down, only where no folder above it is a module.
        for folder in sorted(kinds, key=lambda f: (len(f.parts), f)):
            if kinds[folder] != "setup_py" or self._nearest(folder, modules):
                continue
            if self._inside_a_package(path, folder, listing):
                continue
            modules.add(folder)
        notes.extend(self._loose_folder_notes(path, modules, has_python))
        others: tuple[Path, ...] = ()
        if self._loose_code(path, modules, listing):
            others = tuple(sorted(modules))
            build_files.setdefault(path, BuildFiles(path, []))
            kinds[path] = NO_BUILD_FILE
            modules.add(path)
        if not modules:
            raise NoModulesFound(
                f"no Python module found in {path}: no project file marks one", notes
            )

        own_files: dict[Path, list[Path]] = {folder: [] for folder in modules}
        for folder in has_python:
            owner = self._nearest(folder, modules)
            if owner is not None:
                own_files[owner] += [folder / n for n in listing[folder] if n.endswith(".py")]
        models = []
        for folder in sorted(modules):
            model, module_notes = self._module_of(
                path,
                build_files[folder],
                kinds[folder],
                sorted(own_files[folder]),
                has_python,
                workspaces,
            )
            models.append(model)
            notes.extend(module_notes)
        models = _with_the_rest(models, others)
        for folder in sorted(modules):
            notes.extend(_sys_path_notes(path, folder, listing[folder]))
        return RepositoryModel(
            root=path,
            modules=tuple(models),
            notes=tuple(sorted(notes)),
            multi_module=len(models) > 1,
        )

    @staticmethod
    def _loose_code(root: Path, modules: set[Path], listing: dict[Path, list[str]]) -> bool:
        """Whether a Python file that is not test code is in no module."""
        loose = [
            folder / name
            for folder, names in listing.items()
            if PythonDetector._nearest(folder, modules) is None
            for name in names
            if name.endswith(".py")
        ]
        return bool(loose and _runtime_files(loose, (root,), root))

    @staticmethod
    def _owns_code(folder: Path, modules: set[Path], has_python: set[Path]) -> bool:
        """Whether a folder of Python files belongs to `folder` and not to a module
        below it."""
        return any(PythonDetector._nearest(f, modules) == folder for f in has_python)

    @staticmethod
    def _nearest(folder: Path, modules: set[Path]) -> Path | None:
        """The module `folder` belongs to: itself or the closest folder above it."""
        for candidate in (folder, *folder.parents):
            if candidate in modules:
                return candidate
        return None

    @staticmethod
    def _inside_a_package(root: Path, folder: Path, listing: dict[Path, list[str]]) -> bool:
        """Whether `folder`, or a folder above it inside the repository, holds
        `__init__.py` — the measured shape of a `setup.py` that is code, not a build
        file (CTFd's `CTFd/forms/setup.py`)."""
        for candidate in (folder, *folder.parents):
            if _PACKAGE_MARKER in listing.get(candidate, ()):
                return True
            if candidate == root:
                return False
        return False

    @staticmethod
    def _workspaces(build_files: dict[Path, BuildFiles]) -> dict[Path, set[Path]]:
        """Every uv workspace root, with the member folders its `members` patterns name
        and its `exclude` patterns do not."""
        workspaces: dict[Path, set[Path]] = {}
        for folder, files in build_files.items():
            patterns = files.workspace_patterns
            if patterns is None:
                continue
            members, excluded = patterns
            named = {path for pattern in members for path in folder.glob(pattern)}
            named -= {path for pattern in excluded for path in folder.glob(pattern)}
            workspaces[folder] = {path for path in named if path.is_dir()}
        return workspaces

    @staticmethod
    def _library_roots(
        folder: Path,
        libraries: tuple[str, ...],
        versions: dict[str, str],
        site_packages: Path | None,
    ) -> tuple[tuple[LibraryRoot, ...], tuple[str, ...]]:
        """The libraries `.sextant.yml` names (D04 §2a, as for a jar): each one of the
        module's libraries that its environment holds, whose bodies are then read whole; and each
        one that is not, with the reason. The archive is the `site-packages` folder; the
        scan reads only the files the distribution's `RECORD` lists."""
        roots: list[LibraryRoot] = []
        unresolved: list[str] = []
        for name in read_python_extract_libraries(folder):
            if name not in libraries:
                unresolved.append(f"{name}: the module declares no such dependency")
            elif name not in versions or site_packages is None:
                unresolved.append(f"{name}: not installed in the scanned environment")
            elif record_files(LibraryRoot(name, versions[name], site_packages)) is None:
                unresolved.append(
                    f"{name}: its installed RECORD is missing or unreadable, "
                    "so its files are not known"
                )
            else:
                roots.append(
                    LibraryRoot(coordinate=name, version=versions[name], archive=site_packages)
                )
        return tuple(roots), tuple(unresolved)

    def _module_of(
        self,
        root: Path,
        files: BuildFiles,
        kind: str,
        own_files: list[Path],
        has_python: set[Path],
        workspaces: dict[Path, set[Path]],
    ) -> tuple[ModuleModel, list[str]]:
        """The module whose build files are `files`, and the notes about it. `own_files` is its
        Python files: its whole tree, less the modules below it."""
        folder = files.folder
        identity = files.identity()
        module_id = (
            identity.name
            if identity.name is not None
            else Path(os.path.relpath(folder, root)).as_posix()
            if folder != root
            else folder.name
        )
        environment_folder, notes = environment_of(files, identity.name, module_id, workspaces)
        environment = (
            read_environment(environment_folder) if environment_folder is not None else None
        )
        installed = environment.installed if environment is not None else {}

        if identity.name is None:
            coordinates = version = NOT_APPLICABLE
        else:
            module_id = coordinates = identity.name
            version = identity.version or installed.get(identity.name, NOT_APPLICABLE)

        # No project file says where imports start, so the import lines do (the scanner, §5b).
        import_roots = (folder,) if kind == NO_BUILD_FILE else files.import_roots(has_python)
        dependencies = files.dependencies()
        # Every distribution of the environment is one of the module's libraries, as every entry
        # of a classpath is, whoever brought it. The declared ones come first: in a folder
        # two share (`google/`), the first one gives the name.
        present = {name: found for name, found in installed.items() if name != identity.name}
        in_order = sorted(present, key=lambda name: (name not in dependencies, name))
        versions = {name: present[name] for name in sorted(present)}
        copied, copy_notes = _libraries_from_copy(
            dependencies,
            installed,
            self._copy or libraries_dir(),
            _runtime_files(own_files, import_roots, root),
            import_roots,
            root,
        )
        notes.extend(copy_notes)
        from_copy = {library.coordinate: library.version for library in copied}
        libraries = tuple(sorted({*dependencies, *present, *from_copy}))
        if environment is not None:
            # A declared library that neither the environment nor the copy holds has no
            # symbols (§3e).
            notes.extend(
                f"{name} is not installed in the scanned environment"
                for name in dependencies
                if name not in installed and name not in from_copy
            )
        site_packages = environment.site_packages if environment is not None else None
        archives = (
            tuple(
                LibraryRoot(coordinate=name, version=present[name], archive=site_packages)
                for name in in_order
            )
            if site_packages is not None
            else ()
        )
        library_roots, libraries_not_resolved = PythonDetector._library_roots(
            folder, libraries, versions, site_packages
        )
        entry_points, unread = files.entry_points()
        notes.extend(f"{module_id}: {reason}" for reason in unread)
        model = ModuleModel(
            module_id=module_id,
            coordinates=coordinates,
            version=version,
            root=folder,
            kind=kind,
            languages=frozenset({"python"}) if own_files else frozenset(),
            source_roots=import_roots,
            # Python runs from source: the import roots are what the scanner reads.
            output_dirs=import_roots,
            packaging="wheel",
            dependency_coordinates=libraries,
            dependency_versions=versions,
            dependency_archives=archives + copied,
            library_roots=library_roots,
            libraries_not_resolved=libraries_not_resolved,
            environment=environment_folder,
            # Python finds a method by its method resolution order (spec §3b).
            lookup="c3",
            entry_points=entry_points,
        )
        return model, notes

    @staticmethod
    def _loose_folder_notes(root: Path, modules: set[Path], has_python: set[Path]) -> list[str]:
        """The top folders of Python files that no project file claims."""
        loose = {f for f in has_python if PythonDetector._nearest(f, modules) is None}
        top = [f for f in loose if not any(parent in loose for parent in f.parents)]
        return [
            f"{_LOOSE_FOLDER_NOTE}{Path(os.path.relpath(f, root)).as_posix()}" for f in sorted(top)
        ]
