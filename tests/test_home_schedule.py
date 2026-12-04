"""The Home schedule and the Training timeline (2026-12-02).

Home lists every game of the chosen season in one flat list, earliest first; the season dropdown ends with "All
videos"; the Progress column says the stage in words; the Model column says which detector version processed the
game ("V6"), "Unknown" for a game processed before versions were written down; the Games screen is gone from the
sidebar and its address opens Home. Improve the detector starts with the detector versions over time.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "src"))

import api_process      # noqa: E402
import config           # noqa: E402
import pipeline         # noqa: E402


def game(date, time="", stem="g"):
    return {"date": date, "time": time, "stem": stem, "pending_stem": None}


def test_one_flat_list_earliest_first_time_breaks_a_tie_undated_last():
    games = [game("2027-01-11", "18:15", "late"), game("", "", "undated"), game("2026-11-10", "", "first"),
             game("2027-01-11", "17:15", "early"), game("2027-01-11", "", "no-time")]
    assert [g["stem"] for g in pipeline.by_date(games)] == ["first", "early", "late", "no-time", "undated"]


def test_every_status_has_plain_progress_words():
    labels = ["Scheduled", "Waiting on video", "Downloading", "Download failed", "Needs court", "Send to Colab", "On Colab",
              "Colab stopped", "Needs detection check", "Shots to review", "Stats pending", "Stats ready"]
    assert set(labels) == set(pipeline.PROGRESS_WORDS)
    assert pipeline.PROGRESS_WORDS["On Colab"] == "In Colab"
    assert pipeline.PROGRESS_WORDS["Needs detection check"] == "Check detections"
    assert pipeline.PROGRESS_WORDS["Shots to review"] == "Needs review"


def test_version_label_from_the_card_then_the_name(tmp_path):
    model = tmp_path / "player_detector.pt"
    model.write_bytes(b"")
    assert config.detector_version_label(model) == ""                       # no card, a plain name: not known
    model.with_suffix(".json").write_text(json.dumps({"dataset_version": 6}), encoding="utf-8")
    assert config.detector_version_label(model) == "V6"                     # the card next to the file says
    assert config.detector_version_label(tmp_path / "detector_v9.pt") == "V9"
    assert config.detector_version_label(tmp_path / "detector_v3_2.pt") == "V3"
    model.with_suffix(".json").write_text("not json", encoding="utf-8")
    assert config.detector_version_label(model) == ""


def test_model_column_v6_unknown_or_blank(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert pipeline.model_of("") == {"label": "", "known": False}
    assert pipeline.model_of("not-processed") == {"label": "", "known": False}
    for stem, head in (("new", '"model": "player_detector.pt", "model_version": "V7", '), ("old", '"model": "player_detector.pt", '),
                       ("blank", '"model": "yolov8m.pt", "model_version": "", ')):
        (tmp_path / stem).mkdir()
        (tmp_path / stem / "tracks.json").write_text('{"video": "clips/x.mp4", ' + head + '"frames": []}', encoding="utf-8")
    assert pipeline.model_of("new") == {"label": "V7", "known": True}
    assert pipeline.model_of("old") == {"label": "Unknown", "known": False}        # processed before versions were recorded
    assert pipeline.model_of("blank") == {"label": "Unknown", "known": False}


def test_detect_stage_writes_the_version_before_the_frames():
    text = (ROOT / "src" / "detect_track.py").read_text(encoding="utf-8")
    assert text.index('"model_version": config.detector_version_label(') < text.index('"frames": [record for part in parts')


def test_history_shows_only_what_was_measured():
    versions = [{"number": 5, "built": "2026-10-18T16:13:36", "pictures": 300, "counts": {"boxes": {"Ball": 100, "Player": 200}},
                 "score": {"map50": 0.467}},
                {"number": 6, "built": "2026-10-20T21:32:29", "pictures": 450, "counts": {"boxes": {"Ball": 10}}, "score": None},
                {"number": 7, "built": "2026-11-26T10:10:06", "pictures": 490, "counts": {}, "score": None}]
    cards = [{"name": "detector_v5.pt", "card": {"trained": "2026-10-18", "dataset_version": 5}},
             {"name": "detector_v6.pt", "card": {"trained": "2026-10-21", "dataset_version": 6, "picture_size": 1280,
                                                 "scores": {"Ball": {"marked": 100, "found": 50, "drawn": 200},
                                                            "Player": {"marked": 100, "found": 90, "drawn": 100},
                                                            "by_condition": {"dim": {"pictures": 0}}}}},
             {"name": "yolov8n.pt", "card": {}}]
    rows = api_process.model_history(versions, cards, "detector_v6.pt")
    assert [(row["label"], row["state"]) for row in rows] == [("V5", "trained"), ("V6", "in_use"), ("V7", "built")]
    assert rows[0]["map50"] == 0.467 and rows[0]["precision"] is None and rows[0]["recall"] is None and rows[0]["boxes"] == 300
    assert rows[1]["map50"] is None and rows[1]["precision"] == round(140 / 300, 3) and rows[1]["recall"] == 0.7
    assert rows[1]["in_use"] and rows[1]["model"] == "detector_v6.pt" and [row["in_use"] for row in rows].count(True) == 1
    assert rows[2]["model"] is None and rows[2]["boxes"] is None and rows[2]["trained_words"] == ""
    assert api_process.overall_of({}) == (None, None)
    # what the scores were measured on: boxes from the card, pictures from the version's score; nothing when unknown
    assert rows[1]["tested_boxes"] == 200 and rows[1]["test_pictures"] is None and rows[1]["small_test"] is False
    assert rows[0]["tested_boxes"] is None and rows[0]["small_test"] is False and rows[2]["tested_boxes"] is None


def test_a_version_is_measured_against_what_a_build_holds(monkeypatch):
    # 680 confirmed, but 90 pictures of the game kept for testing are left out: a build holds 590, and a version of
    # 590 pictures is up to date (the Training page must not ask for the next version)
    plan = {"checked": 680, "split": {"counts": {"train": 455, "val": 75, "test": 60}}}
    monkeypatch.setattr(api_process.tv, "plan_version", lambda season="all": plan)
    assert api_process.build_would_hold("all") == 590
    assert "in_latest = build_would_hold(latest[\"season\"]) if latest else confirmed" in (ROOT / "src" / "api_process.py").read_text(encoding="utf-8")


def test_scoring_starts_without_the_test_clip_in_the_clips_folder(monkeypatch):
    import api_models
    import dash_common
    there = set()
    monkeypatch.setattr(dash_common, "is_clip_video", lambda video: video in there)
    monkeypatch.setattr(dash_common, "video_files", lambda: [Path("/c/2025-2026/game1.mp4"), Path("/c/2025-2026/test.mp4")])
    monkeypatch.setattr(dash_common, "clip_name", lambda path: "clips/" + "/".join(Path(path).parts[-2:]))
    assert api_models.test_clip() is None and api_process.clip_for_scoring() is None       # no video at all
    there.update({"clips/2025-2026/game1.mp4", "clips/2025-2026/test.mp4"})
    # the test clip sorted into a season folder is found there, for "Try on a clip" and for scoring
    assert api_models.test_clip() == "clips/2025-2026/test.mp4" == api_process.clip_for_scoring()
    there.discard("clips/2025-2026/test.mp4")
    # no test clip anywhere: nothing to try a model on, but scoring still starts (it never reads the video)
    assert api_models.test_clip() is None and api_process.clip_for_scoring() == "clips/2025-2026/game1.mp4"
    there.add("clips/test.mp4")
    assert api_models.test_clip() == "clips/test.mp4" == api_process.clip_for_scoring()


def test_a_much_smaller_test_set_is_called_small():
    versions = [{"number": n, "built": "", "pictures": 1, "counts": {}, "score": {"map50": 0.5, "test_pictures": 150} if n == 5 else None} for n in (3, 5)]
    cards = [{"name": "detector_v3.pt", "card": {"trained": "2026-10-14", "dataset_version": 3, "scores": {"Ball": {"marked": 13, "found": 11, "drawn": 19}, "Player": {"marked": 129, "found": 117, "drawn": 130}}}},
             {"name": "detector_v5.pt", "card": {"trained": "2026-10-18", "dataset_version": 5, "scores": {"Player": {"marked": 1319, "found": 605, "drawn": 847}}}}]
    rows = api_process.model_history(versions, cards, "detector_v5.pt")
    assert [(row["tested_boxes"], row["small_test"]) for row in rows] == [(142, True), (1319, False)]
    assert rows[1]["test_pictures"] == 150 and rows[0]["test_pictures"] is None


def test_season_dropdown_full_years_no_season_and_all_videos_last():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "const ALL_VIDEOS = 'all';" in app
    pick = app[app.index("function seasonSelect("):app.index("// The record line under the sidebar's picker")]
    assert pick.index("'No season ('") < pick.index("'All videos'") < pick.index("const select = el('select'")
    assert "function pickedSeason(allowAll)" in app and "allowAll ? ALL_VIDEOS : reply.current" in app
    assert "$1–$2" not in app                                                # the old two-digit ending year is gone


def test_the_menu_is_home_games_training_and_stats_left_it():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    tabs = app[app.index("const SIDEBAR_TABS"):app.index("const GAME_STEPS")]
    assert "'home.html'" in tabs and "'games.html'" in tabs and "'improve.html'" in tabs and "stats.html" not in tabs
    assert tabs.index("'home.html'") < tabs.index("'games.html'") < tabs.index("'improve.html'")
    assert (WEB / "game.html").is_file() and (WEB / "tag.html").is_file()   # the game pages stay
    assert pipeline.step_url("downloads", "x") == "games.html"


def test_games_is_one_list_with_dates_progress_words_result_edit_and_model():
    html = (WEB / "games.html").read_text(encoding="utf-8")
    js = (WEB / "games.js").read_text(encoding="utf-8")
    rows = (WEB / "sched.js").read_text(encoding="utf-8")
    for gone in ("Up next", "Later this season", "sched-group", "showNewVideos", 'id="new-videos"'):
        assert gone not in html and gone not in js, gone
    head = html[html.index("<thead>"):html.index("</thead>")]
    # The model is a badge under each game (V6 / V8 / Unknown), not a column of its own.
    assert head.count("<th>Result</th>") == 1 and "<th>Model</th>" not in head and "<th>Progress</th>" in head
    assert 'id="date-from"' in html and 'id="date-to"' in html and 'id="date-clear"' in html
    assert "function progressCell(" in rows and "game.progress_words" in rows
    assert "function resultCell(" in rows and "putJSON(path, body)" in rows and "Sched.reload" in rows
    assert "'Add this game'" in rows and "function modelPill(" in rows and "modelPill(game)]" in rows
    assert "sched-filters" not in html and "showFilters" not in js           # the filter pills were cut


def test_training_page_has_the_timeline_above_the_six_steps():
    html = (WEB / "improve.html").read_text(encoding="utf-8")
    assert html.index('id="history"') < html.index('id="steps"') and 'href="versions.html"' in html
    js = (WEB / "improve.js").read_text(encoding="utf-8")
    assert "showHistory(data.history)" in js and "'In use'" in js and "'—'" in js
