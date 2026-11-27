"""Players can be told apart with any colour vision (decision D-081, M24 group 4).

Each pair of player colours must stay apart in Oklab under the Machado et al. (2009) full-
severity simulations of protanopia, deuteranopia and tritanopia, as well as in normal vision.
With P4 green the closest pair was 0.087 (deutan) and 0.049 (tritan); with P4 aqua the worst is
0.142, at 0.214 in normal vision."""

import itertools
import math

from isofightr.render import placeholder_art as art
from isofightr.ui import theme

LEAST_APART = 0.14
MACHADO = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
               (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
               (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
               (0.004733, 0.691367, 0.303900)),
}  # fmt: skip


def _linear(channel: int) -> float:
    value = channel / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _oklab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = rgb
    lms = (
        0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b,
    )
    l_, m_, s_ = (max(value, 0.0) ** (1 / 3) for value in lms)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def _seen(colour: tuple[int, int, int], vision: str) -> tuple[float, float, float]:
    linear = tuple(_linear(channel) for channel in colour)
    if vision == "normal":
        return _oklab(linear)  # type: ignore[arg-type]
    matrix = MACHADO[vision]
    simulated = tuple(
        min(1.0, max(0.0, sum(matrix[row][col] * linear[col] for col in range(3))))
        for row in range(3)
    )
    return _oklab(simulated)  # type: ignore[arg-type]


def closest_pair(colours: list[tuple[int, int, int]], vision: str) -> float:
    seen = [_seen(colour, vision) for colour in colours]
    return min(math.dist(a, b) for a, b in itertools.combinations(seen, 2))


def test_every_pair_of_player_colours_stays_apart_in_any_colour_vision() -> None:
    colours = list(theme.PLAYER_COLORS)
    for vision in ("normal", "protan", "deutan", "tritan"):
        assert closest_pair(colours, vision) >= LEAST_APART, vision


def test_the_old_green_failed_and_the_measure_says_so() -> None:
    """The guard measures what it claims: today's set before D-081 fails it."""
    old = [theme.RED, theme.SKY, theme.GOLD, theme.GREEN]
    assert closest_pair(old, "deutan") < 0.1 and closest_pair(old, "tritan") < 0.06


def test_every_place_draws_the_same_player_colours() -> None:
    for index, colour in enumerate(theme.PLAYER_COLORS):
        assert art.player_color(index)[:3] == colour, "rings and markers"
        assert theme.player_ramp(index)[1] == colour, "HUD and menus: the ramp's base"
