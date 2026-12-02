"""Frame pacing: bounded texture caches and the collector kept quiet during a match.

A four-CPU match used to crash after about 90 seconds: every texture cache kept everything,
so Arcade's atlas ran out of texture slots. Full garbage collections took 23 to 62 ms.
"""

import gc

import pytest

from isofightr import gc_quiet
from isofightr.render.lru import LruDict


def test_an_lru_dict_drops_the_least_recently_used_entry() -> None:
    cache: LruDict[str, int] = LruDict(2)
    cache["a"] = 1
    cache["b"] = 2
    assert cache.get("a") == 1  # "a" is now the newest
    cache["c"] = 3
    assert list(cache) == ["a", "c"]
    assert cache.get("b") is None
    assert cache.get("b", 7) == 7


def test_an_lru_dict_rewrite_refreshes_and_never_exceeds_its_limit() -> None:
    cache: LruDict[int, int] = LruDict(3)
    for key in range(10):
        cache[key] = key
        cache[0] = 0  # kept alive by being written again
        assert len(cache) <= 3
    assert 0 in cache and 9 in cache


def test_an_lru_dict_needs_room_for_one() -> None:
    with pytest.raises(ValueError):
        LruDict(0)


def test_settle_freezes_what_exists_and_thaw_gives_it_back() -> None:
    try:
        gc_quiet.settle()
        assert gc.get_freeze_count() > 0
        gc_quiet.settle()  # settling twice does not stack: it thaws first
        assert gc.get_freeze_count() > 0
    finally:
        gc_quiet.thaw()
    assert gc.get_freeze_count() == 0


def test_the_collector_still_frees_cycles_made_after_settling() -> None:
    class Node:
        partner: "Node | None" = None

    try:
        gc_quiet.settle()
        first, second = Node(), Node()
        first.partner, second.partner = second, first
        del first, second
        assert gc.collect() >= 2
    finally:
        gc_quiet.thaw()
