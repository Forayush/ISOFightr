"""Nimbus's special-move scripts (plan note "12 - Roster", decision D-080).

- Hailstone (neutral): plain data, an arcing ice chunk that bursts into frost where it lands.
- Raincloud (side): a cloud placed along the stick (8-way) that hangs and drips; the data
  holds the cloud, the script only aims it.
- Puff Up (up): after a short windup, a rise along the stick (mostly up), then helpless.
- Static Nap (down): a point-blank discharge, then a nap: Nimbus cannot act until the move
  ends, falls straight down if it naps in the air, and stays asleep when it lands.

Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from isofightr.sim import physics
from isofightr.sim.characters import MoveScript, register_script
from isofightr.sim.characters.common import aim_with_stick, fall, fly, stick
from isofightr.sim.math3d import ZERO3, Vec3

if TYPE_CHECKING:
    from isofightr.sim.fighter import Fighter
    from isofightr.sim.match import Match

PUFF_WINDUP: Final[int] = 4
"""Puff Up hangs this many frames before it rises."""
PUFF_FRAMES: Final[int] = 12
PUFF_SPEED: Final[float] = 0.16
PUFF_STEER: Final[float] = 0.45
"""How much of the stick goes into Puff Up's direction (the rest is straight up)."""


class Raincloud(MoveScript):
    """Side special: puff the cloud out along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Face the way the stick points (8-way), so the cloud goes there."""
        aim_with_stick(fighter)


class PuffUp(MoveScript):
    """Up special: a short windup, then a rise along the stick, then helpless."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """No direction yet."""
        fighter.special_dir = ZERO3

    def on_frame(self, match: Match, fighter: Fighter) -> None:
        """Read the direction when the windup ends: up, leaning toward the stick."""
        if fighter.state_frame == PUFF_WINDUP + 1:
            lean = stick(fighter) * PUFF_STEER
            fighter.special_dir = Vec3(lean.x, lean.y, 1.0).normalized()

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hang during the windup, rise, then fall."""
        frame = fighter.state_frame
        if frame <= PUFF_WINDUP:
            fighter.vel = ZERO3
            return True
        if frame <= PUFF_WINDUP + PUFF_FRAMES:
            fly(fighter, fighter.special_dir * PUFF_SPEED)
            return True
        return fall(fighter)


class StaticNap(MoveScript):
    """Down special: the discharge, then the nap."""

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Asleep in the air it falls straight down, without drift; on the ground the move's
        usual motion (traction) holds it."""
        if fighter.grounded:
            return False
        physics.apply_gravity(fighter)
        fighter.vel = Vec3(0.0, 0.0, fighter.vel.z)
        return True

    def on_land(self, match: Match, fighter: Fighter) -> bool:
        """Landing does not wake it: the nap carries on until the move ends."""
        return True


register_script("nimbus.side_special", Raincloud())
register_script("nimbus.up_special", PuffUp())
register_script("nimbus.down_special", StaticNap())
