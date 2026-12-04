"""Tussle's special-move scripts (plan note "12 - Roster", decision D-087).

Tussle has two stances (``[[stances]]``): Spar, quick fists, and Tail, sitting back on its tail
to kick with both feet. The down specials (Sit Back, Spring Up) switch between them in data
(``stance_switch``); Pebble Punt is plain data too.

- Bounding Hook (Spar side): a hop along the stick (8-way) into a hook, once per airtime.
- Tail Spring (Tail side): a windup on the tail, then a flying dropkick along the stick.
- Skyward Bound (up, both stances): a leap leaning with the stick, a knee on the way up,
  then helpless.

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

HOOK_FRAMES: Final[tuple[int, int]] = (6, 17)
HOOK_SPEED: Final[float] = 0.16
"""About 1.9 units along the stick over the hop."""
HOOK_RISE: Final[float] = 0.11
HOOK_DROP: Final[float] = 0.02
"""The hop's upward speed falls by this each frame: it comes down where it took off."""

SPRING_FRAMES: Final[tuple[int, int]] = (11, 20)
SPRING_SPEED: Final[float] = 0.22
"""About 2.2 units along the stick."""

BOUND_WINDUP: Final[int] = 4
BOUND_FRAMES: Final[int] = 18
BOUND_SPEED: Final[float] = 0.21
BOUND_LEAN: Final[float] = 0.35
"""How much of the stick goes into the leap's direction (the rest is straight up)."""


class BoundingHook(MoveScript):
    """Spar side special: a hop along the stick into a hook."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Face the way the stick points (8-way)."""
        aim_with_stick(fighter)

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Crouch for the hop, arc along the facing, then fall."""
        first, last = HOOK_FRAMES
        frame = fighter.state_frame
        if frame < first:
            fighter.vel = Vec3(0.0, 0.0, 0.0 if fighter.grounded else min(fighter.vel.z, 0.0))
            return True
        if frame <= last:
            ahead = fighter.facing.world * HOOK_SPEED
            fly(fighter, Vec3(ahead.x, ahead.y, HOOK_RISE - HOOK_DROP * (frame - first)))
            return True
        return fall(fighter)


class TailSpring(MoveScript):
    """Tail side special: a windup on the tail, then a dropkick along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Face the way the stick points (8-way)."""
        aim_with_stick(fighter)

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hold still, fly along the facing (holding height in the air), then slide or fall."""
        return dash_motion(fighter, SPRING_FRAMES, SPRING_SPEED)


class SkywardBound(MoveScript):
    """Up special: a short windup, then a leap up, leaning with the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """No direction yet."""
        fighter.special_dir = ZERO3

    def on_frame(self, match: Match, fighter: Fighter) -> None:
        """Read the lean when the windup ends."""
        if fighter.state_frame == BOUND_WINDUP + 1:
            lean = stick(fighter) * BOUND_LEAN
            fighter.special_dir = Vec3(lean.x, lean.y, 1.0).normalized()

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Crouch in the windup, leap along the direction, then fall."""
        frame = fighter.state_frame
        if frame <= BOUND_WINDUP:
            fighter.vel = Vec3(fighter.vel.x * 0.5, fighter.vel.y * 0.5, 0.0)
            return True
        if frame <= BOUND_WINDUP + BOUND_FRAMES:
            fly(fighter, fighter.special_dir * BOUND_SPEED)
            return True
        return fall(fighter)


register_script("tussle.side_special", BoundingHook())
register_script("tussle.tail_spring", TailSpring())
register_script("tussle.up_special", SkywardBound())
