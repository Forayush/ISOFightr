"""Scenario tests for Tussle, the second all-rounder (decision D-087).

Plan note "12 - Roster" (Tussle). A kangaroo kickboxer with two stances: Spar (the default:
quick fists, combos, fast footwork) and Tail (it sits back on its tail and kicks with both
feet: slow on the ground, long reach, KO power). Down special switches between them; the
aerials, Pebble Punt, Skyward Bound, the grab and the throws are shared.
"""

import pytest

from helpers import hold, neutral, place, run
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.events import HitEvent, KoEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, VERTICAL_UP, Button, Dir8, InputFrame
from isofightr.sim.kill_calc import kill_percent
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.states.interrupts import start_move

TUSSLE = load_character("tussle")
ROOK = load_character("rook")
SPAR, TAIL = 0, 1
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
SKY = load_stage("sky_ruins")


def duel(gap: float = 3.0, damage: float = 0.0) -> tuple[Match, Fighter, Fighter]:
    """Tussle (P1) faces Rook (P2) along +x (SE), ``gap`` apart, on Training Grid."""
    match = Match.create(
        load_stage("training_grid"), [TUSSLE, ROOK], seed=1, rules=MatchRules(stocks=None)
    )
    one, two = match.fighters
    place(match, one, X, Y, facing=Dir8.SE)
    place(match, two, X + gap, Y, facing=Dir8.NW, damage=damage)
    return match, one, two


def tick(match: Match, frames: int = 1) -> list[object]:
    events: list[object] = []
    for _ in range(frames):
        match.tick([NEUTRAL, NEUTRAL])
        events += match.events
    return events


# --- who it is --------------------------------------------------------------------------------


def test_tussle_is_an_all_rounder_with_two_stances() -> None:
    assert TUSSLE.archetype == ROOK.archetype == "the all-rounder"
    assert 95 <= TUSSLE.weight <= 105
    assert [stance.name for stance in TUSSLE.stances] == ["spar", "tail"]
    assert TUSSLE.hit_theme == "wind"
    assert [stance.hit_theme for stance in TUSSLE.stances] == ["wind", "earth"]


def test_tail_is_slower_on_the_ground_and_the_same_in_the_air() -> None:
    spar, tail = (stance.movement for stance in TUSSLE.stances)
    assert tail.walk_speed < spar.walk_speed
    assert tail.dash_speed < spar.dash_speed
    assert tail.run_speed < spar.run_speed
    assert tail.jumpsquat > spar.jumpsquat
    for key in ("full_hop_vz", "double_jump_vz", "air_speed", "gravity", "fast_fall"):
        assert getattr(tail, key) == getattr(spar, key), key


def test_spar_runs_faster_than_rook() -> None:
    assert TUSSLE.movement.run_speed > ROOK.movement.run_speed


def test_rooks_forward_smash_knocks_tussle_out_about_where_it_knocks_rook_out() -> None:
    tussle = kill_percent(SKY, ROOK, TUSSLE, "fsmash")
    rook = kill_percent(SKY, ROOK, ROOK, "fsmash")
    assert tussle is not None and rook is not None
    assert abs(tussle - rook) <= 5


def test_tails_kicks_knock_out_far_sooner_than_spars_punches() -> None:
    spar = kill_percent(SKY, TUSSLE, ROOK, "fsmash")
    tail = kill_percent(SKY, TUSSLE, ROOK, "fsmash_tail")
    assert spar is not None and tail is not None
    assert 135 <= spar <= 155 and 95 <= tail <= 110
    for slot in ("usmash", "dsmash"):
        punch = kill_percent(SKY, TUSSLE, ROOK, slot)
        kick = kill_percent(SKY, TUSSLE, ROOK, f"{slot}_tail")
        assert punch is not None and kick is not None and kick + 20 <= punch, slot


def reach(character: CharacterDef, move_id: str) -> float:
    windows = character.moves[move_id].windows
    return max(box.offset.x + box.radius for window in windows for box in window.hitboxes)


def test_tails_kicks_reach_further_than_spars_punches() -> None:
    for slot in ("ftilt", "dtilt", "fsmash"):
        assert reach(TUSSLE, f"{slot}_tail") > reach(TUSSLE, slot) + 0.3, slot
    assert reach(TUSSLE, "jab_tail") > reach(TUSSLE, "jab1")


def throw_kills(throw_input: InputFrame, percent: float) -> bool:
    """Tussle grabs Rook in the middle of Sky Ruins and throws with ``throw_input``."""
    match = Match.create(SKY, [TUSSLE, ROOK], rules=MatchRules(stocks=None))
    tussle, rook = match.fighters
    spot = SKY.respawn
    place(match, rook, spot.x, spot.y, facing=Dir8.NW, damage=percent)
    place(match, tussle, spot.x - 0.8, spot.y, facing=Dir8.SE)
    run(match, hold(buttons=Button.GRAB, frames=1))
    for _ in range(30):
        if tussle.state is StateId.GRAB_HOLD:
            break
        tick(match)
    assert tussle.state is StateId.GRAB_HOLD
    run(match, [throw_input])
    return any(isinstance(e, KoEvent) and e.player == 1 for e in tick(match, 300))


def test_the_back_throw_is_its_ko_throw() -> None:
    back = hold(Dir8.NW, frames=1)[0]
    assert not throw_kills(back, 100)
    assert throw_kills(back, 170)


# --- specials ----------------------------------------------------------------------------------


def test_specials_are_named() -> None:
    spar, tail = (stance.moveset for stance in TUSSLE.stances)
    names = [TUSSLE.moves[spar.nspecial].name, TUSSLE.moves[spar.sspecial].name]
    names += [TUSSLE.moves[spar.uspecial].name, TUSSLE.moves[spar.dspecial].name]
    assert names == ["Pebble Punt", "Bounding Hook", "Skyward Bound", "Sit Back"]
    assert TUSSLE.moves[tail.sspecial].name == "Tail Spring"
    assert TUSSLE.moves[tail.dspecial].name == "Spring Up"
    assert tail.nspecial == spar.nspecial and tail.uspecial == spar.uspecial


def test_sit_back_shoves_whoever_stands_beside_it() -> None:
    match, tussle, rook = duel(gap=0.8)
    start = rook.pos.x
    start_move(match, tussle, "dspecial")
    events = tick(match, 40)
    shoves = [e for e in events if isinstance(e, HitEvent) and e.attacker == 0]
    assert shoves and shoves[0].damage == pytest.approx(3.0, abs=0.5)
    assert rook.pos.x > start + 0.3 and tussle.stance == TAIL


def test_bounding_hook_hops_along_the_stick_once_per_airtime() -> None:
    match, tussle, _ = duel(gap=8.0)
    start = tussle.pos
    run(match, hold(Dir8.SE, Button.SPECIAL, frames=1) + neutral(12))
    assert not tussle.grounded, "it hops"
    run(match, neutral(40))
    assert tussle.pos.x - start.x > 1.5
    place(match, tussle, X, Y, z=8.0, facing=Dir8.SE)  # high in the air
    run(match, hold(Dir8.SE, Button.SPECIAL, frames=1) + neutral(41))
    assert not tussle.grounded and tussle.state is not StateId.ATTACK
    run(match, hold(Dir8.SE, Button.SPECIAL, frames=1))
    assert tussle.state is not StateId.ATTACK, "once per airtime"


def test_tail_spring_flies_along_the_stick_and_knocks_out() -> None:
    match, tussle, _ = duel(gap=8.0)
    tussle.stance = TAIL
    start = tussle.pos
    run(match, hold(Dir8.SE, Button.SPECIAL, frames=1))
    assert tussle.move_id == "sspecial_tail"
    run(match, neutral(30))
    assert tussle.pos.x - start.x > 1.8
    percent = kill_percent(SKY, TUSSLE, ROOK, "sspecial_tail")
    assert percent is not None and percent < 170


def test_pebble_punt_keeps_two_stones_out_at_most() -> None:
    match, _, _ = duel(gap=6.0)
    for _ in range(3):
        run(match, hold(buttons=Button.SPECIAL, frames=1) + neutral(14))
    assert 1 <= len([p for p in match.projectiles if p.owner == 0]) <= 2


def test_skyward_bound_leaves_it_helpless() -> None:
    match, tussle, _ = duel(gap=8.0)
    run(match, hold(buttons=Button.SPECIAL, frames=1, vertical=VERTICAL_UP) + neutral(25))
    assert tussle.pos.z > 3.0
    run(match, neutral(25))
    assert tussle.state is StateId.HELPLESS


@pytest.mark.parametrize("stance", [SPAR, TAIL], ids=["spar", "tail"])
def test_tussle_recovers_in_either_stance(stance: int) -> None:
    match, tussle, rook = duel(gap=8.0)
    place(match, rook, 9.0, 9.0)
    # Knocked 3 units out past the west edge (Training Grid's ledge at x = 0) and 1 below it.
    place(match, tussle, -3.0, Y, z=-1.0, facing=Dir8.SE)
    tussle.stance = stance
    tussle.air_jumps_left = TUSSLE.movement.air_jumps
    toward = hold(Dir8.SE, frames=1)
    run(match, hold(Dir8.SE, Button.JUMP, frames=1) + toward * 12)
    run(match, hold(Dir8.SE, Button.SPECIAL, frames=1, vertical=VERTICAL_UP))
    run(match, hold(Dir8.SE, frames=10, vertical=VERTICAL_UP))
    for _ in range(120):
        if tussle.state is StateId.LEDGE_HANG or tussle.grounded:
            break
        run(match, toward)
    assert tussle.state is StateId.LEDGE_HANG or tussle.grounded, f"fell ({tussle.pos})"


def test_its_down_specials_are_the_only_stance_switches() -> None:
    switching = sorted(m.id for m in TUSSLE.moves.values() if m.stance_switch is not None)
    assert switching == ["dspecial", "dspecial_tail"]
    assert "tussle" in list_character_ids()
    assert VERTICAL_DOWN != VERTICAL_UP
