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
from sextant.api.memory import PeakWatch, Shares, shares_of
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


def _measures(monkeypatch: pytest.MonkeyPatch, *own: tuple[int, int], children: int = 0) -> None:
    """Each look at this process's memory finds the next of `own` (its peak, and what it holds
    now), the last one from then on."""
    left = list(own)
    monkeypatch.setattr(memory, "_own_mb", lambda: left.pop(0) if len(left) > 1 else left[0])
    monkeypatch.setattr(memory, "_children_mb", lambda: children)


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

    monkeypatch.setattr(memory, "_own_mb", own)
    monkeypatch.setattr(memory, "_children_mb", lambda: 0)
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
    """The two are alive at one time, so their sum is what the machine gives."""
    children = [500, 500, 1500, 1500]
    monkeypatch.setattr(memory, "_own_mb", lambda: (900, 700))
    monkeypatch.setattr(memory, "_children_mb", lambda: children.pop(0))
    watch = PeakWatch(2048)  # an earlier child, a build tool's, had 500
    watch.look("shop", "detect")
    assert watch.peak_mb == 900
    watch.look("shop", "scan")
    assert watch.peak_mb == 2200
    watch.look("shop", "resolve")
    assert watch.warning() == (
        "memory peak 2200 MiB is over --memory-limit 2048 (first in shop, step scan). "
        "The result is complete."
    )


def test_every_event_reaches_the_progress_it_wraps(monkeypatch: pytest.MonkeyPatch):
    _measures(monkeypatch, (1, 1))
    seen: list[tuple[str, ...]] = []

    class Recorded(NullProgress):
        def __getattribute__(self, name: str) -> Callable[..., None]:
            return lambda *said: seen.append((name, *said))

    watched = PeakWatch(2048).watched("shop", Recorded())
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


_HOLDS_300_MB = "held = b'x' * (300 << 20); from sextant.api import memory; print(memory._own_mb())"


def test_the_measure_sees_what_a_process_held():
    ran = subprocess.run(
        [sys.executable, "-c", _HOLDS_300_MB],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(Path(api.__file__).parents[2])},
    )
    peak, now = (int(one) for one in ran.stdout.strip(" ()\n").split(","))
    assert 300 <= now <= peak < 900


def _hold(megabytes: int) -> int:
    return len(b"x" * (megabytes << 20))


def test_the_measure_sees_what_a_child_held():
    in_child(_hold, 400)
    assert memory._children_mb() >= 400
