"""The menus' palettes: what their blocks are made of, and the island they stand on.

Plan note "13 - Game Modes UI and Flow" ("As built", decision D-088). The menus are drawn on
the Isle (decision D-072) and made of its stuff. A palette, chosen in Options > Display,
swaps both: the surface of every rebuilt screen's blocks and the island under them, dressed
from one of the stages. Sky is the game's own look (marble over the clouds); Ember, Frost,
Neon and Grove take the forge's basalt, the peaks' ice, the city's night and the grove's
moss. Every island has the Sky Isle's grid, spawns and camera, so the menus' stations, the
ring and the plaza are where they always are.

What stays the same in every palette: gold for the cursor, crimson for danger, aqua for a
lit key, the players' colours, the gold logo and the white cloud of the wipe.

Pure Python (no ``arcade``), so it is unit tested without a window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from isofightr.settings import UI_PALETTE_SKY, UI_PALETTES
from isofightr.ui import theme


@dataclass(frozen=True, slots=True)
class UiPalette:
    """One palette of the menus."""

    key: str
    """Its name in the settings file."""
    surface: theme.Surface
    """What every rebuilt screen's blocks are made of."""
    isle: str
    """The island the menus stand on: its folder in ``assets/ui``."""
    sky: theme.Rgb
    """The top of the island's sky: what the splash clears to, so the cloud that opens the
    title rises into it."""
    sky_text: theme.Rgb
    """Text written straight on the island's sky (the title's line under the logo)."""
    sky_shadow: bool
    """Whether that text needs the ink shadow (light text on a dark sky)."""


PALETTES: Final[dict[str, UiPalette]] = {
    "sky": UiPalette("sky", theme.STONE, "isle", theme.SKY, theme.INK, False),
    "ember": UiPalette("ember", theme.EMBER, "isle_ember", theme.INK, theme.PEACH, True),
    "frost": UiPalette("frost", theme.FROST, "isle_frost", theme.SKY, theme.INK, False),
    "neon": UiPalette("neon", theme.NEON, "isle_neon", theme.INK, theme.WHITE, True),
    "grove": UiPalette("grove", theme.GROVE, "isle_grove", theme.INK, theme.FOG, True),
}
"""Every palette, in the order the settings step through them (``settings.UI_PALETTES``)."""

assert tuple(PALETTES) == UI_PALETTES, "the settings and the palettes name the same ones"


def palette_named(key: str) -> UiPalette:
    """Return a palette by its settings name; Sky for a name that is not one."""
    return PALETTES.get(key, PALETTES[UI_PALETTE_SKY])
