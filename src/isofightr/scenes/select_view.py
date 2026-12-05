"""The character select screen, at the ring.

Plan note "13 - Game Modes UI and Flow" ("Planned (M21)", decision D-072; first built for
D-061 and D-064). The screen is the Isle's ring: each slot's fighter stands on its spot at
twice battle size, live (it drops in when its player joins, changes costume at once, poses
when its player is ready), with a plate under it saying who plays it and how. The roster is
a row of tiles on the sky and the fighter under the cursor is described on one slab. Joining,
readying, CPUs and teams work as they always did (see :class:`CharacterSelectView`); what
the roster, the costumes and the stat bars do is in :mod:`isofightr.scenes.roster_model`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import arcade

from isofightr.config import (
    CPU_DEFAULT_LEVEL,
    CPU_MAX_LEVEL,
    CPU_MIN_LEVEL,
    MAX_PLAYERS,
    NATIVE_H,
    NATIVE_W,
)
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.sprite_sheet import SpriteSheetError, load_sprite_set
from isofightr.render import stage_preview
from isofightr.render.fighter_look import costume_index
from isofightr.render.pixel_buffer import PixelBuffer
from isofightr.render.sprite_bank import SpriteBank
from isofightr.scenes import roster_model
from isofightr.scenes import select_text as text
from isofightr.scenes.menu_world_model import (
    RING_SPOTS,
    STATIONS,
    Mood,
    rest_pose,
    screen_point,
)
from isofightr.scenes.menus import MenuView
from isofightr.scenes.roster_model import RANDOM, RANDOM_ENTRY, STAT_LABELS, STAT_NAMES
from isofightr.scenes.rules_model import chip_line, with_saved
from isofightr.scenes.setup import TEAM_NAMES, MatchSetup, can_start
from isofightr.sim.input_frame import InputFrame
from isofightr.ui import anim, font, kit_art, select_art, theme
from isofightr.ui.focus import Rect
from isofightr.ui.font import ARROW_DOWN, ARROW_UP, TextSize
from isofightr.ui.menu import MenuAction
from isofightr.ui.widgets import (
    Button,
    FocusFrame,
    Gauge,
    Picture,
    TextLabel,
    add_slab,
    icon_texture,
)

if TYPE_CHECKING:
    from isofightr.scenes.flow import GameFlow

ROSTER_FRAME = Rect(12, 250, 300, 76)
"""Where the roster's tiles go: on the sky, top left, under the title."""
ROSTER_TOP = 318
"""Where the roster's first row hangs from when the rows do not fit inside the frame."""
TILE = (42, 42)
"""A roster tile: the 40x40 portrait with a name strip across its foot."""
TILE_GAP = 4
NAME_STRIP = 9
DETAIL = Rect(326, 250, 306, 74)
"""The slab describing the fighter under the cursor of whoever moved last."""
RING = rest_pose(STATIONS["ring"])
SPOTS: tuple[tuple[int, int], ...] = tuple(screen_point(RING, x, y) for x, y in RING_SPOTS)
"""Where each slot's fighter stands on the screen (its feet), with the camera at the ring."""
PLATE_WIDTH = 148
PLATE_HEIGHT = 52
PLATE_BOTTOM = 20
OPEN_PLATE_HEIGHT = select_art.PLATE_TAG + theme.LIP + 2
"""The plate under each spot: who plays it and how (decision D-072)."""
TAG_UP = 38
LINE1_UP = 12
OPTIONS_UP = 15
NAME_UP = 22
LINE2_UP = 2
"""Where each line of a plate sits: its box's bottom, in rows above the plate's bottom."""
SWATCH = 8
SWATCH_GAP = 2
SWATCH_UP = 27
STAMP = (98, 18)
STAMP_UP = 10
"""The READY stamp crosses the fighter's feet: its bottom, in rows above the plate's top."""
BUBBLE_WIDTH = 148
BUBBLE_GAP = 6
"""The join bubble's stub points at the spot's marker from this far above the feet."""
BUBBLE_LINE = 11
BUBBLE_PAD = 6
UNKNOWN_UP = 34
"""Random's question mark floats this high over its spot."""
SASH_TICKS = 12
SASH_SLIDE = 36
JOIN_BLINK = 40
CHIP = Rect(276, NATIVE_H - 25, 356, 20)
"""The rules chip: from just past the title to the right margin (decision D-078; it was
212 wide and the rules ran out of it once a time limit was on)."""
CHIP_ROW = -1
"""A player's cursor row when it is on the rules chip, above the roster."""
ROSTER_ROW = 0
GAUGE_WIDTH = 70
STAT_ICONS = {"weight": "weight", "speed": "speed", "air": "air", "power": "burst"}
OPEN_SLOT = "OPEN"
"""What an empty slot's plate says when it is not the next one to be filled."""
BLURB_LINES = 2


@dataclass(slots=True)
class Slot:
    """One player slot on the character select screen."""

    device: str = ""
    """The device that joined this slot ("" = empty)."""
    character: int = 0
    """The roster tile the slot's cursor is on (the last tile is Random)."""
    team: int = 0
    ready: bool = False
    row: int = 0
    """Where a person's cursor is: 0 the roster, -1 the rules chip above it."""
    cpu: int = 0
    """CPU level (0 = a person's slot)."""
    owner: str = ""
    """For a CPU slot: the device of the player who last set it up ("" = nobody here)."""
    costume: int = 0
    """The costume picked for the slot's character."""

    @property
    def taken(self) -> bool:
        """Whether someone, or a CPU, plays in this slot."""
        return bool(self.device) or self.cpu > 0

    def clear(self) -> None:
        """Empty the slot."""
        self.device, self.ready, self.row, self.cpu, self.owner = "", False, 0, 0, ""


class PlayerPanel:
    """One slot's plate under its spot at the ring: who plays, as whom, in which costume,
    and that player's own hints. The fighter itself stands on the spot above, in the world
    (:meth:`isofightr.scenes.menu_world.MenuWorld.stand`)."""

    def __init__(self, view: CharacterSelectView, index: int) -> None:
        """Create the plate's parts, empty."""
        ui = view.ui
        surface = view.surface
        self.index = index
        self.spot = SPOTS[index]
        centre = self.spot[0]
        left = centre - PLATE_WIDTH // 2
        self.rect = Rect(left, PLATE_BOTTOM, PLATE_WIDTH, PLATE_HEIGHT)
        rect = self.rect
        self.frame = Picture(ui, rect)
        self.strip_rect = Rect(
            left + 1, rect.top - select_art.PLATE_TAG - 1, PLATE_WIDTH - 2, select_art.PLATE_TAG
        )
        self.icon = arcade.Sprite(
            center_x=self.strip_rect.left + 10, center_y=self.strip_rect.bottom + 7
        )
        self.icon.visible = False
        ui.panels.append(self.icon)
        self.tag = ui.write("", 0, rect.bottom + TAG_UP, TextSize.BODY, theme.INK, shadow=False)
        self.name = ui.write(
            "", left + 7, rect.bottom + NAME_UP, TextSize.TITLE, surface.text, shadow=False
        )
        right = rect.right - 6
        self.swatch_rects = [
            Rect(
                right - (6 - slot) * SWATCH - (5 - slot) * SWATCH_GAP,
                rect.bottom + SWATCH_UP,
                SWATCH,
                SWATCH,
            )
            for slot in range(6)
        ]
        self.swatches = [Picture(ui, each) for each in self.swatch_rects]
        self.line1 = ui.write(
            "", centre, rect.bottom + LINE1_UP, TextSize.BODY, surface.text, "centre", False
        )
        self.options = ui.write(
            "", centre, rect.bottom + OPTIONS_UP, text.OPTIONS_SIZE, surface.text, "centre", False
        )
        """A person's costume and CPU buttons, in the small font (where ``line1`` is)."""
        self.line2 = ui.write(
            "", centre, rect.bottom + LINE2_UP, TextSize.BODY, surface.text_muted, "centre", False
        )
        self.banner_rect = Rect(left, rect.bottom, PLATE_WIDTH, PLATE_HEIGHT - 15)
        """The part of the plate a click readies on (all but the tag bar)."""
        # Over the spot, in the world: the join bubble of an empty slot, Random's question
        # mark, the READY stamp.
        self.bubble = Picture(ui, Rect(centre - BUBBLE_WIDTH // 2, 0, BUBBLE_WIDTH, 20))
        self.prompt = [
            ui.write("", centre, 0, TextSize.BODY, theme.INK, "centre", False)
            for _ in range(text.PROMPT_LINES)
        ]
        self.unknown = ui.write("?", centre, 0, TextSize.DISPLAY, theme.WHITE, "centre", True)
        self.sash_rect = Rect(centre - STAMP[0] // 2, rect.top + STAMP_UP, STAMP[0], STAMP[1])
        self.sash = Picture(ui, self.sash_rect)
        self.sash_text = ui.write("", centre, 0, TextSize.TITLE, theme.INK, "centre", False)
        self.ready_tick: int | None = None


class CharacterSelectView(MenuView):
    """Up to four players join with their own device, pick a character (and a team), and
    press confirm when ready. The match goes on to stage select once everyone is ready.

    A device that has not joined joins the first free slot with confirm. Back un-readies,
    then leaves the slot (the CPUs stay); with nobody joined it goes back to the main menu.
    Slots remember their device between visits and between sessions.

    The screen stands at the Isle's ring (decision D-072): each slot's fighter is on its
    spot there, drawn by the world, with the slot's plate under it.

    One job per button, and nothing hidden (decision D-064). The stick moves a joined
    player's cursor over the fighters and never leaves them, except that up from the top
    row reaches the rules chip, which confirm opens. Strong (or the up and down modifiers)
    changes costume, or team in a team match.

    Grab steps a player through the other slots: every CPU, then the first empty slot, then
    home. On an empty slot confirm adds a CPU. On a CPU left and right pick its fighter, up
    and down its level, strong its costume or team; back removes it and confirm goes home.
    CPUs are always ready.
    """

    station = "ring"
    carved = True

    def __init__(self, pixel_buffer: PixelBuffer, flow: GameFlow, setup: MatchSetup) -> None:
        """Build the roster, the detail slab and four plates, and rejoin the devices that
        were here last time."""
        super().__init__(pixel_buffer, flow)
        self.setup = setup
        self.character_ids = tuple(list_character_ids())
        self.tiles = roster_model.roster_tiles(self.character_ids)
        characters = [load_character(name) for name in self.character_ids]
        self.character_names = tuple(character.display_name for character in characters)
        self.entries = roster_model.roster_entries(characters)
        self._banks: dict[str, SpriteBank | None] = {}
        self._swatches: dict[str, list[theme.Rgb]] = {}
        self.slots = [Slot(team=index % len(TEAM_NAMES)) for index in range(MAX_PLAYERS)]
        self.focus: dict[str, int] = {}
        """For a player who has stepped onto another slot with grab (a CPU to set up, or an
        empty slot to add one to): which slot."""
        self._message = ""
        self.detail_slot = 0
        """The slot whose cursor the detail strip follows: whoever moved last."""
        for index, device in enumerate(flow.settings.slot_devices):
            if device and self.hub.connected(device) and not self._slot_of(device):
                self.slots[index].device = device
        for index, name in enumerate(setup.characters[:MAX_PLAYERS]):
            if name in self.tiles:
                self.slots[index].character = self.tiles.index(name)
        if not setup.training:
            for index, level in enumerate(setup.cpus[:MAX_PLAYERS]):
                owner = next((slot.device for slot in self.slots if slot.device), "")
                if level > 0 and not self.slots[index].taken:
                    self.slots[index].cpu, self.slots[index].owner = level, owner
        for index, team in enumerate(setup.teams[:MAX_PLAYERS]):
            self.slots[index].team = team
        for index, slot in enumerate(self.slots):
            wanted = setup.costumes[index] if index < len(setup.costumes) else None
            slot.costume = self._default_costume(index) if wanted is None else wanted
        for index in range(MAX_PLAYERS):
            self._settle_costume(index)

        self.header("Training: character" if setup.training else "Character select", "team")
        ui = self.ui
        self.chip: Button | None = None
        if not setup.training:
            self.chip = Button(ui, CHIP, "", "gear", size=TextSize.TEXT)
        rows = -(-len(self.tiles) // roster_model.TILES_PER_ROW)
        needed = rows * TILE[1] + (rows - 1) * TILE_GAP
        top = ROSTER_TOP
        if needed <= ROSTER_FRAME.height:
            top = ROSTER_FRAME.top - (ROSTER_FRAME.height - needed) // 2
        self.tile_rects = roster_model.tile_rects(
            len(self.tiles), ROSTER_FRAME.left, top, *TILE, TILE_GAP
        )
        self.tile_backs: list[Picture] = []
        for tile, rect in zip(self.tiles, self.tile_rects, strict=True):
            self.tile_backs.append(Picture(ui, rect))
            bank = None if tile == RANDOM else self._bank(tile)
            texture = None if bank is None else bank.portrait("tile", 0)
            if texture is not None:
                ui.image(texture, rect.left + 1, rect.bottom + 1)
            else:
                ui.write_in(rect, "?", TextSize.DISPLAY, theme.MIST, shadow=True)
            strip = Rect(rect.left + 1, rect.bottom + 1, rect.width - 2, NAME_STRIP)
            ui.picture(
                ("tile-strip", strip.width, strip.height),
                lambda strip=strip: kit_art.filled(
                    kit_art.shape_mask(strip.width, strip.height, 0), theme.PANEL_DEEP
                ),
                strip.left,
                strip.bottom,
            )
            name = roster_model.RANDOM_NAME if tile == RANDOM else self.entries[tile].name
            ui.write_in(strip, name.upper(), TextSize.SMALL, theme.WHITE, shadow=False, pad=0)
        self.cursors = [Picture(ui, Rect(0, 0, 1, 1)) for _ in range(MAX_PLAYERS)]
        self.cursor_tags = [
            ui.write("", 0, 0, TextSize.SMALL, theme.player_color(index), shadow=True)
            for index in range(MAX_PLAYERS)
        ]

        surface = self.surface
        add_slab(ui, DETAIL)
        left, top = DETAIL.left + theme.PAD, DETAIL.top
        self.detail_accent = Picture(ui, Rect(left, top - 19, 4, 14))
        self.detail_name = ui.write("", left + 9, top - 20, TextSize.TITLE, surface.text)
        self.detail_kind = ui.write("", left, top - 23, TextSize.TEXT, surface.text_muted)
        self.detail_blurb = [
            ui.write("", left, top - 36 - row * 11, TextSize.TEXT, surface.text)
            for row in range(BLURB_LINES)
        ]
        self.gauges: dict[str, Gauge] = {}
        self.gauge_labels: dict[str, TextLabel] = {}
        for index, stat in enumerate(STAT_NAMES):
            column, row = index % 2, index // 2
            x = left + column * 148
            y = DETAIL.bottom + theme.LIP + 13 - row * 10
            ui.icon(STAT_ICONS[stat], x, y - 3, surface.text_muted)
            self.gauge_labels[stat] = ui.write(
                STAT_LABELS[stat], x + 15, y, TextSize.SMALL, surface.text_muted
            )
            self.gauges[stat] = Gauge(ui, Rect(x + 52, y - 1, GAUGE_WIDTH, 8), segmented=True)

        self.panels = [PlayerPanel(self, index) for index in range(MAX_PLAYERS)]
        self.visit_frames = [FocusFrame(ui) for _ in range(MAX_PLAYERS)]
        """A frame in a player's colour around the slot that player has stepped onto."""
        # The hints start in the keys of a device that is really in (decision D-062).
        joined = [slot.device for slot in self.people]
        if joined and self.active_device not in joined:
            self.active_device = joined[0]
        self.footer(
            *text.footer_template(self._footer_state(), setup.training, teams=self._teams())
        )
        self.refresh()

    # --- helpers ---------------------------------------------------------------------------

    def _bank(self, character_id: str) -> SpriteBank | None:
        """Return a character's sprites: the world's (opened once a session), or the
        screen's own for one the world does not have."""
        found = self.world.bank(character_id)
        if found is not None:
            return found
        if character_id not in self._banks:
            try:
                sprite_set = load_sprite_set(character_id)
            except SpriteSheetError:
                sprite_set = None
            self._banks[character_id] = None if sprite_set is None else SpriteBank(sprite_set)
        return self._banks[character_id]

    def _slot_of(self, device: str) -> Slot | None:
        return next((slot for slot in self.slots if slot.device == device), None)

    @property
    def joined(self) -> list[Slot]:
        """The slots that have a player or a CPU, packed in order: slot order is player
        order."""
        return [slot for slot in self.slots if slot.taken]

    @property
    def people(self) -> list[Slot]:
        """The slots that people joined."""
        return [slot for slot in self.slots if slot.device]

    def _teams(self) -> bool:
        """Whether players pick a team here (a team match, outside training)."""
        return self.setup.team_play and not self.setup.training

    @property
    def message(self) -> str:
        """The message in the bottom band right now ("" once it has gone)."""
        return self._message if self.notice_shown else ""

    @message.setter
    def message(self, value: str) -> None:
        self._message = value
        self.notify(value)

    def pointer_device(self) -> str:
        """Enter, Escape and the mouse act for the first person who has joined (not always
        the WASD keyboard: decision D-062); with nobody in, for the keyboard in use."""
        people = self.people
        return people[0].device if people else super().pointer_device()

    def poll(self) -> dict[str, InputFrame]:
        """Read every device. A keyboard layout that has not joined ignores the keys a
        joined layout also binds, so one press of a shared key cannot be "back" for a player
        and "join" for nobody (decision D-062)."""
        keys = self._keys.keys()
        joined = {slot.device for slot in self.slots if slot.device}
        taken: set[int] = set()
        for device in joined:
            if device in self.hub.keyboards:
                taken.update(self.hub.keyboards[device].keys())
        frames = {}
        for device in self.hub.ids():
            unjoined_keyboard = device in self.hub.keyboards and device not in joined
            frames[device] = self.hub.frame(device, keys - taken if unjoined_keyboard else keys)
        return frames

    def free_devices(self) -> list[str]:
        """The devices nobody has joined on, in the hub's order."""
        joined = {slot.device for slot in self.slots if slot.device}
        return [device for device in self.hub.ids() if device not in joined]

    def _free_slot(self) -> Slot | None:
        return next((free for free in self.slots if not free.taken), None)

    def character_of(self, slot: Slot) -> str:
        """Return the roster tile a slot is on: a character id, or ``"random"``."""
        return self.tiles[slot.character % len(self.tiles)]

    def _costume_count(self, slot: Slot) -> int:
        tile = self.character_of(slot)
        bank = None if tile == RANDOM else self._bank(tile)
        return 1 if bank is None else len(bank.sprite_set.costumes)

    def _default_costume(self, index: int) -> int:
        return costume_index(index, False, max(self._costume_count(self.slots[index]), 1))

    def _taken_costumes(self, index: int) -> list[int]:
        """The costumes other taken slots wear on the same character as slot ``index``."""
        mine = self.character_of(self.slots[index])
        return [
            other.costume
            for position, other in enumerate(self.slots)
            if position != index and other.taken and self.character_of(other) == mine
        ]

    def _settle_costume(self, index: int) -> None:
        """Keep a slot's costume valid and its own: nobody else on its character wears it."""
        slot = self.slots[index]
        count = self._costume_count(slot)
        taken = self._taken_costumes(index) if slot.taken else []
        slot.costume = roster_model.free_costume(slot.costume, count, taken)

    def shown_costume(self, index: int) -> int:
        """Return the costume a slot's art is drawn in: its team's colour in a team match,
        else the one it picked."""
        slot = self.slots[index]
        count = self._costume_count(slot)
        if self._teams():
            return costume_index(slot.team, True, count)
        return slot.costume % max(count, 1)

    # --- input -----------------------------------------------------------------------------

    def act(self, device: str, action: MenuAction) -> None:
        """Join, move the device's own cursor, change costume or team, toggle ready, step
        through the other slots to add or set up a CPU, open the rules, or leave."""
        slot = self._slot_of(device)
        if slot is None:
            if action is MenuAction.CONFIRM:
                free = self._free_slot()
                if free is not None:
                    free.clear()
                    free.device = device
                    index = self.slots.index(free)
                    self._settle_costume(index)
                    self.detail_slot = index
                    self._drop_visits(index)
                    self._announce(self._shared_warning(device), text.joined(index, device))
            elif action is MenuAction.BACK and not self.people:
                self.flow.show_main_menu()
            elif action is MenuAction.BACK:
                # Never silence: say who can go back, and with which button.
                people = [(self.slots.index(slot), slot.device) for slot in self.people]
                self.message = text.outside_back(self.flow.settings, people)
            elif action in (MenuAction.EXTRA, MenuAction.ALT, MenuAction.ALT_BACK):
                # Never silence: a device that is not in is told how to get in.
                self.message = text.join_first(self.flow.settings, device)
            return
        self.message = ""
        index = self.slots.index(slot)
        if action is MenuAction.EXTRA:
            if not slot.ready and not self.setup.training:
                self._next_slot(device, index)
            return
        visited = self.focus.get(device)
        if visited is not None:
            self._act_on_slot(device, visited, action)
            return
        self.detail_slot = index
        if action is MenuAction.BACK:
            if slot.ready:
                slot.ready = False
            elif slot.row == CHIP_ROW:
                slot.row = ROSTER_ROW
            else:
                # Leaving takes nothing with it: the CPUs stay for whoever is here.
                slot.clear()
            return
        if action is MenuAction.CONFIRM:
            if slot.row == CHIP_ROW and not slot.ready:
                self.open_rules()
                return
            slot.ready = True
            self._maybe_start()
            return
        if slot.ready:
            return
        if action in (MenuAction.ALT, MenuAction.ALT_BACK):
            self._change_look(index, 1 if action is MenuAction.ALT else -1)
        elif slot.row == CHIP_ROW:
            if action is MenuAction.DOWN:
                slot.row = ROSTER_ROW
        else:
            self._move_on_roster(index, action)

    def visit_order(self, home: int) -> list[int]:
        """Return the slots grab steps the player in slot ``home`` through, in order: every
        CPU and the first empty slot, starting after the player's own slot and wrapping
        round. A slot another player is on is left out."""
        device = self.slots[home].device
        first_free = next((i for i, each in enumerate(self.slots) if not each.taken), None)
        busy = {index for other, index in self.focus.items() if other != device}
        order = []
        for step in range(1, MAX_PLAYERS):
            index = (home + step) % MAX_PLAYERS
            if index not in busy and (self.slots[index].cpu or index == first_free):
                order.append(index)
        return order

    def _next_slot(self, device: str, home: int) -> None:
        """Step a player on to the next slot grab reaches; after the last, home."""
        order = self.visit_order(home)
        if not order:
            self.focus.pop(device, None)
            self.message = text.NO_SLOT
            return
        now = self.focus.get(device)
        place = order.index(now) if now in order else -1
        if place + 1 < len(order):
            target = order[place + 1]
            self.focus[device] = target
            self.detail_slot = target
            if self.slots[target].cpu:
                self.slots[target].owner = device
        else:
            self.focus.pop(device, None)
            self.detail_slot = home
        self.audio.play("ui_pick")

    def _act_on_slot(self, device: str, index: int, action: MenuAction) -> None:
        """What a player does on a slot they stepped onto: add a CPU to an empty one, or set
        a CPU up."""
        target = self.slots[index]
        if target.cpu:
            target.owner = device
            self._edit_cpu(device, target, action)
        elif action is MenuAction.CONFIRM:
            self._add_cpu(device, index)
        elif action is MenuAction.BACK:
            self.focus.pop(device, None)

    def _drop_visits(self, index: int) -> None:
        """Send home whoever had stepped onto a slot that someone has just joined."""
        for device in [each for each, visited in self.focus.items() if visited == index]:
            del self.focus[device]

    def _announce(self, warning: str, news: str) -> None:
        """Show a warning if there is one (red), else a piece of news (gold)."""
        self._message = warning or news
        self.notify(self._message, warning=bool(warning))

    def _shared_warning(self, device: str) -> str:
        """Return the warning if ``device`` and another joined keyboard share keys."""
        for other in self.people:
            if other.device != device:
                warning = text.shared_message(self.flow.settings, other.device, device)
                if warning:
                    return warning
        return ""

    def _move_on_roster(self, index: int, action: MenuAction) -> None:
        """Move a person's cursor over the tiles. It never leaves them, except that up from
        the top row reaches the rules chip (if there is one)."""
        slot = self.slots[index]
        target = roster_model.move_cursor(slot.character, action, len(self.tiles))
        if target is None:
            if action is MenuAction.UP and self.chip is not None:
                slot.row = CHIP_ROW
        elif target != slot.character:
            slot.character = target
            self._settle_costume(index)

    def _change_look(self, index: int, step: int) -> None:
        """The costume button: the next costume, or in a team match the next team (there
        the costume is the team's colour)."""
        slot = self.slots[index]
        if self._teams():
            slot.team = (slot.team + step) % len(TEAM_NAMES)
            self.audio.play("ui_pick")
        else:
            self._change_costume(index, step)

    def _change_costume(self, index: int, step: int) -> None:
        slot = self.slots[index]
        if self._teams() or self.character_of(slot) == RANDOM:
            return
        before = slot.costume
        slot.costume = roster_model.next_costume(
            slot.costume, step, self._costume_count(slot), self._taken_costumes(index)
        )
        if slot.costume != before:
            self.audio.play("ui_pick")

    def _add_cpu(self, owner: str, index: int) -> None:
        """Put a CPU in an empty slot; ``owner`` stays on it to set it up."""
        free = self.slots[index]
        if free.taken:
            return
        free.clear()
        free.cpu, free.owner = CPU_DEFAULT_LEVEL, owner
        free.character = index % len(self.character_ids)
        free.costume = self._default_costume(index)
        self._settle_costume(index)
        self.focus[owner] = index
        self.detail_slot = index
        self.audio.play("ui_pick")

    def _edit_cpu(self, owner: str, cpu: Slot, action: MenuAction) -> None:
        """Set up a CPU: left and right its fighter, up and down its level, the costume
        button its costume or team; back removes it, confirm goes home."""
        index = self.slots.index(cpu)
        self.detail_slot = index
        if action is MenuAction.BACK:
            cpu.clear()
            self.focus.pop(owner, None)
        elif action is MenuAction.CONFIRM:
            self.focus.pop(owner, None)
        elif action in (MenuAction.ALT, MenuAction.ALT_BACK):
            self._change_look(index, 1 if action is MenuAction.ALT else -1)
        elif action in (MenuAction.LEFT, MenuAction.RIGHT):
            step = -1 if action is MenuAction.LEFT else 1
            cpu.character = (cpu.character + step) % len(self.tiles)
            self._settle_costume(index)
        elif action in (MenuAction.UP, MenuAction.DOWN):
            step = 1 if action is MenuAction.UP else -1
            cpu.cpu = min(max(cpu.cpu + step, CPU_MIN_LEVEL), CPU_MAX_LEVEL)

    def open_rules(self) -> None:
        """Go to the rules screen; BACK there comes back here with everyone still joined."""
        self.flow.setup = with_saved(self.flow.setup, self.flow.settings.rules)
        self.flow.show_rules(self.resume)

    def resume(self) -> None:
        """Come back from the rules screen: take the rules as they are now."""
        self.setup = with_saved(self.setup, self.flow.settings.rules)
        for slot in self.slots:
            slot.row = ROSTER_ROW
            slot.ready = False
        self.menu_input.reset()
        self._footer_shown = None
        self.window.show_view(self)

    def hover(self, x: int, y: int) -> bool:
        """Return whether the mouse is over something it can click."""
        return self._hit(x, y) is not None

    def _hit(self, x: int, y: int) -> tuple[str, int] | None:
        """Return what is at a native pixel: a roster tile, the rules chip, or, on the
        panel of the player the mouse acts for, a costume swatch or the foot (ready)."""
        if self.chip is not None and CHIP.contains(x, y):
            return ("chip", 0)
        for index, rect in enumerate(self.tile_rects):
            if rect.contains(x, y):
                return ("tile", index)
        slot = self._slot_of(self.pointer_device())
        if slot is not None:
            panel = self.panels[self.slots.index(slot)]
            for costume, rect in enumerate(panel.swatch_rects):
                if rect.contains(x, y):
                    return ("swatch", costume)
            if panel.banner_rect.contains(x, y):
                return ("ready", 0)
            if not slot.ready and not self.setup.training:
                for index, (each, plate) in enumerate(zip(self.slots, self.panels, strict=True)):
                    if each.cpu and plate.rect.contains(x, y):
                        return ("cpu", index)
        return None

    def click(self, x: int, y: int) -> None:
        """The mouse plays the first person who has joined (or joins the keyboard in use,
        if nobody has): a click on a tile picks that fighter, on a swatch that costume, on
        the panel's foot readies, and on the chip opens the rules."""
        hit = self._hit(x, y)
        if hit is None:
            return
        kind, value = hit
        self.audio.play("ui_select")
        if kind == "chip":
            self.open_rules()
            return
        device = self.pointer_device()
        slot = self._slot_of(device)
        if slot is None:
            self.act(device, MenuAction.CONFIRM)
            slot = self._slot_of(device)
            if slot is None:
                return
        index = next(place for place, each in enumerate(self.slots) if each is slot)
        if kind == "cpu":
            # A click on a CPU's plate steps onto it, as grab does.
            self.focus[device] = value
            self.detail_slot = value
            self.slots[value].owner = device
            return
        self.focus.pop(device, None)
        if kind == "ready":
            self.act(device, MenuAction.CONFIRM)
        elif slot.ready:
            return
        elif kind == "tile":
            slot.character, slot.row = value, ROSTER_ROW
            self._settle_costume(index)
            self.detail_slot = index
        elif kind == "swatch" and not self._teams() and value < self._costume_count(slot):
            count = self._costume_count(slot)
            slot.costume = roster_model.free_costume(value, count, self._taken_costumes(index))

    # --- starting --------------------------------------------------------------------------

    def current_setup(self, resolve: bool = False) -> MatchSetup:
        """Return the setup as the joined slots have it now. Training adds a dummy as
        player 2 when only one player has joined. With ``resolve`` a slot on Random gets a
        character (from the session's seeded generator) and keeps it."""
        if resolve:
            for index, slot in enumerate(self.slots):
                if slot.taken and self.character_of(slot) == RANDOM:
                    slot.character = self.flow.rng.below(len(self.character_ids))
                    slot.costume = self._default_costume(index)
                    self._settle_costume(index)
        joined = self.joined
        characters = [self.character_of(slot) for slot in joined]
        devices = [slot.device for slot in joined]
        teams = [slot.team for slot in joined]
        cpus = [slot.cpu for slot in joined]
        costumes = [slot.costume for slot in joined]
        if self.setup.training and len(joined) == 1:
            characters.append(characters[0])
            devices.append("")
            teams.append(1)
            cpus.append(0)
            count = self._costume_count(joined[0])
            costumes.append(roster_model.next_costume(costumes[0], 1, count))
        return replace(
            self.setup,
            characters=tuple(characters),
            devices=tuple(devices),
            teams=tuple(teams),
            cpus=tuple(cpus) if any(cpus) else (),
            costumes=tuple(costumes),
        )

    def _maybe_start(self) -> None:
        people = self.people
        if not people or not all(slot.ready for slot in people):
            return
        reason = can_start(self.current_setup(), len(self.joined))
        if reason:
            self.message = text.start_problem(reason, self.flow.settings, self.active_device)
            for slot in people:
                slot.ready = False
            return
        setup = self.current_setup(resolve=True)
        remembered = tuple(slot.device for slot in self.slots)
        self.flow.update_settings(replace(self.flow.settings, slot_devices=remembered))
        self.flow.show_stage_select(setup)

    # --- drawing ---------------------------------------------------------------------------

    def slot_color(self, index: int) -> theme.Rgb:
        """Return a slot's colour: its team's in a team match, else its player's."""
        return theme.player_color(self.slots[index].team if self._teams() else index)

    def refresh(self) -> None:
        """Redraw everything from the slots. A slot whose controller was unplugged is
        emptied."""
        for slot in self.slots:
            if slot.device and not self.hub.connected(slot.device):
                slot.clear()
        joined = {slot.device for slot in self.people}
        for device in [each for each in self.focus if each not in joined]:
            del self.focus[device]
        # Stage select's pictures are drawn now, one a tick, so it opens without a pause.
        stage_preview.warm_next(self.window)
        editing = {index: owner for owner, index in self.focus.items()}
        for index in range(MAX_PLAYERS):
            self._refresh_panel(index, editing.get(index, ""))
        self._refresh_ring()
        self._refresh_cursors(editing)
        self._refresh_visits()
        self._refresh_detail()
        if self.chip is not None:
            self.chip.label.text = chip_line(self.setup)
            on_chip = any(
                slot.device and slot.row == CHIP_ROW and not slot.ready for slot in self.slots
            )
            self.chip.focus(on_chip)
        named = self.active_device if len(self.people) > 1 else ""
        template, drop = text.footer_template(
            self._footer_state(), self.setup.training, named, self._teams()
        )
        if template != self._footer_template:
            self.footer(template, drop)
        self._sync_footer()

    def _first_person(self) -> str:
        """Return the device of the first person who has joined ("" if nobody has)."""
        return next((slot.device for slot in self.people), "")

    def _footer_state(self) -> str:
        """Return what the player on the active device is doing (a key of
        ``select_text.FOOTERS``), which decides what the footer explains."""
        device = self.active_device
        slot = self._slot_of(device)
        if slot is None:
            # Back does nothing for a device that is not in while others are.
            return "outside" if self.people else "unjoined"
        if device in self.focus:
            return "cpu" if self.slots[self.focus[device]].cpu else "empty"
        if slot.ready:
            return "ready"
        return "chip" if slot.row == CHIP_ROW else "roster"

    def _refresh_visits(self) -> None:
        """Frame, in each player's colour, the plate of the slot that player has stepped
        onto."""
        ticks = self.flow.menu_ticks
        for index, slot in enumerate(self.slots):
            visited = self.focus.get(slot.device) if slot.device else None
            if visited is None:
                self.visit_frames[index].hide()
            else:
                self.visit_frames[index].show(
                    self.panels[visited].rect, ticks, self.slot_color(index)
                )

    def slot_ramp(self, index: int) -> theme.Ramp:
        """Return the colour ramp a slot's plate and marker are painted in: greys while it
        is empty."""
        if not self.slots[index].taken:
            return theme.EMPTY_RAMP
        return theme.player_ramp(self.slots[index].team if self._teams() else index)

    def _refresh_ring(self) -> None:
        """Put each slot's fighter on its spot at the ring (Random and empty slots have
        none), in the costume it will wear, posing while its player is ready."""
        world = self.world
        for index, slot in enumerate(self.slots):
            world.pads[index] = self.slot_ramp(index) if slot.taken else theme.OPEN_SPOT_RAMP
            tile = self.character_of(slot)
            if not slot.taken or tile == RANDOM:
                world.leave(index)
                continue
            colour = slot.team if self._teams() else index
            stand_in = world.stand(index, tile, self.shown_costume(index), colour)
            if slot.ready or slot.cpu:
                if slot.ready:
                    world.mood(index, Mood.READY)
            elif stand_in.mood is Mood.READY:
                world.mood(index, Mood.IDLE)

    def on_hide_view(self) -> None:
        """Clear the ring for whoever is next (it fills again if the screen comes back)."""
        self.world.clear_ring()

    def _place_bubble(self, panel: PlayerPanel, lines: list[str]) -> None:
        """Show the bubble over an empty spot with ``lines`` in it (none: hide it)."""
        shown = list(lines)
        while shown and not shown[-1]:
            shown.pop()
        if not shown:
            panel.bubble.hide()
            for label in panel.prompt:
                label.text = ""
            return
        height = BUBBLE_PAD * 2 + 5 + len(shown) * BUBBLE_LINE
        width = BUBBLE_WIDTH
        panel.bubble.show(
            ("select-bubble", width, height), lambda: select_art.bubble(width, height)
        )
        bottom = panel.spot[1] + BUBBLE_GAP
        panel.bubble.sprite.position = (panel.spot[0], bottom + height / 2)
        top = bottom + height - BUBBLE_PAD
        for row, label in enumerate(panel.prompt):
            words = lines[row] if row < len(lines) else ""
            label.text = words
            label.move_to(label.x, top - (row + 1) * BUBBLE_LINE)

    def _refresh_panel(self, index: int, visitor: str) -> None:
        """Redraw one slot's plate (and what floats over its spot). ``visitor`` is the
        device of the player who has stepped onto this slot with grab ("" = nobody)."""
        slot, panel = self.slots[index], self.panels[index]
        editing = bool(visitor)
        ramp = self.slot_ramp(index)
        rect = panel.rect
        taken = slot.taken
        ticks = self.flow.menu_ticks
        # An open slot's plate is only its tag bar: nothing to say yet but its number.
        height = rect.height if taken else OPEN_PLATE_HEIGHT
        surface = self.surface
        panel.frame.show(
            ("select-plate", rect.width, height, ramp, slot.ready, taken, surface.name),
            lambda: select_art.podium_plate(rect.width, height, ramp, slot.ready, taken, surface),
        )
        panel.frame.sprite.center_y = rect.top - height / 2
        strip = panel.strip_rect
        teams = self._teams()
        tile = self.character_of(slot)
        settings = self.flow.settings
        self._show_sash(index)
        panel.unknown.visible = taken and tile == RANDOM
        if panel.unknown.visible:
            panel.unknown.color = ramp[0]
            panel.unknown.move_to(panel.spot[0], panel.spot[1] + UNKNOWN_UP)
        if not taken:
            panel.icon.visible = False
            panel.tag.text = f"P{index + 1}  {OPEN_SLOT}"
            panel.tag.move_to(
                strip.left + strip.width // 2 - panel.tag.width // 2, panel.tag.bottom
            )
            panel.name.text = ""
            panel.line1.text = panel.line2.text = panel.options.text = ""
            for swatch in panel.swatches:
                swatch.hide()
            # The next slot to fill lists how to join on each free device, each in that
            # device's own keys; the slots after it are just open.
            first_free = next(place for place, each in enumerate(self.slots) if not each.taken)
            lines: list[str] = []
            if visitor:
                lines = text.add_lines(settings, visitor)
            elif index == first_free:
                people = self.people
                adder = people[0].device if people and not self.setup.training else ""
                lines = text.join_lines(settings, self.free_devices(), adder)
            self._place_bubble(panel, lines)
            for line in panel.prompt:
                line.color = theme.INK
            if lines and lines[0] in (text.JOIN_HEADING, text.ADD_HEADING):
                blink = anim.blink(ticks, JOIN_BLINK)
                panel.prompt[0].color = theme.CRIMSON if blink else theme.INK
            return

        self._place_bubble(panel, [])
        icon = "cpu" if slot.cpu else "controller" if slot.device.startswith("pad") else "keyboard"
        texture = icon_texture(icon, theme.INK)
        panel.icon.visible = texture is not None
        if texture is not None and panel.icon.texture is not texture:
            panel.icon.texture = texture
        if slot.cpu:
            panel.tag.text = f"P{index + 1}  CPU {slot.cpu}"
        else:
            panel.tag.text = f"P{index + 1}  {text.device_name(slot.device)}"
        panel.tag.move_to(strip.left + 20, panel.tag.bottom)
        panel.name.text = "RANDOM" if tile == RANDOM else self.entries[tile].name.upper()
        self._show_swatches(index)

        team_text = f"{TEAM_NAMES[slot.team].upper()} TEAM"
        # The team's name in its colour, in a shade that reads on the plate.
        team_colour = theme.shade_on(ramp, surface)
        panel.options.text = panel.line1.text = ""
        if slot.cpu:
            level = f"LEVEL {slot.cpu}"
            panel.line1.text = f"{ARROW_UP}{ARROW_DOWN} {level}" if editing else level
            panel.line1.color = surface.warning if editing else surface.text
            panel.line2.color = surface.text_muted
            if not editing and teams:
                panel.line2.text = team_text
                panel.line2.color = team_colour
            elif not editing:
                # How to get back to it, in the keys of whoever set it up last.
                owner = slot.owner if self._slot_of(slot.owner) else self._first_person()
                panel.line2.text = text.panel_line(text.CPU_IDLE_LINE, settings, owner)
            elif teams:
                # A CPU's hints are in the keys of the player setting it up.
                line = text.CPU_TEAM_LINE.replace("{team}", team_text)
                panel.line2.text = text.panel_line(line, settings, visitor)
                panel.line2.color = team_colour
            else:
                panel.line2.text = text.panel_line(text.CPU_EDIT_LINE, settings, visitor)
            return
        # A person's hints are in that person's own keys, whoever acted last.
        device = slot.device
        panel.line2.color = surface.text_muted
        if slot.ready:
            panel.line2.text = text.panel_line(text.CANCEL_LINE, settings, device)
        elif device in self.focus:
            panel.line2.text = text.OWNER_WAITS
        else:
            panel.options.text = text.options_line(
                settings, device, team_text if teams else "", self.setup.training
            )
            panel.options.color = team_colour if teams else surface.text
            panel.line2.text = text.panel_line(text.READY_LINE, settings, device)

    def device_name(self, device: str) -> str:
        """Return a device's name as a panel's strip shows it."""
        return text.device_name(device)

    def _show_sash(self, index: int) -> None:
        """Lay the READY stamp across a ready player's spot; it swings in from the left."""
        slot, panel = self.slots[index], self.panels[index]
        if not slot.ready:
            panel.ready_tick = None
            panel.sash.hide()
            panel.sash_text.text = ""
            return
        ticks = self.flow.menu_ticks
        if panel.ready_tick is None:
            panel.ready_tick = ticks
        rect = panel.sash_rect
        panel.sash.show(("select-sash", *STAMP), lambda: select_art.sash(*STAMP))
        slide = anim.slide(ticks, panel.ready_tick, SASH_TICKS, -SASH_SLIDE, 0, anim.ease_out_back)
        panel.sash.sprite.center_x = rect.left + rect.width / 2 + slide
        panel.sash_text.text = "READY!"
        face = font.face(TextSize.TITLE)
        bottom = rect.bottom + (rect.height - face.cap_height) // 2 - face.descent
        panel.sash_text.move_to(rect.left + rect.width // 2 + 2 + slide, bottom)

    def _show_swatches(self, index: int) -> None:
        slot, panel = self.slots[index], self.panels[index]
        tile = self.character_of(slot)
        bank = None if tile == RANDOM else self._bank(tile)
        if bank is None or self._teams():
            for swatch in panel.swatches:
                swatch.hide()
            return
        colors = self._swatch_colors(tile, bank)
        taken = self._taken_costumes(index)
        for costume, swatch in enumerate(panel.swatches):
            if costume >= len(colors):
                swatch.hide()
                continue
            color = colors[costume]
            chosen = costume == slot.costume
            used = costume in taken
            swatch.show(
                ("swatch", SWATCH, color, chosen, used),
                lambda color=color, chosen=chosen, used=used: kit_art.swatch(
                    SWATCH, theme.MIST if used else color, chosen
                ),
            )

    def _swatch_colors(self, tile: str, bank: SpriteBank) -> list[theme.Rgb]:
        """Return a character's swatch colours (worked out once from its hero picture)."""
        if tile not in self._swatches:
            self._swatches[tile] = roster_model.costume_colors(bank.sprite_set)
        return self._swatches[tile]

    def _refresh_cursors(self, editing: dict[int, str]) -> None:
        """Put a frame in each player's colour on the tile their cursor is on (a CPU's shows
        while it is being set up). Cursors on the same tile nest."""
        on_tile: dict[int, int] = {}
        lit_tiles: dict[int, theme.Ramp] = {}
        for index, slot in enumerate(self.slots):
            cursor, tag = self.cursors[index], self.cursor_tags[index]
            shown = bool(slot.device) or (index in editing and slot.cpu > 0)
            if not shown:
                cursor.hide()
                tag.text = ""
                continue
            tile = slot.character % len(self.tiles)
            order = on_tile.get(tile, 0)
            on_tile[tile] = order + 1
            rect = self.tile_rects[tile].inset(-(1 + 2 * order))
            color = self.slot_color(index)
            active = not slot.ready and (index in editing or slot.device not in self.focus)
            cursor.sprite.center_x = rect.left + rect.width / 2
            cursor.sprite.center_y = rect.bottom + rect.height / 2
            if tile not in lit_tiles:
                lit_tiles[tile] = self.slot_ramp(index)
            cursor.show(
                ("select-cursor", rect.width, rect.height, color, active),
                lambda rect=rect, color=color, active=active: kit_art.focus_frame(
                    rect.width, rect.height, color if active else theme.DUST, theme.SMALL_CORNER
                ),
            )
            tag.text = "CPU" if slot.cpu else f"P{index + 1}"
            tag.color = color
            tag.move_to(self.tile_rects[tile].left + order * 16, self.tile_rects[tile].top + 2)
        for tile, back in enumerate(self.tile_backs):
            rect, ramp = self.tile_rects[tile], lit_tiles.get(tile)
            back.show(
                ("select-tile", rect.width, rect.height, ramp),
                lambda rect=rect, ramp=ramp: select_art.roster_tile(rect.width, rect.height, ramp),
            )

    def _refresh_detail(self) -> None:
        slot = self.slots[self.detail_slot]
        if not slot.taken:
            slot = next((each for each in self.slots if each.taken), slot)
        tile = self.character_of(slot)
        entry = RANDOM_ENTRY if tile == RANDOM else self.entries[tile]
        ramp = self.slot_ramp(next(i for i, each in enumerate(self.slots) if each is slot))
        self.detail_accent.show(
            ("select-accent", 4, 14, ramp), lambda: select_art.accent_bar(4, 14, ramp)
        )
        self.detail_name.text = entry.name.upper()
        self.detail_kind.text = entry.archetype
        self.detail_kind.move_to(
            self.detail_name.left + self.detail_name.width + 8, self.detail_kind.bottom
        )
        room = DETAIL.width - 2 * theme.PAD
        lines = font.wrap(entry.blurb, room, TextSize.TEXT)
        for label, words in zip(self.detail_blurb, [*lines, "", ""], strict=False):
            label.text = font.fit(words, room, TextSize.TEXT)
        surface = self.surface
        for stat in STAT_NAMES:
            known = stat in entry.stats
            self.gauges[stat].value = entry.stats.get(stat, 0.0)
            self.gauge_labels[stat].color = surface.text_muted if known else surface.text_dim


assert all(x - PLATE_WIDTH // 2 >= 0 and x + PLATE_WIDTH // 2 <= NATIVE_W for x, _ in SPOTS)
assert all(y > PLATE_BOTTOM + PLATE_HEIGHT for _, y in SPOTS), "plates under the spots"
