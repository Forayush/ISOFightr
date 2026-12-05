"""Scripted scenes of every visual effect, for review sheets (decision D-079).

Each scene is a short real match: fighters placed, a few scripted ``InputFrame``s, and the
ticks to film, cropped around a point that follows the effect. ``capture.capture_vfx_sheet``
runs a named sheet of them through the battle view and lays the pictures out one scene per
row. Nothing here changes how the game plays: the scenes only set up matches.

Pure Python (no ``arcade``), so the scenes can be listed and checked without a window.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from isofightr.data.character_loader import load_character
from isofightr.sim.fighter import GroundKind, StateId
from isofightr.sim.input_frame import (
    NEUTRAL_INPUT,
    VERTICAL_DOWN,
    VERTICAL_UP,
    Button,
    Dir8,
    InputFrame,
)
from isofightr.sim.match import Match
from isofightr.sim.math3d import ZERO2, ZERO3, Vec2, Vec3

Inputs = Callable[[int, Match], Sequence[InputFrame]]
"""Every player's input on a tick (the first tick is 1); missing players stand still."""
Setup = Callable[[Match], None]
Focus = Callable[[Match], Vec3]

JUMP, SHIELD, ATTACK = int(Button.JUMP), int(Button.SHIELD), int(Button.ATTACK)
SPECIAL, STRONG, GRAB = int(Button.SPECIAL), int(Button.STRONG), int(Button.GRAB)
EAST: Final[Vec2] = Dir8.E.world
WEST: Final[Vec2] = Dir8.W.world
BODY_MIDDLE: Final[float] = 1.0
"""How far above the feet a scene's crop is centred by default, in units."""
SPECIALS_STAGE: Final[str] = "final_plateau"
"""A flat, open stage: nothing stands between the camera and a special."""
TECH_DROP: Final[float] = 1.6
"""How high a tech scene drops its fighter from."""
WEAK_SHIELD: Final[float] = 4.0
"""Shield left in a shield-break scene: holding it a few frames more breaks it."""
TUMBLE_HITSTUN: Final[int] = 40
LEDGE_OUT: Final[float] = 0.4
LEDGE_BELOW: Final[float] = 0.5
"""Where a ledge scene starts its fighter: this far out from the ledge and below its top."""
DUST_STAGES: Final[tuple[str, ...]] = (
    "sky_ruins",
    "final_plateau",
    "training_grid",
    "twin_isles",
    "lily_pads",
    "ember_forge",
    "frostpeak",
    "neon_circuit",
    "dune_bazaar",
    "glowcap_grove",
    "storm_galleon",
)
"""Every stage, for the sheet that lands on each (each has its own dust)."""


@dataclass(frozen=True, slots=True)
class VfxScene:
    """One row of a review sheet: a scripted match and the ticks to film."""

    name: str
    characters: tuple[str, ...]
    inputs: Inputs
    ticks: tuple[int, ...]
    stage: str = "sky_ruins"
    setup: Setup | None = None
    focus: Focus | None = None
    """The world point each picture is centred on (player 1's middle if not given)."""
    crop: tuple[int, int] = (128, 96)
    """Native pixels of each picture."""
    damage: tuple[float, ...] = ()


def frame(
    move: Vec2 = ZERO2, vertical: int = 0, held: int = 0, cstick: Vec2 | None = None
) -> InputFrame:
    """One player's input."""
    return InputFrame(move, vertical, held, cstick)


def steps(*spans: tuple[int, int, InputFrame]) -> Inputs:
    """Player 1 holds each ``(first, last, input)`` for those ticks (inclusive); otherwise
    everyone stands still."""

    def inputs(tick: int, match: Match) -> Sequence[InputFrame]:
        for first, last, held in spans:
            if first <= tick <= last:
                return (held,)
        return (NEUTRAL_INPUT,)

    return inputs


def ticks(first: int, last: int, step: int) -> tuple[int, ...]:
    """The ticks from ``first`` to ``last`` (inclusive) every ``step``."""
    return tuple(range(first, last + 1, step))


def middle_of(player: int) -> Focus:
    """Centre on a player's middle."""

    def focus(match: Match) -> Vec3:
        fighter = match.fighters[player]
        return Vec3(fighter.pos.x, fighter.pos.y, fighter.pos.z + BODY_MIDDLE)

    return focus


def respawn_point(height: float) -> Focus:
    """Centre on the stage's respawn point, ``height`` units up."""

    def focus(match: Match) -> Vec3:
        spot = match.stage.respawn
        return Vec3(spot.x, spot.y, height)

    return focus


def place(match: Match, player: int, x: float, y: float, facing: Dir8) -> None:
    """Stand a fighter on the surface at ``(x, y)``."""
    fighter = match.fighters[player]
    top = match.stage.surface_top(x, y)
    fighter.pos = Vec3(x, y, 0.0 if top is None else top)
    fighter.vel = ZERO3
    fighter.facing = facing


def apart(match: Match) -> None:
    """Player 1 just off the respawn point facing screen east, player 2 out of the way."""
    spot = match.stage.respawn
    place(match, 0, spot.x - 1.0, spot.y + 1.0, Dir8.E)
    if len(match.fighters) > 1:
        place(match, 1, spot.x + 3.0, spot.y - 3.0, Dir8.W)


def facing_pair(gap: float, facing: Dir8 = Dir8.E) -> Setup:
    """Player 2 on the respawn point, player 1 ``gap`` units behind it facing it."""

    def setup(match: Match) -> None:
        spot = match.stage.respawn
        behind = spot - facing.world * gap
        place(match, 1, spot.x, spot.y, Dir8((facing + 4) % 8))
        place(match, 0, behind.x, behind.y, facing)

    return setup


def lifted(height: float, gap: float = 4.0) -> Setup:
    """As :func:`facing_pair`, with player 1 ``height`` units in the air."""

    def setup(match: Match) -> None:
        facing_pair(gap)(match)
        fighter = match.fighters[0]
        fighter.pos = Vec3(fighter.pos.x, fighter.pos.y, fighter.pos.z + height)
        fighter.ground = GroundKind.NONE

    return setup


def tumbling(match: Match) -> None:
    """Player 1 falling in tumble from ``TECH_DROP`` units up (a shield press techs it)."""
    from isofightr.sim.states.base import change_state

    apart(match)
    fighter = match.fighters[0]
    fighter.pos = Vec3(fighter.pos.x, fighter.pos.y, fighter.pos.z + TECH_DROP)
    fighter.ground = GroundKind.NONE
    change_state(match, fighter, StateId.TUMBLE)
    fighter.hitstun = TUMBLE_HITSTUN


def weak_shield(match: Match) -> None:
    """As :func:`apart`, with almost no shield left."""
    apart(match)
    match.fighters[0].shield_hp = WEAK_SHIELD


def by_a_ledge(match: Match) -> None:
    """Player 1 in the air just off the middle of a ledge on the camera's side, falling and
    facing the stage, so it catches the ledge."""
    from isofightr.sim.states.base import change_state

    ledges = [ledge for ledge in match.stage.ledges if ledge.normal.x + ledge.normal.y > 0]
    ledge = max(ledges, key=lambda line: line.length)
    middle = (ledge.start + ledge.end) * 0.5 + ledge.normal * LEDGE_OUT
    fighter = match.fighters[0]
    fighter.pos = Vec3(middle.x, middle.y, ledge.z - LEDGE_BELOW)
    fighter.vel = ZERO3
    fighter.ground = GroundKind.NONE
    change_state(match, fighter, StateId.FALL)
    inward = Vec2(-ledge.normal.x, -ledge.normal.y)
    for direction in Dir8:
        if (direction.world - inward).length() < 1e-6:
            fighter.facing = direction
    if len(match.fighters) > 1:
        spot = match.stage.respawn
        place(match, 1, spot.x, spot.y, Dir8.W)


def both(first: InputFrame, second: InputFrame, start: int, end: int) -> Inputs:
    """Both players hold an input from ``start`` to ``end``."""

    def inputs(tick: int, match: Match) -> Sequence[InputFrame]:
        return (first, second) if start <= tick <= end else ()

    return inputs


MOVE: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "dash, run, skid",
        ("rook", "rook"),
        steps((3, 30, frame(EAST))),
        ticks(3, 15, 2) + ticks(31, 43, 3),
        setup=apart,
    ),
    VfxScene(
        "run turn",
        ("rook", "rook"),
        steps((3, 24, frame(EAST)), (25, 45, frame(WEST))),
        ticks(25, 43, 3),
        setup=apart,
    ),
    VfxScene(
        "jump", ("rook", "rook"), steps((3, 20, frame(held=JUMP))), ticks(3, 15, 2), setup=apart
    ),
    VfxScene(
        "air jump",
        ("rook", "rook"),
        steps((3, 8, frame(held=JUMP)), (24, 30, frame(held=JUMP))),
        ticks(24, 38, 2),
        setup=apart,
    ),
    VfxScene(
        "landing", ("rook", "rook"), steps((3, 20, frame(held=JUMP))), ticks(47, 68, 3), setup=apart
    ),
    VfxScene(
        "fast-fall landing",
        ("rook", "rook"),
        steps((3, 20, frame(held=JUMP)), (38, 39, frame(vertical=VERTICAL_DOWN))),
        ticks(49, 70, 3),
        setup=apart,
    ),
)
"""Dust and rings of moving about."""


def _hug_a_shield(tick: int, match: Match) -> Sequence[InputFrame]:
    """Morse's Iron Hug (a command grab, decision D-085) on Rook holding his shield."""
    hug = frame(vertical=VERTICAL_DOWN, held=SPECIAL) if 12 <= tick <= 13 else NEUTRAL_INPUT
    return (hug, frame(held=SHIELD) if tick >= 3 else NEUTRAL_INPUT)


DEFEND: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "shield",
        ("rook", "rook"),
        steps((3, 200, frame(held=SHIELD))),
        (5, 20, 40, 80, 120, 160, 200),
        stage=SPECIALS_STAGE,
        setup=apart,
    ),
    VfxScene(
        "spot dodge",
        ("rook", "rook"),
        steps((3, 4, frame(held=SHIELD)), (5, 7, frame(vertical=VERTICAL_DOWN, held=SHIELD))),
        ticks(6, 30, 3),
        stage=SPECIALS_STAGE,
        setup=apart,
    ),
    VfxScene(
        "roll",
        ("rook", "rook"),
        steps((3, 4, frame(held=SHIELD)), (5, 8, frame(EAST, held=SHIELD))),
        ticks(6, 33, 3),
        stage=SPECIALS_STAGE,
        setup=apart,
    ),
    VfxScene(
        "air dodge",
        ("rook", "rook"),
        steps((3, 8, frame(held=JUMP)), (16, 17, frame(held=SHIELD))),
        ticks(16, 43, 3),
        stage=SPECIALS_STAGE,
        setup=apart,
    ),
    VfxScene(
        "tech",
        ("rook", "rook"),
        steps((6, 7, frame(held=SHIELD))),
        ticks(13, 37, 3),
        stage=SPECIALS_STAGE,
        setup=tumbling,
    ),
    VfxScene(
        "shield break, dizzy",
        ("rook", "rook"),
        steps((3, 300, frame(held=SHIELD))),
        (30, 32, 34, 36, 38, 42, 90, 140),
        stage=SPECIALS_STAGE,
        setup=weak_shield,
        crop=(128, 120),
    ),
    VfxScene(
        "command grab through a shield",
        ("morse", "rook"),
        _hug_a_shield,
        ticks(17, 41, 3),
        stage=SPECIALS_STAGE,
        setup=facing_pair(1.0),
        crop=(128, 120),
    ),
)
"""Shields, dodges and techs (and a shield cracked by a command grab, D-085)."""

LAUNCH: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "forward smash at 60%",
        ("rook", "rook"),
        steps((3, 4, frame(EAST, held=STRONG))),
        ticks(26, 54, 4),
        setup=facing_pair(1.3),
        focus=middle_of(1),
        crop=(160, 120),
        damage=(0.0, 60.0),
    ),
    VfxScene(
        "forward smash at 110%",
        ("rook", "rook"),
        steps((3, 4, frame(EAST, held=STRONG))),
        ticks(26, 54, 4),
        setup=facing_pair(1.3),
        focus=middle_of(1),
        crop=(160, 120),
        damage=(0.0, 110.0),
    ),
    VfxScene(
        "forward smash at 160%",
        ("rook", "rook"),
        steps((3, 4, frame(EAST, held=STRONG))),
        ticks(26, 54, 4),
        setup=facing_pair(1.3),
        focus=middle_of(1),
        crop=(160, 120),
        damage=(0.0, 160.0),
    ),
)
"""Launch trails and afterimages."""

KO: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "KO blast",
        ("rook", "rook"),
        steps((3, 4, frame(EAST, held=STRONG))),
        (74, 78, 82, 86, 90, 98),
        setup=facing_pair(1.3),
        focus=respawn_point(2.0),
        crop=(640, 360),
        damage=(0.0, 170.0),
    ),
)
"""A forward smash KO: the blast where the fighter leaves (whole screen)."""

RESPAWN: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "respawn",
        ("rook", "rook"),
        steps((3, 4, frame(EAST, held=STRONG))),
        (134, 137, 140, 144, 150, 170, 200, 260),
        setup=facing_pair(1.3),
        focus=respawn_point(6.0),
        crop=(160, 144),
        damage=(0.0, 170.0),
    ),
)
"""Coming back after a KO: the arrival and the invincibility."""

CHARGE: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "forward smash charge",
        ("rook", "rook"),
        steps((3, 70, frame(EAST, held=STRONG))),
        ticks(6, 62, 4),
        stage=SPECIALS_STAGE,
        setup=apart,
    ),
    VfxScene(
        "Ember Orb charge",
        ("mote", "rook"),
        steps((3, 60, frame(held=SPECIAL))),
        ticks(6, 90, 6),
        stage=SPECIALS_STAGE,
        setup=facing_pair(4.0),
        crop=(160, 96),
    ),
    VfxScene(
        "Riposte countering a jab",
        ("rook", "rook"),
        lambda tick, match: (
            (frame(vertical=VERTICAL_DOWN, held=SPECIAL) if 3 <= tick <= 4 else NEUTRAL_INPUT,)
            + ((frame(held=ATTACK),) if 6 <= tick <= 7 else ())
        ),
        ticks(6, 34, 4),
        stage=SPECIALS_STAGE,
        setup=facing_pair(1.4),
    ),
)
"""Charging and countering."""

SPARKS: Final[tuple[VfxScene, ...]] = (
    VfxScene(
        "clank",
        ("rook", "rook"),
        both(frame(held=ATTACK), frame(held=ATTACK), 3, 4),
        ticks(5, 23, 3),
        stage=SPECIALS_STAGE,
        setup=facing_pair(1.6),
    ),
    VfxScene(
        "grab clash",
        ("rook", "rook"),
        both(frame(held=GRAB), frame(held=GRAB), 3, 4),
        ticks(5, 23, 3),
        stage=SPECIALS_STAGE,
        setup=facing_pair(1.2),
    ),
    VfxScene(
        "ledge grab",
        ("rook", "rook"),
        steps(),
        ticks(2, 23, 3),
        stage=SPECIALS_STAGE,
        setup=by_a_ledge,
    ),
    VfxScene(
        "grab and throw",
        ("rook", "rook"),
        steps((3, 4, frame(held=GRAB)), (20, 21, frame(EAST))),
        ticks(6, 48, 6),
        stage=SPECIALS_STAGE,
        setup=facing_pair(1.0),
        crop=(160, 110),
    ),
)
"""The small sparks: clanks, ledges, grabs."""


def _specials(character: str) -> tuple[VfxScene, ...]:
    """A character's four specials (down in the air too), at a target 4 units away."""
    start = ticks(4, 49, 5)
    pair = facing_pair(4.0)
    crop = (176, 120)
    rows = [
        VfxScene(
            f"{character} neutral special",
            (character, "rook"),
            steps((3, 4, frame(held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            pair,
            crop=crop,
        ),
        VfxScene(
            f"{character} side special",
            (character, "rook"),
            steps((3, 4, frame(EAST, held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            pair,
            crop=crop,
        ),
        VfxScene(
            f"{character} up special",
            (character, "rook"),
            steps((3, 4, frame(vertical=VERTICAL_UP, held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            pair,
            crop=crop,
        ),
        VfxScene(
            f"{character} down special",
            (character, "rook"),
            steps((3, 4, frame(vertical=VERTICAL_DOWN, held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            pair,
            crop=crop,
        ),
        VfxScene(
            f"{character} down special in the air",
            (character, "rook"),
            steps((3, 4, frame(vertical=VERTICAL_DOWN, held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            lifted(2.0),
            crop=crop,
        ),
    ]
    if character == "zephyr":
        rows.append(
            VfxScene(
                "zephyr Whirl turning a Crescent Wave",
                ("zephyr", "rook"),
                lambda tick, match: (
                    frame(vertical=VERTICAL_DOWN, held=SPECIAL)
                    if 14 <= tick <= 15
                    else NEUTRAL_INPUT,
                    frame(held=SPECIAL) if 3 <= tick <= 4 else NEUTRAL_INPUT,
                ),
                ticks(14, 50, 4),
                SPECIALS_STAGE,
                pair,
                crop=crop,
            )
        )
    for name in [stance.name for stance in load_character(character).stances[1:]]:
        rows += _stance_specials(character, name, pair, crop)
    return tuple(rows)


def in_stance(setup: Setup, stance: str) -> Setup:
    """As ``setup``, with player 1 already in ``stance`` (decision D-087)."""

    def staged(match: Match) -> None:
        setup(match)
        fighter = match.fighters[0]
        fighter.stance = fighter.character.stance_index(stance)

    return staged


def _stance_specials(
    character: str, stance: str, pair: Setup, crop: tuple[int, int]
) -> list[VfxScene]:
    """A stance character's side and down specials again, in one of its other stances, and
    a switch seen from beside it (decision D-087)."""
    start = ticks(4, 49, 5)
    return [
        VfxScene(
            f"{character} side special ({stance})",
            (character, "rook"),
            steps((3, 4, frame(EAST, held=SPECIAL))),
            start,
            SPECIALS_STAGE,
            in_stance(pair, stance),
            crop=crop,
        ),
        VfxScene(
            f"{character} down special ({stance})",
            (character, "rook"),
            steps((3, 4, frame(vertical=VERTICAL_DOWN, held=SPECIAL))),
            ticks(3, 24, 3),
            SPECIALS_STAGE,
            in_stance(pair, stance),
            crop=crop,
        ),
    ]


def _dust_on(stage: str) -> VfxScene:
    return VfxScene(
        stage,
        ("rook", "rook"),
        steps(
            (3, 20, frame(held=JUMP)),
            (38, 39, frame(vertical=VERTICAL_DOWN)),
            (62, 80, frame(EAST)),
        ),
        (50, 53, 56, 59, 64, 67, 72, 85),
        stage=stage,
        setup=apart,
        crop=(112, 84),
    )


SHEETS: Final[dict[str, tuple[VfxScene, ...]]] = {
    "move": MOVE,
    "defend": DEFEND,
    "launch": LAUNCH,
    "ko": KO,
    "respawn": RESPAWN,
    "charge": CHARGE,
    "sparks": SPARKS,
    "dust": tuple(_dust_on(stage) for stage in DUST_STAGES),
    **{
        f"specials_{name}": _specials(name)
        for name in (
            "rook",
            "bramble",
            "zephyr",
            "mote",
            "nimbus",
            "volt",
            "ripple",
            "morse",
            "tussle",
        )
    },
}
"""Every review sheet by name (``capture_scene.py --vfx-sheet NAME``)."""
