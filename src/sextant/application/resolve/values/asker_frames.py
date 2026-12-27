"""What an object walk read of the frames its asker started it in."""

from typing import Any

from sextant.application.resolve.values.terms import FRAME, Frames


class AskerFrames:
    """One per walk. Set on an object walk (`Objects._objects`) only: how many of the frames it
    was started in are the asker's, and every read this walk made of those frames (`frame_in`,
    `Objects.object_site`, `Objects.object_writes`). What the walk answers depends on the
    asker's frames through these reads and nothing else, so its answer serves every asker whose
    frames read the same."""

    def __init__(self) -> None:
        self.base: int | None = None
        self.reads: list[tuple[Any, ...]] = []

    def frame_in(self, frames: Frames, method: str) -> tuple[str, int] | None:
        """`frame_of`, recording on an object walk which of the asker's frames it read."""
        if self.base is None:
            return frame_of(frames, method)
        found = frame_of(frames[self.base :], method)
        if found is None:
            found = frame_of(frames[: self.base], method)
            self.reads.append((FRAME, method, found))
        return found

    def left(self, frames: Frames, method: str) -> Frames:
        """The frames the walk is in once it goes back out of `method`, entered in one of them, to
        the call it came through: those the call was made in. Kept, the frames of bodies left
        behind made `self.held = self.change(self.held)` one path per ORDER of the bodies
        `change` can run. The frames an object walk was started in stay."""
        at = max(at for at, (framed, _) in enumerate(frames) if framed == method)
        return frames[: at if self.base is None else max(at, self.base)]


def frame_of(frames: Frames, method: str) -> tuple[str, int] | None:
    for framed, site in reversed(frames):
        if framed == method:
            return site
    return None
