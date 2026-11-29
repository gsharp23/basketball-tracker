"""Item 2: early stats. Colab writes stats.json long before the boxes are checked (step 4) and the shots reviewed
(step 5). While a flag is missing, step 6 stays "todo" but the game carries an "early" link (stats.html?...&early=1),
and the Stats season totals (/api/stats/season) leave that game out and count it on its own line.
"Early" is not "provisional" (stand-in court clicks): that word is left alone."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, mark_court, scratch   # noqa: E402,F401
from test_pipeline import finish_everything, quiet_jobs, states   # noqa: E402,F401
from test_season_split import seasons   # noqa: E402,F401

import api_stats       # noqa: E402
import config          # noqa: E402
import library         # noqa: E402
import pipeline        # noqa: E402

EARLY = "early_game"
WEB = Path(__file__).resolve().parent.parent / "web"


def write_stats(stem, players=True):
    folder = config.DATA_DIR / stem
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stats.json").write_text(json.dumps({"players": []} if players else {"warnings": []}), encoding="utf-8")


def flag(stem, name):
    (config.DATA_DIR / stem / name).write_text("{}", encoding="utf-8")


def test_no_stats_json_no_early_link(scratch, quiet_jobs):
    mark_court()
    assert pipeline.early_of(STEM) is None
    assert pipeline.game_pipeline(STEM)["early"] is None
    write_stats(STEM, players=False)            # a stats.json with no players is not stats yet
    assert pipeline.early_of(STEM) is None


def test_early_link_only_while_a_flag_is_missing(scratch, quiet_jobs, monkeypatch):
    mark_court()
    finish_everything(STEM, monkeypatch)        # stats.json with players, no flags yet
    game = pipeline.game_pipeline(STEM)
    assert states(game)[5] == "todo"            # step 6 is not done
    assert game["early"]["url"] == f"stats.html?game={STEM}&early=1"
    assert game["early"]["missing"] == ["boxes not checked yet", "shots not reviewed yet"]
    assert game["early"]["words"].startswith("Early stats: ") and game["early"]["words"].endswith("Numbers can change.")

    flag(STEM, pipeline.DETECTIONS_FLAG)        # boxes checked, shots not reviewed: still early
    game = pipeline.game_pipeline(STEM)
    assert game["early"]["missing"] == ["shots not reviewed yet"] and states(game)[5] == "todo"

    flag(STEM, pipeline.REVIEW_FLAG)            # both done: Stats is done, no early link
    game = pipeline.game_pipeline(STEM)
    assert game["early"] is None and states(game) == ["done"] * 6


def test_season_totals_leave_early_games_out(seasons):
    new_id, old_id = seasons
    (config.CLIPS_DIR / f"{EARLY}.mp4").write_bytes(b"not really a video")
    library.save_game_info(EARLY, {"season_id": new_id, "opponent": "Early Bird", "date": "2026-11-20", "score_us": 50, "score_them": 10})
    write_stats(EARLY)                          # Colab is back, nothing checked
    totals = api_stats.season_totals(new_id)
    assert [game["stem"] for game in totals["games"]] == [STEM] and totals["games_count"] == 1
    assert totals["record"]["text"] == "1–0" and totals["points_per_game"] == 40
    assert totals["early"]["count"] == 1 and [game["stem"] for game in totals["early"]["games"]] == [EARLY]
    assert "provisional" in totals and totals["provisional"] is False      # the other idea, untouched

    flag(EARLY, pipeline.DETECTIONS_FLAG)
    flag(EARLY, pipeline.REVIEW_FLAG)           # checked and reviewed: now it counts
    totals = api_stats.season_totals(new_id)
    assert sorted(game["stem"] for game in totals["games"]) == sorted([STEM, EARLY])
    assert totals["early"]["count"] == 0 and totals["record"]["text"] == "2–0"


def test_the_pages_show_the_early_link_banner_and_count():
    assert "game.early" in (WEB / "sched.js").read_text(encoding="utf-8")
    assert "game.early" in (WEB / "game_pipeline.js").read_text(encoding="utf-8")
    stats = (WEB / "stats.js").read_text(encoding="utf-8")
    assert "st-early" in stats and "with early stats, not counted" in stats
    assert 'id="st-early"' in (WEB / "stats.html").read_text(encoding="utf-8")
