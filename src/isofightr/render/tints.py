"""Whole-sprite tints that keep a fighter visible (decision D-079).

A tint redraws a costume's colours by their lightness on a ramp of Resurrect 64 colours, so a
tinted sprite stays on the palette and keeps its shading. ``PHASE`` is the spectral look of a
fighter hits cannot touch (intangible or invincible): pale blues and white. ``GLOW`` is the
warm throb of a charging fighter. Both replace D-044's blinks: before them a fighter that
could not be hit vanished every other few frames, and a charging one flashed solid white.

Pure Python (no ``arcade``), so it is unit tested without a window.
"""

from __future__ import annotations

from typing import Final

Rgb = tuple[int, int, int]


def _rgb(value: str) -> Rgb:
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


PHASE_RAMP: Final[tuple[Rgb, ...]] = tuple(
    _rgb(value) for value in ("323353", "484a77", "4d9be6", "8fd3ff", "ffffff")
)
"""Dark to light: the spectral look (outlines navy, the body in sky blues, lights white)."""
GLOW_RAMP: Final[tuple[Rgb, ...]] = tuple(
    _rgb(value) for value in ("7a3045", "cd683d", "f9c22b", "fbff86", "ffffff")
)
"""Dark to light: the warm look of a charge."""
RAMP_STEPS: Final[tuple[float, ...]] = (0.16, 0.34, 0.55, 0.78)
"""Lightness (0 to 1) at which a colour moves one step up a ramp."""


def lightness(color: Rgb) -> float:
    """Return how light a colour looks, 0 (black) to 1 (white)."""
    red, green, blue = color
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 255.0


def on_ramp(color: Rgb, ramp: tuple[Rgb, ...]) -> Rgb:
    """Return the ramp colour of ``color``'s lightness."""
    return ramp[sum(lightness(color) >= step for step in RAMP_STEPS)]
