"""Ripple's special-move scripts (plan note "12 - Roster", decision D-084).

- Bubble Jet (neutral): plain data, a fast straight jet with set knockback.
- Tide Pool (side): a bubble lobbed along the stick (8-way) that bursts into a puddle, a
  projectile ``field`` that slows Ripple's opponents; the data holds it, the script aims it.
- Riptide (up): after a short windup, a rise along the stick (mostly up), then helpless.
- Upwell (down): the move's geyser rises at every puddle Ripple has out, and each puddle is
  used up; with none out, it rises in front of Ripple as the data places it.

Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from isofightr.sim.characters import MoveScript, register_script
from isofightr.sim.characters.common import aim_with_stick, fall, fly, stick
from isofightr.sim.math3d import ZERO3, Vec3

if TYPE_CHECKING:
    from isofightr.sim.fighter import Fighter
    from isofightr.sim.match import Match
    from isofightr.sim.projectile import Projectile

RIPTIDE_WINDUP: Final[int] = 4
"""Riptide hangs this many frames before it rises."""
RIPTIDE_FRAMES: Final[int] = 16
RIPTIDE_SPEED: Final[float] = 0.15
RIPTIDE_LEAN: Final[float] = 0.4
"""How much of the stick goes into Riptide's direction (the rest is straight up)."""


class TidePool(MoveScript):
    """Side special: lob the bubble along the stick."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """Face the way the stick points (8-way), so the bubble goes there."""
        aim_with_stick(fighter)


class Riptide(MoveScript):
    """Up special: a short windup, then a rise along the stick, then helpless."""

    def on_start(self, match: Match, fighter: Fighter) -> None:
        """No direction yet."""
        fighter.special_dir = ZERO3

    def on_frame(self, match: Match, fighter: Fighter) -> None:
        """Read the direction when the windup ends: up, leaning toward the stick."""
        if fighter.state_frame == RIPTIDE_WINDUP + 1:
            lean = stick(fighter) * RIPTIDE_LEAN
            fighter.special_dir = Vec3(lean.x, lean.y, 1.0).normalized()

    def motion(self, match: Match, fighter: Fighter) -> bool:
        """Hang during the windup, rise, then fall."""
        frame = fighter.state_frame
        if frame <= RIPTIDE_WINDUP:
            fighter.vel = ZERO3
            return True
        if frame <= RIPTIDE_WINDUP + RIPTIDE_FRAMES:
            fly(fighter, fighter.special_dir * RIPTIDE_SPEED)
            return True
        return fall(fighter)


def puddles(match: Match, fighter: Fighter) -> list[Projectile]:
    """Every field ``fighter`` has out, oldest first (its puddles)."""
    return [
        projectile
        for projectile in match.projectiles
        if projectile.alive
        and projectile.owner == fighter.player_index
        and projectile.hitbox.field is not None
    ]


UPWELL_DRY_MULT: Final[float] = 0.8
"""With no puddle out, the geyser in front deals this share of its damage (D-086): it was a
stronger up smash, so Ripple's KOs never needed a puddle."""


class Upwell(MoveScript):
    """Down special: a geyser at every puddle, or a weaker one in front."""

    def on_projectile(self, match: Match, fighter: Fighter, projectile: Projectile) -> None:
        """Move the geyser onto the first puddle and raise a copy on each other one; every
        puddle is used up. With none, the geyser stays in front, weaker."""
        pools = puddles(match, fighter)
        if not pools:
            projectile.damage *= UPWELL_DRY_MULT
            return
        lift = Vec3(0.0, 0.0, projectile.definition.hitbox.offset.z)
        for index, pool in enumerate(pools):
            geyser = (
                projectile
                if index == 0
                else match.spawn_projectile(fighter, projectile.definition, projectile.damage)
            )
            floor = pool.pos - Vec3(0.0, 0.0, pool.hitbox.offset.z)
            geyser.pos = floor + lift
            geyser.previous = geyser.pos
            pool.alive = False


register_script("ripple.side_special", TidePool())
register_script("ripple.up_special", Riptide())
register_script("ripple.down_special", Upwell())
