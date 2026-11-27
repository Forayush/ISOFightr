"""The CPU's exact speed-ups (decision D-081, M24 group 2): each must give what it replaced."""

from dataclasses import replace

from helpers import make_match
from isofightr.ai import terrain
from isofightr.ai.belief import _rebuilt
from isofightr.ai.view import observe
from isofightr.data.stage_loader import load_stage
from isofightr.sim.fighter import StateId


def test_terrain_is_remembered_by_the_stage_object_not_by_hashing_it() -> None:
    stage = load_stage("lily_pads")
    first = terrain.regions(stage)
    assert terrain.regions(stage) is first, "the same stage: the same answer, no work"
    again = load_stage("lily_pads")
    assert again is not stage and terrain.regions(again) == first, "an equal stage agrees"
    table = terrain.links(stage, 2.5, 3.0)
    assert terrain.links(stage, 2.5, 3.0) is table
    assert terrain.links(stage, 3.5, 3.0) is not table, "other values, another entry"


def test_a_rebuilt_view_is_the_view_replace_would_make() -> None:
    match = make_match("sky_ruins", ("rook", "mote"), stocks=None)
    view = observe(match).fighters[1]
    changes = {"state": StateId.ATTACK, "state_frame": 7, "hitlag": 3, "launch": None}
    assert _rebuilt(view, **changes) == replace(view, **changes)
    assert _rebuilt(view) == view
