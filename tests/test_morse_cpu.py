"""How the CPU knows command grabs (decision D-085): Morse's Iron Hug and Haul Out are
recorded as grabs on the ground (grab spheres, the command throw's damage, through shields),
never in the air; and a CPU sees one coming as a grab, not a hit to shield. The CPU only reads
the match.

Plan notes "15 - CPU AI" and "21 - CPU AI Blueprint for New Characters".
"""

from isofightr.ai.controller import CpuController
from isofightr.ai.knowledge import ROLE_ARMOR, knowledge_for
from isofightr.ai.view import observe
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.combat.grab import throw_def
from isofightr.sim.input_frame import NEUTRAL_INPUT
from isofightr.sim.states.interrupts import start_move
from test_morse import MORSE, duel

GRID = load_stage("training_grid")


def test_command_grabs_are_recorded_as_grabs_on_the_ground() -> None:
    knowledge = knowledge_for(MORSE)
    for move_id in ("dspecial", "sspecial"):
        action = knowledge.ground_by_move[move_id]
        assert action.grab, move_id
        assert any(s.grab for f in action.hit_frames for s in f.spheres), move_id
        assert action.damage == throw_def(MORSE, f"{move_id}_throw").damage
        assert action.knockback_100 > 0.0
        air = knowledge.air_by_move.get(move_id)
        if air is not None:
            assert not air.grab, f"in the air {move_id} takes nobody"
            assert not any(s.grab for f in air.hit_frames for s in f.spheres)


def test_iron_hug_is_worth_its_throw_more_than_a_plain_grab() -> None:
    knowledge = knowledge_for(MORSE)
    grab = next(a for a in knowledge.actions if a.name == "grab")
    hug = knowledge.ground_by_move["dspecial"]
    assert hug.knockback_100 > grab.knockback_100, "the suplex is its KO throw"


def test_no_one_else_has_a_grab_that_is_a_move() -> None:
    for character_id in list_character_ids():
        if character_id == "morse":
            continue
        knowledge = knowledge_for(load_character(character_id))
        grabs = [a.name for a in knowledge.actions if a.grab]
        assert all(name.endswith("grab") for name in grabs), (character_id, grabs)


def test_a_cpu_sees_iron_hug_coming_as_a_grab_to_dodge_not_a_hit_to_shield() -> None:
    match, morse, _ = duel()
    cpu = CpuController(1, 9, 3, GRID)
    cpu.think(match, observe(match))
    start_move(match, morse, "dspecial")
    match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    world = observe(match)
    threat = cpu._threat(world, world.fighters[1], 0)
    assert threat is not None and threat.grab


def test_the_cpu_knows_iron_hugs_strike_only_reaches_the_air() -> None:
    """D-086: a hitbox's ``hits`` is recorded, so the ground hug's air-only strike is no hit
    for a grounded fighter (it read as one, and a CPU shielded the grab)."""
    hug = knowledge_for(MORSE).ground_by_move["dspecial"]
    spheres = [s for f in hug.hit_frames for s in f.spheres]
    strikes = [s for s in spheres if not s.grab]
    assert strikes and all(s.air and not s.ground for s in strikes)
    assert all(s.reaches(True) and not s.reaches(False) for s in spheres if s.grab)


def test_only_a_move_armored_from_its_first_frame_counts_as_armored() -> None:
    """D-086: a poke cannot stop Iron Hug starting; Bramble's smashes are open in the windup."""
    assert ROLE_ARMOR in knowledge_for(MORSE).ground_by_move["dspecial"].roles
    bramble = knowledge_for(load_character("bramble"))
    assert ROLE_ARMOR not in bramble.ground_by_move["fsmash"].roles
