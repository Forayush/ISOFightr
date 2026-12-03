"""How Ripple's water looks and sounds (decision D-084): projectile styles, the puddle decal,
splashes while wading, and the sounds of a puddle forming and erupting. Presentation only.

Plan notes "09 - Art Direction" (VFX) and "14 - Audio".
"""

from helpers import hold, neutral
from isofightr.audio.cues import FIELD_ERUPTS, FIELD_FORMS, MatchSounds, required_sounds
from isofightr.render import projectile_art
from isofightr.render.effects import WADE_RAMP, BattleEffects
from isofightr.render.ground_items import ProjectileLooks, projectile_items
from isofightr.render.splash_art import DRAWN, THEMES
from isofightr.sim.input_frame import Button, Dir8, InputFrame
from test_ripple import DOWN_SPECIAL, duel, lay_pool, stand_in


def test_every_ripple_projectile_has_a_style() -> None:
    for move in ("nspecial", "sspecial", "dspecial"):
        assert projectile_art.style_of("ripple", move) is not None, move
    assert projectile_art.field_style_of("ripple", "sspecial") is projectile_art.PUDDLE


def test_every_style_frame_draws_something() -> None:
    for style in (projectile_art.JET, projectile_art.BUBBLE, projectile_art.GEYSER):
        for frame in range(style.frames):
            for heading in range(projectile_art.HEADINGS if style.headed else 1):
                image = projectile_art.build(style, heading, frame, 0, 0)
                assert image.getbbox() is not None, (style.name, heading, frame)
    puddle = projectile_art.PUDDLE
    for frame in range(puddle.frames):
        image = projectile_art.build(puddle, 0, frame, 0, 2)
        assert image.size == (puddle.size, puddle.height)


def test_a_puddle_is_a_decal_lying_on_the_ground() -> None:
    match, _, _ = duel(gap=7.5)
    pool = lay_pool(match)
    looks = ProjectileLooks()
    looks.learn([fighter.character for fighter in match.fighters])
    items = projectile_items(match.stage, match.projectiles, looks, {0: 0, 1: 1})
    decals = [item for item in items if item.key[:2] == ("decal", "puddle")]
    assert len(decals) == 1
    assert decals[0].on_ground
    assert (decals[0].x, decals[0].y) == (pool.pos.x, pool.pos.y)


def test_an_opponent_wading_through_a_puddle_splashes_water() -> None:
    match, _, rook = duel(gap=7.5)
    pool = lay_pool(match)
    stand_in(match, rook, pool)
    effects = BattleEffects()
    walk = hold(Dir8.NW, frames=1)[0]
    splashed = slowed = False
    for _ in range(30):
        match.tick([InputFrame(), walk])
        effects.consume(match.events)
        effects.observe(match.fighters, match.stage)
        slowed |= rook.speed_scale < 1.0
        splashed |= any(puff.ramp == WADE_RAMP for puff in effects.puffs)
    assert slowed
    assert splashed


def test_a_puddle_plops_as_it_forms_and_roars_as_it_erupts() -> None:
    match, _, _ = duel(gap=7.5)
    sounds = MatchSounds()
    heard: list[str] = []

    def tick(frames: list[InputFrame]) -> None:
        for frame in frames:
            match.tick([frame, InputFrame()])
            heard.extend(cue.name for cue in sounds.observe(match))

    tick(hold(Dir8.SE, buttons=Button.SPECIAL, frames=1) + neutral(60))
    assert heard.count(FIELD_FORMS) == 1
    assert FIELD_ERUPTS not in heard
    tick(DOWN_SPECIAL + neutral(40))
    assert heard.count(FIELD_ERUPTS) == 1


def test_a_puddle_that_dries_up_makes_no_sound() -> None:
    match, _, _ = duel(gap=7.5)
    sounds = MatchSounds()
    lay_pool(match)
    sounds.observe(match)
    heard: list[str] = []
    for _ in range(420):
        match.tick([InputFrame(), InputFrame()])
        heard.extend(cue.name for cue in sounds.observe(match))
    assert FIELD_ERUPTS not in heard


def test_water_has_its_own_splash_and_sounds() -> None:
    assert "water" in THEMES and "water" in DRAWN
    assert {FIELD_FORMS, FIELD_ERUPTS} <= required_sounds()
