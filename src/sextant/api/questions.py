"""Answers a named question from a module's workspace."""

from pathlib import Path

from sextant.api.errors import ConfigurationError
from sextant.api.layout import _refuse_if_unanalyzed, _workspace_dir_of
from sextant.application.query.questions import QUESTIONS as _QUESTIONS
from sextant.application.query.questions import QuestionRefused, answer
from sextant.storage.duckdb.workspace import DuckDbWorkspace

# The questions `query` answers, in their order — re-exported so a caller reads the set
# from the facade it calls rather than from the application layer behind it.
QUESTIONS = _QUESTIONS


def query(
    path: Path, question: str, *, symbol: str, workspace: Path | None = None
) -> list[dict[str, object]] | dict[str, list[dict[str, object]]]:
    """One of the six module-scope questions (`QUESTIONS`: source, callers, callees,
    implementations, uses, impact) about `symbol`, answered from the workspace `analyze`
    left at `path` — in process, with no CLI equivalent (spec 2026-10-22 §5).

    A list of `{"symbol", "file", "line_start", "line_end"}` sorted by symbol, or for
    `impact` the three partitions `{"definite", "possible", "unknown_regions"}`. Each
    `unknown_regions` entry is `{"symbol", "reason"}`, whose `symbol` is a caller's full
    symbol for a call whose callee body was not read, and an ancestor's bare descriptor for
    an ancestor this workspace never scanned. Reads the workspace and never re-analyzes. Raises `NotAnalyzedError` where `render` would, and
    `ConfigurationError` for a question that is not one of the six or a symbol the
    workspace does not hold.

    `workspace` names the results folder to read, as `render`'s `--workspace` does: a
    folder that holds several modules (Android design M6) needs it, and the refusal there
    names each module's `workspace=<path>`."""
    workspace_dir = _workspace_dir_of(path, workspace)
    _refuse_if_unanalyzed(path, workspace_dir, lambda results: f"workspace={results}")
    graph = DuckDbWorkspace(workspace_dir / "workspace.duckdb")
    try:
        return answer(graph, question, symbol=symbol)
    except QuestionRefused as refused:
        raise ConfigurationError(str(refused)) from refused
    finally:
        graph.close()
