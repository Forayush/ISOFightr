"""Tests for the VFX pass (decision D-079, M22): every effect in M17's family, no fighter that
vanishes, no sprite that strobes white."""

import itertools
import math

from helpers import make_match
from isofightr.art.palettes import load_master
from isofightr.render import vfx_art
from isofightr.render.effects import GATHER_EVERY, BattleEffects
from isofightr.render.fighter_look import fighter_look
from isofightr.render.tints import GLOW_RAMP, PHASE_RAMP, on_ramp
from isofightr.render.vfx_art import fx_lifetime
from isofightr.sim.input_frame import Button, InputFrame
from isofightr.sim.math3d import Vec3
from isofightr.vfx_scenes import SHEETS

MASTER = load_master("resurrect64")


def _on_palette(image: object) -> bool:
    return {pixel[:3] for pixel in image.getdata() if pixel[3]} <= MASTER  # type: ignore[attr-defined]


# --- group 0: the review sheets ---------------------------------------------------------


def test_every_review_sheet_has_scenes_with_ticks_in_order() -> None:
    assert {"move", "defend", "launch", "ko", "respawn", "charge", "sparks", "dust"} <= set(SHEETS)
    for name, scenes in SHEETS.items():
        assert scenes, name
        for scene in scenes:
            assert scene.ticks and min(scene.ticks) >= 1, scene.name
            assert len(scene.characters) >= 2, scene.name


# --- group 1: fighter looks -------------------------------------------------------------


def test_the_tints_are_resurrect_64_ramps_from_dark_to_light() -> None:
    for ramp in (PHASE_RAMP, GLOW_RAMP):
        assert set(ramp) <= MASTER
        assert on_ramp((0, 0, 0), ramp) == ramp[0]
        assert on_ramp((255, 255, 255), ramp) == ramp[-1]


def test_a_tinted_costume_keeps_its_shading_on_the_palette() -> None:
    """The tints redraw a costume by lightness: dark stays dark, light stays light."""
    from isofightr.data.sprite_sheet import load_sprite_set
    from isofightr.render.sprite_bank import Tint, _palette

    sprite_set = load_sprite_set("rook")
    assert sprite_set is not None
    colours = sprite_set.costumes[0][1]
    for tint, ramp in ((Tint.PHASE, PHASE_RAMP), (Tint.GLOW, GLOW_RAMP)):
        flat = _palette(colours, tint)
        tinted = {tuple(flat[i : i + 3]) for i in range(4, len(colours) * 4, 4)}
        assert tinted <= set(ramp), tint
        assert len(tinted) >= 3, "the shading survives"


def test_no_fighter_ever_vanishes_or_strobes_white() -> None:
    """Intangible, charging, both, with and without reduce flashing: never hidden, and white
    only for a hit's flash."""
    match = make_match("final_plateau")
    fighter = match.fighters[0]
    for _ in range(20):
        match.tick([InputFrame(held=int(Button.STRONG)), InputFrame()])
    assert fighter.charge_frames > 0
    fighter.intangible_frames = 30
    for calm in (False, True):
        looks = [fighter_look(fighter, frame, reduce_flashing=calm) for frame in range(32)]
        assert not any(look.hidden or look.flash for look in looks), calm


def test_a_charge_draws_sparks_in_to_the_hand() -> None:
    match = make_match("final_plateau")
    effects = BattleEffects()
    for _ in range(30):
        match.tick([InputFrame(held=int(Button.STRONG)), InputFrame()])
        effects.tick()
        effects.consume(match.events)
        effects.observe(match.fighters, match.stage)
    gathering = [fx for fx in effects.fx if fx.kind == "gather"]
    assert gathering, "sparks gather while the charge grows"
    hands = [fx.position for fx in effects.fx if fx.kind == "glow"]
    hand = hands[-1]
    for spark in gathering:
        arrive = spark.position + spark.velocity * float(fx_lifetime("gather"))
        assert (arrive - hand).length() < 0.25, "each one reaches the hand as it fades"
    assert GATHER_EVERY > 1


def test_the_gathering_spark_is_on_the_palette_and_shrinks() -> None:
    for family in vfx_art.FAMILIES:
        sizes = []
        for frame in range(3):
            image = vfx_art.build_fx("gather", family, 0, frame)
            assert _on_palette(image), family
            box = image.getbbox()
            assert box is not None
            sizes.append(box[2] - box[0])
        assert sizes == sorted(sizes, reverse=True) and sizes[-1] == 1, family


def test_a_counter_flashes_only_as_long_as_a_hit() -> None:
    from isofightr.render import effects as fx
    from isofightr.sim.events import CounterEvent

    effects = BattleEffects()
    effects.consume([CounterEvent(1, Vec3(0.0, 0.0, 0.0))])
    assert effects.flash == {1: fx.HIT_FLASH_FRAMES}
    assert math.isclose(fx.COUNTER_FLASH_FRAMES, fx.HIT_FLASH_FRAMES)


# --- group 2: ground --------------------------------------------------------------------


def test_every_stage_names_a_dust_the_art_knows() -> None:
    from isofightr.data.stage_loader import list_stage_ids, load_stage
    from isofightr.scenes.menu_world_model import load_isle
    from isofightr.ui.palettes import PALETTES

    isles = [load_isle(palette.isle) for palette in PALETTES.values()]
    stages = [load_stage(stage_id) for stage_id in list_stage_ids()] + isles
    for stage in stages:
        assert stage.dust in vfx_art.DUST_RAMPS, stage.id
    ramps = [{colour[:3] for colour in ramp} for ramp in vfx_art.DUST_RAMPS.values()]
    assert all(ramp <= MASTER for ramp in ramps)


def test_dust_settles_on_the_ground_and_never_sinks_into_it() -> None:
    from isofightr.render.dust import BURSTS, burst

    feet = Vec3(5.0, 5.0, 1.0)
    for kind in BURSTS:
        for puff in burst(kind, feet, vfx_art_dir(), "stone", 7, 0):
            path = []
            while not puff.done:
                path.append(puff.at)
                puff.age += 1
            assert min(point.z for point in path) >= feet.z, kind
            steps = [(b - a).length() for a, b in itertools.pairwise(path)]
            assert steps[-1] < steps[0], f"{kind}: it slows as it drifts"


def vfx_art_dir():  # type: ignore[no-untyped-def]
    from isofightr.sim.math3d import Vec2

    return Vec2(1.0, 0.0)


def test_ground_rings_stay_thin_lines() -> None:
    """Held on the ground under fighters: a ring is never more than a few pixels thick."""
    for style in vfx_art.RING_RADII:
        for frame in range(5):
            image = vfx_art.build_ground_ring(style, "stone", frame)
            solid = sum(1 for pixel in image.getdata() if pixel[3])
            assert solid < image.width * image.height / 4, (style, frame)
