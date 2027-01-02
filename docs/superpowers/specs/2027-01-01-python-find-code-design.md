# Python: what the code imports says where the code and its libraries are

Date: 2027-01-01. State: APPROVED (user, 2027-01-01, after the trial). The user agreed to the order on 2027-01-01 (find the code
first, then the value rules; correct and complete first, speed and memory later).

## 1. Goal

Sextant does not read a part of the Python code, because a project file does not say where that
code, or its library, is. The code itself says it, in its import lines. Three causes:

1. **A library that no project file declares.** AWS Lambda supplies `boto3`, so DataDog does not
   list it. `boto3.client("sqs")` names nothing.
2. **Imports that start in a folder below the module folder.** In insights-rbac the code is in
   `rbac/`, beside `manage.py`, and says `from api.tasks import ...`.
3. **Python files in no module.** IntelOwl keeps its lists in `requirements/`, a folder with no
   code, so 997 of its 1,014 files are only a note.

## 2. What was measured

54 readable topic and queue calls in 23 new projects, names written first by independent readers:

| | names found |
|---|---|
| main | 11 |
| main, with folder, library and module corrected by hand on copies | 29 |
| a throwaway trial of this design, on the projects as they are | 29 |

The trial ran from start to end on the 23 projects and on 49 others that the design changes:

- The 23 projects: 987 answers of main, 1,152 of the trial. All 72: about 6,790 and 7,480.
- Home Assistant: the same 376 rows. 758 s, main 649 s (one run each).
- IntelOwl: no HTTP endpoint before, 351 after.
- No correct answer of main was lost. Some became exact: zentral `/<prefix>task_result/...` is now
  `/api/task_result/...`.
- Every literal part of each new path is in the source of its project (Django admin paths hold the
  model name in small letters).
- Two projects could not be compared: main does not finish emblem and turbinia in 25 minutes.

Some answers of today are WRONG, not only missing: insights-rbac gives the Celery task
`rbac.api.tasks.cross_account_cleanup`, and the program calls it
`api.tasks.cross_account_cleanup`. This design corrects it. The same project's internal URLs also
lose `/_private`; that needs the value rules, not this design.

How often, in 101 Python projects (25,364 files; Home Assistant not counted; many were chosen
because they use queues, so this is not a fair sample of all Python):

| cause | projects | size |
|---|---|---|
| a library of Sextant's copy is imported and not declared | 36 | 922 imports or more |
| imports start below the module folder | 31 | 5,007 imports, 55 folders |
| Python files in no module | 21 | 1,199 files |
| at least one of them | 59 | |

## 3. Looked up

- The folder imports start from; a library the runtime supplies: searched "import root",
  "manage.py", "declared library" in `docs/value-reading-scenarios.md`: no row. Nearest row:
  "Code that is not there" ("A library that a project uses IS there").
- Same roles in Java: the source root, which a file's `package` line proves; a Maven `provided`
  dependency, which the server supplies and which is on the classpath.
- Existing mechanism: the import root that a module's own imports prove (D3, 2026-12-03). It moves
  the root UP from the module folder. This design lets the same proof move it DOWN.

Two approved rules change: "a library that is neither declared nor installed stays unread"
(2026-12-31, section 5) and "a folder of `.py` files with no project file is listed, not analysed"
(2026-11-06, 3e).

- Another tool: Pyright does the same as its last step. It looks for an absolute import in the
  folder of the importing file, then in each parent folder up to the root
  (`docs/import-resolution.md`, step 6). 5b is stricter: each imported member must be there too.

## 4. Approaches

- **A. The import lines decide. Recommended.** One rule for every project, framework and way to
  deploy. It reads what the program itself must satisfy to run.
- **B. Deployment files decide** (`PYTHONPATH` in a Dockerfile, `handler` in Terraform or SAM,
  `manage.py`). Exact where a file states it, but each tool needs its own reader. Measured: for 28
  of 57 import folders, no such file even names the folder on a line that could state it. The
  other 29 are an upper limit: some of those lines only contain the same word. The large
  applications are mostly among the 29.
- **C. The user writes the folders in `.sextant.yml`.** Exact and small. Every user must do it, and
  until then the answers stay wrong with no sign of it.

## 5. Design

An absolute import is looked for in this order. The first place that holds it is the answer:

1. the module's import folders, as today;
2. the standard library, an installed library, a declared library, as today;
3. **new:** Sextant's own copy, where the library is not declared;
4. **new:** a folder of the module, below its root, by the rule of 5b.

Corrected in review: 4 comes before 3. Nothing but the import line says that the project uses a
library of step 3, and where the project has a file with all that the line takes (its own
`service/kafka/producer.py`), the line says that file.

**5a. A library that is imported is used.** It counts as one of the module's libraries: for the
types, and for the choice of catalogs. A note says it: `boto3 is not declared, the code imports it:
read from Sextant's copy of 1.45.11`.

**5b. An import folder below the root.** Folder D holds an import only where the WHOLE name is
there: the file, and each member that the code takes from it.
- `from graphql import GraphQLError` in saleor: saleor has its own folder `graphql`, which has no
  `GraphQLError`. So D does not hold it. The name stays the library's.
- A file never proves itself: `arango.py` says `from arango import ArangoClient`. That member comes
  from the library, so it does not count.
- **A folder that is a package (it has `__init__.py`) is normally no import folder.** It counts only
  where one part of it imports ANOTHER part. Home Assistant's `components/kaleidescape` says
  `from kaleidescape import ...` and means the library; its own folder has the same name and the
  same members. The first form of this rule took the folder and would have renamed hundreds of
  files. The price: socorro's `webapp` (111 imports) stays as it is today.
- D is the nearest folder above the file that holds the name (Python starts at the folder of the
  program that runs). A file elsewhere in the module may use D only where imports below D proved it
  already: zentral's `ee/server/...` imports `realms...`, which is in `server/`.
- Where no folder, or more than one, qualifies: the name stays unknown, as today.

**5c. The name of a file starts at its import folder**: `api/tasks`, not `rbac/api/tasks`. That is
the name the program uses for a task, a settings module or an `include("...")`. Files below a
package folder keep the long name, as mypy and pytest name them from `__init__.py`. Two exceptions
keep the long name too, and then both spellings lead to the same file: the code also imports the file by
its long name; or two files would get the same name (salmon has four `app.py`, each in its own
folder).

**5d. Python files in no module are one module**, at the root folder of the repository, with no
coordinates, as D00 already states for code with no build file. Its libraries come from 5a, its
folders from 5b. The modules that are found today do not change. Where a module of another
language is in that root folder, the files stay a note: a Java project with two helper scripts
keeps its module id and its results folder. Test code stays out, as today.

**Where it goes.** The detector reads the import lines for the libraries (`python_imports.py`),
because they choose the catalogs before the scan: M02 changes. The scanner finds the folders
(`import_folders.py`), where the upward rule of D3 already is, because the libraries come first and
do not depend on them (decided while it was built). No new fact key, no new catalog word, no library or framework name in the engine.

## 6. How it is proved

- Tests first, with invented names: each cause, each rule of 5b and 5c, and each refusal.
- The 54 calls, same answer keys: 29, as in the trial. Each difference is explained.
- **Nothing found today may be lost.** Every project here, main against the branch. A row may
  change only its name or its path by 5c, and each such change is checked against the source.
- New rows: samples from each project are checked against the source. Wrong rows count first.
- Java and Kotlin projects: identical.
- Home Assistant to the end, names compared. Time and memory are reported, and tuned later.

## 7. What stays open

- 33 imports in the 101 projects name a folder that no other import proves (a Lambda layer, for
  example). They stay unknown, and a note names them.
- One doubtful hit is known: a test lambda of automated-security-response imports `cfnresponse`,
  which AWS supplies; the project has a file of that name with the same members.
- An import of another module of the same repository (OI-597).
- A library that is not in Sextant's copy and not installed stays unread.
- A `sys.path` change is still not followed; 5b finds many of those folders without it.
- The 25 other calls of the 54: the value rules, which are the next step.

## 8. Parts

(1) 5a; (2) 5b and 5c; (3) 5d. One pull request for all three (user, 2027-01-01: "One PR for all").

## Principles check

- **Generic:** one rule, "the import line is the evidence"; nothing names a framework or a tool.
- **Reuse:** the proof of D3, the library copy, the module with no build file (D00).
- **Same as Java:** source root from the `package` line; `provided` dependency on the classpath
  (`docs/value-reading-scenarios.md`, row "Code that is not there", gets both roles).
- **Correct before count:** the whole name must be there; more than one answer is no answer.
- **Single responsibility:** one unit reads import lines; the detector and the scanner ask it.
