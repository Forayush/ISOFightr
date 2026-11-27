"""Dust and ground rings (decision D-079): what feet and landings throw up.

A burst is a few puffs, each a small outlined cloud with its own path: thrown back by a
dash, ahead by a skid, sideways by a jump, out in a ring by a landing, and slowing as it
rises and fades. Puffs are coloured by the stage's dust ramp (``Stage.dust``: stone, sand,
snow...) and stand in the world, sorted with the fighters by the depth sorter, so dust behind
a fighter's feet stays behind them (before D-079 a pair of white ovals was drawn over
everything). Rings lie on the ground as decals.

Everything is a function of the burst and the puff's age; the jitter is a hash of the
burst's number, never ``random`` (the effects replay the same every time).

Pure Python (no ``arcade``), so it is unit tested without a window.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from isofightr.sim.math3d import Vec2, Vec3

DEFAULT_DUST: Final[str] = "stone"
"""The dust of a stage that names none."""
DUST_FRAMES: Final[int] = 5
"""Pictures in a puff's life: it swells, holds, thins and breaks up."""
DUST_DRAG: Final[float] = 0.86
"""A puff keeps this share of its speed from one tick to the next."""
SCREEN_ACROSS: Final[Vec2] = Vec2(math.sqrt(0.5), -math.sqrt(0.5))
"""The world direction that runs straight across the screen, left to right."""
TOWARD_CAMERA: Final[Vec2] = Vec2(math.sqrt(0.5), math.sqrt(0.5))
RING_FRAMES: Final[int] = 5
RING_FRAME_TICKS: Final[int] = 3
GOLDEN_TURN: Final[float] = 2.399963


@dataclass(frozen=True, slots=True)
class Burst:
    """How one kind of action throws dust: ``count`` puffs ``offset`` units from the feet
    (behind, ahead or around them), moving ``speed`` units a tick that way and ``rise`` up,
    of ``sizes`` (0 small to 2 big, by puff), living ``lifetime`` ticks."""

    count: int
    offset: float
    speed: float
    rise: float
    sizes: tuple[int, ...]
    lifetime: int
    spread: float = 0.15
    """How far apart the puffs are, across the direction they are thrown."""
    around: bool = False
    """Thrown out in a ring around the feet, not along one direction."""


BURSTS: Final[dict[str, Burst]] = {
    "footfall": Burst(1, 0.3, 0.012, 0.006, (0,), 14),
    "kick": Burst(3, 0.4, 0.04, 0.012, (1, 1, 0), 18),
    "skid": Burst(2, 0.35, 0.03, 0.008, (1, 0), 16),
    "turn": Burst(3, 0.35, 0.03, 0.01, (1, 0, 0), 16, around=True),
    "hop": Burst(2, 0.45, 0.03, 0.006, (1, 1), 14, around=True),
    "land": Burst(4, 0.5, 0.026, 0.005, (0, 1, 0, 1), 15, around=True),
    "heavy": Burst(6, 0.55, 0.042, 0.012, (2, 1, 2, 1, 2, 1), 20, around=True),
    "slam": Burst(8, 0.6, 0.055, 0.016, (2,), 24, around=True),
    "tech": Burst(4, 0.45, 0.03, 0.01, (0, 1), 12, around=True),
}
"""Every kind of dust burst (decision D-079)."""


@dataclass(slots=True)
class DustPuff:
    """One puff of dust standing in the world."""

    puff_id: int
    position: Vec3
    """Where it started (its bottom)."""
    velocity: Vec3
    """Its speed on its first tick, in units a tick; it slows by ``DUST_DRAG``."""
    size: int
    ramp: str
    lifetime: int
    surface: float
    """The ground it never sinks below."""
    age: int = 0

    @property
    def at(self) -> Vec3:
        """Where it is now: its speed decays, so it drifts and settles."""
        travelled = (1.0 - DUST_DRAG**self.age) / (1.0 - DUST_DRAG)
        moved = self.position + self.velocity * travelled
        return Vec3(moved.x, moved.y, max(moved.z, self.surface))

    @property
    def frame(self) -> int:
        """Which of its pictures shows: it swells, holds, thins and breaks up."""
        return min(self.age * DUST_FRAMES // max(self.lifetime, 1), DUST_FRAMES - 1)

    @property
    def done(self) -> bool:
        return self.age >= self.lifetime


@dataclass(slots=True)
class GroundRing:
    """A ring spreading on the ground under a landing, a slam, a bounce or a tech."""

    ring_id: int
    position: Vec3
    """On the surface it lies on."""
    style: str
    """``"dust"`` (a landing or a bounce), ``"shock"`` (a slam) or ``"tech"``."""
    ramp: str
    age: int = 0

    @property
    def frame(self) -> int:
        return min(self.age // RING_FRAME_TICKS, RING_FRAMES - 1)

    @property
    def done(self) -> bool:
        return self.age >= RING_FRAMES * RING_FRAME_TICKS


def jitter(seed: int, index: int) -> float:
    """A repeatable number in [-1, 1) for puff ``index`` of burst ``seed`` (SplitMix64)."""
    value = (seed * 0x9E3779B97F4A7C15 + index * 0xBF58476D1CE4E5B9 + 1) & (2**64 - 1)
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & (2**64 - 1)
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & (2**64 - 1)
    value ^= value >> 31
    return (value % 2**24) / 2**23 - 1.0


def burst(
    kind: str, feet: Vec3, direction: Vec2, ramp: str, seed: int, first_id: int
) -> list[DustPuff]:
    """Return the puffs of a ``kind`` of burst at ``feet``.

    ``direction`` is the way the dust is thrown (a unit vector on the ground: behind a
    dash, ahead of a skid); bursts ``around`` the feet ignore it. ``seed`` numbers the burst
    (its jitter) and ``first_id`` is the first puff's id.
    """
    shape = BURSTS[kind]
    across = Vec2(-direction.y, direction.x)
    puffs = []
    for index in range(shape.count):
        wobble = jitter(seed, index)
        if shape.around:
            turn = (index + 0.5 * wobble) * 2.0 * math.pi / shape.count + seed * GOLDEN_TURN
            way = SCREEN_ACROSS * math.cos(turn) + TOWARD_CAMERA * math.sin(turn)
            side = 0.0
        else:
            way = direction
            side = (index - (shape.count - 1) / 2) * shape.spread * 2.0 + wobble * 0.05
        start = feet.xy + way * shape.offset + across * side
        speed = shape.speed * (1.0 + 0.25 * wobble)
        rise = shape.rise * (1.0 + 0.3 * jitter(seed, index + 17))
        puffs.append(
            DustPuff(
                first_id + index,
                Vec3(start.x, start.y, feet.z),
                Vec3(way.x * speed, way.y * speed, rise),
                shape.sizes[index % len(shape.sizes)],
                ramp,
                shape.lifetime + round(2 * wobble),
                feet.z,
            )
        )
    return puffs


ARRIVE_FRAME_TICKS: Final[int] = 3


@dataclass(slots=True)
class Arrival:
    """The column of light a fighter comes back in (decision D-079): it stands in the world
    just behind the respawn point, so the fighter is drawn in front of it."""

    arrival_id: int
    position: Vec3
    """Its foot, just behind the respawn point."""
    color_index: int
    age: int = 0

    @property
    def frame(self) -> int:
        from isofightr.render.vfx_art import ARRIVE_FRAMES

        return min(self.age // ARRIVE_FRAME_TICKS, ARRIVE_FRAMES - 1)

    @property
    def done(self) -> bool:
        from isofightr.render.vfx_art import ARRIVE_FRAMES

        return self.age >= ARRIVE_FRAMES * ARRIVE_FRAME_TICKS
