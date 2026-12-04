"""Tests for the CPU opponents (plan note "15 - CPU AI").

The CPU only ever turns a read-only view of the match into ``InputFrame``s, so these tests
run real matches with CPUs in them and check what happens: it reaches and hits its target on
every stage, recovers from off the stage with every character, techs, DIs, shields what it
sees coming, mashes out of grabs, never changes the match by itself, and is deterministic.
"""

from dataclasses import fields

import pytest

from helpers import make_match, place, run
from isofightr import config
from isofightr.ai.controller import CpuController
from isofightr.ai.knowledge import Start, knowledge_for
from isofightr.ai.levels import cpu_level
from isofightr.ai.terrain import region_of, regions, route
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import list_stage_ids, load_stage
from isofightr.headless import run_cpu_match, run_headless
from isofightr.sim.character_def import MoveSet
from isofightr.sim.events import HitEvent, KoEvent
from isofightr.sim.fighter import Launch, StateId
from isofightr.sim.input_frame import NEUTRAL_INPUT, Button, Dir8, InputFrame
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.math3d import Vec2, Vec3
from isofightr.sim.replay import Recorder, play_back
from isofightr.sim.states.base import change_state
from isofightr.sim.states.interrupts import start_move

CHARACTERS = ("rook", "bramble", "zephyr", "mote", "nimbus", "volt", "ripple", "morse", "tussle")
FOUR = CHARACTERS[:4]
"""Four seats: the matches that seat four players."""
STAGES = (
    "sky_ruins",
    "final_plateau",
    "training_grid",
    "twin_isles",
    "lily_pads",
    "ember_forge",
    "frostpeak",
    "neon_circuit",
    "dune_bazaar",
    "glowcap_grove",
    "storm_galleon",
)


def cpu_match(
    stage: str, characters: tuple[str, ...], levels: tuple[int, ...], seed: int = 1
) -> tuple[Match, list[CpuController | None]]:
    built = load_stage(stage)
    match = Match.create(
        built, [load_character(c) for c in characters], seed=seed, rules=MatchRules(stocks=None)
    )
    cpus = [
        CpuController(index, level, seed, built) if level else None
        for index, level in enumerate(levels)
    ]
    return match, cpus


def play(match: Match, cpus: list[CpuController | None], ticks: int) -> list[object]:
    """Run ``ticks`` ticks with CPUs and idle players; return every event."""
    events: list[object] = []
    for _ in range(ticks):
        match.tick([cpu.think(match) if cpu else NEUTRAL_INPUT for cpu in cpus])
        events += match.events
    return events


# --- levels and knowledge ---------------------------------------------------------------------


def test_levels_follow_the_plan_table_and_interpolate_between_anchors() -> None:
    # Level 9 reacts in about 12 frames, as a fast person does (decision D-071; it was 7).
    assert cpu_level(1).reaction_frames == 40 and cpu_level(9).reaction_frames == 12
    assert cpu_level(5).defend_chance == pytest.approx(0.40)
    assert cpu_level(2).reaction_frames == 34, "halfway between levels 1 and 3"
    assert cpu_level(9).tech_chance == pytest.approx(0.90)
    reactions = [cpu_level(level).reaction_frames for level in range(1, 10)]
    assert reactions == sorted(reactions, reverse=True), "higher levels react sooner"
    for bad in (0, 10):
        with pytest.raises(ValueError, match="CPU level"):
            cpu_level(bad)


@pytest.mark.parametrize("character_id", CHARACTERS)
def test_move_knowledge_is_recorded_from_the_real_moves(character_id: str) -> None:
    character = load_character(character_id)
    knowledge = knowledge_for(character)
    assert knowledge_for(character) is knowledge, "cached"
    recorded = {action.move_id for action in knowledge.actions}
    moveset = character.moveset
    for field in fields(MoveSet):
        if field.name in ("jab", "getup_attack", "ledge_attack", "taunt"):
            continue
        assert getattr(moveset, field.name) in recorded or field.name == "dspecial", field.name
    jab = knowledge.action("jab")
    first_window = character.moves[moveset.jab[0]].windows[0].frames.first
    assert jab.first_hit == first_window, "the jab's hitbox comes out on its data's frame"
    sh_nair = knowledge.action("sh_nair")
    assert sh_nair.move_start == character.movement.jumpsquat + 1, "after the jumpsquat"
    assert sh_nair.start is Start.GROUND and knowledge.action("air_nair").start is Start.AIR
    assert knowledge.action("ftilt").turns and knowledge.action("fsmash").turns
    assert not knowledge.action("jab").turns
    assert knowledge.action("grab").grab and knowledge.action("grab").first_hit > 0
    assert knowledge.up_special is not None and knowledge.up_special.helpless
    assert knowledge.up_special_rise > 1.0, "every up special gains height"
    assert knowledge.jump_distance > 3.0


def test_a_forward_tilt_chain_is_recorded_for_the_cpu_to_use() -> None:
    """Volt's ftilt cancels into ftilt2; the CPU never used it before D-086 because only jab
    chains were recorded."""
    volt = load_character("volt")
    chain = knowledge_for(volt).extra("ftilt_x2")
    first = volt.moves["ftilt"].windows[0].frames
    hit_frames = [frame.frame for frame in chain.hit_frames]
    assert any(frame > first.last + 1 for frame in hit_frames), "ftilt2 came out and hit"
    for other in ("rook", "bramble", "zephyr", "morse"):
        names = [action.name for action in knowledge_for(load_character(other)).extras]
        assert "ftilt_x2" not in names


@pytest.mark.parametrize("target", [(10.0, 5.0), (6.0, 2.0)])
def test_a_helpless_cpu_never_drifts_after_its_target_across_a_gap(
    target: tuple[float, float],
) -> None:
    """A Volt helpless after a Surge on Twin Isles steered straight after its target, across
    the gap, and fell in (D-086)."""
    stage = load_stage("twin_isles")
    match = Match.create(
        stage,
        [load_character("volt"), load_character("bramble")],
        seed=1,
        rules=MatchRules(stocks=3),
    )
    volt, other = match.fighters
    place(match, other, *target)
    place(match, volt, 2.0, 4.6)
    cpu = CpuController(0, 9, 1, stage)
    for _ in range(40):  # long enough to pick a goal
        cpu.think(match)
        match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    place(match, volt, 2.43, 4.36, z=5.9)
    change_state(match, volt, StateId.HELPLESS)
    for _ in range(90):
        match.tick([cpu.think(match), NEUTRAL_INPUT])
        if volt.grounded:
            break
    assert volt.grounded and volt.state is not StateId.KO, "it came down on its island"


def test_only_mote_and_nimbus_have_a_projectile_long_enough_to_zone() -> None:
    zoners = [
        c
        for c in CHARACTERS
        if knowledge_for(load_character(c)).projectile_reach >= config.CPU_ZONER_REACH
    ]
    assert zoners == ["mote", "nimbus"], "Nimbus's Hailstone reaches 9 units (D-080)"


# --- terrain -------------------------------------------------------------------------------


def test_routes_cross_lily_pads_through_the_middle() -> None:
    stage = load_stage("lily_pads")
    here = region_of(stage, Vec3(4.5, 13.5, 1.0))
    there = region_of(stage, Vec3(13.5, 4.5, 1.0))
    assert here is not None and there is not None and here != there
    knowledge = knowledge_for(load_character("rook"))
    reach = knowledge.jump_distance * config.CPU_JUMP_REACH_SHARE
    rise = (knowledge.full_hop_rise + knowledge.air_jump_rise) * config.CPU_JUMP_RISE_SHARE
    chain = route(stage, here, there, reach, rise)
    assert len(chain) >= 2, "too far for one jump"
    assert chain[-1].target == there
    assert len(regions(stage)) >= 5


FLOES_CLOSE_THE_GAP = "frostpeak"
CLOUD_SETTLES = 40
"""Ticks for a CPU to let go of the shield it raised as the cloud was put out over it."""


@pytest.mark.parametrize("character_id", list_character_ids())
def test_every_cpu_finds_a_way_between_every_two_spawns_on_every_stage(character_id: str) -> None:
    """Two Morses (D-085), whose jumps first carried 4.7 units, waited on their own pads of
    Lily Pads for whole matches: a character's jumps, as far as its CPU trusts them when
    stretched, must join every pair of spawns on every stage. Frostpeak is left out: its
    floes drift 3 units along the 4-unit gap between spawns 0 and 1, so its resting layout
    asks for more than play does (its matches settle in the CPU report)."""
    knowledge = knowledge_for(load_character(character_id))
    stretched = knowledge.jump_distance * config.CPU_JUMP_REACH_STRETCH
    rise = (knowledge.full_hop_rise + knowledge.air_jump_rise) * config.CPU_JUMP_RISE_SHARE
    for stage_id in list_stage_ids():
        if stage_id == FLOES_CLOSE_THE_GAP:
            continue
        stage = load_stage(stage_id)
        spots = [region_of(stage, stage.spawn_point(i)) for i in range(len(stage.spawns))]
        for here in spots:
            for there in spots:
                assert here is not None and there is not None, stage_id
                if here != there:
                    chain = route(stage, here, there, stretched, rise)
                    assert chain, f"{character_id} cannot get from {here} to {there} on {stage_id}"


# --- behaviour in matches ------------------------------------------------------------------


def test_thinking_never_changes_the_match() -> None:
    match, cpus = cpu_match("sky_ruins", ("rook", "rook"), (9, 9))
    for _ in range(300):
        before = match.state_hash()
        frames = [cpu.think(match) for cpu in cpus if cpu is not None]
        assert match.state_hash() == before
        match.tick(frames)


def test_cpus_are_deterministic_for_a_seed() -> None:
    hashes = []
    for _ in range(2):
        match, cpus = cpu_match("twin_isles", FOUR, (9, 5, 3, 7), seed=11)
        play(match, cpus, 1200)
        hashes.append(match.state_hash())
    assert hashes[0] == hashes[1]
    match, cpus = cpu_match("twin_isles", FOUR, (9, 5, 3, 7), seed=12)
    play(match, cpus, 1200)
    assert match.state_hash() != hashes[0], "another seed plays differently"


NIMBUS_STAGES = ("sky_ruins", "lily_pads", "storm_galleon")
"""Nimbus's turns of the stages: the four keep the pairs they had before it (D-080)."""
VOLT_STAGES = ("twin_isles", "neon_circuit", "ember_forge")
"""Volt's turns of the stages (D-083)."""
RIPPLE_STAGES = ("final_plateau", "frostpeak", "dune_bazaar")
"""Ripple's turns of the stages (D-084)."""
MORSE_STAGES = ("glowcap_grove", "training_grid", "sky_ruins")
"""Morse's turns of the stages (D-085)."""
TUSSLE_STAGES = ("storm_galleon", "lily_pads", "neon_circuit")
"""Tussle's turns of the stages (D-087)."""


@pytest.mark.parametrize(
    ("stage", "character"),
    [
        *zip(STAGES, (*FOUR, *FOUR, *FOUR)[: len(STAGES)], strict=True),
        *((stage, "nimbus") for stage in NIMBUS_STAGES),
        *((stage, "volt") for stage in VOLT_STAGES),
        *((stage, "ripple") for stage in RIPPLE_STAGES),
        *((stage, "morse") for stage in MORSE_STAGES),
        *((stage, "tussle") for stage in TUSSLE_STAGES),
    ],
)
def test_a_level_9_cpu_reaches_and_hits_a_standing_opponent(stage: str, character: str) -> None:
    match, cpus = cpu_match(stage, (character, "rook"), (9, 0))
    events = play(match, cpus, 30 * 60)
    dealt = sum(e.damage for e in events if isinstance(e, HitEvent) and e.attacker == 0)
    assert dealt > 50.0
    own_falls = [e for e in events if isinstance(e, KoEvent) and e.player == 0]
    assert not own_falls, "it never falls off on its own"


@pytest.mark.parametrize("level", [1, 9])
@pytest.mark.parametrize("character_id", CHARACTERS)
@pytest.mark.parametrize("side", ["west", "east"])
def test_every_cpu_recovers_from_off_the_stage(character_id: str, level: int, side: str) -> None:
    match, cpus = cpu_match("training_grid", (character_id, "rook"), (level, 0))
    fighter = match.fighters[0]
    place(match, match.fighters[1], 6.0, 6.0)
    x, facing = (-3.0, Dir8.SE) if side == "west" else (15.0, Dir8.NW)
    place(match, fighter, x, 6.0, z=-1.0, facing=facing)
    for _ in range(300):
        play(match, cpus, 1)
        if fighter.grounded and fighter.state is not StateId.KO:
            break
    assert fighter.stocks is None or fighter.in_play
    assert fighter.grounded or fighter.state is StateId.LEDGE_HANG, f"fell: {fighter.pos}"


def test_a_level_9_cpu_techs_most_landings_and_level_1_never_does() -> None:
    def techs(level: int) -> int:
        count = 0
        for seed in range(8):
            match, cpus = cpu_match("final_plateau", ("rook", "rook"), (level, 0), seed=seed)
            fighter = match.fighters[0]
            place(match, fighter, 7.0, 5.0, z=2.5)
            change_state(match, fighter, StateId.TUMBLE)
            fighter.hitstun = 60
            for _ in range(80):
                play(match, cpus, 1)
                if fighter.grounded:
                    break
            count += fighter.state in (StateId.TECH, StateId.TECH_ROLL)
        return count

    assert techs(9) >= 5
    assert techs(1) == 0


def test_a_launched_cpu_holds_survival_di_toward_the_middle() -> None:
    match, cpus = cpu_match("final_plateau", ("rook", "rook"), (9, 0))
    fighter = match.fighters[0]
    place(match, fighter, 12.0, 8.0)  # the stage's middle is at (7, 5)
    fighter.hitlag = 2  # the last frames, where the DI is held (earlier ones flick SDI)
    fighter.launch = Launch(150.0, Vec2(1.0, 0.0), 30.0, True)
    cpu = cpus[0]
    assert cpu is not None
    frame = cpu.think(match)
    assert frame.move.y < -0.9, "across the launch (+x), on the side of the stage's middle"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_cpu_under_a_raincloud_never_shields_it_and_goes_for_its_owner(seed: int) -> None:
    """A trap that stays (Nimbus's Raincloud) is a zone to leave, not a shot to shield: CPUs
    used to stand under one shielding its drips for its whole life (D-086)."""
    match = make_match("final_plateau", ("nimbus", "rook"), seed=seed, stocks=None)
    nimbus, rook = match.fighters
    spot = match.stage.respawn
    place(match, nimbus, spot.x - 2.5, spot.y, facing=Dir8.SE)
    place(match, rook, spot.x, spot.y, facing=Dir8.NW)
    cpu = CpuController(1, 9, seed, match.stage)
    start_move(match, nimbus, "sspecial")
    shielded_late = 0
    for tick in range(150):
        match.tick([NEUTRAL_INPUT, cpu.think(match)])
        formed = any(projectile.alive for projectile in match.projectiles)
        if formed and tick > CLOUD_SETTLES and rook.state in (StateId.SHIELD, StateId.SHIELD_STUN):
            shielded_late += 1
    assert shielded_late == 0
    assert nimbus.damage > 0.0, "it went for Nimbus instead of standing under the cloud"


def test_a_cpu_lets_its_shield_drop_once_the_threat_has_passed() -> None:
    """Holding shield through the drop raised it again when the drop ended: two CPUs facing
    each other did that forever (found by the CPU soak after decision D-066)."""
    match, cpus = cpu_match("final_plateau", ("rook", "rook"), (9, 0))
    cpu = cpus[0]
    assert cpu is not None
    fighter = match.fighters[0]
    change_state(match, fighter, StateId.SHIELD_DROP)
    assert not cpu.think(match).held & Button.SHIELD, "nothing is coming: let it drop"
    states = set()
    for _ in range(40):
        match.tick([cpu.think(match), NEUTRAL_INPUT])
        states.add(fighter.state)
    assert StateId.SHIELD not in states, "and it does not come back up by itself"


def shield_reaction(level: int, seed: int, charge: int) -> int | None:
    """A Rook smashes a CPU Rook 1.4 units away, holding the smash ``charge`` frames: the
    tick, counted from the smash's start, on which the CPU's shield is up (``None`` if it
    never is before the hit). Only the defence layer is under test: the CPU neither attacks
    nor moves."""
    match, cpus = cpu_match("final_plateau", ("rook", "rook"), (level, 0), seed=seed)
    cpu, attacker = match.fighters
    place(match, cpu, 7.0, 5.0, facing=Dir8.NW)
    place(match, attacker, 5.6, 5.0, facing=Dir8.SE)
    controller = cpus[0]
    assert controller is not None
    controller._next_decision = 10**9
    controller._move_goal = cpu.pos
    smash = InputFrame(held=int(Button.STRONG))
    for tick in range(90):
        frames = [controller.think(match), smash if tick <= charge else NEUTRAL_INPUT]
        match.tick(frames)
        if cpu.state is StateId.SHIELD:
            return tick
        if cpu.hitlag > 0:
            return None
    return None


def test_a_cpu_shields_a_charged_smash_at_high_levels_and_not_at_low_ones() -> None:
    """A smash held for a moment gives time to react (decision D-071: strength from
    decisions, not reflexes)."""

    def shields(level: int) -> int:
        return sum(shield_reaction(level, seed, 20) is not None for seed in range(10))

    assert shields(9) >= 8
    assert shields(5) >= 6
    assert shields(1) <= 3


def test_no_cpu_reacts_to_an_attack_sooner_than_its_level_allows() -> None:
    """The shield goes up no sooner than the reaction time after the smash starts, so an
    unheld close smash is not blocked on reaction even at level 9."""
    for level in (9, 5):
        reactions = [shield_reaction(level, seed, 20) for seed in range(10)]
        assert all(r is None or r >= cpu_level(level).reaction_frames for r in reactions)
    assert all(shield_reaction(9, seed, 0) is None for seed in range(10))


def test_a_grabbed_cpu_mashes_out_sooner_than_an_idle_player() -> None:
    def held_for(level: int) -> int:
        match, cpus = cpu_match("final_plateau", ("rook", "rook"), (0, level))
        grabber, victim = match.fighters
        place(match, grabber, 7.0, 5.0, facing=Dir8.SE)
        place(match, victim, 7.8, 5.0, facing=Dir8.NW)
        run(match, [InputFrame(held=int(Button.GRAB))])
        for _ in range(20):
            # The victim is not thinking yet: a CPU would now see the grab coming and dodge.
            match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
            if victim.state is StateId.GRABBED:
                break
        assert victim.state is StateId.GRABBED
        for tick in range(600):
            match.tick([NEUTRAL_INPUT, cpus[1].think(match) if cpus[1] else NEUTRAL_INPUT])
            if victim.state is not StateId.GRABBED:
                return tick
        return 600

    assert held_for(9) < held_for(0)


def test_higher_levels_beat_lower_ones() -> None:
    report = run_cpu_match(
        load_stage("final_plateau"),
        [load_character("rook")] * 2,
        (2, 9),
        seed=5,
        rules=MatchRules(stocks=1),
        max_ticks=60 * 60 * 3,
    )
    assert report.ended and report.knockouts == 1
    assert report.winners == (1,), "the level 9 CPU wins"


def test_headless_cpus_record_and_replay_exactly() -> None:
    stage = load_stage("sky_ruins")
    characters = [load_character(c) for c in ("zephyr", "mote")]
    recorder = Recorder(stage.id, ("zephyr", "mote"), 4, MatchRules(stocks=None))
    run_headless(stage, characters, 4, 900, recorder, cpus=(9, 6))
    assert recorder.final is not None
    replay = recorder.final
    match = Match.create(stage, characters, seed=4, rules=MatchRules(stocks=None))
    assert play_back(match, replay)


def test_a_cpu_does_nothing_during_the_countdown() -> None:
    stage = load_stage("sky_ruins")
    match = Match.create(
        stage, [load_character("rook")] * 2, rules=MatchRules(stocks=3, countdown_frames=60)
    )
    cpu = CpuController(0, 9, 0, stage)
    for _ in range(59):
        assert cpu.think(match) == NEUTRAL_INPUT
        match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
