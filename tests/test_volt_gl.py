"""Volt's static meter on its HUD card (decision D-083, M25 group 3): needs a real OpenGL
window (``pytest -m gl``)."""

from typing import Any

import pytest

from isofightr.data.character_loader import load_character
from isofightr.data.stage_loader import load_stage

pytestmark = pytest.mark.gl


def test_the_card_shows_a_bolt_per_stored_charge_and_only_for_volt(window: Any) -> None:
    from isofightr.scenes.battle import BattleView

    window.switch_to()
    view = BattleView(
        window.pixel_buffer,
        load_stage("training_grid"),
        [load_character("volt"), load_character("rook")],
        training=True,
    )
    window.show_view(view)
    volt = view.match.fighters[0]
    assert len(view.hud._static_pips[0]) == 3 and view.hud._static_pips[1] == []
    for charge in (0, 2, 3, 0):
        volt.static_charge = charge
        view.on_draw()
        assert view.hud.static_shown(0) == charge
    stock = view.hud._stock_icons[0][0]
    bolt = view.hud._static_pips[0][0][0]
    assert bolt.bottom >= stock.top, "the bolts sit over the stock pips"
