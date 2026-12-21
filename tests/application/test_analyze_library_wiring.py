"""Task 6: opt-in library extraction wired into `analyze` — the scan loop, the
fact subtree it writes into, the origin every one of those documents carries,
and the two guarantees that make the feature safe to ship: a module with no
library configured produces byte-identical facts, and a module with one
produces the same bytes twice.

The REAL scanner runs here, over a REAL jar assembled from the fixture's own
compiled classes. A fake scanner would prove the loop calls something once per
library and nothing about what lands on disk, which is the whole question.

Imports `sextant.ingress.*` freely, for `test_analyze_descriptor_wiring.py`'s
stated reason."""

import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from fixture_build import compile_fixture
from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.detector import LibraryRoot, ModuleModel, RepositoryModel
from sextant.application.ports.progress import NullProgress
from sextant.application.stages.analyze import AnalyzeResult
from sextant.domain.factfile import read_fact_file
from sextant.ingress.detect.maven import MavenDetector
from sextant.ingress.extract.jvm.scanner import AsmScanner
from sextant.resources import extractor_jar
from sextant.storage.duckdb.workspace import DuckDbWorkspace
from stages import analyze

REPO = Path(__file__).parents[2]
CLASSES = REPO / "fixtures" / "orders-service" / "target" / "classes"
COORDINATE = "com.example:orders-soap-client"


class _FakeDetector:
    def __init__(self, module: ModuleModel) -> None:
        self._module = module

    def accepts(self, path: Path) -> bool:
        return True

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        return RepositoryModel(root=path, modules=(self._module,))


class _EmptyCatalogs:
    def load(self) -> list[Catalog]:
        return []


def _library_archive(target: Path) -> Path:
    """A real jar, from real bytecode: two classes out of the fixture's own
    output. Which classes is immaterial — what matters is that they are not the
    ones the module scan below reads, so a fact under `facts/lib/` could only
    have come from the archive."""
    names = ("com/acme/orders/contracts/OrderView.class", "com/acme/orders/OrderResult.class")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as archive:
        for name in names:
            archive.writestr(name, (CLASSES / name).read_bytes())
    return target


def _module(root: Path, libraries: tuple[LibraryRoot, ...]) -> ModuleModel:
    return ModuleModel(
        module_id="com.acme:orders-service",
        coordinates="com.acme/orders-service",
        version="1.0.0",
        root=root,
        kind="service",
        languages=frozenset({"java"}),
        source_roots=(),
        # The module's OWN output is a package of the fixture's classes that
        # the archive above does not hold, so the two halves of the fact tree
        # can never be confused for one another.
        output_dirs=(CLASSES / "com" / "acme" / "orders" / "clients",),
        library_roots=libraries,
    )


def _analyzed(root: Path, libraries: tuple[LibraryRoot, ...]) -> AnalyzeResult:
    workspace = DuckDbWorkspace(root / "ws.duckdb")
    try:
        return analyze(
            path=root,
            workspace=workspace,
            detectors=[_FakeDetector(_module(root, libraries))],
            scanners=[AsmScanner(extractor_jar())],
            catalogs=_EmptyCatalogs(),
            fact_root=root / "facts",
            progress=NullProgress(),
        )
    finally:
        workspace.close()


def _analyze(root: Path, libraries: tuple[LibraryRoot, ...]) -> Path:
    _analyzed(root, libraries)
    return root / "facts"


def _tree(fact_root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(fact_root)): path.read_text(encoding="utf-8")
        for path in sorted(fact_root.rglob("*.jsonl"))
    }


@pytest.fixture
def library(tmp_path: Path) -> LibraryRoot:
    return LibraryRoot(
        coordinate=COORDINATE,
        version="1.0.0",
        archive=_library_archive(tmp_path / "repository" / "orders-soap-client-1.0.0.jar"),
    )


def test_a_library_is_scanned_into_its_own_subtree_and_every_document_names_it(
    tmp_path: Path, library: LibraryRoot
):
    """Three things at once, because they are one decision:

    * the library's facts land under `facts/lib/<groupId>/<artifactId>/`, its
      own subtree — a library is free to ship a class whose package matches one
      of the module's, and two documents competing for one fact-file target
      leave only the second on disk;
    * every document written there carries the COORDINATE as its `origin`
      (D00 §2), which is what survives into a bundle — the archive path does
      not, because it says nothing off the machine that resolved it — and its
      `origin_tier` reads `dependency`, because a class this module did not
      build is not `module_output` and saying so would be a claim known to be
      false;
    * a scanned symbol's identity carries the LIBRARY's coordinates and
      version, not this module's, so the graph never claims a jar's
      declaration as the module's own.
    """
    fact_root = _analyze(tmp_path / "run", (library,))
    subtree = fact_root / "lib" / "com.example" / "orders-soap-client"
    written = sorted(path.name for path in subtree.rglob("*.jsonl"))
    assert written == ["OrderResult.jsonl", "OrderView.jsonl"]

    document, symbol = (
        json.loads(line)
        for line in (subtree / "com" / "acme" / "orders" / "OrderResult.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[:2]
    )
    assert document["origin"] == COORDINATE
    assert document["origin_tier"] == "dependency"
    assert document["module_id"] == "com.acme:orders-service"
    assert symbol["symbol"].startswith("sextant-jvm maven com.example/orders-soap-client 1.0.0 ")

    # And the module's own half is untouched by any of it — the tier moves for
    # the library and only for the library.
    own = [
        json.loads(text.splitlines()[0])
        for path, text in _tree(fact_root).items()
        if not path.startswith("lib/")
    ]
    assert own
    assert all(record["origin_tier"] == "module_output" for record in own)
    assert not any("origin" in record for record in own)


def test_the_modules_own_facts_do_not_move_when_a_library_is_added(
    tmp_path: Path, library: LibraryRoot
):
    """The isolation pin, and the reason this feature can be opt-in at all.
    Turning library extraction on must add facts and change none: a module's
    own documents carry no `origin` KEY (not one spelled null), land in the
    same places, and hash the same. Anything else would re-extract every
    workspace in existence and make "did enabling this change my analysis?"
    unanswerable."""
    without = _tree(_analyze(tmp_path / "without", ()))
    with_library = _tree(_analyze(tmp_path / "with", (library,)))

    module_half = {path: text for path, text in with_library.items() if not path.startswith("lib/")}
    assert module_half == without
    assert all("origin" not in json.loads(text.splitlines()[0]) for text in without.values())
    # And the library half is genuinely there, so the equality above is not
    # passing because nothing was extracted.
    assert len(with_library) == len(without) + 2


def test_two_runs_over_the_same_module_and_library_write_the_same_bytes(
    tmp_path: Path, library: LibraryRoot
):
    """NFR-1, extended over the new subtree. A jar is the one input whose
    natural iteration order is the archiver's rather than the filesystem's, so
    determinism here is a claim about the scan and not only about the walk."""
    assert _tree(_analyze(tmp_path / "one", (library,))) == _tree(
        _analyze(tmp_path / "two", (library,))
    )


def test_a_library_whose_archive_holds_no_class_is_named_by_its_coordinate(tmp_path: Path):
    """The loudness rule, reaching the stage that would otherwise swallow it: a
    library that extracts nothing must be distinguishable from one that was
    never configured, and `uncovered` is what carries that out of `analyze`
    into metadata.json and the rendered gaps list (FR-17).

    Named by the COORDINATE, not the archive path. This entry is read by a
    person, and it travels — into metadata.json and into a published bundle —
    where an absolute path under someone's home directory identifies nothing at
    all."""
    empty = tmp_path / "repository" / "empty-1.0.0.jar"
    empty.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
    library = LibraryRoot(coordinate="com.example:empty", version="1.0.0", archive=empty)

    result = _analyzed(tmp_path / "run", (library,))

    assert result.uncovered == ("com.example:empty: no class files found",)
    assert str(empty) not in result.uncovered[0]


def test_opting_a_library_out_retracts_its_rows_from_the_same_workspace(
    tmp_path: Path, library: LibraryRoot
):
    """The retraction pin, and the reason the whole `lib/` subtree is discarded
    at the start of every scan.

    A fact file is written WHOLE, so a library still opted in overwrites itself
    — but one removed from `.sextant.yml` overwrites nothing, and the resolve
    reads the whole tree. Re-analyzing the SAME workspace after opting out would
    otherwise read the previous run's library facts straight back and keep
    deriving from a library nobody asked for any more. An opt-in that cannot be
    taken back is not a decision the reader controls."""
    root = tmp_path / "workspace"
    with_library = _analyzed(root, (library,))
    assert (root / "facts" / "lib").is_dir()
    library_documents = with_library.report.coverage["documents"]

    without = _analyzed(root, ())

    assert not (root / "facts" / "lib").exists()
    assert without.report.coverage["documents"] == library_documents - 2
    assert not any(
        json.loads(text.splitlines()[0]).get("origin") for text in _tree(root / "facts").values()
    )
    # And the module's own half came back intact rather than being collateral:
    # the discard runs BEFORE the module's scan, so anything it could reach is
    # rewritten a line later.
    assert _tree(root / "facts")


def test_a_library_that_could_not_be_scanned_names_no_absolute_path(
    tmp_path: Path, library: LibraryRoot
):
    """`libraries_not_scanned` travels the same road every other FR-17 list
    does — metadata.json, the rendered gaps, a published bundle — so D00 §2's
    rule holds for it too: a path under someone's home directory identifies
    nothing off the machine that wrote it.

    The reason here comes from the SCANNER, not from this stage, so this is the
    pin that says the whole channel is clean and not merely the strings
    `analyze` composes itself. It is deliberately the coordinate that must
    appear and the archive path that must not."""
    missing = LibraryRoot(
        coordinate="com.example:gone",
        version="1.0.0",
        archive=tmp_path / "repository" / "gone-1.0.0.jar",
    )

    result = _analyzed(tmp_path / "run", (missing,))

    [reported] = result.libraries_not_scanned
    assert reported.startswith("com.example:gone: ")
    assert str(tmp_path) not in reported


def test_a_library_that_fails_mid_archive_keeps_every_class_it_could_read(
    tmp_path: Path, library: LibraryRoot
):
    """**This rule inverted, and the reason it existed is gone.**

    It used to discard the coordinate's whole subtree, because "a fraction of a
    library is indistinguishable, once loaded, from all of a smaller one". That
    was true when a mid-archive failure meant the extractor DIED: what survived
    on disk was an arbitrary prefix — measured on a three-entry jar as exit 1
    with ONE document written and nothing recording that two more were never
    attempted.

    The discard was never implemented; it was a side effect of that death.
    Critical 1 removed the death, and closing the archive-read hole beside it
    made the scan COMPLETE: every entry now yields either facts or a document
    marked `partial` with its own reason. Nothing is indistinguishable, so
    there is nothing left for a discard to protect — and discarding would
    maximise the very gap it claimed to prevent, throwing away every readable
    class to hide one labelled one.

    The corrupt entry is real: valid zip framing around bytes that are not a
    class file, which is what gets the extractor past `names()` and into the
    walk before the parse fails."""
    broken = tmp_path / "repository" / "broken-1.0.0.jar"
    with zipfile.ZipFile(broken, "w") as archive:
        archive.writestr(
            "com/acme/orders/OrderResult.class",
            (CLASSES / "com/acme/orders/OrderResult.class").read_bytes(),
        )
        archive.writestr("com/acme/orders/Zzz.class", b"not bytecode at all")
    corrupt = LibraryRoot(coordinate="com.example:broken", version="1.0.0", archive=broken)

    result = _analyzed(tmp_path / "run", (corrupt,))

    # The library is KEPT — it is not a failed library, it is a library with one
    # class we could not read.
    assert result.libraries_not_scanned == ()
    subtree = tmp_path / "run" / "facts" / "lib" / "com.example" / "broken"
    assert subtree.exists()
    written = {path.stem for path in subtree.rglob("*.jsonl")}
    assert written == {"OrderResult", "Zzz"}, "every entry is accounted for, readable or not"

    # And the one it could not read says so, by name, on the channel FR-17
    # already defines — rather than vanishing with the rest of the jar.
    [named] = result.uncovered
    assert named.startswith("com/acme/orders/Zzz.class: ")

    document, facts = read_fact_file(subtree / "com" / "acme" / "orders" / "Zzz.jsonl")
    assert facts == [] and document.partial is True
    assert document.partial_reason is not None

    good, good_facts = read_fact_file(subtree / "com" / "acme" / "orders" / "OrderResult.jsonl")
    assert good_facts and good.partial is False


def test_a_library_that_cannot_be_scanned_does_not_take_the_module_with_it(
    tmp_path: Path, library: LibraryRoot
):
    """A dependency nobody can open does not make the module's own facts wrong,
    and they are already on disk by the time the library is reached. So a
    library scan that fails is a gap about THAT library — recorded, named, and
    survived — while the module's own scan failing stays what it always was:
    the analysis failing.

    The good library beside it still lands, which is the half that says the
    loop CONTINUES rather than merely not crashing."""
    missing = LibraryRoot(
        coordinate="com.example:gone",
        version="1.0.0",
        archive=tmp_path / "repository" / "gone-1.0.0.jar",
    )

    result = _analyzed(tmp_path / "run", (missing, library))

    assert result.report.coverage["documents"] > 0
    [reported] = result.libraries_not_scanned
    assert reported.startswith("com.example:gone: ")
    assert (tmp_path / "run" / "facts" / "lib" / "com.example" / "orders-soap-client").is_dir()


@pytest.mark.pins("analyze.EVERY-existing-output-directory-is-scanned")
def test_every_existing_output_directory_is_scanned_and_a_missing_one_is_skipped(
    tmp_path: Path,
):
    """Gradle's `classesDirs` is a SET — one directory per compiling plugin — and a
    Kotlin JVM project reports `build/classes/java/main` first, which a Kotlin-only
    build never creates. Scanning only the first entry refused every such module, and
    on a project with both languages would have silently dropped one language's
    classes. Every directory that exists is scanned into the same fact tree; one that
    does not exist holds no classes and is skipped, not an error (OI-273 round 2)."""
    root = tmp_path / "run"
    # Two classes directories holding different classes of one module, the way
    # `build/classes/java/main` and `build/classes/kotlin/main` do — real bytecode from
    # the `orders-soap-client` fixture, split between them.
    compiled = REPO / "fixtures" / "orders-soap-client" / "target" / "classes"
    package = Path("com") / "example" / "billing"
    split = {"java-main": "BillingPort.class", "kotlin-main": "ConflictingOrderException.class"}
    for directory, name in split.items():
        (tmp_path / directory / package).mkdir(parents=True)
        (tmp_path / directory / package / name).write_bytes(
            (compiled / package / name).read_bytes()
        )
    module = replace(
        _module(root, ()),
        output_dirs=(tmp_path / "never-built", tmp_path / "java-main", tmp_path / "kotlin-main"),
    )
    root.mkdir(parents=True)
    workspace = DuckDbWorkspace(root / "ws.duckdb")
    try:
        analyze(
            path=root,
            workspace=workspace,
            detectors=[_FakeDetector(module)],
            scanners=[AsmScanner(extractor_jar())],
            catalogs=_EmptyCatalogs(),
            fact_root=root / "facts",
            progress=NullProgress(),
        )
    finally:
        workspace.close()
    written = {path.stem for path in (root / "facts").rglob("*.jsonl")}
    assert {"BillingPort", "ConflictingOrderException"} <= written, sorted(written)


@pytest.mark.pins("analyze.an-UNPUBLISHED-library-root-writes-dots-not-maven")
@pytest.mark.pins("analyze.an-UNPUBLISHED-library-root-has-its-own-fact-subtree")
def test_an_unpublished_sibling_is_scanned_under_its_module_id_with_dots(tmp_path: Path):
    """A Gradle sibling with no group has no coordinates (OI-273 round 2): its classes
    are read like any sibling's, every document records its module id as `origin`, and
    its symbols carry `. . .` — the same identity they have when that sibling is analysed
    as a module of its own — never a `maven` package spelled out of a build path."""
    compiled = REPO / "fixtures" / "orders-soap-client" / "target" / "classes"
    package = Path("com") / "example" / "billing"
    split = {"app": "ConflictingOrderException.class", "lib": "BillingPort.class"}
    for directory, name in split.items():
        (tmp_path / directory / package).mkdir(parents=True)
        (tmp_path / directory / package / name).write_bytes(
            (compiled / package / name).read_bytes()
        )
    # The ROOT project of a build, the one no-group sibling Gradle produces by default: its
    # module id is its bare name, with no `:` in it (fix round 1, review M2 — this aborted
    # the whole reactor with "not a library coordinate: 'Acme'").
    sibling = LibraryRoot(coordinate="Acme", version=".", archive=tmp_path / "lib", package=".")
    root = tmp_path / "run"
    root.mkdir()
    module = replace(
        _module(root, (sibling,)),
        module_id="Acme:app",
        coordinates=".",
        version=".",
        output_dirs=(tmp_path / "app",),
    )
    workspace = DuckDbWorkspace(root / "ws.duckdb")
    try:
        analyze(
            path=root,
            workspace=workspace,
            detectors=[_FakeDetector(module)],
            scanners=[AsmScanner(extractor_jar())],
            catalogs=_EmptyCatalogs(),
            fact_root=root / "facts",
            progress=NullProgress(),
        )
    finally:
        workspace.close()
    fact_root = root / "facts"
    document, symbol = (
        json.loads(line)
        for line in next((fact_root / "lib").rglob("BillingPort.jsonl"))
        .read_text(encoding="utf-8")
        .splitlines()[:2]
    )
    assert document["origin"] == "Acme"
    assert symbol["symbol"].startswith("sextant-jvm . . . com/example/billing/BillingPort#")


@pytest.mark.pins("analyze.ONE-scan-over-every-output-directory")
def test_a_module_split_across_output_directories_reads_every_type_header(tmp_path: Path):
    """A module with Java and Kotlin output has two classes directories. Scanned one run per
    directory, each run wrote the one `__type_headers__.jsonl` and the last overwrote the first,
    so the headers only the other directory's classes named were lost, and each run counted the
    other directory's own types as "found in no archive" — the document's coverage line stated
    4 read / 3 not found where the truth was 12 / 9 (review M1). The headers a module's output
    names are the same whether its classes sit in one directory or two."""
    advice = compile_fixture(REPO / "fixtures" / "orders-advice")
    module = MavenDetector().detect(advice).modules[0]
    whole = module.output_dirs[0]
    package = Path("com") / "acme" / "advice"
    for directory, name in (
        ("java-main", "OrderController.class"),
        ("kt-main", "OrderAdvice.class"),
    ):
        (tmp_path / directory / package).mkdir(parents=True)
        (tmp_path / directory / package / name).write_bytes((whole / package / name).read_bytes())
    split = replace(module, output_dirs=(tmp_path / "java-main", tmp_path / "kt-main"))

    def headers(analysed: ModuleModel, root: Path) -> str:
        root.mkdir()
        workspace = DuckDbWorkspace(root / "ws.duckdb")
        try:
            analyze(
                path=root,
                workspace=workspace,
                detectors=[_FakeDetector(analysed)],
                scanners=[AsmScanner(extractor_jar())],
                catalogs=_EmptyCatalogs(),
                fact_root=root / "facts",
                progress=NullProgress(),
            )
        finally:
            workspace.close()
        return (root / "facts" / "__type_headers__.jsonl").read_text(encoding="utf-8")

    one = headers(module, tmp_path / "one")
    two = headers(split, tmp_path / "two")
    assert one.count("\n") > 2, one
    assert two == one
