"""The menu palette (decision D-088) on the real screens: Options > Display steps it, the
page opens again through the cloud made of the new surface, and the Isle under the menus
becomes the palette's island once the cloud covers the screen."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from isofightr.config import TICK_SECONDS

pytestmark = pytest.mark.gl


def keys() -> Any:
    import arcade

    return arcade.key


def step(window: Any, ticks: int = 1) -> None:
    """Run ticks on whatever view is showing, drawing it as well."""
    for _ in range(ticks):
        window.current_view.on_update(TICK_SECONDS)
    window.current_view.on_draw()


def press(window: Any, key: int) -> None:
    """Tap a key: down for one tick, up for one tick."""
    view = window.current_view
    view.on_key_press(key, 0)
    view.on_update(TICK_SECONDS)
    window.current_view.on_key_release(key, 0)
    if window.current_view is not view:
        view.on_key_release(key, 0)
    step(window, 2)


def new_flow(window: Any, settings: Any = None, path: Path | None = None) -> Any:
    from isofightr.scenes.flow import GameFlow

    window.switch_to()
    options: dict[str, Any] = {"settings_path": path}
    if settings is not None:
        options["settings"] = settings
    return GameFlow(window, window.pixel_buffer, seed=1, **options)


def open_display(window: Any, flow: Any) -> Any:
    """Open Options > Display with the cursor on the Menu palette row."""
    flow.show_settings("display")
    step(window, 3)
    view = window.current_view
    for _ in range(len(view.menu.items)):
        if view.menu.selected.key == "ui_palette":
            break
        press(window, keys().S)
    assert view.menu.selected.key == "ui_palette"
    return view


def until_uncovered(window: Any) -> None:
    """Run the cloud wipe on the current view until the new screen shows."""
    from isofightr.ui import wipe

    for _ in range(wipe.CLOSE_TICKS + 2):
        if not window.current_view.showing_old:
            break
        step(window)
    assert not window.current_view.showing_old


def test_the_menu_palette_reskins_the_menus_over_its_own_island(
    window: Any, tmp_path: Path
) -> None:
    from isofightr.settings import load_settings
    from isofightr.ui import theme

    path = tmp_path / "settings.toml"
    flow = new_flow(window, path=path)
    world = flow.world()
    assert world.isle == "isle" and not world.changing
    page = open_display(window, flow)
    assert page.surface is theme.STONE and page.palette.key == "sky"
    world.stand(1, "rook", costume=2)
    ticks, old = world.ticks, page

    press(window, keys().D)
    assert flow.settings.ui_palette == "ember" and load_settings(path).ui_palette == "ember"
    page = window.current_view
    assert type(page).__name__ == "SettingsView" and page is not old, "the page opened again"
    assert page.tab == "display" and page.menu.selected.key == "ui_palette"
    assert page.surface is theme.EMBER and page.ui.surface is theme.EMBER
    assert page.menu.item("ui_palette").value == "ember"
    assert page.showing_old, "the cloud rises over the old page first"
    assert world.changing and world.isle == "isle", "the island is not built in plain sight"

    until_uncovered(window)
    assert flow.world() is world, "the same world carries on"
    assert world.isle == "isle_ember" and world.stage.id == "isle_ember"
    assert not world.changing
    assert world.ticks > ticks, "its clock did not start again"
    stand_in = world.ring[1]
    assert stand_in is not None and (stand_in.character, stand_in.costume) == ("rook", 2)
    step(window, 2)

    # Every rebuilt screen is made of the palette now; the island stays.
    flow.show_main_menu()
    step(window, 3)
    assert window.current_view.surface is theme.EMBER
    assert world.isle == "isle_ember"

    # Reset this page brings Sky back, through the cloud again.
    page = open_display(window, flow)
    for _ in range(len(page.menu.items)):
        if page.menu.selected.key == "defaults":
            break
        press(window, keys().S)
    press(window, keys().ENTER)
    assert flow.settings.ui_palette == "sky" and load_settings(path).ui_palette == "sky"
    assert window.current_view.surface is theme.STONE
    until_uncovered(window)
    assert world.isle == "isle"


def test_every_palette_draws_its_screens(window: Any) -> None:
    """Every palette's island builds and the menus draw over it, each in its own pictures:
    the same button in the same look is a different texture in every palette (the picture
    cache is keyed by the surface's name)."""
    from isofightr.settings import UI_PALETTES, Settings
    from isofightr.ui.palettes import PALETTES

    bodies = []
    for key in UI_PALETTES:
        flow = new_flow(window, replace(Settings(), ui_palette=key))
        assert flow.world().isle == PALETTES[key].isle
        flow.show_main_menu()
        step(window, 3)
        menu = window.current_view
        assert menu.surface is PALETTES[key].surface
        assert menu._footer.surface is PALETTES[key].surface
        bodies.append(menu.buttons["training"].button._body.texture)
        flow.show_settings("display")
        step(window, 3)
        assert window.current_view.surface is PALETTES[key].surface
    assert len({id(texture) for texture in bodies}) == len(UI_PALETTES)


def test_the_splash_clears_to_the_palettes_sky(window: Any) -> None:
    from isofightr.settings import Settings
    from isofightr.ui import theme

    for key, sky in (("sky", theme.SKY), ("neon", theme.INK)):
        flow = new_flow(window, replace(Settings(), ui_palette=key))
        flow.show_boot()
        boot = window.current_view
        assert type(boot).__name__ == "BootView" and boot.sky == sky
        boot.on_draw()
        data = bytes(window.pixel_buffer.framebuffer.read(components=3))
        assert tuple(data[:3]) == sky, "the corner of the splash is the island's sky"


def wipe_tick(view: Any) -> int:
    """How far the cloud wipe on a view has got (ticks since it started)."""
    assert view._wipe_start is not None
    return int(view.tick_count - view._wipe_start)


def test_leaving_under_the_cloud_keeps_the_swap_out_of_sight(window: Any) -> None:
    """Back pressed while the cloud still rises over the old page: the main menu opens under
    the same cloud and the island is swapped only once it covers the screen."""
    flow = new_flow(window)
    world = flow.world()
    open_display(window, flow)
    press(window, keys().D)
    page = window.current_view
    assert page.showing_old and world.changing
    progress = wipe_tick(page)
    press(window, keys().ESCAPE)
    menu = window.current_view
    assert type(menu).__name__ == "MainMenuView"
    assert menu.showing_old and wipe_tick(menu) > progress, "the same cloud, still rising"
    assert world.isle == "isle", "nothing built in plain sight"
    until_uncovered(window)
    assert world.isle == "isle_ember"


def test_a_second_step_under_the_cloud_carries_on_rising(window: Any) -> None:
    """Two steps of the palette in a row: the second page carries on under the first
    page's cloud (no new frame kept with the cloud half risen), and only the last palette's
    island is built."""
    flow = new_flow(window)
    world = flow.world()
    first = world.renderer
    open_display(window, flow)
    press(window, keys().D)
    progress = wipe_tick(window.current_view)
    press(window, keys().D)
    page = window.current_view
    assert flow.settings.ui_palette == "frost" and page.palette.key == "frost"
    assert page.showing_old and wipe_tick(page) > progress
    assert world.renderer is first and world.wanted == "isle_frost"
    until_uncovered(window)
    assert world.isle == "isle_frost" and world.renderer is not first


def test_a_menu_opened_with_a_swap_waiting_opens_covered(window: Any) -> None:
    """However a new island came to be asked for, the next menu opens under the cloud and
    builds it there."""
    from isofightr.ui import wipe

    flow = new_flow(window)
    world = flow.world()
    world.want("isle_grove")
    flow.show_main_menu()
    menu = window.current_view
    assert menu.wiping and not menu.showing_old
    assert wipe.covers(wipe_tick(menu)), "covered from its first tick"
    step(window)
    assert world.isle == "isle_grove"
