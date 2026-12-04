"""Scenario tests for Ripple, the second zoner, and projectile fields (decision D-084).

Plan note "12 - Roster" (Ripple) and "05 - Combat Core". Ripple is a heavy, grounded zoner: it
pushes opponents back with a water jet, lobs bubbles that become puddles (a projectile
``field``: an opponent standing in one is slowed and slides), and erupts every puddle it has
out into a geyser with Upwell. A field never slows its owner or the owner's allies, and fields
do not stack.
"""

from dataclasses import replace

import pytest

from helpers import hold, neutral, place, run
from isofightr.data.character_loader import list_character_ids, load_character
from isofightr.data.stage_loader import load_stage
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.characters.ripple import UPWELL_DRY_MULT
from isofightr.sim.combat.constants import FRESH_BONUS
from isofightr.sim.events import HitEvent
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.input_frame import VERTICAL_DOWN, Button, Dir8, InputFrame
from isofightr.sim.kill_calc import kill_percent, move_kills
from isofightr.sim.match import Match, MatchRules
from isofightr.sim.projectile import Projectile
from isofightr.sim.states.interrupts import start_move

RIPPLE = load_character("ripple")
ROOK = load_character("rook")
OTHERS = [load_character(name) for name in list_character_ids() if name != "ripple"]
X, Y = 3.0, 6.0
NEUTRAL = InputFrame()
SPECIAL = hold(buttons=Button.SPECIAL, frames=1)
SIDE_SPECIAL = hold(Dir8.SE, buttons=Button.SPECIAL, frames=1)
"""Special with the stick toward the opponent: Tide Pool, along +x."""
DOWN_SPECIAL = [InputFrame(held=int(Button.SPECIAL), vertical=VERTICAL_DOWN)]
WALK_TOWARD_RIPPLE = hold(Dir8.NW, frames=1)[0]


def duel(
    first: CharacterDef = RIPPLE,
    second: CharacterDef = ROOK,
    gap: float = 6.0,
    damage: float = 0.0,
    rules: MatchRules | None = None,
) -> tuple[Match, Fighter, Fighter]:
    """P1 faces P2 along +x, ``gap`` apart, on Training Grid."""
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


def owned(match: Match, owner: int = 0) -> list[Projectile]:
    """The projectiles a player has out."""
    return [projectile for projectile in match.projectiles if projectile.owner == owner]


def pools(match: Match, owner: int = 0) -> list[Projectile]:
    """The puddles a player has out."""
    return [p for p in owned(match, owner) if p.hitbox.field is not None]


def lay_pool(match: Match, stick: Dir8 = Dir8.SE) -> Projectile:
    """Ripple lobs a Tide Pool and waits for it to land; return the puddle."""
    run(match, hold(stick, buttons=Button.SPECIAL, frames=1) + neutral(60))
    laid = pools(match)
    assert laid, "the bubble landed and became a puddle"
    return laid[-1]


def stand_in(match: Match, fighter: Fighter, pool: Projectile) -> None:
    place(match, fighter, pool.pos.x, pool.pos.y, facing=Dir8.NW)


# --- stats ------------------------------------------------------------------------------------


def test_ripple_is_heavy_and_slow_on_its_feet() -> None:
    movement = RIPPLE.movement
    assert RIPPLE.weight > ROOK.weight
    assert RIPPLE.weight < load_character("bramble").weight, "Bramble is still the heaviest"
    assert movement.run_speed < ROOK.movement.run_speed
    assert movement.air_jumps == 1
    assert RIPPLE.hit_theme == "water"
    assert RIPPLE.archetype == load_character("mote").archetype == "the zoner"


def test_rooks_forward_smash_knocks_ripple_out_between_135_and_150() -> None:
    percent = kill_percent(load_stage("sky_ruins"), ROOK, RIPPLE, "fsmash")
    assert percent is not None and 135 <= percent <= 150


def test_the_conch_blast_reaches_further_than_anyone_elses_smash() -> None:
    def reach(character: CharacterDef) -> float:
        windows = character.moves["fsmash"].windows
        return max(box.offset.x + box.radius for window in windows for box in window.hitboxes)

    assert reach(RIPPLE) > max(reach(other) for other in OTHERS)
    sky = load_stage("sky_ruins")
    sweet = next(
        p for p in range(80, 300, 2) if move_kills(sky, RIPPLE, ROOK, "fsmash", p, gap=2.0)
    )
    assert 125 <= sweet <= 145, "the far end is the sweet spot"


# --- specials ---------------------------------------------------------------------------------


def test_bubble_jet_pushes_without_ever_knocking_out() -> None:
    match, ripple, rook = duel(gap=3.0, damage=250.0)
    run(match, SPECIAL + neutral(40))
    assert rook.damage > 250.0, "it hit"
    assert rook.pos.x > X + 3.0, "pushed away"
    assert rook.in_play, "set knockback never KOs"
    assert ripple.state is not StateId.HELPLESS


def test_bubble_jet_is_over_by_its_thirtieth_frame() -> None:
    """Zoning back (D-086): Ripple acts again on frame 30 of Bubble Jet (33 before)."""
    match, ripple, _ = duel(gap=3.0)
    run(match, SPECIAL + neutral(28))
    assert ripple.state is StateId.ATTACK, "still in its end lag on frame 29"
    run(match, neutral(1))
    assert ripple.state is not StateId.ATTACK, "free on frame 30"


def test_tide_pool_lands_along_the_stick_and_becomes_a_puddle() -> None:
    match, ripple, _ = duel(gap=7.5)
    pool = lay_pool(match, Dir8.SW)
    offset = pool.pos - ripple.pos
    along = Dir8.SW.world
    assert offset.x * along.x + offset.y * along.y > 3.5
    assert pool.bursting and pool.pos.z == pytest.approx(0.05, abs=0.01)


def test_a_puddle_slows_and_slides_an_opponent_but_never_its_owner() -> None:
    match, ripple, rook = duel(gap=7.5)
    pool = lay_pool(match)
    stand_in(match, rook, pool)
    run(match, [NEUTRAL, NEUTRAL])
    field = pool.hitbox.field
    assert field is not None
    assert rook.speed_scale == field.slow
    assert rook.traction_scale == pytest.approx(field.traction)
    stand_in(match, ripple, pool)
    place(match, rook, X + 7.5, Y)
    run(match, [NEUTRAL, NEUTRAL])
    assert ripple.speed_scale == 1.0 and ripple.traction_scale == 1.0
    assert rook.speed_scale == 1.0, "out of the puddle it is free again"


def test_a_slowed_opponent_runs_slower() -> None:
    distances = []
    for wet in (False, True):
        match, _, rook = duel(gap=7.5)
        if wet:
            stand_in(match, rook, lay_pool(match))
        else:
            run(match, neutral(61))
        start = rook.pos.x
        for _ in range(10):
            match.tick([NEUTRAL, WALK_TOWARD_RIPPLE])
        distances.append(start - rook.pos.x)
    assert distances[1] < distances[0] * 0.75


def test_a_puddle_never_slows_a_teammate() -> None:
    match, _, rook = duel(gap=7.5, rules=MatchRules(stocks=None, teams=(1, 1)))
    stand_in(match, rook, lay_pool(match))
    run(match, [NEUTRAL, NEUTRAL])
    assert rook.speed_scale == 1.0


def test_puddles_do_not_stack() -> None:
    match, _, rook = duel(gap=7.5)
    first = lay_pool(match)
    run(match, neutral(30))
    second = lay_pool(match)
    assert len(pools(match)) == 2
    assert (first.pos - second.pos).length() < 0.5, "both on the same spot"
    stand_in(match, rook, first)
    run(match, [NEUTRAL, NEUTRAL])
    field = first.hitbox.field
    assert field is not None and rook.speed_scale == field.slow


def test_a_third_puddle_dries_up_the_oldest() -> None:
    match, _, _ = duel(gap=7.5)
    laid = [lay_pool(match, stick) for stick in (Dir8.SE, Dir8.SW, Dir8.NE)]
    run(match, neutral(30))
    assert pools(match) == laid[1:]


def test_a_puddle_dries_up_after_six_seconds() -> None:
    match, _, _ = duel(gap=7.5)
    lay_pool(match)
    run(match, neutral(330))
    assert pools(match)
    run(match, neutral(60))
    assert not pools(match)


def test_a_field_lifts_on_a_stage_without_mechanics() -> None:
    match, _, rook = duel(gap=7.5)
    pool = lay_pool(match)
    stand_in(match, rook, pool)
    run(match, [NEUTRAL, NEUTRAL])
    assert rook.traction_scale < 1.0
    pool.alive = False
    run(match, [NEUTRAL, NEUTRAL])
    assert rook.traction_scale == 1.0 and rook.speed_scale == 1.0


def test_upwell_erupts_every_puddle_and_uses_them_up() -> None:
    match, _, rook = duel(gap=7.5)
    lay_pool(match, Dir8.SW)
    pool = lay_pool(match, Dir8.SE)
    stand_in(match, rook, pool)
    rook.damage = 60.0
    run(match, DOWN_SPECIAL)
    top = rook.pos.z
    for _ in range(30):
        match.tick([NEUTRAL, NEUTRAL])
        top = max(top, rook.pos.z)
    assert not pools(match), "every puddle erupted"
    assert rook.damage == pytest.approx(60.0 + 13.0 * FRESH_BONUS), "the geyser, at full damage"
    assert top > 1.0, "launched upward"


def test_upwell_with_no_puddle_rises_in_front() -> None:
    match, _, _ = duel(gap=1.0)
    hit: list[HitEvent] = []
    run(match, DOWN_SPECIAL)
    for _ in range(25):
        match.tick([NEUTRAL, NEUTRAL])
        hit += [e for e in match.events if isinstance(e, HitEvent) and e.attacker == 0]
    assert [e.move_id for e in hit] == ["dspecial"]
    assert hit[0].damage == pytest.approx(13.0 * FRESH_BONUS * UPWELL_DRY_MULT), "weaker"


def test_the_dry_geyser_knocks_rook_out_later_than_the_up_smash() -> None:
    """D-086: the geyser in front was a stronger up smash (151%), so Ripple's KOs never
    needed a puddle. Now only a geyser at a puddle has Upwell's full power."""
    stage = load_stage("sky_ruins")
    percent = kill_percent(stage, RIPPLE, ROOK, "dspecial")
    up_smash = kill_percent(stage, RIPPLE, ROOK, "usmash")
    assert percent is not None and up_smash is not None
    assert up_smash < percent <= 200


def test_riptide_rises_and_leaves_ripple_helpless() -> None:
    match, ripple, _ = duel(gap=6.0)
    start_move(match, ripple, "uspecial")
    top = ripple.pos.z
    for _ in range(24):
        match.tick([NEUTRAL, NEUTRAL])
        top = max(top, ripple.pos.z)
    assert top > 2.0
    run(match, neutral(30))
    assert ripple.state in (StateId.HELPLESS, StateId.LAND) or ripple.grounded


# --- the data ---------------------------------------------------------------------------------


def test_a_field_belongs_only_to_a_projectile() -> None:
    import tomllib

    from isofightr.data.move_loader import parse_move
    from isofightr.data.validation import DataError

    text = """
id = "jab1"
kind = "jab"
total = 10
faf = 11
[[windows]]
frames = "2-3"
  [[windows.hitboxes]]
  id = 0
  offset = [0.5, 0.0, 1.0]
  radius = 0.4
  damage = 2.0
  angle = 70
  field = { radius = 1.0, slow = 0.5 }
"""
    with pytest.raises(DataError, match="field"):
        parse_move(tomllib.loads(text), source="test")


def test_only_a_field_may_hit_nobody() -> None:
    import tomllib

    from isofightr.data.move_loader import parse_move
    from isofightr.data.paths import CHARACTERS_DIR
    from isofightr.data.validation import DataError

    path = CHARACTERS_DIR / "ripple" / "moves" / "sspecial.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    parse_move(data, source=str(path))
    del data["projectiles"][0]["burst"]["field"]
    with pytest.raises(DataError, match="hits"):
        parse_move(data, source=str(path))


def test_a_match_without_a_field_hashes_as_before() -> None:
    """Fields add nothing to the state hash: two matches that differ only in a field nobody
    stands in hash alike."""
    hashes = []
    for slow in (0.55, 1.0):
        sspecial = RIPPLE.moves["sspecial"]
        projectile = sspecial.projectiles[0]
        assert projectile.burst is not None and projectile.burst.field is not None
        burst = replace(projectile.burst, field=replace(projectile.burst.field, slow=slow))
        moves = dict(RIPPLE.moves)
        moves["sspecial"] = replace(sspecial, projectiles=(replace(projectile, burst=burst),))
        match, _, _ = duel(first=replace(RIPPLE, moves=moves), gap=7.5)
        lay_pool(match, Dir8.SW)
        run(match, neutral(60))
        hashes.append(match.state_hash())
    assert hashes[0] == hashes[1]
