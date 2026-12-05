"""How Tussle's stances show and sound (decision D-087, M29 group 3): the stance's own
animations, its hit theme, a mark on the HUD card, a sound and dust on a switch, and the
Pebble Punt stone. Pure: no display (the card's marks are checked in ``test_tussle_gl.py``)."""

import re
from pathlib import Path

from helpers import hold, neutral, place, run
from isofightr.audio.cues import STANCE_SWITCH, MatchSounds, required_sounds
from isofightr.data.sprite_sheet import load_sprite_set
from isofightr.render.anim_select import select_anim, stance_variant
from isofightr.render.crouch_motion import CrouchMotion, crouch_choice
from isofightr.render.effects import CHARACTER_FAMILIES, BattleEffects
from isofightr.render.hit_splash import fighter_theme, match_themes
from isofightr.render.projectile_art import PEBBLE_STYLE, STYLES, build
from isofightr.sim.fighter import StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, Button
from isofightr.sim.states.interrupts import start_move
from isofightr.ui import hud_art
from isofightr.ui.theme import rgb
from test_stances import DOWN_SPECIAL, ROOK, SPAR, TAIL, TUSSLE, Y, duel, sit_back

PALETTE_TEXT = Path("art_src/palettes/resurrect64.toml").read_text(encoding="utf-8")
RESURRECT = {rgb(code) for code in re.findall(r'"([0-9a-f]{6})"', PALETTE_TEXT)}
SPRITES = load_sprite_set("tussle")
assert SPRITES is not None
ANIMS = SPRITES.anims


# --- animations -----------------------------------------------------------------------------


def test_out_of_its_default_stance_it_shows_the_stances_own_animations() -> None:
    match, tussle, _ = duel()
    assert select_anim(tussle, ANIMS).anim == "idle"
    sit_back(match, tussle)
    assert select_anim(tussle, ANIMS).anim == "idle_tail"
    start_move(match, tussle, "jab_tail")
    assert select_anim(tussle, ANIMS).anim == "jab_tail", "a move is its own animation"
    tussle.state = StateId.JUMP
    assert select_anim(tussle, ANIMS).anim == "jump", "nothing drawn for the stance: the same"


def test_a_stance_variant_needs_a_stance_and_a_drawing() -> None:
    _match, tussle, rook = duel()
    assert stance_variant(tussle, "walk", ANIMS) == "walk"
    tussle.stance = TAIL
    assert stance_variant(tussle, "walk", ANIMS) == "walk_tail"
    assert stance_variant(tussle, "taunt", ANIMS) == "taunt"
    assert stance_variant(rook, "walk", ANIMS) == "walk", "a character without stances"


def test_it_crouches_and_rises_with_the_tail_stances_own_animations() -> None:
    match, tussle, _ = duel()
    sit_back(match, tussle)
    motion = CrouchMotion()
    shown = []
    for frame in [*hold(vertical=VERTICAL_DOWN, frames=12), *neutral(6)]:
        match.tick([frame, neutral(1)[0]])
        motion.step(match.fighters)
        choice = crouch_choice(tussle, motion.track(0), ANIMS)
        shown.append(None if choice is None else choice.anim)
    assert shown[0:3] == ["crouch_enter_tail"] * 3 and shown[3] == "crouch_tail"
    assert shown[12:15] == ["crouch_exit_tail"] * 3
    assert "crouch" not in shown and "crouch_enter" not in shown


# --- hits -----------------------------------------------------------------------------------


def test_its_hits_look_like_its_stance() -> None:
    match, tussle, _ = duel()
    assert fighter_theme(tussle) == "wind"
    sit_back(match, tussle)
    assert fighter_theme(tussle) == "earth"
    themes = match_themes([TUSSLE, ROOK])
    assert "wind" in themes and "earth" in themes, "both stances' pictures are warmed"


def test_a_tail_kick_splashes_in_earth() -> None:
    match, tussle, _ = duel(gap=1.6)
    sit_back(match, tussle)
    effects = BattleEffects()
    start_move(match, tussle, "ftilt_tail")
    for _ in range(20):
        match.tick([neutral(1)[0], neutral(1)[0]])
        effects.consume(match.events)
        effects.observe(match.fighters, match.stage, match.frame)
    assert effects.splashes.splashes, "the kick landed"
    assert {splash.theme for splash in effects.splashes.splashes} == {"earth"}


# --- the card, the sound, the dust ------------------------------------------------------------


def test_a_stance_mark_is_from_the_palette_and_shows_which_stance() -> None:
    marks = {}
    for name in ("spar", "tail", "something_else"):
        for lit in (True, False):
            mark = hud_art.stance_mark(name, lit)
            assert mark.size == hud_art.STANCE_MARK
            colours = {pixel[:3] for pixel in mark.getdata() if pixel[3] == 255}
            assert colours <= RESURRECT
            assert (colours == {hud_art.STANCE_EMPTY}) is not lit
            marks[name, lit] = mark.tobytes()
    assert len({marks[name, True] for name in ("spar", "tail", "something_else")}) == 3
    assert hud_art.STANCE_MARKS.keys() == {stance.name for stance in TUSSLE.stances}


def test_a_switch_sounds_once_each_way_and_a_knockout_is_silent() -> None:
    assert STANCE_SWITCH in required_sounds()
    match, tussle, _ = duel(gap=6.0)
    sounds = MatchSounds()
    heard = []

    def play(frames: list) -> None:
        for frame in frames:
            match.tick([frame, neutral(1)[0]])
            heard.extend(cue.name for cue in sounds.observe(match))

    play(DOWN_SPECIAL + neutral(30))
    assert tussle.stance == TAIL and heard.count(STANCE_SWITCH) == 1
    play(DOWN_SPECIAL + neutral(30))
    assert tussle.stance == SPAR and heard.count(STANCE_SWITCH) == 2
    play(DOWN_SPECIAL + neutral(30))
    place(match, tussle, -30.0, Y, z=-30.0)  # far past the bottom blast zone
    play(neutral(200))
    assert tussle.stance == SPAR and heard.count(STANCE_SWITCH) == 3, "not the KO's reset"


def test_a_switch_on_the_ground_throws_dust_and_in_the_air_a_burst() -> None:
    assert CHARACTER_FAMILIES["tussle"] == "stone"
    match, tussle, _ = duel(gap=6.0)
    effects = BattleEffects()
    effects.observe(match.fighters, match.stage, match.frame)
    rings = len(effects.rings)
    for frame in DOWN_SPECIAL + neutral(30):
        match.tick([frame, neutral(1)[0]])
        effects.observe(match.fighters, match.stage, match.frame)
    assert tussle.stance == TAIL and len(effects.rings) == rings + 1
    run(match, hold(buttons=Button.JUMP, frames=1) + neutral(8))
    effects.observe(match.fighters, match.stage, match.frame)
    assert not tussle.grounded
    for frame in DOWN_SPECIAL + neutral(8):
        match.tick([frame, neutral(1)[0]])
        effects.observe(match.fighters, match.stage, match.frame)
        if tussle.stance == SPAR:
            break
    assert tussle.stance == SPAR and not tussle.grounded
    assert any(fx.kind == "burst_fade" and fx.family == "stone" for fx in effects.fx)
    assert len(effects.rings) == rings + 1, "no ring in the air"


def test_pebble_punt_is_a_tumbling_stone_from_the_palette() -> None:
    assert STYLES["tussle", "nspecial"] is PEBBLE_STYLE
    frames = [build(PEBBLE_STYLE, 0, frame, 0, 0) for frame in range(PEBBLE_STYLE.frames)]
    assert len({image.tobytes() for image in frames}) == PEBBLE_STYLE.frames, "it tumbles"
    for image in frames:
        assert image.size == (PEBBLE_STYLE.size, PEBBLE_STYLE.size)
        colours = {pixel[:3] for pixel in image.getdata() if pixel[3] == 255}
        assert colours <= RESURRECT
