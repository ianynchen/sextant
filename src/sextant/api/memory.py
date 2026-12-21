"""`--memory-limit`: how much of it each part of an analysis gets, and what the run then took."""

import ctypes
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass

from sextant.api.errors import ConfigurationError
from sextant.application.ports.progress import NullProgress, Progress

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


class PeakWatch:
    """The most memory a command held under `--memory-limit`, and where it first held more than
    the limit. A run over it is finished and said so, never stopped (ruled 2026-12-07)."""

    def __init__(self, limit_mb: int) -> None:
        self._limit_mb = limit_mb
        # A build tool the detector ran is a child too, and no step of an analysis.
        self._children_mb = _children_mb()
        self.peak_mb = 0
        self._first_over: tuple[str, str] | None = None

    def look(self, module: str, step: str) -> None:
        """Measures at the end of `step`. The system keeps each process's highest point, so
        nothing between two looks is missed."""
        peak, now = _own_mb()
        children = _children_mb()
        if children > self._children_mb:
            # A child of this step: alive beside what this process held, and still holds.
            self._children_mb = children
            peak = max(peak, now + children)
        self.peak_mb = max(self.peak_mb, peak)
        if self.peak_mb > self._limit_mb and self._first_over is None:
            self._first_over = (module, step)

    def watched(self, module: str, progress: Progress) -> Progress:
        return _Watched(self, module, progress)

    def watching(
        self, module: str, factory: Callable[[], AbstractContextManager[Progress]] | None
    ) -> Callable[[], AbstractContextManager[Progress]]:
        """`factory`, its progress watched as `module`'s."""

        @contextmanager
        def watched() -> Iterator[Progress]:
            with factory() if factory else nullcontext(NullProgress()) as progress:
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

    def __init__(self, watch: PeakWatch, module: str, inner: Progress) -> None:
        self._watch = watch
        self._module = module
        self._inner = inner

    def define(self, task_id: str, label: str) -> None:
        self._inner.define(task_id, label)

    def start(self, task_id: str) -> None:
        self._inner.start(task_id)

    def finish(self, task_id: str, detail: str = "") -> None:
        self._watch.look(self._module, task_id)
        self._inner.finish(task_id, detail)

    def fail(self, task_id: str, reason: str) -> None:
        self._inner.fail(task_id, reason)


def _own_mb() -> tuple[int, int]:
    """The most this process ever held, and what it holds now. On macOS the memory footprint
    (`/usr/bin/time -l`'s "peak memory footprint"), which counts what the system compressed;
    elsewhere the peak resident size, for both. Zero where the system tells neither."""
    if sys.platform == "darwin":
        # `rusage_info_v4` of <sys/resource.h>: a 16-byte id, then 64-bit counters, of which
        # `ri_phys_footprint` is the 8th and `ri_lifetime_max_phys_footprint` the 29th.
        info = (ctypes.c_uint64 * 64)()
        system = ctypes.CDLL(None)
        if system.proc_pid_rusage(system.getpid(), 4, ctypes.byref(info)) == 0:
            return info[2 + 28] >> 20, info[2 + 7] >> 20
    peak = _resident_peak_mb("RUSAGE_SELF")
    return peak, peak


def _children_mb() -> int:
    """The most one ended child held, resident."""
    return _resident_peak_mb("RUSAGE_CHILDREN")


def _resident_peak_mb(whose: str) -> int:
    try:
        import resource
    except ImportError:  # Windows has none
        return 0
    peak = resource.getrusage(getattr(resource, whose)).ru_maxrss
    return peak >> 20 if sys.platform == "darwin" else peak >> 10  # bytes there, KiB elsewhere
