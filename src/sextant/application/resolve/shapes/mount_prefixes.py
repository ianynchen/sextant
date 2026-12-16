"""Reads the prefix one mount gives on one path."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    LITERAL,
    STRING,
    Answer,
    ValueIndex,
)
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EXACT_MOUNT_PATH,
    PATTERN_MOUNT_PATH,
    SINGLE_SLASH,
    TRAILING_SLASH,
    UNREAD_PREFIX,
    UNROOTED_PATH,
    WILDCARD_MOUNT_POINT,
    is_unrooted,
)
from sextant.application.resolve.shapes.mount_places import (
    Mount,
    MountPath,
    Prefix,
    hole_at,
)
from sextant.application.resolve.shapes.mount_rules import MountRules
from sextant.application.resolve.shapes.route_expression import paths_of
from sextant.application.resolve.values import Path, resolve_positions, resolve_positions_on_paths
from sextant.domain.closed_sets import Resolution

# A template whose LAST piece is a hole (`{}`, `{name}`, `${…}`): what it ends with is unread.
_UNREAD_END = re.compile(r"\{[^{}]*\}$")


def read_as(answer: Answer) -> str:
    """What an argument not read whole read as, in words: its text with the holes unfilled,
    or why the walk gave no value."""
    if answer.kind == EXPRESSION or answer.inexact:
        return f"`{answer.value}`"
    if answer.kind == LITERAL:
        return f"`{answer.value}`, not a string"
    return f"no value ({answer.reason or answer.kind})"


def prefix_refusal(refuses: frozenset[str], text: str, whole: bool) -> str | None:
    """The word a framework's refusal of a PREFIX is filed under (plan 2026-11-08 N7, ruling
    R4), or None. The empty prefix is no prefix and is never refused here. `unrooted`: one not
    starting with `/`, decided where its first character was read (`is_unrooted`);
    `trailing_slash`: one ending in `/`, a lone `/` included (a text whose last piece is unread
    ends in its hole, never in `/`)."""
    if not text:
        return None
    if "unrooted" in refuses and is_unrooted(text, whole):
        return UNROOTED_PATH
    if "trailing_slash" in refuses and text.endswith("/"):
        return TRAILING_SLASH
    return None


def joined_text(
    parts: Sequence[Any], read: Sequence[tuple[str, bool] | None]
) -> tuple[str, bool] | None:
    """The text a held prefix's parts give, joined (`prefix_default`): each text as written,
    each argument as `read` in its order; whole where every argument was read whole. None
    where an argument read as nothing."""
    texts: list[str] = []
    whole = True
    arguments = iter(read)
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
            continue
        text = next(arguments)
        if text is None:
            return None
        texts.append(text[0])
        whole = whole and text[1]
    return "".join(texts), whole


def text_of(answer: Answer) -> tuple[str, bool] | None:
    """A mount path's text and whether it was read whole: an exact string literal (True), a
    template with its holes unfilled (False); None where nothing was read."""
    if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact:
        return str(answer.value), True
    if answer.kind == EXPRESSION and isinstance(answer.value, str):
        return answer.value, False
    return None


def stated(answer: Answer, on: Path) -> Answer:
    """`answer` read on `on`, not `narrowed` where `on` names the test it was chosen under
    (`Path.written_under`): the row it gives states that test as its condition, so it is that
    arm's value exactly (ruling R18 (b), as `fluent`'s url reader)."""
    if answer.narrowed and on.written_under():
        return replace(answer, narrowed=False)
    return answer


class MountPrefixes:
    """The prefixes each mount gives, each (mount, way, path) read once per reader."""

    def __init__(
        self,
        workspace: Workspace,
        index: ValueIndex,
        rules: MountRules,
        refuses_unrooted: bool,
    ) -> None:
        self._workspace = workspace
        self._index = index
        self._rules = rules
        self._refuses_unrooted = refuses_unrooted
        self._read: dict[tuple[tuple[str, int], int, Path], tuple[Prefix, ...]] = {}
        self._refused: dict[tuple[str, int], tuple[tuple[int, str, str], ...]] = {}

    def refusals(self, mount: Mount) -> tuple[tuple[int, str, str], ...]:
        """`(way, mount path, reason)` for every way the framework refuses `mount`, `way`
        being the index of the `MountPath` it was reached by, each path read on every path
        the code gives (one read per way, cached per mount). A path read only in part is
        refused where the part read decides it; a pattern whatever it reads."""
        if mount.key in self._refused:
            return self._refused[mount.key]
        found: list[tuple[int, str, str]] = []
        for way, at in enumerate(mount.paths):
            if at.prefix is None:
                if at.unread and at.pattern and "pattern" in mount.rule.refuses:
                    found.append((way, UNREAD_PREFIX, PATTERN_MOUNT_PATH))
                continue
            for answers in resolve_positions(
                self._workspace, {"prefix": at.prefix}, self._index, within=at.within
            ):
                text = text_of(answers["prefix"])
                if text is None:
                    if at.pattern and "pattern" in mount.rule.refuses:
                        found.append((way, UNREAD_PREFIX, PATTERN_MOUNT_PATH))
                    continue
                reason = self._refusal(mount, at, *text)
                if reason is not None:
                    found.append((way, text[0], reason))
        self._refused[mount.key] = tuple(dict.fromkeys(found))
        return self._refused[mount.key]

    def prefixes(self, mount: Mount, way: int, path: Path) -> tuple[Prefix, ...]:
        """`mount`'s own prefixes, reached by its `way`, read within `path`: the mount path
        with its trailing wildcard and the `/` before it removed, a refused one giving none,
        one not read whole the named hole."""
        key = (mount.key, way, path)
        if key in self._read:
            return self._read[key]
        at = mount.paths[way]
        found: list[Prefix] = []
        if at.pattern and "pattern" in mount.rule.refuses:
            pass
        elif at.unread:
            found.append(self._hole(mount, at, "a value the walk captured at no position"))
        elif at.named is not None:
            # The mount's own word, named from its handler (`path_fallback`): exact.
            found.append(Prefix(at.named, str(Resolution.RESOLVED)))
        elif at.prefix is None:
            found.append(Prefix("", str(Resolution.RESOLVED)))
        else:
            read = resolve_positions_on_paths(
                self._workspace, {"prefix": at.prefix}, self._index, within=path
            )
            for on, answers in read:
                found.extend(
                    replace(prefix, chosen_on=frozenset({on}))
                    for prefix in self._prefixes_of(mount, at, stated(answers["prefix"], on))
                )
            if not read:
                found.append(self._hole(mount, at, "nothing on this path"))
        if at.host is not None:
            found = [hosted for prefix in found for hosted in self._hosted(prefix, at.host, path)]
        # One prefix per text, with every path it was read on.
        merged: dict[Prefix, Prefix] = {}
        for prefix in found:
            kept = merged.get(prefix)
            merged[prefix] = (
                prefix
                if kept is None
                else replace(kept, chosen_on=kept.chosen_on | prefix.chosen_on)
            )
        self._read[key] = tuple(merged.values())
        return self._read[key]

    def _hosted(
        self, prefix: Prefix, host: tuple[Mapping[str, Any], int], path: Path
    ) -> list[Prefix]:
        """`prefix` served on the host the mount's `host_arg` names, one per host read within
        `path`: a string read whole is the host (`narrowed` where it is one of several), a
        template its text with the holes unfilled at `partial`, anything else no text at
        `unresolved`. Each keeps the path its host was read on beside its own (M-1)."""
        found: list[Prefix] = []
        if host[1] < 0:
            return [replace(prefix, host=(None, str(Resolution.UNRESOLVED)))]
        for on, answers in resolve_positions_on_paths(
            self._workspace, {"host": host}, self._index, within=path
        ):
            answer = answers["host"]
            text = text_of(answer)
            if text is None:
                read: tuple[str | None, str] = (None, str(Resolution.UNRESOLVED))
            elif not text[1]:
                read = (text[0], str(Resolution.PARTIAL))
            else:
                read = (
                    text[0],
                    str(Resolution.NARROWED if answer.narrowed else Resolution.RESOLVED),
                )
            chosen = frozenset(
                joined
                for mine in prefix.chosen_on or frozenset({on})
                if (joined := mine.joined(on)) is not None
            )
            found.append(replace(prefix, host=read, chosen_on=chosen))
        return found or [replace(prefix, host=(None, str(Resolution.UNRESOLVED)))]

    def _hole(self, mount: Mount, at: MountPath, read: str) -> Prefix:
        """The named hole for `mount`'s prefix, saying where it was read and what it read."""
        return hole_at(mount.site, at, read)

    def _prefixes_of(self, mount: Mount, at: MountPath, answer: Answer) -> list[Prefix]:
        """The prefixes one read of a mount path gives: a route expression's exact paths each
        (`url_is: expression`), the named hole where the reads do not make it exact; any other
        mount path one prefix, or none where it is refused."""
        prefix = self._prefix_of(mount, at, answer)
        if prefix is None or not mount.rule.expression or prefix.text == UNREAD_PREFIX:
            return [] if prefix is None else [prefix]
        paths, exact = paths_of(prefix.text or "", prefix=True)
        if not exact:
            return [self._hole(mount, at, f"a route expression not read exactly: {prefix.text}")]
        return [replace(prefix, text=path) for path in paths]

    def _prefix_of(self, mount: Mount, at: MountPath, answer: Answer) -> Prefix | None:
        text = text_of(answer)
        if text is not None and self._refusal(mount, at, *text) is not None:
            return None
        if text is None or not text[1]:
            return self._hole(mount, at, read_as(answer))
        mounted = text[0]
        wildcard = mount.rule.wildcard
        if wildcard is not None and mounted.endswith(wildcard):
            mounted = mounted[: -len(wildcard)]
        # The `/` before the wildcard, or ending a mount point, is the separator the join
        # supplies: `/api/*`, `/api*` and `/api/` all mount at `/api`. A framework that strips
        # every trailing copy says so (`strip_trailing`): `/api//` mounts at `/api` too.
        # A join of plain concatenation supplies no separator, so nothing is removed.
        strip = mount.rule.strip_trailing
        if strip is not None:
            mounted = mounted.rstrip(strip)
        elif self._rules.path_join != CONCATENATE:
            mounted = mounted.removesuffix("/")
        resolution = Resolution.NARROWED if answer.narrowed else Resolution.RESOLVED
        return Prefix(mounted, str(resolution))

    def _refusal(self, mount: Mount, at: MountPath, text: str, whole: bool) -> str | None:
        """The word the framework's refusal of a mount path is filed under, or None. A path
        read in part (`whole` False, holes `{…}` unfilled) is refused where the part read
        decides it: an unrooted first piece, or a last piece read without the wildcard (an
        exact path) or with it (a mount point given it)."""
        refuses = mount.rule.refuses
        if at.pattern:
            return PATTERN_MOUNT_PATH if "pattern" in refuses else None
        # A join that supplies the slash (`single_slash`) takes the empty prefix; its `refuses`
        # word `unrooted` still refuses a non-empty one without the `/`.
        if (
            self._refuses_unrooted
            and self._rules.path_join != SINGLE_SLASH
            and is_unrooted(text, whole)
        ):
            return UNROOTED_PATH
        refused = prefix_refusal(refuses, text, whole)
        if refused is not None:
            return refused
        wildcard = mount.rule.wildcard
        if wildcard is None or not (whole or not _UNREAD_END.search(text)):
            return None
        if "exact" in refuses and not text.endswith(wildcard):
            return EXACT_MOUNT_PATH
        if "wildcard" in refuses and text.endswith(wildcard):
            return WILDCARD_MOUNT_POINT
        return None
