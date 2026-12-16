"""Lists the declared type of each field."""

import json

from sextant.application.ports.workspace import Workspace


def field_types_by_symbol(workspace: Workspace) -> dict[str, str]:
    """Every declared field's own type, BARE (D00 §5a — a signature's type
    reference carries no module coordinates, the `single_call.
    destination._argument_type_identity` precedent), keyed by the field's own FULL
    symbol — the coordinate space `annotations.target` shares, which is what
    an `@GrpcClient` field's own target joins against."""
    result: dict[str, str] = {}
    for row in workspace.query("fields"):
        raw = row["returns"]
        if raw is None:
            continue
        returns = json.loads(str(raw))
        symbol = returns.get("symbol") if isinstance(returns, dict) else None
        if symbol:
            result[str(row["symbol"])] = str(symbol)
    return result
