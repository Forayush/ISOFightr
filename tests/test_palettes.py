"""The menus' palettes: a surface for the blocks and an island to stand on, chosen in
Options > Display (decision D-088). Pure: no window.
"""

import pytest
from PIL import Image

from isofightr.scenes.menu_world_model import ISLE_ID, isle_dir
from isofightr.settings import UI_PALETTE_SKY, UI_PALETTES
from isofightr.ui import theme
from isofightr.ui.palettes import PALETTES, UiPalette, palette_named

TEXT_CONTRAST = 4.5
"""The least contrast text may have on what it is written on (decision D-072)."""


def luminance(colour: tuple[int, ...]) -> float:
    def channel(value: int) -> float:
        share = value / 255
        return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in colour[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: tuple[int, ...], second: tuple[int, ...]) -> float:
    """The WCAG contrast ratio of two colours."""
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_the_settings_and_the_palettes_name_the_same_ones() -> None:
    assert tuple(PALETTES) == UI_PALETTES
    assert all(palette.key == key for key, palette in PALETTES.items())
    sky = PALETTES[UI_PALETTE_SKY]
    assert (sky.surface, sky.isle) == (theme.STONE, ISLE_ID), "Sky is the menus as M21 built them"


def test_an_unknown_name_gives_sky() -> None:
    assert palette_named("neon") is PALETTES["neon"]
    assert palette_named("plaid") is PALETTES[UI_PALETTE_SKY]
    assert palette_named("") is PALETTES[UI_PALETTE_SKY]


def test_every_palette_has_a_surface_and_an_island_of_its_own() -> None:
    palettes = list(PALETTES.values())
    assert [palette.surface for palette in palettes] == list(theme.MENU_SURFACES)
    assert len({palette.surface.name for palette in palettes}) == len(palettes)
    assert len({palette.isle for palette in palettes}) == len(palettes)
    for palette in palettes[1:]:
        assert palette.isle == f"isle_{palette.key}"
        assert palette.surface.name == palette.key
    for palette in palettes:
        assert (isle_dir(palette.isle) / "stage.toml").is_file(), palette.isle
        assert palette.surface.menu, "a menu palette's surface is a menu's, never the ink"


@pytest.mark.parametrize("palette", list(PALETTES.values()), ids=lambda palette: palette.key)
def test_the_splash_clears_to_the_top_of_the_islands_sky(palette: UiPalette) -> None:
    """The cloud that opens the title rises out of the splash into the sky: one colour."""
    sky = Image.open(isle_dir(palette.isle) / "bg_0_sky.png").convert("RGB")
    top = set(sky.crop((0, 0, sky.width, 1)).getdata())
    assert top == {palette.sky}


@pytest.mark.parametrize("palette", list(PALETTES.values()), ids=lambda palette: palette.key)
def test_text_on_the_sky_reads_and_light_text_has_the_shadow(palette: UiPalette) -> None:
    assert palette.sky in theme.PALETTE and palette.sky_text in theme.PALETTE
    assert contrast(palette.sky_text, palette.sky) >= TEXT_CONTRAST
    light = luminance(palette.sky_text) > luminance(palette.sky)
    assert palette.sky_shadow == light, "the ink shadow under light text, none under ink"
