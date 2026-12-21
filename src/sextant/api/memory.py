"""`--memory-limit`: how much of it each part of an analysis gets."""

from dataclasses import dataclass

from sextant.api.errors import ConfigurationError

# The smallest limit, and the one `--memory-limit` with no value means (ruled 2026-12-07).
LEAST_MB = 2048


@dataclass(frozen=True)
class Shares:
    """What each part may hold. The JVM extractor, the fact load and the resolve run one after
    the other, so each is measured against the whole limit: the first two take half of it,
    and the resolve leaves DuckDB an eighth, because its own rows and indexes take the rest."""

    jvm_heap_mb: int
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
        jvm_heap_mb=limit_mb // 2,
        load_mb=limit_mb // 2,
        resolve_mb=max(384, limit_mb // 8),
        cached_rows=limit_mb * 250,
    )
