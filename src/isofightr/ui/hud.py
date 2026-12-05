"""The battle HUD's player cards, combo counters and off-screen bubbles.

Plan note "13 - Game Modes UI and Flow" ("Battle HUD", decision D-061 item 9): one card per
player along the bottom, in the player's (or team's) colour with an angled frame: the bust,
a big damage number that rolls up to its new value, flashes and jumps on a hit, trembles at
high percent and follows the colour ramp; stock icons that break when a stock is lost; the
name with a CPU or team badge; the score when it is shown, and a crown for the leader. A
combo counter over the victim's card, and a bubble at the edge of the play area for a
fighter out of view, with its bust, its percent and an arrow.

Layout, colours and timings are in :mod:`isofightr.ui.hud_layout`, the art in
:mod:`isofightr.ui.hud_art`, the remembered state in :mod:`isofightr.ui.hud_state`; this
module only places sprites. The clock, the KO feed, popups and banners are in
:mod:`isofightr.ui.hud_extras`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import arcade
from PIL import Image

from isofightr.render import placeholder_art as art
from isofightr.render.effects import BattleEffects
from isofightr.sim.fighter import Fighter
from isofightr.ui import anim, font, hud_art, theme
from isofightr.ui import hud_layout as layout
from isofightr.ui.focus import Rect
from isofightr.ui.font import TextSize
from isofightr.ui.hud_layout import (
    BUBBLE_SIZE,
    KO_TEXT,
    MAX_STOCK_ICONS,
    bubble_layout,
    combo_text,
    damage_color,
    damage_text,
    score_text,
    stock_count_text,
    stock_icons_shown,
)
from isofightr.ui.hud_state import SHATTER_TICKS, HudState
from isofightr.ui.pixel_text import GlyphAtlas
from isofightr.ui.widgets import Picture, TextLabel, UiLayer, icon_texture, picture_texture

BADGE_HEIGHT = 9
BADGE_PAD = 3
COMBO_HEIGHT = 18
SHARD_SPEED = 1.2
"""How fast the pieces of a broken stock icon fly apart, in pixels per tick."""
SHARD_GRAVITY = 0.12
BUBBLE_FACE = 18
"""The bust is cropped to this square inside a bubble."""


@dataclass(frozen=True, slots=True)
class CardInfo:
    """What a player's card shows that does not change during a match."""

    name: str
    color: int
    """The player's colour index (its team's in a team match)."""
    bust: arcade.Texture | None = None
    icon: arcade.Texture | None = None
    cpu: int = 0
    team: int | None = None
    static: int = 0
    """How many charges the character's static meter holds (0: it has none; D-083)."""
    stances: tuple[str, ...] = ()
    """The names of the character's stances (none: it has none; D-087)."""


class DamageHud:
    """The player cards (and the combo counters and off-screen bubbles), drawn in native
    screen space."""

    def __init__(self, glyphs: GlyphAtlas, cards: Sequence[CardInfo]) -> None:
        """Create every card's parts. ``glyphs`` is unused (the HUD draws in the game's
        font since M13) and kept so older callers still work."""
        del glyphs
        self.ui = UiLayer(GlyphAtlas())
        self.info = list(cards)
        self.rects = layout.card_rects(len(cards))
        self.ramps = [theme.player_ramp(card.color) for card in cards]
        self._frames: list[Picture] = []
        self._damage: list[TextLabel] = []
        self._punch: list[TextLabel] = []
        """The damage number at the punch size (decision D-068), shown instead of the
        normal one for a moment after a launch."""
        self._portrait_flash: list[arcade.Sprite] = []
        """A white copy of each bust, shown over it for a moment after a hit lands."""
        self._badge_parts: list[list[arcade.Sprite | TextLabel]] = []
        """Each card's CPU and team badges, hidden with the name while the number punches."""
        self._names: list[TextLabel] = []
        self._score: list[TextLabel] = []
        self._sign: list[TextLabel] = []
        """The percent sign beside each damage number, a size smaller (decision D-070)."""
        self._stock_icons: list[list[arcade.Sprite]] = []
        self._stock_sockets: list[list[arcade.Sprite]] = []
        """The empty sockets of the stocks a player has lost, under the pips."""
        self._stock_most: list[int] = [0] * len(cards)
        self._static_pips: list[list[tuple[arcade.Sprite, arcade.Sprite]]] = []
        self._stance_marks: list[list[tuple[arcade.Sprite, arcade.Sprite]]] = []
        """A dim and a lit mark per stance of each card (decision D-087)."""
        """The most pips each card has shown: how many sockets it has."""
        self._stock_text: list[TextLabel] = []
        self._crowns: list[arcade.Sprite] = []
        self._combo: list[TextLabel] = []
        self._combo_plates: list[Picture] = []
        self._bubbles: list[arcade.Sprite] = []
        self._bubble_faces: list[arcade.Sprite] = []
        self._bubble_arrows: list[arcade.Sprite] = []
        self._bubble_text: list[TextLabel] = []
        self._shards: list[arcade.Sprite] = []
        self._shard_textures: list[list[tuple[arcade.Texture, tuple[int, int]]]] = []
        self._lit: list[tuple[bool, int | None]] = [(False, None)] * len(cards)
        for index, (card, rect) in enumerate(zip(cards, self.rects, strict=True)):
            self._add_card(index, card, rect)
        for index, card in enumerate(cards):
            self._add_bubble(index, card)

    # --- building --------------------------------------------------------------------------

    def _add_card(self, index: int, card: CardInfo, rect: Rect) -> None:
        ui, ramp = self.ui, self.ramps[index]
        frame = Picture(ui, rect)
        self._frames.append(frame)
        self._show_frame(index, False)
        well = layout.BUST
        ui.picture(
            ("hud-well", well.width, ramp),
            lambda: hud_art.bust_well(well.width, ramp),
            rect.left + well.left,
            rect.bottom + well.bottom,
        )
        source = card.bust or card.icon or self._placeholder_icon(card.color)
        # Cut to the well's angled corners, so the portrait is framed like the card.
        bust = arcade.Texture(
            hud_art.clip_bust(source.image, well.width), hash=f"hud-bust:{id(source)}"
        )
        bust_left = rect.left + well.left
        bust_bottom = rect.bottom + well.bottom
        ui.image(bust, bust_left, bust_bottom)
        white = ui.image(self._white_copy(bust), bust_left, bust_bottom)
        white.visible = False
        self._portrait_flash.append(white)
        crown = arcade.Sprite(icon_texture("crown", theme.GOLD) or bust)
        crown.position = (rect.left + well.left + 7, rect.bottom + layout.CROWN_BOTTOM + 6)
        crown.visible = False
        ui.panels.append(crown)
        self._crowns.append(crown)

        name_x = rect.left + layout.NAME_LEFT
        name = ui.write(
            f"P{index + 1} {card.name}".upper(),
            name_x,
            rect.bottom + layout.NAME_BOTTOM,
            TextSize.SMALL,
            theme.INK,
            shadow=False,  # ink on the band of the player's light shade (D-072)
        )
        self._names.append(name)
        badge_left = name.left + name.width + 4
        parts: list[arcade.Sprite | TextLabel] = []
        self._badge_parts.append(parts)
        for text, color in self._badges(index, card):
            width = font.text_width(text, TextSize.SMALL) + 2 * BADGE_PAD
            plate = ui.picture(
                ("hud-badge", width, color),
                lambda width=width, color=color: hud_art.badge(width, BADGE_HEIGHT, color),
                badge_left,
                rect.bottom + layout.NAME_BOTTOM - 1,
            )
            caption = ui.write(
                text,
                badge_left + BADGE_PAD,
                rect.bottom + layout.NAME_BOTTOM,
                TextSize.SMALL,
                theme.INK,
                shadow=False,
            )
            parts += [plate, caption]
            badge_left += width + 3

        # Stocks are tile pips in the player's colours; a lost one leaves its socket.
        icon = picture_texture(("hud-pip", ramp), lambda: hud_art.stock_pip(ramp))
        socket = picture_texture(("hud-socket", ramp), lambda: hud_art.stock_pip(ramp, True))
        row: list[arcade.Sprite] = []
        sockets: list[arcade.Sprite] = []
        for texture, sprites in ((socket, sockets), (icon, row)):
            for slot in range(MAX_STOCK_ICONS):
                x, y = self._pip_corner(rect, slot)
                sprite = arcade.Sprite(
                    texture, center_x=x + texture.width / 2, center_y=y + texture.height / 2
                )
                sprite.visible = False
                ui.panels.append(sprite)
                sprites.append(sprite)
        self._stock_icons.append(row)
        self._static_pips.append(self._static_row(rect, card.static))
        self._stance_marks.append(self._stance_row(rect, card))
        self._stock_sockets.append(sockets)
        self._shard_textures.append(self._shard_pieces(icon))
        self._stock_text.append(
            ui.write(
                "",
                rect.left + layout.STOCK_LEFT + 11,
                rect.bottom + layout.STOCK_BOTTOM,
                TextSize.SMALL,
            )
        )
        self._sign.append(
            ui.write(
                "%",
                rect.right - layout.DAMAGE_RIGHT,
                rect.bottom + layout.DAMAGE_BOTTOM - self._sign_drop(),
                TextSize.TITLE,
                align="right",
            )
        )
        self._damage.append(
            ui.write(
                "0",
                rect.right - layout.DAMAGE_RIGHT - self._sign[-1].width - layout.SIGN_GAP,
                rect.bottom + layout.DAMAGE_BOTTOM,
                TextSize.NUMERAL,
                align="right",
            )
        )
        self._score.append(
            ui.write(
                "",
                rect.right - layout.DAMAGE_RIGHT,
                rect.bottom + layout.NAME_BOTTOM,
                TextSize.SMALL,
                theme.GOLD,
                align="right",
            )
        )
        punch = ui.write(
            "0%",
            rect.right - layout.DAMAGE_RIGHT,
            rect.bottom + layout.DAMAGE_BOTTOM - self._punch_drop(),
            TextSize.PUNCH,
            align="right",
        )
        punch.visible = False
        self._punch.append(punch)
        plate = Picture(ui, Rect(rect.left + 2, rect.top + 2, 1, COMBO_HEIGHT))
        self._combo_plates.append(plate)
        self._combo.append(
            ui.write("", rect.left + 8, rect.top + 5, TextSize.TITLE, theme.FOCUS_GLOW)
        )

    def _badges(self, index: int, card: CardInfo) -> list[tuple[str, theme.Rgb]]:
        badges = []
        if card.cpu:
            badges.append((f"CPU{card.cpu}", self.ramps[index][1]))
        if card.team is not None:
            badges.append(("TEAM", theme.player_color(card.team)))
        return badges

    def _add_bubble(self, index: int, card: CardInfo) -> None:
        ui, ramp = self.ui, self.ramps[index]
        bubble = arcade.Sprite(
            picture_texture(
                ("hud-bubble", BUBBLE_SIZE, ramp), lambda: hud_art.bubble(BUBBLE_SIZE, ramp)
            )
        )
        bubble.visible = False
        ui.panels.append(bubble)
        self._bubbles.append(bubble)
        face = arcade.Sprite(self._face(card))
        face.visible = False
        ui.panels.append(face)
        self._bubble_faces.append(face)
        arrow = arcade.Sprite(self._arrow(0, index))
        arrow.visible = False
        ui.panels.append(arrow)
        self._bubble_arrows.append(arrow)
        self._bubble_text.append(ui.write("", 0, 0, TextSize.BODY, ramp[0], "centre"))

    def _arrow(self, direction: int, index: int) -> arcade.Texture:
        ramp = self.ramps[index]
        return picture_texture(
            ("hud-arrow", direction, ramp), lambda: hud_art.bubble_arrow(direction, ramp)
        )

    def _face(self, card: CardInfo) -> arcade.Texture:
        source = card.bust or card.icon
        if source is None:
            return self._placeholder_icon(card.color)
        image = source.image.convert("RGBA")
        size = min(BUBBLE_FACE, image.width, image.height)
        left = (image.width - size) // 2
        top = max((image.height - size) // 3, 0)
        face = image.crop((left, top, left + size, top + size))
        return arcade.Texture(face, hash=f"hud-face:{id(source)}")

    @staticmethod
    def _white_copy(texture: arcade.Texture) -> arcade.Texture:
        """Every drawn pixel of a picture in white (the portrait's flash)."""
        image = texture.image.convert("RGBA")
        white = Image.new("RGBA", image.size, (*theme.WHITE, 255))
        blank = Image.new("RGBA", image.size, (0, 0, 0, 0))
        mask = image.getchannel("A").point(lambda alpha: 255 if alpha else 0)
        flash = Image.composite(white, blank, mask)
        return arcade.Texture(flash, hash=f"hud-white:{id(texture)}")

    @staticmethod
    def _punch_drop() -> int:
        """How much lower the punch-size number's line starts than the normal one's, so the
        two share a baseline."""
        return font.face(TextSize.PUNCH).descent - font.face(TextSize.NUMERAL).descent

    @staticmethod
    def _sign_drop() -> int:
        """How much lower the percent sign's line starts than the number's, so the two
        share a baseline."""
        return font.face(TextSize.TITLE).descent - font.face(TextSize.NUMERAL).descent

    def _static_row(self, rect: Rect, count: int) -> list[tuple[arcade.Sprite, arcade.Sprite]]:
        """A static meter's bolts on a card (decision D-083): an empty and a lit bolt per
        charge, one of each pair shown."""
        lit = picture_texture(("hud-static", True), lambda: hud_art.static_pip(True))
        empty = picture_texture(("hud-static", False), lambda: hud_art.static_pip(False))
        row = []
        for slot in range(count):
            x = rect.left + layout.STATIC_LEFT + slot * layout.STATIC_STEP + lit.width / 2
            y = rect.bottom + layout.STATIC_BOTTOM + lit.height / 2
            pair = (
                arcade.Sprite(empty, center_x=x, center_y=y),
                arcade.Sprite(lit, center_x=x, center_y=y),
            )
            pair[1].visible = False
            self.ui.panels.extend(pair)
            row.append(pair)
        return row

    def _stance_row(self, rect: Rect, card: CardInfo) -> list[tuple[arcade.Sprite, arcade.Sprite]]:
        """A stance character's marks on a card (decision D-087), in the static row after
        any bolts: a dim and a lit mark per stance, one of each pair shown."""
        left = rect.left + layout.STATIC_LEFT
        if card.static:
            left += card.static * layout.STATIC_STEP + layout.STANCE_GAP
        row = []
        for slot, name in enumerate(card.stances):
            lit = picture_texture(
                ("hud-stance", name, True), lambda n=name: hud_art.stance_mark(n, True)
            )
            dim = picture_texture(
                ("hud-stance", name, False), lambda n=name: hud_art.stance_mark(n, False)
            )
            x = left + slot * layout.STANCE_STEP + lit.width / 2
            y = rect.bottom + layout.STATIC_BOTTOM + lit.height / 2
            pair = (
                arcade.Sprite(dim, center_x=x, center_y=y),
                arcade.Sprite(lit, center_x=x, center_y=y),
            )
            pair[1].visible = slot == 0
            pair[0].visible = slot != 0
            self.ui.panels.extend(pair)
            row.append(pair)
        return row

    def stance_shown(self, player_index: int) -> int | None:
        """Return which stance mark a card shows lit (``None``: it has no marks)."""
        lit = [
            slot for slot, (_, mark) in enumerate(self._stance_marks[player_index]) if mark.visible
        ]
        return lit[0] if lit else None

    def static_shown(self, player_index: int) -> int:
        """Return how many static bolts a card shows lit."""
        return sum(lit.visible for _, lit in self._static_pips[player_index])

    @staticmethod
    def _pip_corner(rect: Rect, slot: int) -> tuple[int, int]:
        """Return the bottom-left corner of a card's stock pip."""
        return (
            rect.left + layout.STOCK_LEFT + slot * layout.CARD_STOCK_STEP,
            rect.bottom + layout.STOCK_BOTTOM,
        )

    def damage_shown(self, player_index: int) -> str:
        """Return the damage a player's card reads: the number and its sign ("--" when the
        player is out)."""
        sign = self._sign[player_index]
        return self._damage[player_index].text + (sign.text if sign.visible else "")

    def _placeholder_icon(self, color: int) -> arcade.Texture:
        return picture_texture(("hud-disc", color), lambda: art.build_stock_icon(color))

    def _shard_pieces(self, icon: arcade.Texture) -> list[tuple[arcade.Texture, tuple[int, int]]]:
        image: Image.Image = icon.image.convert("RGBA")
        pieces = []
        for number, (piece, offset) in enumerate(hud_art.shards(image)):
            texture = arcade.Texture(piece, hash=f"hud-shard:{id(icon)}:{number}")
            pieces.append((texture, offset))
        return pieces

    def _show_frame(self, index: int, lit: bool, attacker: int | None = None) -> None:
        """Show a card's frame: its own, white (``lit``), or in ``attacker``'s colours."""
        rect, ramp = self.rects[index], self.ramps[index]
        accent = None if attacker is None else self.ramps[attacker]
        self._frames[index].show(
            ("hud-card", rect.width, rect.height, ramp, lit, accent),
            lambda: hud_art.card(rect.width, rect.height, ramp, lit, accent),
        )

    # --- per frame -------------------------------------------------------------------------

    def update(
        self,
        fighters: Sequence[Fighter],
        effects: BattleEffects,
        scores: Sequence[int] | None = None,
        state: HudState | None = None,
        shake: float = 1.0,
        flashing: bool = True,
    ) -> None:
        """Refresh the cards from the current state.

        ``scores`` (one per player) shows each player's score and crowns the leader;
        ``None`` hides them (the Rules screen's "score display"). ``state`` gives the
        rolling numbers, hit flashes and breaking stocks (without it the real percent shows
        at once). ``shake`` is the screen-shake setting (0 to 1) for the trembling number;
        ``flashing`` off ("reduce flashing") keeps the number and frame from flashing.
        """
        crowned = None if scores is None else layout.leader(list(scores))
        tick = 0 if state is None else state.tick
        reactions = effects.reactions
        for fighter in fighters:
            index = fighter.player_index
            rect = self.rects[index]
            self._score[index].text = "" if scores is None else score_text(scores[index])
            self._crowns[index].visible = crowned == index
            shown = fighter.damage if state is None else state.shown_damage(index)
            label, sign = self._damage[index], self._sign[index]
            whole = damage_text(shown) if fighter.in_play else KO_TEXT
            label.text, mark = layout.damage_parts(whole)
            hit = state is not None and flashing and state.flash.get(index, 0) > 0
            label.color = sign.color = theme.WHITE if hit else damage_color(shown)
            # The hit reaction (decision D-068): nothing unless hit effects are on.
            attacker = reactions.frame_attacker(index) if flashing else None
            lit = hit or (flashing and reactions.frame_white(index))
            if (lit, attacker) != self._lit[index]:
                self._lit[index] = (lit, attacker)
                self._show_frame(index, lit and attacker is None, attacker)
            self._portrait_flash[index].visible = flashing and reactions.portrait_flash(index)
            strength = shake if flashing else 0.0
            amplitude = layout.shake_amplitude(shown, strength)
            react_x, react_y = reactions.offset(index, strength)
            jitter_x = anim.shake(tick, amplitude) + react_x
            jitter_y = anim.shake(tick + 7, amplitude) + react_y
            lift = effects.hud_offset(index)
            x = rect.right - layout.DAMAGE_RIGHT + jitter_x
            bottom = rect.bottom + layout.DAMAGE_BOTTOM + lift + jitter_y
            sign.move_to(x, bottom - self._sign_drop())
            label.move_to(x - (sign.width + layout.SIGN_GAP if mark else 0), bottom)
            punch = self._punch[index]
            punched = fighter.in_play and reactions.punched(index)
            if punched:
                punch.text = whole
                punch.color = label.color
                punch.move_to(x, bottom - self._punch_drop())
            punch.visible = punched
            label.visible = not punched
            sign.visible = bool(mark) and not punched
            # The punched number is as tall as the name row is high: it takes the row over.
            self._names[index].visible = not punched
            self._score[index].visible = not punched
            for part in self._badge_parts[index]:
                part.visible = not punched
            shown_icons = stock_icons_shown(fighter.stocks)
            self._stock_most[index] = max(self._stock_most[index], shown_icons)
            for slot, sprite in enumerate(self._stock_icons[index]):
                sprite.visible = slot < shown_icons
            for slot, sprite in enumerate(self._stock_sockets[index]):
                sprite.visible = shown_icons <= slot < self._stock_most[index]
            self._stock_text[index].text = stock_count_text(fighter.stocks)
            for slot, (empty, lit) in enumerate(self._static_pips[index]):
                charged = fighter.in_play and slot < fighter.static_charge
                lit.visible, empty.visible = charged, not charged
            for slot, (dim, mark) in enumerate(self._stance_marks[index]):
                mark.visible = slot == fighter.stance
                dim.visible = not mark.visible
            self._update_combo(index, effects)
        self._update_shards(state)

    def _update_combo(self, index: int, effects: BattleEffects) -> None:
        readout = effects.combos.get(index)
        text = "" if readout is None else combo_text(readout.hits, readout.damage)
        label, plate = self._combo[index], self._combo_plates[index]
        if text == label.text:
            return
        label.text = text
        if not text:
            plate.hide()
            return
        width = label.width + 12
        rect = self.rects[index]
        plate.sprite.position = (rect.left + 2 + width / 2, rect.top + 2 + COMBO_HEIGHT / 2)
        plate.show(("hud-combo", width), lambda: hud_art.combo_plate(width, COMBO_HEIGHT))

    def _update_shards(self, state: HudState | None) -> None:
        shatters = [] if state is None else state.shatters
        needed = 4 * len(shatters)
        while len(self._shards) < needed:
            sprite = arcade.Sprite()
            sprite.visible = False
            self.ui.panels.append(sprite)
            self._shards.append(sprite)
        for sprite in self._shards[needed:]:
            sprite.visible = False
        for number, shatter in enumerate(shatters):
            rect = self.rects[shatter.player]
            x0, pip_bottom = self._pip_corner(rect, shatter.slot)
            y0 = pip_bottom + hud_art.STOCK_PIP[1]
            age = shatter.age
            for piece, (texture, (dx, dy)) in enumerate(self._shard_textures[shatter.player]):
                sprite = self._shards[4 * number + piece]
                sprite.texture = texture
                spread_x = -1 if dx == 0 else 1
                rise = 1.5 if dy == 0 else 0.6
                x = x0 + dx + texture.width / 2 + spread_x * SHARD_SPEED * age
                y = y0 - dy - texture.height / 2 + rise * age - SHARD_GRAVITY * age * age / 2
                sprite.position = (round(x), round(y))
                sprite.alpha = max(255 - 255 * age // SHATTER_TICKS, 0)
                sprite.visible = True

    def place_bubbles(
        self,
        fighters: Sequence[Fighter],
        screen_positions: Sequence[tuple[float, float]],
        state: HudState | None = None,
    ) -> None:
        """Show a bubble at the edge of the play area for each fighter out of it, with an
        arrow pointing at the fighter. ``screen_positions`` are native screen pixels."""
        for parts in zip(self._bubbles, self._bubble_faces, self._bubble_arrows, strict=True):
            for sprite in parts:
                sprite.visible = False
        for label in self._bubble_text:
            label.text = ""
        for fighter, (x, y) in zip(fighters, screen_positions, strict=True):
            spot = bubble_layout(x, y)
            index = fighter.player_index
            if spot is None or not fighter.in_play:
                continue
            bx, by, direction = spot
            bubble, face = self._bubbles[index], self._bubble_faces[index]
            bubble.position = (bx + 0.5, by + 0.5)
            face.position = (bx + (face.width % 2) / 2, by + (face.height % 2) / 2)
            arrow = self._bubble_arrows[index]
            arrow.texture = self._arrow(direction, index)
            dx, dy = ARROW_STEPS[direction]
            reach = BUBBLE_SIZE // 2 + 4
            arrow.position = (bx + dx * reach + 0.5, by + dy * reach + 0.5)
            for sprite in (bubble, face, arrow):
                sprite.visible = True
            shown = fighter.damage if state is None else state.shown_damage(index)
            label = self._bubble_text[index]
            label.text = damage_text(shown)
            label.move_to(bx, by - BUBBLE_SIZE // 2 - 13)

    def bubble_shown(self, player_index: int) -> bool:
        """Return whether a player's off-screen bubble is showing."""
        return bool(self._bubbles[player_index].visible)

    def score_shown(self, player_index: int) -> str:
        """Return the score text a player's card is showing ("" when scores are off)."""
        return self._score[player_index].text

    def stocks_shown(self, player_index: int) -> int:
        """Return how many stock icons a player's card is showing."""
        return sum(bool(sprite.visible) for sprite in self._stock_icons[player_index])

    def crowned(self) -> int | None:
        """Return the player wearing the leader's crown, if any."""
        return next((index for index, crown in enumerate(self._crowns) if crown.visible), None)

    def fixed_rects(self) -> list[Rect]:
        """The rectangles the cards always cover (for the play-area test)."""
        return list(self.rects)

    def draw(self) -> None:
        """Draw the cards. Call inside ``pixel_buffer.drawing()`` without a world camera."""
        self.ui.draw()


ARROW_STEPS: tuple[tuple[float, float], ...] = (
    (1, 0),
    (0.7, 0.7),
    (0, 1),
    (-0.7, 0.7),
    (-1, 0),
    (-0.7, -0.7),
    (0, -1),
    (0.7, -0.7),
)
"""Unit steps toward each of the eight arrow directions (screen y up)."""
