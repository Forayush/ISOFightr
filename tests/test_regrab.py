"""No chain grabs (decision D-081, M24 group 1): a thrown fighter cannot be grabbed again until
a short grace after its throw's hitstun ends, and a fighter lying down cannot be grabbed."""

import pytest

from helpers import make_match
from isofightr.data.character_loader import list_character_ids
from isofightr.sim.combat.constants import THROW_REGRAB_GRACE
from isofightr.sim.combat.grab import can_be_grabbed
from isofightr.sim.events import GrabEvent
from isofightr.sim.fighter import StateId
from isofightr.sim.input_frame import (
    NEUTRAL_INPUT,
    VERTICAL_DOWN,
    VERTICAL_UP,
    Button,
    Dir8,
    InputFrame,
)
from isofightr.sim.match import Match
from isofightr.sim.math3d import Vec3
from isofightr.sim.states.base import change_state

THROWS = {
    "forward": InputFrame(Dir8.E.world),
    "back": InputFrame(Dir8.W.world),
    "up": InputFrame(vertical=VERTICAL_UP),
    "down": InputFrame(vertical=VERTICAL_DOWN),
}


def _pair(character: str, percent: float) -> Match:
    match = make_match("final_plateau", (character, character), stocks=None)
    grabber, victim = match.fighters
    spot = match.stage.respawn
    grabber.pos = Vec3(spot.x - 0.7, spot.y + 0.7, 0.0)
    victim.pos = Vec3(spot.x, spot.y, 0.0)
    grabber.facing, victim.facing = Dir8.E, Dir8.W
    match.set_damage(1, percent)
    return match


def _throw(match: Match, throw: InputFrame) -> None:
    """Grab, then throw on the first frame the hold allows it; return after the release."""
    grabber, victim = match.fighters
    for tick in range(60):
        if grabber.state is StateId.GRAB_HOLD:
            frame = throw if tick % 2 == 0 else NEUTRAL_INPUT
        else:
            frame = InputFrame(held=int(Button.GRAB)) if tick < 2 else NEUTRAL_INPUT
        match.tick([frame, NEUTRAL_INPUT])
        if victim.launch is not None or victim.hitstun > 0:
            return
    raise AssertionError("the throw never released")


def test_a_fighter_lying_down_cannot_be_grabbed() -> None:
    match = make_match("final_plateau", stocks=None)
    victim = match.fighters[1]
    assert can_be_grabbed(victim)
    change_state(match, victim, StateId.KNOCKDOWN)
    assert not can_be_grabbed(victim), "Smash never grabs a downed fighter"


@pytest.mark.parametrize("character", list_character_ids())
@pytest.mark.parametrize("name", list(THROWS))
def test_a_thrown_fighter_is_safe_until_a_grace_after_its_stun(character: str, name: str) -> None:
    match = _pair(character, 0.0)
    _throw(match, THROWS[name])
    victim = match.fighters[1]
    stunned_ticks = 0
    while victim.hitstun > 0 or victim.launch is not None:
        stunned_ticks += 1
        assert not can_be_grabbed(victim), f"{character} {name}: grabbable in hitstun"
        assert stunned_ticks < 300
        match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
    assert stunned_ticks > 0
    assert THROW_REGRAB_GRACE - 1 <= victim.regrab_guard <= THROW_REGRAB_GRACE
    while victim.regrab_guard > 0:
        assert not can_be_grabbed(victim), "still in the grace after its hitstun"
        guard = victim.regrab_guard
        match.tick([NEUTRAL_INPUT, NEUTRAL_INPUT])
        assert victim.regrab_guard == guard - 1, "one frame of grace a frame"
    if victim.state is not StateId.KNOCKDOWN and victim.grounded and not victim.intangible:
        assert can_be_grabbed(victim), "free to be grabbed again"


@pytest.mark.parametrize("character", list_character_ids())
def test_no_throw_chains_into_a_regrab_while_the_victim_is_stunned(character: str) -> None:
    """The measured fault: Zephyr's down throw regrabbed 16 times in a row, Bramble's 12, with
    the victim holding away every frame. Now every regrab must wait for the victim to be free."""
    for name, throw in THROWS.items():
        for percent in (0.0, 40.0, 80.0):
            match = _pair(character, percent)
            grabber, victim = match.fighters
            grabs, stunned_regrabs = 0, 0
            for tick in range(900):
                if grabber.state is StateId.GRAB_HOLD:
                    frame = throw if tick % 2 == 0 else NEUTRAL_INPUT
                else:
                    toward = (victim.pos - grabber.pos).xy
                    step = toward.normalized() * 0.7 if toward.length() > 0.8 else toward * 0.0
                    frame = InputFrame(step, held=int(Button.GRAB) if tick % 2 == 0 else 0)
                away = InputFrame(Dir8.E.world) if grabs >= 1 else NEUTRAL_INPUT
                was_stunned = victim.hitstun > 0 or victim.launch is not None
                match.tick([frame, away])
                for event in match.events:
                    if isinstance(event, GrabEvent) and event.grabber == 0 and not event.clash:
                        grabs += 1
                        if grabs > 1 and was_stunned:
                            stunned_regrabs += 1
                if not victim.in_play:
                    break
            assert stunned_regrabs == 0, f"{character} {name} at {percent}%"
