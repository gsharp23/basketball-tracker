"""The six-step pipeline (src/pipeline.py, GET /api/pipeline) and "Add a game" (POST /api/pipeline/add).

Each step's state comes from files that already exist: the video, the court files, the stages of main.py, the
detections and review flags, stats.json. The strip reads in order: a later step's files do not make it green while
an earlier step is still to do. Everything happens in a temp folder (the pretend laptop of test_colab_gate).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, mark_court, scratch   # noqa: E402,F401

import api_pipeline    # noqa: E402
import config          # noqa: E402
import dash_common     # noqa: E402
import downloader      # noqa: E402
import library         # noqa: E402
import main            # noqa: E402
import pipeline        # noqa: E402


@pytest.fixture
def quiet_jobs(monkeypatch):
    monkeypatch.setattr(downloader, "_jobs", {})


def states(game):
    return [step["state"] for step in game["steps"]]


def finish_everything(stem, monkeypatch):
    """Pretend Colab's results are back: every stage of main.py done (dash_common.list_games reads the stage statuses)."""
    monkeypatch.setattr(dash_common, "stage_statuses", lambda video: {stage: "done" for stage in main.STAGES})
    dash_common._status_cache.clear()
    folder = config.DATA_DIR / stem
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stats.json").write_text(json.dumps({"players": [], "warnings": []}), encoding="utf-8")


def test_a_fresh_video_is_uploaded_and_needs_the_court(scratch, quiet_jobs):
    library.save_game_info(STEM, {"opponent": "Opponent C", "date": "2026-11-17", "home": True})
    game = pipeline.game_pipeline(STEM)
    assert states(game) == ["done", "current", "todo", "todo", "todo", "todo"]
    assert game["video"]["state"] == "done" and game["video"]["words"] == "Uploaded"
    assert game["status_label"] == "Needs court" and game["status_kind"] == "red" and game["current"] == 2
    assert game["next"]["button"] == "Mark the court" and game["next"]["url"] == f"game.html?game={STEM}#court"
    assert game["steps"][0]["detail"].startswith("Video in")


def test_the_court_moves_the_game_to_colab(scratch, quiet_jobs):
    mark_court()
    game = pipeline.game_pipeline(STEM)
    assert states(game) == ["done", "done", "current", "todo", "todo", "todo"]
    assert game["status_label"] == "Send to Colab"
    assert game["steps"][1]["detail"].startswith("Court lines clicked") or game["steps"][1]["detail"] == "Court marked"
    assert game["next"]["url"] == f"game.html?game={STEM}"


def test_a_game_on_colab_says_so(scratch, quiet_jobs, monkeypatch):
    mark_court()
    monkeypatch.setattr("api_process.drive_for", lambda stem: {"connected": True, "state": "running", "sent": "2026-11-24 10:00:00", "stale": False,
                                                              "progress": {"how_far": 0.57, "stage_words": "reading the jersey numbers"},
                                                              "imported": None, "finished": None, "message": "", "error": None})
    game = pipeline.game_pipeline(STEM)
    assert game["status_label"] == "On Colab" and game["status_kind"] == "blue"
    assert "57%" in game["steps"][2]["detail"] and game["steps"][2]["button"] == "Open the game"


def test_results_back_then_the_flags_in_order(scratch, quiet_jobs, monkeypatch):
    mark_court()
    finish_everything(STEM, monkeypatch)
    game = pipeline.game_pipeline(STEM)
    # stats.json is there, but the strip reads in order: detections first.
    assert states(game) == ["done", "done", "done", "current", "todo", "todo"]
    assert game["status_label"] == "Needs detection check" and game["next"]["url"] == f"game.html?game={STEM}#detections"
    (config.DATA_DIR / STEM / pipeline.DETECTIONS_FLAG).write_text("{}", encoding="utf-8")
    game = pipeline.game_pipeline(STEM)
    assert states(game) == ["done", "done", "done", "done", "current", "todo"]
    # step 5 starts on Game Footage (nothing marked yet); Shot Review is gone
    assert game["status_label"] == "Shots to review" and game["next"]["url"] == f"footage.html?game={STEM}"
    (config.DATA_DIR / STEM / "shots.json").write_text(json.dumps({"shots": [], "reviewed": True}), encoding="utf-8")
    game = pipeline.game_pipeline(STEM)
    assert states(game) == ["done"] * 6 and game["done"] and game["status_label"] == "Stats ready" and game["current"] == 7


def test_the_home_answer_has_the_strip_the_next_up_card_and_the_schedule(scratch, quiet_jobs):
    library.save_game_info(STEM, {"opponent": "Opponent C", "date": "2026-11-17", "home": True, "score_us": 41, "score_them": 36})
    reply = pipeline.home()
    assert reply["current"] == STEM and [g["stem"] for g in reply["games"]] == [STEM]
    assert reply["next_up"]["button"] == "Mark the court" and "Opponent C" in reply["next_up"]["title"]
    assert reply["summary"]["last"]["words"] == "W 41–36"
    assert reply["summary"]["pipeline"]["count"] == 1 and "needs court" in reply["summary"]["pipeline"]["words"]
    assert reply["downloading"] is False
    game = reply["games"][0]
    assert game["result_words"] == "W 41–36" and game["home"] is True and game["date_words"] == "Nov 17"


def test_a_game_added_without_a_video_waits_on_the_schedule(scratch, quiet_jobs):
    season_id = library.current_season_id()
    reply = api_pipeline.add({"opponent": "Opponent B", "date": "2026-11-20", "home": False, "season_id": season_id})
    assert reply["stem"] == "Opponent-B_2026-11-20" and reply["video"] is None and reply["download"]["state"] == "waiting"
    assert reply["next"] == "games.html"
    home = pipeline.home()
    pending = next(g for g in home["games"] if g["pending_stem"] == "Opponent-B_2026-11-20")
    assert pending["stem"] is None and pending["status_label"] == "Waiting on video" and pending["home"] is False
    assert states(pending) == ["current", "todo", "todo", "todo", "todo", "todo"]
    assert home["waiting"] is True
    # The newest game is the download; the strip is about the game that needs the coach (the court).
    assert home["current"] == STEM
    # Added twice is one fixture.
    api_pipeline.add({"opponent": "Opponent B", "date": "2026-11-20", "home": True, "season_id": season_id})
    assert len(library.load_seasons()["seasons"][season_id]["schedule"]) == 1


def test_adding_a_game_from_a_video_saves_its_info_and_settles_the_download(scratch, quiet_jobs):
    season_id = library.current_season_id()
    reply = api_pipeline.add({"stem": STEM, "opponent": "Opponent C", "date": "2026-11-17", "home": True, "season_id": season_id, "squad": "red"})
    assert reply["new_game"] is True and reply["video"] == f"clips/{STEM}.mp4" and reply["download"]["state"] == "done"
    assert reply["next"] == f"game.html?game={STEM}#court"
    info = library.game_info(STEM)
    assert info["opponent"] == "Opponent C" and info["season_id"] == season_id and info["squad"] == "red" and info["home"] is True
    # The second save is an edit, not a new game.
    assert api_pipeline.add({"stem": STEM, "opponent": "Opponent C", "date": "2026-11-17", "season_id": season_id})["new_game"] is False


def test_a_video_added_by_hand_takes_the_fixture_that_waited_for_it(scratch, quiet_jobs):
    season_id = library.current_season_id()
    api_pipeline.add({"opponent": "Opponent C", "date": "2026-11-17", "home": True, "season_id": season_id})
    pending = downloader.expected_stem("Opponent C", "2026-11-17")
    assert (config.DATA_DIR / pending / "download.json").is_file()
    # The nightly download named the file differently (gate_game): the coach adds that video to the same game.
    api_pipeline.add({"stem": STEM, "opponent": "Opponent C", "date": "2026-11-17", "season_id": season_id})
    season = library.load_seasons()["seasons"][season_id]
    assert len(season["schedule"]) == 1 and season["schedule"][0]["stem"] == STEM
    assert not (config.DATA_DIR / pending).exists()
    assert [g["stem"] for g in pipeline.home()["games"]] == [STEM]


def test_a_game_that_is_not_there_is_none(scratch, quiet_jobs):
    assert pipeline.game_pipeline("nope") is None
    with pytest.raises(Exception):
        api_pipeline.game("nope")


def test_the_download_setting_is_kept(scratch):
    assert dash_common.load_settings()["download_script"] == ""
    dash_common.save_settings({"download_script": "  python3 /x/get.py  "})
    assert dash_common.load_settings()["download_script"] == "python3 /x/get.py"
