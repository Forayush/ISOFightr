"""Robustness (decision D-081, M24 group 3): a crash log instead of a silent exit, settings
that cannot be half-written, and replays that know which rules they were recorded under."""

from datetime import datetime
from pathlib import Path

import pytest

from helpers import make_match
from isofightr import __version__
from isofightr.crash import CRASH_LOGS_KEPT, EXIT_CRASH, guarded, write_crash_log
from isofightr.settings import Settings, load_settings, save_settings
from isofightr.sim.input_frame import NEUTRAL_INPUT
from isofightr.sim.replay import SIM_VERSION, Recorder, from_data, to_data, version_note

WHEN = datetime(2026, 11, 28, 12, 30, 5)


def _broken() -> int:
    raise RuntimeError("the renderer fell over")


def test_an_unexpected_error_leaves_a_crash_log_and_tells_the_player(tmp_path: Path) -> None:
    told: list[str] = []
    code = guarded(_broken, lambda: tmp_path, ["isofightr", "--battle"], lambda: WHEN, told.append)
    assert code == EXIT_CRASH
    [log] = list(tmp_path.glob("crash-*.log"))
    text = log.read_text(encoding="utf-8")
    assert __version__ in text and "--battle" in text
    assert "RuntimeError: the renderer fell over" in text and "Traceback" in text
    assert len(told) == 1 and str(log) in told[0]


def test_a_crash_with_nowhere_to_write_still_tells_the_player(tmp_path: Path) -> None:
    def nowhere() -> Path:
        raise OSError("read-only")

    told: list[str] = []
    assert guarded(_broken, nowhere, ["isofightr"], lambda: WHEN, told.append) == EXIT_CRASH
    assert "No report could be saved" in told[0]


def test_quitting_is_not_a_crash(tmp_path: Path) -> None:
    def quits() -> int:
        raise SystemExit(0)

    with pytest.raises(SystemExit):
        guarded(quits, lambda: tmp_path, ["isofightr"], lambda: WHEN, print)
    assert guarded(lambda: 0, lambda: tmp_path, ["isofightr"], lambda: WHEN, print) == 0
    assert not list(tmp_path.glob("crash-*.log"))


def test_only_the_newest_crash_logs_are_kept(tmp_path: Path) -> None:
    for second in range(CRASH_LOGS_KEPT + 4):
        write_crash_log(tmp_path, f"crash {second}", datetime(2026, 11, 28, 12, 0, second))
    logs = list(tmp_path.glob("crash-*.log"))
    assert len(logs) == CRASH_LOGS_KEPT
    write_crash_log(tmp_path, "same second", datetime(2026, 11, 28, 12, 0, 13))
    assert len(list(tmp_path.glob("crash-*.log"))) == CRASH_LOGS_KEPT, "two in a second: both"


def test_settings_are_never_half_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "settings.toml"
    save_settings(path, Settings(music_volume=3))
    before = path.read_text(encoding="utf-8")

    def interrupted(source: object, target: object) -> None:
        raise OSError("the power went")

    monkeypatch.setattr("isofightr.settings.os.replace", interrupted)
    with pytest.raises(OSError):
        save_settings(path, Settings(music_volume=9))
    assert path.read_text(encoding="utf-8") == before, "the old file is whole"
    assert load_settings(path).music_volume == 3
    monkeypatch.undo()
    save_settings(path, Settings(music_volume=9))
    assert load_settings(path).music_volume == 9
    assert not list(tmp_path.glob("*.partial")), "nothing left behind"


def _recorded() -> dict[str, object]:
    match = make_match("training_grid", stocks=None)
    recorder = Recorder("training_grid", ("rook", "rook"), 1, match.rules)
    for _ in range(30):
        frames = [NEUTRAL_INPUT, NEUTRAL_INPUT]
        recorder.record(frames)
        match.tick(frames)
    return to_data(recorder.finish(match))


def test_a_replay_keeps_the_rules_version_it_was_recorded_under() -> None:
    data = _recorded()
    assert data["sim"] == SIM_VERSION
    replay = from_data(data)
    assert replay.sim_version == SIM_VERSION and version_note(replay) is None


def test_an_old_or_newer_replay_says_why_it_may_not_match() -> None:
    data = _recorded()
    del data["sim"]
    old = from_data(data)
    assert old.sim_version == 0
    assert "before replays kept the rules' version" in (version_note(old) or "")
    data["sim"] = SIM_VERSION + 1
    assert "a newer game made it" in (version_note(from_data(data)) or "")
    data["sim"] = SIM_VERSION - 1
    assert f"version {SIM_VERSION - 1}" in (version_note(from_data(data)) or "")
