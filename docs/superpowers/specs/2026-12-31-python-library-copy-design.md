# Python: a library that is not installed is read from Sextant's copy

Date: 2026-12-31. State: APPROVED by the user (source files, not type files).

## 1. Goal

Sextant knows a catalogued Python library (`boto3`, `aiokafka`, `django`) also where the scanned
project has no installed environment. Today such a library has no symbols, so its routes, topics
and calls are lost, or wrong.

Looked up: a library that a project uses → `value-reading-scenarios.md` row "Code that is not
there" ("A library that a project uses IS there"), and the row for a library that writes no types
(approved 2026-12-23: the project's own, else the library's, else the copy in Sextant). In Java the
same role is the classpath: Maven gives every jar, the transitive ones too.

## 2. What was measured

All runs on the head of #192, one run each.

| project | libraries not installed (today) | with the copy |
|---|---|---|
| a test project, one or two uses of each of 18 libraries | 1 endpoint | 36 of 36 |
| netbox (without one data file, OI-686) | 144, and their paths are wrong | 1,231 |
| zentral | 28 | 1,590 |

Example of a wrong answer today, netbox: `/aggregates`, with no method. With the copy:
`GET /api/ipam/aggregates/`, its `<prefix>` as `partial`.

I read 14 rows of each of the two projects, drawn at random, and saw no wrong one. I have not
compared them with an independent reading of the code.

**Is one version good for projects that pin another?** Projects with an installed environment were
run as they are, and with the catalogued libraries replaced by the newest version:

| project | installed there | copy | endpoints | owners of calls in the project's code |
|---|---|---|---|---|
| ctfd | Flask 2.1.3, boto3 1.35 | 3.1.3, 1.45 | 281, identical | 26 of 1,476 lost |
| dispatch | FastAPI 0.115, Starlette 0.46 | 0.170, 1.11 | 305, identical | 0 of 2,894 lost |
| tecken | Django 5.2 | 6.1 | 73, identical | 0 of 370 lost |

So the newest version is a good answer for these, and the installed one is still better. The older
versions of boto3, aiokafka, confluent-kafka and kafka-python are not tested yet.

## 3. Approaches

- **A. Type files only** (`.pyi`, made by a tool). About 5 MB. It gives the 36 endpoints also. But
  a type file has no code: on tecken it gave 6 endpoints too many, because
  `admin.site.unregister(User)` could not find what Django's own code registers. On ctfd it lost 77
  owners, not 26.
- **B. The library's own `.py` and `.pyi` files. Recommended.** The same files an installation has,
  so the same reader gives the same answer. 31 MB, 7 MB packed. (typeshed in Sextant is 28 MB.)
- **C. Download the project's own versions, as Maven does with `--allow-resolve`.** Exact versions,
  every library. The ruling of 2026-11-06 says nothing is downloaded for Python. I do not propose
  to change it.

I told you before that I would ship type files. The measurement changed that: B is more correct,
and needs less new code.

## 4. Design

**4a. The copy.** `src/sextant_libraries/` (planned as `resources/libraries/`; moved beside the
package because every check of Sextant's own code walks `src/sextant`) is laid out as a `site-packages` folder: each library's
folder, and its `*.dist-info` with `METADATA`, `RECORD` and the license. It holds the 18 libraries
that have a catalog, and the four whose classes they hand out (`starlette`, `werkzeug`, `botocore`,
`pydantic`). Test, locale and generated protobuf files are left out. A script makes it from a list
of pinned versions with their wheel hashes. Nothing in it is ever run.

**4b. Where a library is read from**, first match:
1. the project's installed environment, as today;
2. Sextant's copy, where the project declares the library, or another library of the copy that the
   project declares needs it.

The reader is the same one for both: a distribution in a `site-packages` folder. The existing type
packages (`django-stubs`, `types-boto3`, typeshed) are used on top, as today.

**4c. Installed, but not declared.** Today `import requests` gives nothing where only another
library declares `requests`, although it is installed. In Java a transitive jar is on the
classpath and counts. Python takes the same rule: every distribution of the environment is one of
the module's libraries, for the reader and for the choice of catalogs. Seen in most modules of
radio-transcription, and in dispatch, mealie and polar (`starlette`). The gain is not measured yet.

**4d. What is reported.** The version the project uses is not known, so a symbol from the copy has
the version `.`, and its `origin` names the copy (`flask@3.1.3, Sextant's copy`). The note changes
from `flask is not installed in the scanned environment` to `flask is not installed: read from
Sextant's copy of 3.1.3`.

**4e. Cost.** Library files are read only where a name leads to them, as today. The list of the
copy's import names is read once per scan. The cache key gets the copy's list of versions. Limit:
Home Assistant within +10 %.

No new fact key, no new catalog word, no library name in the engine.

## 5. What stays open

- **Home Assistant as a library** (a custom integration outside its repository) is not in the copy:
  about 16,000 files.
- A library that is neither declared nor installed stays unread, as Java code does with no such jar.
  **Changed by the user 2027-01-01** (`2027-01-01-python-find-code-design.md` §5a): it is read from
  the copy where the module imports it.
- A library without a catalog (`sqlalchemy`) stays unread where it is not installed.
- A security scanner that lists files may report an old library version in Sextant's wheel. The
  files are data, and each Sextant release can renew them.

## 6. Parts

1. The copy, 4a, 4b and 4d.
2. 4c.

Each is its own pull request, tests first: the test project of section 2 with and without an
environment must give equal rows; then the field projects and Home Assistant against main.

## Principles check

- **Generic:** one rule for every library; a new catalog adds one line to the version list.
- **Reuse:** the reader of installed libraries, unchanged; no second reader.
- **Same as Java:** a library that is used is there, transitive ones too
  (`docs/value-reading-scenarios.md`, row "Code that is not there"). No new code shape is read.
- **Correct before count:** the installed version always wins; the unknown version is said.
- **Single responsibility:** `library_files.py` decides where a file comes from; only it changes
  for 4b. The detector states what is installed (4c).
