"""The court gate on "Run on Colab" / "Send to Colab" (drive_link.send_game, POST /api/drive/send/{stem}).

A game whose court is not set up is refused with plain words and nothing lands in the Drive inbox; the one
way round it is the explicit "anyway" flag. A game whose court is set up is sent, court files and all. The
check is the one the rows and Process a game use (court_mapper.setup_missing), so they always agree.

Everything happens in a temp folder: the clips, data and models folders and the Drive folder are all
pointed there (no real game is touched). Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import api_drive       # noqa: E402
import api_seasons     # noqa: E402
import config          # noqa: E402
import court_mapper    # noqa: E402
import dash_common     # noqa: E402
import drive_link      # noqa: E402
import library         # noqa: E402

STEM = "gate_game"
VIDEO = f"clips/{STEM}.mp4"


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A pretend laptop: one game video, no court files, an empty Drive folder. Returns the Drive folder."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    (tmp_path / "clips" / f"{STEM}.mp4").write_bytes(b"not really a video, but a few bytes to copy")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    drive = tmp_path / "drive"
    drive.mkdir()
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(drive))
    monkeypatch.setattr(drive_link, "_sending", {})
    return drive


def mark_court(folder=None):
    """The two files the court set-up leaves behind (the hoops are optional and not needed)."""
    folder = folder or (config.DATA_DIR / STEM)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "court_setup.json").write_text(json.dumps({"court": {"length": 84, "width": 50}, "views": []}), encoding="utf-8")
    (folder / "court_calibration.json").write_text(json.dumps({"landmarks": []}), encoding="utf-8")


def inbox_videos(drive):
    inbox = drive / "inbox"
    return sorted(path.name for path in inbox.iterdir()) if inbox.is_dir() else []


def test_setup_todo_and_setup_missing_agree(scratch):
    todo = court_mapper.setup_todo(VIDEO)
    assert len(todo) == 2 and "pictures" in todo[0] and "landmarks" in todo[1]
    assert len(court_mapper.setup_missing(VIDEO)) == 2
    assert not drive_link.court_marked(VIDEO)
    # Half done: only the landmarks are still to do.
    (config.DATA_DIR / STEM).mkdir(parents=True, exist_ok=True)
    (config.DATA_DIR / STEM / "court_setup.json").write_text("{}", encoding="utf-8")
    assert court_mapper.setup_todo(VIDEO) == ["The court landmarks have not been clicked."]
    mark_court()
    assert court_mapper.setup_todo(VIDEO) == [] and court_mapper.setup_missing(VIDEO) == []
    assert drive_link.court_marked(VIDEO)


def test_send_is_refused_while_the_court_is_not_set_up(scratch):
    with pytest.raises(drive_link.Problem) as refused:
        drive_link.send_game(STEM, background=False)
    words = str(refused.value)
    assert "not set up" in words and "pictures" in words and "landmarks" in words and "Set up the court" in words
    assert inbox_videos(scratch) == []
    assert library.game_info(STEM)["processed_on"] is None


def test_anyway_sends_without_the_court(scratch):
    reply = drive_link.send_game(STEM, background=False, anyway=True)
    assert inbox_videos(scratch) == [f"{STEM}.mp4"]
    assert reply["court_sent"] is False
    assert "court is not marked yet" in reply["message"]
    assert library.game_info(STEM)["processed_on"] == "colab"


def test_send_goes_through_once_the_court_is_set_up(scratch):
    mark_court()
    reply = drive_link.send_game(STEM, background=False)
    assert inbox_videos(scratch) == [STEM, f"{STEM}.mp4"]        # the video and the folder of court files
    assert (scratch / "inbox" / STEM / "court_setup.json").is_file()
    assert (scratch / "inbox" / STEM / "court_calibration.json").is_file()
    assert reply["court_sent"] is True


def test_the_route_refuses_with_a_plain_400_unless_told_anyway(scratch):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as refused:
        api_drive.send(STEM, {})
    assert refused.value.status_code == 400
    assert "not set up" in refused.value.detail
    with pytest.raises(HTTPException):
        api_drive.send(STEM)                     # no body at all: the same refusal
    assert inbox_videos(scratch) == []
    # The explicit override from Process a game's "Send anyway".
    reply = api_drive.send(STEM, {"anyway": True})
    assert reply["copying"] is True
    for job in drive_link._sending.values():     # background=True: wait for the copy thread before the temp dir goes
        while job["finished"] is None:
            time.sleep(0.05)
    assert inbox_videos(scratch) == [f"{STEM}.mp4"]


def test_rows_say_what_the_court_is_missing(scratch):
    row = api_seasons.with_status(library.game_row(library.list_games()[0]))
    assert row["stem"] == STEM
    assert row["court_marked"] is False
    assert row["court_missing"] == court_mapper.setup_todo(VIDEO) and len(row["court_missing"]) == 2
    mark_court()
    row = api_seasons.with_status(library.game_row(library.list_games()[0]))
    assert row["court_marked"] is True and row["court_missing"] == []
