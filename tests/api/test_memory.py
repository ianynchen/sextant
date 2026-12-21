"""`--memory-limit`: how one number is split, what is refused, and what a run over it says."""

from pathlib import Path

import pytest

from sextant import api
from sextant.api.memory import Shares, shares_of


def test_the_shares_of_a_cap():
    assert shares_of(2048) == Shares(1024, 1024, 384, 512_000)
    assert shares_of(8192) == Shares(4096, 4096, 1024, 2_048_000)


@pytest.mark.parametrize("limit", [-1, 0, 64, 1024, 2047])
def test_the_api_refuses_a_smaller_cap(tmp_path: Path, limit: int):
    with pytest.raises(api.ConfigurationError, match="2048"):
        api.analyze(tmp_path, options=api.AnalyzeOptions(memory_limit_mb=limit))
    assert list(tmp_path.iterdir()) == []
