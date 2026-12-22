"""A call to a gRPC service this module itself serves is not an outbound row (spec
2026-10-25 §3c, rulings 1 and 3).

The user's ruling: *"A service that calls its inbound endpoints is not an outbound call.
It's just a call hop that's traceable."* So a module that handles `helloworld.Greeter` gets
no outbound row for a client of `helloworld.Greeter`, whichever form serves it and whichever
form calls it.

## What "serves" means here

An inbound `grpc` row whose `handler` is set: some class of this module handles that RPC.
A row from a `.proto` alone has no handler and serves nothing, because a client module
compiles the same `.proto`. The engines already keep their own symbol-based fence (a module
class extending the stub's outer class); this pass is the identity-based half, and it runs
after the merge so every engine's rows are present.

## The exception: a call that names another address

Ruling 3: a client whose row carries a `peer` that is not this module keeps its outbound
row. No gRPC catalog reads a client's configured address yet, so every row's peer is NULL
today and every self-call is dropped. A configured name of the module itself (a service
name, a hostname) is not recognized as this module until OI-186 (SEXTANT-48): such a peer
reads as another host and the row stays outbound, which is the safe side.

## gRPC, actor and Celery

W27 (`self_exchange.py`) files a question, not a rule, for the other protocols, because
their far end may be another deployment. Ruling 3 builds the rule for gRPC. The actor
design (spec 2026-11-04 §3d item 5) applies it to `actor`: a key or topic the module
registers, inits or subscribes to is served here, so a call naming it is a hop. An actor
row comes from a registration call in code, never from a schema, so when this pass runs its
`handler` is always set: the registering method, as `single_call` wrote it. A key row's
handlers are named later, by its key class (`dispatch_hops.record_key_handlers`, after
this pass in the pipeline), and a key no handler here serves ends with `handler` NULL; it
was served when this pass read it, which is what keeps a call naming it a hop.

A Celery task name is served by the task the module defines (design 2026-12-21 §5d), so a
`send_task` of that name is a hop (`passes/handler_sends.py` writes it).

gRPC and actor differ only in what an outbound row names. A gRPC client names the service and the
inbound path adds `/<Method>`; an actor key or topic is named whole on both sides. A row
matches only a served identity of its own protocol.
"""

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.run import After, Pass

# OI-198: the other protocols' self-calls are re-checked under this rule as their own item.
# Each protocol maps to the separator between the identity an outbound row names and the
# method an inbound path adds after it; None where the inbound path is the identity whole.
_PROTOCOLS: dict[str, str | None] = {"grpc": "/", "actor": None, "celery": None}

# The hosts that name this module itself. IPv6 loopback appears both bare and bracketed.
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"})

# What names the row to drop: its `row_id` (follow-the-object, Ruling 7; the SQL says why).
_ROW_COLUMNS = ("row_id",)


def served_services(workspace: Workspace, protocol: str) -> dict[str, set[str]]:
    """Each `protocol` service identity this module handles, mapped to the wire paths it
    serves.

    From inbound rows of that protocol whose `handler` is set; a `grpc` inbound path is
    `<identity>/<Method>`, e.g. `helloworld.Greeter/SayHello`. An `actor` row's path is
    its identity whole, e.g. `stock`.
    """
    return {
        identity: set(paths) for identity, paths in served_handlers(workspace, protocol).items()
    }


def served_handlers(workspace: Workspace, protocol: str) -> dict[str, dict[str, set[str]]]:
    """`served_services`, with each served wire path mapped to its handlers: one read of
    `endpoints` for a pass that needs both (`resolve/passes/rpc_hops.py`). Only `protocol`'s rows:
    an identity is served in one protocol, and an actor key spelled like a gRPC service
    serves no RPC."""
    served: dict[str, dict[str, set[str]]] = {}
    for row_protocol, identity, path, handler in _served_rows(workspace):
        if row_protocol == protocol:
            served.setdefault(identity, {}).setdefault(path, set()).add(handler)
    return served


def _served_rows(workspace: Workspace) -> list[tuple[str, str, str, str]]:
    """`(protocol, identity, path, handler)` for each inbound row that serves an identity:
    a protocol in `_PROTOCOLS`, a handler and a path. A gRPC path with no `/<Method>` names
    no RPC and is skipped."""
    served: list[tuple[str, str, str, str]] = []
    for row in workspace.query("endpoints"):
        protocol = str(row["protocol"])
        if (
            protocol not in _PROTOCOLS
            or str(row["direction"]) != "inbound"
            or row["handler"] is None
            or row["path"] is None
        ):
            continue
        path = str(row["path"])
        method_separator = _PROTOCOLS[protocol]
        if method_separator is None:
            served.append((protocol, path, path, str(row["handler"])))
            continue
        identity, separator, _method = path.rpartition(method_separator)
        if separator:
            served.append((protocol, identity, path, str(row["handler"])))
    return served


def _is_this_module(peer: str | None) -> bool:
    """True when a call's address is absent or names the machine it runs on.

    The scheme and the port are ignored: `localhost`, `localhost:9000`,
    `http://localhost:9000` and `[::1]:9000` are all this module.

    A gRPC name-resolver target such as `dns:///localhost:9000` is not read as loopback,
    so such a row stays outbound (the safe side).
    """
    if peer is None:
        return True
    host = peer.split("://", 1)[-1].split("/", 1)[0]
    if host.startswith("["):
        host = host[: host.find("]") + 1]
    elif host.count(":") <= 1:
        host = host.split(":", 1)[0]
    return host.lower() in _LOOPBACK


def record_self_calls(workspace: Workspace) -> None:
    """Drops every outbound row for a service this module serves, unless its peer names
    another host."""
    served = {(protocol, identity) for protocol, identity, _, _ in _served_rows(workspace)}
    if not served:
        return
    rows = [
        {column: row.get(column) for column in _ROW_COLUMNS}
        for row in workspace.query("endpoints")
        if str(row["protocol"]) in _PROTOCOLS
        and str(row["direction"]) == "outbound"
        and row["path"] is not None
        and (str(row["protocol"]), str(row["path"])) in served
        and _is_this_module(None if row["peer"] is None else str(row["peer"]))
    ]
    workspace.derive("self_call_endpoints_drop", rows=rows)
    # The entries bound to a dropped row go with it (Ruling 7).
    workspace.derive("endpoint_rows_follow")


PASS = Pass(
    "record_self_calls",
    lambda run: record_self_calls(run.workspace),
    after=(
        After(
            "derive_endpoints",
            "a call of a service this module serves is a hop and no outbound row (spec 2026-10-25 "
            "§3c): both ends are rows the engines wrote",
        ),
    ),
)
