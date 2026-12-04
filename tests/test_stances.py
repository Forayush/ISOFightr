"""Stances, a generic mechanic (decision D-087).

A character may hold ``[[stances]]`` in ``fighter.toml``. The first stance is the default
and is the character's own ``[moveset]`` and ``[movement]``; each later one overrides some
of their keys. A move's ``stance_switch = { frame, to }`` changes stance on that move frame.
``Fighter.moveset`` and ``Fighter.movement`` are what the sim reads; the stance is hashed only
for a character that has stances, and goes back to the default on a KO. Tussle is the first
character with stances.
"""

import copy
import tomllib

import pytest

from helpers import hold, neutral, place, run
from isofightr.data.character_loader import list_character_ids, load_character, parse_character
from isofightr.data.move_loader import parse_move
from isofightr.data.paths import CHARACTER_FILE_NAME, CHARACTERS_DIR
from isofightr.data.replay_io import match_for
from isofightr.data.stage_loader import load_stage
from isofightr.data.validation import DataError
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.combat.hitbox import hurtbox_shape
from isofightr.sim.events import HitEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, Button, Dir8, InputFrame
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.replay import Recorder, Replay, play_back
from isofightr.sim.states.interrupts import start_move

TUSSLE = load_character("tussle")
ROOK = load_character("rook")
SPAR, TAIL = 0, 1
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
DOWN_SPECIAL = hold(buttons=Button.SPECIAL, frames=1, vertical=VERTICAL_DOWN)


def duel(gap: float = 3.0) -> tuple[Match, Fighter, Fighter]:
    """Tussle (P1) faces Rook (P2) along +x (SE), ``gap`` apart, on Training Grid."""
    match = Match.create(
        load_stage("training_grid"), [TUSSLE, ROOK], seed=1, rules=MatchRules(stocks=None)
    )
    one, two = match.fighters
    place(match, one, X, Y, facing=Dir8.SE)
    place(match, two, X + gap, Y, facing=Dir8.NW)
    return match, one, two


def tick(match: Match, frames: int = 1) -> list[object]:
    events: list[object] = []
    for _ in range(frames):
        match.tick([NEUTRAL, NEUTRAL])
        events += match.events
    return events


def sit_back(match: Match, tussle: Fighter) -> None:
    """Switch into the Tail stance on the ground and wait until Tussle can act."""
    run(match, DOWN_SPECIAL + neutral(30))
    assert tussle.stance == TAIL and tussle.state is StateId.IDLE


def fighter_data() -> dict:
    path = CHARACTERS_DIR / "tussle" / CHARACTER_FILE_NAME
    return tomllib.loads(path.read_text(encoding="utf-8"))


def parse(data: dict) -> CharacterDef:
    return parse_character(data, source="test", moves=TUSSLE.moves)


# --- data ------------------------------------------------------------------------------------


def test_only_tussle_has_stances() -> None:
    """So no golden, fixture or replay of the old roster can change with the mechanic."""
    for name in list_character_ids():
        character = load_character(name)
        assert bool(character.stances) == (name == "tussle"), name
        switching = [m.id for m in character.moves.values() if m.stance_switch is not None]
        assert bool(switching) == (name == "tussle"), name


def test_a_character_without_stances_moves_as_its_own_data_says() -> None:
    _match, _, rook = duel()
    assert ROOK.stances == ()
    assert rook.moveset is ROOK.moveset and rook.movement is ROOK.movement
    assert ROOK.stance_for("fsmash") == 0
    assert ROOK.all_move_ids() == ROOK.moveset.all_ids()


def test_the_first_stance_is_the_characters_own_moveset_and_movement() -> None:
    spar, tail = TUSSLE.stances
    assert (spar.name, tail.name) == ("spar", "tail")
    assert spar.moveset is TUSSLE.moveset and spar.movement is TUSSLE.movement
    assert spar.body is TUSSLE.body


def test_a_later_stance_overrides_only_the_keys_it_names() -> None:
    tail = TUSSLE.stances[TAIL]
    assert tail.moveset.ftilt == "ftilt_tail" and tail.moveset.jab == ("jab_tail",)
    assert tail.moveset.nair == TUSSLE.moveset.nair == "nair"
    assert tail.moveset.uspecial == TUSSLE.moveset.uspecial
    assert tail.movement.run_speed < TUSSLE.movement.run_speed
    assert tail.movement.gravity == TUSSLE.movement.gravity
    assert tail.movement.air_speed == TUSSLE.movement.air_speed
    assert tail.body.hurtbox.z1 < TUSSLE.body.hurtbox.z1, "it sits low"
    assert (tail.body.radius, tail.body.height) == (TUSSLE.body.radius, TUSSLE.body.height)
    assert tail.body.shield_radius_max == TUSSLE.body.shield_radius_max


def test_tools_find_the_stance_a_move_belongs_to() -> None:
    assert TUSSLE.stance_for("fsmash") == SPAR
    assert TUSSLE.stance_for("fsmash_tail") == TAIL
    assert TUSSLE.stance_for("nair") == SPAR, "a shared move is measured in the default stance"
    ids = TUSSLE.all_move_ids()
    assert len(ids) == len(set(ids)) and "fsmash_tail" in ids and "dspecial_tail" in ids


TALL = {"radius": 0.36, "z0": 0.2, "z1": 2.1}
"""A capsule above the Tail stance's standing hurtbox."""


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["stances"][1].update(colour="red"), "colour"),
        (lambda d: d["stances"][0].update(moveset={"ftilt": "ftilt_tail"}), "moveset"),
        (lambda d: d["stances"][1]["moveset"].update(flip="ftilt_tail"), "flip"),
        (lambda d: d["stances"][1]["moveset"].update(ftilt="no_such_move"), "no_such_move"),
        (lambda d: d["stances"][1]["moveset"].update(ftilt="fsmash_tail"), "smash"),
        (lambda d: d["stances"][1]["movement"].update(sprint=0.2), "sprint"),
        (lambda d: d["stances"][1]["movement"].update(run_speed=-0.1), "greater than 0"),
        (lambda d: d["stances"][1].update(name="spar"), "already"),
        (lambda d: d["stances"][1].update(hit_theme="glitter"), "glitter"),
        (lambda d: d.update(stances=d["stances"][:1]), "2 to 4"),
        (lambda d: d.update(stances=d["stances"] + [copy.deepcopy(d["stances"][1])] * 3), "2 to 4"),
        (lambda d: d["stances"][1]["body"].update(radius=0.5), "radius"),
        (lambda d: d["stances"][0].update(body={"hurtbox": TALL}), "body"),
        (lambda d: d["stances"][1]["body"].update(crouch_hurtbox=TALL), "above"),
        (lambda d: d["stances"][1]["body"].update(hurtbox={"radius": 0.4, "z1": 2.0}), "z0"),
        (
            lambda d: [d["stances"][1].pop(key) for key in ("moveset", "movement", "body")],
            "change",
        ),
        (lambda d: d["stances"][1].update(name="tailstand"), "unknown stance"),
        (lambda d: d.pop("stances"), "no stances"),
    ],
)
def test_stances_are_strict(change, message: str) -> None:
    data = fighter_data()
    change(data)
    with pytest.raises(DataError, match=message):
        parse(data)


def test_a_stance_switch_is_strict() -> None:
    path = CHARACTERS_DIR / "tussle" / "moves" / "dspecial.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    data["stance_switch"]["frame"] = 99
    with pytest.raises(DataError, match="frame"):
        parse_move(data, source="test")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    data["stance_switch"]["when"] = 3
    with pytest.raises(DataError, match="when"):
        parse_move(data, source="test")


# --- the sim -----------------------------------------------------------------------------------


def test_the_stance_changes_on_the_switch_frame_and_not_before() -> None:
    match, tussle, _ = duel()
    switch = TUSSLE.moves["dspecial"].stance_switch
    assert switch is not None and switch.to == "tail"
    run(match, DOWN_SPECIAL)
    while tussle.state_frame < switch.frame - 1:
        assert tussle.stance == SPAR
        tick(match)
    assert tussle.stance == SPAR
    tick(match)
    assert tussle.state_frame == switch.frame and tussle.stance == TAIL


def test_a_hit_before_the_switch_frame_stops_it() -> None:
    match, tussle, rook = duel(gap=1.0)
    start_move(match, tussle, "dspecial")
    start_move(match, rook, "jab1")  # out on frame 3, Sit Back's switch is frame 8
    events = tick(match, 60)
    assert any(isinstance(e, HitEvent) and e.target == 0 for e in events)
    assert tussle.stance == SPAR


def test_the_input_slots_start_the_stances_moves() -> None:
    match, tussle, _ = duel(gap=6.0)
    sit_back(match, tussle)
    run(match, hold(Dir8.SE, Button.ATTACK, frames=1))
    assert tussle.move_id == "ftilt_tail"
    run(match, neutral(50))
    run(match, hold(buttons=Button.STRONG, frames=1))
    assert tussle.move_id == "fsmash_tail"
    run(match, neutral(70))
    run(match, hold(buttons=Button.SPECIAL, frames=1, vertical=VERTICAL_DOWN))
    assert tussle.move_id == "dspecial_tail"
    run(match, neutral(30))
    assert tussle.stance == SPAR
    run(match, hold(Dir8.SE, Button.ATTACK, frames=1))
    assert tussle.move_id == "ftilt"


def test_aerials_are_shared_by_both_stances() -> None:
    match, tussle, _ = duel(gap=6.0)
    sit_back(match, tussle)
    run(match, hold(buttons=Button.JUMP, frames=1) + neutral(8))
    run(match, hold(buttons=Button.ATTACK, frames=1))
    assert tussle.move_id == "nair" and tussle.stance == TAIL


def run_speed(stance: int) -> float:
    match, tussle, _ = duel(gap=8.0)
    place(match, tussle, 1.0, Y, facing=Dir8.SE)
    tussle.stance = stance
    run(match, hold(Dir8.SE, frames=40))
    assert tussle.state is StateId.RUN
    return tussle.vel.length()


def test_the_stance_sets_how_fast_the_fighter_runs() -> None:
    assert run_speed(SPAR) == pytest.approx(TUSSLE.stances[SPAR].movement.run_speed)
    assert run_speed(TAIL) == pytest.approx(TUSSLE.stances[TAIL].movement.run_speed)


def test_the_stance_sets_the_hurtbox_standing_and_crouching() -> None:
    """A stance may change the capsules its fighter is hit with, and nothing else of the body
    (D-087): Tail sits low, so it is hit lower, standing and crouching."""
    match, tussle, _ = duel()
    assert hurtbox_shape(tussle) == TUSSLE.body.hurtbox
    sit_back(match, tussle)
    assert hurtbox_shape(tussle) == TUSSLE.stances[TAIL].body.hurtbox
    run(match, hold(vertical=VERTICAL_DOWN, frames=12))
    assert tussle.state is StateId.CROUCH
    assert hurtbox_shape(tussle) == TUSSLE.stances[TAIL].body.crouch_hurtbox
    assert tussle.body.radius == TUSSLE.body.radius, "the collision body stays the same"


def test_the_stance_lasts_through_landing_shield_and_hits() -> None:
    match, tussle, rook = duel(gap=1.0)
    sit_back(match, tussle)
    run(match, hold(buttons=Button.JUMP, frames=1) + neutral(60))
    assert tussle.grounded and tussle.stance == TAIL
    run(match, hold(buttons=Button.SHIELD, frames=20) + neutral(20))
    assert tussle.stance == TAIL
    start_move(match, rook, "ftilt")
    events = tick(match, 90)
    assert any(isinstance(e, HitEvent) and e.target == 0 for e in events)
    assert tussle.stance == TAIL


def test_a_knockout_puts_the_default_stance_back() -> None:
    match, tussle, _ = duel(gap=6.0)
    sit_back(match, tussle)
    place(match, tussle, -30.0, Y, z=-30.0)  # far past the bottom blast zone
    tick(match, 2)
    assert tussle.state is StateId.KO and tussle.stance == SPAR


def test_it_can_switch_in_the_air_and_keeps_the_stance_on_landing() -> None:
    match, tussle, _ = duel(gap=6.0)
    run(match, hold(buttons=Button.JUMP, frames=1) + neutral(6))
    assert not tussle.grounded
    run(match, DOWN_SPECIAL + neutral(10))
    assert tussle.stance == TAIL and not tussle.grounded
    run(match, neutral(80))
    assert tussle.grounded and tussle.stance == TAIL


def test_spring_up_switches_back_to_spar_sooner_than_sit_back_switches_out() -> None:
    sit_back_switch = TUSSLE.moves["dspecial"].stance_switch
    spring_up_switch = TUSSLE.moves["dspecial_tail"].stance_switch
    assert sit_back_switch is not None and spring_up_switch is not None
    assert spring_up_switch.to == "spar" and spring_up_switch.frame < sit_back_switch.frame


def test_the_stance_is_in_the_state_hash() -> None:
    match, tussle, _ = duel()
    before = match.state_hash()
    tussle.stance = TAIL
    assert match.state_hash() != before


def test_reloading_data_without_stances_puts_the_default_stance_back() -> None:
    match, tussle, _ = duel()
    tussle.stance = TAIL
    match.reload_characters([ROOK, ROOK])
    assert tussle.stance == 0 and tussle.moveset is ROOK.moveset


def test_a_replay_with_stance_switches_plays_back_the_same() -> None:
    rules = MatchRules(stocks=None)
    recorder = Recorder("training_grid", ("tussle", "rook"), seed=3, rules=rules)
    match = match_for(Replay("training_grid", ("tussle", "rook"), 3, rules, (), ""))
    script = [
        *DOWN_SPECIAL, *neutral(30),
        *hold(Dir8.SE, Button.ATTACK, frames=1), *neutral(40),
        *DOWN_SPECIAL, *neutral(30),
        *hold(Dir8.SE, frames=20), *hold(buttons=Button.STRONG, frames=1), *neutral(60),
    ]  # fmt: skip
    switches = 0
    for frame in script:
        stance = match.fighters[0].stance
        recorder.record([frame, NEUTRAL])
        match.tick([frame, NEUTRAL])
        switches += match.fighters[0].stance != stance
    assert switches == 2
    replay = recorder.finish(match)
    assert play_back(match_for(replay), replay)
