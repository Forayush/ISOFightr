"""How the CPU plays Tussle's stances, and against them (decision D-087, M29 group 4): what
it knows per stance, how it follows a stance change, how it chooses a stance."""

from itertools import pairwise

import pytest

from helpers import place
from isofightr import config
from isofightr.ai import stance
from isofightr.ai.belief import Beliefs
from isofightr.ai.classic import ClassicCpu
from isofightr.ai.controller import CpuController
from isofightr.ai.knowledge import Start, every_stance, in_stance, knowledge_for
from isofightr.ai.levels import cpu_level
from isofightr.ai.view import observe, view_fighter
from isofightr.data.character_loader import load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.fighter import StateId
from isofightr.sim.input_frame import NEUTRAL_INPUT, Dir8
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.rng import Rng

TUSSLE = load_character("tussle")
ROOK = load_character("rook")
SPAR, TAIL = 0, 1
TAIL_ONLY_KO = 115.0
"""A percent at which Tail's forward smash KOs Rook from the middle of Final Plateau and
Spar's does not (``kill_calc``: 102% and 145% from the middle of Sky Ruins)."""


def duel(level: int, percent: float, seed: int = 3) -> tuple[Match, CpuController]:
    """A CPU Tussle facing an idle Rook 5 units off on Final Plateau, Rook's damage held."""
    stage = load_stage("final_plateau")
    match = Match.create(stage, [TUSSLE, ROOK], seed=seed, rules=MatchRules(stocks=None))
    place(match, match.fighters[0], 5.5, 8.0, facing=Dir8.SE)
    place(match, match.fighters[1], 10.5, 8.0, facing=Dir8.NW)
    match.fighters[1].damage = percent
    return match, CpuController(0, level, seed, stage)


def switches(match: Match, cpu: CpuController, ticks: int, percent: float) -> list[int]:
    """Run ``ticks`` ticks with Rook's damage held at ``percent``; the ticks Tussle changed
    stance on (a KO's reset left out)."""
    tussle, rook = match.fighters
    changed, last = [], tussle.stance
    for tick in range(ticks):
        rook.damage = percent
        match.tick([cpu.think(match, observe(match)), NEUTRAL_INPUT])
        if tussle.stance != last and tussle.state is not StateId.KO:
            changed.append(tick)
        last = tussle.stance
    return changed


# --- knowledge ------------------------------------------------------------------------------


def test_each_stance_is_recorded_on_its_own() -> None:
    spar, tail = every_stance(TUSSLE)
    assert knowledge_for(TUSSLE) is spar and knowledge_for(TUSSLE, TAIL) is tail, "cached"
    assert tail.ground_by_move.keys() >= {"ftilt_tail", "fsmash_tail", "jab_tail"}
    assert "ftilt" not in tail.ground_by_move and "ftilt_tail" not in spar.ground_by_move
    assert tail.air_by_move.keys() >= {"nair", "bair"}, "the aerials are shared"
    assert tail.strike_reach > spar.strike_reach, "Tail kicks from further away"
    assert tail.fastest_hit > spar.fastest_hit, "and slower"
    jabs = [action.name for action in spar.extras if action.name.startswith("jab_x")]
    assert jabs and not [a for a in tail.extras if a.name.startswith("jab_x")], "one push kick"


def test_a_character_without_stances_has_one_knowledge() -> None:
    assert every_stance(ROOK) == (knowledge_for(ROOK),)
    assert knowledge_for(ROOK, TAIL) is knowledge_for(ROOK)
    assert in_stance(ROOK, TAIL) is ROOK


def test_a_stance_view_reads_as_the_stance_and_records_as_the_character() -> None:
    tail = in_stance(TUSSLE, TAIL)
    assert tail is in_stance(TUSSLE, TAIL)
    assert tail.moveset == TUSSLE.stances[TAIL].moveset
    assert tail.movement == TUSSLE.stances[TAIL].movement
    assert tail.body == TUSSLE.stances[TAIL].body
    assert in_stance(TUSSLE, SPAR) is TUSSLE


# --- seeing a stance ------------------------------------------------------------------------


def test_the_view_carries_the_stance_and_an_opponent_notices_it_late() -> None:
    match, _cpu = duel(9, 0.0)
    tussle = match.fighters[0]
    rook_beliefs = Beliefs(1, 4, 12, Rng(1), spread=0)
    history = [observe(match)]
    rook_beliefs.update(history)
    assert rook_beliefs.of(0).stance == SPAR
    tussle.stance = TAIL
    assert view_fighter(tussle).stance == TAIL
    seen = []
    for _ in range(30):
        tussle.state_frame += 1
        if len(seen) == 0:
            tussle.state = StateId.WALK  # a change of state: noticed after the reaction
        match.frame += 1
        history.append(observe(match))
        rook_beliefs.update(history)
        seen.append(rook_beliefs.of(0).stance)
    assert seen[0] == SPAR and seen[-1] == TAIL
    assert 10 <= seen.index(TAIL) <= 14, "with its reaction time"


def test_a_cpu_reads_tussle_with_the_knowledge_of_its_stance() -> None:
    stage = load_stage("final_plateau")
    match = Match.create(stage, [TUSSLE, ROOK], seed=1, rules=MatchRules(stocks=None))
    mine = CpuController(0, 9, 1, stage)
    theirs = CpuController(1, 9, 1, stage)
    for _ in range(3):
        world = observe(match)
        match.tick([mine.think(match, world), theirs.think(match, world)])
    assert mine.knowledge[0] is knowledge_for(TUSSLE)
    match.fighters[0].stance = TAIL
    match.fighters[0].state = StateId.WALK
    for _ in range(40):
        world = observe(match)
        mine.think(match, world)
        theirs.think(match, world)
        match.frame += 1
    for cpu in (mine, theirs):
        assert cpu.knowledge[0] is knowledge_for(TUSSLE, TAIL)
        assert cpu.characters[0].movement == TUSSLE.stances[TAIL].movement
    assert mine.knowledge[1] is knowledge_for(ROOK), "Rook is Rook whatever happens"


# --- choosing a stance ----------------------------------------------------------------------


def test_switch_moves_are_found_from_the_data() -> None:
    assert stance.switch_moves(TUSSLE) == {"dspecial", "dspecial_tail"}
    assert stance.switch_moves(ROOK) == frozenset()
    spar, tail = every_stance(TUSSLE)
    to_tail = stance.switch_to(TUSSLE, spar, TAIL, grounded=True)
    to_spar = stance.switch_to(TUSSLE, tail, SPAR, grounded=False)
    assert to_tail is not None and to_tail.move_id == "dspecial"
    assert to_tail.start is Start.GROUND
    assert to_spar is not None and to_spar.move_id == "dspecial_tail"
    assert to_spar.start is Start.AIR
    assert stance.switch_to(TUSSLE, spar, SPAR, grounded=True) is None, "Spar to Spar: none"


def test_another_stance_must_be_clearly_better() -> None:
    margin = config.CPU_STANCE_MARGIN
    assert stance.prefer({0: 10.0, 1: 10.0 + margin}, 0) == 1
    assert stance.prefer({0: 10.0, 1: 10.0 + margin - 0.1}, 0) is None
    assert stance.prefer({0: 30.0, 1: 10.0}, 1) == 0
    assert stance.prefer({0: 10.0, 1: 30.0, 2: 30.0}, 0) == 1, "a tie goes to the lower"
    assert stance.prefer({}, 0) is None


def test_the_mind_remembers_and_adds_the_ko_while_engaged() -> None:
    mind = stance.StanceMind()
    speeds = {SPAR: 0.13, TAIL: 0.09}
    mind.weigh({SPAR: 20.0, TAIL: 10.0}, {SPAR: False, TAIL: False})
    assert mind.worth_now(speeds) == {SPAR: 20.0, TAIL: 10.0}, "the first weighing sets it"
    mind.weigh({SPAR: 10.0, TAIL: 20.0}, {SPAR: False, TAIL: True})
    share = config.CPU_STANCE_MEMORY
    now = mind.worth_now(speeds)
    assert now[SPAR] == pytest.approx(20.0 - 10.0 * share)
    assert now[TAIL] == pytest.approx(10.0 + 10.0 * share + config.CPU_STANCE_KO_VALUE)
    mind.weigh({SPAR: 0.0, TAIL: 0.0}, {SPAR: False, TAIL: True})
    assert mind.worth_now(speeds) == now, "out of reach once: still engaged, nothing learnt"


def test_the_mind_chases_in_the_fastest_stance_once_nothing_reaches() -> None:
    mind = stance.StanceMind()
    speeds = {SPAR: 0.13, TAIL: 0.09}
    mind.weigh({SPAR: 10.0, TAIL: 10.0}, {SPAR: False, TAIL: True})
    for _ in range(config.CPU_STANCE_CHASE_WEIGHINGS):
        mind.weigh({SPAR: 0.0, TAIL: 0.0}, {SPAR: False, TAIL: True})
    now = mind.worth_now(speeds)
    assert now == {SPAR: 10.0 + config.CPU_STANCE_CHASE_VALUE, TAIL: 10.0}, "no KO bonus"
    assert stance.prefer(now, TAIL) == SPAR
    assert stance.fastest({SPAR: 0.1, TAIL: 0.1}) == SPAR


def test_a_level_9_cpu_sits_back_when_only_its_kicks_would_ko() -> None:
    match, cpu = duel(9, TAIL_ONLY_KO)
    changed = switches(match, cpu, 120, TAIL_ONLY_KO)
    assert changed and changed[0] <= 60, "into Tail at once"
    assert match.fighters[0].stance == TAIL
    assert cpu.plan.kind in ("stance", "attack", "space")


def test_it_stays_in_spar_at_low_percent_and_below_its_skill_level() -> None:
    match, cpu = duel(9, 20.0)
    assert switches(match, cpu, 600, 20.0) == []
    assert cpu_level(config.CPU_SKILL_STANCES - 1).can(config.CPU_SKILL_STANCES) is False
    match, cpu = duel(config.CPU_SKILL_STANCES - 1, TAIL_ONLY_KO)
    assert switches(match, cpu, 600, TAIL_ONLY_KO) == []


def test_the_frozen_cpu_plays_as_and_against_tussle_without_crashing() -> None:
    stage = load_stage("final_plateau")
    match = Match.create(stage, [TUSSLE, ROOK], seed=2, rules=MatchRules(stocks=None))
    cpus = [ClassicCpu(0, 9, 2, stage), ClassicCpu(1, 9, 2, stage)]
    for tick in range(600):
        if tick == 300:
            match.fighters[0].stance = TAIL
        match.tick([cpu.think(match) for cpu in cpus])


@pytest.mark.parametrize("side", ["west", "east"])
def test_a_cpu_recovers_in_the_tail_stance(side: str) -> None:
    stage = load_stage("training_grid")
    match = Match.create(stage, [TUSSLE, ROOK], seed=1, rules=MatchRules(stocks=None))
    cpu = CpuController(0, 9, 1, stage)
    fighter = match.fighters[0]
    place(match, match.fighters[1], 6.0, 6.0)
    x, facing = (-3.0, Dir8.SE) if side == "west" else (15.0, Dir8.NW)
    place(match, fighter, x, 6.0, z=-1.0, facing=facing)
    fighter.stance = TAIL
    for _ in range(300):
        match.tick([cpu.think(match), NEUTRAL_INPUT])
        if fighter.grounded and fighter.state is not StateId.KO:
            break
    assert fighter.in_play
    assert fighter.grounded or fighter.state is StateId.LEDGE_HANG, f"fell: {fighter.pos}"


@pytest.mark.slow
def test_in_a_match_a_level_9_tussle_changes_stance_both_ways_and_never_flip_flops() -> None:
    stage = load_stage("sky_ruins")
    match = Match.create(
        stage, [TUSSLE, ROOK], seed=0, rules=MatchRules(stocks=None, stage_hazards=True)
    )
    cpus = [CpuController(0, 9, 0, stage), CpuController(1, 9, 0, stage)]
    tussle = match.fighters[0]
    changes: list[tuple[int, int]] = []
    tail_frames = 0
    last = tussle.stance
    for tick in range(3 * 3600):
        world = observe(match)
        match.tick([cpu.think(match, world) for cpu in cpus])
        if tussle.stance != last and tussle.state is not StateId.KO:
            changes.append((tick, tussle.stance))
        last = tussle.stance
        tail_frames += tussle.stance == TAIL
    assert {to for _, to in changes} == {SPAR, TAIL}, changes
    gaps = [b[0] - a[0] for a, b in pairwise(changes)]
    # The rest counts from the decision; the stance changes on the switch move's own frame.
    frames = [TUSSLE.moves[move].stance_switch.frame for move in stance.switch_moves(TUSSLE)]
    least = config.CPU_STANCE_REST - (max(frames) - min(frames))
    assert all(gap >= least for gap in gaps), gaps
    assert 0.0 < tail_frames / (3 * 3600) < 0.8
