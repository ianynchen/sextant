"""Joins the files one Gradle run wrote into one document."""

import json
import re
from pathlib import Path
from typing import Any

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


# The line that starts Gradle's own message for one failed task (Android design M5),
# measured on Gradle 9.7.1. Gradle 9 writes "(registered by plugin class '...')" after the
# task path, so only the start of the line is matched.
_FAILED_TASK = re.compile(r"^Execution failed for task '([^']+)'")


def is_offline_refusal(output: str) -> bool:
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


def assemble(out_dir: Path, output: str = "") -> dict[str, Any]:
    """The one document `gradle_model.repository_model` reads, joined from the files the
    init script wrote (Android design M4): `build.json` from the root project's
    `sextantBuild` names every project and the included builds, and each project's own
    `sextantModel` wrote a list of records under `projects/`. A project with no file gets
    one record with empty lists — its build identity only, nothing to scan. Records are in
    `(path, target)` order, so the document is the same on every run (NFR-1).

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
                if own is not None and is_offline_refusal(own):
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
