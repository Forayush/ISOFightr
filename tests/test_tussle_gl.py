"""Tussle's stance on its HUD card (decision D-087, M29 group 3): needs a real OpenGL window
(``pytest -m gl``)."""

from typing import Any

import pytest

from isofightr.data.character_loader import load_character
from isofightr.data.stage_loader import load_stage

pytestmark = pytest.mark.gl


def test_the_card_lights_the_stance_tussle_is_in_and_only_for_tussle(window: Any) -> None:
    from isofightr.scenes.battle import BattleView, combat_info

    window.switch_to()
    view = BattleView(
        window.pixel_buffer,
        load_stage("training_grid"),
        [load_character("tussle"), load_character("rook")],
        training=True,
    )
    window.show_view(view)
    tussle = view.match.fighters[0]
    assert len(view.hud._stance_marks[0]) == 2 and view.hud._stance_marks[1] == []
    assert view.hud.stance_shown(1) is None
    for stance in (0, 1, 0):
        tussle.stance = stance
        view.on_draw()
        assert view.hud.stance_shown(0) == stance
        name = tussle.character.stances[stance].name
        assert combat_info(tussle).endswith(f"stance {name}"), "F2 says which stance"
    stock = view.hud._stock_icons[0][0]
    mark = view.hud._stance_marks[0][0][1]
    assert mark.center_y - mark.height / 2 >= stock.center_y + stock.height / 2, (
        "the marks sit over the stock pips"
    )
    assert "stance" not in combat_info(view.match.fighters[1])
