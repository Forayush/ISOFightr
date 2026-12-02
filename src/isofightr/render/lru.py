"""A dict that forgets what was used least recently once it holds too much.

Texture caches use it. Arcade's default atlas frees a texture's place only when the
``Texture`` object is garbage-collected, so a cache that keeps every texture it ever made
fills the atlas: in a long four-CPU match the shadow masks, outlines, afterimages and
fighter frames ran past its 8192 slots and the game crashed. A forgotten texture that a
sprite still shows stays alive (and in the atlas) through the sprite; building it again
later costs a little time, never a slot, since the atlas shares identical pixels.
"""

from collections import OrderedDict
from typing import TypeVar

K = TypeVar("K")
V = TypeVar("V")


class LruDict(OrderedDict[K, V]):
    """An ordered dict of at most ``limit`` entries: reading one with :meth:`get` or writing
    one makes it the newest, and writing past the limit drops the oldest."""

    def __init__(self, limit: int) -> None:
        """Create an empty cache that keeps at most ``limit`` entries (at least one)."""
        super().__init__()
        if limit < 1:
            raise ValueError(f"an LruDict needs a limit of at least 1, not {limit}")
        self.limit = limit

    def get(self, key: K, default: V | None = None) -> V | None:  # type: ignore[override]
        """Return the value for ``key`` (now the newest entry), or ``default``."""
        if key in self:
            self.move_to_end(key)
            return self[key]
        return default

    def __setitem__(self, key: K, value: V) -> None:
        """Store ``value`` as the newest entry, dropping the oldest past the limit."""
        super().__setitem__(key, value)
        self.move_to_end(key)
        while len(self) > self.limit:
            self.popitem(last=False)
