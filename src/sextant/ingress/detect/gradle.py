"""`GradleDetector` (2M design §1): sibling of `MavenDetector`, but where Maven
reads its build file directly, Gradle has no such file to read — the model a
`build.gradle(.kts)` describes exists only once Gradle itself has evaluated
it. So this detector LEARNS the build by running the target repository's own
`./gradlew`, driven by a read-only init script packaged beside this module
(`sextant-model.init.gradle`). Each project's own task writes that project's
records, and the root project's task names every project, all into a
`-P`-named folder (Android design M4) — never stdout, which Gradle itself,
the target build's own scripts, and JVM warnings all pollute. `_assemble`
joins the files into one document.

**Honesty (2M design §1a).** Invoking `./gradlew` executes the target
repository's own build code — the same trust already extended when the
fixture suite compiles Maven fixtures with `mvn` (build plugins are code).
Sextant adds no sandbox around that. Nor is this detector filesystem-read-only
for the target the way `MavenDetector` is: Gradle writes `.gradle/` state
into the repository it runs against and may start a background daemon. And
the probe is not cheap or narrowly scoped (2M Task 3 fix round 1, I4): the
init script's `sextantModel` task in EVERY source-set-owning project depends
on that project's own `classes` task, so one invocation compiles the ENTIRE
target build — every
project, including ones the CLI will go on to skip-list — and takes however
long that full compile takes. Gradle runs with `--continue` (Android design
M5), so a project whose build fails does not stop the others: that project,
and each project that needs it, is skipped with Gradle's own reason, and the
other projects are read.

**Boundaries, stated where they arise (2M design §1c, widened by fix round
1).** A composite build (`includeBuild`) is invisible to `allprojects` —
`gradle.includedBuilds` names what was excluded, and a non-empty list
becomes a detect note (I1) rather than a silent absence. A root project that
carries its own source alongside subprojects loses that source the same way
an aggregation-only POM's own element does (2M design §2) — also a detect
note now (I2), never silent. An Android project is read through the Android
Gradle Plugin's own variant API (its release variant, or its only variant;
one module per product edition), and a part built for several platforms
through its JVM and Android versions; both give one module for each version
that compiles to JVM bytecode. `buildSrc` convention-plugin
SOURCES are never read — the init script reads the EVALUATED model, so a
convention plugin's effects on a project (its extra source sets, its applied
plugins) are visible, but `buildSrc/src` itself is not. A Gradle version too
old to run this init script fails with Gradle's own error — the same generic
build-configuration refusal every other build failure gets, needing no
special case here.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any

from sextant.application.ports.detector import RepositoryModel
from sextant.ingress.detect.gradle_model import _repository_model

_SETTINGS_FILES = ("settings.gradle.kts", "settings.gradle")
_SINGLE_MODULE_BUILD_FILES = ("build.gradle.kts", "build.gradle")

_INIT_SCRIPT_RESOURCE = ("ingress", "detect", "sextant-model.init.gradle")

_WRAPPER_FALLBACK_NOTE = "no ./gradlew wrapper at the repository root; used `gradle` on PATH"


# A stable SUBSTRING of Gradle's own wording for an offline dependency
# refusal (2M design §4), verified live against Gradle 9.7.1: "No cached
# version of <coordinate> available for offline mode." Gradle's own words
# carry the reason (DR-6); this is only the substring this detector
# recognises to decide whether an online retry is worth offering.
_OFFLINE_REFUSAL_SUBSTRING = "available for offline mode"

# The same refusal for a PLUGIN (OI-273 fix round 1). Offline, a plugin Gradle has never
# cached reports "Plugin [id: ...] was not found in any of the following sources", its
# plugin-repository line reading "could not resolve plugin artifact '<id>:<id>.gradle.
# plugin:<version>'" — measured on Gradle 8.14.1 and 9.5.0 — and never the dependency
# wording above. The first attempt is always offline, so the cache is all it consulted.
_OFFLINE_PLUGIN_REFUSAL_SUBSTRING = "could not resolve plugin artifact"

# Gradle's own build-failure banners: printed only once the build ENGINE ran, so either
# one proves the distribution was there (OI-273 fix round 1). A wrapper that
# downloaded the distribution successfully prints `Downloading https://...` first, and the
# build may then fail for any reason of its own. One failed task gives the first banner;
# with `--continue`, two or more failed tasks give the second, "Build completed with 2
# failures." (Task 1 fix round 1, measured on Gradle 9.7.1).
_BUILD_FAILURE_BANNERS = (
    "FAILURE: Build failed with an exception.",
    "FAILURE: Build completed with ",
)

# The line that starts Gradle's own message for one failed task (Android design M5),
# measured on Gradle 9.7.1. Gradle 9 writes "(registered by plugin class '...')" after the
# task path, so only the start of the line is matched.
_FAILED_TASK = re.compile(r"^Execution failed for task '([^']+)'")

_OFFLINE_PARTS_NOTE = (
    "some parts need dependencies that are not in the local Gradle cache; "
    "--allow-resolve lets Gradle download them"
)

# Positive evidence that Gradle's OWN wrapper bootstrap — never Gradle's real
# build engine — produced this output (2M Task 3 fix round 1, C2). Verified
# live against Gradle 9.7.1: a wrapper pointed at a distribution version that
# 404s prints `Exception in thread "main" ... at org.gradle.wrapper.Download
# ...`, never the build-failure banner. Checking for the banner's ABSENCE
# alone (this detector's first cut) misclassified every OTHER pre-Gradle
# failure the same way — verified live with a bad `JAVA_HOME`, which prints
# neither the banner nor any of these substrings, and correctly falls
# through to the verbatim class-3 refusal instead of being read as "the
# distribution is absent".
_WRAPPER_BOOTSTRAP_SUBSTRINGS = (
    "org.gradle.wrapper.",
    "Downloading https",
    "Could not create local gradle distribution",
)


class MissingInitScriptError(FileNotFoundError):
    """Sextant's own Gradle probe is not where the install put it."""


def _init_script() -> Path:
    """The packaged init script, resolved through the installed package (2M
    Task 3 fix round 1, I7) — the same reasoning `sextant.resources`
    already states for the catalogs/extractor/instructions (a version
    mismatch cannot happen when a resource travels with the code that reads
    it), without importing that module: the import-linter layering contract
    (`cli -> ingress|... -> application -> domain`) puts `cli` OUTSIDE
    `ingress`, so a detector may not import it."""
    path = Path(str(resources.files("sextant"))).joinpath(*_INIT_SCRIPT_RESOURCE)
    if not path.is_file():
        raise MissingInitScriptError(f"the Gradle init script is not at {path}")
    return path


def _compose_argv(
    gradle_command: list[str], init_script: Path, out_dir: Path, offline: bool
) -> list[str]:
    """The composed argv (2M design §1, pinned): `<gradle> --init-script
    <ours> --no-configuration-cache --continue -q sextantBuild sextantModel
    -Psextant.outDir=<tmpdir>`, with `--offline` prepended for the first
    attempt only — network posture is the ONE thing that differs between the
    two attempts `detect` may make. `sextantModel` runs in every project, each
    reading only its own configurations (Android design M4); `--continue` lets
    the other projects finish when one fails (M5)."""
    argv = [*gradle_command]
    if offline:
        argv.append("--offline")
    argv += [
        "--init-script",
        str(init_script),
        "--no-configuration-cache",
        "--continue",
        "-q",
        "sextantBuild",
        "sextantModel",
        f"-Psextant.outDir={out_dir}",
    ]
    return argv


def _distribution_absent_message(path: Path, output: str) -> str:
    """Cold-start taxonomy class 1 (2M design §1): the wrapper distribution
    itself is absent and must be downloaded before ANY task can run —
    `--offline` never governs this, so it is reported distinctly from a
    dependency refusal. Names the wrapper properties file where one exists
    (the `gradle`-on-PATH fallback has none to name), and carries Gradle's
    own output too (2M Task 3 fix round 1, C2) — DR-6 applies to this class
    exactly as it does to the other two; naming the file alone dropped
    Gradle's own words on the floor."""
    properties = path / "gradle" / "wrapper" / "gradle-wrapper.properties"
    named = (
        f"Gradle distribution not present — {properties} names a distribution "
        "Gradle could not obtain before running any task"
        if properties.is_file()
        else "Gradle distribution not present — Gradle could not start before running any task"
    )
    return f"{named}:\n{output.strip()}"


def _is_distribution_absent(output: str) -> bool:
    """Wrapper-bootstrap evidence, and no sign the build engine ever ran: the banner
    alone was this detector's first cut and misread a bad `JAVA_HOME` (fix round 1, C2);
    the bootstrap substrings alone misread a SUCCESSFUL download followed by a build
    failure (OI-273 fix round 1). Both together."""
    if any(banner in output for banner in _BUILD_FAILURE_BANNERS):
        return False
    return any(substring in output for substring in _WRAPPER_BOOTSTRAP_SUBSTRINGS)


def _is_offline_refusal(output: str) -> bool:
    """Something the local cache lacked and the network might have — a dependency or a
    plugin — and so worth the one online retry `--allow-resolve` permits."""
    return _OFFLINE_REFUSAL_SUBSTRING in output or _OFFLINE_PLUGIN_REFUSAL_SUBSTRING in output


def _read_json(out_file: Path) -> Any:
    """The init script's own JSON, read back — wrapped into a named refusal
    for two escape hatches a zero exit code does not rule out (2M Task 3 fix
    round 1, I6): a `sextantBuild` name collision or an overriding build
    script could exit 0 without ever running OUR task's `doLast`, leaving no
    file to read at all; and the file that IS there might not parse."""
    try:
        text = out_file.read_text(encoding="utf-8")
    except FileNotFoundError as missing:
        raise ValueError(
            f"gradle exited successfully but wrote no model to {out_file} — the target "
            "build may have overridden the sextantBuild task"
        ) from missing
    try:
        return json.loads(text)
    except json.JSONDecodeError as malformed:
        raise ValueError(f"gradle wrote invalid JSON to {out_file}: {malformed}") from malformed


def _project_file_name(project_path: str) -> str:
    """The file a project's own `sextantModel` task writes: its path with every `_` made
    `__` first and then every `:` made `_`, so the root project `:` is `_`, `:libs:core` is
    `_libs_core` and `:libs_core` is `_libs__core` — two paths never share a file. The init
    script's own rule."""
    return f"{project_path.replace('_', '__').replace(':', '_')}.json"


def _failures_by_project(output: str) -> dict[str, str]:
    """Gradle's own message for each failed task, by the path of the project that owns the
    task (Android design M5): `:app:compileJava` belongs to `:app`, and `:compileJava` to
    the root project `:`. The message is the lines after `Execution failed for task '...'`
    up to the next blank line. Gradle puts "> " in front of the first line of a message and
    two spaces in front of each line that continues it (javac's own error lines are such
    lines); those two characters are removed, and the rest of each line is kept as Gradle
    wrote it. Two failed tasks of one project give one message, in Gradle's order."""
    lines = output.splitlines()
    found: dict[str, list[str]] = {}
    for index, line in enumerate(lines):
        failed = _FAILED_TASK.match(line)
        if failed is None:
            continue
        project_path = failed.group(1).rsplit(":", 1)[0] or ":"
        message = found.setdefault(project_path, [])
        for following in lines[index + 1 :]:
            if not following.strip():
                break
            message.append(following[2:] if following.startswith(("> ", "  ")) else following)
    return {path: "\n".join(message) for path, message in sorted(found.items())}


def _clear(out_dir: Path) -> None:
    """Removes every file a Gradle run wrote into `out_dir`, so the next run's result is
    read alone: a project file left by the offline attempt must not stand in for a project
    that failed on the online retry."""
    for entry in out_dir.iterdir():
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def _assemble(out_dir: Path, output: str = "") -> dict[str, Any]:
    """The one document `_repository_model` reads, joined from the files the init script
    wrote (Android design M4): `build.json` from the root project's `sextantBuild` names
    every project and the included builds, and each project's own `sextantModel` wrote a
    list of records under `projects/`. A project with no file gets one record with empty
    lists — its build identity only, nothing to scan. Records are in `(path, target)`
    order, so the document is the same on every run (NFR-1).

    `output` is Gradle's output from a run that FAILED, and empty for a run that did not
    (Android design M5). After a failed run, every project's `sextantModel` that ran wrote a
    file, so a project with no file was not built, and its record gets `buildFailure`: its
    own failed task's message, or else a statement that a project it needs failed, naming
    the projects that did. Where Gradle's output names no failed task at all, the reason
    is that output itself, as Gradle wrote it. A message that is an offline refusal also
    names `--allow-resolve`: the reason is the one place a person sees for a skipped
    project, because detect notes reach only the modules that are analysed."""
    build = _read_json(out_dir / "build.json")
    failures = _failures_by_project(output)
    failed_paths = ", ".join(failures)
    try:
        records: list[dict[str, Any]] = []
        for project in build["projects"]:
            project_file = out_dir / "projects" / _project_file_name(str(project["path"]))
            if project_file.is_file():
                records.extend(_read_json(project_file))
                continue
            records.append(
                {
                    **project,
                    "sourceRoots": [],
                    "sourceLanguages": {},
                    "resourceRoots": [],
                    "classesDirs": [],
                    "declaredRelease": None,
                    "publishing": False,
                    "classpath": [],
                    "target": None,
                    "platform": None,
                }
            )
            if output:
                own = failures.get(str(project["path"]))
                if own is not None and _is_offline_refusal(own):
                    own = f"{own} (--allow-resolve lets Gradle download it)"
                records[-1]["buildFailure"] = own or (
                    f"not built: a part it needs failed to build (failed: {failed_paths})"
                    if failures
                    else output.strip()
                )
        included_builds = build["includedBuilds"]
    except KeyError as missing:
        raise ValueError(
            f"gradle's own build JSON is missing the {missing} key — the init script "
            "and this detector may be out of step"
        ) from missing
    records.sort(key=lambda record: (str(record["path"]), str(record.get("target") or "")))
    return {"projects": records, "includedBuilds": included_builds}


class GradleDetector:
    """Learns the build by running it (2M design §1): `accepts()` reads only
    file NAMES (a settings file, or a build file where no settings file
    exists — a single-module build), and `detect()` invokes the project's own
    `./gradlew`, falling back to a `gradle` on PATH with the fallback
    recorded as a detect note. One invocation per attempt, at most two
    attempts — offline, then a flagged online retry — and never twice per
    `analyze` (`api/analysis.py`'s `_KnownModuleDetector` is what keeps a second
    real detection from ever happening; this class only ever runs once per
    `detect()` call).
    """

    def accepts(self, path: Path) -> bool:
        if any((path / name).is_file() for name in _SETTINGS_FILES):
            return True
        return any((path / name).is_file() for name in _SINGLE_MODULE_BUILD_FILES)

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        gradle_command, wrapper_note = self._gradle_command(path)
        with tempfile.TemporaryDirectory() as workdir:
            data = self._invoke(gradle_command, path, Path(workdir), allow_resolve)
        return _repository_model(path, data, wrapper_note)

    @staticmethod
    def _gradle_command(path: Path) -> tuple[list[str], str | None]:
        """The project's own wrapper, always preferred — falling back to a
        `gradle` on PATH with the fallback recorded as a detect note (2M
        design §1)."""
        wrapper = path / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if wrapper.is_file():
            return [str(wrapper)], None
        on_path = shutil.which("gradle")
        if on_path is None:
            raise ValueError(
                f"{path} has no ./gradlew wrapper and no `gradle` is on PATH — commit the "
                "project's own wrapper, or install Gradle"
            )
        return [on_path], _WRAPPER_FALLBACK_NOTE

    def _invoke(
        self, gradle_command: list[str], path: Path, out_dir: Path, allow_resolve: bool
    ) -> dict[str, Any]:
        """Runs `sextantBuild` and `sextantModel`, offline first, applying the cold-start
        taxonomy (2M design §1) to a failure: distribution-absent is checked
        BEFORE anything else, on either attempt, because it is not a build
        failure at all — Gradle itself never started. An offline dependency
        refusal is retried online exactly once when `allow_resolve` permits
        it, into an empty output folder.

        A failed run that still wrote `build.json` is a PARTIAL result (Android design
        M5): `--continue` let every project that could build finish, and `_assemble`
        gives each project that did not its reason. Without `allow_resolve`, an offline
        refusal in it adds a note that names the flag. A failed run with no `build.json`
        never reached the projects at all, and surfaces as Gradle's own error verbatim
        (DR-6)."""
        first = self._run_once(gradle_command, path, out_dir, offline=True)
        if first.returncode == 0:
            return _assemble(out_dir)

        combined = first.stdout + first.stderr
        if _is_distribution_absent(combined):
            raise ValueError(_distribution_absent_message(path, combined))
        if not (allow_resolve and _is_offline_refusal(combined)):
            notes = [_OFFLINE_PARTS_NOTE] if _is_offline_refusal(combined) else []
            return self._partial(out_dir, combined, notes)

        _clear(out_dir)
        second = self._run_once(gradle_command, path, out_dir, offline=False)
        if second.returncode == 0:
            return _assemble(out_dir)
        combined_retry = second.stdout + second.stderr
        if _is_distribution_absent(combined_retry):
            raise ValueError(_distribution_absent_message(path, combined_retry))
        return self._partial(out_dir, combined_retry, [])

    @staticmethod
    def _partial(out_dir: Path, output: str, notes: list[str]) -> dict[str, Any]:
        """A failed run's result: the projects that built, and a reason for each that did
        not, when Gradle got as far as writing `build.json`; Gradle's own error verbatim
        when it did not. When no project that was built has anything to read, it is also
        Gradle's own error verbatim (controller ruling, Task 2 fix rounds 1 and 2): a
        reactor in which every module is skipped would end the command with success, and a
        build that is broken everywhere must not look like one that worked. A project with
        no source root and no classes directory does not count as read: a root project or a
        folder-only project that applies no compiling plugin writes its record whatever
        happens to the parts that hold the code."""
        if not (out_dir / "build.json").is_file():
            raise ValueError(output.strip())
        assembled = _assemble(out_dir, output)
        if not any(
            "buildFailure" not in record and (record["sourceRoots"] or record["classesDirs"])
            for record in assembled["projects"]
        ):
            raise ValueError(output.strip())
        return {**assembled, "notes": notes}

    # A cap, not a guess at how long a real build takes (2M Task 3 fix round
    # 1, M3): the init script's own `sextantModel` task compiles the whole
    # target build (I4), so this has to be generous — but a build that never
    # finishes must become a named refusal, never a hang nothing ever
    # reports.
    _SUBPROCESS_TIMEOUT_SECONDS = 900

    @staticmethod
    def _run_once(
        gradle_command: list[str], path: Path, out_dir: Path, offline: bool
    ) -> subprocess.CompletedProcess[str]:
        argv = _compose_argv(gradle_command, _init_script(), out_dir, offline)
        try:
            return subprocess.run(
                argv,
                cwd=path,
                capture_output=True,
                text=True,
                check=False,
                timeout=GradleDetector._SUBPROCESS_TIMEOUT_SECONDS,
            )
        except PermissionError as refused:
            # Routine for a zip-delivered checkout (2M Task 3 fix round 1,
            # I6): `./gradlew`'s executable bit does not always survive a
            # zip/tarball round trip, and the OS's refusal to exec it is not
            # a build failure to report as one.
            raise ValueError(f"{gradle_command[0]} is not executable: {refused}") from refused
        except subprocess.TimeoutExpired as expired:
            raise ValueError(
                f"gradle did not finish within {GradleDetector._SUBPROCESS_TIMEOUT_SECONDS}s: "
                f"{' '.join(argv)}"
            ) from expired
