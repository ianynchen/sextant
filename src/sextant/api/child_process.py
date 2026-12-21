"""Runs one step of an analysis in a process of its own, so that its memory is free when it ends.

Neither Python nor DuckDB gives freed memory back to the system: a scan of Home Assistant leaves
0.4GB with the process that ran it and a load of its facts more than 1GB, also after the
connection is closed (measured 2026-12-21). `--memory-limit` counts both, so each has its own
process, as the JVM extractor always had.

Not `multiprocessing`: it runs the caller's script again in each child, so a script that calls
`api.analyze` with no `if __name__ == "__main__"` would start itself over."""

import gc
import pickle
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Callable
from pathlib import Path

from sextant.api.errors import SextantError
from sextant.api.memory import with_children_mb
from sextant.application.ports.scanner import Scanner, ScanReport, ScanRequest

# `-P` and the caller's own `sys.path`: the folder the command runs in is the repository it
# reads, and a `json.py` there is not the library's.
_CHILD = (
    "import sys; sys.path[:] = {path!r}; "
    "from sextant.api.child_process import _serve; _serve({answer!r})"
)


def in_child[**P, T](
    ended: Callable[[int], None],
    function: Callable[P, T],
    *arguments: P.args,
    **named: P.kwargs,
) -> T:
    """What `function` returns, or the error it raises, from a process of its own; `ended` is
    told the most that process held, in MiB. The function, its arguments and its answer are
    pickled, so the function is one a module defines."""
    request = pickle.dumps((gc.get_threshold(), function, arguments, named))
    with tempfile.TemporaryDirectory() as folder:
        answer = Path(folder) / "answer"
        # A `Path` may stand in `sys.path`, where an import passes over it.
        path = [one for one in sys.path if isinstance(one, str)]
        code = _CHILD.format(path=path, answer=str(answer))
        ran = subprocess.run([sys.executable, "-P", "-c", code], input=request, check=False)
        if ran.returncode != 0:
            raise SextantError(
                f"the process running `{function.__name__}` ended with exit code "
                f"{ran.returncode} and no answer"
            )
        failed, value, peak_mb = pickle.loads(answer.read_bytes())
    ended(peak_mb)
    if failed:
        raise value
    return value  # type: ignore[no-any-return]


def _serve(answer: str) -> None:
    """The child's side: reads the request on stdin and leaves the answer in the file."""
    thresholds, function, arguments, named = pickle.load(sys.stdin.buffer)
    gc.set_threshold(*thresholds)
    try:
        failed, value = False, function(*arguments, **named)
    except KeyboardInterrupt:
        sys.exit(130)  # Ctrl-C reaches the caller too, which says it
    except Exception as error:  # noqa: BLE001 — whatever it is, the caller raises it
        failed, value = True, _that_travels(error)
        value.add_note(f"In the process it ran in:\n{traceback.format_exc()}")
    Path(answer).write_bytes(pickle.dumps((failed, value, with_children_mb())))


def _that_travels(error: Exception) -> Exception:
    """`error`, or its type and message where `pickle` cannot build it again."""
    try:
        pickle.loads(pickle.dumps(error))
    except Exception:  # noqa: BLE001 — a constructor pickle calls raises anything
        return SextantError(f"{type(error).__name__}: {error}")
    return error


class ScannedInChild:
    """A `Scanner` whose scans run in processes of their own, `ended` told what each held."""

    def __init__(self, inner: Scanner, ended: Callable[[int], None]) -> None:
        self._inner = inner
        self._ended = ended

    def accepts(self, languages: set[str]) -> bool:
        return self._inner.accepts(languages)

    def capabilities(self) -> set[str]:
        return self._inner.capabilities()

    def rank(self) -> int:
        return self._inner.rank()

    def scan(self, request: ScanRequest) -> ScanReport:
        return in_child(self._ended, self._inner.scan, request)
