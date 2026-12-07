"""Guy's list of 2026-12-07: the game page without the Our team / Opponent switch, a game always opening on Game Stats,
the season roster in every box score, quarter scores typed on Game Stats, games added to and taken off the schedule,
a scheduled game with no video opening the full game page, Training Film (was Random Games) with the same six steps
as an SCS game, and the Windows closed-connection noise left out of the console. Made-up games in a temp folder.
"""
import datetime
import logging
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "src"))

import api_stats      # noqa: E402
import config         # noqa: E402
import dash_common    # noqa: E402
import dashboard      # noqa: E402
import downloader     # noqa: E402
import library        # noqa: E402

SEASON = "Season 2026-27"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


@pytest.fixture
def season(tmp_path, monkeypatch):
    """A pretend laptop: one season with a roster, one game with a video and one scheduled game without."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    (tmp_path / "clips" / "played.mp4").write_bytes(b"video " * 100)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    monkeypatch.setattr(library, "today", lambda: datetime.date(2026, 12, 7))
    library.load_seasons()
    season_id = library.create_season(SEASON, start="2026-11-01", roster={"name": "Us", "players": {"4": "Player A", "11": "Player B"}},
                                      current=True)[0]
    library.assign_game("played", season_id=season_id, opponent="Team B", date="2026-11-17")
    fixture = library.add_fixture(season_id, {"date": "2027-01-12", "opponent": "Team C", "home": True})
    return {"season": season_id, "fixture": fixture, "pending": downloader.expected_stem("Team C", "2027-01-12")}


# ---------------------------------------------------------------- 1 and 2: the game page's head, Game Stats first

def test_no_our_team_or_opponent_switch_anywhere_on_the_game_page():
    assert 'id="team-switch"' not in read("game.html") and "head-switch" not in read("game.html")
    assert "link-ours" not in read("game.js") and "link-opponent" not in read("game.js")


def test_a_game_opens_on_game_stats_from_every_list():
    for page in ("home.js", "sched.js", "app.js", "player.js", "team.js", "team_parts.js", "teams.js", "season.js", "squad.js"):
        assert "stats.html" in read(page), page
    assert "withParams('game.html', { game: game.stem })" not in read("app.js")        # the menu's Schedule list


# ---------------------------------------------------------------- 3: the season roster in the box score

def test_every_roster_player_has_a_line_before_a_shot_is_tagged(season):
    reply = api_stats.game(season["pending"])
    assert [line["number"] for line in reply["box"]["us"]["players"]] == ["4", "11"]
    assert {line["name"] for line in reply["box"]["us"]["players"]} == {"Player A", "Player B"}
    box = read("stats.js").split("function boxCard(side)", 1)[1].split("\n}\n", 1)[0]
    assert "const players = box.players;" in box and "p.fga || p.fta; });       // a line per player" not in box


# ---------------------------------------------------------------- 4: quarter scores typed on Game Stats

def test_quarters_are_checked_and_kept_on_the_game_and_its_fixture(season):
    assert library.check_quarters({"us": {"1": "12", "2": "", "OT": 4}, "them": {}}) == {"us": {"1": 12, "OT": 4}, "them": {}}
    assert library.check_quarters({"us": {}, "them": {}}) is None and library.check_quarters(None) is None
    with pytest.raises(library.Problem):
        library.check_quarters({"us": {"5": 3}})
    with pytest.raises(library.Problem):
        library.check_quarters({"us": {"1": -2}})
    library.save_game_info("played", {"quarters": {"us": {"1": 10, "2": 8}, "them": {"1": 6}}, "score_us": 40, "score_them": 30})
    assert library.game_info("played")["quarters"] == {"us": {"1": 10, "2": 8}, "them": {"1": 6}}
    fixture = library.update_fixture(season["season"], season["fixture"]["id"], {"quarters": {"us": {"4": 9}, "them": {"4": 11}}})
    assert fixture["quarters"] == {"us": {"4": 9}, "them": {"4": 11}}
    assert api_stats.game(season["pending"])["typed_quarters"] == {"us": {"4": 9}, "them": {"4": 11}}


def test_game_stats_has_an_edit_scores_switch_that_saves_where_the_game_lives():
    js = read("stats.js")
    assert "'Edit scores'" in js and "async function saveScores(button)" in js
    assert "'/api/seasons/' + enc(d.fixture.season_id) + '/schedule/' + enc(d.fixture.id)" in js
    assert "'/api/games/' + enc(d.stem) + '/info'" in js
    assert "const value = typed !== null ? typed : fromShots;" in js       # a typed quarter wins over the tagged shots


# ---------------------------------------------------------------- 5: add and delete games on the schedule

def test_home_schedule_has_add_game_and_delete():
    html, js = read("home.html"), read("home.js")
    for part in ('id="sched-add-open"', 'id="sched-add"', 'id="sched-add-date"', 'id="sched-add-opponent"', 'id="sched-add-home"'):
        assert part in html, part
    assert "postJSON('/api/seasons/' + encodeURIComponent(home.season) + '/schedule', body)" in js
    assert "{ method: 'DELETE' }" in js and "if (!confirm(" in js


def test_a_second_game_on_the_same_day_can_be_taken_off(season):
    again = library.add_fixture(season["season"], {"date": "2027-01-12", "opponent": "Team C", "home": True})
    assert len(library.load_seasons()["seasons"][season["season"]]["schedule"]) == 2
    library.delete_fixture(season["season"], again["id"])
    assert [row["id"] for row in library.load_seasons()["seasons"][season["season"]]["schedule"]] == [season["fixture"]["id"]]


# ---------------------------------------------------------------- 6: a scheduled game with no video has the full page

def test_a_scheduled_game_without_video_has_game_stats(season):
    reply = api_stats.game(season["pending"])
    assert reply["no_video"] is True and reply["shots"] == [] and reply["fixture"]["id"] == season["fixture"]["id"]
    assert reply["info"]["opponent"] == "Team C" and reply["info"]["home"] is True
    assert reply["quarters"]["periods"] == ["1", "2", "3", "4"]
    listed = {game["stem"]: game for game in api_stats.games()["games"]}
    assert listed[season["pending"]]["no_video"] is True and listed["played"].get("no_video") is None
    assert api_stats.opponent(season["pending"])["team"]["name"] == "Team C"
    with pytest.raises(HTTPException):
        api_stats.game("Nobody_2027-03-01")


def test_the_pipeline_tab_of_a_scheduled_game_draws_its_steps():
    js = read("game.js")
    assert "async function scheduledOnly(stem)" in js and "function showScheduled(stem, game)" in js
    assert "fillGameTabs(stem, 'pipeline');" in js


# ---------------------------------------------------------------- 7 and 8: Training Film

def test_random_games_is_called_training_film_on_every_screen():
    for path in list(WEB.glob("*.html")) + list(WEB.glob("*.js")):
        assert "Random Games" not in path.read_text(encoding="utf-8"), path.name
    assert "<title>Training Film · Hoops Tracker</title>" in read("random.html")
    assert "['random', 'Training Film', 'random.html']" in read("app.js")


def test_training_film_videos_have_the_six_steps_and_archive_to_drive():
    js = read("random.js")
    assert "'/api/training/random/pipeline'" in js and "'game.html?game=' + encodeURIComponent(row.stem)" in js
    assert "postJSON('/api/archive/' + encodeURIComponent(row.stem), {})" in js
    assert "back.href = 'random.html';" in read("game.js")
    import api_training_plan
    assert any(getattr(route, "path", "") == "/api/training/random/pipeline" for route in api_training_plan.router.routes)


# ---------------------------------------------------------------- 11: the Windows closed-connection noise

def test_closed_connection_noise_is_left_out_and_other_errors_are_not():
    noise = dashboard.ClosedConnectionNoise()
    try:
        raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
    except ConnectionResetError:
        reset = logging.LogRecord("asyncio", logging.ERROR, "", 0, "Exception in callback _ProactorBasePipeTransport", None, sys.exc_info())
    other = logging.LogRecord("asyncio", logging.ERROR, "", 0, "Task exception was never retrieved", None, None)
    assert noise.filter(reset) is False and noise.filter(other) is True


# ---------------------------------------------------------------- 9: Game Footage, marked from the keyboard

import footage          # noqa: E402
import tag_learning     # noqa: E402


def test_game_footage_is_the_tab_after_pipeline_with_the_keys_guy_asked_for():
    app, js = read("app.js"), read("footage.js")
    assert app.index("['pipeline', 'Pipeline', 'game.html']") < app.index("['footage', 'Game footage', 'footage.html']") < app.index("['review',")
    for key in ("key === '2' || key === '3'", "upper === 'F'", "upper === 'M' || upper === 'X'", "key === 'Tab'", "upper === 'Z'",
                "S: 'steal', T: 'turnover', A: 'assist', R: 'rebound'", "key === 'Enter'"):
        assert key in js, key
    assert "putJSON('/api/footage/' + encodeURIComponent(ft.stem), { marks: sending })" in js


def test_marks_are_checked_and_become_game_stats(season, monkeypatch):
    monkeypatch.setattr(api_stats.api_tag, "watch_reply", lambda stem, video: {"url": "/files/" + video, "kind": "game"})
    marks = [{"kind": "shot", "time_s": 30, "period": "1", "team": "us", "number": "4", "made": True, "worth": 3,
              "spot": {"across": 25, "from_baseline": 26}},
             {"kind": "shot", "time_s": 50, "period": "1", "team": "them", "number": "10", "made": True, "worth": 2},
             {"kind": "shot", "time_s": 70, "period": "2", "team": "us", "number": "11", "made": False, "worth": 1},
             {"kind": "rebound", "time_s": 72, "period": "2", "team": "us", "number": "11"},
             {"kind": "steal", "time_s": 90, "period": "2", "team": "us", "number": "4"}]
    saved = footage.save("played", marks)
    assert [mark["id"] for mark in saved["marks"]] == [1, 2, 3, 4, 5]
    with pytest.raises(footage.Problem):
        footage.save("played", [{"kind": "shot", "time_s": 1, "period": "1", "team": "us", "made": True, "worth": 4}])
    with pytest.raises(footage.Problem):
        footage.save("played", [{"kind": "dunk", "time_s": 1, "period": "1", "team": "us"}])
    reply = api_stats.game("played")
    assert reply["from"] == "footage" and reply["score"]["us"] == 3 and reply["score"]["them"] == 2
    assert reply["quarters"]["us"]["1"] == 3 and reply["quarters"]["them"]["1"] == 2
    lines = {line["number"]: line for line in reply["box"]["us"]["players"]}
    assert lines["4"]["pts"] == 3 and lines["4"]["stl"] == 1 and lines["11"]["reb"] == 1 and lines["11"]["fta"] == 1
    assert lines["4"]["name"] == "Player A"
    shot = next(row for row in reply["shots"] if row["number"] == "4")
    assert shot["zone"] and shot["across"] == 25
    assert [row["row_kind"] for row in reply["play_by_play"]] == ["shot", "shot", "shot", "rebound", "steal"]


# ---------------------------------------------------------------- 10: learning from the marks

def test_learning_saves_labels_and_scores_the_shot_finder(season):
    footage.save("played", [{"kind": "shot", "time_s": t, "period": "1", "team": "us", "number": "4", "made": True, "worth": 2}
                            for t in (10, 20, 30)] + [{"kind": "assist", "time_s": 40, "period": "1", "team": "us", "number": "11"}])
    config.save_json(config.DATA_DIR / "played" / "shot_proposals.json", {"fps": 10, "proposals": [
        {"id": 1, "frame": 101, "confidence": 0.9, "made": True}, {"id": 2, "frame": 205, "confidence": 0.8, "made": False},
        {"id": 3, "frame": 500, "confidence": 0.2, "made": True}]})
    result = tag_learning.learn(say=lambda words: None)
    assert result["labels"] == 4 and result["kinds"]["shot"] == 3 and result["kinds"]["assist"] == 1
    assert result["before"]["found"] == 2 and result["before"]["missed"] == 1 and result["before"]["extra"] == 1
    assert result["after"]["cut"] > 0.2 and result["after"]["extra"] == 0
    assert result["min_confidence"] is None             # too few marked shots to use it yet
    lines = (config.DATA_DIR / "_training" / "event_labels.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    assert tag_learning.last()["labels"] == 4
