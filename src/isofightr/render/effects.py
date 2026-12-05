"""Hit feedback state: hit sparks, screen shake, hit flash and HUD pops.

Plan note "03 - Isometric World and Rendering" ("Screen shake is a render-only offset driven
by hit events", "Hit sparks scale with knockback", "Hit flash"). This is presentation state
only: it is fed by ``match.events``, advanced once per sim tick, and never read by the sim.

Pure Python (no ``arcade``), so it is unit tested without a window. Drawing is in
:mod:`isofightr.render.effect_renderer`.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from isofightr.render.crouch_motion import CrouchMotion
from isofightr.render.dust import (
    DEFAULT_DUST,
    TOWARD_CAMERA,
    Arrival,
    DustPuff,
    GroundRing,
    burst,
)
from isofightr.render.ground_items import ProjectileLooks
from isofightr.render.hit_splash import GuardSplash, HitSplash, HitSplashes, tier_of
from isofightr.render.hurt_motion import HurtMotion
from isofightr.render.iso import project
from isofightr.render.splash_art import has_art
from isofightr.render.vfx_art import (
    CRACK_ALPHAS,
    DIZZY_FRAMES,
    FX_KINDS,
    SLEEP_FRAMES,
    WHIRL_FRAMES,
    fx_lifetime,
)
from isofightr.settings import HIT_EFFECTS_FULL, HIT_EFFECTS_OFF
from isofightr.sim.combat.constants import LAUNCH_SNAP
from isofightr.sim.combat.knockback import launch_vector
from isofightr.sim.events import (
    BounceEvent,
    ClankEvent,
    CounterEvent,
    Event,
    GrabEvent,
    HazardHitEvent,
    HitEvent,
    JumpEvent,
    JumpKind,
    KoEvent,
    LandEvent,
    LaunchEvent,
    LedgeGrabEvent,
    RespawnEvent,
    ShieldBreakEvent,
    ShieldHitEvent,
    ShockwaveEvent,
    TechEvent,
    WallBounceEvent,
)
from isofightr.sim.fighter import NO_LEDGE, Fighter, Launch, StateId
from isofightr.sim.math3d import ZERO3, Vec2, Vec3
from isofightr.sim.move_def import Effect, MoveKind
from isofightr.sim.projectile import Projectile
from isofightr.sim.stage import Stage
from isofightr.ui.hud_reaction import HudReactions

# --- Dust, trails, rings and KO blasts (M8; dust and rings redone in decision D-079) ----------
EFFECT_FRAME_TICKS: Final[int] = 3
"""Ticks each frame of a trail puff is shown."""
TRAIL_FRAMES: Final[int] = 4
KO_BLAST_FRAME_TICKS: Final[int] = 5
KO_BLAST_FRAMES: Final[int] = 7
KO_FLASH_TICKS: Final[int] = 2
"""A KO flashes the screen white this many ticks, fading (decision D-079; never with
reduce flashing): the art direction's "brief screen flash", never built before."""
SHARDS: Final[int] = 8
"""Splinters a breaking shield throws (decision D-079)."""
SHARD_SPEED: Final[float] = 0.09
SHARD_RISE: Final[float] = 0.08
SHARD_GRAVITY: Final[float] = 0.012
"""How a splinter flies: out, up, and falling back (units a tick, and a tick squared)."""
CRACK_SHARDS: Final[int] = 4
"""Splinters a shield throws when a command grab takes the fighter behind it (D-085)."""
SEIZE_SHAKE_PIXELS: Final[int] = 2
"""The screen shake of a command grab taking a shield (D-085)."""
SHIELDED_STATES: Final[frozenset[StateId]] = frozenset({StateId.SHIELD, StateId.SHIELD_STUN})
"""States in which a fighter's bubble is up (a command grab through it cracks it)."""
DIZZY_TURN_TICKS: Final[int] = 3
"""Ticks between steps of the stars circling a dizzy fighter's head."""
DIZZY_ABOVE: Final[float] = 0.3
"""How far above the top of the body the stars circle, in units."""
NAPPING_SCRIPTS: Final[frozenset[str]] = frozenset({"nimbus.down_special"})
"""Moves whose fighter sleeps after its hit: z's rise over its head (decision D-080)."""
NAP_SETTLE: Final[int] = 14
"""Ticks after a nap move's last active frame before the z's start (it slumps first)."""
NAP_WAKE: Final[int] = 12
"""Ticks before a nap move ends that the z's stop (it stretches awake)."""
SLEEP_STEP_TICKS: Final[int] = 8
"""Ticks between steps of the rising z's."""
ARRIVE_BEHIND: Final[float] = 0.3
"""How far behind a respawning fighter (away from the camera) its column of light stands,
so the depth sorter draws the fighter in front of it."""
LAND_DUST_FALL_SPEED: Final[float] = 0.05
"""Landings faster than this (units per frame) raise dust."""
LAND_RING_FALL_SPEED: Final[float] = 0.22
"""Landings faster than this (a fast fall or a launch into the ground) raise a heavy burst
and send out a ring."""
RUN_DUST_EVERY: Final[int] = 8
"""A running fighter's feet kick up a puff this often (decision D-079)."""
TRAIL_MIN_SPEED: Final[float] = 0.12 * LAUNCH_SNAP
"""A fighter in hitstun moving faster than this (units per frame) leaves a smoke trail
(scaled with the launch speed, so the same launches leave one as before decision D-066)."""
TRAIL_FIERY_KNOCKBACK: Final[float] = 150.0
"""A launch this strong leaves a fiery trail (a likely KO)."""
TRAIL_EVERY: Final[int] = 3
"""Ticks between trail puffs."""
TRAIL_EVERY_FAST: Final[int] = 2
"""Ticks between trail puffs of a launch at least twice ``TRAIL_MIN_SPEED`` (decision
D-079: a faster flight leaves a denser trail)."""
TRAIL_EMBER_EVERY: Final[int] = 2
"""Every this many puffs, a fiery trail also throws an ember."""
TRAIL_EMBER_DRIFT: Final[float] = 0.012
"""How fast a fiery trail's embers drift up and off, in units a tick."""
TRAIL_BODY_HEIGHT: Final[float] = 1.2
TRAIL_BEHIND: Final[float] = 0.6
"""A trail puff starts this far behind the fighter along its flight, so it never covers
the fighter it trails (decision D-079)."""
DUST_STARTS: Final[dict[StateId, str]] = {
    StateId.DASH: "kick",
    StateId.SKID: "skid",
    StateId.RUN_TURN: "turn",
}
"""The dust burst thrown when each of these states starts (``dust.BURSTS``)."""
WADE_EVERY: Final[int] = 6
"""A fighter moving through a puddle (D-084) splashes this often, in ticks."""
WADE_RAMP: Final[str] = "spray"
"""The dust ramp of those splashes: water, whatever the stage's dust."""
WADE_MIN_SPEED: Final[float] = 0.01
"""Ground speed (units a tick) under which a fighter in a puddle does not splash."""

# --- Hit sparks ----------------------------------------------------------------------------
SPARK_TIER_KNOCKBACK: Final[tuple[float, ...]] = (40.0, 80.0, 150.0)
"""Knockback at which a spark moves up a tier: light, medium, heavy, KO."""
SPARK_FRAME_TICKS: Final[int] = 3
"""Ticks each spark animation frame is shown."""
SPARK_FRAMES: Final[int] = 3
SPARK_LIFETIME: Final[int] = SPARK_FRAME_TICKS * SPARK_FRAMES
SPARK_HITLAG_EXTRA: Final[int] = 3
"""A hit's spark outlives its hitlag by this many ticks (it holds its last, hollow frame, so
the solid frames never cover the victim for longer than before)."""

# --- Launch streaks ------------------------------------------------------------------------
STREAK_MIN_KNOCKBACK: Final[float] = 40.0
"""Launches at least this strong throw speed lines along the launch direction."""
AFTERIMAGE_MIN_KNOCKBACK: Final[float] = 150.0
"""A launch this strong leaves fading copies of the victim along its path (decision D-066)."""
AFTERIMAGE_TICKS: Final[int] = 8
"""The copies show for this many ticks after the launch."""
AFTERIMAGE_SPACING: Final[int] = 2
"""Ticks between one copy and the next along the path."""
AFTERIMAGE_ALPHAS: Final[tuple[int, ...]] = (120, 80, 45)
"""The copies' opacity, nearest the victim first; all of it fades over ``AFTERIMAGE_TICKS``."""
AFTERIMAGE_FADE_STEPS: Final[int] = 4
"""The fade goes in this many steps (each step is a picture, cached)."""
DASH_AFTERIMAGE_ALPHAS: Final[tuple[int, ...]] = (110, 70, 40)
"""The copies a fast special leaves behind its fighter (decision D-079: before, a row of
dots), nearest first."""
DASH_AFTERIMAGE_FADE: Final[int] = 6
"""Ticks the copies take to fade once the special stops moving fast."""
STREAK_FRAME_TICKS: Final[int] = 4
STREAK_FRAMES: Final[int] = 2
STREAK_ANGLES: Final[int] = 16
"""Speed lines are drawn for this many screen directions."""
CLANK_SPARK_TIER: Final[int] = 1
SHIELD_SPARK_TIER: Final[int] = 0
PARRY_SPARK_TIER: Final[int] = 2
SHIELD_BREAK_SPARK_TIER: Final[int] = 3
SMALL_SPARK_TIER: Final[int] = 0
"""Techs, wall bounces, ledge grabs and grab clashes get the smallest spark."""

# --- Screen shake --------------------------------------------------------------------------
SHAKE_MIN_KNOCKBACK: Final[float] = 40.0
"""Hits weaker than this shake the screen by ``SHAKE_LIGHT_PIXELS`` only."""
SHAKE_LIGHT_PIXELS: Final[int] = 1
SHAKE_KNOCKBACK_PER_PIXEL: Final[float] = 50.0
SHAKE_MAX_PIXELS: Final[int] = 4
SHAKE_BASE_FRAMES: Final[int] = 6
SHAKE_FRAMES_PER_PIXEL: Final[int] = 3
SHAKE_FLIP_TICKS: Final[int] = 2
"""The shake direction flips every this many ticks."""
KO_SHAKE_PIXELS: Final[int] = 4
SHOCKWAVE_SHAKE_PIXELS: Final[int] = 2
SHIELD_BREAK_SHAKE_PIXELS: Final[int] = 3
PARRY_SHAKE_PIXELS: Final[int] = 2

# --- Flash and HUD pop ---------------------------------------------------------------------
HIT_FLASH_FRAMES: Final[int] = 2
"""The impact flash: the victim is solid white for this many ticks from the moment a hit
lands, however long the freeze (decision D-066; the rest of the freeze shows the impact
pose)."""
COUNTER_FLASH_FRAMES: Final[int] = 2
"""A fighter whose counter caught a hit is drawn white for this many ticks: as long as a
hit's flash (decision D-079; it was 6), then the gold pop and glint carry it."""
HUD_POP_FRAMES: Final[int] = 10
"""The damage number jumps for this many ticks after a hit."""
HUD_POP_DAMAGE_PER_PIXEL: Final[float] = 4.0
HUD_POP_MAX_PIXELS: Final[int] = 4
COMBO_LINGER_TICKS: Final[int] = 60

# --- Move effects (decision D-060) ---------------------------------------------------------
PROJECTILE_HIT_RADIUS: Final[float] = 1.5
"""A projectile that ends this close to a hit or a block this tick ended on that hit."""
EMBER_RISE: Final[float] = 0.01
"""Embers shed by a fire projectile drift up this fast, in units per tick."""
CHARGE_GLOW_FORWARD: Final[float] = 0.55
CHARGE_GLOW_HEIGHT: Final[float] = 1.35
"""Where a charge glows: in front of the fighter, about hand height."""
CHARGE_GLOW_LEVELS: Final[int] = 4
CHARGE_PULSE_TICKS: Final[int] = 3
GATHER_EVERY: Final[int] = 3
"""A charge draws a spark in toward the hand this often (two at once from half charge)."""
GATHER_REACH: Final[float] = 0.95
"""How far from the hand a gathering spark starts, in units (across the screen and up)."""
GATHER_TURN: Final[float] = 2.399963
"""Radians between one gathering spark's start and the next (the golden angle)."""
CHARACTER_FAMILIES: Final[dict[str, str]] = {
    "rook": "pale",
    "bramble": "stone",
    "zephyr": "wind",
    "mote": "rune",
    "nimbus": "pale",  # cloud and frost (D-080)
    "volt": "gold",  # static (D-083)
    "ripple": "pale",  # water (D-084)
    "morse": "pale",  # spray and ice (D-085)
    "tussle": "stone",  # pebbles and dust (D-087)
}
"""Colour family of each character's own move effects (others get the default)."""
DEFAULT_FAMILY: Final[str] = "pale"
SCREEN_ACROSS: Final[Vec2] = Vec2(math.sqrt(0.5), -math.sqrt(0.5))
"""The world direction that runs straight across the screen, left to right."""
DUST_IDS_PER_BURST: Final[int] = 16
"""Puff ids per dust burst: a burst's puffs are numbered from its number times this."""
SPECIAL_TRAIL_SPEED: Final[float] = 0.16
"""A special that moves its fighter at least this far per tick leaves a trail."""
SPECIAL_DUST_EVERY: Final[int] = 6
"""A grounded dash kicks up dust this often."""
BODY_CENTRE_HEIGHT: Final[float] = 1.2
"""Where effects around a fighter's body are centred, in units above its feet."""
WHIRL_SPIN_TICKS: Final[int] = 2
GLINT_PULSE_TICKS: Final[int] = 4
VINE_LINK_SPACING: Final[float] = 0.22
"""Distance between the links of a tether vine, in units."""
VINE_MAX_LINKS: Final[int] = 40
DIVE_STREAK_SPEED: Final[float] = 0.12
"""A fighter diving at least this fast in a down special trails streaks above it."""
DIVE_STREAK_EVERY: Final[int] = 3
ELEMENT_EXTRAS: Final[dict[Effect, tuple[str, str]]] = {
    Effect.SLASH: ("slash", "pale"),
    Effect.FIRE: ("ember", "fire"),
    Effect.DARKNESS: ("implode", "rune"),
}
"""An extra effect on top of the spark for hits of an element: ``(kind, family)``."""
EMBER_SPRAY: Final[tuple[tuple[float, float], ...]] = ((0.02, 0.03), (-0.02, 0.035), (0.0, 0.045))
"""Sideways and upward drift of the embers a fire hit throws, in units per tick."""
CRACK_TICKS: Final[int] = 96
"""How long a ground crack stays, fading out."""
CRACK_MOVES: Final[frozenset[str]] = frozenset({"quake_land"})
"""Moves whose first frame cracks the ground under the fighter."""
"""A finished string's count stays on the HUD this long."""


def spark_tier(knockback: float) -> int:
    """Return the spark size tier for a hit: 0 light, 1 medium, 2 heavy, 3 KO strength."""
    return sum(knockback >= threshold for threshold in SPARK_TIER_KNOCKBACK)


@dataclass(slots=True)
class Spark:
    """One hit spark, at a fixed point in the world."""

    position: Vec3
    tier: int
    effect: Effect
    age: int = 0
    lifetime: int = SPARK_LIFETIME

    @property
    def frame(self) -> int:
        """Which animation frame to show (a long-lived spark holds its last one)."""
        return min(self.age // SPARK_FRAME_TICKS, SPARK_FRAMES - 1)


def napping(fighter: Fighter) -> bool:
    """Whether a fighter is asleep in a nap move (after its hit, before it stretches awake;
    decision D-080)."""
    move = fighter.move
    if fighter.state is not StateId.ATTACK or move is None or not fighter.in_play:
        return False
    if move.script not in NAPPING_SCRIPTS or not move.windows:
        return False
    awake_until = move.windows[-1].frames.last + NAP_SETTLE
    return awake_until < fighter.state_frame < move.total - NAP_WAKE


@dataclass(slots=True)
class Fx:
    """A small move effect (decision D-060): a burst, a glow, a particle. ``kind`` is its
    shape and ``family`` its colours (see ``vfx_art.build_fx``); it may drift."""

    kind: str
    position: Vec3
    family: str = "pale"
    variant: int = 0
    velocity: Vec3 = ZERO3
    """World units per tick."""
    age: int = 0
    gravity: float = 0.0
    """How fast it falls faster, in units a tick squared (a shield's splinters)."""

    @property
    def frame(self) -> int:
        """Which animation frame to show."""
        frames, ticks = FX_KINDS[self.kind]
        return min(self.age // ticks, frames - 1)

    @property
    def at(self) -> Vec3:
        """Where it is now."""
        moved = self.position + self.velocity * float(self.age)
        if self.gravity:
            moved = moved - Vec3(0.0, 0.0, self.gravity * self.age * (self.age + 1) / 2)
        return moved


@dataclass(slots=True)
class Decal:
    """A mark left on the ground (a crack). Drawn in the world's depth order."""

    decal_id: int
    position: Vec3
    """On the surface it lies on."""
    age: int = 0

    @property
    def fade(self) -> int:
        """How far it has faded: 0 fresh, up to ``len(CRACK_ALPHAS) - 1``."""
        return min(self.age * len(CRACK_ALPHAS) // CRACK_TICKS, len(CRACK_ALPHAS) - 1)


@dataclass(slots=True)
class _Seen:
    """What a projectile looked like when last observed."""

    position: Vec3
    age: int
    lifetime: int
    family: str
    styled: bool
    decal: bool
    owner: int = 0


@dataclass(slots=True)
class ComboReadout:
    """The string of hits a player is taking (or just took), for the HUD's combo counter."""

    hits: int
    damage: float
    linger: int = COMBO_LINGER_TICKS
    """Ticks left to show it; refreshed every tick while the string is live."""


@dataclass(slots=True)
class Streak:
    """Speed lines thrown along a launch, as seen on screen."""

    position: Vec3
    angle: int
    """Screen direction index, 0 to ``STREAK_ANGLES`` - 1, counter-clockwise from right."""
    age: int = 0

    @property
    def frame(self) -> int:
        """Which animation frame to show."""
        return min(self.age // STREAK_FRAME_TICKS, STREAK_FRAMES - 1)


@dataclass(slots=True)
class TrailPuff:
    """One puff of a launched fighter's smoke trail."""

    position: Vec3
    fiery: bool
    age: int = 0

    @property
    def frame(self) -> int:
        """Which animation frame to show."""
        return min(self.age // EFFECT_FRAME_TICKS, TRAIL_FRAMES - 1)


@dataclass(slots=True)
class KoBlast:
    """The beam where a fighter left through a blast zone, pointing back at the stage."""

    player: int
    position: Vec3
    """Where the blast zone was crossed."""
    normal: Vec3
    """Outward normal of the crossed face: the beam points the other way."""
    age: int = 0

    @property
    def frame(self) -> int:
        """Which animation frame to show."""
        return min(self.age // KO_BLAST_FRAME_TICKS, KO_BLAST_FRAMES - 1)


@dataclass(slots=True)
class ScreenShake:
    """A decaying camera offset, in whole native pixels, back and forth along a direction on
    screen: up and down unless a launch aims it (decision D-066)."""

    amplitude: int = 0
    frames: int = 0
    age: int = 0
    direction: tuple[float, float] = (0.0, 1.0)
    """A unit vector on screen (y up) the shake moves along."""

    def start(self, pixels: int) -> None:
        """Begin a shake of ``pixels``, unless a stronger one is still running."""
        pixels = min(pixels, SHAKE_MAX_PIXELS)
        if pixels <= 0 or pixels < self.current():
            return
        self.amplitude = pixels
        self.frames = SHAKE_BASE_FRAMES + pixels * SHAKE_FRAMES_PER_PIXEL
        self.age = 0
        self.direction = (0.0, 1.0)

    def aim(self, screen_x: float, screen_y: float) -> None:
        """Shake along a direction on screen (a launch's), if it has one."""
        length = math.hypot(screen_x, screen_y)
        if length > 0.0:
            self.direction = (screen_x / length, screen_y / length)

    def tick(self) -> None:
        """Advance by one sim tick."""
        if self.age < self.frames:
            self.age += 1

    def current(self) -> int:
        """Return the size of the shake right now, in pixels (it fades out linearly)."""
        if self.age >= self.frames:
            return 0
        remaining = self.frames - self.age
        return max(1, round(self.amplitude * remaining / self.frames))

    @property
    def offset(self) -> tuple[int, int]:
        """The camera offset for this frame."""
        size = self.current()
        sign = 1 if (self.age // SHAKE_FLIP_TICKS) % 2 == 0 else -1
        dx, dy = self.direction
        return (round(dx * size) * sign, round(dy * size) * sign)


def shake_pixels(knockback: float) -> int:
    """Return how hard a hit of ``knockback`` shakes the screen, in pixels."""
    if knockback < SHAKE_MIN_KNOCKBACK:
        return SHAKE_LIGHT_PIXELS
    return min(SHAKE_MAX_PIXELS, max(1, round(knockback / SHAKE_KNOCKBACK_PER_PIXEL)))


def hit_flash_ticks(hitlag: int) -> int:
    """Return how long a hit with this hitlag flashes its target white: the same short
    impact flash whatever the freeze (decision D-066)."""
    return HIT_FLASH_FRAMES


def spark_lifetime(hitlag: int) -> int:
    """Return how many ticks a hit's spark lives: at least as long as the freeze."""
    return max(SPARK_LIFETIME, hitlag + SPARK_HITLAG_EXTRA)


def streak_angle(launch: Launch) -> int:
    """Return the screen direction index of a launch (before DI)."""
    direction = launch_vector(launch.heading, launch.elevation)
    screen_x, screen_y = project(direction.x, direction.y, direction.z)
    turn = math.atan2(screen_y, screen_x) / (2.0 * math.pi)
    return round(turn * STREAK_ANGLES) % STREAK_ANGLES


def _small_burst(event: Event) -> tuple[str, str]:
    """The small burst (an effect kind and family) for an event that gets the smallest
    spark with hit effects off (decision D-079): a tech flashes, a wall bounce knocks up
    stone, a ledge grab glints, a grab clash clanks."""
    if isinstance(event, TechEvent):
        return ("tech", "pale")
    if isinstance(event, WallBounceEvent):
        return ("burst_hit", "stone")
    if isinstance(event, LedgeGrabEvent):
        return ("catch", "pale")
    return ("clank", "pale")


def _small_spark_at(event: Event) -> Vec3 | None:
    """Return where an event gets the smallest spark, or ``None`` if it gets none: a tech,
    wall bounce, ledge grab, grab clash, or a projectile ending."""
    if isinstance(event, GrabEvent):
        return event.position if event.clash else None
    if isinstance(event, TechEvent | WallBounceEvent | LedgeGrabEvent):
        return event.position
    return None


@dataclass(slots=True)
class BattleEffects:
    """Everything the battle scene shows in reaction to hits."""

    sparks: list[Spark] = field(default_factory=list)
    shake: ScreenShake = field(default_factory=ScreenShake)
    flash: dict[int, int] = field(default_factory=dict)
    """Ticks of white flash left, by player index."""
    hud_pop: dict[int, tuple[int, int]] = field(default_factory=dict)
    """``(ticks left, pixels)`` of damage-number pop, by player index."""
    puffs: list[DustPuff] = field(default_factory=list)
    """Dust standing in the world (decision D-079), sorted with the fighters."""
    trails: list[TrailPuff] = field(default_factory=list)
    rings: list[GroundRing] = field(default_factory=list)
    """Rings spreading on the ground (decision D-079), drawn as ground items."""
    dust_ramp: str = DEFAULT_DUST
    """The stage's dust (``Stage.dust``), learned in ``observe``."""
    _bursts: int = 0
    """Dust bursts and rings so far: numbers each one (its puffs' ids and jitter)."""
    _families: dict[int, str] = field(default_factory=dict)
    """Each player's colour family, learned in ``observe`` (for their air-jump rings)."""
    blasts: list[KoBlast] = field(default_factory=list)
    streaks: list[Streak] = field(default_factory=list)
    fx: list[Fx] = field(default_factory=list)
    """Move effects: bursts, glows and particles (decision D-060)."""
    _projectiles: dict[int, _Seen] = field(default_factory=dict)
    _hit_points: list[Vec3] = field(default_factory=list)
    """Where hits and blocks landed this tick: a projectile that ends there ended on a hit."""
    _charged: dict[int, bool] = field(default_factory=dict)
    """Whether each player's charge was already full, to pop once when it fills."""
    decals: list[Decal] = field(default_factory=list)
    """Ground marks (cracks), given to the world renderer as ground items."""
    _next_decal: int = 0
    _last_pos: dict[int, Vec3] = field(default_factory=dict)
    _dashing: dict[int, bool] = field(default_factory=dict)
    """Whether each player's special was already moving it fast last tick."""
    _stances: dict[int, int] = field(default_factory=dict)
    """Each stance character's stance last tick (decision D-087)."""
    _struck: set[int] = field(default_factory=set)
    """Players that took a hit this tick (to glint armour that absorbed it)."""
    combos: dict[int, ComboReadout] = field(default_factory=dict)
    """The string each player is taking, by the victim's player index (plan note 13)."""
    _hit_damage: dict[int, float] = field(default_factory=dict)
    """Damage of this tick's hits by target, until ``observe`` adds it to a string."""
    hit_hitlag: dict[int, int] = field(default_factory=dict)
    """The hitlag of the last hit each player took: sizes the victim's shake."""
    ticks: int = 0
    _launches: dict[int, Launch] = field(default_factory=dict)
    """The pending launch last seen on each player, to notice a new one."""
    hurt: HurtMotion = field(default_factory=HurtMotion)
    """Each fighter's hit pose and body turn (decisions D-066, D-067), for ``fighter_look``."""
    crouch: CrouchMotion = field(default_factory=CrouchMotion)
    """Each fighter's crouch drop and rise (decision D-069), for ``fighter_look``."""
    _paths: dict[int, list[Vec3]] = field(default_factory=dict)
    """Where each fighter launched hard has been since the launch (for its afterimages)."""
    _tick_events: list[Event] = field(default_factory=list)
    """This tick's events, until ``observe`` hands them to ``hurt`` (its hits describe a
    freeze: where the hit landed, how hard it was, its effect)."""
    arrivals: list[Arrival] = field(default_factory=list)
    """Columns of light where fighters came back (decision D-079), standing in the world."""
    ko_flash: int = 0
    """Ticks of a KO's screen flash left (decision D-079)."""
    _colours: dict[int, int] = field(default_factory=dict)
    """Each player's colour, learned in ``observe`` (for their respawn's light)."""
    _dash_paths: dict[int, list[Vec3]] = field(default_factory=dict)
    """Where each fighter moving fast in a special has been (its afterimages, D-079)."""
    _dash_fading: dict[int, int] = field(default_factory=dict)
    """Ticks each finished dash's afterimages have been fading."""
    _states: dict[int, tuple[StateId, Vec3]] = field(default_factory=dict)
    """Each player's state and place as last observed: a command grab (a grab made from a
    move) that takes a fighter in its shield cracks the shield (decision D-085)."""
    hit_effects: str = HIT_EFFECTS_FULL
    """How hits look (``settings.HIT_EFFECTS``, decision D-068): ``off`` is the spark and the
    launch streak as they were before the hit splash; ``minimal`` and ``full`` show a hit
    splash instead, without and with its dispersal."""
    splashes: HitSplashes = field(default_factory=HitSplashes)
    """The hit splashes (decision D-068), unless hit effects are off."""
    reactions: HudReactions = field(default_factory=HudReactions)
    """How the player cards react to hits (decision D-068, group 4), unless hit effects are
    off."""
    _ripples: list[GuardSplash] = field(default_factory=list)
    """This tick's blocks, until ``observe`` has found where on the bubble each landed and
    started its ripple there."""

    def consume(self, events: Iterable[Event]) -> None:
        """React to one tick's sim events."""
        events = list(events)
        self._tick_events.extend(events)
        self.splashes.dispersal = self.hit_effects == HIT_EFFECTS_FULL
        for event in events:
            if isinstance(event, HitEvent | ShieldHitEvent | HazardHitEvent):
                self._hit_points.append(event.position)
                self._struck.add(event.target)
            if isinstance(event, HazardHitEvent) and event.blocked:
                if self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(Spark(event.position, CLANK_SPARK_TIER, Effect.NORMAL))
                else:
                    self.splashes.guard(event)
            elif isinstance(event, HitEvent | HazardHitEvent):
                if self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(
                        Spark(
                            event.position,
                            spark_tier(event.knockback),
                            event.effect,
                            lifetime=spark_lifetime(event.hitlag),
                        )
                    )
                else:
                    self.splashes.hit(event)
                extra = ELEMENT_EXTRAS.get(event.effect)
                if extra is not None and self._shows_extra(event.effect):
                    kind, family = extra
                    self.fx.append(Fx(kind, event.position, family))
                    if kind == "ember":
                        for index, (dx, dz) in enumerate(EMBER_SPRAY):
                            drift = Vec3(dx, -dx, dz)
                            self.fx.append(Fx(kind, event.position, family, index, drift))
                if event.damage > 0:
                    taken = self._hit_damage.get(event.target, 0.0)
                    self._hit_damage[event.target] = taken + event.damage
                    self.shake.start(shake_pixels(event.knockback))
                    self.hit_hitlag[event.target] = event.hitlag
                    self.flash[event.target] = hit_flash_ticks(event.hitlag)
                    pixels = 1 + round(event.damage / HUD_POP_DAMAGE_PER_PIXEL)
                    self.hud_pop[event.target] = (HUD_POP_FRAMES, min(pixels, HUD_POP_MAX_PIXELS))
                    if self.hit_effects != HIT_EFFECTS_OFF:
                        self.reactions.contact(event.target, event.hitlag)
            elif isinstance(event, LaunchEvent):
                if self.hit_effects != HIT_EFFECTS_OFF:
                    self._react_to_launch(event, self.splashes.launch(event))
            elif isinstance(event, ClankEvent):
                if self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(Spark(event.position, CLANK_SPARK_TIER, Effect.NORMAL))
                else:
                    self.fx.append(Fx("clank", event.position, "gold"))
            elif isinstance(event, ShieldHitEvent):
                if self.hit_effects == HIT_EFFECTS_OFF:
                    tier = PARRY_SPARK_TIER if event.parried else SHIELD_SPARK_TIER
                    self.sparks.append(Spark(event.position, tier, Effect.ICE))
                    self.fx.append(Fx("ripple", event.position, "pale"))
                else:  # an arc along the bubble, or a parry's ring (D-068, group 3)
                    guard = self.splashes.guard(event)
                    if not event.parried:  # the bubble ripples where the arc is
                        self._ripples.append(guard)
                if event.parried:
                    self.shake.start(PARRY_SHAKE_PIXELS)
            elif isinstance(event, ShieldBreakEvent):
                if self.hit_effects == HIT_EFFECTS_OFF:
                    spark = Spark(event.position, SHIELD_BREAK_SPARK_TIER, Effect.ICE)
                    self.sparks.append(spark)
                else:  # the event is at the feet; the bubble was round the body
                    self._shatter(event.position + Vec3(0.0, 0.0, BODY_CENTRE_HEIGHT))
                self.shake.start(SHIELD_BREAK_SHAKE_PIXELS)
            elif isinstance(event, CounterEvent):
                self.flash[event.player] = COUNTER_FLASH_FRAMES
                self.shake.start(PARRY_SHAKE_PIXELS)
                if self.hit_effects == HIT_EFFECTS_OFF:
                    spark = Spark(event.position, PARRY_SPARK_TIER, Effect.NORMAL)
                    self.sparks.append(spark)
                else:
                    self.fx.append(Fx("clank", event.position, "gold"))
                self.fx.append(Fx("pop", event.position, "gold"))
            elif isinstance(event, KoEvent):
                self.shake.start(KO_SHAKE_PIXELS)
                self.ko_flash = KO_FLASH_TICKS
                self.flash.pop(event.player, None)
                self.blasts.append(KoBlast(event.player, event.position, event.normal))
            elif isinstance(event, LandEvent):
                if event.fall_speed >= LAND_DUST_FALL_SPEED:
                    big = event.fall_speed >= LAND_RING_FALL_SPEED
                    self._dust("heavy" if big else "land", event.position)
                    if big:
                        self._ring(event.position, "dust")
            elif isinstance(event, JumpEvent) and event.kind is not JumpKind.AIR:
                self._dust("hop", event.position)
            elif isinstance(event, BounceEvent):
                self._dust("land", event.position)
                self._ring(event.position, "dust")
            elif isinstance(event, JumpEvent):
                family = self._families.get(event.player, "wind")
                self.fx.append(Fx("air_ring", event.position, family))
            elif isinstance(event, RespawnEvent):
                colour = self._colours.get(event.player, event.player)
                back = TOWARD_CAMERA * -ARRIVE_BEHIND
                at = event.position + Vec3(back.x, back.y, 0.0)
                self.arrivals.append(Arrival(self._bursts, at, colour))
                self._bursts += 1
            elif isinstance(event, GrabEvent) and self._cracks_shield(event):
                at = self._states[event.target][1] + Vec3(0.0, 0.0, BODY_CENTRE_HEIGHT)
                if self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(Spark(at, SHIELD_SPARK_TIER, Effect.ICE))
                else:
                    self._shatter(at, CRACK_SHARDS)
                self.shake.start(SEIZE_SHAKE_PIXELS)
            elif isinstance(event, ShockwaveEvent):
                self._ring(event.position, "shock")
                self._dust("slam", event.position)
                self.shake.start(SHOCKWAVE_SHAKE_PIXELS)
            else:
                point = _small_spark_at(event)
                if point is None:
                    pass
                elif self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(Spark(point, SMALL_SPARK_TIER, Effect.NORMAL))
                else:
                    kind, family = _small_burst(event)
                    self.fx.append(Fx(kind, point, family))
                if isinstance(event, TechEvent) and not event.wall:
                    self._ring(event.position, "tech")
                    self._dust("tech", event.position)

    def set_hit_effects(self, mode: str) -> None:
        """Switch the "Hit effects" setting mid-match (the training menu): splashes and card
        reactions in progress are dropped when it goes off."""
        if mode == self.hit_effects:
            return
        self.hit_effects = mode
        if mode == HIT_EFFECTS_OFF:
            self.splashes.clear()
            self.reactions.clear()
            self._ripples = []

    def _react_to_launch(self, event: LaunchEvent, launched: list[HitSplash]) -> None:
        """Tell the HUD a fighter was launched: at the tier of the heaviest splash that
        launch dispersed (the knockback's band if none was resolved), by its attacker."""
        resolved = [splash for splash in launched if splash.resolved]
        if resolved:
            heaviest = max(resolved, key=lambda splash: splash.tier)
            tier, attacker = heaviest.tier, heaviest.attacker
        else:
            tier, attacker = tier_of(event.knockback, False, False, False), None
        self.reactions.launch(event.target, tier, attacker)

    def _shows_extra(self, effect: Effect) -> bool:
        """Whether a hit of ``effect`` gets D-060's element extra: always with hit effects
        off; otherwise only until its theme's splash has art of its own (which folds it in)."""
        return self.hit_effects == HIT_EFFECTS_OFF or not has_art(effect.value)

    def observe(
        self, fighters: Iterable[Fighter], stage: Stage | None = None, frame: int | None = None
    ) -> None:
        """Add the effects that come from what fighters are doing rather than from events:
        dust when a dash, skid or run turn starts, and the smoke trail of a launch. ``frame``
        is the match frame (the hit poses hash it; the effects' own tick count without it)."""
        fighters = list(fighters)
        match_frame = self.ticks if frame is None else frame
        if stage is not None:
            self.dust_ramp = stage.dust or DEFAULT_DUST
        self.hurt.step(fighters, self._tick_events, match_frame)
        self.crouch.step(fighters)
        self._tick_events = []
        if self.hit_effects != HIT_EFFECTS_OFF:
            self.splashes.observe(fighters, stage, match_frame)
            for guard in self._ripples:
                self.fx.append(Fx("ripple", guard.surface or guard.position, "pale"))
            self._ripples = []
        for fighter in fighters:
            self._observe_launch(fighter)
            self._observe_path(fighter)
            self._observe_combo(fighter)
            self._observe_charge(fighter)
            self._observe_special(fighter, stage)
            self._observe_stance(fighter)
            self._families[fighter.player_index] = CHARACTER_FAMILIES.get(
                fighter.character.id, DEFAULT_FAMILY
            )
            self._colours[fighter.player_index] = fighter.color_index
            self._states[fighter.player_index] = (fighter.state, fighter.pos)
            if fighter.state is StateId.DIZZY and fighter.in_play:
                pos = fighter.pos
                head = pos.z + fighter.character.body.height + DIZZY_ABOVE
                spin = (self.ticks // DIZZY_TURN_TICKS) % DIZZY_FRAMES
                self.fx.append(Fx("dizzy", Vec3(pos.x, pos.y, head), "gold", spin))
            if napping(fighter):
                pos = fighter.pos
                head = pos.z + fighter.character.body.height * 0.75
                step = (fighter.state_frame // SLEEP_STEP_TICKS) % SLEEP_FRAMES
                self.fx.append(Fx("sleep", Vec3(pos.x, pos.y, head), "pale", step))
            self._observe_feet(fighter)
            speed = fighter.kb_vel.length()
            launched = fighter.hitstun > 0 and speed >= TRAIL_MIN_SPEED
            every = TRAIL_EVERY_FAST if speed >= 2 * TRAIL_MIN_SPEED else TRAIL_EVERY
            if launched and self.ticks % every == 0:
                pos = fighter.pos
                fiery = fighter.last_knockback >= TRAIL_FIERY_KNOCKBACK
                behind = fighter.kb_vel * (-TRAIL_BEHIND / speed)
                at = Vec3(pos.x, pos.y, pos.z + TRAIL_BODY_HEIGHT) + behind
                self.trails.append(TrailPuff(at, fiery))
                if fiery and len(self.trails) % TRAIL_EMBER_EVERY == 0:
                    drift = Vec3(0.0, 0.0, TRAIL_EMBER_DRIFT)
                    self.fx.append(Fx("ember", at, "fire", len(self.trails) % 3, drift))

    def observe_projectiles(
        self, projectiles: Iterable[Projectile], looks: ProjectileLooks
    ) -> None:
        """Follow the projectiles in flight: a burst where one appears, whatever it sheds as
        it flies, and a burst where it ends, by cause. The cause is read from what was seen
        (its lifetime ran out, a hit landed next to it, or else it struck the ground), so the
        sim's events need no extra fields. Call once per tick, after ``consume``."""
        alive: dict[int, _Seen] = {}
        for projectile in projectiles:
            if not projectile.alive or projectile.bursting:
                continue
            style = looks.style(projectile)
            family = "pale" if style is None else style.family
            seen = _Seen(
                projectile.pos,
                projectile.age,
                projectile.lifetime,
                family,
                style is not None,
                style is not None and style.decal,
            )
            alive[projectile.id] = seen
            seen.owner = projectile.owner
            before = self._projectiles.get(projectile.id)
            if before is not None and before.owner != projectile.owner:
                self.fx.append(Fx("burst_hit", projectile.pos, "wind"))  # it was reflected
            if before is None:
                if style is not None and not style.decal:
                    self.fx.append(Fx("muzzle", projectile.pos, family))
            elif style is not None and style.sheds and projectile.age % style.shed_every == 0:
                drift = ZERO3
                if style.sheds == "ember":
                    drift = Vec3(0.0, 0.0, EMBER_RISE)
                self.fx.append(Fx(style.sheds, projectile.previous, family, velocity=drift))
        for projectile_id, seen in self._projectiles.items():
            if projectile_id in alive:
                continue
            if not seen.styled:
                if self.hit_effects == HIT_EFFECTS_OFF:
                    self.sparks.append(Spark(seen.position, SMALL_SPARK_TIER, Effect.NORMAL))
                else:
                    self.fx.append(Fx("burst_hit", seen.position, "pale"))
                continue
            self.fx.append(Fx(self._end_kind(seen), seen.position, seen.family))
        self._projectiles = alive

    def _end_kind(self, seen: _Seen) -> str:
        """Return the burst for a projectile that just ended, by what ended it."""
        near = PROJECTILE_HIT_RADIUS
        if any((point - seen.position).length() <= near for point in self._hit_points):
            return "burst_hit"
        if seen.age + 1 >= seen.lifetime:
            return "burst_fade"
        return "burst_hit" if seen.decal else "burst_ground"

    def _observe_charge(self, fighter: Fighter) -> None:
        """A glow at the hands while a move charges (growing with it), a ring pop when the
        charge fills, and a steady glow while a charge is stored for later."""
        player = fighter.player_index
        move = fighter.move
        charging = move is not None and move.charge is not None and fighter.charge_frames > 0
        if not charging and fighter.stored_charge <= 0:
            self._charged.pop(player, None)
            return
        facing = fighter.facing.world
        pos = fighter.pos
        hand = Vec3(
            pos.x + facing.x * CHARGE_GLOW_FORWARD,
            pos.y + facing.y * CHARGE_GLOW_FORWARD,
            pos.z + CHARGE_GLOW_HEIGHT,
        )
        pulse = (self.ticks // CHARGE_PULSE_TICKS) % 2
        if not charging or move is None or move.charge is None:
            self.fx.append(Fx("glow", hand, "fire", variant=pulse))
            return
        family = "fire" if move.projectiles and move.kind is MoveKind.SPECIAL else "gold"
        if fighter.character.id == "rook" and move.kind is MoveKind.SPECIAL:
            family = "pale"
        share = min(fighter.charge_frames / move.charge.max_frames, 1.0)
        level = min(CHARGE_GLOW_LEVELS - 1, int(share * CHARGE_GLOW_LEVELS))
        self.fx.append(Fx("glow", hand, family, variant=level * 2 + pulse))
        if share < 1.0 and fighter.charge_frames % GATHER_EVERY == 0:
            self._gather(hand, family, fighter.charge_frames, 2 if share >= 0.5 else 1)
        full = share >= 1.0
        if full and not self._charged.get(player, False):
            self.fx.append(Fx("pop", hand, family))
        self._charged[player] = full

    def _cracks_shield(self, event: GrabEvent) -> bool:
        """Whether a grab was a command grab (its grabber was in a move) that took a fighter
        in its shield (decision D-085): read from the states last observed, so the event
        needs no field."""
        grabber = self._states.get(event.grabber)
        target = self._states.get(event.target)
        if event.clash or grabber is None or target is None:
            return False
        return grabber[0] is StateId.ATTACK and target[0] in SHIELDED_STATES

    def _shatter(self, at: Vec3, shards: int = SHARDS) -> None:
        """A shield breaking (decision D-079): a ring pops and splinters of it fly out and
        fall, all round. A command grab cracks one with fewer splinters (D-085)."""
        self.fx.append(Fx("pop", at, "pale"))
        for index in range(shards):
            turn = 2.0 * math.pi * index / shards
            out = SCREEN_ACROSS * math.cos(turn) + TOWARD_CAMERA * math.sin(turn)
            velocity = Vec3(out.x * SHARD_SPEED, out.y * SHARD_SPEED, SHARD_RISE)
            self.fx.append(Fx("shard", at, "pale", index % 4, velocity, gravity=SHARD_GRAVITY))

    def screen_flash(self) -> int:
        """How strong the screen flash is now (``EffectRenderer``'s white veil): a critical
        hit's (decision D-068) or a KO's (D-079), never with reduce flashing."""
        if self.splashes.calm:
            return 0
        return max(self.splashes.screen_flash(), self.ko_flash)

    def _observe_feet(self, fighter: Fighter) -> None:
        """Dust from the feet (decision D-079): a kick when a dash starts, a spray when a
        skid starts, a burst on a run turn, and a puff every few steps of a run."""
        facing = fighter.facing.world
        start = DUST_STARTS.get(fighter.state)
        if start is not None and fighter.state_frame == 1:
            self._dust(start, fighter.pos, -facing if start == "kick" else facing)
        elif (
            fighter.state is StateId.RUN
            and fighter.grounded
            and fighter.state_frame % RUN_DUST_EVERY == 0
        ):
            self._dust("footfall", fighter.pos, -facing)
        wading = fighter.speed_scale < 1.0 and fighter.grounded
        moving = fighter.vel.xy.length() >= WADE_MIN_SPEED
        if wading and moving and fighter.state_frame % WADE_EVERY == 0:
            self._dust("footfall", fighter.pos, -facing, WADE_RAMP)  # a puddle's splash (D-084)

    @staticmethod
    def _away(pos: Vec3, last: Vec3) -> Vec2:
        """The ground direction from ``pos`` back to ``last`` (behind a moving fighter)."""
        back = last.xy - pos.xy
        length = back.length()
        return back * (1.0 / length) if length > 1e-9 else Vec2(-1.0, 0.0)

    def _dust(
        self, kind: str, feet: Vec3, direction: Vec2 | None = None, ramp: str | None = None
    ) -> None:
        """Throw a burst of the stage's dust (``dust.BURSTS``) from ``feet`` (or of another
        ``ramp``, such as a puddle's spray)."""
        way = direction if direction is not None else SCREEN_ACROSS
        first = self._bursts * DUST_IDS_PER_BURST
        colours = self.dust_ramp if ramp is None else ramp
        self.puffs.extend(burst(kind, feet, way, colours, self._bursts, first))
        self._bursts += 1

    def _ring(self, at: Vec3, style: str) -> None:
        """Send a ring out on the ground (``"dust"``, ``"shock"`` or ``"tech"``)."""
        self.rings.append(GroundRing(self._bursts, at, style, self.dust_ramp))
        self._bursts += 1

    def _gather(self, hand: Vec3, family: str, charged: int, count: int) -> None:
        """Sparks drawn in toward a charging hand (decision D-079): each starts on a circle
        around it, across the screen and up, and reaches it as it fades."""
        lifetime = fx_lifetime("gather")
        for index in range(count):
            turn = (charged // GATHER_EVERY * count + index) * GATHER_TURN
            across, up = math.cos(turn) * GATHER_REACH, math.sin(turn) * GATHER_REACH
            offset = Vec3(across * SCREEN_ACROSS.x, across * SCREEN_ACROSS.y, up)
            self.fx.append(Fx("gather", hand + offset, family, velocity=offset * (-1 / lifetime)))

    def _observe_special(self, fighter: Fighter, stage: Stage | None) -> None:
        """The effects of a special move itself (decision D-060): a trail and bursts for any
        special that moves its fighter fast, a wind ring while a move reflects, a glint
        while it counters or its armour absorbs a hit, the vine of a tether, streaks above a
        dive, and a crack where a slam lands."""
        player = fighter.player_index
        pos = fighter.pos
        last = self._last_pos.get(player, pos)
        self._last_pos[player] = pos
        struck = player in self._struck
        move = fighter.move
        family = CHARACTER_FAMILIES.get(fighter.character.id, DEFAULT_FAMILY)
        centre = Vec3(pos.x, pos.y, pos.z + BODY_CENTRE_HEIGHT)
        special = move is not None and move.kind is MoveKind.SPECIAL and fighter.hitlag == 0
        fast = special and (pos - last).length() >= SPECIAL_TRAIL_SPEED
        was_fast = self._dashing.get(player, False)
        if fast:
            start = Vec3(last.x, last.y, last.z + BODY_CENTRE_HEIGHT)
            if not was_fast:
                self.fx.append(Fx("burst_fade", start, family))
                if fighter.grounded or pos.z > last.z:
                    self._dust("kick", last, self._away(pos, last))
            self._dash_paths.setdefault(player, []).append(pos)
            self._dash_fading.pop(player, None)
            if fighter.grounded and self.ticks % SPECIAL_DUST_EVERY == 0:
                self._dust("footfall", last, self._away(pos, last))
        elif was_fast:
            self.fx.append(Fx("burst_fade", centre, family))
            self._dash_fading[player] = 0
        elif player in self._dash_fading:
            self._dash_fading[player] += 1
            if self._dash_fading[player] > DASH_AFTERIMAGE_FADE:
                del self._dash_fading[player]
                self._dash_paths.pop(player, None)
        self._dashing[player] = fast
        if fighter.tether_ledge != NO_LEDGE and stage is not None:
            self._vine(fighter, stage)
        if move is None or (fighter.hitlag > 0 and not struck):
            return
        frame = fighter.state_frame
        if move.reflect is not None and frame in move.reflect:
            spin = (self.ticks // WHIRL_SPIN_TICKS) % WHIRL_FRAMES
            self.fx.append(Fx("whirl", centre, family, variant=spin))
        pulse = (self.ticks // GLINT_PULSE_TICKS) % 2
        if move.counter is not None and frame in move.counter.frames:
            facing = fighter.facing.world
            chest = Vec3(pos.x + facing.x * 0.4, pos.y + facing.y * 0.4, centre.z + 0.3)
            self.fx.append(Fx("glint", chest, "gold", variant=pulse))
        if struck and move.armor_threshold(frame) is not None and fighter.launch is None:
            self.fx.append(Fx("glint", centre, "gold", variant=1))
        diving = special and not fighter.grounded and last.z - pos.z >= DIVE_STREAK_SPEED
        down_special = fighter.move_id.startswith("dspecial")
        if diving and down_special and self.ticks % DIVE_STREAK_EVERY == 0:
            above = Vec3(pos.x, pos.y, pos.z + 2 * BODY_CENTRE_HEIGHT)
            self.fx.append(Fx("streak_down", above, family))
        if fighter.move_id in CRACK_MOVES and frame == 1 and fighter.hitlag == 0:
            self.decals.append(Decal(self._next_decal, pos))
            self._next_decal += 1
            self.fx.append(Fx("burst_ground", pos, "stone"))

    def _observe_stance(self, fighter: Fighter) -> None:
        """A stance change (decision D-087): dust thrown up around its feet and a ring on the
        ground when it settles into the new stance standing, a burst in the air."""
        if not fighter.character.stances:
            return
        player = fighter.player_index
        before = self._stances.get(player)
        self._stances[player] = fighter.stance
        if before is None or before == fighter.stance or not fighter.in_play:
            return
        pos = fighter.pos
        if fighter.grounded:
            self._dust("land", pos)
            self._ring(pos, "dust")
            return
        family = CHARACTER_FAMILIES.get(fighter.character.id, DEFAULT_FAMILY)
        self.fx.append(Fx("burst_fade", Vec3(pos.x, pos.y, pos.z + BODY_CENTRE_HEIGHT), family))

    def _vine(self, fighter: Fighter, stage: Stage) -> None:
        """Draw the tether from the fighter's hands to the ledge point it caught."""
        if fighter.tether_ledge >= len(stage.ledges):
            return
        ledge = stage.ledges[fighter.tether_ledge]
        end = Vec3(fighter.tether_point.x, fighter.tether_point.y, ledge.z)
        start = Vec3(fighter.pos.x, fighter.pos.y, fighter.pos.z + BODY_CENTRE_HEIGHT)
        span = end - start
        links = min(VINE_MAX_LINKS, max(1, int(span.length() / VINE_LINK_SPACING)))
        for index in range(links + 1):
            at = start + span * (index / links)
            self.fx.append(Fx("vine", at, "vine", variant=index % 2))

    def _observe_combo(self, fighter: Fighter) -> None:
        """Follow the sim's own combo count (``Fighter.combo_hits``, D-040) and total the
        string's damage from this tick's hits. Read-only: the sim decides what a string is."""
        player = fighter.player_index
        dealt = self._hit_damage.pop(player, 0.0)
        hits = fighter.combo_hits
        if hits <= 0:
            return
        readout = self.combos.get(player)
        fresh = readout is None or hits < readout.hits or (hits == 1 and dealt > 0.0)
        if fresh or readout is None:
            self.combos[player] = ComboReadout(hits, dealt)
        else:
            readout.hits = hits
            readout.damage += dealt
            readout.linger = COMBO_LINGER_TICKS

    def _observe_launch(self, fighter: Fighter) -> None:
        """Throw speed lines when a fighter is first seen with a new, strong launch waiting."""
        player = fighter.player_index
        launch = fighter.launch
        if launch is None:
            self._launches.pop(player, None)
            return
        if self._launches.get(player) is launch:
            return
        self._launches[player] = launch
        if launch.knockback >= STREAK_MIN_KNOCKBACK:
            if self.hit_effects == HIT_EFFECTS_OFF:  # the hit splash points along it instead
                pos = fighter.pos
                at = Vec3(pos.x, pos.y, pos.z + TRAIL_BODY_HEIGHT)
                self.streaks.append(Streak(at, streak_angle(launch)))
            # The screen shakes along the launch, not up and down (decision D-066).
            direction = launch_vector(launch.heading, launch.elevation)
            self.shake.aim(*project(direction.x, direction.y, direction.z))
        if launch.knockback >= AFTERIMAGE_MIN_KNOCKBACK:
            self._paths[player] = []
        else:
            self._paths.pop(player, None)

    def _observe_path(self, fighter: Fighter) -> None:
        """Remember where a hard-launched fighter flies, for its first ``AFTERIMAGE_TICKS``."""
        player = fighter.player_index
        path = self._paths.get(player)
        if path is None or fighter.hitlag > 0:
            return
        if not fighter.in_play or len(path) > AFTERIMAGE_TICKS:
            del self._paths[player]
            return
        path.append(fighter.pos)

    def afterimages(self, player: int) -> tuple[tuple[Vec3, int], ...]:
        """Return the fading copies a hard-launched fighter leaves along its path (decision
        D-066), or a fighter moving fast in a special (D-079): where each is and how opaque,
        nearest first."""
        path = self._paths.get(player)
        if not path:
            return self._dash_afterimages(player)
        steps = AFTERIMAGE_FADE_STEPS
        left = math.ceil(steps * (AFTERIMAGE_TICKS + 1 - len(path)) / AFTERIMAGE_TICKS)
        fade = max(0, min(left, steps)) / steps
        copies = []
        for number, alpha in enumerate(AFTERIMAGE_ALPHAS, start=1):
            index = len(path) - 1 - number * AFTERIMAGE_SPACING
            if index < 0 or fade <= 0.0:
                break
            copies.append((path[index], round(alpha * fade)))
        return tuple(copies)

    def _dash_afterimages(self, player: int) -> tuple[tuple[Vec3, int], ...]:
        """The copies behind a fast special, fading out once it stops moving fast."""
        path = self._dash_paths.get(player)
        if not path:
            return ()
        fading = self._dash_fading.get(player, 0)
        fade = 1.0 - fading / (DASH_AFTERIMAGE_FADE + 1)
        steps = AFTERIMAGE_FADE_STEPS
        fade = math.ceil(fade * steps) / steps
        copies = []
        for number, alpha in enumerate(DASH_AFTERIMAGE_ALPHAS, start=1):
            index = len(path) - 1 - number * AFTERIMAGE_SPACING
            if index < 0:
                break
            copies.append((path[index], round(alpha * fade)))
        return tuple(copies)

    def tick(self) -> None:
        """Advance every effect by one sim tick."""
        self._tick_events = []
        self.splashes.tick()
        self.reactions.tick()
        for spark in self.sparks:
            spark.age += 1
        self.sparks = [spark for spark in self.sparks if spark.age < spark.lifetime]
        self.ticks += 1
        for effect in (*self.puffs, *self.trails, *self.rings, *self.blasts, *self.streaks):
            effect.age += 1
        self.puffs = [puff for puff in self.puffs if not puff.done]
        for arrival in self.arrivals:
            arrival.age += 1
        self.arrivals = [arrival for arrival in self.arrivals if not arrival.done]
        self.rings = [ring for ring in self.rings if not ring.done]
        for effect in self.fx:
            effect.age += 1
        self.fx = [effect for effect in self.fx if effect.age < fx_lifetime(effect.kind)]
        self._hit_points = []
        self._struck = set()
        for decal in self.decals:
            decal.age += 1
        self.decals = [decal for decal in self.decals if decal.age < CRACK_TICKS]
        self.streaks = [s for s in self.streaks if s.age < STREAK_FRAMES * STREAK_FRAME_TICKS]
        for readout in self.combos.values():
            readout.linger -= 1
        self.combos = {player: r for player, r in self.combos.items() if r.linger > 0}
        self.trails = [p for p in self.trails if p.age < TRAIL_FRAMES * EFFECT_FRAME_TICKS]
        self.blasts = [b for b in self.blasts if b.age < KO_BLAST_FRAMES * KO_BLAST_FRAME_TICKS]
        self.shake.tick()
        self.ko_flash = max(self.ko_flash - 1, 0)
        self.flash = {player: left - 1 for player, left in self.flash.items() if left > 1}
        self.hud_pop = {
            player: (left - 1, pixels)
            for player, (left, pixels) in self.hud_pop.items()
            if left > 1
        }

    def clear(self) -> None:
        """Drop everything (match restart)."""
        self.sparks = []
        self.shake = ScreenShake()
        self.flash = {}
        self.hud_pop = {}
        self.puffs, self.trails, self.rings, self.blasts = [], [], [], []
        self._bursts = 0
        self.ko_flash = 0
        self.arrivals = []
        self._dash_paths = {}
        self._dash_fading = {}
        self.streaks = []
        self.hit_hitlag = {}
        self._launches = {}
        self.combos = {}
        self._hit_damage = {}
        self.fx = []
        self._projectiles = {}
        self._hit_points = []
        self._charged = {}
        self.decals = []
        self._last_pos = {}
        self._dashing = {}
        self._stances = {}
        self._struck = set()
        self.splashes.clear()
        self.reactions.clear()
        self._ripples = []

    def hud_offset(self, player_index: int) -> int:
        """Return how many pixels a player's damage number is lifted right now."""
        left, pixels = self.hud_pop.get(player_index, (0, 0))
        return pixels if left > 0 and (left // SHAKE_FLIP_TICKS) % 2 == 0 else 0
