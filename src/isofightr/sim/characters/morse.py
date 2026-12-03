"""Morse's special-move scripts (plan note "12 - Roster", decision D-085).

- Bellow (neutral): plain data, a roar that reflects projectiles and shoves with set knockback.
- Haul Out (side): a lunge along the stick (8-way). On the ground the move's
  ``[command_grab]`` rides the lunge and slams whoever it catches; in the air it is a dive
  that only strikes airborne opponents. The data holds the grab and the dive; the script
  aims and moves it.
- Breach (up): after a short armored windup, a spinning leap along the stick (mostly up),
  then helpless.
- Iron Hug (down): plain data, a point-blank command grab into a suplex behind it.

Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from isofightr.sim.characters import MoveScript, register_script
from isofightr.sim.characters.common import aim_with_stick, dash_motion, fall, fly, stick
from isofightr.sim.math3d import ZERO3, Vec3

if TYPE_CHECKING:
    from isofightr.sim.fighter import Fighter
    from isofightr.sim.match import Match

HAUL_OUT_FRAMES: Final[tuple[int, int]] = (8, 18)
HAUL_OUT_SPEED: Final[float] = 0.2
"""About 2.2 units over the lunge."""

BREACH_WINDUP: Final[int] = 4
BREACH_FRAMES: Final[int] = 15
BREACH_SPEED: Final[float] = 0.2
BREACH_LEAN: Final[float] = 0.35
"""How much of the stick goes into Breach's direction (the rest is straight up)."""


class HaulOut(MoveScript):
    """Side special: a lunge along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Face the way the stick points (8-way)."""
        aim_with_stick(fighter)

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Wind up, lunge along the facing (holding height in the air), then slide."""
        return dash_motion(fighter, HAUL_OUT_FRAMES, HAUL_OUT_SPEED)


class Breach(MoveScript):
    """Up special: an armored windup, then a leap up, leaning with the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """No direction yet."""
        fighter.special_dir = ZERO3

    def on_frame(self, match: Match, fighter: Fighter) -> None:
        """Read the lean when the windup ends."""
        if fighter.state_frame == BREACH_WINDUP + 1:
            lean = stick(fighter) * BREACH_LEAN
            fighter.special_dir = Vec3(lean.x, lean.y, 1.0).normalized()

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hang in the windup, leap along the direction, then fall."""
        frame = fighter.state_frame
        if frame <= BREACH_WINDUP:
            fighter.vel = Vec3(fighter.vel.x * 0.5, fighter.vel.y * 0.5, 0.0)
            return True
        if frame <= BREACH_WINDUP + BREACH_FRAMES:
            fly(fighter, fighter.special_dir * BREACH_SPEED)
            return True
        return fall(fighter)


register_script("morse.side_special", HaulOut())
register_script("morse.up_special", Breach())
