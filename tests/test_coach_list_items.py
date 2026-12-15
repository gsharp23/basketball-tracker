"""The coach's list: jersey numbers above the league's highest, the opponent-jerseys reminder, the camera pick in
court set-up, the shot heat map, and the full-width Game Footage page with its key legend.

Everything happens in temp folders (no real game, model or Drive folder is touched).
Run:  python -m pytest -q tests/test_coach_list_items.py
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, scratch   # noqa: E402,F401

import api_game        # noqa: E402
import api_stats       # noqa: E402
import colab_worker    # noqa: E402
import config          # noqa: E402
import court_model     # noqa: E402
import footage         # noqa: E402
import jersey_id       # noqa: E402
import shots           # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def page(name):
    return (ROOT / "web" / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- jersey numbers above the league's highest

def test_numbers_up_to_fifty_are_jersey_numbers():
    assert config.MAX_JERSEY_NUMBER == 50
    for number in ("0", "00", "7", "50"):
        assert jersey_id.in_range(number)
    for number in ("51", "73", "99", None, "x"):
        assert not jersey_id.in_range(number)


def test_a_read_above_the_highest_number_never_names_a_player():
    sure = jersey_id.MIN_READ_CONF + 0.2
    only = jersey_id.vote([("73", sure)] * 6, on_roster=None)
    assert only["number"] is None and only["out_of_range"] == {"73": 6} and only["votes"] == {}
    mixed = jersey_id.vote([("73", sure)] * 6 + [("12", sure)] * 4, on_roster=None)
    assert mixed["number"] == "12" and mixed["out_of_range"] == {"73": 6}       # the misread does not outvote the 12
    usual = jersey_id.vote([("12", sure)] * 4, on_roster=None)
    assert usual["number"] == "12" and "out_of_range" not in usual               # nothing changes for the usual read


def test_the_game_page_is_told_which_reads_to_review(scratch):   # noqa: F811
    folder = config.DATA_DIR / STEM
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "jerseys.json").write_text(json.dumps({"tracks": {
        "1": {"number": "12", "confidence": 0.8, "votes": {"12": 5}},
        "2": {"number": None, "confidence": 0.0, "votes": {}, "out_of_range": {"73": 4}},
        "3": {"number": "7", "confidence": 0.7, "votes": {"7": 4}, "out_of_range": {"73": 2, "88": 1}},
        "4": {"number": "64", "confidence": 0.9, "votes": {"64": 6}}}}), encoding="utf-8")       # from an older run
    flags = api_game.jersey_flags(STEM)
    assert flags == {"max": 50, "set_aside": {"73": 2, "88": 1}, "ids": 2, "kept": ["64"]}
    assert api_game.jersey_flags("no-such-game") == {"max": 50, "set_aside": {}, "ids": 0, "kept": []}


def test_the_pages_highlight_the_same_range():
    app = page("app.js")
    assert int(re.search(r"const MAX_JERSEY = (\d+);", app).group(1)) == config.MAX_JERSEY_NUMBER
    assert "function jerseyOutOfRange(" in app and ".jersey-flag" in page("app.css")
    assert "jerseyOutOfRange(" in page("stats.js") and "jerseyOutOfRange(" in page("footage.js")


# ---------------------------------------------------------------- the opponent-jerseys reminder

def test_the_reminder_is_on_the_game_page_the_roster_card_and_the_send():
    assert 'id="jersey-reminder"' in page("game.html")
    pipeline_js = page("game_pipeline.js")
    assert "function showJerseyReminder(" in pipeline_js and "/opponent" in pipeline_js
    assert 'id="opp-remind"' in page("stats.html") and "opp-remind" in page("stats.js")
    assert "noOpponent" in page("app.js")              # the question before "Send to Colab" carries the reminder


# ---------------------------------------------------------------- the camera pick in court set-up

def test_the_camera_is_picked_per_game_and_remembered_for_the_next(scratch):   # noqa: F811
    assert api_game.camera_view(STEM)["camera"] is None
    with pytest.raises(HTTPException):
        api_game.set_camera(STEM, {"camera": "phone"})
    view = api_game.set_camera(STEM, {"camera": "veo"})
    assert view["camera"] == "veo" and view["tip"] == api_game.CAMERA_TIPS["veo"]
    saved = json.loads((config.DATA_DIR / STEM / config.CAMERA_FILE).read_text(encoding="utf-8"))
    assert saved == {"camera": "veo", "name": "Veo"}
    other = "some-other-game"
    assert api_game.camera_view(other)["camera"] is None and api_game.camera_view(other)["last"] == "veo"
    assert api_game.set_camera(STEM, {"camera": "xbotgo"})["camera"] == "xbotgo"


def test_the_camera_travels_with_the_court_files_and_the_page_asks_first():
    assert set(config.CAMERAS) == {"xbotgo", "veo"} and set(api_game.CAMERA_TIPS) == set(config.CAMERAS)
    assert config.CAMERA_FILE in colab_worker.GAME_FILES
    assert 'id="camera-pick"' in page("game.html") and 'id="camera-choices"' in page("game.html")
    game_js = page("game.js")
    assert "function showCamera(" in game_js and "/camera'" in game_js


# ---------------------------------------------------------------- the shot heat map

def test_the_heat_map_is_a_view_of_game_stats_with_its_table():
    html, script = page("stats.html"), page("stats.js")
    assert 'id="tab-view-heat"' in html and 'id="st-heat"' in html
    for name in ("function heatZoneAt(", "function heatStats(", "function drawHeat(", "function drawHeatTable("):
        assert name in script
    assert "stats.html?scope=season&amp;view=heat" in page("home.html")       # the season's heat map, from Home


@needs_node
def test_the_heat_map_zones_are_the_shot_areas_the_app_already_names():
    """The page's zone of a spot is shots.area_name's area of it, over a whole half court, on two courts."""
    script = page("stats.js")
    start = script.index("function heatZoneAt(")
    source = script[start:script.index("\n}\n", start) + 3]
    words = {"rim": "at the rim", "paint": "paint", "lb": "left baseline", "rb": "right baseline", "lc": "left corner",
             "rc": "right corner", "le": "left elbow", "re": "right elbow", "lw": "left wing", "rw": "right wing"}
    for size in ({"length_ft": 84, "width_ft": 50}, {"length_ft": 74, "width_ft": 42, "lane_ft": 10, "three_point_ft": 19}):
        court = court_model.court_from(size)
        spots = [(across / 2 + 0.25, deep / 2 + 0.25) for across in range(int(court[1] * 2)) for deep in range(int(court[0]))]
        ask = source + f"\nconst size = {json.dumps(court.as_dict())};\n" \
            + "const spots = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" \
            + "console.log(JSON.stringify(spots.map(function (s) { return heatZoneAt(s[0], s[1], size); })));"
        zones = json.loads(subprocess.run(["node", "-e", ask], input=json.dumps(spots), capture_output=True, text=True,
                                          check=True).stdout)
        for (across, deep), zone in zip(spots, zones):
            view = {"from_baseline": deep, "across": across,
                    "from_hoop_ft": ((deep - court_model.HOOP_FROM_BASELINE_FT) ** 2 + (across - court[1] / 2) ** 2) ** 0.5,
                    "outside_three_ft": shots.feet_outside_three(deep, across, court[1], court.three)}
            area = shots.area_name(view, court)
            if area == "way out":                     # far behind the arc: the heat map keeps it with the wing or the top
                assert zone in ("lw", "rw", "top")
            elif area == "top of the key":            # one name for both sides of the arc: the heat map splits it
                assert zone == ("top" if view["outside_three_ft"] > 0 else "key")
            else:
                assert words[zone] == area, (size, across, deep, zone, area)


def test_a_game_marked_on_game_footage_counts_for_the_season_heat_map(scratch):   # noqa: F811
    assert [game["shots"] for game in api_stats.games()["games"] if game["stem"] == STEM] == [0]
    footage.save(STEM, [
        {"kind": "shot", "time_s": 12.0, "period": "1", "team": "us", "number": "12", "made": True, "worth": 2, "spot": None},
        {"kind": "shot", "time_s": 30.0, "period": "1", "team": "them", "number": None, "made": False, "worth": 3, "spot": None},
        {"kind": "steal", "time_s": 41.0, "period": "1", "team": "us", "number": "12"}])
    assert [game["shots"] for game in api_stats.games()["games"] if game["stem"] == STEM] == [2]


# ---------------------------------------------------------------- Game Footage: full width, with a key legend

def test_game_footage_fills_the_screen_and_keeps_the_keys_in_view():
    html, script = page("footage.html"), page("footage.js")
    assert 'id="ft-legend"' in html and 'id="ft-keys"' not in html        # the keys are a side bar, not a block below
    assert "max-width: none" in html                                       # the page is as wide as the window
    assert html.index('id="ft-legend"') < html.index("<video") < html.index('id="ft-list"')   # keys, video, marks
    assert "function drawLegend(" in script
    for key in ("2-pointer", "3-pointer", "Free throw", "Steal", "Turnover", "Assist", "Rebound", "Undo"):
        assert key in html
