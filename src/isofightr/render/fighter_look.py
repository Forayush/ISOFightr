"""Decides how a fighter's sprite looks this frame, from sim state.

Plan note "03 - Isometric World and Rendering" ("Fighter sprite selection", "Hit flash",
"Hitlag shake", "Charge flash"). A character with packed sprites shows an animation pose
(:mod:`isofightr.render.anim_select`) in its costume; one without keeps the placeholder
capsule's three poses (standing, tumbling and lying down). Reads the fighter; never changes it.

Pure Python (no ``arcade``), so it is unit tested without a window.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final

from isofightr.data.sprite_sheet import AnimInfo
from isofightr.render.anim_select import AnimChoice, select_anim
from isofightr.render.crouch_motion import CrouchTrack, crouch_choice
from isofightr.render.hurt_motion import HurtTrack, hurt_choice, placeholder_spin
from isofightr.sim.combat.constants import GETUP_FRAMES
from isofightr.sim.combat.hitbox import low_profile
from isofightr.sim.fighter import NO_TEAM, Fighter, StateId
from isofightr.sim.input_frame import Dir8
from isofightr.sim.math3d import Vec3

HITLAG_SHAKE_PIXELS: Final[int] = 1
HITLAG_SHAKE_STEPS: Final[tuple[tuple[int, int], ...]] = ((16, 3), (8, 2))
"""``(hitlag at least, pixels)``: a longer freeze shakes its victim harder (D-059)."""
HITLAG_SHAKE_FLIP_FRAMES: Final[int] = 1
"""The victim's sprite hops between +1 and -1 px every this many frames of hitlag."""
CHARGE_THROB_PERIOD: Final[int] = 8
CHARGE_THROB_FRAMES: Final[int] = 2
"""A charging fighter is drawn in the warm tint for this many frames of every period
(decision D-079: it was solid white every other 3 frames, a 10 Hz strobe)."""
STATIC_CRACKLE_PERIOD: Final[int] = 30
STATIC_CRACKLE_FRAMES: Final[int] = 2
"""A full static meter flickers into the warm tint for 2 frames in every 30 (D-083)."""
QUARTER_TURNS: Final[int] = 4
QUARTER_TURN_DEGREES: Final[int] = 90
ROLL_SPIN_FRAMES: Final[int] = 4
ROLLING_STATES: Final[frozenset[StateId]] = frozenset(
    {StateId.ROLL, StateId.TECH_ROLL, StateId.GETUP_ROLL, StateId.LEDGE_ROLL}
)
"""States drawn as a spinning capsule until rolls have animations."""
PHASE_PULSE_FRAMES: Final[int] = 4
"""An intangible fighter is drawn in the spectral tint for this many frames, then in its
costume for as many (decision D-079: it used to vanish); steady with reduce flashing."""
DIZZY_WOBBLE: Final[tuple[int, ...]] = (-1, 0, 1, 0)
DIZZY_WOBBLE_FRAMES: Final[int] = 6


class Pose(Enum):
    """The placeholder poses."""

    STAND = "stand"
    TUMBLE = "tumble"
    DOWN = "down"
    CROUCH = "crouch"
    """Shorter: crouching or in a down tilt (decision D-069)."""


@dataclass(frozen=True, slots=True)
class FighterLook:
    """How to draw a fighter this frame."""

    pose: Pose = Pose.STAND
    spin_degrees: int = 0
    """How far the placeholder capsule is turned on screen, counterclockwise (a tumble's
    pitch, a roll's quarter turns)."""
    flash: bool = False
    """Draw the sprite solid white."""
    offset_x: int = 0
    """Sideways sprite offset in native pixels (hitlag shake, dizzy wobble)."""
    hidden: bool = False
    """Skip the sprite this frame. Nothing sets it since decision D-079 (no fighter vanishes
    any more), but the renderer still honours it."""
    dim: bool = False
    """Draw the sprite darkened (helpless)."""
    phase: bool = False
    """Draw the sprite in the spectral tint: hits cannot touch the fighter (D-079)."""
    glow: bool = False
    """Draw the sprite in the warm tint: a charge's throb (D-079)."""
    sprite: AnimChoice | None = None
    """The animation pose to draw; ``None`` draws the placeholder capsule."""
    costume: int = 0
    character: str = ""
    """Whose sprites ``sprite`` refers to."""
    direction: Dir8 | None = None
    """The sheet direction to draw ``sprite`` in, or ``None`` for the fighter's facing (a
    flying or tumbling fighter is drawn by its travel, decision D-066)."""
    afterimages: tuple[tuple[Vec3, int], ...] = ()
    """Fading copies of the fighter along a hard launch's path: where each stands and how
    opaque it is, nearest first (``BattleEffects.afterimages``, decision D-066)."""


DEFAULT_LOOK: Final[FighterLook] = FighterLook()


def costume_index(color_index: int, team_play: bool, costumes: int) -> int:
    """Return the costume worn by a player of ``color_index`` (its team's in team play).

    In a free-for-all player 1 wears costume 0 (the character's default) and the others the
    costume of their player colour; in a team match everyone wears their team's colour.
    Costumes 1 to 4 are red, blue, yellow and green, in player-colour order (plan note
    "09 - Art Direction", "Palette swaps").
    """
    if not team_play and color_index == 0:
        return 0
    return (1 + color_index) % max(costumes, 1)


def costume_for(fighter: Fighter, costumes: int) -> int:
    """Return the costume a fighter wears (see :func:`costume_index`)."""
    return costume_index(fighter.color_index, fighter.team != NO_TEAM, costumes)


def hitlag_shake_pixels(hitlag: int) -> int:
    """Return how far a victim's sprite shakes for a hit with this much hitlag."""
    for at_least, pixels in HITLAG_SHAKE_STEPS:
        if hitlag >= at_least:
            return pixels
    return HITLAG_SHAKE_PIXELS


def fighter_look(
    fighter: Fighter,
    frame: int,
    flash_frames: int = 0,
    anims: Mapping[str, AnimInfo] | None = None,
    costume: int = 0,
    reduce_flashing: bool = False,
    hit_hitlag: int = 0,
    hurt: HurtTrack | None = None,
    afterimages: tuple[tuple[Vec3, int], ...] = (),
    crouch: CrouchTrack | None = None,
) -> FighterLook:
    """Return a fighter's look.

    Args:
        fighter: the fighter to draw.
        frame: the match frame, which times the blinks and the shake.
        flash_frames: ticks of hit flash left for this fighter (from ``BattleEffects``).
        anims: the character's animations, if it has packed sprites.
        costume: the costume to draw them in.
        reduce_flashing: the accessibility setting: no white flash or charge throb, and an
            intangible fighter is held in the spectral tint instead of shimmering.
        hit_hitlag: the hitlag of the hit the fighter is frozen by (from ``BattleEffects``):
            the longer the freeze, the bigger the shake.
        hurt: the fighter's hit-pose track (``BattleEffects.hurt``): with it a hit shows the
            freeze, flinch, damage-fly and tumble poses of decision D-066.
        afterimages: the fading copies to draw behind a hard launch (passed through).
        crouch: the fighter's crouch track (``BattleEffects.crouch``): with it a crouch out of
            a down tilt skips its drop and standing up shows the rise (decision D-069).
    """
    pose, spin = Pose.STAND, 0
    if fighter.state is StateId.TUMBLE:
        pose = Pose.TUMBLE
        spin = placeholder_spin(fighter, hurt)
    elif fighter.state is StateId.KNOCKDOWN or (
        fighter.state is StateId.GETUP and fighter.state_frame <= GETUP_FRAMES // 2
    ):
        pose = Pose.DOWN
    elif fighter.state in ROLLING_STATES:
        pose = Pose.TUMBLE
        turns = (fighter.state_frame // ROLL_SPIN_FRAMES) % QUARTER_TURNS
        spin = turns * QUARTER_TURN_DEGREES
    elif low_profile(fighter):
        pose = Pose.CROUCH

    charging = fighter.state is StateId.ATTACK and fighter.charge_frames > 0
    throb = charging and frame % CHARGE_THROB_PERIOD < CHARGE_THROB_FRAMES
    static = fighter.character.static
    crackle = (
        static is not None
        and fighter.static_charge >= static.max
        and frame % STATIC_CRACKLE_PERIOD < STATIC_CRACKLE_FRAMES
    )  # a full static meter crackles (decision D-083)
    # Only the victim shakes: it is the one with a launch waiting for hitlag to end.
    shaking = fighter.hitlag > 0 and fighter.launch is not None
    offset = 0
    if shaking:
        left = (frame // HITLAG_SHAKE_FLIP_FRAMES) % 2 == 0
        pixels = hitlag_shake_pixels(hit_hitlag)
        offset = -pixels if left else pixels
    elif fighter.state is StateId.DIZZY:
        offset = DIZZY_WOBBLE[(frame // DIZZY_WOBBLE_FRAMES) % len(DIZZY_WOBBLE)]
    phase_on = reduce_flashing or (frame // PHASE_PULSE_FRAMES) % 2 == 0
    sprite, direction = None, None
    if anims is not None:
        chosen = hurt_choice(fighter, hurt, anims)
        if chosen is None:
            sprite = crouch_choice(fighter, crouch, anims) or select_anim(fighter, anims)
        else:
            sprite = AnimChoice(chosen.anim, chosen.pose, exact=True)
            direction = chosen.direction
    return FighterLook(
        pose,
        spin,
        flash_frames > 0 and not reduce_flashing,
        offset,
        dim=fighter.state is StateId.HELPLESS,
        phase=fighter.intangible and phase_on,
        glow=(throb or crackle) and not reduce_flashing,
        sprite=sprite,
        costume=costume,
        character="" if anims is None else fighter.character.id,
        direction=direction,
        afterimages=afterimages,
    )
