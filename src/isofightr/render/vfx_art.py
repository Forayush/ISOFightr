"""Final effect art: hit sparks, dust, launch trail, ground rings and the KO blast.

Plan note "09 - Art Direction" ("VFX style"): sparks tiered by knockback (white, yellow,
orange-red, then a KO burst), chunky round dust, a smoke trail that turns fiery on KO-strength
launches, iso ground rings, and a coloured KO beam. Every colour is a Resurrect 64 entry.
Drawn with Pillow; textures are made from these images by ``effect_renderer``.

Pure Python (no ``arcade``), so it is unit tested without a window.
"""

from __future__ import annotations

import math
from typing import Final

from PIL import Image, ImageChops, ImageDraw

from isofightr.config import NATIVE_H, NATIVE_W
from isofightr.render.iso import project
from isofightr.sim.math3d import Vec3

Rgba = tuple[int, int, int, int]


def _rgba(value: str) -> Rgba:
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), 255)


TRANSPARENT: Final[Rgba] = (0, 0, 0, 0)
WHITE: Final[Rgba] = _rgba("ffffff")
CLOUD: Final[Rgba] = _rgba("c7dcd0")
CLOUD_SHADOW: Final[Rgba] = _rgba("9babb2")
CLOUD_EDGE: Final[Rgba] = _rgba("7f708a")

# --- sparks ---------------------------------------------------------------------------------
SPARK_SIZES: Final[tuple[int, ...]] = (19, 23, 31, 43)
SPARK_FRAME_SCALE: Final[tuple[float, ...]] = (0.6, 1.0, 1.0)
SPARK_INNER_RATIO: Final[float] = 0.3
SPARK_CORE_RATIO: Final[float] = 0.6
SPARK_RAY_TIER: Final[int] = 2
"""From this tier up a spark also throws four diagonal rays."""
TIER_COLORS: Final[tuple[tuple[Rgba, Rgba], ...]] = (
    (WHITE, CLOUD),
    (_rgba("fbff86"), _rgba("f9c22b")),
    (_rgba("fbb954"), _rgba("ea4f36")),
    (WHITE, _rgba("e83b3b")),
)
"""``(core, edge)`` of a normal hit's spark by tier: white, yellow, orange-red, KO red."""
EFFECT_COLORS: Final[dict[str, tuple[Rgba, Rgba]]] = {
    "slash": (WHITE, _rgba("8fd3ff")),
    "fire": (_rgba("fbb954"), _rgba("ea4f36")),
    "electric": (WHITE, _rgba("30e1b9")),
    "ice": (WHITE, _rgba("8fd3ff")),
    "darkness": (_rgba("eaaded"), _rgba("905ea9")),
}


def spark_colors(effect: str, tier: int) -> tuple[Rgba, Rgba]:
    """Return a spark's ``(core, edge)``: by tier for normal hits, by element otherwise."""
    return EFFECT_COLORS.get(effect) or TIER_COLORS[min(tier, len(TIER_COLORS) - 1)]


def _star(centre: float, outer: float, inner: float) -> list[tuple[float, float]]:
    points = []
    for index in range(8):
        angle = math.pi / 4 * index - math.pi / 2
        radius = outer if index % 2 == 0 else inner
        points.append((centre + radius * math.cos(angle), centre + radius * math.sin(angle)))
    return points


def build_spark(tier: int, effect: str, frame: int) -> Image.Image:
    """Return one frame of a hit spark: a star that bursts, then leaves its outline."""
    size = SPARK_SIZES[min(tier, len(SPARK_SIZES) - 1)]
    core, edge = spark_colors(effect, tier)
    image = Image.new("RGBA", (size, size), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    centre = (size - 1) / 2
    outer = centre * SPARK_FRAME_SCALE[min(frame, len(SPARK_FRAME_SCALE) - 1)]
    inner = outer * SPARK_INNER_RATIO
    if tier >= SPARK_RAY_TIER and frame < 2:
        for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            reach = outer * 0.95
            draw.line(
                (
                    centre + dx * reach * 0.35,
                    centre + dy * reach * 0.35,
                    centre + dx * reach * 0.7,
                    centre + dy * reach * 0.7,
                ),
                fill=edge,
                width=1,
            )
    if frame >= len(SPARK_FRAME_SCALE) - 1:
        draw.polygon(_star(centre, outer, inner), outline=edge)
    else:
        draw.polygon(_star(centre, outer, inner), fill=edge)
        draw.polygon(_star(centre, outer * SPARK_CORE_RATIO, inner * SPARK_CORE_RATIO), fill=core)
    for flip in (Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM):
        image = Image.alpha_composite(image.transpose(flip), image)
    return image


# --- dust and trail -------------------------------------------------------------------------
FIERY_TRAIL: Final[tuple[tuple[str, int, int], ...]] = (
    ("flame", 2, 1),
    ("embers", 2, 2),
    ("smoke", 2, 3),
    ("smoke", 1, 4),
)
"""A KO-strength trail puff's ``(ramp, size, dust picture)`` as it ages: flame cooling to
embers, then smoke."""


def build_trail(fiery: bool, frame: int) -> Image.Image:
    """Return one frame of a launch-trail puff (decision D-079): an outlined cloud of smoke
    that thins and breaks up as it is left behind; for a KO-strength launch a bigger puff of
    flame that cools to embers and then to smoke. The same shapes as dust."""
    frame = min(frame, len(FIERY_TRAIL) - 1)
    if fiery:
        ramp, size, picture = FIERY_TRAIL[frame]
        return build_dust(ramp, size, picture)
    return build_dust("smoke", 1, frame + 1)


# --- KO blast -------------------------------------------------------------------------------
KO_BEAM_LENGTHS: Final[tuple[int, ...]] = (70, 150, 184, 184, 176, 160, 130)
"""How far the KO beam reaches from its base, by picture, in pixels (decision D-079)."""
KO_BEAM_WIDTHS: Final[tuple[int, ...]] = (13, 22, 18, 14, 10, 6, 3)
"""Half its width at the base, by picture."""
KO_BEAM_ANGLES: Final[int] = 16
"""The beam's direction is rounded to one of this many angles (one picture each)."""
KO_BURST_RADII: Final[tuple[int, ...]] = (16, 24, 13)
"""The starburst at the base, by picture (gone after these)."""
KO_RING_RADII: Final[tuple[int, ...]] = (0, 10, 18, 26, 32, 36, 0)
KO_FLECKS: Final[tuple[tuple[float, float], ...]] = (
    (0.18, 0.9), (0.27, -1.1), (0.36, 1.4), (0.45, -0.7), (0.55, 1.2),
    (0.63, -1.5), (0.72, 0.6), (0.8, -1.0), (0.88, 1.6), (0.95, -0.4),
)  # fmt: skip
"""Specks along the beam: ``(share of its length, sideways in half-widths)``."""


def build_ko_beam(player_index: int, angle_index: int, frame: int) -> Image.Image:
    """Return one picture of a KO blast (decision D-079): a beam in the player's colour ramp
    (its darkest at the edge, white down the middle) that shoots out, holds and thins, a
    starburst and a ring where it starts, and specks thrown along it. It points
    ``angle_index * 360 / KO_BEAM_ANGLES`` degrees counter-clockwise from screen right, back
    toward the stage; its base is the picture's centre. Drawn per angle with pixel-exact
    polygons (never a rotated image) and cropped to what it draws, about its base."""
    from isofightr.ui.theme import player_ramp

    frame = min(frame, len(KO_BEAM_LENGTHS) - 1)
    light, base, dark, deep = ((*colour, 255) for colour in player_ramp(player_index))
    length, width = KO_BEAM_LENGTHS[frame], KO_BEAM_WIDTHS[frame]
    reach = max(KO_BEAM_LENGTHS) + 8
    side = 2 * reach + 1
    image = Image.new("RGBA", (side, side), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    centre = reach
    turn = 2.0 * math.pi * (angle_index % KO_BEAM_ANGLES) / KO_BEAM_ANGLES
    along = (math.cos(turn), -math.sin(turn))
    across = (-along[1], along[0])

    def at(forward: float, sideways: float) -> tuple[float, float]:
        return (
            centre + along[0] * forward + across[0] * sideways,
            centre + along[1] * forward + across[1] * sideways,
        )

    bands = ((1.0, deep), (0.86, dark), (0.66, base), (0.42, light), (0.18, WHITE))
    for share, colour in bands:
        half = max(width * share, 0.6)
        tip = length * (1.0 - (1.0 - share) * 0.25)
        draw.polygon([at(0, half), at(tip, 0), at(0, -half), at(-half * 0.6, 0)], fill=colour)
    if frame < len(KO_BURST_RADII):
        burst = KO_BURST_RADII[frame]
        for scale, colour in ((1.0, dark), (0.8, light), (0.5, WHITE)):
            draw.polygon(_star(centre, burst * scale, burst * scale * 0.35), fill=colour)
    ring = KO_RING_RADII[frame]
    if ring:
        colour = light if frame <= 2 else base if frame <= 4 else dark
        draw.ellipse((centre - ring, centre - ring, centre + ring, centre + ring), outline=colour)
    if frame >= 1:
        drift = 1.0 + 0.06 * frame
        for index, (share, sideways) in enumerate(KO_FLECKS):
            if (index + frame) % 4 == 0 and frame >= 5:
                continue
            x, y = at(length * min(share * drift, 1.05), sideways * (width + 4 + frame))
            colour = WHITE if index % 3 == 0 else light
            size = 1 if frame >= 4 else 2
            draw.rectangle(
                (round(x), round(y), round(x) + size - 1, round(y) + size - 1), fill=colour
            )
    box = image.getbbox()
    if box is None:
        return image
    half_w = max(centre - box[0], box[2] - 1 - centre)
    half_h = max(centre - box[1], box[3] - 1 - centre)
    return image.crop((centre - half_w, centre - half_h, centre + half_w + 1, centre + half_h + 1))


KO_BEAM_MARGIN = 20
"""How far inside the edge of the view a KO beam starts, in pixels."""


def ko_beam_placement(
    position: Vec3, normal: Vec3, camera_centre: tuple[int, int]
) -> tuple[int, tuple[float, float]]:
    """Return a KO beam's angle index and its base point in world pixels: where the fighter
    left, pulled inside the view, pointing back along the crossed face's normal."""
    sx, sy = project(position.x, position.y, position.z)
    left = camera_centre[0] - NATIVE_W / 2 + KO_BEAM_MARGIN
    right = camera_centre[0] + NATIVE_W / 2 - KO_BEAM_MARGIN
    bottom = camera_centre[1] - NATIVE_H / 2 + KO_BEAM_MARGIN
    top = camera_centre[1] + NATIVE_H / 2 - KO_BEAM_MARGIN
    base = (min(max(sx, left), right), min(max(sy, bottom), top))
    tip_x, tip_y = project(-normal.x, -normal.y, -normal.z)
    origin_x, origin_y = project(0.0, 0.0, 0.0)
    angle = math.atan2(tip_y - origin_y, tip_x - origin_x)
    step = 2 * math.pi / KO_BEAM_ANGLES
    return round(angle / step) % KO_BEAM_ANGLES, base


# --- launch streaks -------------------------------------------------------------------------
STREAK_SIZE: Final[int] = 33
STREAK_ANGLES: Final[int] = 16
STREAK_LINES: Final[tuple[tuple[float, int], ...]] = ((-5.0, 6), (0.0, 8), (5.0, 5))
"""``(sideways offset, length)`` of each speed line, in pixels."""
STREAK_START: Final[tuple[float, ...]] = (5.0, 9.0)
"""How far from the centre the lines start, by animation frame: they fly outward."""
STREAK_COLORS: Final[tuple[Rgba, ...]] = (WHITE, CLOUD)


def build_streak(angle: int, frame: int) -> Image.Image:
    """Return speed lines for a launch: three short strokes pointing along screen direction
    ``angle`` (of ``STREAK_ANGLES``, counter-clockwise from right), 1 px wide so they never
    hide the fighter behind them. The second frame is further out and fainter."""
    image = Image.new("RGBA", (STREAK_SIZE, STREAK_SIZE), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    turn = 2.0 * math.pi * (angle % STREAK_ANGLES) / STREAK_ANGLES
    along = (math.cos(turn), -math.sin(turn))  # image y runs down
    across = (-along[1], along[0])
    centre = (STREAK_SIZE - 1) / 2
    start = STREAK_START[min(frame, len(STREAK_START) - 1)]
    color = STREAK_COLORS[min(frame, len(STREAK_COLORS) - 1)]
    for sideways, length in STREAK_LINES:
        shorter = length - 2 * min(frame, 1)
        x0 = centre + across[0] * sideways + along[0] * start
        y0 = centre + across[1] * sideways + along[1] * start
        x1 = x0 + along[0] * shorter
        y1 = y0 + along[1] * shorter
        draw.line((round(x0), round(y0), round(x1), round(y1)), fill=color, width=1)
    return image


# --- move effects (decision D-060) ----------------------------------------------------------
FAMILIES: Final[dict[str, tuple[Rgba, Rgba, Rgba]]] = {
    "pale": (WHITE, _rgba("8fd3ff"), _rgba("4d9be6")),
    "stone": (CLOUD, CLOUD_SHADOW, CLOUD_EDGE),
    "wind": (WHITE, _rgba("8ff8e2"), _rgba("30e1b9")),
    "fire": (_rgba("fbff86"), _rgba("f9c22b"), _rgba("ea4f36")),
    "rune": (_rgba("eaaded"), _rgba("a884f3"), _rgba("905ea9")),
    "gold": (WHITE, _rgba("fbff86"), _rgba("f9c22b")),
    "vine": (_rgba("91db69"), _rgba("1ebc73"), _rgba("239063")),
}
"""``(core, mid, edge)`` colours of an effect by family: what kind of move made it."""
Family = tuple[Rgba, Rgba, Rgba]


def _with_alpha(color: Rgba, alpha: int) -> Rgba:
    return (color[0], color[1], color[2], alpha)


def _ring_dots(
    draw: ImageDraw.ImageDraw, centre: float, radius: float, count: int, color: Rgba, turn: float
) -> None:
    for index in range(count):
        angle = turn + 2.0 * math.pi * index / count
        x = centre + math.cos(angle) * radius
        y = centre + math.sin(angle) * radius
        draw.point((round(x), round(y)), fill=color)


def _circle(
    draw: ImageDraw.ImageDraw,
    centre: float,
    radius: float,
    fill: Rgba | None = None,
    outline: Rgba | None = None,
) -> None:
    box = (centre - radius, centre - radius, centre + radius, centre + radius)
    draw.ellipse(box, fill=fill, outline=outline)


def _canvas(size: int) -> tuple[Image.Image, ImageDraw.ImageDraw, float]:
    image = Image.new("RGBA", (size, size), TRANSPARENT)
    return image, ImageDraw.Draw(image), (size - 1) / 2


def _muzzle(colors: Family, variant: int, frame: int) -> Image.Image:
    image, draw, centre = _canvas(17)
    core, mid, edge = colors
    if frame == 0:
        draw.polygon(_star(centre, 5.0, 1.8), fill=core)
    elif frame == 1:
        _circle(draw, centre, 5.0, outline=mid)
        draw.polygon(_star(centre, 3.0, 1.2), fill=core)
    else:
        _ring_dots(draw, centre, 7.0, 8, edge, 0.3)
    return image


def _burst_hit(colors: Family, variant: int, frame: int) -> Image.Image:
    image, draw, centre = _canvas(29)
    core, mid, edge = colors
    if frame == 0:
        draw.polygon(_star(centre, 8.0, 3.0), fill=mid)
        draw.polygon(_star(centre, 5.0, 2.0), fill=core)
    elif frame == 1:
        _circle(draw, centre, 8.0, outline=mid)
        for index in range(8):
            angle = math.pi / 4 * index + 0.4
            x0, y0 = centre + math.cos(angle) * 9, centre + math.sin(angle) * 9
            x1, y1 = centre + math.cos(angle) * 12, centre + math.sin(angle) * 12
            draw.line((round(x0), round(y0), round(x1), round(y1)), fill=core)
    elif frame == 2:
        _ring_dots(draw, centre, 11.0, 16, edge, 0.0)
    else:
        _ring_dots(draw, centre, 13.0, 8, edge, 0.4)
    return image


def _burst_fade(colors: Family, variant: int, frame: int) -> Image.Image:
    image, draw, centre = _canvas(21)
    core, mid, edge = colors
    if frame == 0:
        _circle(draw, centre, 4.0, fill=_with_alpha(mid, 160))
        _circle(draw, centre, 2.0, fill=core)
    elif frame == 1:
        _circle(draw, centre, 6.0, outline=mid)
    else:
        _ring_dots(draw, centre, 8.0, 6, edge, 0.5)
    return image


def _burst_ground(colors: Family, variant: int, frame: int) -> Image.Image:
    width, height = 33, 21
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    core, mid, edge = colors
    cx, base = (width - 1) / 2, height - 6
    reach = 6 + frame * 4
    draw.ellipse((cx - reach, base - reach / 2, cx + reach, base + reach / 2), outline=mid)
    chips = ((-7, 3), (-2, 6), (4, 5), (8, 2), (0, 9))
    for index, (dx, up) in enumerate(chips):
        rise = up + frame * 2 - frame * frame
        color = core if index % 2 == 0 else edge
        x, y = round(cx + dx * (1 + frame * 0.3)), round(base - rise)
        draw.rectangle((x, y, x + 1, y + 1), fill=color)
    return image


def _glow(colors: Family, variant: int, frame: int) -> Image.Image:
    level, pulse = divmod(variant, 2)
    radius = 3 + level * 2 + pulse
    image, draw, centre = _canvas(2 * (radius + 2) + 1)
    core, mid, edge = colors
    _circle(draw, centre, radius, fill=_with_alpha(edge, 70))
    _circle(draw, centre, radius * 0.6, fill=_with_alpha(mid, 150))
    _circle(draw, centre, max(1.0, radius * 0.25), fill=core)
    _ring_dots(draw, centre, radius + 1, 3 + level, core, pulse * 0.9 + level)
    return image


def _pop(colors: Family, variant: int, frame: int) -> Image.Image:
    image, draw, centre = _canvas(35)
    core, mid, _ = colors
    _circle(draw, centre, 8.0 + frame * 4, outline=core if frame == 0 else mid)
    if frame < 2:
        _ring_dots(draw, centre, 5.0 + frame * 5, 8, core, 0.2)
    return image


def _ember(colors: Family, variant: int, frame: int) -> Image.Image:
    image = Image.new("RGBA", (3, 3), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    if frame == 0:
        draw.rectangle((0, 0, 1, 1), fill=colors[0])
    else:
        draw.point((1, 1), fill=colors[min(frame, 2)])
    return image


def _ribbon(colors: Family, variant: int, frame: int) -> Image.Image:
    image = Image.new("RGBA", (5, 5), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    radius = (2.0, 1.5, 1.0)[min(frame, 2)]
    alpha = (255, 190, 120)[min(frame, 2)]
    _circle(draw, 2.0, radius, fill=_with_alpha(colors[2], alpha))
    if frame < 2:
        draw.point((2, 2), fill=_with_alpha(colors[0], alpha))
    return image


FX_KINDS: Final[dict[str, tuple[int, int]]] = {
    "muzzle": (3, 2),
    "burst_hit": (4, 3),
    "burst_fade": (3, 3),
    "burst_ground": (3, 4),
    "glow": (1, 1),
    "pop": (3, 3),
    "ember": (3, 5),
    "ribbon": (3, 6),
}
"""``(frames, ticks per frame)`` of each effect kind."""
_FX_BUILDERS = {
    "muzzle": _muzzle,
    "burst_hit": _burst_hit,
    "burst_fade": _burst_fade,
    "burst_ground": _burst_ground,
    "glow": _glow,
    "pop": _pop,
    "ember": _ember,
    "ribbon": _ribbon,
}


def fx_lifetime(kind: str) -> int:
    """Return how many ticks an effect of ``kind`` lasts."""
    frames, ticks = FX_KINDS[kind]
    return frames * ticks


def build_fx(kind: str, family: str, variant: int, frame: int) -> Image.Image:
    """Return one frame of a move effect: ``kind`` is its shape, ``family`` its colours,
    ``variant`` a size or direction that depends on the kind."""
    frames, _ = FX_KINDS[kind]
    return _FX_BUILDERS[kind](FAMILIES[family], variant, min(frame, frames - 1))


# --- special-move effects (decision D-060, group 3) -----------------------------------------
WHIRL_FRAMES: Final[int] = 4
CRACK_SIZE: Final[tuple[int, int]] = (45, 23)
CRACK_ALPHAS: Final[tuple[int, ...]] = (255, 200, 130, 70)
"""Opacity of the ground crack as it fades out."""
CRACK_COLOR: Final[Rgba] = _rgba("3e3546")
CRACK_EDGE: Final[Rgba] = _rgba("625565")
CRACK_LINES: Final[tuple[tuple[tuple[float, float], ...], ...]] = (
    ((0.0, 0.0), (0.22, -0.1), (0.45, 0.02), (0.8, -0.12), (0.98, -0.02)),
    ((0.0, 0.0), (-0.25, 0.08), (-0.5, -0.05), (-0.78, 0.1), (-0.97, 0.0)),
    ((0.0, 0.0), (0.12, 0.35), (0.3, 0.55), (0.42, 0.9)),
    ((0.0, 0.0), (-0.1, -0.4), (-0.32, -0.6), (-0.4, -0.92)),
    ((0.0, 0.0), (0.3, -0.45), (0.55, -0.7)),
    ((0.0, 0.0), (-0.3, 0.5), (-0.6, 0.72)),
)
"""Crack branches from the centre, in units of the ellipse's half width and half height."""


def _whirl(colors: Family, variant: int, frame: int) -> Image.Image:
    """A wind ring around the body: two arcs of an ellipse that turn with ``variant``."""
    width, height = 43, 31
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    core, mid, edge = colors
    turn = (variant % WHIRL_FRAMES) * 45
    for box, color, offset in (
        ((1, 6, width - 2, height - 7), mid, 0),
        ((6, 10, width - 7, height - 11), core, 90),
    ):
        for start in (turn + offset, turn + offset + 180):
            draw.arc(box, start, start + 110, fill=color)
    _ring_dots(draw, (width - 1) / 2, 14.0, 3, _with_alpha(edge, 200), turn / 30.0)
    return image


def _glint(colors: Family, variant: int, frame: int) -> Image.Image:
    """A four-point sparkle; ``variant`` 1 is its bigger pulse."""
    image, draw, centre = _canvas(11)
    reach = 3 + (variant % 2) * 2
    draw.line((centre - reach, centre, centre + reach, centre), fill=colors[0])
    draw.line((centre, centre - reach, centre, centre + reach), fill=colors[0])
    draw.point((centre, centre), fill=colors[1])
    return image


def _vine(colors: Family, variant: int, frame: int) -> Image.Image:
    """One link of a vine: a knot, with a leaf on every other link."""
    image, draw, centre = _canvas(5)
    core, mid, edge = colors
    draw.rectangle((centre - 1, centre - 1, centre, centre), fill=mid)
    draw.point((centre, centre), fill=edge)
    if variant % 2:
        draw.point((centre + 1, centre - 2), fill=core)
        draw.point((centre - 2, centre + 1), fill=core)
    return image


def _streak_down(colors: Family, variant: int, frame: int) -> Image.Image:
    """Three short vertical strokes above a diving fighter."""
    image = Image.new("RGBA", (15, 11), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    color = colors[0] if frame == 0 else colors[1]
    for x, top, length in ((2, 2, 6), (7, 0, 8), (12, 3, 5)):
        draw.line((x, top + frame * 2, x, top + length), fill=color)
    return image


FX_KINDS.update({"whirl": (1, 1), "glint": (1, 1), "vine": (1, 1), "streak_down": (2, 3)})
_FX_BUILDERS.update({"whirl": _whirl, "glint": _glint, "vine": _vine, "streak_down": _streak_down})


def build_crack(stage_of_fade: int) -> Image.Image:
    """Return the ground crack left by a heavy landing: jagged branches inside an iso
    ellipse, drawn flat on the ground and fading out over ``CRACK_ALPHAS``."""
    width, height = CRACK_SIZE
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    alpha = CRACK_ALPHAS[min(stage_of_fade, len(CRACK_ALPHAS) - 1)]
    cx, cy = (width - 1) / 2, (height - 1) / 2
    for index, branch in enumerate(CRACK_LINES):
        points = [(cx + x * (cx - 1), cy + y * (cy - 1)) for x, y in branch]
        color = CRACK_COLOR if index < 4 else CRACK_EDGE
        draw.line(points, fill=_with_alpha(color, alpha), width=1)
    draw.ellipse((cx - 2, cy - 1, cx + 2, cy + 1), fill=_with_alpha(CRACK_COLOR, alpha))
    return image


# --- shield bubble and small extras (decision D-060, groups 4 and 5) ------------------------
SHIELD_FILL_ALPHA: Final[int] = 78
SHIELD_FACET_ALPHA: Final[int] = 120
SHIELD_RIM_ALPHA: Final[int] = 230
SHIELD_SHIMMER_FRAMES: Final[int] = 2


def build_shield(color: Rgba, width: int, height: int, frame: int) -> Image.Image:
    """Return the shield bubble: a faceted, translucent dome in the player's colour with a
    bright rim and a highlight that shimmers between two frames. Its size is the shield's,
    so it visibly shrinks as the shield wears down."""
    width, height = max(width, 5), max(height, 5)
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    box = (0, 0, width - 1, height - 1)
    draw.ellipse(box, fill=_with_alpha(color, SHIELD_FILL_ALPHA))
    facets = Image.new("RGBA", (width, height), TRANSPARENT)
    lines = ImageDraw.Draw(facets)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    ring = [
        (cx + math.cos(math.pi / 3 * i + frame * 0.5) * cx * 0.55,
         cy + math.sin(math.pi / 3 * i + frame * 0.5) * cy * 0.55)
        for i in range(6)
    ]  # fmt: skip
    facet = _with_alpha(WHITE, SHIELD_FACET_ALPHA)
    lines.polygon(ring, outline=facet)
    for index, (x, y) in enumerate(ring):
        angle = math.pi / 3 * index + frame * 0.5
        lines.line((x, y, cx + math.cos(angle) * cx, cy + math.sin(angle) * cy), fill=facet)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    # Replace, never blend: every pixel keeps a palette colour.
    drawn = facets.getchannel("A").point(lambda value: 255 if value else 0)
    image.paste(facets, (0, 0), ImageChops.multiply(mask, drawn))
    draw.ellipse(box, outline=_with_alpha(color, 255))
    start = 200 + frame * 25
    draw.arc(
        (1, 1, width - 2, height - 2), start, start + 60, fill=_with_alpha(WHITE, SHIELD_RIM_ALPHA)
    )
    return image


def _ripple(colors: Family, variant: int, frame: int) -> Image.Image:
    """A ring spreading over a shield where a hit landed."""
    image, draw, centre = _canvas(23)
    _circle(draw, centre, 3.0 + frame * 3.5, outline=colors[0] if frame == 0 else colors[1])
    if frame == 0:
        _circle(draw, centre, 1.5, fill=colors[0])
    return image


def _air_ring(colors: Family, variant: int, frame: int) -> Image.Image:
    """A flat ring under the feet of an air jump, with a few feathers of wind."""
    width, height = 27, 15
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    reach = 5 + frame * 3
    color = colors[0] if frame == 0 else colors[1]
    draw.ellipse((cx - reach, cy - reach / 2, cx + reach, cy + reach / 2), outline=color)
    for dx in (-reach - 1, reach + 1):
        draw.line((cx + dx, cy, cx + dx, cy + 2 + frame), fill=colors[2])
    return image


def _slash(colors: Family, variant: int, frame: int) -> Image.Image:
    """A cut line across a slashing hit."""
    image, draw, centre = _canvas(27)
    reach = 8 + frame * 3
    draw.line(
        (centre - reach, centre + reach * 0.6, centre + reach, centre - reach * 0.6), fill=colors[0]
    )
    if frame == 0:
        draw.line(
            (
                centre - reach + 1,
                centre + reach * 0.6 + 1,
                centre + reach - 1,
                centre - reach * 0.6 + 1,
            ),
            fill=colors[1],
        )
    return image


def _implode(colors: Family, variant: int, frame: int) -> Image.Image:
    """A ring pulling inward (a darkness hit): it shrinks from frame to frame."""
    image, draw, centre = _canvas(27)
    _circle(draw, centre, 11.0 - frame * 4, outline=colors[1 if frame < 2 else 0])
    _ring_dots(draw, centre, 12.0 - frame * 4, 6, colors[2], frame * 0.5)
    return image


def _gather(colors: Family, variant: int, frame: int) -> Image.Image:
    """A spark drawn in toward a charging hand (decision D-079): a plus of light that shrinks
    to a point as it arrives."""
    image, draw, centre = _canvas(7)
    core, mid, edge = colors
    reach = 2 - frame
    if reach > 0:
        draw.line((centre - reach, centre, centre + reach, centre), fill=mid if frame else edge)
        draw.line((centre, centre - reach, centre, centre + reach), fill=mid if frame else edge)
    draw.point((centre, centre), fill=core)
    return image


FX_KINDS.update({"ripple": (3, 3), "air_ring": (3, 3), "slash": (2, 3), "implode": (3, 3)})
FX_KINDS["gather"] = (3, 3)
_FX_BUILDERS["gather"] = _gather
_FX_BUILDERS.update(
    {"ripple": _ripple, "air_ring": _air_ring, "slash": _slash, "implode": _implode}
)


# --- dust and ground rings (decision D-079) -------------------------------------------------
Ramp = tuple[Rgba, Rgba, Rgba, Rgba]
DUST_RAMPS: Final[dict[str, Ramp]] = {
    "stone": (CLOUD, CLOUD_SHADOW, CLOUD_EDGE, _rgba("3e3546")),
    "earth": (_rgba("ab947a"), _rgba("966c6c"), _rgba("694f62"), _rgba("45293f")),
    "sand": (_rgba("fdcbb0"), _rgba("fca790"), _rgba("e6904e"), _rgba("9e4539")),
    "snow": (WHITE, CLOUD, _rgba("8fd3ff"), _rgba("4d65b4")),
    "ash": (CLOUD_SHADOW, CLOUD_EDGE, _rgba("625565"), _rgba("2e222f")),
    "spray": (WHITE, _rgba("8fd3ff"), _rgba("4d9be6"), _rgba("323353")),
    "moss": (_rgba("cddf6c"), _rgba("91db69"), _rgba("1ebc73"), _rgba("165a4c")),
    "holo": (_rgba("8ff8e2"), _rgba("30e1b9"), _rgba("0eaf9b"), _rgba("0b5e65")),
    "smoke": (CLOUD, CLOUD_SHADOW, CLOUD_EDGE, _rgba("625565")),
    "flame": (_rgba("fbff86"), _rgba("f9c22b"), _rgba("f57d4a"), _rgba("ae2334")),
    "embers": (_rgba("f9c22b"), _rgba("f57d4a"), _rgba("ea4f36"), _rgba("6e2727")),
}
"""``(light, mid, dark, outline)`` of each stage's dust (``Stage.dust``)."""
DUST_DIAMETERS: Final[dict[int, tuple[int, ...]]] = {
    0: (4, 6, 7, 6, 5),
    1: (6, 8, 10, 9, 7),
    2: (8, 11, 13, 12, 10),
}
"""A puff's diameter in pixels by size and picture: it swells, holds and thins."""


def _disc_mask(size: int, cx: float, cy: float, radius: float) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    if radius > 0:
        ImageDraw.Draw(mask).ellipse(
            (cx - radius, cy - radius, cx + radius - 1, cy + radius - 1), fill=255
        )
    return mask


def build_dust(ramp: str, size: int, frame: int) -> Image.Image:
    """Return one picture of a dust puff (decision D-079): a round cloud lit from the top
    left, outlined in the ramp's darkest colour while it is fresh, then thinning to a
    scatter of its light colour as it breaks up. Square, the puff's bottom on the last row."""
    light, mid, dark, outline = DUST_RAMPS[ramp]
    diameters = DUST_DIAMETERS[min(size, 2)]
    frame = min(frame, len(diameters) - 1)
    diameter = diameters[frame]
    side = max(diameters) + 2
    image = Image.new("RGBA", (side, side), TRANSPARENT)
    cx, cy = side / 2, side - 1 - diameter / 2
    body = _disc_mask(side, cx, cy, diameter / 2)
    if frame == 0:  # fresh: a bright blob in its outline
        image.paste(outline, (0, 0), body)
        image.paste(light, (0, 0), _disc_mask(side, cx, cy, diameter / 2 - 1))
        return image
    if frame <= 2:
        image.paste(outline, (0, 0), body)
        inner = _disc_mask(side, cx, cy, diameter / 2 - 1)
        image.paste(dark, (0, 0), inner)
        lit = _disc_mask(side, cx + 0.5, cy + 0.5, diameter / 2 - 1.5)
        image.paste(mid, (0, 0), ImageChops.multiply(inner, lit))
        high = _disc_mask(side, cx - diameter * 0.12, cy - diameter * 0.14, diameter * 0.3)
        image.paste(light, (0, 0), ImageChops.multiply(inner, high))
        return image
    # Thinning (no outline): a checker of its colours, then a sparse scatter of dots.
    pixels = body.load()
    assert pixels is not None
    for y in range(side):
        for x in range(side):
            if not pixels[x, y]:
                continue
            if (frame == 3 and (x + y) % 2 == 0) or (
                frame >= 4 and x % 2 == 0 and (y + x // 2) % 3 == 0
            ):
                image.putpixel((x, y), light if y < cy else mid)
    return image


RING_RADII: Final[dict[str, tuple[int, ...]]] = {
    "dust": (9, 13, 17, 20, 22),
    "shock": (12, 19, 25, 30, 33),
    "tech": (7, 11, 14, 16, 17),
}
"""Half-width in pixels of a ground ring by style and picture (it is half as tall)."""
TECH_RING: Final[Ramp] = (WHITE, _rgba("8fd3ff"), _rgba("4d9be6"), _rgba("323353"))


def build_ground_ring(style: str, ramp: str, frame: int) -> Image.Image:
    """Return one picture of a ring spreading on the ground (decision D-079): an iso
    ellipse, a light band inside a dark one while fresh, then one thin band, then dotted. A
    landing's ring is in the stage's dust, a slam's is its dust with a white crest, a tech's
    is pale blue."""
    radii = RING_RADII[style]
    frame = min(frame, len(radii) - 1)
    radius = radii[frame]
    width, height = 2 * max(radii) + 3, max(radii) + 3
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    light, mid, dark, outline = TECH_RING if style == "tech" else DUST_RAMPS[ramp]
    crest = WHITE if style == "shock" else light
    cx, cy = (width - 1) / 2, (height - 1) / 2

    def ellipse(reach: float, color: Rgba) -> None:
        draw.ellipse((cx - reach, cy - reach / 2, cx + reach, cy + reach / 2), outline=color)

    if frame <= 1:
        ellipse(radius + 1, outline)
        ellipse(radius, crest)
        ellipse(radius - 1, mid)
    elif frame <= 3:
        ellipse(radius, mid if frame == 2 else dark)
        ellipse(radius - 1, light if frame == 2 else mid)
    else:
        ellipse(radius, dark)
        pixels = image.load()
        assert pixels is not None
        for y in range(height):
            for x in range(width):
                if pixels[x, y][3] and (x // 2) % 2:
                    pixels[x, y] = TRANSPARENT
    return image


# --- moments (decision D-079, group 4) ------------------------------------------------------


def _clank(colors: Family, variant: int, frame: int) -> Image.Image:
    """Two blades meeting (a clank or a grab clash): a bright cross that flies apart into
    four sparks."""
    image, draw, centre = _canvas(25)
    core, mid, edge = colors
    if frame == 0:
        for sign in (1, -1):
            draw.line(
                (centre - 7, centre - 7 * sign, centre + 7, centre + 7 * sign), fill=edge, width=3
            )
            draw.line((centre - 6, centre - 6 * sign, centre + 6, centre + 6 * sign), fill=core)
        _circle(draw, centre, 2.0, fill=core)
        return image
    reach = 5.0 + frame * 4.0
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        x, y = centre + dx * reach, centre + dy * reach * 0.7
        tail = 2 if frame == 1 else 1
        draw.line((x - dx * tail, y - dy * tail, x, y), fill=mid if frame == 1 else edge)
    if frame == 1:
        draw.polygon(_star(centre, 5.0, 1.6), fill=mid)
        draw.polygon(_star(centre, 3.0, 1.0), fill=core)
    return image


def _catch(colors: Family, variant: int, frame: int) -> Image.Image:
    """A small four-point glint that pops and shrinks (a hand catching a ledge)."""
    image, draw, centre = _canvas(13)
    core, mid, edge = colors
    reach = (4, 6, 3)[min(frame, 2)]
    for dx, dy in ((1, 0), (0, 1)):
        draw.line(
            (centre - dx * reach, centre - dy * reach, centre + dx * reach, centre + dy * reach),
            fill=edge if frame == 2 else mid,
        )
    draw.line((centre - 1, centre, centre + 1, centre), fill=core)
    draw.line((centre, centre - 1, centre, centre + 1), fill=core)
    return image


def _tech(colors: Family, variant: int, frame: int) -> Image.Image:
    """The flash of a tech: a white star with a pale ring spreading round it."""
    image, draw, centre = _canvas(31)
    core, mid, edge = colors
    if frame < 2:
        size = 7.0 if frame == 0 else 9.0
        draw.polygon(_star(centre, size, size * 0.3), fill=mid)
        draw.polygon(_star(centre, size * 0.6, size * 0.2), fill=core)
    radius = 6.0 + frame * 3.0
    draw.ellipse(
        (centre - radius, centre - radius / 2, centre + radius, centre + radius / 2),
        outline=core if frame < 2 else edge,
    )
    return image


def _shard(colors: Family, variant: int, frame: int) -> Image.Image:
    """A splinter of a broken shield: a sliver of glass that turns as it falls."""
    image, draw, centre = _canvas(9)
    core, mid, edge = colors
    turn = (variant + frame) % 4
    shapes = (
        ((-3, -1), (3, -2), (1, 2)),
        ((-1, -3), (2, 2), (-2, 1)),
        ((-3, 1), (2, -1), (3, 2)),
        ((0, -3), (2, 1), (-2, 3)),
    )
    points = [(centre + x, centre + y) for x, y in shapes[turn]]
    draw.polygon(points, fill=mid if frame < 2 else edge, outline=edge)
    if frame < 2:
        draw.point(points[0], fill=core)
    return image


DIZZY_FRAMES: Final[int] = 8
"""Turns of the stars over a dizzy fighter's head."""


def _dizzy(colors: Family, variant: int, frame: int) -> Image.Image:
    """Three little stars circling over a dizzy fighter's head, on a flat ring; ``variant``
    is how far round they have gone."""
    width, height = 23, 11
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    core, mid, edge = colors
    cx, cy = (width - 1) / 2, (height - 1) / 2
    for index in range(3):
        turn = 2.0 * math.pi * (index / 3 + variant / DIZZY_FRAMES)
        x, y = cx + math.cos(turn) * 8.5, cy + math.sin(turn) * 3.0
        near = math.sin(turn) > 0  # the front of the ring is lower on screen
        colour = core if near else mid
        draw.point((round(x), round(y)), fill=colour)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            draw.point((round(x) + dx, round(y) + dy), fill=mid if near else edge)
    return image


SLEEP_FRAMES: Final[int] = 6
"""Steps of the z's rising over a napping fighter's head (decision D-080)."""


def _sleep(colors: Family, variant: int, frame: int) -> Image.Image:
    """Little z's drifting up and to the side over a napping fighter (Nimbus's Static Nap,
    decision D-080): three of them, smaller as they rise, one step higher each ``variant``,
    the top one paler, with a drop shadow in the family's edge colour so they read on a
    light sky."""
    width, height = 15, 19
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    core, mid, edge = colors
    for index, size in enumerate((5, 4, 3)):
        rise = (variant + index * SLEEP_FRAMES // 3) % SLEEP_FRAMES
        left = 1 + index * 3 + rise // 2
        top = height - 2 - size - 2 * rise - index * 2
        if top < 1 or rise == SLEEP_FRAMES - 1:
            continue
        right, bottom = left + size - 1, top + size - 1
        strokes = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(strokes)
        draw.line((left, top, right, top), fill=255)
        draw.line((right, top, left, bottom), fill=255)
        draw.line((left, bottom, right, bottom), fill=255)
        shadow = Image.new("L", image.size, 0)
        shadow.paste(strokes, (1, 1))
        image.paste(edge, (0, 0), ImageChops.subtract(shadow, strokes))
        image.paste(core if rise < SLEEP_FRAMES - 2 else mid, (0, 0), strokes)
    return image


ARRIVE_SIZE: Final[tuple[int, int]] = (21, 71)
ARRIVE_FRAMES: Final[int] = 6


def build_arrive(player_index: int, frame: int) -> Image.Image:
    """Return one picture of the column of light a fighter comes back in (decision D-079):
    it strikes in the player's colours, then narrows and lifts away, leaving a few rising
    sparkles. Its bottom row is the platform; it stands behind the fighter in the world."""
    from isofightr.ui.theme import player_ramp

    width, height = ARRIVE_SIZE
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    light, base, _, _ = ((*colour, 255) for colour in player_ramp(player_index))
    cx = (width - 1) // 2
    halves = (9, 7, 5, 3, 1, 0)
    frame = min(frame, ARRIVE_FRAMES - 1)
    half = halves[frame]
    top = 0 if frame < 3 else (frame - 2) * 14
    if half:
        draw.rectangle((cx - half, top, cx + half, height - 1), fill=base)
        if half > 2:
            draw.rectangle((cx - half + 2, top, cx + half - 2, height - 1), fill=light)
        core = max(half // 3, 0)
        draw.rectangle((cx - core, top, cx + core, height - 1), fill=WHITE)
        for y in range(top, min(top + 6, height)):  # a soft top: thinner row by row
            for x in range(cx - half, cx + half + 1):
                if (x + y) % (2 + (top + 6 - y) // 2) != 0:
                    image.putpixel((x, y), TRANSPARENT)
    for index, (dx, rise) in enumerate(((-7, 10), (6, 22), (-4, 34), (8, 46), (-8, 54))):
        y = height - 1 - rise - frame * 5
        if 0 <= y < height - 1 and (index + frame) % 2 == 0:
            draw.point((cx + dx, y), fill=WHITE)
            draw.point((cx + dx, y + 1), fill=light)
    return image


FX_KINDS.update(
    {
        "clank": (3, 2),
        "catch": (3, 2),
        "tech": (4, 2),
        "shard": (4, 4),
        "dizzy": (1, 1),
        "sleep": (1, 1),
    }
)
_FX_BUILDERS.update(
    {
        "clank": _clank,
        "catch": _catch,
        "tech": _tech,
        "shard": _shard,
        "dizzy": _dizzy,
        "sleep": _sleep,
    }
)
