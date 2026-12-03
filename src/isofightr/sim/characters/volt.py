"""Volt's special-move scripts (decision D-083, plan note "12 - Roster").

- Arc Snap (neutral) and Ground Out (down): plain data with a ``static_boost``.
- Live Wire (side): a dash along the stick, intangible as it starts, that strikes on the way
  out, so it crosses up; the static it spends carries it further.
- Surge (up): after a short windup, a spinning rise along the stick that carries a target up
  (autolink), then helpless.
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
LIVE_WIRE_STATIC_REACH: Final[float] = 0.12
"""Each spent charge makes the dash this much longer (a share of its speed)."""

SURGE_WINDUP: Final[int] = 3
SURGE_FRAMES: Final[int] = 12
SURGE_SPEED: Final[float] = 0.19
SURGE_LEAN: Final[float] = 0.35
"""How far the stick tips the rise from straight up."""


class LiveWire(MoveScript):
    """Side special: a dash through the opponent along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Aim with the stick (8-way)."""
        aim_with_stick(fighter)

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Dash along the facing, further with static, holding height in the air."""
        speed = LIVE_WIRE_SPEED * (1.0 + LIVE_WIRE_STATIC_REACH * fighter.move_static)
        return dash_motion(fighter, LIVE_WIRE_FRAMES, speed)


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


register_script("volt.side_special", LiveWire())
register_script("volt.up_special", Surge())
