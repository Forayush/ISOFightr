"""3D hitboxes and hurtboxes, local-to-world transform, interpolated hitboxes.

Plan note "05 - Combat Core" ("Collision volumes"). All collision is spheres and capsules in
world space; nothing here knows about pixels.
Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from dataclasses import dataclass

from isofightr.sim.character_def import HurtboxDef
from isofightr.sim.fighter import Fighter, StateId
from isofightr.sim.math3d import Capsule, Vec2, Vec3, capsules_overlap
from isofightr.sim.move_def import HitboxDef


@dataclass(frozen=True, slots=True)
class ActiveHitbox:
    """A hitbox that is out this tick, in world space."""

    definition: HitboxDef
    centre: Vec3
    previous: Vec3
    """Where the centre was last tick if the hitbox was already out, else ``centre``."""

    @property
    def volume(self) -> Capsule:
        """The capsule swept from last tick's centre to this tick's (so hits cannot tunnel)."""
        return Capsule(self.previous, self.centre, self.definition.radius)


def local_to_world(pos: Vec3, facing: Vec2, offset: Vec3) -> Vec3:
    """Place a fighter-local offset (forward, left, up) in the world.

    ``world = pos + forward * f + left * s + up * z`` with ``s = (-fy, fx)``.
    """
    left = facing.perpendicular_left()
    return Vec3(
        pos.x + offset.x * facing.x + offset.y * left.x,
        pos.y + offset.x * facing.y + offset.y * left.y,
        pos.z + offset.z,
    )


def hurtbox_capsule(feet: Vec3, shape: HurtboxDef) -> Capsule:
    """Return the vertical capsule ``shape`` describes, standing on ``feet``."""
    return Capsule(
        Vec3(feet.x, feet.y, feet.z + shape.z0 + shape.radius),
        Vec3(feet.x, feet.y, feet.z + shape.z1 - shape.radius),
        shape.radius,
    )


def low_profile(fighter: Fighter) -> bool:
    """Return whether a fighter is low right now: crouching, or in its move's low-profile
    frames (a down tilt; decision D-069)."""
    if fighter.state is StateId.CROUCH:
        return True
    move = fighter.move
    frames = None if move is None else move.low_profile
    return frames is not None and fighter.state_frame in frames


def hurtbox_shape(fighter: Fighter) -> HurtboxDef:
    """Return the capsule a fighter is hit with now: the crouch capsule while it is low (see
    :func:`low_profile`), else the standing one (decision D-069), of its stance (D-087)."""
    body = fighter.body
    return body.crouch_hurtbox if low_profile(fighter) else body.hurtbox


def hurtbox(fighter: Fighter) -> Capsule:
    """Return a fighter's hurtbox: a vertical capsule above its feet."""
    return hurtbox_capsule(fighter.pos, hurtbox_shape(fighter))


def active_hitboxes(fighter: Fighter) -> list[ActiveHitbox]:
    """Return the hitboxes a fighter has out this tick, lowest id first."""
    move = fighter.move
    if move is None:
        return []
    facing = fighter.facing.world
    boxes = []
    for definition in move.active_hitboxes(fighter.state_frame):
        centre = local_to_world(fighter.pos, facing, definition.offset)
        previous = fighter.hitbox_centres.get(definition.id, centre)
        boxes.append(ActiveHitbox(definition, centre, previous))
    return boxes


def remember_hitboxes(fighter: Fighter, boxes: list[ActiveHitbox]) -> None:
    """Store this tick's hitbox centres so next tick can sweep from them."""
    fighter.hitbox_centres = {box.definition.id: box.centre for box in boxes}


def hits(box: ActiveHitbox, target: Fighter) -> bool:
    """Return whether a hitbox overlaps a fighter's hurtbox."""
    return capsules_overlap(box.volume, hurtbox(target))


def hitboxes_touch(first: ActiveHitbox, second: ActiveHitbox) -> bool:
    """Return whether two hitboxes overlap each other (for clanks)."""
    return capsules_overlap(first.volume, second.volume)


def charge_multiplier(fighter: Fighter) -> float:
    """Return the damage multiplier from charging the current smash attack."""
    move = fighter.move
    if move is None or move.charge is None:
        return 1.0
    charged = fighter.charge_frames / move.charge.max_frames
    return 1.0 + (move.charge.damage_mult - 1.0) * charged


def hit_damage(attacker: Fighter, definition: HitboxDef) -> float:
    """Return the damage a hitbox deals right now: base, times charge, times staling.

    The reply of a counter deals at least what the countered hit would have dealt, scaled.
    """
    base = max(definition.damage, attacker.counter_damage)
    return base * charge_multiplier(attacker) * attacker.move_stale * static_multiplier(attacker)


def static_multiplier(attacker: Fighter) -> float:
    """The damage multiplier of the static the current move spent (decision D-083)."""
    boost = None if attacker.move is None else attacker.move.static_boost
    if boost is None or attacker.move_static == 0:
        return 1.0
    return 1.0 + boost.damage_mult * attacker.move_static


def static_kbg(attacker: Fighter) -> float:
    """Knockback growth the static the current move spent adds (decision D-083)."""
    boost = None if attacker.move is None else attacker.move.static_boost
    if boost is None:
        return 0.0
    return boost.kbg_add * attacker.move_static
