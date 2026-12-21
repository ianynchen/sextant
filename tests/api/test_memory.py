"""`--memory-limit`: how one number is split, what is refused, and what a run over it says."""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from click.testing import CliRunner

from sextant import api
from sextant.api import memory
from sextant.api.child_process import in_child
from sextant.api.memory import MemoryCap, Shares, shares_of
from sextant.application.ports.progress import NullProgress
from sextant.cli.app import cli


def test_the_shares_of_a_cap():
    assert shares_of(2048) == Shares(1024, 1024, 384, 512_000)
    assert shares_of(8192) == Shares(4096, 4096, 1024, 2_048_000)


@pytest.mark.parametrize("limit", [-1, 0, 64, 1024, 2047])
def test_the_api_refuses_a_smaller_cap(tmp_path: Path, limit: int):
    with pytest.raises(api.ConfigurationError, match="2048"):
        api.analyze(tmp_path, options=api.AnalyzeOptions(memory_limit_mb=limit))
    assert list(tmp_path.iterdir()) == []


def _module(root: Path, name: str) -> Path:
    (root / name).mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (root / name / "__init__.py").write_text("def one():\n    return 1\n", encoding="utf-8")
    return root


def _measures(monkeypatch: pytest.MonkeyPatch, *own: tuple[int, int]) -> None:
    """Each look at this process's memory finds the next of `own` (its peak, and what it holds
    now), the last one from then on; its children count nothing."""
    left = list(own)
    monkeypatch.setattr(memory, "own_mb", lambda: left.pop(0) if len(left) > 1 else left[0])
    monkeypatch.setattr(MemoryCap, "child", lambda *_: None)


def test_a_run_inside_the_cap_has_no_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _measures(monkeypatch, (2048, 2048))
    result = api.analyze(
        _module(tmp_path, "shop"), options=api.AnalyzeOptions(memory_limit_mb=2048)
    )
    assert result.memory_warning is None


def test_a_run_over_the_cap_names_the_first_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The step is the first one over, and the peak is the whole run's."""
    _measures(monkeypatch, (100, 100), (2100, 2100), (2100, 90), (3012, 90))
    result = api.analyze(
        _module(tmp_path, "shop"), options=api.AnalyzeOptions(memory_limit_mb=2048)
    )
    assert result.memory_warning == (
        "memory peak 3012 MiB is over --memory-limit 2048 (first in shop, step scan). "
        "The result is complete."
    )
    assert result.modules[0].analyzed


def test_a_reactor_names_the_module_that_went_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """One warning for the whole command, whichever module it is."""
    (tmp_path / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["one", "other"]\n', encoding="utf-8"
    )
    for name in ("one", "other"):
        _module(tmp_path / name, name)
    looked: list[int] = []

    def own() -> tuple[int, int]:
        looked.append(1)
        return (5000, 100) if (tmp_path / "other" / ".sextant" / "facts").exists() else (100, 100)

    monkeypatch.setattr(memory, "own_mb", own)
    monkeypatch.setattr(MemoryCap, "child", lambda *_: None)
    result = api.analyze(tmp_path, options=api.AnalyzeOptions(memory_limit_mb=2048))
    assert [module.dir for module in result.modules if module.analyzed] == ["one", "other"]
    assert result.memory_warning is not None
    assert "5000 MiB" in result.memory_warning and "first in other, step" in result.memory_warning


def test_no_flag_no_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _measures(monkeypatch, (99_999, 99_999))
    assert api.analyze(_module(tmp_path, "shop")).memory_warning is None


def test_the_command_prints_the_warning_and_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _measures(monkeypatch, (3012, 3012))
    ran = CliRunner().invoke(
        cli, ["module", "analyze", str(_module(tmp_path, "shop")), "--memory-limit"]
    )
    assert ran.exit_code == 0, ran.output
    assert ran.stdout == '{"endpoints": 0}\n'
    assert "memory peak 3012 MiB is over --memory-limit 2048" in ran.stderr


def test_a_child_counts_with_what_this_process_holds_beside_it(monkeypatch: pytest.MonkeyPatch):
    """The two are alive at one time, so their sum is what the machine gives. A child smaller
    than the one before it counts too, beside a process that holds more by then."""
    monkeypatch.setattr(memory, "own_mb", lambda: (900, 200))
    cap = MemoryCap(2048)
    cap.child(1500)
    cap.look("shop", "scan")
    assert cap.peak_mb == 1700 and cap.warning() is None
    monkeypatch.setattr(memory, "own_mb", lambda: (1300, 1200))
    cap.child(1400)
    cap.look("web", "scan")
    assert cap.warning() == (
        "memory peak 2600 MiB is over --memory-limit 2048 (first in web, step scan). "
        "The result is complete."
    )


def test_an_analysis_tells_the_watch_of_each_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The scan and the load, each with what it held."""
    told: list[int] = []
    monkeypatch.setattr(MemoryCap, "child", lambda _, peak: told.append(peak))
    api.analyze(_module(tmp_path, "shop"), options=api.AnalyzeOptions(memory_limit_mb=2048))
    assert len(told) == 2 and all(20 < one < 1000 for one in told)


def test_every_event_reaches_the_progress_it_wraps(monkeypatch: pytest.MonkeyPatch):
    _measures(monkeypatch, (1, 1))
    seen: list[tuple[str, ...]] = []

    class Recorded(NullProgress):
        def __getattribute__(self, name: str) -> Callable[..., None]:
            return lambda *said: seen.append((name, *said))

    watched = MemoryCap(2048).watched("shop", Recorded())
    watched.define("scan", "scan")
    watched.start("scan")
    watched.finish("scan", "3 documents")
    watched.fail("read", "why")
    assert seen == [
        ("define", "scan", "scan"),
        ("start", "scan"),
        ("finish", "scan", "3 documents"),
        ("fail", "read", "why"),
    ]


_HOLDS_300_MB = "held = b'x' * (300 << 20); from sextant.api import memory; print(memory.own_mb())"


def _printed(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(Path(api.__file__).parents[2])},
    ).stdout


def test_the_measure_sees_what_a_process_held():
    peak, now = (int(one) for one in _printed(_HOLDS_300_MB).strip(" ()\n").split(","))
    assert 300 <= now <= peak < 900


def test_the_measure_leaves_out_what_the_process_before_it_held():
    """Linux starts a new program's `ru_maxrss` at the size of the process that started it."""
    held = b"x" * (600 << 20)
    peak = int(_printed("from sextant.api import memory; print(memory.own_mb()[0])"))
    assert len(held) >> 20 == 600 and 0 < peak < 400


def _hold(megabytes: int) -> int:
    return len(b"x" * (megabytes << 20))


def _start_one_that_holds(megabytes: int) -> int:
    code = f"print(len(b'x' * ({megabytes} << 20)))"
    return int(subprocess.run([sys.executable, "-c", code], capture_output=True, check=True).stdout)


@pytest.mark.parametrize("work", [_hold, _start_one_that_holds])
def test_a_child_says_what_it_held_and_what_it_started(work: Callable[[int], int]):
    """The class extractor is a program the child starts."""
    told: list[int] = []
    in_child(told.append, work, 400)
    assert len(told) == 1 and 400 <= told[0] < 900
