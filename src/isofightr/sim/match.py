"""``Match``: ``tick()``, rules, stocks and the per-tick event list.

Plan note "02 - Technical Architecture" ("Order of operations inside ``Match.tick()``",
"Entity model", "Determinism rules"). A match is driven only by one ``InputFrame`` per player
per tick; the same inputs and seed always produce the same :meth:`Match.state_hash`.
Pure sim code: never import ``arcade`` or ``pyglet``, read a clock, or use ``random``.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from isofightr.sim import physics, rules
from isofightr.sim.character_def import CharacterDef
from isofightr.sim.combat.constants import MAX_DAMAGE, SHIELD_MAX_HP, SHIELD_REGEN
from isofightr.sim.combat.grab_resolution import resolve_grabs
from isofightr.sim.combat.hazard_hits import resolve_hazard_hits, wind_push
from isofightr.sim.combat.hit_resolution import resolve_hits, step_hitlag
from isofightr.sim.combat.projectile_hits import resolve_projectile_hits
from isofightr.sim.constants import (
    DEFAULT_STOCKS,
    FIELD_HEIGHT,
    PUSH_HEIGHT_TOLERANCE,
    PUSH_SPEED,
    SPRING_HEADROOM,
)
from isofightr.sim.events import (
    BounceEvent,
    Event,
    HitEvent,
    KoEvent,
    LandEvent,
    ProjectileEvent,
    ShockwaveEvent,
)
from isofightr.sim.fighter import NO_TEAM, Fighter, GroundKind, StateId
from isofightr.sim.input_frame import NEUTRAL_INPUT, Dir8, InputFrame, facing_from_move
from isofightr.sim.math3d import EPSILON, ZERO3, Box3, Vec2, Vec3
from isofightr.sim.move_def import ProjectileDef
from isofightr.sim.projectile import Projectile, spawn
from isofightr.sim.projectile import step as step_projectile
from isofightr.sim.rng import Rng
from isofightr.sim.rules import MatchPhase, MatchResult, PlayerStats
from isofightr.sim.stage import NO_PLATFORM, Stage
from isofightr.sim.states import STATES, change_state
from isofightr.sim.states.grab import PUMMEL_ID
from isofightr.sim.states.ledge import try_grab_ledge

HASH_DECIMALS: Final[int] = 6
"""Floats are rounded to this many decimals in the state hash (plan note 16, "State hash")."""
HASH_BYTES: Final[int] = 16
_PUSHABLE: Final[frozenset[GroundKind]] = frozenset({GroundKind.CELL, GroundKind.PLATFORM})
_NO_BOUNCE: Final[frozenset[StateId]] = frozenset(
    {
        StateId.FLINCH,
        StateId.TUMBLE,
        StateId.KNOCKDOWN,
        StateId.GETUP,
        StateId.GETUP_ROLL,
        StateId.TECH,
        StateId.TECH_ROLL,
        StateId.SHIELD_BREAK,
        StateId.DIZZY,
        StateId.GRAB_HOLD,
        StateId.GRABBED,
        StateId.THROW,
        StateId.GRAB_RELEASE,
        StateId.KO,
        StateId.REVIVAL,
    }
)
"""States a spring cell leaves alone: a fighter that was just hit or is down stays put, so a
spring never rescues anyone from a combo (decision D-063)."""


@dataclass(frozen=True, slots=True)
class MatchRules:
    """The rules of a match (plan note 13, "Modes"). Teams arrive in M7."""

    stocks: int | None = DEFAULT_STOCKS
    """Stocks per fighter, or ``None`` for infinite (training, and time mode)."""
    time_frames: int | None = None
    """Length of a timed match in frames, or ``None`` for no clock. When the clock runs out
    the best score (KOs minus falls) wins; with stocks as well (decision D-061) the most
    stocks win, then the least damage. Any tie goes to sudden death."""
    countdown_frames: int = 0
    """Frames of "3, 2, 1" before the fighters can move (0 = start at once)."""
    launch_rate: float = 1.0
    """Multiplier on all knockback."""
    teams: tuple[int, ...] | None = None
    """Team number per player in player order, or ``None`` for a free-for-all."""
    friendly_fire: bool = False
    """Whether teammates can hit each other (for half damage and knockback)."""
    parry: bool = False
    """Whether a hit in the first frames of dropping shield is parried (optional rule)."""
    air_dodge_helpless: bool = False
    """Whether a directional air dodge ends in the helpless fall (optional rule)."""
    stage_hazards: bool = False
    """Whether the stage's mechanics are on (decision D-063): moving platforms, hazards,
    and ice, conveyors and springs. Off, every stage is plain ground and its platforms rest
    where they start. Off by default here, so sandboxes, tests and old replays play as they
    always did; the game's own rules turn it on."""
    short_hop_macro: bool = True
    """Whether an attack pressed with the jump makes a short hop even while jump is held, so
    jump and attack together give a short-hop aerial (decision D-053; on by default)."""
    start_damage: float = 0.0
    """Damage percent every fighter starts with, at the start of the match and after each
    respawn (decision D-061). Sudden death still sets its own."""


@dataclass(slots=True)
class Match:
    """The whole simulation: a stage, its fighters, a seeded RNG and a frame counter."""

    stage: Stage
    fighters: list[Fighter]
    rng: Rng
    rules: MatchRules = field(default_factory=MatchRules)
    frame: int = 0
    events: list[Event] = field(default_factory=list)
    """Events emitted by the latest tick, for presentation and audio. Replaced every tick."""
    projectiles: list[Projectile] = field(default_factory=list)
    """Projectiles in flight, oldest first."""
    next_projectile_id: int = 0
    phase: MatchPhase = MatchPhase.PLAYING
    countdown: int = 0
    """Frames of countdown left."""
    time_left: int | None = None
    """Frames left on the clock, or ``None`` when there is none."""
    sudden_death: bool = False
    stats: list[PlayerStats] = field(default_factory=list)
    """One entry per fighter, in player index order."""
    eliminated: list[int] = field(default_factory=list)
    """Player indices in the order they ran out of stocks."""
    result: MatchResult | None = None
    rest_stage: Stage | None = None
    """The stage as it was loaded. ``stage`` is this stage as it is on the current frame:
    the same object unless a platform has moved (decision D-063)."""

    @classmethod
    def create(
        cls,
        stage: Stage,
        characters: Sequence[CharacterDef],
        seed: int = 0,
        rules: MatchRules | None = None,
    ) -> Match:
        """Start a match with one fighter per character, standing on the spawn points."""
        if not 1 <= len(characters) <= len(stage.spawns):
            raise ValueError(
                f"a match needs 1 to {len(stage.spawns)} fighters, got {len(characters)}"
            )
        rules = rules or MatchRules()
        if rules.teams is not None and len(rules.teams) != len(characters):
            raise ValueError(
                f"teams lists {len(rules.teams)} players, the match has {len(characters)}"
            )
        centre = stage.respawn_point()
        fighters = []
        for index, character in enumerate(characters):
            pos = stage.spawn_point(index)
            facing = facing_from_move((centre - pos).xy) or Dir8.SE
            fighters.append(
                Fighter(
                    player_index=index,
                    character=character,
                    pos=pos,
                    facing=facing,
                    air_jumps_left=character.movement.air_jumps,
                    stocks=rules.stocks,
                    team=NO_TEAM if rules.teams is None else rules.teams[index],
                    damage=min(max(rules.start_damage, 0.0), MAX_DAMAGE),
                )
            )
        return cls(
            stage=stage,
            fighters=fighters,
            rng=Rng.seeded(seed),
            rules=rules,
            phase=MatchPhase.COUNTDOWN if rules.countdown_frames > 0 else MatchPhase.PLAYING,
            countdown=rules.countdown_frames,
            time_left=rules.time_frames,
            stats=[PlayerStats() for _ in fighters],
        )

    def tick(self, inputs: Sequence[InputFrame]) -> None:
        """Advance the simulation by exactly one frame.

        ``inputs`` holds one frame per fighter, in player index order. The order of
        operations follows the plan note 02; steps for systems that do not exist yet (hitlag,
        move scripts, projectiles, hit resolution, match rules) are marked where they will go.
        """
        if len(inputs) != len(self.fighters):
            raise ValueError(f"expected {len(self.fighters)} input frames, got {len(inputs)}")
        self.frame += 1
        self.events = []
        mechanics = self._step_stage()
        self._apply_fields(mechanics)
        counting_down = self.phase is MatchPhase.COUNTDOWN
        if counting_down:
            # Fighters stand ready: whatever is held or pressed now does not count.
            inputs = [NEUTRAL_INPUT] * len(self.fighters)
            self.countdown -= 1
            if self.countdown <= 0:
                self.phase = MatchPhase.PLAYING

        # 1. Input.
        for fighter, frame in zip(self.fighters, inputs, strict=True):
            fighter.buffer.push(frame)

        # 2. Hitlag: frozen fighters read SDI, launch when it ends, and skip steps 3 to 5.
        frozen = {fighter.player_index for fighter in self.fighters if fighter.hitlag > 0}
        for fighter in self.fighters:
            if fighter.player_index in frozen:
                step_hitlag(self, fighter)

        # 3. State machine.
        for fighter in self.fighters:
            if fighter.player_index in frozen:
                continue
            self._upkeep(fighter)
            fighter.state_frame += 1
            STATES[fighter.state].step(self, fighter)

        # 4. Move scripts: hitbox windows and scripted motion are read from the move data
        #    by the Attack state and by hit resolution. Special-move scripts arrive in M5.

        # 5. Physics.
        for fighter in self.fighters:
            if fighter.player_index in frozen:
                continue
            physics.decay_knockback(fighter)
            state = STATES[fighter.state]
            state.motion(self, fighter)
            if state.uses_physics:
                push = self._stage_push(fighter) if mechanics else ZERO3
                result = physics.step(self.stage, fighter, state.holds_edge(fighter), push)
                self._apply(fighter, result)
                if not result.landed:
                    try_grab_ledge(self, fighter)
                if mechanics:
                    self._spring(fighter)
        self._push_fighters_apart()

        # 6. Projectiles fly.
        for projectile in self.projectiles:
            owner = self.fighters[projectile.owner]
            if step_projectile(self.stage, projectile, owner):
                radius = projectile.hitbox.radius
                self.events.append(ShockwaveEvent(projectile.owner, projectile.pos, radius))

        # 7. Hit resolution, then grabs (a grabber that was just hit does not grab).
        resolve_hits(self)
        resolve_projectile_hits(self)
        if mechanics and self.stage.hazards:
            resolve_hazard_hits(self)
        resolve_grabs(self)
        self._gain_static()
        self._clear_dead_projectiles()

        # 8. Blast zones.
        for fighter in self.fighters:
            if fighter.in_play and not self.stage.blast_zone.contains(fighter.pos):
                self._knock_out(fighter)

        # 9. Rules: stats, the clock, game end, sudden death.
        rules.track_hits(self)
        if not counting_down:  # the clock starts on the first frame of play
            rules.step(self)

    # --- training and debug tools ------------------------------------------------------------
    # The only ways anything outside the sim may change a running match besides input. They
    # exist for training mode, are never called during normal play, and keep the match valid.

    def set_damage(self, player_index: int, percent: float) -> None:
        """Set a fighter's damage percent (training mode)."""
        self.fighters[player_index].damage = min(max(percent, 0.0), MAX_DAMAGE)

    def set_stage_hazards(self, on: bool) -> None:
        """Turn the stage's mechanics on or off in the middle of a match (training mode).
        Off, the platforms go back to where they rest."""
        self.rules = replace(self.rules, stage_hazards=on)
        if not on and self.rest_stage is not None:
            self.stage = self.rest_stage

    def reload_characters(self, characters: Sequence[CharacterDef]) -> None:
        """Swap in freshly loaded character data, one per fighter (F9 hot reload).

        A fighter in the middle of a move that no longer exists drops out of it.
        """
        if len(characters) != len(self.fighters):
            raise ValueError(f"expected {len(self.fighters)} characters, got {len(characters)}")
        for fighter, character in zip(self.fighters, characters, strict=True):
            fighter.character = character
            if fighter.stance >= max(len(character.stances), 1):
                fighter.stance = 0
            if fighter.state is StateId.ATTACK and fighter.move_id not in character.moves:
                change_state(self, fighter, StateId.IDLE if fighter.grounded else StateId.FALL)

    def state_hash(self) -> str:
        """Return a stable hash of all sim state.

        Used by determinism tests and golden replays now, and by rollback desync detection
        later. Floats are rounded so the hash does not depend on print formatting.
        """
        digest = hashlib.blake2b(digest_size=HASH_BYTES)
        digest.update(repr(self._canonical()).encode())
        return digest.hexdigest()

    # --- stage mechanics (decision D-063) ----------------------------------------------------

    def _step_stage(self) -> bool:
        """Start a tick's stage mechanics: put the moving platforms where they are on this
        frame, carry whoever stands on one, and read the ground under every fighter's feet.
        Returns whether the stage's mechanics are on."""
        if self.rest_stage is None:
            self.rest_stage = self.stage
        rest = self.rest_stage
        if not (self.rules.stage_hazards and rest.has_mechanics):
            return False
        if rest.moves:
            self.stage = rest.at(self.frame)
            platforms = self.stage.soft_platforms
            for fighter in self.fighters:
                if fighter.in_play and fighter.ground is GroundKind.PLATFORM:
                    step = platforms[fighter.platform].step
                    if step != ZERO3:
                        fighter.pos = fighter.pos + step
        for fighter in self.fighters:
            cell = None
            if fighter.ground is GroundKind.CELL:
                cell = self.stage.cell_at(fighter.pos.x, fighter.pos.y)
            fighter.traction_scale = 1.0 if cell is None else cell.traction
        return True

    def _apply_fields(self, mechanics: bool) -> None:
        """Slow every grounded fighter standing in an opponent's field (a puddle, decision
        D-084): its ground speed and traction take the strongest field's multipliers. Fields
        never stack, and never slow their owner or its allies. Both scales are derived each
        tick from hashed state (the projectiles), so neither is in the state hash."""
        fields = [
            projectile
            for projectile in self.projectiles
            if projectile.alive and projectile.hitbox.field is not None
        ]
        for fighter in self.fighters:
            if not mechanics:
                fighter.traction_scale = 1.0  # stage mechanics set it otherwise
            fighter.speed_scale = 1.0
            if not fields or fighter.ground not in _PUSHABLE or not fighter.in_play:
                continue
            strongest = None
            for projectile in fields:
                owner = self.fighters[projectile.owner]
                if projectile.owner == fighter.player_index or owner.allied_with(fighter):
                    continue
                area = projectile.hitbox.field
                assert area is not None
                floor = projectile.pos.z - projectile.hitbox.offset.z
                if abs(fighter.pos.z - floor) > FIELD_HEIGHT:
                    continue
                if (fighter.pos.xy - projectile.pos.xy).length() > area.radius:
                    continue
                if strongest is None or area.slow < strongest.slow:
                    strongest = area
            if strongest is not None:
                fighter.speed_scale = strongest.slow
                fighter.traction_scale *= strongest.traction

    def _stage_push(self, fighter: Fighter) -> Vec3:
        """Return how far the stage carries a fighter this tick: the conveyor it stands on
        plus any wind it is in."""
        push = wind_push(self.stage, self.frame, fighter) if self.stage.hazards else ZERO3
        if fighter.ground is GroundKind.CELL:
            cell = self.stage.cell_at(fighter.pos.x, fighter.pos.y)
            if cell is not None:
                push = push + cell.drive.with_z(0.0)
        return push

    def _spring(self, fighter: Fighter) -> None:
        """Throw a fighter that stands on a spring cell into the air."""
        if (
            fighter.ground is not GroundKind.CELL
            or fighter.hitstun > 0
            or fighter.hitlag > 0
            or fighter.state in _NO_BOUNCE
        ):
            return
        cell = self.stage.cell_at(fighter.pos.x, fighter.pos.y)
        if cell is None or cell.bounce <= 0.0:
            return
        fighter.vel = Vec3(
            fighter.vel.x, fighter.vel.y, spring_speed(self.stage, fighter, cell.bounce)
        )
        fighter.ground = GroundKind.NONE
        fighter.platform = NO_PLATFORM
        fighter.fast_falling = False
        change_state(self, fighter, StateId.FALL)
        self.events.append(BounceEvent(fighter.player_index, fighter.pos, cell.bounce))

    # --- internals -------------------------------------------------------------------------

    def spawn_projectile(
        self, owner: Fighter, definition: ProjectileDef, damage: float
    ) -> Projectile:
        """Add a projectile fired by ``owner``'s current move, and return it. A move with a
        per-owner limit removes its oldest projectile when the limit is reached."""
        if definition.max_per_owner:
            mine = [
                projectile
                for projectile in self.projectiles
                if projectile.alive
                and projectile.owner == owner.player_index
                and projectile.definition is definition
            ]
            for old in mine[: len(mine) - definition.max_per_owner + 1]:
                old.alive = False
        projectile = spawn(self.next_projectile_id, owner, definition, damage)
        self.next_projectile_id += 1
        self.projectiles.append(projectile)
        self.events.append(ProjectileEvent(owner.player_index, projectile.pos, spawned=True))
        return projectile

    def _clear_dead_projectiles(self) -> None:
        for projectile in self.projectiles:
            if not projectile.alive:
                self.events.append(ProjectileEvent(projectile.owner, projectile.pos, spawned=False))
        self.projectiles = [projectile for projectile in self.projectiles if projectile.alive]

    def _upkeep(self, fighter: Fighter) -> None:
        """Run a fighter's per-frame timers (start of tick step 3; frozen fighters skip it)."""
        if fighter.invincible_frames > 0:
            fighter.invincible_frames -= 1
        if fighter.intangible_frames > 0:
            fighter.intangible_frames -= 1
        if fighter.ledge_cooldown > 0:
            fighter.ledge_cooldown -= 1
        if fighter.tech_window > 0:
            fighter.tech_window -= 1
        if fighter.tech_lockout > 0:
            fighter.tech_lockout -= 1
        if fighter.regrab_guard > 0 and fighter.hitstun == 0 and fighter.launch is None:
            fighter.regrab_guard -= 1  # the grace counts once the throw's stun is over
        if fighter.dodge_stale_timer > 0:
            fighter.dodge_stale_timer -= 1
            if fighter.dodge_stale_timer == 0:
                fighter.dodge_stale = 0
        if STATES[fighter.state].regens_shield:
            fighter.shield_hp = min(SHIELD_MAX_HP, fighter.shield_hp + SHIELD_REGEN)
        fighter.air_frames = 0 if fighter.grounded else fighter.air_frames + 1
        rules.upkeep(fighter)
        static = fighter.character.static
        if static is not None and fighter.static_charge > 0:
            fighter.static_timer += 1
            if fighter.static_timer >= static.decay_frames:
                fighter.static_charge -= 1
                fighter.static_timer = 0

    def _gain_static(self) -> None:
        """Each hit a fighter with a static meter landed this tick stores charge (step 7,
        after every hit is applied, so trades count too; decision D-083). The sub-hits of a
        multi-hit, pummels and hits under ``min_damage`` store none (D-086: three jabs, three
        pummels or one Surge filled it)."""
        for event in self.events:
            if not isinstance(event, HitEvent) or event.damage <= 0.0:
                continue
            if event.multi or event.move_id == PUMMEL_ID:
                continue
            attacker = self.fighters[event.attacker]
            static = attacker.character.static
            if static is None or event.damage < static.min_damage:
                continue
            attacker.static_charge = min(static.max, attacker.static_charge + static.per_hit)
            attacker.static_timer = 0

    def _apply(self, fighter: Fighter, result: physics.StepResult) -> None:
        """Turn what physics found into state changes and events."""
        if result.landed:
            fighter.air_dodge_used = False
            fighter.ledge_grabs = 0
            fighter.air_moves_used = []
            self.events.append(LandEvent(fighter.player_index, fighter.pos, result.fall_speed))
            STATES[fighter.state].on_land(self, fighter)
        elif result.left_ground:
            STATES[fighter.state].on_leave_ground(self, fighter)
        elif result.wall_normal is not None:
            STATES[fighter.state].on_wall(self, fighter, result.wall_normal, result.wall_knockback)

    def _push_fighters_apart(self) -> None:
        """Gently separate grounded fighters whose bodies overlap (plan note 04, pushboxes).

        All pushes are worked out from the positions before any is applied, so the result
        does not depend on the order fighters are visited in.
        """
        pushes: list[Vec2] = [Vec2() for _ in self.fighters]
        for first_index, first in enumerate(self.fighters):
            for second in self.fighters[first_index + 1 :]:
                if first.ground not in _PUSHABLE or second.ground not in _PUSHABLE:
                    continue
                if not (STATES[first.state].uses_physics and STATES[second.state].uses_physics):
                    continue  # a held fighter is placed by its grabber
                if abs(first.pos.z - second.pos.z) > PUSH_HEIGHT_TOLERANCE:
                    continue
                gap = (second.pos - first.pos).xy
                reach = first.character.body.radius + second.character.body.radius
                if gap.length() >= reach:
                    continue
                # Exactly on top of each other: split along world x, lower index first.
                away = gap.normalized() if gap.length() > EPSILON else Vec2(1.0, 0.0)
                pushes[first.player_index] = pushes[first.player_index] - away * PUSH_SPEED
                pushes[second.player_index] = pushes[second.player_index] + away * PUSH_SPEED
        for fighter, push in zip(self.fighters, pushes, strict=True):
            if push != Vec2():
                stop = STATES[fighter.state].holds_edge(fighter)
                self._apply(fighter, physics.nudge_grounded(self.stage, fighter, push, stop))

    def _knock_out(self, fighter: Fighter) -> None:
        """Take a stock from a fighter that crossed a blast zone and send it to respawn."""
        position, normal = _blast_crossing(self.stage.blast_zone, fighter.pos)
        if fighter.stocks is not None:
            fighter.stocks -= 1
        credited = rules.record_knockout(self, fighter)
        fighter.static_charge = 0
        fighter.static_timer = 0
        fighter.stance = 0  # back to the default stance for the next stock (D-087)
        self.events.append(
            KoEvent(fighter.player_index, position, normal, fighter.stocks, credited)
        )
        change_state(self, fighter, StateId.KO)

    def _canonical(self) -> tuple[object, ...]:
        return (
            self.frame,
            self.stage.id,
            self.rng.state,
            self.rng.increment,
            tuple(_canonical_fighter(fighter) for fighter in self.fighters),
            self.next_projectile_id,
            self.phase.value,
            self.countdown,
            self.time_left,
            self.sudden_death,
            tuple(self.eliminated),
            tuple(
                (
                    stats.kos,
                    stats.falls,
                    stats.self_destructs,
                    _round(stats.damage_given),
                    _round(stats.damage_taken),
                    _round(stats.peak_damage),
                    stats.longest_combo,
                )
                for stats in self.stats
            ),
            tuple(_canonical_projectile(projectile) for projectile in self.projectiles),
            *self._canonical_mechanics(),
        )

    def _canonical_mechanics(self) -> tuple[object, ...]:
        """Return what stage mechanics add to the state hash: nothing on a stage without
        hazards (so those hash as they always did), else each fighter's hazard record. Where
        the platforms are needs no entry: it follows from the frame."""
        rest = self.rest_stage or self.stage
        if not (self.rules.stage_hazards and rest.hazards):
            return ()
        return (tuple(tuple(sorted(fighter.hazard_hits.items())) for fighter in self.fighters),)


def _blast_crossing(zone: Box3, pos: Vec3) -> tuple[Vec3, Vec3]:
    """Return where a position left the blast-zone box, and that face's outward normal.

    If the position is outside on several axes, the face it is furthest beyond wins.
    """
    overshoots = (
        (zone.x_min - pos.x, Vec3(-1.0, 0.0, 0.0)),
        (pos.x - zone.x_max, Vec3(1.0, 0.0, 0.0)),
        (zone.y_min - pos.y, Vec3(0.0, -1.0, 0.0)),
        (pos.y - zone.y_max, Vec3(0.0, 1.0, 0.0)),
        (zone.z_min - pos.z, Vec3(0.0, 0.0, -1.0)),
        (pos.z - zone.z_max, Vec3(0.0, 0.0, 1.0)),
    )
    normal = max(overshoots, key=lambda entry: entry[0])[1]
    clamped = Vec3(
        min(max(pos.x, zone.x_min), zone.x_max),
        min(max(pos.y, zone.y_min), zone.y_max),
        min(max(pos.z, zone.z_min), zone.z_max),
    )
    return clamped, normal


def _round(value: float) -> float:
    return round(value, HASH_DECIMALS) + 0.0  # + 0.0 turns -0.0 into 0.0


def _canonical_vec2(vector: Vec2) -> tuple[float, float]:
    return (_round(vector.x), _round(vector.y))


def _canonical_vec3(vector: Vec3) -> tuple[float, float, float]:
    return (_round(vector.x), _round(vector.y), _round(vector.z))


def spring_speed(stage: Stage, fighter: Fighter, bounce: float) -> float:
    """The upward speed a spring cell of strength ``bounce`` gives a fighter: the cell's own,
    cut so the throw tops out at least :data:`SPRING_HEADROOM` under the top blast zone with
    the fighter's own gravity (decision D-080). Only the floatiest fighters are ever cut."""
    headroom = stage.blast_zone.z_max - SPRING_HEADROOM - fighter.pos.z
    if headroom <= 0.0:
        return 0.0
    gravity = fighter.movement.gravity
    # The sim moves in whole frames: a throw at speed v peaks v^2 / 2g - v / 2 higher, so the
    # fastest that stays under the line solves that for the headroom.
    return min(
        bounce, gravity / 2.0 + math.sqrt(gravity * gravity / 4.0 + 2.0 * gravity * headroom)
    )


def _canonical_projectile(projectile: Projectile) -> tuple[object, ...]:
    # When it touched each fighter only matters to a hitbox that can touch one again
    # (``rehit``, D-080), so only such projectiles add it: every other hash stays as it was.
    rehit = (tuple(projectile.hit_ages),) if projectile.hitbox.rehit else ()
    return (
        projectile.id,
        projectile.owner,
        projectile.move_id,
        _canonical_vec3(projectile.pos),
        _canonical_vec3(projectile.previous),
        _canonical_vec3(projectile.vel),
        _round(projectile.damage),
        projectile.lifetime,
        projectile.age,
        projectile.pierce_left,
        tuple(projectile.hit),
        projectile.bursting,
        *rehit,
    )


def _canonical_fighter(fighter: Fighter) -> tuple[object, ...]:
    buffer = fighter.buffer
    return (
        fighter.player_index,
        fighter.character.id,
        _canonical_vec3(fighter.pos),
        _canonical_vec3(fighter.vel),
        _canonical_vec3(fighter.kb_vel),
        int(fighter.facing),
        fighter.state.value,
        fighter.state_frame,
        int(fighter.ground),
        fighter.platform,
        fighter.drop_platform,
        fighter.air_jumps_left,
        fighter.fast_falling,
        _canonical_vec2(fighter.drive),
        _round(fighter.damage),
        fighter.stocks,
        fighter.team,
        fighter.invincible_frames,
        fighter.land_lag,
        fighter.move_id,
        fighter.charge_frames,
        tuple(sorted(fighter.hit_log.items())),
        fighter.move_connected,
        _round(fighter.move_stale),
        tuple(
            (key, _canonical_vec3(value)) for key, value in sorted(fighter.hitbox_centres.items())
        ),
        fighter.hitlag,
        fighter.hitstun,
        None
        if fighter.launch is None
        else (
            _round(fighter.launch.knockback),
            _canonical_vec2(fighter.launch.heading),
            _round(fighter.launch.elevation),
            fighter.launch.tumble,
            _canonical_vec3(fighter.launch.carry),
        ),
        _round(fighter.sdi_mult),
        tuple(fighter.stale_queue),
        _round(fighter.last_knockback),
        _round(fighter.shield_hp),
        fighter.intangible_frames,
        fighter.stun_frames,
        fighter.air_dodge_used,
        _canonical_vec3(fighter.dodge_dir),
        fighter.dodge_stale,
        fighter.dodge_stale_timer,
        fighter.dodge_lag,
        fighter.grab_partner,
        fighter.grab_timer,
        fighter.pummel_cooldown,
        fighter.throw_id,
        fighter.regrab_guard,
        fighter.ledge,
        _canonical_vec2(fighter.ledge_point),
        fighter.ledge_cooldown,
        fighter.ledge_grabs,
        fighter.air_frames,
        fighter.tech_window,
        fighter.tech_lockout,
        _round(fighter.counter_damage),
        fighter.last_hit_by,
        fighter.last_hit_timer,
        fighter.combo_hits,
        fighter.combo_by,
        tuple(fighter.air_moves_used),
        fighter.stored_charge,
        _canonical_vec3(fighter.special_dir),
        fighter.tether_ledge,
        _canonical_vec2(fighter.tether_point),
        _canonical_vec2(buffer.frame.move),
        buffer.frame.vertical,
        int(buffer.frame.held),
        None if buffer.frame.cstick is None else _canonical_vec2(buffer.frame.cstick),
        int(buffer.pressed),
        int(buffer.released),
        tuple(buffer.ages),
        tuple(_canonical_vec2(move) for move in buffer.history),
        _canonical_vec2(buffer.cstick_press),
        # The static meter (D-083) only for characters that have one: others hash as before.
        *(
            (fighter.static_charge, fighter.static_timer, fighter.move_static)
            if fighter.character.static is not None
            else ()
        ),
        # The stance (D-087) likewise only for characters that have stances.
        *((fighter.stance,) if fighter.character.stances else ()),
    )
