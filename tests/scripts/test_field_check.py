"""2M final review wave, I1: `_checkout` reports whether it actually MOVED
HEAD, and `_ensure_compiled` must rebuild unconditionally when it did —
`target/` is untracked and survives a real `git checkout`, so skipping the
rebuild on "`target/classes` already exists" alone would validate a PIN
REFRESH's new sources against the OLD commit's leftover bytecode.

Driven at the unit level against a throwaway real git repo — `field_check.py`
itself is deliberately opt-in and network-using (its own module docstring),
never part of `scripts/check.sh` or this suite; these tests exercise its git
and subprocess plumbing directly, never `_check_one`'s live-network path.

`scripts/` carries no package `__init__.py` and sits outside `pythonpath`
(`pyproject.toml` only adds `src`), so the module is loaded straight from its
file path rather than imported by name.
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "field_check.py"
_spec = importlib.util.spec_from_file_location("field_check", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
field_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(field_check)


def _git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _two_commit_repo(root: Path) -> tuple[str, str]:
    """A tiny real git repo with two commits, so `_checkout` has a genuine
    HEAD to move between — returns `(first_commit, second_commit)`."""
    root.mkdir()
    _git(["init", "-q"], root)
    _git(["config", "user.email", "test@example.com"], root)
    _git(["config", "user.name", "test"], root)
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    _git(["add", "a.txt"], root)
    _git(["commit", "-q", "-m", "first"], root)
    first = _git(["rev-parse", "HEAD"], root)
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    _git(["commit", "-q", "-am", "second"], root)
    second = _git(["rev-parse", "HEAD"], root)
    return first, second


def test_checkout_reports_false_when_head_is_already_at_the_pinned_commit(tmp_path: Path):
    repo = tmp_path / "repo"
    _first, second = _two_commit_repo(repo)

    assert field_check._checkout(repo, second) is False


def test_checkout_reports_true_when_it_actually_moves_head(tmp_path: Path):
    """The moved-head signal `_ensure_compiled` depends on to know that
    whatever is in `target/classes` was compiled from the PREVIOUS commit."""
    repo = tmp_path / "repo"
    first, _second = _two_commit_repo(repo)

    assert field_check._checkout(repo, first) is True
    assert _git(["rev-parse", "HEAD"], repo) == first


def _stub_run(calls: list[list[str]]) -> object:
    def fake_run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    return fake_run


def test_ensure_compiled_skips_the_rebuild_when_head_did_not_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The ordinary case between two runs of this script: an unmoved HEAD
    means whatever is already in `target/classes` was compiled from the
    commit that is still checked out, so `./mvnw` is never invoked."""
    repo = tmp_path / "repo"
    _built_and_primed(repo)
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=False)

    assert calls == []


def _built_and_primed(module: Path) -> None:
    """As `_ensure_compiled` leaves a module: classes, and the classpath file the goal
    beside `compile` writes (spec 2026-10-21-maven-classpath-design.md §3d)."""
    (module / "target" / "classes").mkdir(parents=True)
    (module / "target" / "sextant-classpath.txt").write_text("", encoding="utf-8")


def test_a_built_but_unprimed_module_runs_the_classpath_goal_beside_compile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Priming is the one step this script may reach the network from, so the resolved
    classpath is written HERE and the pinned document is the default offline analysis's
    answer, not the labelled fallback's — `mall-admin` and `petclinic-api-gateway` sat on
    the fallback because Maven refuses offline on artifacts `mvn compile` never fetched.
    A built module without the file runs the goal, offline first, with `compile` attached
    (a reactor's siblings resolve only as built artifacts of the same session)."""
    repo = tmp_path / "repo"
    (repo / "target" / "classes").mkdir(parents=True)
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=False)

    assert calls == [
        [
            "./mvnw",
            "-q",
            "-o",
            "compile",
            "dependency:build-classpath",
            "-Dmdep.outputFile=target/sextant-classpath.txt",
            "-Dmdep.includeScope=compile",
            "-Dmdep.regenerateFile=true",
        ]
    ]


def test_ensure_compiled_rebuilds_unconditionally_when_head_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """I1's own regression: after a PIN REFRESH (`_checkout` moved HEAD),
    `target/classes` already existing is no longer evidence it matches the
    now-checked-out sources — `force=True` must invoke the build regardless
    of the directory's presence."""
    repo = tmp_path / "repo"
    (repo / "target" / "classes").mkdir(parents=True)
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=True)

    assert calls, "a moved HEAD must trigger a rebuild even though target/classes exists"


# --- a multi-module upstream, its launcher and its JDK --------------------


def test_ensure_compiled_asks_the_MODULE_whether_it_is_already_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """`macrozheng/mall`'s root is `<packaging>pom</packaging>` and never has a
    `target/classes` of its own, so a pin naming a `module` must read the
    MODULE's. Reading the root's instead would rebuild the whole reactor on
    every run of an already-built clone — the shortcut, silently never taken."""
    repo = tmp_path / "repo"
    _built_and_primed(repo / "mall-admin")
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=False, module=repo / "mall-admin")

    assert calls == []


def test_ensure_compiled_builds_when_the_MODULE_is_not_built_and_the_root_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The near-miss paired with the test above, and the failure that matters:
    a reactor root carrying leftover `target/classes` from some other goal is
    NOT evidence that the analysed module was compiled. Reading the root would
    skip the build and hand `analyze` an empty module — a field check that
    validates nothing while reporting `ok`."""
    repo = tmp_path / "repo"
    (repo / "target" / "classes").mkdir(parents=True)
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=False, module=repo / "mall-admin")

    assert calls, "an unbuilt module must be built even where the reactor root looks built"


def test_an_already_built_module_is_not_refused_for_the_machines_jdk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The JDK check guards a BUILD, so it must not run when there is none.

    It used to run before `_ensure_compiled` decided whether to build at all,
    which refused `mall-admin` on a machine whose Maven reports 26 even though
    `target/classes` was already compiled at the pinned commit by a 21. Nothing
    was going to invoke Maven, so there was no wrong toolchain to prevent — and
    the message said the pin could not be validated, which was untrue. The pin
    was then verified by hand and matched exactly.
    """
    repo = tmp_path / "repo"
    _built_and_primed(repo)
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=False, jdk="21")

    assert calls == [], "an already-built module must not shell out at all, `mvn -v` included"


def test_a_build_that_does_run_is_still_refused_on_the_wrong_jdk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The other arm, so moving the check did not delete it: a module that is
    NOT already built still verifies the toolchain before compiling, because
    that is the case the refusal exists for — `macrozheng/mall` on a JDK newer
    than 21 dies inside Lombok with nothing naming the toolchain."""
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(field_check, "_run", _stub_banner(_MAVEN_BANNER.format(version="26.0.2.1")))

    with pytest.raises(field_check.FieldCheckFailure) as refused:
        field_check._ensure_compiled(repo, force=False, jdk="21")

    assert "pins JDK 21" in str(refused.value)


def test_the_launcher_a_pin_names_is_the_one_that_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """`macrozheng/mall` ships no `mvnw`, so its pin names the system `mvn`.
    Defaulting silently to the wrapper would fail with `No such file` on every
    upstream that has none, which is a toolchain fact the pin exists to state."""
    repo = tmp_path / "repo"
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_compiled(repo, force=True, maven="mvn")

    assert calls and calls[0][0] == "mvn"


def _stub_banner(stdout: str, returncode: int = 0) -> object:
    def fake_run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, returncode, stdout, "")

    return fake_run


_MAVEN_BANNER = (
    "Apache Maven 3.9.16\nMaven home: /opt/homebrew/Cellar/maven/3.9.16/libexec\n"
    "Java version: {version}, vendor: Homebrew, runtime: /opt/homebrew/Cellar/openjdk\n"
)


def test_the_pinned_jdk_accepts_the_version_maven_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The positive paired with the two refusals below: a matching toolchain
    passes silently, so the refusals are evidence about the VERSION rather than
    about the check being unconditionally loud."""
    monkeypatch.setattr(
        field_check, "_run", _stub_banner(_MAVEN_BANNER.format(version="21.0.12.1"))
    )

    field_check._refused_if_wrong_jdk(tmp_path, "mvn", "21")


def test_a_jdk_maven_will_actually_use_that_is_not_the_pinned_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The real failure, from this repo's own machine: `mvn` on the default
    `JAVA_HOME` reports 26, on which `macrozheng/mall`'s Lombok processor
    throws and the build dies several screens into a stack trace naming
    nothing about the toolchain. The refusal names both versions and the fix,
    and it happens BEFORE the build rather than inside it."""
    monkeypatch.setattr(field_check, "_run", _stub_banner(_MAVEN_BANNER.format(version="26.0.2.1")))

    with pytest.raises(field_check.FieldCheckFailure) as refused:
        field_check._refused_if_wrong_jdk(tmp_path, "mvn", "21")

    assert "pins JDK 21 and Maven will use 26" in str(refused.value)


def test_a_banner_with_no_java_version_line_is_refused_rather_than_assumed_right(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Unverifiable is not verified. A banner this regex cannot read leaves the
    toolchain unknown, and continuing would validate the pin against whatever
    JDK happened to be there — the same unpinned `ok` the dirty-tree check
    exists to prevent, one layer down."""
    monkeypatch.setattr(field_check, "_run", _stub_banner("Apache Maven 3.9.16\n"))

    with pytest.raises(field_check.FieldCheckFailure) as refused:
        field_check._refused_if_wrong_jdk(tmp_path, "mvn", "21")

    assert "no `Java version:` line" in str(refused.value)


def test_candidate_verdicts_name_a_site_and_group_each_candidates_environments_by_verdict():
    """`candidate_presence` rows are read as `Owner#method@ordinal`, one entry per candidate
    class, its environments grouped by `holds/resolution` — and only the sites the pin names."""
    caller = "sextant-jvm maven g/a 1 com/acme/Orders#place(sig_1)."
    other = "sextant-jvm maven g/a 1 com/acme/Other#run(sig_2)."
    ldap = "sextant-jvm maven g/a 1 com/acme/spi/LdapUsers#find(sig_3)."
    plain = "sextant-jvm maven g/a 1 com/acme/spi/PlainUsers#find(sig_3)."
    rows: list[dict[str, object]] = [
        {"caller": caller, "ordinal": 0, "callee": ldap, "environment": "prod"} | _VERDICT_TRUE,
        {"caller": caller, "ordinal": 0, "callee": ldap, "environment": "default"} | _VERDICT_FALSE,
        {"caller": caller, "ordinal": 0, "callee": plain, "environment": "prod"} | _VERDICT_FALSE,
        {"caller": caller, "ordinal": 1, "callee": plain, "environment": "prod"} | _VERDICT_TRUE,
        {"caller": other, "ordinal": 0, "callee": plain, "environment": "prod"} | _VERDICT_TRUE,
        {
            "caller": caller,
            "ordinal": 0,
            "callee": None,
            "bean": "sextant-jvm maven g/a 1 com/acme/spi/SpringDataUsers#",
            "environment": "prod",
        }
        | _VERDICT_TRUE,
    ]

    assert field_check._candidate_verdicts(rows, ["Orders#place@0"]) == {
        "Orders#place@0": {
            "LdapUsers": {"true/resolved": ["prod"], "false/partial": ["default"]},
            "PlainUsers": {"false/partial": ["prod"]},
            "SpringDataUsers (framework-generated)": {"true/resolved": ["prod"]},
        }
    }


_VERDICT_TRUE = {"holds": "true", "resolution": "resolved"}
_VERDICT_FALSE = {"holds": "false", "resolution": "partial"}


def test_ensure_environment_copies_the_sidecar_lock_and_syncs_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A pin with no committed lock gets its sidecar copied in, and the sync never re-resolves."""
    expectations = tmp_path / "expectations"
    expectations.mkdir()
    (expectations / "x.uv.lock").write_text("locked\n", encoding="utf-8")
    module = tmp_path / "module"
    module.mkdir()
    calls: list[list[str]] = []
    monkeypatch.setattr(field_check, "EXPECTATIONS_DIR", expectations)
    monkeypatch.setattr(field_check, "_run", _stub_run(calls))

    field_check._ensure_environment(module, "x.uv.lock")

    assert (module / "uv.lock").read_text(encoding="utf-8") == "locked\n"
    assert calls == [
        ["git", "ls-files", "uv.lock"],
        ["uv", "sync", "--frozen", "--no-install-project", "--offline"],
    ]


def test_a_sidecar_that_replaces_a_tracked_lock_is_used_for_the_sync_and_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """An upstream whose tracked lock `uv sync` refuses here syncs from the sidecar, and the
    tree is clean afterwards, so the next run's `_checkout` does not refuse it."""
    expectations = tmp_path / "expectations"
    expectations.mkdir()
    (expectations / "x.uv.lock").write_text("sidecar\n", encoding="utf-8")
    module = tmp_path / "module"
    module.mkdir()
    _git(["init", "-q"], module)
    _git(["config", "user.email", "test@example.com"], module)
    _git(["config", "user.name", "test"], module)
    (module / "uv.lock").write_text("upstream\n", encoding="utf-8")
    _git(["add", "uv.lock"], module)
    _git(["commit", "-q", "-m", "lock"], module)
    synced_with: list[str] = []
    real_run = field_check._run

    def fake_run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        if argv[0] == "uv":
            synced_with.append((cwd / "uv.lock").read_text(encoding="utf-8"))
            return subprocess.CompletedProcess(argv, 0, "", "")
        return real_run(argv, cwd)

    monkeypatch.setattr(field_check, "EXPECTATIONS_DIR", expectations)
    monkeypatch.setattr(field_check, "_run", fake_run)

    field_check._ensure_environment(module, "x.uv.lock")

    assert synced_with == ["sidecar\n"]
    assert (module / "uv.lock").read_text(encoding="utf-8") == "upstream\n"
    assert _git(["status", "--porcelain"], module) == ""
