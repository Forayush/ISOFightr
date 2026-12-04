"""Loads ``assets/characters/<id>/moves/<move>.toml`` into immutable ``MoveDef``s.

Implements "Move data format" and "Validation at load" in the plan note "07 - Fighter State
Machine and Move Data": frame ranges parse and fall inside the move, hitbox ids are unique
within a window, radii are positive, angles are in range, and unknown keys are errors.
"""

import itertools
import math
import tomllib
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from isofightr.data.validation import DataError, TableReader
from isofightr.sim.characters import SCRIPTS
from isofightr.sim.combat.constants import SAKURAI_ANGLE, SWEETSPOT_SHARE
from isofightr.sim.math3d import Vec3
from isofightr.sim.move_def import (
    COMMAND_THROW_SUFFIX,
    ArmorDef,
    CancelDef,
    ChargeDef,
    CommandGrabDef,
    CounterDef,
    DirectionMode,
    Effect,
    FieldDef,
    FrameRange,
    GroundBehavior,
    HitboxDef,
    HitWindow,
    MotionWindow,
    MoveDef,
    MoveKind,
    ProjectileDef,
    StanceSwitchDef,
    StaticBoostDef,
    ThrowDef,
)

MOVE_SUFFIX = ".toml"
_MOVE_KEYS = (
    "id",
    "kind",
    "total",
    "faf",
    "anim",
    "charge",
    "windows",
    "motion",
    "cancel",
    "landing_lag",
    "autocancel",
    "intangible",
    "low_profile",
    "projectiles",
    "counter",
    "armor",
    "reflect",
    "script",
    "helpless",
    "ledge_grab_from",
    "once_per_airtime",
    "name",
    "static_boost",
    "command_grab",
    "stance_switch",
)
_PROJECTILE_KEYS = (
    "frame",
    "speed",
    "rise",
    "gravity",
    "lifetime",
    "pierce",
    "reflectable",
    "absorbable",
    "ground",
    "hitbox",
    "burst",
    "burst_frames",
    "returns",
    "curve",
    "max_per_owner",
)
_LANDING_LAG_KINDS = (MoveKind.AERIAL, MoveKind.SPECIAL)
_CHARGE_KINDS = (MoveKind.SMASH, MoveKind.SPECIAL)
_HITBOX_KEYS = (
    "id",
    "group",
    "offset",
    "radius",
    "damage",
    "angle",
    "yaw",
    "direction_mode",
    "bkb",
    "kbg",
    "fkb",
    "hitlag_mult",
    "sdi_mult",
    "effect",
    "hits",
    "rehit",
    "clank",
    "shield_damage",
    "field",
    "flinch",
)
_HIT_TARGETS = ("ground", "air")
MAX_ELEVATION = 90.0
THROW_KEYS = ("damage", "angle", "bkb", "kbg", "release", "total")
"""The keys of a throw (``[throws]`` in ``fighter.toml``, a command grab's ``throw``)."""


def load_moves(moves_dir: Path) -> dict[str, MoveDef]:
    """Load every move file in a character's ``moves`` directory, keyed by move id."""
    moves: dict[str, MoveDef] = {}
    for path in sorted(moves_dir.glob(f"*{MOVE_SUFFIX}")):
        try:
            with path.open("rb") as file:
                data = tomllib.load(file)
        except tomllib.TOMLDecodeError as error:
            raise DataError(f"{path}: invalid TOML: {error}") from error
        move = parse_move(data, source=str(path), expected_id=path.stem)
        moves[move.id] = move
    return moves


def parse_frame_range(text: object, total: int, reader: TableReader, key: str) -> FrameRange:
    """Parse ``"14-16"``, ``"7"`` or the open-ended ``"38-"`` into an inclusive range.

    Frames are 1-indexed and must lie inside ``1..total``.
    """
    if isinstance(text, int) and not isinstance(text, bool):
        text = str(text)
    if not isinstance(text, str):
        raise reader.error(f'must be a frame range like "14-16", got {text!r}', key)
    first_text, dash, last_text = text.partition("-")
    try:
        first = int(first_text)
        last = first if not dash else (total if last_text == "" else int(last_text))
    except ValueError:
        raise reader.error(f'must be a frame range like "14-16", got {text!r}', key) from None
    if not 1 <= first <= last <= total:
        raise reader.error(f"frames {text!r} must lie within 1..{total} in order", key)
    return FrameRange(first, last)


def parse_move(
    data: Mapping[str, object], *, source: str, expected_id: str | None = None
) -> MoveDef:
    """Validate a parsed move table and build the :class:`MoveDef`."""
    root = TableReader(data, source=source, where="", allowed=_MOVE_KEYS)
    move_id = root.string("id")
    if expected_id is not None and move_id != expected_id:
        raise root.error(f"is {move_id!r} but the file is named {expected_id!r}", "id")
    kind = _enum(root, "kind", MoveKind, None)
    total = root.integer("total")
    if total < 1:
        raise root.error("must be 1 or greater", "total")
    faf = root.integer("faf")
    if not 1 <= faf <= total + 1:
        raise root.error(f"must be between 1 and total + 1 ({total + 1})", "faf")

    is_aerial = kind is MoveKind.AERIAL
    if root.has("autocancel") and not is_aerial:
        raise root.error("is only allowed on aerials", "autocancel")
    if root.has("landing_lag") and kind not in _LANDING_LAG_KINDS:
        raise root.error("is only allowed on aerials and specials", "landing_lag")
    if is_aerial and not root.has("landing_lag"):
        raise root.error("missing required key (aerials need a landing lag)", "landing_lag")
    if root.has("charge") and kind not in _CHARGE_KINDS:
        raise root.error("is only allowed on smash attacks and specials", "charge")

    windows = tuple(
        _window(table, source, index, total, clank_default=not is_aerial)
        for index, table in enumerate(root.tables("windows"))
    )
    for earlier, later in itertools.pairwise(windows):
        if later.frames.first <= earlier.frames.last:
            raise root.error("hit windows must be in order and must not overlap", "windows")

    autocancel: tuple[FrameRange, ...] = ()
    if root.has("autocancel"):
        ranges = root.raw("autocancel")
        if not isinstance(ranges, list):
            raise root.error("must be an array of frame ranges", "autocancel")
        autocancel = tuple(parse_frame_range(r, total, root, "autocancel") for r in ranges)

    return MoveDef(
        id=move_id,
        kind=kind,
        total=total,
        faf=faf,
        anim=root.string("anim") if root.has("anim") else move_id,
        windows=windows,
        motion=tuple(
            _motion(table, source, index, total)
            for index, table in enumerate(root.tables("motion"))
        ),
        charge=_charge(root, total) if root.has("charge") else None,
        cancel=_cancel(root, total) if root.has("cancel") else None,
        landing_lag=root.integer("landing_lag") if root.has("landing_lag") else 0,
        autocancel=autocancel,
        intangible=_optional_range(root, "intangible", total),
        low_profile=_optional_range(root, "low_profile", total),
        projectiles=tuple(
            _projectile(table, source, index, total)
            for index, table in enumerate(root.tables("projectiles"))
        ),
        counter=_counter(root, total) if root.has("counter") else None,
        static_boost=_static_boost(root) if root.has("static_boost") else None,
        command_grab=_command_grab(root, move_id, kind, total)
        if root.has("command_grab")
        else None,
        stance_switch=_stance_switch(root, total) if root.has("stance_switch") else None,
        armor=tuple(
            _armor(table, source, index, total) for index, table in enumerate(root.tables("armor"))
        ),
        reflect=_optional_range(root, "reflect", total),
        script=_script(root),
        helpless=root.boolean("helpless", default=False),
        ledge_grab_from=_ledge_grab_from(root, total),
        once_per_airtime=root.boolean("once_per_airtime", default=False),
        name=root.optional_string("name") or "",
    )


def _optional_range(root: TableReader, key: str, total: int) -> FrameRange | None:
    return parse_frame_range(root.raw(key), total, root, key) if root.has(key) else None


def _script(root: TableReader) -> str | None:
    name = root.optional_string("script")
    if name is not None and name not in SCRIPTS:
        known = ", ".join(sorted(SCRIPTS)) or "none"
        raise root.error(f"no such move script {name!r} (registered: {known})", "script")
    return name


def _ledge_grab_from(root: TableReader, total: int) -> int:
    if not root.has("ledge_grab_from"):
        return 0
    frame = root.integer("ledge_grab_from")
    if not 1 <= frame <= total:
        raise root.error(f"must be between 1 and total ({total})", "ledge_grab_from")
    return frame


def _projectile(table: object, source: str, index: int, total: int) -> ProjectileDef:
    where = f"projectiles[{index}]"
    reader = TableReader(table, source=source, where=where, allowed=_PROJECTILE_KEYS)
    frame = reader.integer("frame")
    if not 1 <= frame <= total:
        raise reader.error(f"must be between 1 and total ({total})", "frame")
    speed, lifetime = reader.number("speed"), reader.integer("lifetime")
    if speed < 0:
        raise reader.error("must be 0 or greater", "speed")
    if lifetime < 1:
        raise reader.error("must be 1 or greater", "lifetime")
    gravity = reader.number("gravity", 0.0)
    if gravity < 0:
        raise reader.error("must be 0 or greater", "gravity")
    pierce = reader.integer("pierce") if reader.has("pierce") else 0
    if pierce < 0:
        raise reader.error("must be 0 or greater", "pierce")
    burst = None
    if reader.has("burst"):
        burst = _hitbox(reader.raw("burst"), source, f"{where}.burst", clank_default=False)
    burst_frames = reader.integer("burst_frames") if reader.has("burst_frames") else 0
    if (burst is None) != (burst_frames == 0) or burst_frames < 0:
        raise reader.error("a burst needs burst_frames above 0, and only a burst has them", "burst")
    returns = reader.integer("returns") if reader.has("returns") else 0
    if not 0 <= returns <= lifetime:
        raise reader.error(f"must be between 0 and lifetime ({lifetime})", "returns")
    max_per_owner = reader.integer("max_per_owner") if reader.has("max_per_owner") else 0
    if max_per_owner < 0:
        raise reader.error("must be 0 or greater", "max_per_owner")
    return ProjectileDef(
        frame=frame,
        hitbox=_hitbox(reader.raw("hitbox"), source, f"{where}.hitbox", clank_default=True),
        speed=speed,
        rise=reader.number("rise", 0.0),
        gravity=gravity,
        lifetime=lifetime,
        pierce=pierce,
        reflectable=reader.boolean("reflectable", default=True),
        absorbable=reader.boolean("absorbable", default=False),
        ground=_enum(reader, "ground", GroundBehavior, GroundBehavior.DESTROY),
        burst=burst,
        burst_frames=burst_frames,
        returns=returns,
        curve=reader.number("curve", 0.0),
        max_per_owner=max_per_owner,
    )


def _static_boost(root: TableReader) -> StaticBoostDef:
    reader = root.subtable("static_boost", ("damage_mult", "kbg_add"))
    damage_mult = reader.number("damage_mult", 0.0)
    kbg_add = reader.number("kbg_add", 0.0)
    if damage_mult < 0.0 or kbg_add < 0.0:
        raise reader.error("must be 0 or greater", "damage_mult")
    return StaticBoostDef(damage_mult=damage_mult, kbg_add=kbg_add)


def _stance_switch(root: TableReader, total: int) -> StanceSwitchDef:
    """``stance_switch = { frame, to }`` (decision D-087); the character loader checks that
    ``to`` names one of its stances."""
    reader = root.subtable("stance_switch", ("frame", "to"))
    frame = reader.integer("frame")
    if not 1 <= frame <= total:
        raise reader.error(f"must be between 1 and total ({total})", "frame")
    return StanceSwitchDef(frame=frame, to=reader.string("to"))


def parse_throw(reader: TableReader, throw_id: str, *, yaw: bool = False) -> ThrowDef:
    """Validate one throw table (``[throws]`` in ``fighter.toml``, or a command grab's
    ``throw``; only the latter may turn its launch with ``yaw``)."""
    total, release = reader.integer("total"), reader.integer("release")
    if total < 1:
        raise reader.error("must be 1 or greater", "total")
    if not 1 <= release <= total:
        raise reader.error(f"must be between 1 and total ({total})", "release")
    damage, angle = reader.number("damage"), reader.number("angle")
    if damage < 0:
        raise reader.error("must be 0 or greater", "damage")
    if not -MAX_ELEVATION <= angle <= MAX_ELEVATION:
        raise reader.error(f"must be between -{MAX_ELEVATION:g} and {MAX_ELEVATION:g}", "angle")
    heading = reader.number("yaw", 0.0) if yaw else 0.0
    if not -180.0 < heading <= 180.0:
        raise reader.error("must be above -180 and at most 180", "yaw")
    return ThrowDef(
        id=throw_id,
        damage=damage,
        angle=angle,
        bkb=reader.number("bkb"),
        kbg=reader.number("kbg"),
        release=release,
        total=total,
        yaw=heading,
    )


def _command_grab(root: TableReader, move_id: str, kind: MoveKind, total: int) -> CommandGrabDef:
    if kind is MoveKind.AERIAL:
        raise root.error("is not allowed on aerials: it only grabs from the ground", "command_grab")
    reader = root.subtable("command_grab", ("frames", "offset", "radius", "throw"))
    radius = reader.number("radius")
    if radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    throw = parse_throw(
        reader.subtable("throw", (*THROW_KEYS, "yaw")), move_id + COMMAND_THROW_SUFFIX, yaw=True
    )
    return CommandGrabDef(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        offset=Vec3(*reader.numbers("offset", 3)),
        radius=radius,
        throw=throw,
    )


def _counter(root: TableReader, total: int) -> CounterDef:
    reader = root.subtable("counter", ("frames", "into", "damage_mult"))
    mult = reader.number("damage_mult", 1.0)
    if mult < 1.0:
        raise reader.error("must be 1 or greater", "damage_mult")
    return CounterDef(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        into=reader.string("into"),
        damage_mult=mult,
    )


def _armor(table: object, source: str, index: int, total: int) -> ArmorDef:
    reader = TableReader(
        table, source=source, where=f"armor[{index}]", allowed=("frames", "threshold")
    )
    threshold = math.inf
    if reader.has("threshold"):
        threshold = reader.number("threshold")
        if threshold <= 0:
            raise reader.error("must be greater than 0", "threshold")
    return ArmorDef(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        threshold=threshold,
    )


def _enum[E](reader: TableReader, key: str, enum: type[E], default: E | None) -> E:
    if default is not None and not reader.has(key):
        return default
    text = reader.string(key)
    try:
        return enum(text)  # type: ignore[call-arg]
    except ValueError:
        choices = ", ".join(member.value for member in enum)  # type: ignore[attr-defined]
        raise reader.error(f"must be one of {choices}; got {text!r}", key) from None


def _window(table: object, source: str, index: int, total: int, clank_default: bool) -> HitWindow:
    where = f"windows[{index}]"
    reader = TableReader(table, source=source, where=where, allowed=("frames", "hitboxes"))
    frames = parse_frame_range(reader.raw("frames"), total, reader, "frames")
    hitboxes = tuple(
        _hitbox(entry, source, f"{where}.hitboxes[{number}]", clank_default)
        for number, entry in enumerate(reader.tables("hitboxes"))
    )
    if not hitboxes:
        raise reader.error("needs at least one hitbox", "hitboxes")
    if any(hitbox.field is not None for hitbox in hitboxes):
        raise reader.error("only a projectile's hitbox or burst may have a field", "hitboxes")
    ids = [hitbox.id for hitbox in hitboxes]
    if len(set(ids)) != len(ids):
        raise reader.error(f"hitbox ids must be unique within a window, got {ids}", "hitboxes")
    ordered = tuple(sorted(hitboxes, key=lambda box: box.id))
    return HitWindow(frames=frames, hitboxes=mark_sweetspot(ordered))


def mark_sweetspot(hitboxes: tuple[HitboxDef, ...]) -> tuple[HitboxDef, ...]:
    """Mark a window's sweetspot (decision D-068): its hitbox with the most damage, when every
    other hitbox of the window deals at most ``SWEETSPOT_SHARE`` of that. No data names it,
    and only presentation reads it."""
    if len(hitboxes) < 2:
        return hitboxes
    best = max(hitboxes, key=lambda box: box.damage)
    others = [box for box in hitboxes if box.id != best.id]
    if best.damage <= 0.0 or any(box.damage > best.damage * SWEETSPOT_SHARE for box in others):
        return hitboxes
    return tuple(replace(box, sweet=True) if box.id == best.id else box for box in hitboxes)


def _hitbox(table: object, source: str, where: str, clank_default: bool) -> HitboxDef:
    reader = TableReader(table, source=source, where=where, allowed=_HITBOX_KEYS)
    radius = reader.number("radius")
    if radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    damage = reader.number("damage")
    if damage < 0:
        raise reader.error("must be 0 or greater", "damage")
    angle = reader.number("angle")
    if angle != SAKURAI_ANGLE and not -MAX_ELEVATION <= angle <= MAX_ELEVATION:
        raise reader.error(f"must be between -90 and 90, or {SAKURAI_ANGLE:g} (Sakurai)", "angle")
    rehit = reader.integer("rehit") if reader.has("rehit") else 0
    if rehit < 0:
        raise reader.error("must be 0 or greater", "rehit")

    field = _field(reader) if reader.has("field") else None
    hits = _HIT_TARGETS
    if reader.has("hits"):
        raw = reader.raw("hits")
        empty_ok = field is not None  # a field alone only slows (D-084)
        if (
            not isinstance(raw, list)
            or (not raw and not empty_ok)
            or any(item not in _HIT_TARGETS for item in raw)
        ):
            raise reader.error(f'must be a list of "ground" and/or "air", got {raw!r}', "hits")
        hits = tuple(raw)

    return HitboxDef(
        id=reader.integer("id"),
        group=reader.integer("group") if reader.has("group") else 0,
        offset=Vec3(*reader.numbers("offset", 3)),
        radius=radius,
        damage=damage,
        angle=angle,
        yaw=reader.number("yaw", 0.0),
        direction_mode=_enum(reader, "direction_mode", DirectionMode, DirectionMode.FACING),
        bkb=reader.number("bkb", 0.0),
        kbg=reader.number("kbg", 100.0),
        fkb=reader.number("fkb", 0.0),
        hitlag_mult=reader.number("hitlag_mult", 1.0),
        sdi_mult=reader.number("sdi_mult", 1.0),
        effect=_enum(reader, "effect", Effect, Effect.NORMAL),
        hits_ground="ground" in hits,
        hits_air="air" in hits,
        rehit=rehit,
        clank=reader.boolean("clank", default=clank_default),
        shield_damage=_shield_damage(reader),
        field=field,
        flinch=reader.boolean("flinch", default=True),
    )


def _field(root: TableReader) -> FieldDef:
    reader = root.subtable("field", ("radius", "slow", "traction"))
    radius = reader.number("radius")
    if radius <= 0:
        raise reader.error("must be greater than 0", "radius")
    slow = reader.number("slow")
    if not 0.0 < slow <= 1.0:
        raise reader.error("must be above 0 and at most 1", "slow")
    traction = reader.number("traction", 1.0)
    if traction <= 0.0:
        raise reader.error("must be greater than 0", "traction")
    return FieldDef(radius=radius, slow=slow, traction=traction)


def _shield_damage(reader: TableReader) -> float:
    extra = reader.number("shield_damage", 0.0)
    if extra < 0:
        raise reader.error("must be 0 or greater", "shield_damage")
    return extra


def _motion(table: object, source: str, index: int, total: int) -> MotionWindow:
    reader = TableReader(
        table, source=source, where=f"motion[{index}]", allowed=("frames", "velocity")
    )
    return MotionWindow(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        velocity=Vec3(*reader.numbers("velocity", 3)),
    )


def _charge(root: TableReader, total: int) -> ChargeDef:
    reader = root.subtable("charge", ("frame", "max_frames", "damage_mult"))
    frame, max_frames = reader.integer("frame"), reader.integer("max_frames")
    if not 1 <= frame <= total:
        raise reader.error(f"must be within 1..{total}", "frame")
    if max_frames < 1:
        raise reader.error("must be 1 or greater", "max_frames")
    damage_mult = reader.number("damage_mult")
    if damage_mult < 1:
        raise reader.error("must be 1 or greater", "damage_mult")
    return ChargeDef(frame=frame, max_frames=max_frames, damage_mult=damage_mult)


def _cancel(root: TableReader, total: int) -> CancelDef:
    reader = root.subtable("cancel", ("frames", "into"))
    return CancelDef(
        frames=parse_frame_range(reader.raw("frames"), total, reader, "frames"),
        into=reader.string("into"),
    )
