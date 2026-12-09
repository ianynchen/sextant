"""Every `sextant.*` module imports alone, in an interpreter that has imported no other.

Imported in the order a test suite happens to use, a module can lean on another having been
imported first: an import cycle that one order hides, or a name a sibling put in place. The
structure refactor turns modules into packages and moves names between them, which is where
such a dependence is made. Each module is imported here in a fresh process.

The modules are shared among a few `python -c` processes, and each forks a child per module
before importing anything of `sextant`, so every import starts from an interpreter with none
of it loaded, at the cost of one fork rather than one interpreter start.
"""

import os
import subprocess
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
_PROCESSES = 4

# Prints each module whose import fails alone, with the error's last line.
_IMPORT_EACH_ALONE = """
import os, sys, traceback
for name in sys.argv[1:]:
    pid = os.fork()
    if pid == 0:
        try:
            __import__(name)
        except BaseException:
            print(name, traceback.format_exc().strip().splitlines()[-1], flush=True)
            os._exit(1)
        os._exit(0)
    status = os.waitpid(pid, 0)[1]
    if status not in (0, 1 << 8):  # exit 1 printed its own line
        print(name, "ended with wait status", status, flush=True)
"""


def _modules() -> list[str]:
    return sorted(
        ".".join(path.relative_to(_SRC).with_suffix("").parts).removesuffix(".__init__")
        for path in (_SRC / "sextant").rglob("*.py")
    )


def test_every_module_imports_in_a_fresh_interpreter():
    modules = _modules()
    running = [
        subprocess.Popen(
            [sys.executable, "-c", _IMPORT_EACH_ALONE, *modules[start::_PROCESSES]],
            env={**os.environ, "PYTHONPATH": str(_SRC)},
            stdout=subprocess.PIPE,
            text=True,
        )
        for start in range(_PROCESSES)
    ]
    failed = [line for one in running for line in one.communicate(timeout=120)[0].splitlines()]

    assert failed == []
    assert [one.returncode for one in running] == [0] * _PROCESSES
