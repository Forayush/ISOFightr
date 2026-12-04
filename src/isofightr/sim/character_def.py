"""Immutable character data: what a ``fighter.toml`` loads into.

Plan note "07 - Fighter State Machine and Move Data" ("Character data format"). A ``Fighter``
holds one :class:`CharacterDef` plus its own mutable runtime state. The TOML reading and
validation live in :mod:`isofightr.data.character_loader`.
Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Self

from isofightr.sim.math3d import Vec3
from isofightr.sim.move_def import FrameRange, MoveDef
from isofightr.sim.move_def import ThrowDef as ThrowDef  # defined with the moves (D-085)


@dataclass(frozen=True, slots=True)
class MovementStats:
    """Movement numbers, in world units and frames (plan note "04 - Movement and Physics")."""

    walk_speed: float
    """Ground speed at full stick tilt without dashing, in units per frame."""
    dash_speed: float
    """Speed of the initial dash burst."""
    dash_frames: int
    """Length of the initial dash before it becomes a run."""
    run_speed: float
    traction: float
    """Ground deceleration per frame when not driving."""
    jumpsquat: int
    """Grounded frames between pressing jump and leaving the ground."""
    full_hop_vz: float
    short_hop_vz: float
    double_jump_vz: float
    air_jumps: int
    air_accel: float
    """Horizontal acceleration per frame toward the stick while airborne."""
    air_speed: float
    """Cap on self-controlled horizontal air speed (a circle, not per axis)."""
    air_friction: float
    """Horizontal deceleration per frame while airborne with the stick neutral."""
    gravity: float
    max_fall: float
    fast_fall: float
    land_lag: int
    """Frames of landing lag after a normal (non-attacking) landing."""


@dataclass(frozen=True, slots=True)
class HurtboxDef:
    """The vertical capsule that can be hit, relative to the feet."""

    radius: float
    z0: float
    """Height of the capsule's lowest point above the feet."""
    z1: float
    """Height of the capsule's highest point above the feet."""

    def lowered(self, share: float) -> HurtboxDef:
        """Return a capsule as wide and as low as this one whose top is at ``share`` of its
        height above ``z0``, never lower than a sphere (the default crouch, decision D-069)."""
        top = self.z0 + share * (self.z1 - self.z0)
        return HurtboxDef(self.radius, self.z0, max(top, self.z0 + 2 * self.radius))


@dataclass(frozen=True, slots=True)
class BodyStats:
    """Body dimensions used for stage collision and for being hit."""

    radius: float
    """Environment collision radius on the ground plane."""
    height: float
    """Height from the feet to the top of the head."""
    hurtbox: HurtboxDef
    shield_radius_max: float
    """Radius of the shield sphere at full shield HP."""
    crouch_hurtbox: HurtboxDef
    """The capsule while crouching or in a move's low-profile frames (decision D-069)."""


@dataclass(frozen=True, slots=True)
class GrabDef:
    """One kind of grab (standing or dash): when and where the grab box is out."""

    frames: FrameRange
    total: int
    offset: Vec3
    """Centre of the grab sphere in fighter-local space: forward, left, up."""
    radius: float
    slide: float
    """Forward speed until the grab box is gone (dash grab), in units per frame."""


@dataclass(frozen=True, slots=True)
class PummelDef:
    """The small hit a grabber can deal while holding."""

    damage: float
    cooldown: int
    """Frames before the next pummel."""


@dataclass(frozen=True, slots=True)
class GrabSet:
    """A character's grabs and throws (``[grab]`` and ``[throws]`` in ``fighter.toml``)."""

    standing: GrabDef
    dash: GrabDef
    pummel: PummelDef
    forward: ThrowDef
    back: ThrowDef
    up: ThrowDef
    down: ThrowDef


@dataclass(frozen=True, slots=True)
class MoveSet:
    """Which move each input slot uses (plan note 07, ``[moveset]``). Values are move ids."""

    jab: tuple[str, ...]
    """The jab chain, in order."""
    ftilt: str
    utilt: str
    dtilt: str
    dash_attack: str
    fsmash: str
    usmash: str
    dsmash: str
    nair: str
    fair: str
    bair: str
    uair: str
    dair: str
    getup_attack: str
    ledge_attack: str
    nspecial: str
    sspecial: str
    uspecial: str
    dspecial: str
    taunt: str

    def all_ids(self) -> tuple[str, ...]:
        """Return every move id the moveset refers to."""
        singles = (
            self.ftilt,
            self.utilt,
            self.dtilt,
            self.dash_attack,
            self.fsmash,
            self.usmash,
            self.dsmash,
            self.nair,
            self.fair,
            self.bair,
            self.uair,
            self.dair,
            self.getup_attack,
            self.ledge_attack,
            self.nspecial,
            self.sspecial,
            self.uspecial,
            self.dspecial,
            self.taunt,
        )
        return (*self.jab, *singles)


CPU_RANGES: Final[tuple[str, ...]] = ("close", "mid", "far")
"""The distances a ``[cpu] range`` may name."""


@dataclass(frozen=True, slots=True)
class CpuStyleDef:
    """The optional ``[cpu]`` table of ``fighter.toml``: how the CPU plays this character
    (decision D-071). Every value is optional; ``None`` means "from what the CPU knows of
    the character". Numbers are multipliers around 1. The sim never reads it."""

    aggression: float | None = None
    patience: float | None = None
    range: str | None = None
    """``close``, ``mid`` or ``far``: where it likes to stand in neutral."""
    grab_rate: float | None = None
    zoning: float | None = None
    """How much it likes its projectiles."""
    air_bias: float | None = None
    edgeguard_depth: float | None = None
    risk: float | None = None
    """Above 1: takes more risks (less caution)."""
    favourites: tuple[str, ...] = ()
    """Move ids it likes a little more."""
    avoid: tuple[str, ...] = ()
    """Move ids it likes a little less."""
    field_trigger: str | None = None
    """The move that sets off the character's own fields where they lie (Ripple's Upwell,
    decision D-084): the CPU uses it when a target stands in one."""


@dataclass(frozen=True, slots=True)
class StaticDef:
    """A static meter (``[static]``; decision D-083): the fighter's own hits store charge,
    which drains without fresh hits and is spent by a move with ``static_boost``."""

    max: int
    per_hit: int
    decay_frames: int
    """Frames without a fresh hit before one charge drains."""
    min_damage: float = 0.0
    """A hit stores charge only if it deals at least this much (decision D-086: three 2%
    jabs filled Volt's meter)."""


MAX_STANCES: Final[int] = 4
"""The most stances a character may have (``[[stances]]``; decision D-087)."""


@dataclass(frozen=True, slots=True)
class StanceDef:
    """One stance of a character with ``[[stances]]`` (decision D-087): which move each input
    slot starts and how the fighter moves while in it. The first stance is the character's
    own ``[moveset]`` and ``[movement]``; a move's ``stance_switch`` changes stance."""

    name: str
    moveset: MoveSet
    movement: MovementStats
    body: BodyStats
    """The character's body with this stance's hurtboxes (the capsules it is hit with)."""
    hit_theme: str = ""
    """How its hits look ("" is the character's ``hit_theme``). Presentation only."""


@dataclass(frozen=True, slots=True)
class CharacterDef:
    """Everything about a character that never changes during a match."""

    id: str
    display_name: str
    weight: float
    movement: MovementStats
    body: BodyStats
    moveset: MoveSet
    grabs: GrabSet
    moves: Mapping[str, MoveDef]
    """Every move of the character, by id."""
    archetype: str = ""
    """A few words for menus ("the heavyweight"). Text only, like ``display_name``."""
    blurb: str = ""
    """One line about the character for menus. Text only."""
    description: str = ""
    """A few sentences about the character for its card on the Fighters screen (decision
    D-077). Text only."""
    hit_theme: str = ""
    """How its hits look when their effect is ``normal`` (``config.HIT_THEMES``; "" is the
    plain look). Presentation only, like ``archetype`` (decision D-068)."""
    cpu: CpuStyleDef = CpuStyleDef()
    """How the CPU plays it (``[cpu]``; decision D-071). Read only by ``ai/``."""
    static: StaticDef | None = None
    """Its static meter, if it has one (D-083)."""
    stances: tuple[StanceDef, ...] = ()
    """Its stances, the default first (``[[stances]]``; D-087); empty for most characters."""

    def stance_for(self, move_id: str) -> int:
        """Return the first stance whose moveset starts ``move_id`` (0 when none does, or
        when the character has no stances): the stance tools measure a move in."""
        for index, stance in enumerate(self.stances):
            if move_id in stance.moveset.all_ids():
                return index
        return 0

    def all_move_ids(self) -> tuple[str, ...]:
        """Return every move id any stance's moveset refers to, the default stance's first
        and each id once (just ``moveset.all_ids()`` without stances)."""
        movesets = [stance.moveset for stance in self.stances] or [self.moveset]
        return tuple(
            dict.fromkeys(move_id for moveset in movesets for move_id in moveset.all_ids())
        )

    def stance_index(self, name: str) -> int:
        """Return the index of the stance called ``name`` (the loader checked it exists)."""
        for index, stance in enumerate(self.stances):
            if stance.name == name:
                return index
        raise KeyError(name)

    def __deepcopy__(self, memo: dict[int, object]) -> Self:
        """Character data is immutable, so a copied match (snapshots, rollback) shares it."""
        return self
