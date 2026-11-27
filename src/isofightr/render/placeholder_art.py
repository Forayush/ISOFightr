"""Procedural placeholder art, drawn with Pillow at startup.

Implements "Placeholder art" in the plan note "09 - Art Direction": two-tone diamond blocks
for tiles, a colored capsule with a facing arrow for fighters, plus the blob shadow and
player ring from "03 - Isometric World and Rendering". Gameplay work never waits on art, and
the renderer treats these exactly like final sprites.

Pure Pillow (no ``arcade``), so shapes and sizes are unit tested. All coordinates in this
module are image coordinates (origin top-left, y down).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from isofightr.config import DECK_THICKNESS, NATIVE_H, NATIVE_W, TILE_H, TILE_W, Z_PX
from isofightr.render.iso import project
from isofightr.render.tints import GLOW_RAMP, PHASE_RAMP, on_ramp
from isofightr.sim.input_frame import Dir8
from isofightr.sim.stage import Stage

type Rgba = tuple[int, int, int, int]

TRANSPARENT: Final[Rgba] = (0, 0, 0, 0)
WHITE: Final[Rgba] = (255, 255, 255, 255)
INK: Final[Rgba] = (24, 20, 37, 255)

# --- Tiles ---------------------------------------------------------------------------------
HALF_TILE_W: Final[int] = TILE_W // 2
HALF_TILE_H: Final[int] = TILE_H // 2
GRASS_LIP_PX: Final[int] = 3
"""How far the top color hangs over the side faces, like turf over a cliff edge."""


@dataclass(frozen=True, slots=True)
class TilePalette:
    """Colors of one block: two top tones (checker), the lit left face, the shaded right."""

    top_light: Rgba
    top_dark: Rgba
    left: Rgba
    right: Rgba
    lip: Rgba | None = None


DEFAULT_TILE_PALETTE: Final[str] = "grass"
TILE_PALETTES: Final[dict[str, TilePalette]] = {
    "grass": TilePalette(
        top_light=(116, 196, 98, 255),
        top_dark=(94, 176, 88, 255),
        left=(150, 116, 90, 255),
        right=(110, 84, 72, 255),
        lip=(62, 137, 72, 255),
    ),
    "grid": TilePalette(
        top_light=(198, 206, 222, 255),
        top_dark=(166, 176, 198, 255),
        left=(112, 120, 144, 255),
        right=(82, 88, 112, 255),
    ),
    "stone": TilePalette(
        top_light=(172, 170, 178, 255),
        top_dark=(150, 148, 160, 255),
        left=(112, 108, 124, 255),
        right=(84, 80, 98, 255),
    ),
}
DECK_PALETTE: Final[TilePalette] = TilePalette(
    top_light=(222, 178, 116, 255),
    top_dark=(202, 156, 98, 255),
    left=(150, 104, 66, 255),
    right=(118, 80, 54, 255),
)
DECK_SIDE_PX: Final[int] = round(DECK_THICKNESS * Z_PX)
REVIVAL_PALETTE: Final[TilePalette] = TilePalette(
    top_light=(236, 244, 255, 255),
    top_dark=(236, 244, 255, 255),
    left=(150, 190, 240, 255),
    right=(110, 150, 215, 255),
)
PLATFORM_SHADOW: Final[Rgba] = (16, 20, 40, 72)

# --- Fighters ------------------------------------------------------------------------------
FIGHTER_CANVAS: Final[int] = 64
FIGHTER_PIVOT_X: Final[int] = 32
FIGHTER_PIVOT_FROM_BOTTOM: Final[int] = 8
"""Feet pivot at (32, 8) from the bottom-left of the canvas (plan note 09)."""
BODY_HALF_WIDTH: Final[int] = 7
BODY_HEIGHT: Final[int] = 40
CROUCH_BODY_HEIGHT: Final[int] = 28
"""The capsule crouching or in a down tilt: about the share of the crouch hurtbox."""
"""2.5 world units at 16 px per unit."""
HEAD_HEIGHT: Final[int] = 12
ARROW_CENTRE_ABOVE_FEET: Final[int] = 17
ARROW_BACK: Final[float] = 4.0
ARROW_FRONT: Final[float] = 6.0
ARROW_HEAD: Final[float] = 3.0
ARROW_OUTLINE_WIDTH: Final[int] = 3
ARROW_HEAD_OUTLINE_WIDTH: Final[int] = 2
OUTLINE_SHADE: Final[float] = 0.45
HEAD_SHADE: Final[float] = 0.7
EYE_HEIGHT_ABOVE_FEET: Final[int] = 33
EYE_SPREAD: Final[int] = 2

PLAYER_COLORS: Final[tuple[Rgba, ...]] = (
    (232, 59, 59, 255),
    (77, 155, 230, 255),
    (249, 194, 43, 255),
    (48, 225, 185, 255),
)
"""P1 red, P2 blue, P3 yellow, P4 aqua (plan note 09; green until decision D-081). Player indices
wrap around."""
LYING_HALF_LENGTH: Final[int] = BODY_HEIGHT // 2
LYING_HEIGHT: Final[int] = BODY_HALF_WIDTH * 2
"""A knocked-down fighter is the same capsule on its side."""
FULL_TURN_DEGREES: Final[int] = 360
DIM_SHADE: Final[float] = 0.55
"""Brightness of a helpless fighter's sprite."""

# --- Hit sparks and attack swings ----------------------------------------------------------
SPARK_SIZES: Final[tuple[int, ...]] = (15, 23, 31, 43)
"""Canvas size of a spark, by tier: light, medium, heavy, KO strength. Odd, so it has a
centre pixel."""
SPARK_FRAME_SCALE: Final[tuple[float, ...]] = (0.55, 1.0, 1.0)
"""How much of the canvas each animation frame fills. The last frame is only an outline."""
SPARK_POINTS: Final[int] = 4
SPARK_INNER_RATIO: Final[float] = 0.3
SPARK_CORE_RATIO: Final[float] = 0.6
"""Size of the bright core of a spark, relative to the whole star."""
SPARK_COLORS: Final[dict[str, tuple[Rgba, Rgba]]] = {
    "normal": ((255, 244, 180, 255), (249, 194, 43, 255)),
    "slash": ((255, 255, 255, 255), (150, 220, 255, 255)),
    "fire": ((255, 230, 150, 255), (240, 96, 40, 255)),
    "electric": ((255, 255, 255, 255), (120, 200, 255, 255)),
    "ice": ((240, 250, 255, 255), (130, 200, 240, 255)),
    "darkness": ((220, 170, 255, 255), (120, 60, 180, 255)),
}
"""``(core, edge)`` colors of a spark, by hit effect name."""
SWING_ALPHA: Final[int] = 150
SWING_RIM_ALPHA: Final[int] = 230
SHIELD_ALPHA: Final[int] = 120
SHIELD_RIM_ALPHA: Final[int] = 220
SPHERE_WIDTH_PER_UNIT: Final[float] = TILE_W / 2 * math.sqrt(2.0)
"""Screen half-width in pixels of a sphere of radius 1: the projection of ``x - y``."""
SPHERE_HEIGHT_PER_UNIT: Final[float] = math.sqrt(2 * (TILE_H / 2) ** 2 + Z_PX**2)
"""Screen half-height in pixels of a sphere of radius 1 (``-(x + y) * 8 + z * 16``)."""

# --- UI ------------------------------------------------------------------------------------
PANEL_FILL: Final[Rgba] = (24, 28, 52, 215)
PANEL_BORDER: Final[Rgba] = (236, 240, 255, 255)
DIM_OVERLAY: Final[Rgba] = (8, 10, 24, 150)
"""Drawn over the frozen battle while paused."""
STOCK_ICON_SIZE: Final[int] = 7
BUBBLE_SIZE: Final[int] = 15
"""Size of the marker shown at the screen edge for a fighter that is out of view."""
THUMBNAIL_SCALE: Final[int] = 4
"""A stage thumbnail is drawn at one over this, so a cell is 8x4 pixels."""
THUMBNAIL_PADDING: Final[int] = 4
THUMBNAIL_MAX_SIZE: Final[tuple[int, int]] = (150, 110)
THUMBNAIL_MAX_SCALE: Final[int] = 8
"""Smallest diamonds a thumbnail shrinks to (1/8 of a tile)."""

# --- Shadows -------------------------------------------------------------------------------
SHADOW_WIDTH: Final[int] = 20
SHADOW_HEIGHT: Final[int] = 10


@dataclass(frozen=True, slots=True)
class ShadowVariant:
    """How the blob shadow looks at one height band: it shrinks and fades as you rise."""

    max_height: float
    """Use this variant while the fighter is at most this far above the surface, in units."""
    blob_width: int
    blob_height: int
    blob_alpha: int


SHADOW_VARIANTS: Final[tuple[ShadowVariant, ...]] = (
    ShadowVariant(max_height=0.75, blob_width=14, blob_height=8, blob_alpha=128),
    ShadowVariant(max_height=2.5, blob_width=12, blob_height=6, blob_alpha=104),
    ShadowVariant(max_height=float("inf"), blob_width=8, blob_height=4, blob_alpha=80),
)

# --- Sky -----------------------------------------------------------------------------------
SKY_BANDS: Final[tuple[Rgba, ...]] = (
    (43, 62, 121, 255),
    (52, 80, 146, 255),
    (62, 100, 168, 255),
    (76, 124, 188, 255),
    (94, 148, 204, 255),
    (118, 172, 216, 255),
    (148, 196, 226, 255),
    (182, 218, 234, 255),
)


def shade(color: Rgba, factor: float) -> Rgba:
    """Return ``color`` with its RGB scaled by ``factor`` (alpha unchanged)."""
    red, green, blue, alpha = color
    return (round(red * factor), round(green * factor), round(blue * factor), alpha)


def tile_palette(tile: str) -> TilePalette:
    """Return the palette for a tile name, falling back to the default look."""
    return TILE_PALETTES.get(tile, TILE_PALETTES[DEFAULT_TILE_PALETTE])


def diamond_row_range(column: int) -> tuple[int, int]:
    """Return the first and last row of the 32x16 top diamond in a pixel column.

    The edges step 1 px down per 2 px across (the classic 2:1 pixel-art slope), so
    neighbouring tiles tessellate.
    """
    from_edge = column if column < HALF_TILE_W else TILE_W - 1 - column
    return (HALF_TILE_H - 1 - from_edge // 2, HALF_TILE_H + from_edge // 2)


def build_block(palette: TilePalette, light: bool, side_px: int) -> Image.Image:
    """Return a block sprite: a 32x16 top diamond over side faces ``side_px`` tall."""
    image = Image.new("RGBA", (TILE_W, TILE_H + side_px), TRANSPARENT)
    pixels = image.load()
    assert pixels is not None
    top = palette.top_light if light else palette.top_dark
    for column in range(TILE_W):
        first, last = diamond_row_range(column)
        face = palette.left if column < HALF_TILE_W else palette.right
        for row in range(first, last + 1):
            pixels[column, row] = top
        for offset in range(side_px):
            lipped = palette.lip is not None and offset < GRASS_LIP_PX
            pixels[column, last + 1 + offset] = palette.lip if lipped and palette.lip else face
    return image


def build_tile(tile: str, light: bool, side_px: int) -> Image.Image:
    """Return the block sprite for a stage cell whose sides hang ``side_px`` below its top."""
    return build_block(tile_palette(tile), light, side_px)


def build_deck(light: bool) -> Image.Image:
    """Return one cell of a soft platform deck: a thin wooden slab."""
    return build_block(DECK_PALETTE, light, DECK_SIDE_PX)


def build_revival_platform() -> Image.Image:
    """Return the small glowing platform a fighter stands on after a KO."""
    return build_block(REVIVAL_PALETTE, True, DECK_SIDE_PX)


def build_platform_shadow() -> Image.Image:
    """Return the translucent diamond a soft platform casts on the ground cell beneath it."""
    image = Image.new("RGBA", (TILE_W, TILE_H), TRANSPARENT)
    pixels = image.load()
    assert pixels is not None
    for column in range(TILE_W):
        first, last = diamond_row_range(column)
        for row in range(first, last + 1):
            pixels[column, row] = PLATFORM_SHADOW
    return image


NO_PLAYER: Final[int] = -1
"""The colour index of something that stands for no player (the Fighters screen's
stand-ins, decision D-077): its shadow has no coloured ring."""


def player_color(player_index: int) -> Rgba:
    """Return a player's color; indices beyond four wrap around."""
    return PLAYER_COLORS[player_index % len(PLAYER_COLORS)]


def build_fighter(
    player_index: int,
    facing: Dir8,
    lying: bool = False,
    spin_degrees: int = 0,
    flash: bool = False,
    dim: bool = False,
    crouching: bool = False,
    phase: bool = False,
    glow: bool = False,
) -> Image.Image:
    """Return the 64x64 placeholder fighter: a capsule, a darker head and a facing arrow.

    The arrow points where the facing direction goes on screen. Fighters facing toward the
    camera also get eyes, so front and back read differently at a glance.

    Args:
        player_index: picks the color.
        facing: where the arrow points.
        lying: draw the knocked-down pose (the capsule on its side) instead.
        spin_degrees: turn the standing sprite about its middle, counterclockwise on
            screen (tumbling, rolling).
        flash: paint every pixel white (hit flash, charge blink).
        dim: darken the sprite (helpless fall).
        crouching: draw the capsule ``CROUCH_BODY_HEIGHT`` tall (crouching, a down tilt).
        phase: the spectral tint of a fighter hits cannot touch (decision D-079).
        glow: the warm tint of a charge's throb (decision D-079).
    """
    height = CROUCH_BODY_HEIGHT if crouching else BODY_HEIGHT
    image = _build_lying(player_index) if lying else _build_standing(player_index, facing, height)
    if spin_degrees % FULL_TURN_DEGREES and not lying:
        # Pillow measures the centre from the image's top-left corner, in pixel edges.
        middle = (FIGHTER_PIVOT_X, FIGHTER_CANVAS - FIGHTER_PIVOT_FROM_BOTTOM - BODY_HEIGHT / 2)
        image = image.rotate(spin_degrees, resample=Image.Resampling.NEAREST, center=middle)
    if flash:
        white = Image.new("RGBA", image.size, WHITE)
        white.putalpha(image.getchannel("A"))
        image = white
    elif phase or glow:
        image = _on_ramp(image, PHASE_RAMP if phase else GLOW_RAMP)
    elif dim:
        alpha = image.getchannel("A")
        image = Image.eval(image.convert("RGB"), lambda value: round(value * DIM_SHADE)).convert(
            "RGBA"
        )
        image.putalpha(alpha)
    return image


def _on_ramp(image: Image.Image, ramp: tuple[tuple[int, int, int], ...]) -> Image.Image:
    """Redraw every colour of ``image`` by its lightness on ``ramp`` (decision D-079)."""
    tinted = image.copy()
    pixels = tinted.load()
    assert pixels is not None
    for y in range(tinted.height):
        for x in range(tinted.width):
            red, green, blue, alpha = pixels[x, y]
            if alpha:
                pixels[x, y] = (*on_ramp((red, green, blue), ramp), alpha)
    return tinted


def _build_lying(player_index: int) -> Image.Image:
    color = player_color(player_index)
    image = Image.new("RGBA", (FIGHTER_CANVAS, FIGHTER_CANVAS), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    feet_row = FIGHTER_CANVAS - FIGHTER_PIVOT_FROM_BOTTOM
    left = FIGHTER_PIVOT_X - LYING_HALF_LENGTH
    right = FIGHTER_PIVOT_X + LYING_HALF_LENGTH - 1
    top = feet_row - LYING_HEIGHT
    draw.rounded_rectangle(
        (left, top, right, feet_row - 1),
        radius=BODY_HALF_WIDTH - 1,
        fill=color,
        outline=shade(color, OUTLINE_SHADE),
    )
    draw.ellipse(
        (left + 1, top + 1, left + HEAD_HEIGHT, feet_row - 2), fill=shade(color, HEAD_SHADE)
    )
    return image


def _build_standing(player_index: int, facing: Dir8, height: int = BODY_HEIGHT) -> Image.Image:
    color = player_color(player_index)
    outline = shade(color, OUTLINE_SHADE)
    image = Image.new("RGBA", (FIGHTER_CANVAS, FIGHTER_CANVAS), TRANSPARENT)
    draw = ImageDraw.Draw(image)

    feet_row = FIGHTER_CANVAS - FIGHTER_PIVOT_FROM_BOTTOM  # first row below the feet
    left = FIGHTER_PIVOT_X - BODY_HALF_WIDTH
    right = FIGHTER_PIVOT_X + BODY_HALF_WIDTH - 1
    top = feet_row - height
    drop = BODY_HEIGHT - height  # a crouching capsule's eyes sit this much lower, with the head
    draw.rounded_rectangle(
        (left, top, right, feet_row - 1), radius=BODY_HALF_WIDTH - 1, fill=color, outline=outline
    )
    draw.ellipse((left + 1, top + 1, right - 1, top + HEAD_HEIGHT), fill=shade(color, HEAD_SHADE))

    screen_x, screen_y_up = project(facing.world.x, facing.world.y)
    length = (screen_x**2 + screen_y_up**2) ** 0.5
    direction = (screen_x / length, -screen_y_up / length)  # image space: y down
    if direction[1] >= 0:
        eye_row = feet_row - EYE_HEIGHT_ABOVE_FEET + drop
        eye_centre = FIGHTER_PIVOT_X + round(direction[0] * EYE_SPREAD)
        for eye in (eye_centre - EYE_SPREAD, eye_centre + EYE_SPREAD - 1):
            image.putpixel((eye, eye_row), WHITE)
            image.putpixel((eye, eye_row + 1), INK)

    arrow = round(ARROW_CENTRE_ABOVE_FEET * height / BODY_HEIGHT)  # stays mid-body
    centre = (FIGHTER_PIVOT_X - 0.5, feet_row - arrow - 0.5)
    _draw_arrow(draw, centre, direction)
    return image


def _draw_arrow(
    draw: ImageDraw.ImageDraw, centre: tuple[float, float], direction: tuple[float, float]
) -> None:
    """Draw a white arrow with a dark outline through ``centre`` along ``direction``."""
    dx, dy = direction
    side = (-dy, dx)
    tail = (centre[0] - dx * ARROW_BACK, centre[1] - dy * ARROW_BACK)
    tip = (centre[0] + dx * ARROW_FRONT, centre[1] + dy * ARROW_FRONT)
    neck = (tip[0] - dx * ARROW_HEAD, tip[1] - dy * ARROW_HEAD)
    head = [
        tip,
        (neck[0] + side[0] * ARROW_HEAD, neck[1] + side[1] * ARROW_HEAD),
        (neck[0] - side[0] * ARROW_HEAD, neck[1] - side[1] * ARROW_HEAD),
    ]
    draw.line((tail, tip), fill=INK, width=ARROW_OUTLINE_WIDTH)
    draw.polygon(head, fill=INK, outline=INK, width=ARROW_HEAD_OUTLINE_WIDTH)
    draw.line((tail, neck), fill=WHITE, width=1)
    draw.polygon(head, fill=WHITE)


def build_spark(tier: int, effect: str, frame: int) -> Image.Image:
    """Return one frame of a hit spark: a four-point star that grows, then leaves an outline.

    Args:
        tier: 0 light to 3 KO strength; picks the size.
        effect: the hit effect name (``Effect.value``); picks the colors.
        frame: animation frame, 0 to 2.
    """
    size = SPARK_SIZES[min(tier, len(SPARK_SIZES) - 1)]
    core, edge = SPARK_COLORS.get(effect, SPARK_COLORS["normal"])
    image = Image.new("RGBA", (size, size), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    centre = (size - 1) / 2
    outer = centre * SPARK_FRAME_SCALE[min(frame, len(SPARK_FRAME_SCALE) - 1)]
    inner = outer * SPARK_INNER_RATIO
    points = _star(centre, outer, inner)
    if frame >= len(SPARK_FRAME_SCALE) - 1:
        draw.polygon(points, outline=edge)
    else:
        draw.polygon(points, fill=edge)
        draw.polygon(_star(centre, outer * SPARK_CORE_RATIO, inner * SPARK_CORE_RATIO), fill=core)
    # Polygon rasterising is not quite symmetric; mirror it so the spark is.
    for flip in (Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM):
        image = Image.alpha_composite(image.transpose(flip), image)
    return image


def _star(centre: float, outer: float, inner: float) -> list[tuple[float, float]]:
    points = []
    for index in range(SPARK_POINTS * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.pi * index / SPARK_POINTS
        points.append((centre + math.sin(angle) * radius, centre - math.cos(angle) * radius))
    return points


def sphere_screen_size(radius: float) -> tuple[int, int]:
    """Return the ``(width, height)`` in pixels of a world sphere's outline on screen."""
    width = max(1, round(radius * SPHERE_WIDTH_PER_UNIT * 2))
    height = max(1, round(radius * SPHERE_HEIGHT_PER_UNIT * 2))
    return (width, height)


def build_swing(player_index: int, radius: float) -> Image.Image:
    """Return the placeholder "attack swing": a translucent blob the size of a hitbox.

    Until moves have animations this is the only visual of an attack, and it is drawn exactly
    where the hitbox is, so what you see is what hits.
    """
    width, height = sphere_screen_size(radius)
    red, green, blue, _ = player_color(player_index)
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        (0, 0, width - 1, height - 1),
        fill=(255, 255, 255, SWING_ALPHA),
        outline=(red, green, blue, SWING_RIM_ALPHA),
    )
    return image


def build_projectile(player_index: int, radius: float) -> Image.Image:
    """Return a placeholder projectile: a solid player-colored ball with a bright core, the
    size of its hitbox."""
    width, height = sphere_screen_size(radius)
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    draw.ellipse((0, 0, width - 1, height - 1), fill=player_color(player_index), outline=INK)
    draw.ellipse(
        (width // 4, height // 4, width - 1 - width // 4, height - 1 - height // 4), fill=WHITE
    )
    return image


def build_shield(player_index: int, radius: float) -> Image.Image:
    """Return the shield bubble: a translucent player-colored ellipse of the shield's size."""
    width, height = sphere_screen_size(radius)
    red, green, blue, _ = player_color(player_index)
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        (0, 0, width - 1, height - 1),
        fill=(red, green, blue, SHIELD_ALPHA),
        outline=(255, 255, 255, SHIELD_RIM_ALPHA),
    )
    return image


def build_panel(
    width: int, height: int, fill: Rgba = PANEL_FILL, border: Rgba = PANEL_BORDER
) -> Image.Image:
    """Return a UI panel: a filled rectangle with a 1 px border and clipped corners."""
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width - 1, height - 1), fill=fill, outline=border)
    for corner in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)):
        image.putpixel(corner, TRANSPARENT)
    return image


def build_stock_icon(player_index: int) -> Image.Image:
    """Return a stock icon: a small disc in the player's color."""
    image = Image.new("RGBA", (STOCK_ICON_SIZE, STOCK_ICON_SIZE), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    last = STOCK_ICON_SIZE - 1
    draw.ellipse((0, 0, last, last), fill=player_color(player_index), outline=INK)
    return image


def build_bubble(player_index: int) -> Image.Image:
    """Return the off-screen marker: a white bubble with the player's color inside."""
    image = Image.new("RGBA", (BUBBLE_SIZE, BUBBLE_SIZE), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    last = BUBBLE_SIZE - 1
    draw.ellipse((0, 0, last, last), fill=WHITE, outline=INK)
    draw.ellipse((3, 3, last - 3, last - 3), fill=player_color(player_index))
    return image


def _thumbnail_size(stage: Stage, scale: int, tallest: float) -> tuple[int, int]:
    half_w, half_h = TILE_W // scale // 2, TILE_H // scale // 2
    span = stage.size_x + stage.size_y
    lift = Z_PX // scale
    return (
        span * half_w + 2 * THUMBNAIL_PADDING,
        span * half_h + round(tallest * lift) + 2 * THUMBNAIL_PADDING,
    )


def build_stage_thumbnail(
    stage: Stage, max_width: int = THUMBNAIL_MAX_SIZE[0], max_height: int = THUMBNAIL_MAX_SIZE[1]
) -> Image.Image:
    """Return a small isometric picture of a stage, made from its grid: no art to draw.

    Every solid cell is a small diamond (darker where it is lower); soft platforms are drawn
    on top in the deck color. Big stages are drawn with smaller diamonds so the picture fits
    ``max_width`` by ``max_height``.
    """
    heights = [cell.top for row in stage.cells for cell in row if cell is not None]
    heights += [platform.z for platform in stage.soft_platforms]
    tallest = max(heights)
    scale = THUMBNAIL_SCALE
    while scale < THUMBNAIL_MAX_SCALE:
        width, height = _thumbnail_size(stage, scale, tallest)
        if width <= max_width and height <= max_height:
            break
        scale += 1
    cell_w, cell_h = TILE_W // scale, TILE_H // scale
    lift = Z_PX // scale
    half_w, half_h = cell_w // 2, cell_h // 2
    width, height = _thumbnail_size(stage, scale, tallest)
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    origin_x = THUMBNAIL_PADDING + stage.size_y * half_w
    origin_y = THUMBNAIL_PADDING + round(tallest * lift)

    def diamond(cx: float, cy: float, z: float, color: Rgba) -> None:
        left = origin_x + (cx - cy) * half_w
        top = origin_y + (cx + cy) * half_h - z * lift
        draw.polygon(
            [
                (left, top),
                (left + half_w, top + half_h),
                (left, top + cell_h),
                (left - half_w, top + half_h),
            ],
            fill=color,
        )

    for cy, row in enumerate(stage.cells):
        for cx, cell in enumerate(row):
            if cell is None:
                continue
            palette = tile_palette(cell.tile)
            top_color = palette.top_light if (cx + cy) % 2 == 0 else palette.top_dark
            diamond(cx, cy, cell.top, top_color)
    for platform in stage.soft_platforms:
        for cy in range(platform.y0, platform.y1):
            for cx in range(platform.x0, platform.x1):
                light = (cx + cy) % 2 == 0
                color = DECK_PALETTE.top_light if light else DECK_PALETTE.top_dark
                diamond(cx, cy, platform.z, color)
    return image


def shadow_variant_index(height_above_surface: float) -> int:
    """Return which :data:`SHADOW_VARIANTS` entry applies at a height above the surface."""
    for index, variant in enumerate(SHADOW_VARIANTS):
        if height_above_surface <= variant.max_height:
            return index
    return len(SHADOW_VARIANTS) - 1


def build_shadow(player_index: int, variant_index: int) -> Image.Image:
    """Return the blob shadow with the player-colored ring around it (20x10); without the
    ring for :data:`NO_PLAYER`."""
    variant = SHADOW_VARIANTS[variant_index]
    image = Image.new("RGBA", (SHADOW_WIDTH, SHADOW_HEIGHT), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    left = (SHADOW_WIDTH - variant.blob_width) // 2
    top = (SHADOW_HEIGHT - variant.blob_height) // 2
    draw.ellipse(
        (left, top, left + variant.blob_width - 1, top + variant.blob_height - 1),
        fill=(0, 0, 0, variant.blob_alpha),
    )
    if player_index != NO_PLAYER:
        draw.ellipse(
            (0, 0, SHADOW_WIDTH - 1, SHADOW_HEIGHT - 1), outline=player_color(player_index)
        )
    return image


VOID_RING_DASHES: Final[int] = 8
"""How many dashes the ring of a fighter with no ground below is broken into."""
VOID_RING_WIDTH: Final[int] = 2
"""And how thick its dashes are: thicker than a ring on the ground, to be found far below."""
HEIGHT_LINE_STEP: Final[int] = 2
"""A height line is one dot every this many pixels, with ink between the dots so that it
shows on light ground and on dark."""
LINE_INK: Final[Rgba] = (46, 34, 47, 255)
COVERED_LINE_STEP: Final[int] = 4
"""And every this many where the stage is in front of it."""
PLANE_GRID_RADIUS: Final[int] = 3
"""The plane grid of the "Strong" depth aid reaches this many cells from the fighter's."""
PLANE_GRID_COLOR: Final[Rgba] = (199, 220, 208, 255)
OUTLINE_FILL_ALPHA: Final[int] = 72
"""How strongly a hidden fighter's own picture shows inside its outline (0 to 255)."""


def build_void_ring(player_index: int) -> Image.Image:
    """Return the marker of a fighter with no ground below (decision D-065): the player's
    ring, dashed, with no shadow in it (there is nothing for a shadow to fall on)."""
    image = Image.new("RGBA", (SHADOW_WIDTH, SHADOW_HEIGHT), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    turn = 360 / VOID_RING_DASHES
    for dash in range(VOID_RING_DASHES):
        start = dash * turn - turn / 4
        draw.arc(
            (0, 0, SHADOW_WIDTH - 1, SHADOW_HEIGHT - 1),
            start,
            start + turn / 2,
            fill=player_color(player_index),
            width=VOID_RING_WIDTH,
        )
    return image


def build_ring(player_index: int, dashed: bool = False) -> Image.Image:
    """Return a player's ring alone, whole or dashed: what is drawn, dithered, where the
    stage is in front of a marker."""
    if dashed:
        return build_void_ring(player_index)
    image = Image.new("RGBA", (SHADOW_WIDTH, SHADOW_HEIGHT), TRANSPARENT)
    ImageDraw.Draw(image).ellipse(
        (0, 0, SHADOW_WIDTH - 1, SHADOW_HEIGHT - 1), outline=player_color(player_index)
    )
    return image


def dithered(image: Image.Image) -> Image.Image:
    """Return a picture with every other pixel removed in a checkerboard: half strength
    without a new colour or a blend."""
    thinned = image.copy()
    pixels = thinned.load()
    assert pixels is not None
    for y in range(thinned.height):
        for x in range(thinned.width):
            if (x + y) % 2:
                pixels[x, y] = TRANSPARENT
    return thinned


def build_height_line(player_index: int, pixels: int, step: int = HEIGHT_LINE_STEP) -> Image.Image:
    """Return the dotted line from a fighter's marker up to its feet: one pixel wide,
    ``pixels`` tall, a dot of the player's colour every ``step`` pixels from the bottom. The
    line in the open has ink between its dots; the thinner one drawn where the stage is in
    front has nothing."""
    gaps = LINE_INK if step == HEIGHT_LINE_STEP else TRANSPARENT
    image = Image.new("RGBA", (1, max(pixels, 1)), gaps)
    for row in range(image.height - 1, -1, -step):
        image.putpixel((0, row), player_color(player_index))
    return image


def build_outline(image: Image.Image, player_index: int) -> Image.Image:
    """Return what shows of a fighter the stage hides (decision D-065): a one-pixel outline of
    its picture in the player's colour, with the picture itself faint inside it. One pixel
    bigger than ``image`` on every side."""
    padded = Image.new("RGBA", (image.width + 2, image.height + 2), TRANSPARENT)
    padded.paste(image.convert("RGBA"), (1, 1))
    solid = padded.getchannel("A").point(lambda value: 255 if value >= 128 else 0)
    grown = solid.filter(ImageFilter.MaxFilter(3))
    edge = ImageChops.subtract(grown, solid)
    faint = padded.copy()
    faint.putalpha(solid.point(lambda value: OUTLINE_FILL_ALPHA if value else 0))
    faint.paste(Image.new("RGBA", padded.size, player_color(player_index)), (0, 0), edge)
    return faint


def build_afterimage(image: Image.Image, player_index: int, alpha: int) -> Image.Image:
    """Return an afterimage of a fighter's picture (decision D-066): its silhouette, solid in
    the player's colour at ``alpha`` (0 to 255)."""
    picture = image.convert("RGBA")
    silhouette = Image.new("RGBA", picture.size, player_color(player_index))
    silhouette.putalpha(picture.getchannel("A").point(lambda value: alpha if value >= 128 else 0))
    return silhouette


def build_plane_grid(void: Sequence[Sequence[bool]]) -> Image.Image:
    """Return the "Strong" depth aid's picture of the reference plane around a fighter that
    is off the stage: the outlines of the void cells near it, dotted, thinning toward the
    edge. ``void[row][column]`` says whether the cell that many rows (world y) and columns
    (world x) from the far corner is empty; the grid is square."""
    cells = len(void)
    width, height = cells * TILE_W, cells * TILE_H
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    pixels = image.load()
    assert pixels is not None
    middle = (cells - 1) / 2
    for row in range(cells):
        for column in range(cells):
            if not void[row][column]:
                continue
            far = max(abs(row - middle), abs(column - middle)) / max(middle, 1.0)
            skip = 2 if far < 0.5 else 4
            # The cell's far corner on the picture, then its two far edges.
            left = width // 2 + (column - row) * HALF_TILE_W
            top = (column + row) * (TILE_H // 2)
            for step in range(HALF_TILE_W):
                if step % skip:
                    continue
                for x, y in ((left + step, top + step // 2), (left - 1 - step, top + step // 2)):
                    if 0 <= x < width and 0 <= y < height:
                        pixels[x, y] = PLANE_GRID_COLOR
    return image


def build_moving_shadow(columns: int, rows: int) -> Image.Image:
    """Return the shadow a moving platform of ``columns`` by ``rows`` cells casts on the ground
    under it: its own flat 2:1 outline, in the colour of the shadow a resting platform's
    cells have painted on them (decision D-063)."""
    half_w, half_h = TILE_W // 2, TILE_H // 2
    width, height = (columns + rows) * half_w, (columns + rows) * half_h
    image = Image.new("RGBA", (width, height), TRANSPARENT)
    draw = ImageDraw.Draw(image)
    # The far corner, the right one (+x), the near one, the left one (+y).
    draw.polygon(
        (
            (rows * half_w, 0),
            (width - 1, columns * half_h),
            (columns * half_w, height - 1),
            (0, rows * half_h),
        ),
        fill=PLATFORM_SHADOW,
    )
    return image


def build_sky() -> Image.Image:
    """Return the 640x360 banded sky gradient used until stages have real backgrounds."""
    image = Image.new("RGBA", (NATIVE_W, NATIVE_H), SKY_BANDS[-1])
    band_height = NATIVE_H // len(SKY_BANDS)
    for index, color in enumerate(SKY_BANDS):
        image.paste(color, (0, index * band_height, NATIVE_W, (index + 1) * band_height))
    return image
