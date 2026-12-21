"""Does a rewire change any fact? Two source trees, analysed over the same repositories.

    python scripts/facts_diff.py OLD_SRC NEW_SRC [--repo PATH ...] [--jobs N] [--bundles]
                                  [--new-option=--FLAG=VALUE ...]

It runs `sextant module analyze` with `PYTHONPATH=OLD_SRC`, then with `NEW_SRC`, each into a
fresh workspace, over every directory `fixtures/` tracks and every `--repo` (the 13 Python pin
repositories). It compares every facts `.jsonl` file (`<workspace>/facts/`, where
`application/stages/analyze.py` writes them) and `metadata.json` byte for byte, then every
table of the workspace database (`<workspace>/workspace.duckdb`), which holds what `resolve`
derives after the facts are written: every column, the rows in any order. DuckDB compares one
table at a time (`EXCEPT ALL` both ways), so no table is held in this process. It prints the
first differing line of each file, and a row only one side holds of each table, that differs.
With `--bundles`, each tree also renders and exports what it analysed (`sextant module render`,
then `export`), and every file of the two bundles is compared, the two documents of `render/`
among them: a Parquet file by its columns and its rows IN ORDER (the order is part of what a
bundle says, NFR-1), every other file byte for byte. Exit 1 on any difference; where an
analysis fails with one tree and not the other, or with both but with different messages
(elapsed times aside); and where an analysis succeeds and writes no facts file or no workspace
database. An analysis that fails with both trees alike is printed and is no difference.

`--new-option` hands its value to the analyses of `NEW_SRC` alone, so one tree named twice shows
what a flag changes: `--new-option=--memory-limit=2048` must change nothing.

Each source tree needs its own extractor at `sextant/extractor-jvm/sextant-extractor.jar`
(git-ignored, so `git archive` leaves it out): a frozen copy without one is refused rather than
run against another tree's.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

_REPO = Path(__file__).resolve().parent.parent
_JAR = Path("sextant") / "extractor-jvm" / "sextant-extractor.jar"
_DATABASE = "workspace.duckdb"
# What DuckDB may hold while it compares two databases; past it, it spills to disk. Measured on
# Home Assistant's 3.2 GB workspace: 1 GB is enough (1.25 GB peak, 12 s), 512 MB is not.
_DUCKDB_MEMORY = "2GB"
# The columns that hold a digest of Sextant's own code (`resources.code_identity`, OI-325): the
# key a re-run reuses a resolve or a scanned document by. Two trees differ there by design,
# whatever they derive, so these alone are not compared.
_CODE_DIGESTS = {"resolve_stamp": "key", "scan_reuse": "key"}


def _fixtures() -> list[Path]:
    tracked = subprocess.run(
        ["git", "ls-files", "fixtures"], cwd=_REPO, check=True, capture_output=True, text=True
    ).stdout.split()
    return sorted({_REPO / "fixtures" / one.split("/")[1] for one in tracked if one.count("/") > 1})


def _first_difference(old: bytes, new: bytes) -> str:
    old_lines, new_lines = old.splitlines(), new.splitlines()
    for number, (one, other) in enumerate(zip(old_lines, new_lines), start=1):
        if one != other:
            return f"line {number}\n    old: {one.decode()[:300]}\n    new: {other.decode()[:300]}"
    return f"line {min(len(old_lines), len(new_lines)) + 1}: one file ends first"


def _run(src: Path, verb: str, module: Path, *options: str) -> str | None:
    """`sextant module <verb> <module>` with `src`: its failure output, None where it
    succeeded."""
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "from sextant.cli.app import cli; cli()",
            "module",
            verb,
            str(module),
            *options,
        ],
        env={**os.environ, "PYTHONPATH": str(src)},
        check=False,
        capture_output=True,
        text=True,
    )
    return None if done.returncode == 0 else (done.stdout + done.stderr)[-2000:]


def _analyze(
    src: Path, repo: Path, workspace: Path | None, options: Sequence[str] = ()
) -> str | None:
    """The analysis's failure output, None where it succeeded."""
    where = ["--workspace", str(workspace)] if workspace is not None else []
    return _run(src, "analyze", repo, *where, *options)


def _facts(root: Path) -> dict[str, Path]:
    """Each facts file under `root`, by its path there. Read one pair at a time when compared,
    so no repository's facts are held whole."""
    return {
        path.relative_to(root).as_posix(): path
        for path in root.rglob("*.jsonl")
        if "facts" in path.relative_to(root).parts
    }


def _columns(connection: duckdb.DuckDBPyConnection, database: str) -> dict[str, list[tuple]]:
    """Each table of one attached database, to its columns and their types, in order."""
    found: dict[str, list[tuple]] = {}
    for table, column, kind in connection.execute(
        "SELECT table_name, column_name, data_type FROM duckdb_columns() "
        "WHERE database_name = ? AND schema_name = 'main' ORDER BY table_name, column_index",
        [database],
    ).fetchall():
        found.setdefault(table, []).append((column, kind))
    return found


def _table_differences(old: Path, new: Path) -> list[tuple[str, str]]:
    """Each table of two workspace databases that differs, with what shows it: a row one side
    holds and the other does not, every column but a code digest, rows in any order. DuckDB
    compares one table at a time (`EXCEPT ALL` both ways), so no table is held here, within
    `_DUCKDB_MEMORY`, spilling past it into a folder beside the old database."""
    found = []
    with duckdb.connect() as connection:
        connection.execute(f"SET memory_limit = '{_DUCKDB_MEMORY}'")
        spill = str(old.parent / "duckdb-spill").replace("'", "''")
        connection.execute(f"SET temp_directory = '{spill}'")
        for name, database in (("older", old), ("newer", new)):
            path = str(database).replace("'", "''")
            connection.execute(f"ATTACH '{path}' AS {name} (READ_ONLY)")
        older, newer = _columns(connection, "older"), _columns(connection, "newer")
        for table in sorted(older.keys() | newer.keys()):
            if older.get(table) != newer.get(table):
                found.append(
                    (
                        table,
                        f"its columns\n    old: {older.get(table)}\n    new: {newer.get(table)}",
                    )
                )
                continue
            columns = ", ".join(
                f'"{column}"' for column, _ in older[table] if column != _CODE_DIGESTS.get(table)
            )
            only = [
                connection.execute(
                    f'SELECT {columns} FROM {one}.main."{table}" EXCEPT ALL '
                    f'SELECT {columns} FROM {other}.main."{table}" LIMIT 1'
                ).fetchone()
                for one, other in (("older", "newer"), ("newer", "older"))
            ]
            if only != [None, None]:
                found.append((table, f"a row\n    old: {only[0]}\n    new: {only[1]}"))
    return found


def _parquet_difference(old: Path, new: Path) -> str | None:
    """Where two Parquet files differ: their columns, or the first row (numbered from 1) that
    one holds at its place and the other does not. None where they are the same."""
    with duckdb.connect() as connection:
        shapes = [
            connection.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]).fetchall()
            for path in (old, new)
        ]
        if shapes[0] != shapes[1]:
            return f"its columns\n    old: {shapes[0]}\n    new: {shapes[1]}"
        numbered = "SELECT row_number() OVER () AS n, * FROM read_parquet({})"
        rows = [
            connection.execute(
                f"({numbered.format('$1')}) EXCEPT ALL ({numbered.format('$2')}) ORDER BY n LIMIT 1",
                [str(one), str(other)],
            ).fetchone()
            for one, other in ((old, new), (new, old))
        ]
    if rows == [None, None]:
        return None
    return f"a row\n    old: {rows[0]}\n    new: {rows[1]}"


def _bundles(src: Path, repo: Path, scratch: Path) -> dict[str, bytes | Path]:
    """Every file of the bundles `src` exports from the analysis `_one_side` just wrote under
    `scratch`, by its path under `bundle/`: one bundle, or one per module of a multi-module
    root. The documents are rendered first, because a bundle ships them where they exist. A
    render or an export that fails is an entry holding its output, so a failure on one side
    only differs."""
    out = scratch / "bundle"
    shutil.rmtree(out, ignore_errors=True)
    workspace = scratch / "workspace"
    modules = (
        [(repo, workspace, out)]
        if (workspace / _DATABASE).is_file()
        else [
            (results.parent, results, out / results.relative_to(scratch / "copy").parent)
            for results in sorted((scratch / "copy").rglob(".sextant"))
        ]
    )
    found: dict[str, bytes | Path] = {}
    for module, results, target in modules:
        for verb, options in (("render", ()), ("export", ("--out", str(target)))):
            failure = _run(src, verb, module, "--workspace", str(results), *options)
            if failure is not None:
                name = target.relative_to(scratch).as_posix()
                found[f"{name}/{verb} failed"] = _without_times(failure).encode()
    found |= {
        f"bundle/{path.relative_to(out).as_posix()}": path
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }
    return found


def _results(root: Path) -> dict[str, bytes | Path]:
    """The facts files, the workspace database and `metadata.json` one analysis wrote under
    `root`, each by its path: each is compared where it lies."""
    others = {name: root / name for name in (_DATABASE, "metadata.json")}
    return {**_facts(root), **{name: path for name, path in others.items() if path.is_file()}}


def _read(held: bytes | Path) -> bytes:
    return held.read_bytes() if isinstance(held, Path) else held


def _set_aside(found: dict[str, bytes | Path], folder: Path) -> dict[str, bytes | Path]:
    """`found`, each file in it moved under `folder`, at its name there."""
    moved: dict[str, bytes | Path] = {}
    for name, value in found.items():
        if isinstance(value, Path):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            value = Path(shutil.move(value, folder / name))
        moved[name] = value
    return moved


def _one_side(
    src: Path, repo: Path, scratch: Path, options: Sequence[str] = ()
) -> tuple[dict[str, bytes | Path], str | None]:
    """The facts `src` writes for `repo`, and its failure output. A multi-module root takes no
    `--workspace` (each module writes its own `.sextant/`), so it is analysed in a copy, whose
    results are removed before each side's run, so each side starts fresh."""
    workspace = scratch / "workspace"
    shutil.rmtree(workspace, ignore_errors=True)
    failure = _analyze(src, repo, workspace, options)
    if failure is None:
        return _results(workspace), None
    if "multi-module root" not in failure:
        return {}, failure
    # A fixture's build names its siblings (`<module>../orders-service</module>`), so the
    # fixtures folder is copied whole for one.
    whole = repo.parent if repo.parent == _REPO / "fixtures" else None
    copy = scratch / "copy" / repo.name
    if not copy.exists():
        shutil.copytree(
            whole or repo,
            copy.parent if whole else copy,
            ignore=shutil.ignore_patterns(".sextant"),
            symlinks=True,
        )
    for results in list(copy.parent.rglob(".sextant")):
        shutil.rmtree(results)
    failure = _analyze(src, copy, None, options)
    found: dict[str, bytes | Path] = {}
    for results in copy.parent.rglob(".sextant"):
        prefix = results.relative_to(copy.parent).as_posix()
        found |= {f"{prefix}/{name}": data for name, data in _results(results).items()}
    return found, failure


def _without_times(failure: str) -> str:
    """A failure's text without the elapsed times a build prints (`BUILD FAILED in 357ms`),
    which differ from run to run."""
    return re.sub(r"\b\d+(?:\.\d+)?\s*(?:ms|s|m|h)\b", "<time>", failure)


def _compare(
    old_src: Path,
    new_src: Path,
    repo: Path,
    scratch: Path,
    bundles: bool = False,
    new_options: Sequence[str] = (),
) -> tuple[str, list[str]]:
    """One repository's outcome and the lines that show it: `same`; `differs`; `fails` with
    both trees with the same failure, which is no difference; or `error`, an analysis that
    succeeded and wrote no facts file, so that there is nothing to compare."""
    old, old_failure = _one_side(old_src, repo, scratch)
    if bundles and old_failure is None:
        old |= _bundles(old_src, repo, scratch)
    # Both sides analyse at the same paths, which the facts and tables hold; so the old side's
    # files are moved aside before the new side's run empties those paths.
    old = _set_aside(old, scratch / "old")
    new, new_failure = _one_side(new_src, repo, scratch, new_options)
    if bundles and new_failure is None:
        new |= _bundles(new_src, repo, scratch)
    for missing, written in (
        ("facts file", lambda name: name.endswith(".jsonl")),
        ("workspace database", lambda name: _DATABASE in name),
    ):
        empty = [
            label
            for label, facts, failure in (("old", old, old_failure), ("new", new, new_failure))
            if failure is None and not any(map(written, facts))
        ]
        if empty:
            return "error", [f"{repo}: the {' and '.join(empty)} analysis wrote no {missing}"]
    if old_failure is not None and new_failure is not None:
        if _without_times(old_failure) != _without_times(new_failure):
            return "differs", [
                f"{repo}: the analysis fails with both trees, differently:",
                f"old: {old_failure}",
                f"new: {new_failure}",
            ]
        return "fails", [f"{repo}: {new_failure.strip().splitlines()[-1]}"]
    if old_failure is not None or new_failure is not None:
        label = "old" if old_failure is not None else "new"
        return "differs", [f"{repo}: the {label} analysis failed:\n{old_failure or new_failure}"]
    found = [
        f"{repo}: {name} only in {'old' if name in old else 'new'}"
        for name in sorted(old.keys() ^ new.keys())
    ]
    for name in sorted(old.keys() & new.keys()):
        one, other = old[name], new[name]
        if name.endswith(_DATABASE) and isinstance(one, Path) and isinstance(other, Path):
            found += [
                f"{repo}: {name}/{table} differs at {shown}"
                for table, shown in _table_differences(one, other)
            ]
            continue
        if name.endswith(".parquet") and isinstance(one, Path) and isinstance(other, Path):
            shown = _parquet_difference(one, other)
            if shown is not None:
                found.append(f"{repo}: {name} differs at {shown}")
            continue
        old_bytes, new_bytes = _read(one), _read(other)
        if old_bytes != new_bytes:
            found.append(f"{repo}: {name} differs at {_first_difference(old_bytes, new_bytes)}")
    return ("differs" if found else "same"), found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("old_src", type=Path)
    parser.add_argument("new_src", type=Path)
    parser.add_argument("--repo", action="append", type=Path, default=[])
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--bundles", action="store_true")
    parser.add_argument("--new-option", action="append", default=[])
    args = parser.parse_args(argv)
    for src in (args.old_src, args.new_src):
        if not (src / _JAR).is_file():
            print(f"no extractor at {src / _JAR}: build or copy it first")
            return 1
    repos = [*_fixtures(), *(repo.resolve() for repo in args.repo)]
    with tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor(args.jobs) as pool:
        results = pool.map(
            lambda index: _compare(
                args.old_src.resolve(),
                args.new_src.resolve(),
                repos[index],
                Path(scratch, str(index)),
                args.bundles,
                args.new_option,
            ),
            range(len(repos)),
        )
        outcomes = []
        for repo, (outcome, found) in zip(repos, results):
            print(f"{outcome:7}  {repo}", flush=True)
            for line in found:
                print(f"  {line}")
            outcomes.append(outcome)
    print(
        f"{len(repos)} repositories, {outcomes.count('differs')} differ, "
        f"{outcomes.count('error')} wrote no facts or no database, "
        f"{outcomes.count('fails')} fail with both trees alike"
    )
    return 1 if "differs" in outcomes or "error" in outcomes else 0


if __name__ == "__main__":
    sys.exit(main())
