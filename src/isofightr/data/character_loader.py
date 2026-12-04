"""Loads ``assets/characters/<id>/fighter.toml`` into an immutable ``CharacterDef``.

Implements "Character data format" and "Validation at load" in the plan note "07 - Fighter
State Machine and Move Data", with strict validation (decision D-009): unknown keys are
errors, and every error names the file and the key.
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from isofightr.config import HIT_THEMES
from isofightr.data.move_loader import (
    THROW_KEYS,
    load_moves,
    parse_frame_range,
    parse_throw,
)
from isofightr.data.paths import CHARACTER_FILE_NAME, CHARACTERS_DIR, MOVES_DIR_NAME
from isofightr.data.validation import DataError, TableReader
from isofightr.sim.character_def import (
    CPU_RANGES,
    MAX_STANCES,
    BodyStats,
    CharacterDef,
    CpuStyleDef,
    GrabDef,
    GrabSet,
    HurtboxDef,
    MovementStats,
    MoveSet,
    PummelDef,
    StanceDef,
    StaticDef,
)
from isofightr.sim.constants import CROUCH_HURTBOX_SHARE
from isofightr.sim.math3d import Vec3
from isofightr.sim.move_def import MoveDef, MoveKind

_SPEED_KEYS = (
    "walk_speed",
    "dash_speed",
    "run_speed",
    "traction",
    "full_hop_vz",
    "short_hop_vz",
    "double_jump_vz",
    "air_accel",
    "air_speed",
    "air_friction",
    "gravity",
    "max_fall",
    "fast_fall",
)
_FRAME_KEYS = ("dash_frames", "jumpsquat", "air_jumps", "land_lag")
_MOVEMENT_KEYS = (*_SPEED_KEYS, *_FRAME_KEYS)
_JAB_SLOT = "jab"
_SLOT_KINDS = {
    "ftilt": MoveKind.TILT,
    "utilt": MoveKind.TILT,
    "dtilt": MoveKind.TILT,
    "dash_attack": MoveKind.DASH_ATTACK,
    "fsmash": MoveKind.SMASH,
    "usmash": MoveKind.SMASH,
    "dsmash": MoveKind.SMASH,
    "nair": MoveKind.AERIAL,
    "fair": MoveKind.AERIAL,
    "bair": MoveKind.AERIAL,
    "uair": MoveKind.AERIAL,
    "dair": MoveKind.AERIAL,
    "getup_attack": MoveKind.RECOVERY,
    "ledge_attack": MoveKind.RECOVERY,
    "nspecial": MoveKind.SPECIAL,
    "sspecial": MoveKind.SPECIAL,
    "uspecial": MoveKind.SPECIAL,
    "dspecial": MoveKind.SPECIAL,
    "taunt": MoveKind.TAUNT,
}
_MOVESET_KEYS = (_JAB_SLOT, *_SLOT_KINDS)
_STANCE_KEYS = ("name", "hit_theme", "moveset", "movement", "body")
_BODY_KEYS = ("radius", "height", "hurtbox", "shield_radius_max", "crouch_hurtbox")
_STANCE_BODY_KEYS = ("hurtbox", "crouch_hurtbox")
"""What a stance may change about the body: only the capsules it is hit with."""
_GRAB_KEYS = ("frames", "total", "offset", "radius", "slide")
_THROWS = (("forward", "fthrow"), ("back", "bthrow"), ("up", "uthrow"), ("down", "dthrow"))
_THROW_IDS = frozenset(throw_id for _, throw_id in _THROWS)


def list_character_ids(characters_dir: Path = CHARACTERS_DIR) -> list[str]:
    """Return the ids of every character that has a ``fighter.toml``, sorted."""
    return sorted(path.parent.name for path in characters_dir.glob(f"*/{CHARACTER_FILE_NAME}"))


def load_character(character_id: str, characters_dir: Path = CHARACTERS_DIR) -> CharacterDef:
    """Load a character by id from ``<characters_dir>/<id>/fighter.toml``.

    Raises:
        DataError: if the file is missing, is not valid TOML, or fails validation.
    """
    path = characters_dir / character_id / CHARACTER_FILE_NAME
    if not path.is_file():
        known = ", ".join(list_character_ids(characters_dir)) or "none"
        raise DataError(f"{path}: no such character {character_id!r} (available: {known})")
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except tomllib.TOMLDecodeError as error:
        raise DataError(f"{path}: invalid TOML: {error}") from error
    moves = load_moves(path.parent / MOVES_DIR_NAME)
    return parse_character(data, source=str(path), expected_id=character_id, moves=moves)


def parse_character(
    data: Mapping[str, object],
    *,
    source: str,
    expected_id: str | None = None,
    moves: Mapping[str, MoveDef],
) -> CharacterDef:
    """Validate a parsed ``fighter.toml`` table and build the :class:`CharacterDef`.

    ``moves`` are the character's already loaded move files; every move the moveset names
    must be among them and be of the right kind.
    """
    root = TableReader(
        data,
        source=source,
        where="",
        allowed=(
            "id",
            "display_name",
            "archetype",
            "blurb",
            "description",
            "hit_theme",
            "weight",
            "movement",
            "body",
            "moveset",
            "grab",
            "throws",
            "cpu",
            "static",
            "stances",
        ),
    )
    character_id = root.string("id")
    if expected_id is not None and character_id != expected_id:
        raise root.error(f"is {character_id!r} but the directory is named {expected_id!r}", "id")
    weight = root.number("weight")
    if weight <= 0:
        raise root.error("must be greater than 0", "weight")

    movement = _movement(root.subtable("movement", _MOVEMENT_KEYS))
    moveset = _moveset(root.subtable("moveset", _MOVESET_KEYS), moves)
    body = _body(root.subtable("body", _BODY_KEYS))
    return CharacterDef(
        id=character_id,
        display_name=root.string("display_name"),
        archetype=root.optional_string("archetype") or "",
        blurb=root.optional_string("blurb") or "",
        description=root.optional_string("description") or "",
        hit_theme=_hit_theme(root),
        weight=weight,
        movement=movement,
        body=body,
        moveset=moveset,
        grabs=_grabs(
            root.subtable("grab", ("standing", "dash", "pummel")),
            root.subtable("throws", [name for name, _ in _THROWS]),
        ),
        moves=MappingProxyType(dict(moves)),
        cpu=_cpu_style(root, moves),
        static=_static(root) if root.has("static") else None,
        stances=_stances(root, moves, moveset, movement, body),
    )


def _stances(
    root: TableReader,
    moves: Mapping[str, MoveDef],
    moveset: MoveSet,
    movement: MovementStats,
    body: BodyStats,
) -> tuple[StanceDef, ...]:
    """The optional ``[[stances]]`` (decision D-087). The first is the default and is the
    character's own ``[moveset]``, ``[movement]`` and ``[body]``; each later one overrides some
    of their keys (of the body, only its hurtboxes), and is resolved here into a whole
    moveset, movement and body."""
    tables = root.tables("stances")
    switching = [move.id for move in moves.values() if move.stance_switch is not None]
    if not tables:
        if switching:
            raise root.error(f"move {switching[0]!r} switches stance, but there are no stances")
        return ()
    if not 2 <= len(tables) <= MAX_STANCES:
        raise root.error(f"must hold 2 to {MAX_STANCES} stances, got {len(tables)}", "stances")
    stances: list[StanceDef] = []
    for index, table in enumerate(tables):
        where = f"stances[{index}]"
        allowed = ("name", "hit_theme") if index == 0 else _STANCE_KEYS
        reader = TableReader(table, source=root.source, where=where, allowed=allowed)
        name = reader.string("name")
        if any(stance.name == name for stance in stances):
            raise reader.error(f"another stance is already called {name!r}", "name")
        own_moveset, own_movement, own_body = moveset, movement, body
        if index > 0:
            if not any(reader.has(key) for key in ("moveset", "movement", "body")):
                raise reader.error("must change the moveset, the movement or the body")
            if reader.has("moveset"):
                changes = reader.subtable("moveset", _MOVESET_KEYS).table
                merged = TableReader(
                    {**root.raw("moveset"), **changes},
                    source=root.source,
                    where=f"{where}.moveset",
                    allowed=_MOVESET_KEYS,
                )
                own_moveset = _moveset(merged, moves)
            if reader.has("movement"):
                changes = reader.subtable("movement", _MOVEMENT_KEYS).table
                merged = TableReader(
                    {**root.raw("movement"), **changes},
                    source=root.source,
                    where=f"{where}.movement",
                    allowed=_MOVEMENT_KEYS,
                )
                own_movement = _movement(merged)
            if reader.has("body"):
                changes = reader.subtable("body", _STANCE_BODY_KEYS).table
                merged = TableReader(
                    {**root.raw("body"), **changes},
                    source=root.source,
                    where=f"{where}.body",
                    allowed=_BODY_KEYS,
                )
                own_body = _body(merged)
        stances.append(
            StanceDef(
                name=name,
                moveset=own_moveset,
                movement=own_movement,
                body=own_body,
                hit_theme=_hit_theme(reader),
            )
        )
    names = {stance.name for stance in stances}
    for move_id in switching:
        switch = moves[move_id].stance_switch
        assert switch is not None
        if switch.to not in names:
            known = ", ".join(sorted(names))
            raise root.error(f"move {move_id!r} switches to unknown stance {switch.to!r} ({known})")
    return tuple(stances)


def _static(root: TableReader) -> StaticDef:
    """The optional ``[static]`` meter (decision D-083)."""
    reader = root.subtable("static", ("max", "per_hit", "decay_frames", "min_damage"))
    static = StaticDef(
        max=reader.integer("max"),
        per_hit=reader.integer("per_hit"),
        decay_frames=reader.integer("decay_frames"),
        min_damage=reader.number("min_damage", 0.0),
    )
    if static.max < 1 or static.per_hit < 1 or static.decay_frames < 1:
        raise reader.error("must be 1 or greater", "max")
    if static.min_damage < 0.0:
        raise reader.error("must be 0 or greater", "min_damage")
    return static


CPU_NUMBERS = (
    "aggression",
    "patience",
    "grab_rate",
    "zoning",
    "air_bias",
    "edgeguard_depth",
    "risk",
)
"""The ``[cpu]`` keys that are multipliers (0 to ``CPU_STYLE_MAX``)."""
CPU_STYLE_MAX = 3.0


def _cpu_style(root: TableReader, moves: Mapping[str, MoveDef]) -> CpuStyleDef:
    """The optional ``[cpu]`` table (decision D-071): every key optional, strictly checked."""
    if not root.has("cpu"):
        return CpuStyleDef()
    table = root.subtable("cpu", (*CPU_NUMBERS, "range", "favourites", "avoid", "field_trigger"))
    numbers: dict[str, float | None] = {}
    for key in CPU_NUMBERS:
        if not table.has(key):
            numbers[key] = None
            continue
        value = table.number(key)
        if not 0.0 <= value <= CPU_STYLE_MAX:
            raise table.error(f"must be from 0 to {CPU_STYLE_MAX}, got {value}", key)
        numbers[key] = value
    distance = table.optional_string("range")
    if distance is not None and distance not in CPU_RANGES:
        raise table.error(f"must be one of {', '.join(CPU_RANGES)}, not {distance!r}", "range")

    def move_ids(key: str) -> tuple[str, ...]:
        if not table.has(key):
            return ()
        value = table.raw(key)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise table.error("must be an array of move ids", key)
        unknown = [v for v in value if v not in moves]
        if unknown:
            raise table.error(f"unknown move(s) {', '.join(map(repr, unknown))}", key)
        return tuple(value)

    trigger = table.optional_string("field_trigger")
    if trigger is not None:
        move = moves.get(trigger)
        if move is None:
            raise table.error(f"unknown move {trigger!r}", "field_trigger")
        if not move.projectiles:
            raise table.error("must be a move that fires a projectile", "field_trigger")

    return CpuStyleDef(
        aggression=numbers["aggression"],
        patience=numbers["patience"],
        range=distance,
        grab_rate=numbers["grab_rate"],
        zoning=numbers["zoning"],
        air_bias=numbers["air_bias"],
        edgeguard_depth=numbers["edgeguard_depth"],
        risk=numbers["risk"],
        favourites=move_ids("favourites"),
        avoid=move_ids("avoid"),
        field_trigger=trigger,
    )


def _grabs(grab: TableReader, throws: TableReader) -> GrabSet:
    pummel = grab.subtable("pummel", ("damage", "cooldown"))
    pummel_def = PummelDef(damage=pummel.number("damage"), cooldown=pummel.integer("cooldown"))
    if pummel_def.damage < 0:
        raise pummel.error("must be 0 or greater", "damage")
    if pummel_def.cooldown < 1:
        raise pummel.error("must be 1 or greater", "cooldown")
    parsed = {
        name: parse_throw(throws.subtable(name, THROW_KEYS), throw_id) for name, throw_id in _THROWS
    }
    return GrabSet(
        standing=_grab(grab.subtable("standing", _GRAB_KEYS)),
        dash=_grab(grab.subtable("dash", _GRAB_KEYS)),
        pummel=pummel_def,
        forward=parsed["forward"],
        back=parsed["back"],
        up=parsed["up"],
        down=parsed["down"],
    )


def _grab(reader: TableReader) -> GrabDef:
    total = reader.integer("total")
    if total < 1:
        raise reader.error("must be 1 or greater", "total")
    radius = reader.number("radius")
    if radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    slide = reader.number("slide", 0.0) if reader.has("slide") else 0.0
    if slide < 0:
        raise reader.error("must be 0 or greater", "slide")
    return GrabDef(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        total=total,
        offset=Vec3(*reader.numbers("offset", 3)),
        radius=radius,
        slide=slide,
    )


def _moveset(reader: TableReader, moves: Mapping[str, MoveDef]) -> MoveSet:
    jab = reader.raw(_JAB_SLOT)
    if not isinstance(jab, list) or not jab or not all(isinstance(item, str) for item in jab):
        raise reader.error("must be a non-empty list of move ids", _JAB_SLOT)
    for move_id in jab:
        _check_move(reader, _JAB_SLOT, move_id, MoveKind.JAB, moves)
    slots = {}
    for slot, kind in _SLOT_KINDS.items():
        slots[slot] = reader.string(slot)
        _check_move(reader, slot, slots[slot], kind, moves)
    for move in moves.values():
        if move.cancel is not None and move.cancel.into not in moves:
            raise reader.error(f"move {move.id!r} cancels into unknown move {move.cancel.into!r}")
        if move.counter is not None and move.counter.into not in moves:
            raise reader.error(f"move {move.id!r} counters with unknown move {move.counter.into!r}")
        grab = move.command_grab
        if grab is not None and (grab.throw.id in moves or grab.throw.id in _THROW_IDS):
            # Its id stales in the same queue as the moves, and names its animation (D-085).
            raise reader.error(f"move {move.id!r}'s command throw {grab.throw.id!r} is taken")
    return MoveSet(jab=tuple(jab), **slots)


def _check_move(
    reader: TableReader, slot: str, move_id: str, kind: MoveKind, moves: Mapping[str, MoveDef]
) -> None:
    if move_id not in moves:
        known = ", ".join(sorted(moves)) or "none"
        raise reader.error(f"no move file for {move_id!r} (moves found: {known})", slot)
    if moves[move_id].kind is not kind:
        raise reader.error(
            f"move {move_id!r} is a {moves[move_id].kind.value}, but this slot needs "
            f"a {kind.value}",
            slot,
        )


def _movement(reader: TableReader) -> MovementStats:
    speeds = {key: reader.number(key) for key in _SPEED_KEYS}
    frames = {key: reader.integer(key) for key in _FRAME_KEYS}
    for key, value in speeds.items():
        if value <= 0:
            raise reader.error("must be greater than 0", key)
    for key in ("dash_frames", "jumpsquat"):
        if frames[key] < 1:
            raise reader.error("must be 1 or greater", key)
    for key in ("air_jumps", "land_lag"):
        if frames[key] < 0:
            raise reader.error("must be 0 or greater", key)
    if speeds["short_hop_vz"] >= speeds["full_hop_vz"]:
        raise reader.error("must be less than full_hop_vz", "short_hop_vz")
    if speeds["fast_fall"] < speeds["max_fall"]:
        raise reader.error("must be at least max_fall", "fast_fall")
    return MovementStats(
        walk_speed=speeds["walk_speed"],
        dash_speed=speeds["dash_speed"],
        dash_frames=frames["dash_frames"],
        run_speed=speeds["run_speed"],
        traction=speeds["traction"],
        jumpsquat=frames["jumpsquat"],
        full_hop_vz=speeds["full_hop_vz"],
        short_hop_vz=speeds["short_hop_vz"],
        double_jump_vz=speeds["double_jump_vz"],
        air_jumps=frames["air_jumps"],
        air_accel=speeds["air_accel"],
        air_speed=speeds["air_speed"],
        air_friction=speeds["air_friction"],
        gravity=speeds["gravity"],
        max_fall=speeds["max_fall"],
        fast_fall=speeds["fast_fall"],
        land_lag=frames["land_lag"],
    )


def _body(reader: TableReader) -> BodyStats:
    radius, height = reader.number("radius"), reader.number("height")
    if radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    if height <= 0:
        raise reader.error("must be greater than 0", "height")
    hurtbox = _capsule(reader.subtable("hurtbox", ("radius", "z0", "z1")))
    crouch = hurtbox.lowered(CROUCH_HURTBOX_SHARE)
    if reader.has("crouch_hurtbox"):
        low = reader.subtable("crouch_hurtbox", ("radius", "z0", "z1"))
        crouch = _capsule(low)
        if crouch.z1 > hurtbox.z1:
            raise low.error(f"must not be above the standing hurtbox's z1 ({hurtbox.z1})", "z1")
    shield = reader.number("shield_radius_max")
    if shield <= 0:
        raise reader.error("must be greater than 0", "shield_radius_max")
    return BodyStats(
        radius=radius,
        height=height,
        hurtbox=hurtbox,
        shield_radius_max=shield,
        crouch_hurtbox=crouch,
    )


def _capsule(reader: TableReader) -> HurtboxDef:
    """A vertical capsule above the feet: ``radius``, ``z0`` and ``z1``."""
    capsule = HurtboxDef(
        radius=reader.number("radius"), z0=reader.number("z0"), z1=reader.number("z1")
    )
    if capsule.radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    if capsule.z1 - capsule.z0 < 2 * capsule.radius:
        raise reader.error("must be at least z0 plus twice the radius (a capsule)", "z1")
    return capsule


def _hit_theme(root: TableReader) -> str:
    """The optional ``hit_theme``: one of ``config.HIT_THEMES`` (decision D-068)."""
    theme = root.optional_string("hit_theme") or ""
    if theme and theme not in HIT_THEMES:
        raise root.error(f"must be one of {', '.join(HIT_THEMES)}, not {theme!r}", "hit_theme")
    return theme
