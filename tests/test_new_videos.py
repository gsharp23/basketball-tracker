"""The "New videos downloaded" card of the Games screen (docs/workflow.md, "From download to Colab").

A game video is downloaded straight into the clips folder, named <Opponent-Name>_<YYYY-MM-DD>.mp4
(Crossroads-Christian_2026-11-17.mp4), sometimes in a season folder inside it. Until the coach presses
"Add this game" it has no opponent and no season: library.guess_from_name reads both from the file's name
and api_process.new_videos lists such videos newest first for GET /api/process/games. Everything happens in
a temp folder (monkeypatched config). Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import api_process     # noqa: E402
import config          # noqa: E402
import dash_common     # noqa: E402
import library         # noqa: E402


@pytest.mark.parametrize("stem, opponent, date", [
    ("Crossroads-Christian_2026-11-17", "Crossroads Christian", "2026-11-17"),
    ("Lincoln_2026-01-05", "Lincoln", "2026-01-05"),
    ("St-Marys-Prep_2025-12-02", "St Marys Prep", "2025-12-02"),
    ("Oak--Hill_2026-02-20", "Oak Hill", "2026-02-20"),            # a doubled hyphen is one space
    (" Riverside_2026-03-01 ", "Riverside", "2026-03-01"),         # stray spaces around the name
])
def test_a_downloaded_name_gives_the_opponent_and_the_date(stem, opponent, date):
    assert library.guess_from_name(stem) == {"opponent": opponent, "date": date}


@pytest.mark.parametrize("stem", [
    "game1",                               # no date at all
    "test",
    "Crossroads-Christian",                # no date
    "2026-11-17",                          # a date, no opponent
    "_2026-11-17",                         # an empty opponent
    "Crossroads-Christian_2026-13-45",     # not a real day
    "Crossroads-Christian_17-11-2026",     # the date the wrong way round
    "Crossroads-Christian 2026-11-17",     # a space, not an underscore
    "Crossroads_Christian_2026-11-17",     # an underscore inside the opponent: the name is not the pattern
    "Crossroads-Christian_2026-11-17_part2",
    "",
    None,
])
def test_any_other_name_leaves_both_blank(stem):
    assert library.guess_from_name(stem) == {"opponent": "", "date": ""}


# ---------------------------------------------------------------- the list on the Games screen

def video(path, age_seconds=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really a video, but a few bytes")
    when = time.time() - age_seconds
    os.utime(path, (when, when))
    return path


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    """A pretend laptop: three downloaded videos (one in a season folder, one with a name that says nothing)."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    clips = tmp_path / "clips"
    video(clips / "Crossroads-Christian_2026-11-17.mp4", age_seconds=3 * 24 * 3600)      # three days old
    video(clips / "2026-2027" / "Lincoln_2026-11-21.mp4", age_seconds=600)                # ten minutes old: newest
    video(clips / "phone-clip.mp4", age_seconds=2 * 24 * 3600)                            # the name says nothing
    # Drive is not connected on this pretend laptop; the rows must still be listed.
    monkeypatch.setattr(api_process, "drive_for", lambda stem: {"connected": False, "state": "not connected", "message": "", "progress": None})
    library.load_seasons()                 # the first season, as a laptop that has been used has one
    return clips


def test_new_videos_are_the_ones_without_a_game_newest_first(laptop):
    reply = api_process.games()
    stems = [item["stem"] for item in reply["new_videos"]]
    assert stems == ["Lincoln_2026-11-21", "phone-clip", "Crossroads-Christian_2026-11-17"]
    lincoln, phone, crossroads = reply["new_videos"]
    assert lincoln["opponent_guess"] == "Lincoln" and lincoln["date_guess"] == "2026-11-21"
    assert lincoln["folder"] == "2026-2027" and lincoln["video"] == "clips/2026-2027/Lincoln_2026-11-21.mp4"
    assert lincoln["added_words"] == "10 min ago"
    assert phone["opponent_guess"] == "" and phone["date_guess"] == "" and phone["folder"] == ""
    assert crossroads["opponent_guess"] == "Crossroads Christian" and crossroads["date_guess"] == "2026-11-17"
    assert crossroads["added_words"] == "3 days ago"
    # the same videos are still in the groups: the card is an extra, not a move
    assert reply["games_total"] == 3


def test_a_video_leaves_the_card_once_it_is_added_as_a_game(laptop):
    library.save_game_info("Crossroads-Christian_2026-11-17", {"opponent": "Crossroads Christian", "date": "2026-11-17", "season_id": library.UNASSIGNED})
    stems = [item["stem"] for item in api_process.games()["new_videos"]]
    assert stems == ["Lincoln_2026-11-21", "phone-clip"]
    # a test clip is not a game to add either
    library.save_game_info("phone-clip", {"test_clip": True})
    stems = [item["stem"] for item in api_process.games()["new_videos"]]
    assert stems == ["Lincoln_2026-11-21"]
    # a game in a season with no opponent typed yet is added too: it is in a season
    library.save_game_info("Lincoln_2026-11-21", {"season_id": library.UNASSIGNED})      # still nothing said: stays
    assert [item["stem"] for item in api_process.games()["new_videos"]] == ["Lincoln_2026-11-21"]


def test_is_new_video_rule():
    assert api_process.is_new_video({"opponent": "", "season_id": "unassigned", "test_clip": False})
    assert not api_process.is_new_video({"opponent": "Lincoln", "season_id": "unassigned", "test_clip": False})
    assert not api_process.is_new_video({"opponent": "", "season_id": "2026-2027", "test_clip": False})
    assert not api_process.is_new_video({"opponent": "", "season_id": "unassigned", "test_clip": True})
