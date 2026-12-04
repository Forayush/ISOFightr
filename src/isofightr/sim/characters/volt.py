"""Volt's special-move scripts (decision D-083, plan note "12 - Roster").

- Arc Snap (neutral) and Ground Out (down): plain data with a ``static_boost``.
- Live Wire (side): a dash along the stick, intangible as it starts, that strikes on the way
  out, so it crosses up; on the ground it digs in at the end (decision D-086: Volt's low
  traction used to slide it six units further, off most stages).
- Surge (up): after a short windup, a spinning rise along the stick that carries a target up
  (autolink), then helpless.
- Ground Out (down): a burst around it; in the air it hangs while it builds (D-086).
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

LIVE_WIRE_FRAMES: Final[tuple[int, int]] = (3, 12)
LIVE_WIRE_SPEED: Final[float] = 0.32
"""About 3.2 units over the dash: through a target standing close."""
LIVE_WIRE_BRAKE: Final[float] = 0.4
"""Share of the dash's speed kept on the ground once it ends: Volt digs in (D-086). Static
no longer lengthens the dash: a longer one whiffed close up and carried Volt off the stage."""

SURGE_WINDUP: Final[int] = 3
SURGE_FRAMES: Final[int] = 16
"""Frames of the rise (12 until D-086: the CPU fell short with it more than anyone)."""
SURGE_SPEED: Final[float] = 0.24
"""Speed of the rise (0.19 until D-086)."""
SURGE_LEAN: Final[float] = 0.5
"""How far the stick tips the rise from straight up (0.35 until D-086)."""

GROUND_OUT_STALL: Final[int] = 12
"""In the air, Ground Out hangs for its first frames, through its burst (D-086: it used to
fall nine units over the move, which took Volt below the stage)."""
GROUND_OUT_DRIFT: Final[float] = 0.8
"""Share of its sideways speed it keeps each frame while it hangs."""


class LiveWire(MoveScript):
    """Side special: a dash through the opponent along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Aim with the stick (8-way)."""
        aim_with_stick(fighter)

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Dash along the facing, holding height in the air; on the ground, dig in after."""
        if dash_motion(fighter, LIVE_WIRE_FRAMES, LIVE_WIRE_SPEED):
            return True
        if fighter.state_frame == LIVE_WIRE_FRAMES[1] + 1:
            fighter.vel = fighter.vel * LIVE_WIRE_BRAKE
        return False


class Surge(MoveScript):
    """Up special: a spinning rise, mostly straight up, leaning with the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """No direction yet."""
        fighter.special_dir = ZERO3

    def on_frame(self, match: Match, fighter: Fighter) -> None:
        """Read the lean when the windup ends."""
        if fighter.state_frame == SURGE_WINDUP + 1:
            lean = stick(fighter) * SURGE_LEAN
            fighter.special_dir = Vec3(lean.x, lean.y, 1.0).normalized()

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hang in the windup, rise along the direction, then fall."""
        frame = fighter.state_frame
        if frame <= SURGE_WINDUP:
            fighter.vel = Vec3(fighter.vel.x * 0.5, fighter.vel.y * 0.5, 0.0)
            return True
        if frame <= SURGE_WINDUP + SURGE_FRAMES:
            fly(fighter, fighter.special_dir * SURGE_SPEED)
            return True
        return fall(fighter)


class GroundOut(MoveScript):
    """Down special: in the air it hangs while the burst builds, then falls as usual."""

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hold height (and slow down) for its first frames in the air."""
        if fighter.grounded or fighter.state_frame > GROUND_OUT_STALL:
            return False
        drift = GROUND_OUT_DRIFT
        fighter.vel = Vec3(fighter.vel.x * drift, fighter.vel.y * drift, 0.0)
        fighter.fast_falling = False
        return True


register_script("volt.side_special", LiveWire())
register_script("volt.up_special", Surge())
register_script("volt.down_special", GroundOut())
