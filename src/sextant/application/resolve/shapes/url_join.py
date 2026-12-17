"""Joins a relative address onto a base by a library's measured rule."""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

# The join Ktor's `DefaultRequest` makes, read off its 3.6.0 bytecode
# (`DefaultRequest$Plugin.mergeUrls` and `concatenatePath`) and measured by CP-54 rows 51-60:
# a relative path REPLACES the base's last segment (a base ending in `/` has an empty last
# segment, so it keeps every directory), and the base's query follows the call's own.
REPLACE_LAST_SEGMENT = "replace_last_segment"
# The join Vert.x's `WebClientBase` makes, measured by CP-56 row group (e) (rows 123-132): a
# client's default host and port fill a request that names neither, each part on its own, a
# request's own part wins, and an absolute request reads neither. It moves only the peer:
# Vert.x never rewrites the path.
FILL_AUTHORITY = "fill_authority"
# The join httpx's `Client._merge_url` makes (0.28.1, quoted and measured in
# `scripts/probes/requests_httpx_rules.md` "base_url"): the base's path is made to end in `/`,
# the relative address's leading `/`s are stripped, and the rest is APPENDED — a leading `/`
# never resets to the host's root — then dot segments are removed.
APPEND_TO_BASE = "append_to_base"
JOINS = (REPLACE_LAST_SEGMENT, FILL_AUTHORITY, APPEND_TO_BASE)
# The joins a ladder of block or argument rungs may declare.
LADDER_JOINS = (REPLACE_LAST_SEGMENT, APPEND_TO_BASE)


@dataclass(frozen=True)
class RequestUrl:
    """One call's `request_url`, what it sets on the request's URL before its address is read
    (`client_base_key.request_url_of`)."""

    scheme: str
    # None: the call sets no port, so the base's stays.
    port: int | None


def has_host(address: str) -> bool:
    """An absolute address: a scheme and a host, which is what replaces a base (CP-54
    rows 55, 85) where a relative one would be resolved against it (row 86)."""
    split = urlsplit(address)
    return bool(split.scheme) and bool(split.hostname)


def join_url(
    base: str,
    relative: str,
    rule: str,
    request: RequestUrl | None = None,
    default_ports: Mapping[str, int] | None = None,
    path_only: bool = False,
) -> str | None:
    """`relative` sent from a client whose base is `base`, under the framework's `rule` — or
    None where the join DECLINES: the address is one whose result is not modelled, and the
    caller keeps it unresolved rather than publishing a string the framework never sends.

    Only `replace_last_segment` exists. Ktor sends a client with no base to its request
    builder's origin, `http://localhost` (CP-54 rows 50, 57), and this join with that origin
    as the base gives the same URL — but the reader never assumes that a client has none.

    `request` is what the CALL sets on its request's URL before the address is read (a
    WebSocket call's scheme, and its port where it sets one, `request_url` on its row), and
    `default_ports` the scheme's default port each is rendered against: see
    `_with_request_scheme`. `path_only` reads `relative` as a path handed over as it stands,
    never parsed as an address: see `_path_onto`."""
    if rule == APPEND_TO_BASE and request is None and not path_only:
        return _append_to_base(base, relative)
    if rule != REPLACE_LAST_SEGMENT:
        raise ValueError(f"no join rule {rule!r}; the rules are {list(JOINS)}")
    if request is None:
        if path_only:
            return _path_onto(base, relative)
        return _replace_last_segment(base, relative)
    return _with_request_scheme(base, relative, request, default_ports or {}, path_only)


def _with_request_scheme(
    base: str,
    relative: str,
    request: RequestUrl,
    ports: Mapping[str, int],
    path_only: bool = False,
) -> str | None:
    """The join for a call that sets its own scheme on the request before its address is
    read, as Ktor 3.6.0 sends it (CP-54 rows 61-62, 94-113; `ktor-client-core`'s
    `websocket.BuildersKt` lambdas set the protocol, and `wss("…")` and `webSocketSession`
    the port, then `DefaultRequest$Plugin.mergeUrls` keeps the request's protocol, and its
    port where one is set, over the base's — bytecode 50-72):

    - **the path and query are the `DefaultRequest` join's** (rows 99, 104), `_replace_last_segment`;
    - **the scheme is the call's** (rows 95-98);
    - **the port is the call's where it sets one, else the base's** — the base's own, or its
      scheme's default — and written only where it differs from the CALL's scheme's default
      (row 94): `ws` over `https://h/` is `ws://h:443/…` (rows 61, 95), `wss("…")` over
      `https://h:8443/` is `wss://h/…` (row 101), `wss(path = …)` over `http://h/` is
      `wss://h:80/…` (row 106);
    - **an absolute address is sent as written** (rows 110-112), whatever scheme the call sets;
    - **declined**: a protocol-relative address (it takes the call's scheme, row 113, measured
      for `ws` alone), a scheme with no host (as for the HTTP join), a base carrying user info,
      and a scheme the port table does not name.
    """
    if path_only:
        joined = _path_onto(base, relative)
    else:
        scheme, refused = _scheme_of(relative)
        if refused:
            return None
        if scheme is not None:
            return relative if has_host(relative) else None
        if len(relative) - len(relative.lstrip("/")) >= 2:
            return None
        joined = _replace_last_segment(base, relative)
    origin = urlsplit(base)
    if joined is None or "@" in origin.netloc:
        return None
    try:
        stated = origin.port
    except ValueError:
        return None
    base_port = stated if stated is not None else ports.get(origin.scheme)
    default = ports.get(request.scheme)
    if base_port is None or default is None:
        return None
    port = base_port if request.port is None else request.port
    host = origin.netloc if stated is None else origin.netloc[: origin.netloc.rfind(":")]
    sent = urlsplit(joined)
    authority = host if port == default else f"{host}:{port}"
    return urlunsplit((request.scheme, authority, sent.path, sent.query, sent.fragment))


def _path_onto(base: str, path: str) -> str | None:
    """`path` joined onto `base` where it is a PATH handed to the request as it stands — Ktor's
    parts form, `url(scheme, host, port, path)`, which calls `URLBuilderKt.set` and so
    `setEncodedPath(path)`, never `takeFrom` (CP-54 rows 124-134). Nothing in the text is
    parsed: it is split on `/` into segments as `setEncodedPath` splits it, and those join the
    base's by `concatenatePath`, as a relative address's do. So `//x/y` is the path `//x/y` on
    the base's host (rows 124, 129), not an authority; a whole URL replaces the base's last
    segment like any path without a leading `/` (rows 125, 130); and the base's query follows
    the path (rows 133-134), the request carrying none of its own. A `?` or `#` in the text
    declines — Ktor writes it as it stands (rows 126-127, 131), and how a base's query follows
    it is not measured."""
    if marks_query_or_fragment(path):
        return None
    origin = urlsplit(base)
    segments = _concatenate_path(_encoded_segments(origin.path), _encoded_segments(path))
    return urlunsplit(
        (origin.scheme, origin.netloc, _join_path(segments), origin.query, origin.fragment)
    )


def marks_query_or_fragment(text: str) -> bool:
    """Whether a path the request is handed as it stands carries the mark that, in an
    address, starts a query or a fragment."""
    return any(mark in text for mark in "?#")


def _replace_last_segment(base: str, relative: str) -> str | None:
    """Ktor 3.6.0's `DefaultRequest$Plugin.mergeUrls(defaultUrl, requestUrl)`, read off the
    bytecode of `ktor-client-core` 3.6.0, with the parsing its two inputs went through
    (`ktor-http` 3.6.0's `URLParserKt.takeFromUnsafe`, `findScheme` and
    `URLBuilderKt.setEncodedPath`):

    - **the early return is on a HOST, not a scheme** (`mergeUrls` bytecode 15-38): a request
      carrying a host is left as Ktor parsed it. Here it is returned AS WRITTEN — Ktor
      re-renders it (a default port dropped, say), which is not modelled. A request carrying
      no scheme takes the base's first (0-12), so a protocol-relative `//host/x` is sent with
      the base's scheme (CP-54 row 83). Two or more leading slashes start an authority
      whatever their number (`takeFromUnsafe` 461-643), so `///x/y` is host `x` (row 84);
    - **a scheme and no host DECLINES**: `gemini-pro:generateContent` keeps its own scheme
      over the base's host, and Ktor writes the base's port explicitly because the new
      scheme's default differs — `gemini-pro://…:443/v1beta/models/generateContent` (rows
      81-82). Reproducing that needs `URLProtocol`'s default-port table, and the result is a
      URL no engine serves, so it is not published. So does a scheme `findScheme` refuses
      (an illegal character before the `:`; Ktor throws), and an authority with no host;
    - the path is `concatenatePath(base segments, request segments)` (75-91);
    - the fragment is the request's where it has one, the base's otherwise (94-124);
    - the query is the REQUEST's parameters, then each of the base's whose name the request
      does not carry (127-281) — so `?limit=5` over a base `?key=1` is `?limit=5&key=1`
      (row 59), and a name both carry keeps the request's values only.

    Not modelled: `encodeURLPath`'s percent-encoding of characters a path may not carry
    (an address as the code writes it is kept as written), user info and port in the
    REQUEST (a relative address has neither), and a trailing `?` with no parameters.
    """
    scheme, refused = _scheme_of(relative)
    if refused:
        return None
    rest = relative if scheme is None else relative[len(scheme) + 1 :]
    slashes = len(rest) - len(rest.lstrip("/"))
    if slashes >= 2:
        authority = rest[slashes:]
        if not authority or authority[0] in "/?#":
            return None
        if scheme is not None:
            return relative
        return f"{urlsplit(base).scheme}://{authority}"
    if scheme is not None:
        return None
    request = urlsplit(relative)
    origin = urlsplit(base)
    segments = _concatenate_path(
        _encoded_segments(origin.path),
        _request_segments(request.path, relative[len(request.path) : len(request.path) + 1]),
    )
    query = "&".join(_merged_parameters(_parameters(request.query), _parameters(origin.query)))
    # `urlunsplit` writes a path that does not start with `/` after one, as
    # `URLUtilsKt.appendUrlFullPath` does, and omits an empty query and fragment.
    return urlunsplit(
        (
            origin.scheme,
            origin.netloc,
            _join_path(segments),
            query,
            request.fragment or origin.fragment,
        )
    )


def _append_to_base(base: str, relative: str) -> str | None:
    """httpx 0.28.1's `Client._merge_url` (probe "base_url", every row of its table):
    `base_url.raw_path + merge_url.raw_path.lstrip("/")` over a base whose path ends in `/`
    (`_enforce_trailing_slash`), then dot segments removed — so `/users`, `users` and `./users`
    over `…/api` are all `…/api/users`, `../x` is `…/x`, an empty address is `…/api/`, and a
    query the address carries is kept. A protocol-relative `//other.example/x` keeps the base's
    host and appends its path (`…/api/x`).

    DECLINES (None) what the probe did not measure: an address with a scheme and no host, a
    fragment, a `//` with no host, a base carrying a query or a fragment."""
    request = urlsplit(relative)
    origin = urlsplit(base)
    if request.scheme or request.fragment:
        return None
    if relative.startswith("//") and not request.hostname:
        return None
    if origin.query or origin.fragment:
        return None
    directory = origin.path if origin.path.endswith("/") else origin.path + "/"
    path = _without_dot_segments(directory + request.path.lstrip("/"))
    return urlunsplit((origin.scheme, origin.netloc, path, request.query, ""))


def _without_dot_segments(path: str) -> str:
    """RFC 3986 §5.2.4 on an absolute path, the normalisation httpx's `copy_with` applies to
    the merged path (probe "base_url": `…/api/../x` is `…/x`)."""
    kept: list[str] = []
    segments = path.split("/")[1:]
    for position, segment in enumerate(segments):
        last = position == len(segments) - 1
        if segment == ".":
            if last:
                kept.append("")
            continue
        if segment == "..":
            if kept:
                kept.pop()
            if last:
                kept.append("")
            continue
        kept.append(segment)
    return "/" + "/".join(kept)


def _scheme_of(address: str) -> tuple[str | None, bool]:
    """`URLParserKt.findScheme`, as `(scheme, refused)`: the text before the first `:`,
    unless a `/`, `?` or the fragment's mark comes first (no scheme). A scheme starts with a
    letter and continues with letters, digits, `+`, `-` or `.`; any other character before
    the `:` makes Ktor throw `Illegal character in scheme`, answered `refused`."""
    illegal = False
    for position, character in enumerate(address):
        if character == ":":
            if illegal or position == 0:
                return None, True
            return address[:position], False
        if character in "/?#":
            return None, False
        allowed = character.isascii() and (
            character.isalpha() or (position and (character.isdigit() or character in "+-."))
        )
        illegal = illegal or not allowed
    return None, False


def _encoded_segments(path: str) -> list[str]:
    """`URLBuilderKt.setEncodedPath`, how the base's path becomes segments: blank is none,
    `/` is the root (`ROOT_PATH`, one empty segment), anything else splits on `/`."""
    if not path.strip():
        return []
    if path == "/":
        return [""]
    return path.split("/")


def _request_segments(path: str, follows: str) -> list[str]:
    """`URLParserKt.takeFromUnsafe` on a fresh request builder (no segments yet), how a
    relative address becomes segments; `follows` is the character after the path — `?`, the
    fragment's mark, or empty at the end. Called with none or one leading slash only — two
    or more start an authority (`_replace_last_segment`). One `/` roots the path (`ROOT_PATH`
    before the rest, bytecode 892-918; CP-54 row 52), none leaves it relative.
    With no path text after them, an address that ends there is the root where it is slashes
    (646-673), and one a query or fragment follows is the root only for a `?` with no slash
    before it (943-989).
    """
    slashes = len(path) - len(path.lstrip("/"))
    rest = path[slashes:]
    if not rest:
        if not follows:
            return [""] if slashes else []
        return [""] if not slashes and follows == "?" else []
    return ([""] if slashes == 1 else []) + rest.split("/")


def _concatenate_path(parent: list[str], child: list[str]) -> list[str]:
    """`DefaultRequest$Plugin.concatenatePath(parent, child)`: no child keeps the parent, no
    parent takes the child, a child whose first segment is empty (it started with `/`) is
    the whole path, and otherwise the parent's LAST segment is dropped and the child takes
    its place — which is why a base without a trailing `/` loses its last segment (row 53)
    and one with it keeps every directory (rows 51, 60)."""
    if not child:
        return parent
    if not parent:
        return child
    if child[0] == "":
        return child
    return parent[:-1] + child


def _join_path(segments: list[str]) -> str:
    """`URLBuilderKt.joinPath`: none is blank, one empty segment is `/`, one segment is
    itself, more are joined by `/`."""
    if not segments:
        return ""
    if len(segments) == 1:
        return "/" if segments[0] == "" else segments[0]
    return "/".join(segments)


def _parameters(query: str) -> dict[str, list[str]]:
    """A query's parameters by name, in first-appearance order, each keeping its own text:
    Ktor's `ParametersBuilder` groups the values of one name together."""
    grouped: dict[str, list[str]] = {}
    for item in query.split("&"):
        if item:
            grouped.setdefault(item.partition("=")[0], []).append(item)
    return grouped


def _merged_parameters(request: dict[str, list[str]], base: dict[str, list[str]]) -> list[str]:
    """`mergeUrls` bytecode 127-281: the request's parameters, then each of the base's whose
    name the request does not carry."""
    merged = [item for items in request.values() for item in items]
    for name, items in base.items():
        if name not in request:
            merged.extend(items)
    return merged
