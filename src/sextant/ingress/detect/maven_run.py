"""Runs Maven for the classpath of every module in one analysis."""

import os
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

from sextant.ingress.detect.maven_classpath import CLASSPATH_FILE, classpath_is_current
from sextant.ingress.detect.maven_model import inherited_model
from sextant.ingress.detect.maven_pom import POM_NS, parsed_pom
from sextant.ingress.detect.maven_reactor import reactor_root

# What Maven prints when a dependency it needs is not in the local repository and `-o`
# forbids fetching it — the ONE failure `allow_resolve` licenses a second, online attempt
# for (M02), recognised by Maven's own words the way `gradle_parts.py` recognises Gradle's.
_OFFLINE_REFUSAL_SUBSTRING = "in offline mode"


# A cap, not a guess at how long a build takes (the Gradle detector's own figure): the
# reactor form attaches `compile`, and a build that never finishes must become a named
# reason, never a hang.
_MAVEN_TIMEOUT_SECONDS = 900


def ask_maven(
    path: Path, pom: ElementTree.Element, is_reactor: bool, allow_resolve: bool
) -> str | None:
    """Asks Maven for the compile classpath of every module this analysis will read,
    once (spec 2026-10-21 §3a), and returns None when each can now read its own file
    — or the REASON it cannot, which every module then carries as
    `dependency_source_reason`. Never raises: the declared set is the fallback (ruling b),
    and a failure here is a label on it, not the end of the analysis.

    Offline first. The one failure `allow_resolve` licenses an online retry for is
    Maven's own refusal to fetch (`_OFFLINE_REFUSAL_SUBSTRING`), and without the flag
    that refusal is the reason. Two preconditions are checked before any process
    starts, because asking would be pointless: `mvn` on `PATH`, and for a single module
    something BUILT under `target/classes` — a classpath is read FOR compiled classes,
    and a POM with nothing built (every temporary POM the unit suite writes) has none.
    """
    if shutil.which("mvn") is None:
        return "`mvn` is not on PATH, so the dependency set is what the POM declares"
    leaves = _leaf_dirs(path, pom) if is_reactor else [path]
    # **This detector never builds the analysed code.** The prerequisite is a build
    # that already happened (M02), and the `compile` phase a reactor run attaches is
    # there to let Maven see its siblings, not to produce them — so the question is
    # asked for the modules that ARE built and for no other: a reactor is told
    # `-pl <built modules>`, and a module with nothing under `target/classes` carries
    # that as its own reason (`maven_classpath.from_maven`). Its siblings' answers do not
    # depend on it — MEASURED in CI, where a reactor adopting a built fixture beside an
    # unbuilt one read the built fixture differently through the reactor than alone.
    built = [leaf for leaf in leaves if (leaf / "target" / "classes").is_dir()]
    if not built:
        # `leaves` is empty for a reactor the walk is about to REFUSE (a cycle, an
        # empty `<modules>`, a child with no POM): nothing to say here, the walk says it.
        where = (leaves or [path])[0] / "target" / "classes"
        return f"nothing is built under {where}, so there is no classpath to read for"
    # And a classpath is asked for only where there is one: a module declaring and
    # inheriting no dependency compiles against nothing but the platform, which no
    # file could add to — and every temporary POM the unit suite writes is that.
    if not any(_declares_dependencies(leaf) for leaf in built):
        return (
            "no module declares or inherits a dependency, so the compile classpath is "
            "empty and Maven was not asked"
        )
    if all(classpath_is_current(leaf) for leaf in built):
        return None  # §3d: every built module's file is newer than every POM it reads
    root = _invocation_root(path, pom, is_reactor)
    in_reactor = root.resolve() != path.resolve() or is_reactor
    # Which modules Maven is told to build: every built leaf, unless that is the whole
    # reactor from its own root, which needs no `-pl` at all.
    selected = (
        None
        if is_reactor and len(built) == len(leaves)
        else ",".join(leaf.resolve().relative_to(root.resolve()).as_posix() for leaf in built)
    )
    options = [
        "-q",
        "-B",
        # `compile` ATTACHED only inside a reactor (spec §2, fact 2): the goal resolves a
        # sibling only as a built artifact of the same session. A single module needs
        # no phase and pays none.
        *(["compile"] if in_reactor else []),
        "dependency:build-classpath",
        f"-Dmdep.outputFile={CLASSPATH_FILE.as_posix()}",
        "-Dmdep.includeScope=compile",
        # **The file is rewritten even when its content is unchanged.** The plugin's
        # default (`regenerateFile=false`) leaves an unchanged file with its OLD mtime, so
        # after a `git checkout` touched the POM the file stayed older than it and every
        # re-ask ended "wrote nothing current" — MEASURED on `orders-advice`, which fell
        # back to the declared set with Maven exiting 0. §3d's re-use rule is on mtimes,
        # and this is what makes the mtime mean "answered for these POMs".
        "-Dmdep.regenerateFile=true",
        *(["-pl", selected, "-am"] if selected is not None and in_reactor else []),
    ]
    first = _run_maven(root, ["mvn", "-o", *options])
    if isinstance(first, str):
        return first
    if first.returncode == 0:
        return None
    combined = first.stdout + first.stderr
    if not (allow_resolve and _OFFLINE_REFUSAL_SUBSTRING in combined):
        return _maven_reason(combined, first.returncode)
    second = _run_maven(root, ["mvn", *options])
    if isinstance(second, str):
        return second
    if second.returncode == 0:
        return None
    return _maven_reason(second.stdout + second.stderr, second.returncode)


def _declares_dependencies(module_dir: Path) -> bool:
    """Whether this module's POM, or any ancestor it can open, declares a dependency —
    the same merge `maven_model.resolved_dependencies` reads, asked only for its
    emptiness."""
    pom = parsed_pom(module_dir / "pom.xml")
    if pom is None:
        return False
    _properties, _managed, declared, _unreadable = inherited_model(pom, module_dir, 0, frozenset())
    return bool(declared)


def _run_maven(root: Path, argv: list[str]) -> "subprocess.CompletedProcess[str] | str":
    """One Maven start, or the reason it could not finish."""
    try:
        return subprocess.run(
            argv,
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=_MAVEN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return f"mvn did not finish within {_MAVEN_TIMEOUT_SECONDS}s: {' '.join(argv)}"
    except OSError as failed:
        return f"mvn could not be started: {failed}"


def _maven_reason(output: str, returncode: int) -> str:
    """Maven's FIRST informative `[ERROR]` line — the one naming the artifact, plugin or
    POM it could not get — with its boilerplate skipped: the `-> [Help 1]` pointers,
    the re-run advice and the `-rf :module` resume hint all come AFTER the cause and
    were what a last-line rule recorded (measured: `mall-admin`'s reason read as a
    cwiki URL). The last line of anything when Maven printed no `[ERROR]` at all."""
    boilerplate = (
        "-> [Help",
        "[Help",
        "To see the full stack trace",
        "Re-run Maven using",
        "For more information about the errors",
        "Some problems were encountered",
        "After correcting the problems",
        "mvn <args>",
    )
    for line in output.splitlines():
        if not line.startswith("[ERROR]"):
            continue
        text = line.removeprefix("[ERROR]").strip()
        while text.startswith("[ERROR]"):
            text = text.removeprefix("[ERROR]").strip()
        if text and not text.startswith(boilerplate):
            return text
    tail = [line for line in output.splitlines() if line.strip()]
    return tail[-1].strip() if tail else f"mvn exited {returncode} and printed nothing"


def _invocation_root(path: Path, pom: ElementTree.Element, is_reactor: bool) -> Path:
    """Where Maven is started: the reactor root when `analyze` was handed one module of
    a reactor — a module inside a reactor cannot be resolved from its own directory, its
    import-POMs being siblings that were never installed (spec §2, fact 2) — else `path`
    itself."""
    if is_reactor:
        return path
    top = reactor_root(path, pom)
    if top is None:
        return path
    # `normpath`, as `MavenDetector._walk` spells a `<module>` path: the parent chain is
    # built from `<relativePath>`s like `../pom.xml`, and Maven is told a directory, not a
    # route.
    root = Path(os.path.normpath(top[0].parent))
    # **The top of the `<parent>` chain is a reactor root only if it AGGREGATES this
    # module** — declares `<modules>` and contains it. The climb's own first step is
    # not checked for that (`maven_reactor._reactor_modules` reads nothing from a
    # non-aggregator and loses nothing), so a module whose parent is a published POM in the
    # local repository — `jhipster-sample-app` on `spring-boot-starter-parent` — arrives
    # here with `root` under `~/.m2`. MEASURED: the field pin failed on exactly that, with
    # a `relative_to` error where a single-module run was the answer.
    if top[1].find("m:modules", POM_NS) is None or not path.resolve().is_relative_to(
        root.resolve()
    ):
        return path
    # **And it must NAME this module**, directly or through a nested aggregator —
    # containment alone is not aggregation. `fixtures/pom.xml` sits above every fixture
    # and lists exactly one; told `-pl orders-advice` from there, Maven answered "Could
    # not find the selected project in the reactor" and the module fell back to the
    # declared set on a machine where its own directory would have answered. MEASURED,
    # the day the file beside it went stale.
    named = {leaf.resolve() for leaf in _leaf_dirs(root, top[1])}
    if path.resolve() not in named:
        return path
    return root


def _leaf_dirs(
    path: Path, pom: ElementTree.Element, seen: frozenset[Path] = frozenset()
) -> list[Path]:
    """Every module directory under `path` that is not itself an aggregator — the ones
    that will each read a classpath file. Cheap: POMs only, which `MavenDetector._walk`
    re-reads."""
    resolved = path.resolve()
    if resolved in seen:
        return []
    modules_element = pom.find("m:modules", POM_NS)
    if modules_element is None:
        return [path]
    leaves: list[Path] = []
    for module_element in modules_element.findall("m:module", POM_NS):
        text = (module_element.text or "").strip()
        child = Path(os.path.normpath(path / text)) if text else None
        child_pom = None if child is None else parsed_pom(child / "pom.xml")
        if child is not None and child_pom is not None:
            leaves.extend(_leaf_dirs(child, child_pom, seen | {resolved}))
    return leaves
