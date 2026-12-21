"""Work done in a process of its own under `--memory-limit`: what it answers, how it fails, and
that an analysis cut up this way writes what one process writes."""

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from fixture_build import FIXTURES, compile_fixture
from sextant import api
from sextant.api.child_process import ScannedInChild, in_child
from sextant.application.ports.scanner import ScanError, ScanRequest
from sextant.application.stages import analyze as stage
from sextant.ingress.extract.python.scanner import PythonScanner

REPO = Path(__file__).parents[2]


def _nobody(peak_mb: int) -> None:
    """Told what a child held, where no one asks."""


def _fail(text: str) -> None:
    raise ScanError(text)


class _TwoParts(Exception):
    """One that `pickle` cannot build again: it hands its constructor the message alone."""

    def __init__(self, one: str, other: str) -> None:
        super().__init__(f"{one} {other}")


def _fail_in_two_parts() -> None:
    raise _TwoParts("one", "other")


def test_the_work_runs_in_another_process():
    assert in_child(_nobody, os.getpid) != os.getpid()


def test_an_error_of_the_child_is_raised_here():
    with pytest.raises(ScanError) as raised:
        in_child(_nobody, _fail, "no such file")
    assert str(raised.value) == "no such file"


def test_an_error_that_cannot_travel_is_named():
    with pytest.raises(api.SextantError, match="_TwoParts: one other"):
        in_child(_nobody, _fail_in_two_parts)


@pytest.mark.parametrize("work", [partial(_fail, "why"), _fail_in_two_parts])
def test_an_error_tells_where_in_the_child_it_was_raised(work: Callable[[], None]):
    with pytest.raises(api.SextantError if work is _fail_in_two_parts else ScanError) as raised:
        in_child(_nobody, work)
    assert "in _fail" in "".join(raised.value.__notes__)


def _interrupted() -> None:
    raise KeyboardInterrupt


def test_an_interrupted_child_prints_nothing(capfd: pytest.CaptureFixture[str]):
    """Ctrl-C reaches both processes, and the caller's own says it."""
    with pytest.raises(api.SextantError, match="exit code 130"):
        in_child(_nobody, _interrupted)
    assert capfd.readouterr() == ("", "")


def test_a_path_object_on_the_import_path_is_left_out(monkeypatch: pytest.MonkeyPatch):
    """Python's own import takes strings alone and passes over the rest."""
    monkeypatch.setattr(sys, "path", [*sys.path, Path("/nowhere")])
    assert in_child(_nobody, os.getpid) != os.getpid()


def test_a_child_that_dies_is_an_error():
    with pytest.raises(api.SextantError, match="exit code 3"):
        in_child(_nobody, os._exit, 3)


def test_a_folder_the_command_runs_in_is_no_import_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The command is run in the repository it reads, which may hold a `pickle.py`."""
    (tmp_path / "pickle.py").write_text("raise RuntimeError('imported')\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert in_child(_nobody, os.getcwd) == str(tmp_path.resolve())


def _shop(root: Path) -> Path:
    (root / "shop").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "shop"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (root / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (root / "shop" / "a.py").write_text("def total():\n    return 1\n", encoding="utf-8")
    (root / "shop" / "b.py").write_text(
        "from shop.a import total\n\n\ndef handle():\n    return total()\n", encoding="utf-8"
    )
    return root


def test_a_caller_with_no_main_guard_runs_once(tmp_path: Path):
    """`multiprocessing` would run the caller's script again in each child."""
    shop = _shop(tmp_path / "repo")
    script = tmp_path / "script.py"
    script.write_text(
        "from pathlib import Path\nfrom sextant import api\n"
        f"result = api.analyze(Path({str(shop)!r}), "
        "options=api.AnalyzeOptions(memory_limit_mb=2048))\n"
        "print('analyzed', len(result.modules))\n",
        encoding="utf-8",
    )
    ran = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )
    assert (ran.returncode, ran.stdout) == (0, "analyzed 1\n"), ran.stderr


def test_a_scan_in_a_child_is_the_same_scan(tmp_path: Path):
    shop = _shop(tmp_path / "repo")
    written = []
    for name, scanner in (
        ("one", PythonScanner()),
        ("other", ScannedInChild(PythonScanner(), _nobody)),
    ):
        out = tmp_path / name
        out.mkdir()
        report = scanner.scan(ScanRequest("shop", "shop", "1.0.0", shop, out))
        files = {
            path.relative_to(out): path.read_bytes() for path in out.rglob("*") if path.is_file()
        }
        written.append((report, files))
    assert written[0] == written[1]
    assert len(written[0][1]) > 2


def test_a_second_capped_run_keeps_unchanged_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Per-file reuse and the kept resolve work as without the cap (OI-325), and after a change
    the load leaves no row of the file as it was: the same runs write the same rows."""
    shop = _shop(tmp_path / "repo")
    first = (shop / "shop" / "a.py").read_bytes()
    resolved: list[object] = []
    resolve = stage.resolve

    def counted(*args: object, **kwargs: object) -> object:
        resolved.append(args)
        return resolve(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(stage, "resolve", counted)
    for name, limit in (("capped", 2048), ("free", None)):
        options = api.AnalyzeOptions(memory_limit_mb=limit)
        (shop / "shop" / "a.py").write_bytes(first)
        resolved.clear()
        api.analyze(shop, options=options)
        written = {
            path: path.stat().st_mtime_ns
            for path in (shop / ".sextant" / "facts").rglob("[ab].py.jsonl")
        }
        api.analyze(shop, options=options)
        assert len(written) == 2
        assert {path: path.stat().st_mtime_ns for path in written} == written
        assert len(resolved) == 1

        (shop / "shop" / "a.py").write_text("def sum_up():\n    return 1\n", encoding="utf-8")
        api.analyze(shop, options=options)
        assert len(resolved) == 2
        (shop / ".sextant").rename(tmp_path / name)
    assert _differences(_tables(tmp_path / "free"), _tables(tmp_path / "capped")) == []


def _tables(workspace: Path) -> Path:
    return workspace / "workspace.duckdb"


def _differences(one: Path, other: Path) -> list[tuple[str, str]]:
    spec = importlib.util.spec_from_file_location("facts_diff", REPO / "scripts" / "facts_diff.py")
    assert spec is not None and spec.loader is not None
    facts_diff = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(facts_diff)
    found: list[tuple[str, str]] = facts_diff._table_differences(one, other)
    return found


@pytest.mark.parametrize("fixture", ["orders-service", "orders-fastapi"])
def test_a_capped_run_writes_the_same_rows(fixture: str, tmp_path: Path, orders_fastapi_env: Path):
    if fixture == "orders-service":
        compile_fixture(FIXTURES / fixture)
    for name, limit in (("free", None), ("capped", 2048)):
        api.analyze(
            FIXTURES / fixture,
            options=api.AnalyzeOptions(workspace_dir=tmp_path / name, memory_limit_mb=limit),
        )
    assert _differences(_tables(tmp_path / "free"), _tables(tmp_path / "capped")) == []
