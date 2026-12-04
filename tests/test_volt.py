"""Scenario tests for Volt, the second rushdown, and its static meter (decision D-083).

Plan note "12 - Roster" (Volt) and "05 - Combat Core". Volt is a ground brawler: the fastest
dash, light hits that chain (a three-hit jab, a forward tilt that cancels into a second one),
and a static meter: each hit it lands stores a charge (up to three), a charge drains after five
seconds without a hit, and a special with ``static_boost`` spends the whole meter for more
damage and knockback. Live Wire dashes through a target and strikes from behind; Surge rises;
Ground Out strikes both sides.
"""

import pytest

from helpers import hold, neutral, place, run
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.events import HitEvent, KoEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import Button, Dir8, InputFrame
from isofightr.sim.kill_calc import kill_percent
from isofightr.sim.match import Match, MatchRules, _canonical_fighter
from isofightr.sim.math3d import Vec3
from isofightr.sim.states.interrupts import start_move

VOLT = load_character("volt")
ROOK = load_character("rook")
OTHERS = [load_character(name) for name in list_character_ids() if name != "volt"]
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
ATTACK = hold(buttons=Button.ATTACK, frames=1)
SIDE_SPECIAL = hold(Dir8.SE, buttons=Button.SPECIAL, frames=1)


def duel(
    first: CharacterDef = VOLT, second: CharacterDef = ROOK, gap: float = 1.2, damage: float = 0.0
) -> tuple[Match, Fighter, Fighter]:
    """P1 faces P2 along +x, ``gap`` apart, on Training Grid."""
    match = Match.create(
        load_stage("training_grid"), [first, second], seed=1, rules=MatchRules(stocks=3)
    )
    one, two = match.fighters
    place(match, one, X, Y, facing=Dir8.SE)
    place(match, two, X + gap, Y, facing=Dir8.NW, damage=damage)
    return match, one, two


def perform(match: Match, fighter: Fighter, move_id: str, ticks: int) -> list[HitEvent]:
    """Start a move and run ``ticks`` neutral ticks; return Volt's hits."""
    start_move(match, fighter, move_id)
    hits: list[HitEvent] = []
    for _ in range(ticks):
        match.tick([NEUTRAL, NEUTRAL])
        hits += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    return hits


# --- stats ------------------------------------------------------------------------------------


def test_volt_has_the_fastest_dash_and_falls_like_a_brawler() -> None:
    movement = VOLT.movement
    assert movement.dash_speed > max(other.movement.dash_speed for other in OTHERS)
    zephyr = load_character("zephyr")
    assert movement.run_speed < zephyr.movement.run_speed, "Zephyr still runs fastest"
    assert movement.air_jumps == 1 < zephyr.movement.air_jumps
    # The heavier faller and the poorer in the air of the two rushdowns (D-086).
    assert movement.gravity > zephyr.movement.gravity
    assert movement.max_fall > zephyr.movement.max_fall
    assert movement.fast_fall > max(other.movement.fast_fall for other in OTHERS)
    assert movement.air_speed < zephyr.movement.air_speed
    assert VOLT.weight > zephyr.weight


def test_rooks_forward_smash_knocks_volt_out_between_108_and_118() -> None:
    percent = kill_percent(load_stage("sky_ruins"), ROOK, VOLT, "fsmash")
    assert percent is not None and 108 <= percent <= 118


# --- chains -----------------------------------------------------------------------------------


def test_the_jab_is_three_hits() -> None:
    match, _, _ = duel()
    hits: list[HitEvent] = []
    for _ in range(4):
        for frame in ATTACK + neutral(5):
            match.tick([frame, NEUTRAL])
            hits += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    assert [hit.move_id for hit in hits][:3] == ["jab1", "jab2", "jab3"]


def test_forward_tilt_cancels_into_a_second_swing() -> None:
    match, volt, _ = duel()
    start_move(match, volt, "ftilt")
    hits: list[HitEvent] = []
    for frame in neutral(8) + ATTACK + neutral(30):
        match.tick([frame, NEUTRAL])
        hits += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    assert [hit.move_id for hit in hits] == ["ftilt", "ftilt2"]


# --- the static meter -------------------------------------------------------------------------


def test_each_hit_stores_a_charge_up_to_three() -> None:
    match, volt, _ = duel()
    assert volt.static_charge == 0
    perform(match, volt, "ftilt", 30)
    assert volt.static_charge == 1
    for _ in range(4):
        perform(match, volt, "ftilt", 30)
    assert volt.static_charge == 3, "capped at max"


def test_jabs_and_surges_chip_hits_store_no_static() -> None:
    """Three 2% jabs, three pummels or one Surge filled the meter (D-086): only hits of
    ``min_damage`` or more store charge, and a multi-hit's sub-hits never do."""
    match, volt, _ = duel()
    assert perform(match, volt, "jab1", 14), "the jab hit"
    assert volt.static_charge == 0
    match, volt, _ = duel(gap=0.6)
    hits = perform(match, volt, "uspecial", 30)
    assert [hit for hit in hits if hit.multi], "Surge's spin hit"
    assert volt.static_charge <= 1, "its chip hits stored nothing, its last hit one at most"


def test_other_characters_store_no_static() -> None:
    match, rook, _ = duel(ROOK, VOLT)
    perform(match, rook, "jab1", 14)
    assert rook.static_charge == 0


def test_a_charge_drains_after_five_seconds_without_a_hit() -> None:
    match, volt, _ = duel(gap=6.0)
    volt.static_charge = 2
    run(match, neutral(VOLT.static.decay_frames - 1))  # type: ignore[union-attr]
    assert volt.static_charge == 2
    run(match, neutral(1))
    assert volt.static_charge == 1


def test_a_boosted_special_spends_the_whole_meter_for_more_damage() -> None:
    plain = duel()
    hits = perform(plain[0], plain[1], "nspecial", 20)
    match, volt, _ = duel()
    volt.static_charge = 3
    charged = perform(match, volt, "nspecial", 20)
    assert volt.static_charge == 1, "spent all three, then the hit stored one"
    assert volt.move_static == 3
    assert charged[0].damage == pytest.approx(hits[0].damage * (1 + 0.25 * 3))
    assert charged[0].knockback > hits[0].knockback


def test_a_full_arc_snap_knocks_rook_out_near_145() -> None:
    stage = load_stage("sky_ruins")
    assert kill_percent(stage, VOLT, ROOK, "nspecial", static=0) is None
    full = kill_percent(stage, VOLT, ROOK, "nspecial", static=3)
    assert full is not None and 135 <= full <= 155, "a reward, not a frame-7 KO move"


def test_the_meter_empties_on_a_ko() -> None:
    match, volt, _ = duel()
    volt.static_charge = 3
    volt.pos = Vec3(volt.pos.x, volt.pos.y, -40.0)
    match.tick([NEUTRAL, NEUTRAL])
    assert any(isinstance(e, KoEvent) and e.player == 0 for e in match.events)
    assert volt.static_charge == 0


def test_only_characters_with_a_meter_hash_it() -> None:
    _, volt, rook = duel()
    assert len(_canonical_fighter(volt)) == len(_canonical_fighter(rook)) + 3


# --- specials ---------------------------------------------------------------------------------


def test_live_wire_dashes_through_and_strikes_from_behind() -> None:
    match, volt, _ = duel(gap=1.5)
    hits: list[HitEvent] = []
    for frame in SIDE_SPECIAL + neutral(40):
        match.tick([frame, NEUTRAL])
        hits += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    assert [hit.move_id for hit in hits] == ["sspecial"]
    assert volt.pos.x > X + 1.5, "it ended on the far side of Rook"


def test_live_wire_digs_in_and_goes_as_far_at_every_charge() -> None:
    """Volt's low traction slid it about six units past the dash, and static lengthened it,
    so it ran off most stages (D-086): now it stops near where Rook's lunge does."""
    distances = []
    for charge in (0, 3):
        match, volt, _ = duel(gap=8.0)
        volt.static_charge = charge
        run(match, SIDE_SPECIAL + neutral(40))
        distances.append(volt.pos.x - X)
    assert distances[0] == pytest.approx(distances[1])
    assert 3.5 <= distances[0] <= 5.0


@pytest.mark.parametrize("charge", [0, 3])
def test_live_wire_crosses_up_a_close_opponent_at_every_charge(charge: int) -> None:
    match, volt, _ = duel(gap=1.5)
    volt.static_charge = charge
    run(match, SIDE_SPECIAL)
    hits = []
    for _ in range(20):
        run(match, [NEUTRAL])
        hits += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    assert hits, "it hit on the way through"


def test_ground_out_hangs_in_the_air_while_it_builds() -> None:
    match, volt, _ = duel(gap=8.0)
    place(match, volt, X, Y, z=4.0)
    start_move(match, volt, "dspecial")
    for _ in range(12):
        match.tick([NEUTRAL, NEUTRAL])
    assert volt.pos.z == pytest.approx(4.0, abs=0.05), "it held its height through the burst"


def test_surge_rises_and_leaves_volt_helpless() -> None:
    match, volt, _ = duel(gap=6.0)
    start_move(match, volt, "uspecial")
    top = volt.pos.z
    for _ in range(18):
        match.tick([NEUTRAL, NEUTRAL])
        top = max(top, volt.pos.z)
    assert top > 2.0
    run(match, neutral(30))
    assert volt.state in (StateId.HELPLESS, StateId.LAND) or volt.grounded


def test_ground_out_strikes_both_sides() -> None:
    match, volt, _ = duel(gap=-1.0)
    hits = perform(match, volt, "dspecial", 20)
    assert [hit.move_id for hit in hits] == ["dspecial"], "behind it too"


# --- the CPU ------------------------------------------------------------------------------------


def test_the_cpu_weighs_a_boosted_special_by_the_static_it_would_spend() -> None:
    from dataclasses import replace

    from isofightr.ai import intercept
    from isofightr.ai.knowledge import knowledge_for
    from isofightr.ai.predict import Track
    from isofightr.ai.view import observe

    known = knowledge_for(VOLT)
    match, _, _ = duel(gap=0.7, damage=160.0)
    me, target = observe(match).fighters
    sure = Track((target.pos,) * 70, (0.0,) * 70, 70)
    boosts = {"nspecial": VOLT.moves["nspecial"].static_boost}
    snap = known.action("nspecial")
    values = {}
    for charge in (0, 3):
        reading = intercept.Reading(
            match.stage, replace(me, static_charge=charge), target, sure, ROOK, known,
            boosts=boosts,  # type: ignore[arg-type]
        )  # fmt: skip
        values[charge] = intercept.weigh(reading, snap, Dir8.SE.world, snap.first_hit, 1.0)
    assert not values[0].kills and values[3].kills, (
        "a full Arc Snap KOs Rook at 160%; a plain one never does"
    )
    assert values[3].value > values[0].value
    blind = intercept.Reading(match.stage, replace(me, static_charge=3), target, sure, ROOK, known)
    assert not intercept.weigh(blind, snap, Dir8.SE.world, snap.first_hit, 1.0).kills
