"""The Python scanner backend (M03, spec 2026-11-06 §3a): reads `.py` source with the
standard library's `ast` and writes the facts the JVM scanner writes, one fact file per
source file. It never imports or runs the code it reads, and it downloads nothing.
"""

import hashlib
import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ReuseRecord, ScanReport, ScanRequest
from sextant.domain.closed_sets import OriginTier
from sextant.domain.factfile import read_document, write_fact_file
from sextant.domain.facts import Document, Fact, SymbolFact
from sextant.domain.ignorefile import IgnoreRules
from sextant.domain.symbols import NOT_APPLICABLE, PYTHON_SCHEME, bare_descriptor
from sextant.domain.version import FACT_SCHEMA_VERSION, SEXTANT_VERSION
from sextant.ingress.detect.python import is_skipped_folder
from sextant.ingress.detect.python_build_files import names_no_import_root
from sextant.ingress.extract.python.calls import FileContext
from sextant.ingress.extract.python.file_names import FileNames, module_paths
from sextant.ingress.extract.python.headers import header_types
from sextant.ingress.extract.python.import_folders import with_real_names
from sextant.ingress.extract.python.import_roots import import_prefix
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.libraries import Libraries
from sextant.ingress.extract.python.library_files import record_files
from sextant.ingress.extract.python.module_header import header_digest
from sextant.ingress.extract.python.named_types import called_types, referenced_types
from sextant.ingress.extract.python.own_sources import content_hash, own_tree, type_file
from sextant.ingress.extract.python.project import ProjectHeaders
from sextant.ingress.extract.python.pytest_collection import PytestCollection, imported_tests
from sextant.ingress.extract.python.structure import file_facts
from sextant.resources import code_identity, stubs_dir, typeshed_dir

_LANGUAGE = "python"
_SCANNER_ID = "sextant-python-scanner"
_PACKAGE_MANAGER = "pypi"
_SUFFIX = ".py"
_NO_REDACTION_HASH = "sha256:none"
# The header document's file, the JVM scanner's own name, and its path label.
_HEADER_FILE = "__type_headers__.jsonl"
_HEADER_LABEL = "<environment>"
# What this backend reads (M03 "Capabilities"). The rule 9 flow fields are written, as
# by the JVM scanner, which does not declare `control_flow` either: that capability is the
# regions a sequence diagram needs (M03 "The hard part: control flow").
_CAPABILITIES = frozenset({"typed_signatures", "annotation_args", "type_annotations", "value_ids"})


class PythonScanner:
    """One backend for Python source. The import roots arrive as `classes_dir` and
    `more_classes_dirs`: Python runs from source, so the source is what is read."""

    def __init__(self, table_cap: int | None = None) -> None:
        self._table_cap = table_cap

    def accepts(self, languages: set[str]) -> bool:
        return _LANGUAGE in languages

    def capabilities(self) -> set[str]:
        return set(_CAPABILITIES)

    def rank(self) -> int:
        return 0

    def scan(self, request: ScanRequest) -> ScanReport:
        roots = [request.classes_dir, *request.more_classes_dirs]
        tests: list[tuple[Path, str]] = []
        if request.origin is None:
            files: list[tuple[Path, str]] = []
            for root in roots:
                production, test = _python_files(root, request.ignore, request.other_modules)
                files.extend((root, relative) for relative in production)
                tests.extend((root, relative) for relative in test)
        else:
            # An opted-in library (D04 §2a) is handed its environment's `site-packages`:
            # its files are exactly the ones its `RECORD` lists, never a folder walk, so a
            # namespace folder another distribution shares gives none of the other's. The
            # detector does not hand over a library whose `RECORD` it could not read.
            listed = record_files(LibraryRoot(request.origin, request.version, request.classes_dir))
            files = [(request.classes_dir, relative) for relative in listed or ()]
        # The libraries are read from the module's own scan only: an opted-in library's
        # scan reads that library's files whole (D04 §2a).
        libraries = (
            Libraries(
                request.dependency_archives,
                typeshed_dir(),
                request.environment,
                table_cap=self._table_cap,
                stubs=stubs_dir(),
            )
            if request.origin is None
            else None
        )
        uncovered: list[str] = []
        # The derived import root (§3e, D3): only where the build files name none, and only
        # for the module's own scan.
        package = _derived_prefix(request, files, uncovered)
        # A test file non-test code imports is read (OI-595). The import root is derived from
        # the files read before: an absolute import is resolved against it.
        promoted = imported_tests(files, tests, package)
        if promoted:
            files = sorted([*files, *promoted], key=lambda file: (roots.index(file[0]), file[1]))
        names = FileNames.of(files, package, libraries, request.declared_libraries, uncovered)
        modules = frozenset(module_paths(names.paths.values(), package))
        previous = {record.target: record for record in request.previous}
        # The header document's record is not a source file's (`_kept_headers`).
        previous_headers = previous.pop(_HEADER_FILE, None)
        # The module's own files, read by header for the files that import them (round 1,
        # user choice A): one parse each per scan, against an index that reads no headers.
        project = (
            ProjectHeaders(
                names.files(),
                _previous_headers(previous.values(), names),
                ModuleIndex(modules, libraries, prefix=package, renamed=names.renamed),
                header_types,
            )
            if request.origin is None
            else None
        )
        index = ModuleIndex(modules, libraries, asked=set(), headers=project, prefix=package)
        if project is not None:
            project.asked = index.asked
        manager = NOT_APPLICABLE if request.coordinates == NOT_APPLICABLE else _PACKAGE_MANAGER
        prefix = f"{PYTHON_SCHEME} {manager} {request.coordinates} {request.version} "
        documents = facts = reused = 0
        # The library notes, each file's in file order: one line per note however many
        # files lead to it, in the order a scan of every file first meets it.
        library_notes: list[str] = []
        # The module's types, and every type its facts name: what the header read starts
        # from (D00 §5 `type_header`).
        own: set[str] = set()
        referenced: set[str] = set()
        # The classes a static call may name (`called_types`): a header where a library
        # declares one, and no count of unlocated types where none does.
        called: set[str] = set()
        # The bases the module's classes write: the library classes in a module class's lookup
        # order have their method bodies read (`Libraries.headers`).
        extended: set[str] = set()
        # Only the module's own scan keeps documents (OI-325): an opted-in library's is read
        # whole into a subtree the stage discards before every run (D04 §2a).
        inputs = _inputs(request, prefix, libraries, package) if request.origin is None else None
        records: list[ReuseRecord] = []
        for (root, relative), (here, is_package) in names.paths.items():
            if not here:
                uncovered.append(f"{relative}: a package file at an import root has no name")
                continue
            try:
                content = (root / relative).read_bytes()
            except OSError as failure:
                # A broken link, or a file this process may not read.
                uncovered.append(f"{relative}: not readable: {failure.strerror or failure}")
                continue
            type_text = type_file(root / relative)
            document = _source_document(request, root, relative, content_hash(content, type_text))
            target = f"{relative}.jsonl"
            kept = (
                _kept(
                    previous.get(target),
                    document,
                    inputs,
                    index,
                    request.out_dir / target,
                    names.key(root, relative),
                )
                if inputs is not None
                else None
            )
            if kept is not None:
                # The previous scan's document is what this one would write: its fact file
                # stays, and what it added to the report is added again.
                documents += 1
                reused += 1
                facts += kept.facts
                uncovered.extend(kept.notes)
                library_notes.extend(kept.library_notes)
                own.update(kept.declared)
                referenced.update(kept.referenced)
                called.update(kept.called)
                extended.update(kept.extended)
                records.append(kept.record)
                continue
            try:
                package_of = here if is_package else here.rpartition("/")[0]
                tree = with_real_names(
                    own_tree(content, type_text, relative, package_of),
                    names.renames(root, relative),
                )
            except (SyntaxError, ValueError, RecursionError) as failure:
                uncovered.append(f"{relative}: not readable as Python: {_reason(failure)}")
                continue
            assert index.asked is not None
            index.asked.clear()
            if libraries is not None:
                libraries.notes = []
            context = FileContext(
                here, is_package, index, prefix, document.document_id, stub=type_text is not None
            )
            try:
                read = file_facts(tree, context, len(content.splitlines()) or 1)
            except RecursionError:
                # The parse above survives what the recursive fact walk cannot: a tree
                # (a generated if/elif ladder, a long builder chain) costs one file,
                # never the module.
                uncovered.append(f"{relative}: too deeply nested to read")
                continue
            notes = [f"{relative}: {note}" for note in read.notes]
            uncovered.extend(notes)
            file_library_notes = list(libraries.notes) if libraries is not None else []
            library_notes.extend(file_library_notes)
            if read.not_read:
                document = document.model_copy(
                    update={"partial": True, "partial_reason": "\n".join(read.not_read)}
                )
            write_fact_file(request.out_dir / target, document, read.facts)
            # The file's own header, for the next scan's questions about it: the tree is not
            # read again, so it is stripped in place.
            own_header = header_digest(tree)
            documents += 1
            facts += len(read.facts)
            declared = _declared(read.facts)
            types = referenced_types(read.facts)
            maybe = called_types(read.facts)
            bases = _bases(read.facts)
            if libraries is not None:
                own.update(declared)
                referenced |= types
                called |= maybe
                extended |= bases
            if inputs is not None:
                asked = sorted(index.asked)
                records.append(
                    ReuseRecord(
                        target=target,
                        key=_key(inputs, document, asked, index, names.key(root, relative)),
                        detail=json.dumps(
                            {
                                "asked": asked,
                                "facts": len(read.facts),
                                "notes": notes,
                                "library_notes": file_library_notes,
                                "declared": sorted(declared),
                                "referenced": sorted(types),
                                "called": sorted(maybe),
                                "extended": sorted(bases),
                                "content_hash": document.content_hash,
                                "header": own_header,
                                "names": names.key(root, relative),
                            },
                            separators=(",", ":"),
                        ),
                    )
                )
        if libraries is not None:
            # After every module file, as the JVM scanner reads its classpath: the one
            # synthetic document of every library type's header. It is not a file this
            # module holds, so `documents` does not count it.
            #
            # It reads whole library modules, so it is kept as a document is (D01 §7
            # "Reuse", ruling R19): its key is the scan's inputs (the libraries' fingerprint,
            # both Pythons, Sextant's code, the module) and the types the facts name, the
            # module's own among them. A changed set reads it again whole: the headers are
            # written in the order a read from the referenced types meets them, which a
            # merge of the new types' headers into the kept ones would not keep.
            assert inputs is not None
            document_id = hashlib.sha256(f"type-headers:{request.module_id}".encode()).hexdigest()
            key = _headers_key(inputs, referenced, own, called, extended)
            path = request.out_dir / _HEADER_FILE
            kept_headers = _kept_headers(
                previous_headers, key, request, document_id, libraries, path
            )
            if kept_headers is None:
                libraries.notes = []
                headers, unlocated, not_read = libraries.headers(
                    referenced, own, document_id, called, extended
                )
                write_fact_file(
                    path,
                    _header_document(request, document_id, libraries.identity, unlocated),
                    list(headers),
                )
                kept_headers = _KeptHeaders(
                    ReuseRecord(
                        target=_HEADER_FILE,
                        key=key,
                        detail=json.dumps(
                            {
                                "facts": len(headers),
                                "unlocated": unlocated,
                                "notes": list(libraries.notes),
                                "not_read": not_read,
                            },
                            separators=(",", ":"),
                        ),
                    ),
                    len(headers),
                    list(libraries.notes),
                    not_read,
                )
            records.append(kept_headers.record)
            facts += kept_headers.facts
            uncovered.extend(dict.fromkeys([*library_notes, *kept_headers.notes]))
            uncovered.extend(kept_headers.not_read)
        return ScanReport(
            documents=documents,
            facts=facts,
            scanner_id=_SCANNER_ID,
            capabilities=tuple(sorted(_CAPABILITIES)),
            uncovered=tuple(uncovered),
            records=tuple(records),
            reused=reused,
        )


@dataclass(frozen=True)
class _Kept:
    """A previous scan's document this scan keeps, and what it added to that scan's report."""

    record: ReuseRecord
    facts: int
    notes: list[str]
    library_notes: list[str]
    declared: list[str]
    referenced: list[str]
    called: list[str]
    extended: list[str]


@dataclass(frozen=True)
class _KeptHeaders:
    """The header document a scan keeps or writes, and what it added to the scan's report."""

    record: ReuseRecord
    facts: int
    notes: list[str]
    not_read: list[str]


def _headers_key(
    inputs: str, referenced: set[str], own: set[str], called: set[str], extended: set[str]
) -> str:
    """The header document's key: the scan's inputs, and the types its read starts from."""
    text = json.dumps([inputs, sorted(referenced), sorted(own), sorted(called), sorted(extended)])
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _kept_headers(
    record: ReuseRecord | None,
    key: str,
    request: ScanRequest,
    document_id: str,
    libraries: Libraries,
    path: Path,
) -> _KeptHeaders | None:
    """The previous scan's header document, where a fresh read would write the same: the
    key is the same, and the fact file still holds the document that scan wrote."""
    if record is None or record.key != key:
        return None
    try:
        detail = json.loads(record.detail)
        unlocated = int(detail["unlocated"])
        kept = _KeptHeaders(
            record,
            int(detail["facts"]),
            [str(note) for note in detail["notes"]],
            [str(line) for line in detail["not_read"]],
        )
    except (ValueError, TypeError, KeyError):
        return None
    if read_document(path) != _header_document(request, document_id, libraries.identity, unlocated):
        return None
    return kept


def _inputs(request: ScanRequest, prefix: str, libraries: Libraries | None, package: str) -> str:
    """What every document of the module's own scan is read from beyond its own file: this
    reader's code and stamps, the Python that parses, the module's identity, the libraries
    (OI-325), and the derived import root's prefix (D3), which names every file.
    `.sextantignore` and the other files reach a document only through the module index,
    whose answers each document's key holds."""
    return json.dumps(
        [
            _SCANNER_ID,
            SEXTANT_VERSION,
            FACT_SCHEMA_VERSION,
            code_identity(),
            sys.version,
            request.module_id,
            prefix,
            libraries.fingerprint if libraries is not None else None,
            package,
        ]
    )


def _key(
    inputs: str, document: Document, asked: list[tuple[str, str]], index: ModuleIndex, names: str
) -> str:
    """One document's key: the scan's inputs, its document record before it is read (the
    file's content hash, its import root and path), and the module index's answer to every
    question the file asked of it, and `names` (`renames_key`)."""
    stamped = document.model_copy(update={"partial": False, "partial_reason": None})
    text = json.dumps([inputs, stamped.model_dump(mode="json"), asked, index.answers(asked), names])
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _kept(
    record: ReuseRecord | None,
    document: Document,
    inputs: str,
    index: ModuleIndex,
    path: Path,
    names: str,
) -> _Kept | None:
    """The previous scan's document for this file, where a fresh read would write the same:
    the key is the same under this scan's inputs and index, and the fact file still holds
    the document that scan wrote (D00 §2's stamps, the content hash among them)."""
    if record is None:
        return None
    try:
        detail = json.loads(record.detail)
        asked = [(str(question), str(path)) for question, path in detail["asked"]]
        kept = _Kept(
            record,
            int(detail["facts"]),
            [str(note) for note in detail["notes"]],
            [str(note) for note in detail["library_notes"]],
            [str(symbol) for symbol in detail["declared"]],
            [str(symbol) for symbol in detail["referenced"]],
            [str(symbol) for symbol in detail["called"]],
            [str(symbol) for symbol in detail["extended"]],
        )
    except (ValueError, TypeError, KeyError):
        # A record this build cannot read — a damaged row, or one an older build wrote in
        # another shape — keeps nothing: the file is read again (OI-325 fix round 1).
        return None
    if record.key != _key(inputs, document, asked, index, names):
        return None
    written = read_document(path)
    if written is None or written.model_copy(
        update={"partial": False, "partial_reason": None}
    ) != document.model_copy(update={"partial": False, "partial_reason": None}):
        return None
    return kept


def _derived_prefix(
    request: ScanRequest, files: list[tuple[Path, str]], uncovered: list[str]
) -> str:
    """The derived import root's prefix (`import_prefix`, D3) as a path, else ""."""
    if (
        request.origin is not None
        or request.ignore is None
        or not names_no_import_root(request.classes_dir)
    ):
        return ""
    dotted = import_prefix(
        Path(os.path.abspath(request.classes_dir)),
        Path(os.path.abspath(request.ignore.repo_root)),
        [Path(os.path.abspath(root / relative)) for root, relative in files],
        uncovered,
    )
    return dotted.replace(".", "/") if dotted else ""


def _previous_headers(
    records: Iterable[ReuseRecord], names: FileNames
) -> dict[str, tuple[str, str]]:
    """Each file's content hash and header digest as the previous scan recorded them, by the
    file's module path; none where its name or its imports' names are others now."""
    at = {relative: (root, relative) for root, relative in reversed(names.paths)}
    found: dict[str, tuple[str, str]] = {}
    for record in records:
        try:
            detail = json.loads(record.detail)
            file = at[record.target.removesuffix(".jsonl")]
            if detail["names"] == names.key(*file):
                found[names.paths[file][0]] = (str(detail["content_hash"]), str(detail["header"]))
        except (ValueError, TypeError, KeyError):
            continue
    return found


def _declared(facts: list[Fact]) -> set[str]:
    return {bare_descriptor(fact.symbol) for fact in facts if isinstance(fact, SymbolFact)}


def _bases(facts: list[Fact]) -> set[str]:
    """Every base the file's classes write, bare."""
    return {
        bare_descriptor(parent)
        for fact in facts
        if isinstance(fact, SymbolFact)
        for parent in [fact.superclass, *fact.interfaces]
        if parent is not None
    }


def _source_document(request: ScanRequest, root: Path, relative: str, read: str) -> Document:
    """The document of the source file `relative` under `root`; `read` is the hash of what is read
    for it."""
    return Document(
        document_id=hashlib.sha256(relative.encode()).hexdigest(),
        relative_path=relative,
        module_id=request.module_id,
        language=_LANGUAGE,
        sextant_version=SEXTANT_VERSION,
        fact_schema_version=FACT_SCHEMA_VERSION,
        scanner_id=_SCANNER_ID,
        content_hash=read,
        origin_entry=str(root),
        origin_tier=OriginTier.DEPENDENCY
        if request.origin is not None
        else OriginTier.MODULE_OUTPUT,
        redaction_set_hash=_NO_REDACTION_HASH,
        origin=request.origin,
    )


def _header_document(
    request: ScanRequest, document_id: str, identity: str, unlocated: int
) -> Document:
    """The one `header_only` document (D00 §2), shaped as the JVM scanner's: the dependency
    tier, no `origin` of its own (each header names its own), and a label for a path,
    `<environment>`, because there is no file: the content hash is of what was read (the
    environment's distributions and the typeshed commit). The JVM's label is
    `<classpath>`; a Python module has an environment, not a classpath."""
    return Document(
        document_id=document_id,
        relative_path=_HEADER_LABEL,
        module_id=request.module_id,
        language=_LANGUAGE,
        sextant_version=SEXTANT_VERSION,
        fact_schema_version=FACT_SCHEMA_VERSION,
        scanner_id=_SCANNER_ID,
        content_hash="sha256:" + hashlib.sha256(identity.encode()).hexdigest(),
        origin_entry=_HEADER_LABEL,
        origin_tier=OriginTier.DEPENDENCY,
        redaction_set_hash=_NO_REDACTION_HASH,
        header_only=True,
        type_headers_unlocated=unlocated,
    )


def _python_files(
    root: Path, ignore: IgnoreRules | None, other_modules: tuple[Path, ...] = ()
) -> tuple[list[str], list[str]]:
    """Every `.py` file under `root` that `ignore` does not exclude, relative and
    `/`-separated, in sorted order: those that are not test code, and those that are unless
    non-test code imports them. A folder of `other_modules` is not entered. Folders are skipped
    by the detector's own rule. A git-ignored file is read: generated code (`*_pb2.py`) is often
    git-ignored and is part of the module.
    Test code is told apart by pytest's own collection rules (`pytest_collection.py`): it runs
    only in a test process, never where the module is deployed."""
    tests = PytestCollection.of(
        Path(os.path.abspath(root)),
        Path(os.path.abspath(ignore.repo_root if ignore is not None else root)),
    )
    read: list[str] = []
    test: list[str] = []
    for current, folders, files in os.walk(root):
        folders[:] = sorted(
            folder
            for folder in folders
            if not is_skipped_folder(current, folder)
            and not _ignored(Path(current) / folder, root, ignore)
            and Path(current) / folder not in other_modules
        )
        base = Path(current).relative_to(root)
        for name in sorted(files):
            if name.endswith(_SUFFIX) and not _ignored(Path(current) / name, root, ignore):
                held = tests.holds(tests.root / base / name)
                (test if held else read).append((base / name).as_posix())
    return sorted(read), sorted(test)


def _ignored(path: Path, root: Path, ignore: IgnoreRules | None) -> bool:
    """`.sextantignore`'s answer for `path`, matched against the repository root as
    `resource_files.list_files` matches it. A root outside the repository root is
    matched by its path from `root`, so the built-in layer still applies."""
    if ignore is None:
        return False
    repo_root = ignore.repo_root
    if path.is_relative_to(repo_root):
        return ignore.matches(path.relative_to(repo_root))
    return ignore.matches(path.relative_to(root))


def _reason(failure: Exception) -> str:
    """Why a file was not read. The grammar is the one of the Python that runs Sextant,
    so the reason names that version: a file written for a newer Python is not read."""
    running = f"read with Python {sys.version_info.major}.{sys.version_info.minor}"
    if isinstance(failure, SyntaxError):
        return f"{failure.msg} (line {failure.lineno}, {running})"
    return f"{str(failure) or type(failure).__name__} ({running})"
