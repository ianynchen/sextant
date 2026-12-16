"""The defaults the registry, the adapter and the API share."""

# The CLI's own `--max-turns` default (2N design §1 fix round 1, M6): `_tradewind_agent`'s and
# `TradewindAgent.__init__`'s keyword default, and `api/enrichment.py`'s fallback when neither
# `--max-turns` nor `.sextant.yml enrich: max_turns:` is given.
DEFAULT_MAX_TURNS = 20
