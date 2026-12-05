"""The loading screen: who fights whom and where, shown while the match is built.

Plan note "13 - Game Modes UI and Flow" (decisions D-061 and D-072; it supersedes D-041's
"no loading screen"). Between stage select and the battle the stage fills the screen, its
name in the logo's lettering across the top, and the players' hero art slides in from the
sides around a VS, each standing on a plate with the player's tag over it; a gameplay tip
on a sign and a progress bar along the bottom. The bar is real: the screen builds the match in steps
(the stage, each character's sprites in the costume it will wear, then the battle scene)
and the bar shows how many are done. It stays at least a second so it can be read, can be
skipped once everything is ready, and goes on by itself soon after.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import arcade

from isofightr.ai.knowledge import every_stance
from isofightr.config import NATIVE_H, NATIVE_W
from isofightr.data.character_loader import load_character
from isofightr.data.sprite_sheet import SpriteSheetError, load_sprite_set
from isofightr.data.stage_loader import load_stage
from isofightr.render import stage_preview
from isofightr.render.pixel_buffer import PixelBuffer
from isofightr.render.sprite_bank import SpriteBank
from isofightr.scenes.battle import BattleView
from isofightr.scenes.menus import MenuView
from isofightr.scenes.setup import MatchSetup
from isofightr.sim.character_def import CharacterDef
from isofightr.ui import logo, select_art, theme
from isofightr.ui.anim import ease_out, slide
from isofightr.ui.focus import Rect
from isofightr.ui.font import TextSize
from isofightr.ui.hints import device_labels
from isofightr.ui.menu import MenuAction
from isofightr.ui.pixel_text import GlyphAtlas
from isofightr.ui.tips import TIPS, tip_at
from isofightr.ui.widgets import (
    Gauge,
    Picture,
    Sign,
    SlideGroup,
    UiLayer,
    add_slab,
    slab_face,
)

if TYPE_CHECKING:
    from isofightr.scenes.flow import GameFlow

LOG = logging.getLogger(__name__)

MIN_TICKS = 60
"""The screen stays at least this long, so it can be read."""
AUTO_TICKS = 150
"""It goes on by itself after this long (once the match is ready)."""
SLIDE_TICKS = 24
"""The fighter cards slide in from the sides over this many ticks."""
CARD_BOTTOM = 104
CARD_HEIGHT = 186
CARD_MAX_WIDTH = 190
CARD_GAP = 10
CARD_MARGIN = 20
BUST_SCALE = 3
"""A character without hero art gets its 30 px bust, three times as big."""
ART_BOTTOM = 22
"""Height of a card's art's feet above the card's bottom: just behind the name plate's top."""
NAME_PLATE_HEIGHT = 26
TAG_HEIGHT = 15
STAGE_NAME_TOP = NATIVE_H - 8
"""The stage's name, in the logo's lettering, hangs from here."""
STAGE_NAME_SCALE = 2
VS_SCALE = 3
BAR = Rect(176, 54, 288, 9)
BAR_SLAB = Rect(120, 46, 400, 26)
TIP = Rect(60, 22, 520, 18)


@dataclass(frozen=True, slots=True)
class MatchPlan:
    """Everything the flow has decided about the next match."""

    setup: MatchSetup
    stage_id: str
    """The stage to play on (a "random" choice is already resolved)."""
    seed: int
    record: Path | None


def player_costume(setup: MatchSetup, player: int, costumes: int) -> int:
    """Return the costume a player will wear in the match a setup starts."""
    return setup.costume_of(player, costumes)


def player_tag(setup: MatchSetup, player: int) -> str:
    """Return the line over a player's card: ``P1``, or ``P2  CPU 5``."""
    level = setup.cpus[player] if player < len(setup.cpus) else 0
    return f"P{player + 1}  CPU {level}" if level > 0 else f"P{player + 1}"


def card_rects(count: int) -> list[Rect]:
    """Return where the fighter cards rest. Two fighters stand at the sides with the VS
    between them; three or four share the width evenly."""
    count = max(count, 1)
    if count <= 2:
        left = CARD_MARGIN + 20
        rects = [Rect(left, CARD_BOTTOM, CARD_MAX_WIDTH, CARD_HEIGHT)]
        if count == 2:
            rects.append(
                Rect(NATIVE_W - left - CARD_MAX_WIDTH, CARD_BOTTOM, CARD_MAX_WIDTH, CARD_HEIGHT)
            )
        return rects
    width = (NATIVE_W - 2 * CARD_MARGIN - (count - 1) * CARD_GAP) // count
    return [
        Rect(CARD_MARGIN + index * (width + CARD_GAP), CARD_BOTTOM, width, CARD_HEIGHT)
        for index in range(count)
    ]


class LoadingView(MenuView):
    """Builds the match a step a tick while it shows who is about to fight."""

    carved = True

    def __init__(self, pixel_buffer: PixelBuffer, flow: GameFlow, plan: MatchPlan) -> None:
        """Lay the screen out. Nothing slow happens here: the work is done tick by tick."""
        super().__init__(pixel_buffer, flow)
        self.plan = plan
        self.battle: BattleView | None = None
        """The finished battle scene, once every step is done."""
        self.stage = load_stage(plan.stage_id)
        setup = plan.setup
        self._characters: list[CharacterDef] = []
        self._banks: dict[str, SpriteBank] = {}
        self.steps_done = 0
        distinct = list(dict.fromkeys(setup.characters))
        self.steps_total = 1 + 2 * len(distinct) + 1
        """Load the data; per character open its sheets, then colour its costumes; build
        the battle."""
        self._work = self._steps(distinct)
        self.first_tip = flow.matches_started % len(TIPS)

        stage = self.stage
        # The stage itself, behind everything (not part of the screen's own layer).
        self.scenery = UiLayer(GlyphAtlas())
        backdrop = Picture(self.scenery, Rect(0, 0, NATIVE_W, NATIVE_H))
        backdrop.show(
            ("stage-preview", stage.id),
            lambda: stage_preview.stage_picture(self.window, stage, stage_preview.PREVIEW_SIZE),
        )
        ui = self.ui
        name = stage.display_name.upper()
        title = logo.build_logo(name, STAGE_NAME_SCALE, depth=4)
        ui.picture(
            ("loading-stage-name", name),
            lambda: title,
            NATIVE_W // 2 - title.width // 2,
            STAGE_NAME_TOP - title.height,
        )
        self.cards: list[tuple[SlideGroup, int]] = []
        self._busts: dict[int, arcade.Sprite] = {}
        self._art_spots: dict[int, tuple[int, int]] = {}
        """Where each card's art stands: centre x and the y of its feet."""
        rects = card_rects(len(setup.characters))
        surface = self.surface
        for player, rect in enumerate(rects):
            ramp = theme.player_ramp(self._color_of(player))
            with SlideGroup(ui) as group:
                strip = Rect(rect.left, rect.top - TAG_HEIGHT, rect.width, TAG_HEIGHT)
                ui.picture(
                    ("card-tag", strip.width, strip.height, ramp, surface.name),
                    lambda strip=strip, ramp=ramp: select_art.podium_plate(
                        strip.width, strip.height, ramp, surface=surface
                    ),
                    strip.left,
                    strip.bottom,
                )
                ui.write_in(
                    Rect(strip.left, strip.bottom + 1, strip.width, strip.height - 2),
                    player_tag(setup, player), TextSize.BODY, theme.INK, shadow=False,
                )  # fmt: skip
                bust = arcade.Sprite(center_x=rect.left + rect.width // 2, center_y=rect.bottom)
                bust.visible = False
                ui.panels.append(bust)
                self._busts[player] = bust
                self._art_spots[player] = (rect.left + rect.width // 2, rect.bottom + ART_BOTTOM)
                plate = Rect(rect.left, rect.bottom, rect.width, NAME_PLATE_HEIGHT)
                add_slab(ui, plate, surface, theme.SMALL_CORNER)
                name = load_character(setup.characters[player]).display_name.upper()
                ui.write_in(
                    slab_face(plate),
                    name, TextSize.TITLE, surface.text, shadow=False,
                )  # fmt: skip
            from_left = rect.left + rect.width / 2 < NATIVE_W / 2
            self.cards.append((group, -(rect.right + 8) if from_left else NATIVE_W - rect.left + 8))

        middle = NATIVE_W // 2
        if len(rects) == 2:
            vs = logo.build_logo("VS", VS_SCALE)
            ui.picture(
                ("loading-vs",),
                lambda: vs,
                middle - vs.width // 2,
                CARD_BOTTOM + CARD_HEIGHT // 2 - vs.height // 2,
            )
        add_slab(ui, BAR_SLAB, surface, theme.SMALL_CORNER)
        self.bar = Gauge(ui, BAR)
        self.status = ui.write(
            "", BAR_SLAB.right - theme.PAD, BAR.bottom, TextSize.BODY, surface.text, "right",
            shadow=False,
        )  # fmt: skip
        self.tip_sign = Sign(ui, TIP)
        self.tip = self.tip_sign.label
        self.footer("{attack}: start")
        self.refresh()

    def _color_of(self, player: int) -> int:
        setup = self.plan.setup
        team_play = setup.team_play and bool(setup.teams) and not setup.training
        return setup.teams[player] if team_play and player < len(setup.teams) else player

    # --- the work ----------------------------------------------------------------------------

    def _steps(self, distinct: list[str]) -> Iterator[None]:
        """Build the match, yielding after each step the progress bar counts."""
        setup = self.plan.setup
        self._characters = [load_character(name) for name in setup.characters]
        yield
        for name in distinct:
            try:
                sprite_set = load_sprite_set(name)
            except SpriteSheetError as error:
                LOG.error("%s: sprites not loaded: %s", name, error)
                sprite_set = None
            if sprite_set is not None:
                self._banks[name] = SpriteBank(sprite_set)
            self._show_busts(name)
            yield
            bank = self._banks.get(name)
            if bank is not None:
                costumes = len(bank.sprite_set.costumes)
                for player, character in enumerate(setup.characters):
                    if character == name:
                        bank.warm(player_costume(setup, player, costumes))
            if any(setup.cpus):
                # A CPU performs every move of every fighter once to learn it (about 0.1 s
                # a character, a stance character once a stance): here, not in the match.
                every_stance(next(c for c in self._characters if c.id == name))
            yield
        self.battle = BattleView(
            self.pixel_buffer,
            self.stage,
            self._characters,
            seed=self.plan.seed,
            max_ticks=self.flow.max_ticks,
            training=setup.training,
            rules=setup.rules(),
            flow=self.flow,
            setup=setup,
            record=self.plan.record,
            banks=self._banks,
        )
        yield

    def _show_busts(self, name: str) -> None:
        """Put a character's portrait on its players' cards once its sheets are open."""
        bank = self._banks.get(name)
        if bank is None:
            return
        setup = self.plan.setup
        for player, character in enumerate(setup.characters):
            if character != name or player not in self._busts:
                continue
            costume = player_costume(setup, player, len(bank.sprite_set.costumes))
            sprite = self._busts[player]
            hero = bank.portrait("hero", costume)
            texture = hero or bank.portrait("bust", costume)
            if texture is None:
                continue
            # Hero art is shown as drawn, standing on the name plate; a character that only
            # has the small bust gets it enlarged.
            x, base = self._art_spots[player]
            sprite.scale = 1 if hero is not None else BUST_SCALE
            sprite.texture = texture
            height = texture.height * (1 if hero is not None else BUST_SCALE)
            group = self.cards[player][0]
            group.place(sprite, x + (texture.width % 2) / 2, base + height / 2)
            sprite.visible = True

    @property
    def ready(self) -> bool:
        """Whether the match is built."""
        return self.battle is not None

    @property
    def progress(self) -> float:
        """How much of the work is done, 0 to 1."""
        return min(self.steps_done / self.steps_total, 1.0)

    # --- flow --------------------------------------------------------------------------------

    def tick(self) -> None:
        """Do one step of the work (after the first frame has been shown), then run the
        menu; go on by itself once ready and the time is up."""
        if self.tick_count > 1 and not self.ready:
            try:
                next(self._work)
            except StopIteration:
                pass
            else:
                self.steps_done += 1
        super().tick()
        if self.window.current_view is self and self.ready and self.tick_count >= AUTO_TICKS:
            self.go()

    def act(self, device: str, action: MenuAction) -> None:
        """Confirm starts the match once it is ready and the screen has been up a moment."""
        if action is MenuAction.CONFIRM and self.ready and self.tick_count >= MIN_TICKS:
            self.go()

    def hover(self, x: int, y: int) -> bool:
        """A click anywhere is a confirm."""
        return True

    def go(self) -> None:
        """Show the battle."""
        assert self.battle is not None
        self.flow.show_battle(self.battle)

    def refresh(self) -> None:
        """Slide the cards in, fill the bar and show the tip."""
        tick = self.tick_count
        for group, start in self.cards:
            group.offset(slide(tick, 0, SLIDE_TICKS, start, 0, ease_out), 0)
        self.bar.value = self.progress
        skippable = self.ready and tick >= MIN_TICKS
        self.status.text = "READY" if skippable else ("LOADING" if not self.ready else "")
        self.status.color = self.surface.accent if skippable else self.surface.text_muted
        self.tip_sign.text = tip_at(
            self.first_tip, tick, device_labels(self.flow.settings, self.active_device)
        )

    def on_draw(self) -> None:
        """The stage, then the screen over it, at native resolution; then upscale it."""
        self.clear()
        with self.pixel_buffer.drawing(theme.BACKGROUND):
            self.scenery.draw()
            self.ui.draw()
            self.draw_fade()
        self.blit_to_window()
