# Python, find the code: implementation plan

**Goal:** the import lines say which libraries a module uses and which folders its imports start from.

**Spec:** `docs/superpowers/specs/2027-01-01-python-find-code-design.md` (approved 2027-01-01).

**Architecture:** one unit, `ingress/detect/python_imports.py`, reads import lines for the detector,
with `absolute_imports` of `extract/python/import_roots.py`. The detector hands over libraries and
import folders through the fields it has (`dependency_*`, `source_roots`). Execution: native, tests
first, one pull request for all three parts (user, 2027-01-01).

**Changed while built:** the scanner, not the detector, finds the folders (Tasks 5 and 6):
`import_folders.py` and `file_names.py`, beside D3's `import_prefix`, which stays where it is.

## Global constraints

- No library, framework or tool is named in the engine. No new fact key, no new catalog word.
- Nothing main finds may be lost; a changed name or path is checked against the source.
- Test code is no evidence: the scanner's own rule (`PytestCollection`), not a second one.
- One large job at a time. Time and memory are reported, and tuned later (user, 2027-01-01).

## Review focus

- `from google.cloud import storage` is no use of `google-cloud-pubsub`: both share a folder.
- A module's own `celery.py` at its import root is its own file, not the library.
- A file that is no Python, or cannot be read, stops nothing.
- An import only in test code brings no library.
- A library that is declared or installed keeps today's note and version.

## Part 1 (pull request 1): a library that is imported is used

### Task 1: which libraries the import lines name
- Create `src/sextant/ingress/detect/python_imports.py`:
  `imported_libraries(files: Sequence[Path], import_roots: Sequence[Path], libraries: Sequence[LibraryRoot]) -> dict[str, tuple[Path, int]]`:
  each library one of `files` imports, with the first file and line.
- A library is imported where the dotted name, or a front part of it, is a FILE its `RECORD` lists
  (a shared folder such as `google/` is none). An import whose first name is at an import root is
  the module's own.
- Only a file with an import line that holds a first name of a library is parsed (GUIDELINES 8.7).
- `import_roots.py`: `_absolute_imports` becomes `absolute_imports`.
- Tests in `tests/ingress/test_python_imports.py`, one for each line of the review focus.

### Task 2: the detector hands them over
- `python_environments.py`: `held_libraries(copy) -> tuple[LibraryRoot, ...]`, each library of the copy.
- `python.py::_module_of`: the libraries of the copy that are not declared, not installed and not
  required by one that is, go through Task 1; each one found is asked for as a declared one is.
  Note: `boto3 is in no build file that was read, but app.py:3 imports it: read from Sextant's copy of 1.45.11`.
- Tests: coordinates and archives; what it requires comes with it; the note; the three refusals.

### Task 3: the proof project
- `tests/e2e/test_library_copy.py`: the program of `fixtures/library-copy` with every dependency
  taken out of its `pyproject.toml` gives the same rows.

### Task 4: documents and measurement
- M02 (reads `.py`), M03, spec 2026-12-31 section 5, spec 2026-11-06 3e, the scenario row, COVERAGE
  where it says "declares".
- The faults of main that the trial found go to Plane and `docs/open-issues.md`.
- The 23 projects and the field pins, main against the branch; Home Assistant; full suite; one
  independent review.

## Part 2 (pull request 2): an import folder below the root

### Task 5: the folders the import lines prove
- `python_imports.py`: `import_folders(...)`, the rule of 5b: the whole name, nearest folder above
  the file, elsewhere only where proved; a package folder only where one part imports another.
  D3's upward rule (`import_prefix`) moves here, and the scanner takes the answer from the detector.
### Task 6: one name for each file
- The scanner names a file from its deepest import folder (5c); two files with one name, and a file
  also imported by its long name, keep the long name. Both spellings reach the file.
### Task 7: proof, documents, measurement as Task 4.

## Part 3 (pull request 3): Python files in no module

### Task 8: the module at the repository root
- `accepts` and `detect`: 5d, and a Java module in the same folder leaves the note of today.
### Task 9: proof, documents, measurement as Task 4.

## Principles check

- **Generic:** the import line is the only evidence. **Reuse:** `absolute_imports`, `record_files`,
  `copied_libraries`, `PytestCollection`. **Java:** a `provided` dependency; a source root from the
  `package` line (`docs/value-reading-scenarios.md`, "Code that is not there").
- **Single responsibility:** reading import lines is one unit; the detector decides, the scanner names.
