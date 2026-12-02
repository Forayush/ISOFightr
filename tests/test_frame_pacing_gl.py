"""Frame pacing with a real window (``pytest -m gl``): the atlas starts large with room for
many textures, and a sprite bank's textures stay bounded however many frames are shown."""

from typing import Any

import pytest

from isofightr.config import ATLAS_CAPACITY, ATLAS_SIZE, SPRITE_TEXTURE_CACHE
from isofightr.data.sprite_sheet import load_sprite_set
from isofightr.sim.input_frame import Dir8

pytestmark = pytest.mark.gl


def test_the_window_atlas_starts_large_with_room_for_many_textures(window: Any) -> None:
    atlas = window.ctx.default_atlas
    side = min(ATLAS_SIZE, window.ctx.info.MAX_TEXTURE_SIZE)
    assert atlas.size[0] >= side and atlas.size[1] >= side
    assert atlas._capacity == ATLAS_CAPACITY


def test_a_sprite_bank_keeps_a_bounded_number_of_frame_textures(window: Any) -> None:
    from isofightr.render.sprite_bank import SpriteBank

    sprite_set = load_sprite_set("rook")
    assert sprite_set is not None
    bank = SpriteBank(sprite_set)
    keys = list(sprite_set.frames)
    assert len(keys) > 2 * SPRITE_TEXTURE_CACHE
    for key in keys:
        anim, pose, direction = key.split("/")
        bank.texture(anim, int(pose), Dir8[direction], 0)
    assert len(bank._textures) == SPRITE_TEXTURE_CACHE
    bank.warm(1)
    assert len(bank._textures) == SPRITE_TEXTURE_CACHE, "warming colours sheets, not frames"
