"""Scenario tests for Nimbus, the featherweight: its stats and its special moves (D-080).

Plan note "12 - Roster" (Nimbus) and "05 - Combat Core" ("Projectiles"). Nimbus is the
lightest and floatiest fighter, with four air jumps and the best air speed; it dies earliest.
Its zoning is Hailstone (an arcing lob that bursts into frost) and Raincloud (a cloud that
hangs where the stick put it and drips); Puff Up is its recovery; Static Nap is a point-blank
gamble that KOs very early and then leaves it asleep.
"""

import copy
import itertools

import pytest

from helpers import hold, neutral, place, run, run_until
from isofightr.audio.cues import SNORE, SNORE_EVERY, MatchSounds, required_sounds
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.events import HitEvent, ShockwaveEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, VERTICAL_UP, Button, Dir8, InputFrame
from isofightr.sim.kill_calc import kill_percent
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.projectile import Projectile

NIMBUS = load_character("nimbus")
ROOK = load_character("rook")
OTHERS = [load_character(name) for name in list_character_ids() if name != "nimbus"]
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
JUMP = InputFrame(held=int(Button.JUMP))
SPECIAL = hold(buttons=Button.SPECIAL, frames=1)
SIDE_SPECIAL = hold(Dir8.SE, buttons=Button.SPECIAL, frames=1)
"""Special with the stick toward the opponent: the Raincloud, along +x."""
UP_SPECIAL = InputFrame(held=int(Button.SPECIAL), vertical=VERTICAL_UP)
DOWN_SPECIAL = InputFrame(held=int(Button.SPECIAL), vertical=VERTICAL_DOWN)


def duel(
    first: CharacterDef, second: CharacterDef = ROOK, gap: float = 2.0, damage: float = 0.0
) -> tuple[Match, Fighter, Fighter]:
    """P1 faces P2 along +x, ``gap`` apart, on Training Grid."""
    match = Match.create(
        load_stage("training_grid"), [first, second], seed=1, rules=MatchRules(stocks=None)
    )
    one, two = match.fighters
    place(match, one, X, Y, facing=Dir8.SE)
    place(match, two, X + gap, Y, facing=Dir8.NW, damage=damage)
    return match, one, two


def owned(match: Match, owner: int = 0) -> list[Projectile]:
    """The projectiles a player has out."""
    return [projectile for projectile in match.projectiles if projectile.owner == owner]


# --- stats ------------------------------------------------------------------------------------


def test_nimbus_is_the_lightest_floatiest_and_best_in_the_air() -> None:
    movement = NIMBUS.movement
    assert NIMBUS.weight < min(other.weight for other in OTHERS)
    assert movement.gravity < min(other.movement.gravity for other in OTHERS)
    assert movement.max_fall < min(other.movement.max_fall for other in OTHERS)
    assert movement.air_speed > max(other.movement.air_speed for other in OTHERS)
    assert movement.air_jumps == 4 > max(other.movement.air_jumps for other in OTHERS)


def test_nimbus_has_four_air_jumps() -> None:
    match, nimbus, _ = duel(NIMBUS, gap=8.0)
    run(match, hold(buttons=Button.JUMP, frames=1) + neutral(14))
    jumps = 0
    for _ in range(6):
        before = nimbus.air_jumps_left
        run(match, hold(buttons=Button.JUMP, frames=1) + neutral(12))
        jumps += nimbus.air_jumps_left < before
    assert jumps == 4 and nimbus.air_jumps_left == 0


def test_nimbus_falls_slower_than_anyone() -> None:
    times = {}
    for character in (*OTHERS, NIMBUS):
        match, fighter, _ = duel(character, gap=8.0)
        place(match, fighter, X, Y, z=6.0)
        times[character.id] = run_until(match, fighter, StateId.LAND, limit=400)
    assert times["nimbus"] > max(time for name, time in times.items() if name != "nimbus")


def climb(character: CharacterDef) -> float:
    """How high a fighter climbs straight up from flat ground: a full hop, each air jump at the
    top of the last, then its up special."""
    match, me, _ = duel(character, gap=8.0)
    base = highest = me.pos.z

    def tick(frame: InputFrame) -> None:
        nonlocal highest
        run(match, [frame])
        highest = max(highest, me.pos.z)

    for _ in range(30):
        tick(JUMP)
    for _ in range(character.movement.air_jumps):
        while me.vel.z > 0.0:
            tick(NEUTRAL)
        tick(NEUTRAL)
        for _ in range(3):
            tick(JUMP)
    while me.vel.z > 0.0:
        tick(NEUTRAL)
    tick(NEUTRAL)
    tick(UP_SPECIAL)
    for _ in range(90):
        tick(NEUTRAL)
    return highest - base


def test_five_jumps_climb_no_higher_than_the_roster_does() -> None:
    """The jump budget (D-080): with every jump and its up special Nimbus climbs no higher
    than the others already can, so its many jumps never carry it off the top where theirs
    would not."""
    assert climb(NIMBUS) <= max(climb(other) for other in OTHERS)


# --- dying early ------------------------------------------------------------------------------


def test_nimbus_is_knocked_out_earliest() -> None:
    """Rook's forward smash KOs Nimbus from the centre of Sky Ruins at 80 to 95%: the
    roster's earliest (Zephyr 110, Mote 120, Rook 124 when D-080 was written)."""
    stage = load_stage("sky_ruins")
    percent = kill_percent(stage, ROOK, NIMBUS, "fsmash")
    assert percent is not None and 80 <= percent <= 95
    others = [kill_percent(stage, ROOK, other, "fsmash") for other in OTHERS]
    assert all(each is not None and percent < each for each in others)


# --- Hailstone --------------------------------------------------------------------------------


def test_hailstone_arcs_forward_and_bursts_into_frost() -> None:
    match, nimbus, rook = duel(NIMBUS, gap=8.0)
    place(match, nimbus, 1.0, Y)
    place(match, rook, 1.0, 1.0)  # out of the way
    start = nimbus.pos
    bursts: list[ShockwaveEvent] = []
    peak = start.z
    for frame in SPECIAL + neutral(90):
        run(match, [frame])
        peak = max([peak, *(projectile.pos.z for projectile in owned(match))])
        bursts.extend(e for e in match.events if isinstance(e, ShockwaveEvent))
    assert len(bursts) == 1, "it shatters once, where it lands"
    travelled = bursts[0].position.x - start.x
    assert 4.5 <= travelled <= 7.5, travelled
    assert peak > start.z + 1.6, "it is lobbed, not thrown flat"


def test_at_most_two_hailstones_at_once() -> None:
    assert NIMBUS.moves["nspecial"].projectiles[0].max_per_owner == 2
    match, _nimbus, rook = duel(NIMBUS, gap=8.0)
    place(match, rook, 1.0, 1.0)
    most = 0
    for _ in range(4):
        for frame in SPECIAL + neutral(43):
            run(match, [frame])
            most = max(most, len(owned(match)))
    assert most <= 2


# --- Raincloud --------------------------------------------------------------------------------


def test_raincloud_hangs_where_the_stick_put_it() -> None:
    match, nimbus, rook = duel(NIMBUS, gap=8.0)
    place(match, rook, 1.0, 1.0)
    run(match, hold(Dir8.SW, buttons=Button.SPECIAL, frames=1) + neutral(20))
    clouds = owned(match)
    assert len(clouds) == 1
    offset = clouds[0].pos - nimbus.pos
    along = Dir8.SW.world
    assert offset.x * along.x + offset.y * along.y == pytest.approx(2.5, abs=0.3)
    assert offset.z == pytest.approx(1.6, abs=0.2)
    before = clouds[0].pos
    run(match, neutral(120))
    assert owned(match) and owned(match)[0].pos == before, "it hangs still"


def test_raincloud_drips_on_whoever_is_under_it_until_it_is_spent() -> None:
    match, _nimbus, rook = duel(NIMBUS, gap=2.5)
    drips: list[int] = []
    for frame in SIDE_SPECIAL + neutral(239):
        run(match, [frame])
        drips.extend(
            match.frame
            for e in match.events
            if isinstance(e, HitEvent) and e.attacker == 0 and e.target == 1
        )
    assert len(drips) == 5, "five drips, then the cloud is spent"
    assert all(later - earlier >= 30 for earlier, later in itertools.pairwise(drips))
    assert not owned(match)
    assert rook.damage == pytest.approx(5 * 2.0, abs=1.0)


def test_one_raincloud_at_a_time() -> None:
    match, _nimbus, rook = duel(NIMBUS, gap=8.0)
    place(match, rook, 1.0, 1.0)
    run(match, SIDE_SPECIAL + neutral(40))
    first = owned(match)
    run(match, hold(Dir8.NE, buttons=Button.SPECIAL, frames=1) + neutral(40))
    second = owned(match)
    assert len(first) == 1 and len(second) == 1 and second[0] is not first[0]


# --- Puff Up ----------------------------------------------------------------------------------


def test_puff_up_rises_and_leaves_nimbus_helpless() -> None:
    match, nimbus, _ = duel(NIMBUS, gap=8.0)
    place(match, nimbus, X, Y, z=4.0)
    start = highest = nimbus.pos.z
    for frame in [UP_SPECIAL, *neutral(45)]:
        run(match, [frame])
        highest = max(highest, nimbus.pos.z)
    assert highest - start > 1.0
    assert nimbus.state is StateId.HELPLESS


# --- Static Nap -------------------------------------------------------------------------------


def test_static_nap_knocks_out_very_early_point_blank() -> None:
    """It KOs Rook at 30 to 50% from the centre of Sky Ruins: a gamble that pays."""
    percent = kill_percent(load_stage("sky_ruins"), NIMBUS, ROOK, "dspecial")
    assert percent is not None and 30 <= percent <= 50


def test_static_nap_misses_at_arms_length() -> None:
    match, _nimbus, _rook = duel(NIMBUS, gap=1.5)
    hits = []
    for frame in [DOWN_SPECIAL, *neutral(10)]:
        run(match, [frame])
        hits.extend(e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0)
    assert not hits


@pytest.mark.parametrize("height", [None, 3.0], ids=["ground", "air"])
def test_static_nap_leaves_nimbus_asleep_until_it_ends(height: float | None) -> None:
    match, nimbus, _rook = duel(NIMBUS, gap=8.0)
    place(match, nimbus, X, Y, z=height)
    total = NIMBUS.moves["dspecial"].total
    run(match, [DOWN_SPECIAL])
    start = nimbus.pos
    # Mashing jump and attack does nothing while it sleeps.
    mash = [InputFrame(held=int(Button.JUMP | Button.ATTACK)), NEUTRAL] * ((total - 10) // 2)
    run(match, mash)
    assert nimbus.state is StateId.ATTACK and nimbus.move_id == "dspecial"
    assert (nimbus.pos.x, nimbus.pos.y) == pytest.approx((start.x, start.y), abs=0.05)
    if height is not None:
        assert nimbus.grounded, "it fell straight down and kept sleeping when it landed"
    run(match, neutral(20))
    assert nimbus.state is not StateId.ATTACK


def test_z_marks_rise_while_it_naps_and_only_then() -> None:
    """Presentation (D-080): while Static Nap's nap lasts, z's rise over Nimbus's head; not
    during the discharge, and not once it has stretched awake."""
    from isofightr.render.effects import BattleEffects, napping

    match, nimbus, _rook = duel(NIMBUS, gap=8.0)
    effects = BattleEffects()
    sleeping = []
    run(match, [DOWN_SPECIAL])
    for _ in range(NIMBUS.moves["dspecial"].total + 5):
        effects.consume(match.events)
        effects.observe(match.fighters, match.stage, match.frame)
        shown = any(fx.kind == "sleep" for fx in effects.fx)
        sleeping.append((nimbus.state_frame, napping(nimbus), shown))
        run(match, neutral(1))
    asleep = [frame for frame, nap, _ in sleeping if nap]
    assert asleep and min(asleep) > 3 + 10, "not while it discharges"
    assert all(shown for _, nap, shown in sleeping if nap)
    assert not napping(match.fighters[1])


def test_no_spring_throws_anyone_off_the_top() -> None:
    """D-080: a spring cell never throws a fighter higher than SPRING_HEADROOM under the top
    blast zone. Found with Nimbus: landing on a Neon Circuit bumper carried the floatiest
    fighter off the top. The cut is from the fighter's own gravity, so it only ever applies
    to the floatiest: the other four peak exactly where a spring always threw them."""
    from isofightr.data.stage_loader import list_stage_ids
    from isofightr.sim.constants import SPRING_HEADROOM
    from isofightr.sim.match import spring_speed

    everyone = [*OTHERS, NIMBUS]
    for stage_id in list_stage_ids():
        stage = load_stage(stage_id)
        springs = {
            (cell.top, cell.bounce): (cx + 0.5, cy + 0.5)
            for cy, row in enumerate(stage.cells)
            for cx, cell in enumerate(row)
            if cell is not None and cell.bounce > 0.0
        }
        for (top, bounce), (x, y) in springs.items():
            for character in everyone:
                match = Match.create(
                    stage, [character, character], seed=1,
                    rules=MatchRules(stocks=3, stage_hazards=True),
                )  # fmt: skip
                fighter = match.fighters[0]
                place(match, fighter, x, y, top + 1.0)
                highest = fighter.pos.z
                for _ in range(300):
                    run(match, [NEUTRAL])
                    highest = max(highest, fighter.pos.z)
                assert fighter.stocks == 3, (stage_id, character.id)
                assert highest <= stage.blast_zone.z_max - SPRING_HEADROOM + 0.01
                if character is not NIMBUS:
                    place(match, fighter, x, y, top)
                    assert spring_speed(stage, fighter, bounce) == bounce, "never cut for them"


# --- no setups into Static Nap (decision D-086) ------------------------------------------------

THROW_INPUTS = {
    "fthrow": InputFrame(Dir8.SE.world),
    "bthrow": InputFrame(Dir8.NW.world),
    "uthrow": InputFrame(vertical=VERTICAL_UP),
    "dthrow": InputFrame(vertical=VERTICAL_DOWN),
}
NAP_PRESS = [DOWN_SPECIAL, InputFrame(vertical=VERTICAL_DOWN)]


def _thrown(target: CharacterDef, throw: str, percent: float) -> Match:
    """Nimbus grabs ``target`` at ``percent`` and throws; returns the match on the first frame
    Nimbus can act again."""
    match, nimbus, _victim = duel(NIMBUS, target, gap=0.9, damage=percent)
    for tick in range(60):
        frame = THROW_INPUTS[throw] if nimbus.state is StateId.GRAB_HOLD else NEUTRAL
        run(match, [InputFrame(held=int(Button.GRAB)) if tick == 0 else frame])
        if nimbus.state is StateId.THROW:
            break
    assert nimbus.state is StateId.THROW, "the grab took hold"
    while nimbus.state is StateId.THROW:
        run(match, [NEUTRAL])
    return match


def _nap_lands_while_stunned(thrown: Match, approach: str, wait: int) -> bool:
    """From the thrown position: wait (standing, running or hopping toward the victim), then
    Static Nap. True if the Nap hits while the victim is still stunned (it techs a landing)."""
    match = copy.deepcopy(thrown)
    nimbus, victim = match.fighters
    teched = False
    for tick in range(wait + 10):
        gap = victim.pos.xy - nimbus.pos.xy
        toward = max(Dir8, key=lambda d: d.world.x * gap.x + d.world.y * gap.y).world
        if tick < wait:
            held = int(Button.JUMP) if approach == "hop" and tick == 0 else 0
            frame = NEUTRAL if approach == "stay" else InputFrame(toward, held=held)
        else:
            frame = NAP_PRESS[(tick - wait) % 2]
        stunned = victim.hitstun > 0 or victim.hitlag > 0
        tech = (
            victim.state is StateId.TUMBLE and not victim.grounded and victim.pos.z < 0.5
            and not teched
        )  # fmt: skip
        teched = teched or tech
        run(match, [frame, InputFrame(held=int(Button.SHIELD)) if tech else NEUTRAL])
        if any(isinstance(e, HitEvent) and e.move_id == "dspecial" for e in match.events):
            return stunned
    return False


@pytest.mark.parametrize("throw", list(THROW_INPUTS))
@pytest.mark.parametrize("target", ["rook", "morse"])
def test_no_throw_leads_into_static_nap_at_a_knockout_percent(throw: str, target: str) -> None:
    """Down throw and up throw used to leave a victim flinching beside Nimbus, so a grab was a
    KO from about 40% whatever the victim did (D-086). Now nothing Nimbus does after a throw
    lands the Nap on a victim still stunned, at the percent where the Nap would KO it."""
    victim = load_character(target)
    percent = kill_percent(load_stage("sky_ruins"), NIMBUS, victim, "dspecial")
    assert percent is not None
    thrown = _thrown(victim, throw, percent)
    for approach in ("stay", "run", "hop"):
        for wait in range(0, 30, 3):
            assert not _nap_lands_while_stunned(thrown, approach, wait), (approach, wait)


def test_raincloud_drips_are_chip_damage_that_stun_nobody() -> None:
    """A drip used to flinch, so a Static Nap beside the cloud was a KO whatever the victim did
    (D-086): rain now only soaks."""
    match, _nimbus, rook = duel(NIMBUS, gap=2.5, damage=60.0)
    run(match, SIDE_SPECIAL)
    for _ in range(120):
        run(match, [NEUTRAL])
        drips = [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
        if drips:
            assert drips[0].hitlag == 0
            assert rook.hitlag == 0 and rook.hitstun == 0 and rook.launch is None
            assert rook.state in (StateId.IDLE, StateId.WALK)
            assert rook.damage == pytest.approx(62.0, abs=0.3)
            return
    raise AssertionError("a drip landed")


def test_nimbus_snores_while_it_naps() -> None:
    match, _nimbus, _rook = duel(NIMBUS, gap=8.0)
    sounds = MatchSounds()
    heard: list[int] = []
    run(match, [DOWN_SPECIAL])
    for _ in range(NIMBUS.moves["dspecial"].total):
        run(match, [NEUTRAL])
        heard += [match.frame for cue in sounds.observe(match) if cue.name == SNORE]
    assert len(heard) >= 2, "it snores, again and again"
    assert all(later - earlier == SNORE_EVERY for earlier, later in itertools.pairwise(heard))
    assert SNORE in required_sounds()
