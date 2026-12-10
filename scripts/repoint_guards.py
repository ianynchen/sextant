"""Re-point each guard whose anchor moved to another file.

    python scripts/repoint_guards.py

For every `Edit` in `scripts/guard_check.py`'s `GUARDS` whose `find` no longer occurs
`occurrences` times in its `path`, it finds the single file under `src/` where it does, and
rewrites that `Edit`'s `path=` in place, as a string. It refuses (exit 1, and names the guard)
where no file holds the anchor that many times, more than one does, or the `Edit` is built in
a loop (its `path=` is no one place to rewrite); it then writes nothing.
"""

import ast
import importlib.util
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent


def _load(registry: Path):
    spec = importlib.util.spec_from_file_location(registry.stem, registry)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # `dataclasses` resolves a class's annotations through the module it is in.
    sys.modules[registry.stem] = module
    spec.loader.exec_module(module)
    return module


def _holders(src: Path, find: str, occurrences: int) -> list[str]:
    found = []
    for path in sorted(src.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if text.count(find) == occurrences:
            found.append(path.relative_to(src).as_posix())
    return found


def _written(source: bytes, registry: Path, namespace: dict) -> dict[object, list[tuple[int, int]]]:
    """Each `Edit(...)` call that evaluates on its own, to the byte spans of its `path=`. A call
    built from a loop's names (an f-string over `family`) is not one: it cannot be re-pointed
    in place."""
    # `ast` offsets count UTF-8 bytes from the start of a line.
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    found: dict[object, list[tuple[int, int]]] = {}
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Edit"):
            continue
        value = next((one.value for one in node.keywords if one.arg == "path"), None)
        if value is None:
            continue
        try:
            edit = eval(compile(ast.Expression(node), str(registry), "eval"), namespace)
        except NameError:
            continue
        found.setdefault(edit, []).append(
            (
                starts[value.lineno - 1] + value.col_offset,
                starts[value.end_lineno - 1] + value.end_col_offset,
            )
        )
    return found


def repoint(registry: Path, src: Path) -> int:
    source = registry.read_bytes()
    namespace = vars(_load(registry))
    written = _written(source, registry, namespace)
    rewrites: list[tuple[int, int, bytes]] = []
    refused = 0
    for guard, edit in (
        (key, one) for key, held in namespace["GUARDS"].items() for one in held.edits
    ):
        current = src / edit.path
        if current.is_file() and current.read_text(encoding="utf-8").count(edit.find) == (
            edit.occurrences
        ):
            continue
        holders = _holders(src, edit.find, edit.occurrences)
        if len(holders) != 1 or edit not in written:
            reason = "is not written as one call" if len(holders) == 1 else "is in"
            print(f"refused: {guard}: anchor {edit.find!r} {reason} {holders or 'no file'}")
            refused += 1
            continue
        rewrites += [(*span, f'"{holders[0]}"'.encode()) for span in written[edit]]
        print(f"re-pointed: {guard}: {edit.path} -> {holders[0]}")
    if refused:
        return 1
    for start, end, text in sorted(set(rewrites), reverse=True):
        source = source[:start] + text + source[end:]
    if rewrites:
        registry.write_bytes(source)
    return 0


if __name__ == "__main__":
    sys.exit(repoint(_REPO / "scripts" / "guard_check.py", _REPO / "src"))
