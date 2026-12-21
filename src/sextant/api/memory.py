"""`--memory-limit`: how much of it each part of an analysis gets, and what the run then took."""

import ctypes
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from sextant.api.errors import ConfigurationError
from sextant.application.ports.progress import Progress

# The smallest limit, and the one `--memory-limit` with no value means (ruled 2026-12-07).
LEAST_MB = 2048


@dataclass(frozen=True)
class Shares:
    """What each part may hold. The class extractor, the fact load and the resolve run one after
    the other, so each is measured against the whole limit: the first two take half of it,
    and the resolve leaves DuckDB an eighth, because its own rows and indexes take the rest."""

    extractor_heap_mb: int
    # 1024 MiB loads Home Assistant's facts with 2 threads; 768 does not (measured 2026-12-21).
    load_mb: int
    # 384 MiB answers every query over those facts; 256 does not (measured 2026-12-21).
    resolve_mb: int
    # Rows of query results kept for a second reader: about 350 bytes each, so 9% of the limit.
    cached_rows: int


def shares_of(limit_mb: int) -> Shares:
    if limit_mb < LEAST_MB:
        raise ConfigurationError(
            f"a memory limit of {limit_mb} MiB is too small: the least is {LEAST_MB}"
        )
    return Shares(
        extractor_heap_mb=limit_mb // 2,
        load_mb=limit_mb // 2,
        resolve_mb=max(384, limit_mb // 8),
        cached_rows=limit_mb * 250,
    )


class MemoryCap:
    """What a command under `--memory-limit` gives each part, the most it held, and where it
    first held more than the limit. A run over it is finished and said so, never stopped (ruled
    2026-12-07)."""

    def __init__(self, limit_mb: int) -> None:
        self.shares = shares_of(limit_mb)
        self._limit_mb = limit_mb
        self.peak_mb = 0
        self._first_over: tuple[str, str] | None = None

    def child(self, peak_mb: int) -> None:
        """A process this one started and waited for has ended, and held `peak_mb`: beside what
        this one holds, which is what it held all the while."""
        self.peak_mb = max(self.peak_mb, own_mb()[1] + peak_mb)

    def look(self, module: str, step: str) -> None:
        """Measures at the end of `step`. The system keeps each process's highest point, so
        nothing between two looks is missed."""
        self.peak_mb = max(self.peak_mb, own_mb()[0])
        if self.peak_mb > self._limit_mb and self._first_over is None:
            self._first_over = (module, step)

    def watched(self, module: str, progress: Progress) -> Progress:
        return _Watched(self, module, progress)

    def watching(
        self, module: str, factory: Callable[[], AbstractContextManager[Progress]]
    ) -> Callable[[], AbstractContextManager[Progress]]:
        """`factory`, its progress watched as `module`'s."""

        @contextmanager
        def watched() -> Iterator[Progress]:
            with factory() as progress:
                yield self.watched(module, progress)

        return watched

    def warning(self) -> str | None:
        if self._first_over is None:
            return None
        module, step = self._first_over
        return (
            f"memory peak {self.peak_mb} MiB is over --memory-limit {self._limit_mb} "
            f"(first in {module}, step {step}). The result is complete."
        )


class _Watched:
    """A `Progress` that looks at the memory where a step ends."""

    def __init__(self, cap: MemoryCap, module: str, inner: Progress) -> None:
        self._cap = cap
        self._module = module
        self._inner = inner

    def define(self, task_id: str, label: str) -> None:
        self._inner.define(task_id, label)

    def start(self, task_id: str) -> None:
        self._inner.start(task_id)

    def finish(self, task_id: str, detail: str = "") -> None:
        self._cap.look(self._module, task_id)
        self._inner.finish(task_id, detail)

    def fail(self, task_id: str, reason: str) -> None:
        self._inner.fail(task_id, reason)


def own_mb() -> tuple[int, int]:
    """The most this process ever held, and what it holds now. On macOS the memory footprint
    (`/usr/bin/time -l`'s "peak memory footprint"), which counts what the system compressed; on
    Linux the resident size; elsewhere the peak resident size, for both. Zero on Windows."""
    if sys.platform == "darwin":
        # `rusage_info_v4` of <sys/resource.h>: a 16-byte id, then 64-bit counters, of which
        # `ri_phys_footprint` is the 8th and `ri_lifetime_max_phys_footprint` the 29th.
        info = (ctypes.c_uint64 * 64)()
        system = ctypes.CDLL(None)
        if system.proc_pid_rusage(system.getpid(), 4, ctypes.byref(info)) == 0:
            return info[2 + 28] >> 20, info[2 + 7] >> 20
    if sys.platform == "linux":
        # Not `ru_maxrss`: that of a new program starts at the size of the one that started it.
        lines = Path("/proc/self/status").read_text(encoding="utf-8").splitlines()
        held = {name: int(rest.split()[0]) for name, rest in _sizes(lines)}
        return held["VmHWM"] >> 10, held["VmRSS"] >> 10
    peak = _resident_peak_mb("RUSAGE_SELF")
    return peak, peak


def _sizes(lines: Iterable[str]) -> Iterator[tuple[str, str]]:
    """`VmRSS:    1234 kB` of `/proc/self/status`, as its name and the rest."""
    for line in lines:
        name, _, rest = line.partition(":")
        if name in ("VmHWM", "VmRSS"):
            yield name, rest


def with_children_mb() -> int:
    """The most this process held, and the most a program it started held beside it."""
    own, _ = own_mb()
    started = _resident_peak_mb("RUSAGE_CHILDREN")
    # On Linux a small one counts as what this process held when it started it.
    return own + started if started > own else own


def _resident_peak_mb(whose: str) -> int:
    try:
        import resource
    except ImportError:  # Windows has none
        return 0
    peak = resource.getrusage(getattr(resource, whose)).ru_maxrss
    return peak >> 20 if sys.platform == "darwin" else peak >> 10  # bytes there, KiB elsewhere
