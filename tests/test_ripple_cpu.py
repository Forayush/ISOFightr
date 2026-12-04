"""How the CPU deals with fields (decision D-084): Ripple's CPU erupts a puddle with a target
standing in it, any CPU keeps out of an opponent's puddles, and its prediction knows a target
in a puddle is slow. The CPU only reads the match.

Plan notes "15 - CPU AI" and "21 - CPU AI Blueprint for New Characters".
"""

from dataclasses import replace

import pytest

from helpers import place
from isofightr.ai.controller import CpuController
from isofightr.ai.crowd import puddles
from isofightr.ai.view import observe
from isofightr.data.character_loader import load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.fighter import StateId
from isofightr.sim.input_frame import NEUTRAL_INPUT, Dir8
from isofightr.sim.match import Match, MatchRules
from test_ripple import RIPPLE, ROOK, duel, lay_pool, stand_in

GRID = load_stage("training_grid")


def test_the_cpu_sees_a_puddle_as_a_field_and_a_bubble_as_none() -> None:
    match, _, _ = duel(gap=7.5)
    from helpers import hold, neutral, run
    from isofightr.sim.input_frame import Button

    run(match, hold(Dir8.SE, buttons=Button.SPECIAL, frames=1) + neutral(20))
    flying = [p for p in observe(match).projectiles if p.owner == 0]
    assert flying and all(p.field == 0.0 for p in flying), "in flight it lays nothing"
    pool = lay_pool(match)
    seen = [p for p in observe(match).projectiles if p.owner == 0]
    assert any(p.field == pool.hitbox.field.radius for p in seen)


def test_only_an_opponents_puddle_is_a_place_to_keep_out_of() -> None:
    match, _, _ = duel(gap=7.5)
    lay_pool(match)
    world = observe(match)
    ripple, rook = world.fighters
    assert puddles(world.projectiles, ripple) == [], "its own puddles are home"
    assert len(puddles(world.projectiles, rook)) == 1
    teamed = replace(rook, team=0)
    world_team = replace(world, projectiles=tuple(replace(p, team=0) for p in world.projectiles))
    assert puddles(world_team.projectiles, teamed) == [], "nor a teammate's"


def test_a_target_in_a_puddle_is_predicted_slower() -> None:
    match, _, rook = duel(gap=7.5)
    pool = lay_pool(match)
    stand_in(match, rook, pool)
    match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    wet = observe(match).fighters[1]
    assert wet.speed_scale < 1.0
    dry = replace(wet, speed_scale=1.0)
    from isofightr.ai.knowledge import knowledge_for
    from isofightr.ai.predict import track

    known = knowledge_for(ROOK)
    slow = track(match.stage, wet, ROOK, known, 30)
    fast = track(match.stage, dry, ROOK, known, 30)
    assert slow.at(30)[1] < fast.at(30)[1]


@pytest.mark.parametrize("level", [9, 5])
def test_ripples_cpu_erupts_a_puddle_its_target_stands_in(level: int) -> None:
    match, ripple, rook = duel(gap=7.5)
    pool = lay_pool(match)
    stand_in(match, rook, pool)
    rook.damage = 80.0
    cpu = CpuController(0, level, 3, GRID)
    for _ in range(40):
        frame = cpu.think(match, observe(match))
        match.tick([frame, NEUTRAL_INPUT])
        if ripple.state is StateId.ATTACK and ripple.move_id == "dspecial":
            break
    assert ripple.move_id == "dspecial", cpu.plan


def test_ripples_cpu_lays_a_puddle_in_front_of_a_target_out_of_reach() -> None:
    """Before D-086 Ripple's CPU threw Tide Pool point blank as a 3% poke and hardly ever
    made a puddle: now it lays one, from range, where the target has to cross it."""
    match, ripple, rook = duel(gap=6.5)
    cpu = CpuController(0, 9, 3, GRID)
    for _ in range(60):
        frame = cpu.think(match, observe(match))
        match.tick([frame, NEUTRAL_INPUT])
        if ripple.state is StateId.ATTACK and ripple.move_id == "sspecial":
            break
    assert ripple.move_id == "sspecial", cpu.plan
    for _ in range(80):
        match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    pools = [p for p in observe(match).projectiles if p.owner == 0 and p.field > 0.0]
    assert pools, "the bubble became a puddle"
    assert (pools[0].pos.xy - rook.pos.xy).length() <= pools[0].field + 2.0


def test_ripples_cpu_never_throws_tide_pool_point_blank() -> None:
    match, ripple, _ = duel(gap=1.2)
    cpu = CpuController(0, 9, 3, GRID)
    for _ in range(120):
        frame = cpu.think(match, observe(match))
        match.tick([frame, NEUTRAL_INPUT])
        assert not (ripple.state is StateId.ATTACK and ripple.move_id == "sspecial"), cpu.plan


def test_a_puddle_is_never_a_hit_to_shield() -> None:
    match, _, _ = duel(gap=7.5)
    pool = lay_pool(match)
    # A CPU Rook put in the puddle, Ripple far away and doing nothing.
    place(match, match.fighters[0], pool.pos.x - 6.0, pool.pos.y, facing=Dir8.SE)
    stand_in(match, match.fighters[1], pool)
    cpu = CpuController(1, 9, 3, GRID)
    for _ in range(20):
        frame = cpu.think(match, observe(match))
        assert cpu.plan is None or cpu.plan.kind != "defend", "nothing is coming"
        match.tick([NEUTRAL_INPUT, frame])


def test_a_goal_in_an_opponents_puddle_moves_out_of_it() -> None:
    match, _, _ = duel(gap=7.5)
    pool = lay_pool(match)
    world = observe(match)
    rook = world.fighters[1]
    cpu = CpuController(1, 9, 3, GRID)
    cpu.think(match, world)
    zones = puddles(world.projectiles, rook)
    out = cpu._out_of_hazards(rook, pool.pos, zones)
    assert out is not None
    reach = pool.hitbox.field.radius
    assert (out.xy - pool.pos.xy).length() > reach, "outside the water"
    assert cpu._out_of_hazards(rook, rook.pos, zones) is None, "already dry"


def test_without_a_trigger_the_cpu_never_looks_for_one() -> None:
    plain = replace(RIPPLE, cpu=replace(RIPPLE.cpu, field_trigger=None))
    match = Match.create(GRID, [plain, ROOK], seed=1, rules=MatchRules(stocks=None))
    cpu = CpuController(0, 9, 3, GRID)
    match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    cpu.think(match, observe(match))
    assert load_character("ripple").cpu.field_trigger == "dspecial"


@pytest.mark.parametrize("stage_id", ["neon_circuit", "ember_forge"])
def test_two_ripples_do_not_shoot_each_others_bubbles_down_forever(stage_id: str) -> None:
    """D-086: two Ripple CPUs threw Tide Pools at each other on the same frames, every bubble
    meeting the other's in the air, and never hit anyone; after two lays that form no puddle
    a CPU does something else for a while (``CPU_LAY_MISSES``, ``CPU_LAY_REST``)."""
    stage = load_stage(stage_id)
    match = Match.create(stage, [RIPPLE, RIPPLE], seed=12, rules=MatchRules(stage_hazards=True))
    cpus = [CpuController(index, 9, 12, stage) for index in range(2)]
    for _ in range(1800):
        world = observe(match)
        match.tick([cpu.think(match, world) for cpu in cpus])
        if any(fighter.damage > 0 for fighter in match.fighters):
            break
    assert any(fighter.damage > 0 for fighter in match.fighters), "someone landed a hit"
