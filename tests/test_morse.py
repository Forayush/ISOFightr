"""Scenario tests for Morse, the grappler, and command grabs (decision D-085).

Plan note "12 - Roster" (Morse) and "06 - Shield Dodge Grab and Ledge". Morse is the heaviest
fighter: a walrus wrestler with short reach whose two command grabs go through shields. A
``[command_grab]`` is a grab box carried by a move: on its frames, with its fighter on the
ground, it takes a standing opponent the way a grab does and goes straight into the move's
own throw (no hold, no pummel). Everything a grab obeys still holds: a hit on the same tick
beats it, two grabs clash, it never takes an airborne, intangible, downed or allied fighter.
"""

import tomllib
from dataclasses import replace

import pytest

from helpers import hold, neutral, place, run
from isofightr.data.character_loader import list_character_ids, load_character, parse_character
from isofightr.data.move_loader import parse_move
from isofightr.data.paths import CHARACTER_FILE_NAME, CHARACTERS_DIR
from isofightr.data.stage_loader import load_stage
from isofightr.data.validation import DataError
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.combat.grab import command_grab, grab_box, throw_def
from isofightr.sim.combat.staling import stale_multiplier
from isofightr.sim.events import GrabEvent, HitEvent, KoEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, VERTICAL_UP, Button, Dir8, InputFrame
from isofightr.sim.kill_calc import kill_percent
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.states.base import change_state
from isofightr.sim.states.interrupts import start_move

MORSE = load_character("morse")
ROOK = load_character("rook")
BRAMBLE = load_character("bramble")
OTHERS = [load_character(name) for name in list_character_ids() if name != "morse"]
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
SHIELD = hold(buttons=Button.SHIELD, frames=1)[0]


def duel(
    first: CharacterDef = MORSE,
    second: CharacterDef = ROOK,
    gap: float = 1.0,
    damage: float = 0.0,
    rules: MatchRules | None = None,
) -> tuple[Match, Fighter, Fighter]:
    """P1 faces P2 along +x (SE), ``gap`` apart, on Training Grid."""
    match = Match.create(
        load_stage("training_grid"),
        [first, second],
        seed=1,
        rules=rules or MatchRules(stocks=None),
    )
    one, two = match.fighters
    place(match, one, X, Y, facing=Dir8.SE)
    place(match, two, X + gap, Y, facing=Dir8.NW, damage=damage)
    return match, one, two


def tick(match: Match, frames: int = 1, second: InputFrame = NEUTRAL) -> list[object]:
    """Tick with P1 neutral; return every event of those ticks."""
    events: list[object] = []
    for _ in range(frames):
        match.tick([NEUTRAL, second])
        events += match.events
    return events


def hits(events: list[object], attacker: int = 0) -> list[HitEvent]:
    return [e for e in events if isinstance(e, HitEvent) and e.attacker == attacker]


def hug(
    match: Match, morse: Fighter, frames: int = 60, second: InputFrame = NEUTRAL
) -> list[object]:
    """Morse starts Iron Hug; tick ``frames`` with P2 holding ``second``."""
    start_move(match, morse, "dspecial")
    return tick(match, frames, second)


# --- stats ------------------------------------------------------------------------------------


def test_morse_is_the_heaviest_and_gets_in_faster_than_the_other_heavies() -> None:
    assert MORSE.weight > max(other.weight for other in OTHERS)
    assert MORSE.movement.run_speed > BRAMBLE.movement.run_speed
    assert MORSE.movement.run_speed > load_character("ripple").movement.run_speed
    assert MORSE.movement.air_jumps == 1
    assert MORSE.archetype == BRAMBLE.archetype == "the heavyweight"
    assert MORSE.hit_theme == "ice"


def test_rooks_forward_smash_knocks_morse_out_later_than_bramble() -> None:
    sky = load_stage("sky_ruins")
    morse = kill_percent(sky, ROOK, MORSE, "fsmash")
    bramble = kill_percent(sky, ROOK, BRAMBLE, "fsmash")
    assert morse is not None and bramble is not None
    assert bramble + 5 <= morse <= bramble + 20


def test_its_smashes_reach_little() -> None:
    def reach(character: CharacterDef) -> float:
        windows = character.moves["fsmash"].windows
        return max(box.offset.x + box.radius for window in windows for box in window.hitboxes)

    # With a margin: until D-086 Morse's reached exactly as far as Rook's, and this passed
    # only on the last digit of a float.
    assert reach(MORSE) < reach(ROOK) - 0.02 and reach(MORSE) < reach(BRAMBLE) - 0.02


def test_iron_hug_knocks_rook_out_between_115_and_125() -> None:
    """D-086: its suplex KOs between the back throw (107%) and the up throw (137%)."""
    percent = kill_percent(load_stage("sky_ruins"), MORSE, ROOK, "dspecial")
    assert percent is not None and 115 <= percent <= 125


def throw_kills(throw_input: InputFrame, percent: float) -> bool:
    """Morse grabs Rook in the middle of Sky Ruins and throws with ``throw_input``."""
    stage = load_stage("sky_ruins")
    match = Match.create(stage, [MORSE, ROOK], rules=MatchRules(stocks=None))
    morse, rook = match.fighters
    spot = stage.respawn
    place(match, rook, spot.x, spot.y, facing=Dir8.NW, damage=percent)
    place(match, morse, spot.x - 0.9, spot.y, facing=Dir8.SE)
    run(match, hold(buttons=Button.GRAB, frames=1))
    for _ in range(30):
        if morse.state is StateId.GRAB_HOLD:
            break
        tick(match)
    assert morse.state is StateId.GRAB_HOLD
    run(match, [throw_input])
    return any(isinstance(e, KoEvent) and e.player == 1 for e in tick(match, 300))


def test_the_back_throw_is_its_ko_throw() -> None:
    back = hold(Dir8.NW, frames=1)[0]
    assert not throw_kills(back, 95)
    assert throw_kills(back, 130)


# --- command grabs ----------------------------------------------------------------------------


def test_iron_hug_takes_a_shielding_opponent_and_suplexes_it_behind() -> None:
    match, morse, rook = duel()
    tick(match, 5, SHIELD)
    assert rook.state is StateId.SHIELD
    events = hug(match, morse, 8, SHIELD)
    assert rook.state is StateId.GRABBED and morse.state is StateId.THROW
    assert next(e for e in events if isinstance(e, GrabEvent)).clash is False
    events = tick(match, 30)
    thrown = hits(events)
    assert [e.move_id for e in thrown] == ["dspecial_throw"]
    throw = throw_def(MORSE, "dspecial_throw")
    assert thrown[0].damage == pytest.approx(throw.damage * stale_multiplier((), throw.id))
    assert rook.pos.x < morse.pos.x, "launched behind Morse"
    assert rook.regrab_guard > 0 or rook.hitstun > 0


def test_a_command_throw_has_no_hold_and_no_pummel() -> None:
    match, morse, _ = duel()
    hug(match, morse, 8)
    assert morse.state is StateId.THROW and morse.throw_id == "dspecial_throw"
    tick(match, 3, hold(buttons=Button.ATTACK, frames=1)[0])
    assert morse.state is StateId.THROW, "attack does not pummel"


@pytest.mark.parametrize("how", ["airborne", "intangible", "downed", "teammate"])
def test_a_command_grab_never_takes(how: str) -> None:
    rules = MatchRules(stocks=None, teams=(1, 1)) if how == "teammate" else None
    match, morse, rook = duel(rules=rules)
    if how == "airborne":
        place(match, rook, X + 1.0, Y, z=1.2)
    elif how == "intangible":
        rook.intangible_frames = 40
    elif how == "downed":
        change_state(match, rook, StateId.KNOCKDOWN)
    events = hug(match, morse, 20)
    assert rook.state is not StateId.GRABBED
    assert not [e for e in events if isinstance(e, GrabEvent)]


def test_a_hit_on_the_same_tick_beats_it() -> None:
    match, morse, rook = duel()
    start_move(match, morse, "dspecial")
    first = MORSE.moves["dspecial"].command_grab.frames.first
    jab_first = ROOK.moves["jab1"].windows[0].frames.first
    tick(match, first - jab_first)
    start_move(match, rook, "jab1")
    events = tick(match, 30)
    assert hits(events, attacker=1), "Rook's jab landed"
    assert not [e for e in events if isinstance(e, GrabEvent)], "so Morse grabbed nothing"


def test_it_clashes_with_a_grab() -> None:
    match, morse, rook = duel()
    start_move(match, morse, "dspecial")
    first = MORSE.moves["dspecial"].command_grab.frames.first
    tick(match, first - ROOK.grabs.standing.frames.first)
    change_state(match, rook, StateId.GRAB)
    events = tick(match, 8)
    grabs = [e for e in events if isinstance(e, GrabEvent)]
    assert grabs and grabs[0].clash
    assert morse.state is StateId.GRAB_RELEASE and rook.state is StateId.GRAB_RELEASE


def test_the_command_throw_stales_like_any_move() -> None:
    damages = []
    match, morse, rook = duel()
    for _ in range(2):
        place(match, morse, X, Y, facing=Dir8.SE)
        place(match, rook, X + 1.0, Y, facing=Dir8.NW)
        rook.regrab_guard = 0
        thrown = hits(hug(match, morse, 60))
        damages.append(thrown[0].damage)
        tick(match, 120)
    assert damages[1] < damages[0]


def test_haul_out_lunges_along_the_stick() -> None:
    match, morse, _ = duel(gap=8.0)
    start = morse.pos
    run(match, hold(Dir8.SW, buttons=Button.SPECIAL, frames=1) + neutral(30))
    moved = morse.pos - start
    along = Dir8.SW.world
    assert moved.x * along.x + moved.y * along.y > 1.5
    assert morse.facing is Dir8.SW


def test_haul_out_grabs_a_grounded_opponent_into_a_slam() -> None:
    match, morse, rook = duel(gap=2.2)
    run(match, hold(Dir8.SE, buttons=Button.SPECIAL, frames=1))
    events = tick(match, 60)
    assert [e.move_id for e in hits(events)] == ["sspecial_throw"]
    assert rook.pos.x > morse.pos.x, "slammed forward"


def test_haul_out_in_the_air_grabs_nobody_but_strikes_the_airborne() -> None:
    for rook_height, wanted in ((None, []), (2.0, ["sspecial"])):
        match, morse, rook = duel(gap=1.6)
        place(match, morse, X, Y, z=2.0, facing=Dir8.SE)
        if rook_height is not None:
            place(match, rook, X + 1.6, Y, z=rook_height)
        start_move(match, morse, "sspecial")
        events = tick(match, 20)
        assert command_grab(morse) is None and grab_box(morse) is None
        assert not [e for e in events if isinstance(e, GrabEvent)]
        assert [e.move_id for e in hits(events)] == wanted


def test_iron_hug_walks_through_a_jab_into_the_hug() -> None:
    """D-086: heavy armor on frames 1-10. A jab in the windup only chips Morse, and the hug
    still takes Rook (a plain grab would have been stuffed)."""
    match, morse, rook = duel()
    start_move(match, morse, "dspecial")
    start_move(match, rook, "jab1")
    events = tick(match, 4)
    assert hits(events, attacker=1), "Rook's jab landed"
    assert morse.state is StateId.ATTACK and morse.move_id == "dspecial", "Morse kept going"
    events = tick(match, 20)
    assert [e for e in events if isinstance(e, GrabEvent)], "and hugged Rook"


def test_a_smash_still_breaks_iron_hugs_armor() -> None:
    match, morse, rook = duel(gap=1.2)
    morse.damage = 80.0
    start_move(match, rook, "fsmash")
    first = ROOK.moves["fsmash"].windows[0].frames.first
    tick(match, first - 4)  # the smash lands on the hug's third frame, inside the armor
    start_move(match, morse, "dspecial")
    events = tick(match, 30)
    assert hits(events, attacker=1)
    assert not [e for e in events if isinstance(e, GrabEvent)], "launched out of it"


def test_iron_hug_in_the_air_strikes_the_airborne_and_grabs_nobody() -> None:
    for rook_height, wanted in ((None, []), (2.0, ["dspecial"])):
        match, morse, rook = duel(gap=1.0)
        place(match, morse, X, Y, z=2.0, facing=Dir8.SE)
        if rook_height is not None:
            place(match, rook, X + 1.0, Y, z=rook_height)
        start_move(match, morse, "dspecial")
        events = tick(match, 14)
        assert not [e for e in events if isinstance(e, GrabEvent)]
        assert [e.move_id for e in hits(events)] == wanted


def test_bellow_shoves_without_ever_knocking_out() -> None:
    match, _, rook = duel(gap=1.2, damage=250.0)
    run(match, hold(buttons=Button.SPECIAL, frames=1))
    tick(match, 40)
    assert rook.damage > 250.0, "it hit"
    assert rook.pos.x > X + 1.5, "shoved away"
    assert rook.in_play


def test_bellow_sends_a_bubble_jet_back() -> None:
    ripple = load_character("ripple")
    match, morse, rip = duel(second=ripple, gap=4.0)
    start_move(match, rip, "nspecial")
    tick(match, 6)
    start_move(match, morse, "nspecial")
    owners = set()
    for _ in range(24):
        tick(match)
        owners.update(p.owner for p in match.projectiles)
    assert owners == {rip.player_index, morse.player_index}, "the jet came, then went back"
    assert morse.damage == 0.0


def test_breach_shrugs_off_a_jab_and_leaves_morse_helpless() -> None:
    match, morse, rook = duel(gap=0.9)
    start_move(match, morse, "uspecial")
    start_move(match, rook, "jab1")
    tick(match, 6)
    assert morse.damage > 0.0, "the jab landed"
    assert morse.state is StateId.ATTACK and morse.move_id == "uspecial", "armor held"
    top = morse.pos.z
    for _ in range(90):  # the multi-hits' hitlag stretches the leap
        tick(match)
        top = max(top, morse.pos.z)
        if morse.state is StateId.HELPLESS:
            break
    assert top > 3.5
    assert morse.state is StateId.HELPLESS


# --- the data ---------------------------------------------------------------------------------


def test_throws_are_found_by_id() -> None:
    assert throw_def(MORSE, "bthrow") is MORSE.grabs.back
    assert throw_def(MORSE, "dspecial_throw").yaw == 180.0
    with pytest.raises(KeyError):
        throw_def(ROOK, "dspecial_throw")


def test_no_other_character_has_a_command_grab() -> None:
    """So no golden of the old roster can change with the mechanic."""
    for other in OTHERS:
        assert not [m for m in other.moves.values() if m.command_grab is not None], other.id


def _hug_data() -> dict:
    path = CHARACTERS_DIR / "morse" / "moves" / "dspecial.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_a_command_grab_is_strict() -> None:
    data = _hug_data()
    data["command_grab"]["reach"] = 2.0
    with pytest.raises(DataError, match="reach"):
        parse_move(data, source="test")
    data = _hug_data()
    data["command_grab"]["throw"]["yaw"] = 270
    with pytest.raises(DataError, match="yaw"):
        parse_move(data, source="test")
    data = _hug_data()
    data["kind"] = "aerial"
    data["landing_lag"] = 10
    with pytest.raises(DataError, match="command_grab"):
        parse_move(data, source="test")


def test_an_ordinary_throw_has_no_yaw() -> None:
    path = CHARACTERS_DIR / "morse" / CHARACTER_FILE_NAME
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    data["throws"]["back"]["yaw"] = 180
    with pytest.raises(DataError, match="yaw"):
        parse_character(data, source="test", moves=MORSE.moves)


def test_a_command_throw_id_must_be_free() -> None:
    path = CHARACTERS_DIR / "morse" / CHARACTER_FILE_NAME
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    moves = dict(MORSE.moves)
    moves["dspecial_throw"] = replace(MORSE.moves["jab2"], id="dspecial_throw")
    with pytest.raises(DataError, match="taken"):
        parse_character(data, source="test", moves=moves)


def test_specials_are_named() -> None:
    names = [MORSE.moves[slot].name for slot in ("nspecial", "sspecial", "uspecial", "dspecial")]
    assert names == ["Bellow", "Haul Out", "Breach", "Iron Hug"]
    assert VERTICAL_UP != VERTICAL_DOWN  # the modifiers pick up and down specials
