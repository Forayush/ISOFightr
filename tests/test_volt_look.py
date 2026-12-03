"""How Volt's static meter shows and sounds (decision D-083, M25 group 3): bolts on its HUD
card, a crackle in the warm tint at a full meter, and a sound as the meter fills. Pure: no
display (the card's bolts are checked in ``test_volt_gl.py``)."""

import re
from pathlib import Path

from helpers import place
from isofightr.audio.cues import STATIC_FULL, MatchSounds, required_sounds
from isofightr.data.character_loader import load_character
from isofightr.data.stage_loader import load_stage
from isofightr.render.fighter_look import (
    STATIC_CRACKLE_FRAMES,
    STATIC_CRACKLE_PERIOD,
    fighter_look,
)
from isofightr.sim.input_frame import Dir8, InputFrame
from isofightr.sim.match import Match, MatchRules
from isofightr.ui import hud_art
from isofightr.ui.theme import rgb

VOLT = load_character("volt")
ROOK = load_character("rook")
PALETTE_TEXT = Path("art_src/palettes/resurrect64.toml").read_text(encoding="utf-8")
RESURRECT = {rgb(code) for code in re.findall(r'"([0-9a-f]{6})"', PALETTE_TEXT)}


def duel() -> Match:
    match = Match.create(
        load_stage("training_grid"), [VOLT, ROOK], seed=1, rules=MatchRules(stocks=None)
    )
    place(match, match.fighters[0], 3.0, 6.0, facing=Dir8.SE)
    place(match, match.fighters[1], 7.0, 6.0, facing=Dir8.NW)
    return match


def test_a_bolt_is_lit_in_yellow_and_empty_in_grey_from_the_palette() -> None:
    for lit in (True, False):
        pip = hud_art.static_pip(lit)
        assert pip.size == hud_art.STATIC_PIP
        colours = {pixel[:3] for pixel in pip.getdata() if pixel[3] == 255}
        assert colours <= RESURRECT
        assert (set(hud_art.STATIC_LIT) <= colours) is lit
        assert (colours == {hud_art.STATIC_EMPTY}) is not lit


def test_a_full_meter_crackles_in_the_warm_tint_unless_flashing_is_reduced() -> None:
    match = duel()
    volt = match.fighters[0]
    on = STATIC_CRACKLE_PERIOD * 4
    off = on + STATIC_CRACKLE_FRAMES
    volt.static_charge = 2
    assert not fighter_look(volt, on).glow, "only a full meter"
    volt.static_charge = 3
    assert fighter_look(volt, on).glow
    assert not fighter_look(volt, off).glow, "a flicker, not a steady tint"
    assert not fighter_look(volt, on, reduce_flashing=True).glow


def test_the_meter_crackles_once_as_it_fills() -> None:
    match = duel()
    volt = match.fighters[0]
    sounds = MatchSounds()
    heard = []
    for charge in (0, 1, 2, 3, 3, 3, 0, 3):
        volt.static_charge = charge
        match.tick([InputFrame(), InputFrame()])
        heard += [cue.name for cue in sounds.observe(match) if cue.name == STATIC_FULL]
    assert heard == [STATIC_FULL, STATIC_FULL], "on filling, and again after spending it"
    assert STATIC_FULL in required_sounds()
