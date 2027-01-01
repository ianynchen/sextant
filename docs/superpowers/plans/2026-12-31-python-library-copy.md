# Python library copy: implementation plan

**Goal:** a declared Python library that is not installed is read from Sextant's copy of its source.

**Spec:** `docs/superpowers/specs/2026-12-31-python-library-copy-design.md` (approved 2026-12-31).

**Architecture:** the detector, which states what is installed, hands the scanner a `LibraryRoot`
in the copy for each declared library that is not installed, and for what such a library requires.
The reader of installed libraries reads it unchanged; it only says "version not known" and names
the copy as the origin. Execution: native, tests first.

## Global constraints

- An installed library always wins. No library is named in the engine.
- No new fact key, no new catalog word. Nothing of the copy is run.
- Home Assistant within +10 % of main. One large job at a time.

## Ruling on the place

The copy is `src/sextant_libraries`, beside the package and not in `resources/`: every check of
Sextant's own code (size, layers, language words, types) walks `src/sextant/**/*.py`, and the copy
is not Sextant's code. It ships in the same wheel.

## Part 1 (pull request 1)

### Task 1: the copy
- Create `scripts/copy_libraries.py`, `src/sextant_libraries/libraries.in` (22 names),
  `src/sextant_libraries/libraries.txt` (versions and hashes, `uv pip compile`), and the files.
- The script installs the list with hashes in a temporary folder and copies `.py`, `.pyi`,
  `py.typed` and each `*.dist-info` (METADATA, RECORD of the kept files, licenses). Left out:
  `tests`, `locale`, `*_pb2.py`.
- `resources.libraries_dir()`. Ruff and mypy leave the folder out; the wheel holds it.
- Test: each listed library has its METADATA, a RECORD whose files exist, and a license file.

### Task 2: the detector hands the copy over
- `python_environments.py`: `distributions(site_packages) -> dict[str, str]`, split from
  `read_environment`; `required_by(site_packages, names) -> set[str]` from `Requires-Dist`, a
  requirement of an extra left out.
- `python.py::_module_of`: archives = installed, then the copy. `dependency_versions` stays what is
  installed. Note: `flask is not installed: read from Sextant's copy of 3.1.3`.
- Tests: declared and not installed; installed wins; what a library requires; an unknown library
  keeps today's note; no environment at all.

### Task 3: the reader says what it does not know
- `library_files.py`: a library of the copy has the version `.` in its symbols and the origin
  `flask@3.1.3, Sextant's copy`. `identity` holds the real version.
- Test: owner, origin and version of a call on a class of the copy.

### Task 4: the proof project
- `tests/application/test_library_copy.py`: the 18 libraries, no environment, the 36 rows.

### Task 5: documents and measurement
- M03, ARCHITECTURE, D01 (reuse key), scenario row, COVERAGE where it says "installed".
- Field pins, Home Assistant, the 12 services; full suite; one independent review.

## Part 2 (pull request 2)

### Task 6: every installed library is one of the module's
- `_module_of`: `dependency_coordinates`, `dependency_versions` and archives hold every distribution
  of the environment, and the copy's required ones, as Maven's classpath does.
- The copy's required ones include those of an extra the project names (`fastapi[all]` brings
  `httpx` and `pydantic-settings`): the build file's reader drops the extra's name today.
- Measured on radio-transcription, dispatch, mealie, polar and Home Assistant.

## Review focus

- A project with an environment that lacks one library: both places in one scan.
- A project module with the name of a library of the copy: the project's own module wins.
- A namespace folder (`google`) held partly by the environment and partly by the copy.
- A second scan reuses facts only where the copy's versions are the same.

## Principles check

As in the spec; row "Code that is not there" of `docs/value-reading-scenarios.md`. Single responsibility: the detector decides what is there, `LibraryFiles` where a
file comes from, the script what the copy holds.
