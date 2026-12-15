"""The flow after the coach's list of 2026-12-15: a game is marked on Game Footage, the marks are lined up with the
AI on AI Review and Final Review, and Shot Review and Tags are gone. Also the Training Film list (a tick leaves a
video out, the ones being worked on come first) and a training video's stats (two teams, jersey numbers only).
Run:  python -m pytest -q tests/test_footage_flow.py
"""
import datetime
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ai_review            # noqa: E402
import api_footage          # noqa: E402
import api_stats            # noqa: E402
import config               # noqa: E402
import dash_common          # noqa: E402
import final_review         # noqa: E402
import footage              # noqa: E402
import library              # noqa: E402
import pipeline             # noqa: E402
import shot_outcome         # noqa: E402
import training_film        # noqa: E402
import training_plan        # noqa: E402

WEB = ROOT / "web"
STEM = "played"
VIDEO = "clips/played.mp4"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    """A pretend laptop: one season with a roster and one game with a video (no Colab results)."""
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
    monkeypatch.setattr(library, "today", lambda: datetime.date(2026, 12, 15))
    monkeypatch.setattr(api_stats.api_tag, "watch_reply", lambda stem, video: {"url": "/files/" + video, "kind": "game"})
    monkeypatch.setattr(api_footage, "fps_of", lambda video: 30.0)
    monkeypatch.setattr(training_film, "drive_videos", lambda: {})
    library.load_seasons()
    season_id = library.create_season("2026-2027", start="2026-11-01", current=True,
                                      roster={"name": "Us", "players": {"4": "Player A", "11": "Player B"}})[0]
    library.assign_game(STEM, season_id=season_id, opponent="Team B", date="2026-11-17")
    (tmp_path / "data" / STEM).mkdir(exist_ok=True)
    return tmp_path


def shot(time_s, team="us", number="4", made=True, worth=2, **more):
    return dict({"kind": "shot", "time_s": time_s, "period": "1", "team": team, "number": number, "made": made, "worth": worth}, **more)


def proposals(folder, *found, fps=10):
    (folder / "data" / STEM / "shot_proposals.json").write_text(json.dumps({"fps": fps, "proposals": list(found)}), encoding="utf-8")


def ai_says(monkeypatch, sides=None, names=None):
    """Stand in for the tracking files: what the AI says about each of its shots, and which colour is which team."""
    sides = sides or {}

    def ai_sides(stem, video, found):
        return {p["id"]: dict({"made": p.get("made"), "hoop": None, "confidence": p.get("confidence"), "team": None,
                               "number": None, "worth": None, "spot": None}, **sides.get(p["id"], {})) for p in found}
    monkeypatch.setattr(ai_review, "ai_sides", ai_sides)
    monkeypatch.setattr(final_review, "ai_sides", ai_sides)
    monkeypatch.setattr(ai_review, "side_names", lambda stem: names if names is not None else {"white": "us", "black": "them"})


# ---------------------------------------------------------------- the marks themselves

def test_a_key_press_just_after_the_shot_is_the_same_shot():
    # The coach presses the key after he sees the ball go in: up to 4 s late, at most 2 s early.
    assert footage.same_shot(33.5, 30.0) and footage.same_shot(28.5, 30.0)
    assert not footage.same_shot(34.5, 30.0) and not footage.same_shot(27.5, 30.0)


def test_one_mark_is_added_changed_and_taken_away(laptop):
    footage.save(STEM, [shot(10), shot(20, made=False)])
    added = footage.add_mark(STEM, shot(15, worth=3, ai="shot:7"))
    assert added["id"] == 3 and added["ai"] == "shot:7"
    assert [mark["time_s"] for mark in footage.load(STEM)["marks"]] == [10, 15, 20]          # kept in game order
    footage.edit_mark(STEM, 1, {"made": False, "number": "11"})
    first = footage.find_mark(STEM, 1)
    assert first["made"] is False and first["number"] == "11"
    with pytest.raises(footage.Problem):
        footage.edit_mark(STEM, 1, {"worth": 5})
    footage.remove_mark(STEM, 2)
    assert [mark["id"] for mark in footage.load(STEM)["marks"]] == [1, 3]
    # where the mark came from is kept through every later save of the page
    assert footage.save(STEM, footage.load(STEM)["marks"])["marks"][1]["ai"] == "shot:7"


def test_a_game_tagged_before_opens_on_game_footage_with_its_shots_as_marks(laptop, monkeypatch):
    tagged = [{"id": 3, "time_s": 12.4, "frame": 372, "team": "white", "number": "4", "made": True, "kind": "field goal",
               "worth": 3, "period": "2", "x_ft": 20.0, "y_ft": 25.0},
              {"id": 5, "time_s": 40.0, "frame": 1200, "team": "black", "number": 10, "made": False, "kind": "free throw",
               "worth": 1, "period": "3", "x_ft": None, "y_ft": None}]
    (laptop / "data" / STEM / "shots.json").write_text(json.dumps({"shots": tagged, "next_id": 6}), encoding="utf-8")
    assert footage.source_of(STEM) == "tags"
    monkeypatch.setattr(footage.shots, "judge", lambda shot, court: {"across": 61.0, "from_baseline": 20.26})
    marks = footage.marks_from_tags(STEM, "white", object())
    assert [(m["id"], m["team"], m["number"], m["made"], m["worth"], m["period"]) for m in marks] == \
        [(3, "us", "4", True, 3, "2"), (5, "them", "10", False, 1, "3")]
    assert marks[0]["spot"] == {"across": 60, "from_baseline": 20.3} and marks[1]["spot"] is None
    # they are marks the page can save as they are: the first change on Game Footage keeps them
    saved = footage.save(STEM, marks)
    assert [mark["id"] for mark in saved["marks"]] == [3, 5] and footage.source_of(STEM) == "footage"
    api = (ROOT / "src" / "api_footage.py").read_text(encoding="utf-8")
    assert 'footage.source_of(stem) == "tags"' in api and '"from_tags": from_tags' in api
    assert "data.from_tags" in read("footage.js")


# ---------------------------------------------------------------- AI Review on the marks

def test_the_marks_are_lined_up_with_the_ais_shots(laptop, monkeypatch):
    proposals(laptop, {"id": 1, "frame": 100, "made": True},            # 10 s: nothing marked near it
              {"id": 2, "frame": 300, "made": False})                   # 30 s: marked as made
    ai_says(monkeypatch)
    footage.save(STEM, [shot(32.0), shot(50.0, number="11"), shot(60.0, number="11", worth=1)])
    reply = ai_review.flags(STEM, VIDEO)
    assert reply["source"] == "footage" and reply["marked"] == 3
    assert [(flag["kind"], flag["time_s"]) for flag in reply["flags"]] == [("missing_tag", 10.0), ("made_miss", 32.0)]
    # a shot the coach marked that the AI did not see needs no decision (a free throw is never the AI's to see)
    assert reply["ai_missed"] == 1 and "missing_model" not in [flag["kind"] for flag in reply["flags"]]
    assert reply["open"] == 2 and not reply["gate_open"]


def test_the_ai_is_right_changes_the_mark_and_mine_is_right_leaves_it(laptop, monkeypatch):
    proposals(laptop, {"id": 1, "frame": 100, "made": True, "confidence": 0.9}, {"id": 2, "frame": 300, "made": False})
    ai_says(monkeypatch, {1: {"team": "black", "number": "23", "worth": 3, "spot": {"across": 10.0, "from_baseline": 24.0}}})
    footage.save(STEM, [shot(32.0)])
    keys = {flag["kind"]: flag["key"] for flag in ai_review.flags(STEM, VIDEO)["flags"]}
    # made / missed: the AI is right -> the mark is changed, nothing else
    reply = ai_review.resolve(STEM, VIDEO, keys["made_miss"], "model")
    assert footage.find_mark(STEM, 1)["made"] is False and reply["open"] == 1
    # a shot only the AI saw: "yes, add it" puts it in the marks as the AI says, on the right team
    reply = ai_review.resolve(STEM, VIDEO, keys["missing_tag"], "model")
    added = [mark for mark in footage.load(STEM)["marks"] if mark.get("ai") == "shot:1"]
    assert len(added) == 1 and added[0]["team"] == "them" and added[0]["number"] == "23" and added[0]["worth"] == 3
    assert added[0]["time_s"] == 10.0 and added[0]["made"] is True and added[0]["spot"] == {"across": 10.0, "from_baseline": 24.0}
    assert reply["open"] == 0 and reply["gate_open"]
    # the added mark is the AI's own shot: it is not flagged against itself
    assert all(flag["resolved"] for flag in ai_review.flags(STEM, VIDEO)["flags"])


def test_a_shot_the_coach_turns_down_is_not_asked_again_until_reopened(laptop, monkeypatch):
    proposals(laptop, {"id": 1, "frame": 100, "made": True})
    ai_says(monkeypatch)
    footage.save(STEM, [shot(60.0)])
    key = ai_review.flags(STEM, VIDEO)["flags"][0]["key"]
    reply = ai_review.resolve(STEM, VIDEO, key, "mine")
    assert reply["open"] == 0 and len(footage.load(STEM)["marks"]) == 1                 # nothing added
    assert ai_review.dealt_with(STEM)["shot:1"]["action"] == "rejected"
    reply = ai_review.resolve(STEM, VIDEO, key, "reopen")
    assert reply["open"] == 1 and "shot:1" not in ai_review.dealt_with(STEM)


def test_the_ais_steals_and_turnovers_are_asked_about_and_can_go_all_at_once(laptop, monkeypatch):
    ai_says(monkeypatch)
    events = [{"id": 1, "kind": "steal", "frame": 300, "from": {"team": "black", "number": "5"}, "to": {"team": "white", "number": "4"}},
              {"id": 2, "kind": "turnover", "frame": 600, "from": {"team": "white", "number": "11"}, "to": {"team": "black", "number": "5"}},
              {"id": 3, "kind": "turnover", "frame": 900, "from": {"team": "black", "number": "5"}, "to": {"team": "white", "number": "4"}},
              {"id": 4, "kind": "turnover", "frame": 1500, "from": {"team": "black", "number": "9"}, "to": {"team": "white", "number": "4"}}]
    monkeypatch.setattr(ai_review, "ai_events", lambda stem: [
        dict(event, time_s=event["frame"] / 30, key=f"{event['kind']}:{event['id']}",
             actor=event["to"] if event["kind"] == "steal" else event["from"]) for event in events])
    # the coach marked the turnover at 20 s himself: that one is not asked about
    footage.save(STEM, [shot(5.0), {"kind": "turnover", "time_s": 21.0, "period": "1", "team": "us", "number": "11"}])
    reply = ai_review.flags(STEM, VIDEO)
    assert [(flag["kind"], flag["time_s"]) for flag in reply["flags"]] == [("ai_steal", 10.0), ("ai_turnover", 30.0), ("ai_turnover", 50.0)]
    # "yes, add it": the steal goes into the marks, by the player who took the ball
    reply = ai_review.resolve(STEM, VIDEO, "ai_steal:e1", "model")
    steal = next(mark for mark in footage.load(STEM)["marks"] if mark["kind"] == "steal")
    assert steal["team"] == "us" and steal["number"] == "4" and steal["ai"] == "steal:1" and steal["time_s"] == 10.0
    # "none of the turnovers": every open one is turned down, nothing is added
    reply = ai_review.resolve_all(STEM, VIDEO, "ai_turnover")
    assert reply["open"] == 0 and sum(1 for mark in footage.load(STEM)["marks"] if mark["kind"] == "turnover") == 1
    with pytest.raises(ai_review.Problem):
        ai_review.resolve_all(STEM, VIDEO, "everything")
    api = (ROOT / "src" / "api_ai_review.py").read_text(encoding="utf-8")
    assert '@router.post("/{stem}/resolve-all")' in api


def test_a_training_video_has_no_roster_to_check_the_numbers_against(laptop, monkeypatch):
    ai_says(monkeypatch)
    footage.save(STEM, [shot(5.0, number="33")])
    assert [flag["kind"] for flag in ai_review.flags(STEM, VIDEO)["flags"]] == ["jersey"]
    monkeypatch.setattr(training_film, "light", lambda stem, video=None, plan=None: {"name": "Film", "level": "", "date": ""})
    assert ai_review.flags(STEM, VIDEO)["flags"] == []


# ---------------------------------------------------------------- Final Review on the marks

def test_final_review_matches_the_marks_and_only_differences_need_a_decision(laptop, monkeypatch):
    proposals(laptop, {"id": 1, "frame": 100, "made": True}, {"id": 2, "frame": 300, "made": False}, {"id": 3, "frame": 700, "made": True})
    ai_says(monkeypatch)
    footage.save(STEM, [shot(11.0), shot(31.0), shot(50.0)])
    reply = final_review.work_out(STEM, VIDEO)
    assert reply["source"] == "footage"
    assert [(moment["status"], moment["shot_id"]) for moment in reply["moments"]] == \
        [("match", 1), ("differs", 2), ("mine_only", 3), ("differs", None)]
    assert reply["mine_only"] == 1 and reply["open"] == 2 and not reply["can_lock"]
    by_status = {moment["status"]: moment for moment in reply["moments"] if moment["shot_id"] is not None}
    reply = final_review.decide(STEM, VIDEO, by_status["differs"]["key"], "ai")
    assert footage.find_mark(STEM, 2)["made"] is False                  # "Use AI" changed the mark
    last = next(moment for moment in reply["moments"] if moment["shot_id"] is None)
    reply = final_review.decide(STEM, VIDEO, last["key"], "mine")
    assert reply["open"] == 0 and reply["can_lock"]
    reply = final_review.lock(STEM, VIDEO)
    assert reply["locked"] and pipeline.flags(STEM)["reviewed"]         # locking is what finishes step 5
    final_review.unlock(STEM)
    assert not pipeline.flags(STEM)["reviewed"]


# ---------------------------------------------------------------- the marks are the game's shots everywhere

def test_the_season_and_the_training_read_the_marks(laptop):
    footage.save(STEM, [shot(10.0, worth=3, spot={"across": 25, "from_baseline": 26}), shot(20.0, team="them", number="10"),
                        shot(30.0, made=False, worth=1), {"kind": "steal", "time_s": 31.0, "period": "1", "team": "us", "number": "4"}])
    found = library.shots_of(STEM)
    assert [(s["team"], s["number"], s["made"], s["worth"], s["kind"]) for s in found] == \
        [("us", "4", True, 3, "field goal"), ("them", "10", True, 2, "field goal"), ("us", "4", False, 1, "free throw")]
    assert dash_common.shots_count(STEM) == (3, 5)                                  # three shots, 5 points made
    assert shot_outcome.marked_made(STEM) == [(10.0, True), (20.0, True)]          # made / missed training: field goals only
    summary = library.season_summary(library.current_season_id())
    assert summary["field_goals"]["made"] == 1 and summary["threes"]["made"] == 1 and summary["free_throws"]["tried"] == 1


def test_step_five_walks_from_game_footage_to_ai_review_to_final_review(laptop):
    assert pipeline.review_step(STEM)["url"] == f"footage.html?game={STEM}" and pipeline.step_url("reviewed", STEM) == f"footage.html?game={STEM}"
    footage.save(STEM, [shot(10.0)])
    assert pipeline.review_step(STEM)["url"] == f"review.html?game={STEM}"          # marked: next the differences
    ai_review.save(STEM, {"resolved": {}, "open": 2, "total": 2})
    step = pipeline.review_step(STEM)
    assert step["url"] == f"review.html?game={STEM}" and "2 differences" in step["detail"]
    ai_review.save(STEM, {"resolved": {}, "open": 0, "total": 2})
    assert pipeline.review_step(STEM) == {"url": f"final.html?game={STEM}", "button": "Final review",
                                          "detail": "Every difference is settled. Lock the final stats on Final Review."}


# ---------------------------------------------------------------- a training video's stats: its own, numbers only

def test_a_training_videos_stats_are_two_teams_of_numbers_never_the_roster(laptop, monkeypatch):
    monkeypatch.setattr(training_film, "light", lambda stem, video=None, plan=None: {"name": "Varsity vs Team D", "level": "Varsity", "date": "2026-02-06"})
    monkeypatch.setattr(library, "jersey_numbers", lambda stem: {"white": {"12", "3"}, "black": {"21"}})
    monkeypatch.setattr(library, "sides", lambda stem: {"labels": ["white", "black"], "colours": [], "our_team": "white",
                                                         "their_team": "black", "guessed": True})
    # nothing marked or processed yet: the page's framework with the numbers the model read, its own title
    empty = api_stats.game(STEM)
    assert empty["film"] is True and empty["title"] == "Varsity vs Team D" and empty["shots"] == []
    assert [line["number"] for line in empty["box"]["us"]["players"]] == ["3", "12"]
    assert [line["number"] for line in empty["box"]["them"]["players"]] == ["21"]
    footage.save(STEM, [shot(10.0, number="4"), shot(20.0, team="them", number="30")])
    reply = api_stats.game(STEM)
    assert reply["film"] is True and reply["from"] == "footage" and reply["title"] == "Varsity vs Team D"
    ours = {line["number"]: line["name"] for line in reply["box"]["us"]["players"]}
    theirs = {line["number"]: line["name"] for line in reply["box"]["them"]["players"]}
    # the numbers the model read and the ones marked; #4 is "Player A" on the season's roster, but not here
    assert ours == {"4": "", "3": "", "12": ""} and theirs == {"30": "", "21": ""}
    assert "11" not in ours                                              # the roster's other player is not listed
    assert all(not row["name"] for row in reply["shots"])
    # Game Footage of a training video sends no roster names either
    assert api_footage.answer(STEM)["roster"] == {} and api_footage.answer(STEM)["film"] is True


def test_a_training_video_that_is_only_on_drive_has_its_own_empty_page(laptop, monkeypatch):
    stem = "Varsity-vs-Team-D-2026-02-06"
    monkeypatch.setattr(training_film, "film", lambda wanted: {"stem": stem, "name": "Varsity vs Team D", "level": "", "date": "2026-02-06"}
                        if wanted == stem else None)
    reply = api_stats.game(stem)
    assert reply["film"] is True and reply["no_video"] is True and reply["title"] == "Varsity vs Team D"
    assert reply["shots"] == [] and reply["box"]["us"]["players"] == [] and reply["info"]["date"] == "2026-02-06"
    # a link to a game the season's list does not know opens that game, never another one in its place
    js = read("stats.js")
    assert "if (urlParam('game') && !linked) scope.games.push(" in js
    assert "return g.film ? g.stem === fromUrl" in js and "if (linked && !linked.film && linked.season_id !== scope.season)" in js
    assert "byId('opp-card').hidden = !!d.film;" in js and "'← Training Film'" in js


# ---------------------------------------------------------------- the Training Film list

def test_the_videos_being_worked_on_come_first(laptop, monkeypatch):
    folder = laptop / "clips" / training_plan.RANDOM_FOLDER
    folder.mkdir()
    (folder / "Team-C-2026-03-01.mp4").write_bytes(b"video")
    monkeypatch.setattr(training_film, "drive_videos", lambda: {
        "Team-A-2026-01-05": {"file": "Team-A-2026-01-05.mp4", "path": None, "bytes": 5, "modified": 0},
        "Team-C-2026-03-01": {"file": "Team-C-2026-03-01.mp4", "path": None, "bytes": 5, "modified": 0}})
    rows = training_film.films()
    assert [(row["stem"], row["working"]) for row in rows] == [("Team-C-2026-03-01", True), ("Team-A-2026-01-05", False)]
    assert training_film.being_worked_on({"stem": "x", "local": True, "cleaned": True}) is False


def test_a_tick_leaves_a_video_out_and_saves_by_itself():
    html, js = read("random.html"), read("random.js")
    assert "Leave out" in html and 'id="random-save"' not in html and 'id="random-saved"' in html
    assert "const leftOut = new Set()" in js or "leftOut = new Set(" in js
    assert "left_out: others.concat(Array.from(leftOut))" in js
    assert "'Working on it'" in js


# ---------------------------------------------------------------- Game Footage: the player's controls

def test_game_footage_has_the_jumps_the_frame_steps_the_slow_motion_and_the_score_on_top():
    html, js = read("footage.html"), read("footage.js")
    assert re.findall(r'data-jump="(-?\d+)"', html) == ["-30", "-10", "-5", "5", "10", "30"]
    assert re.findall(r'data-frame="(-?\d+)"', html) == ["-1", "1"] and re.findall(r'data-speed="([\d.]+)"', html) == ["1", "0.5", "0.25"]
    for ident in ("ft-play", "ft-undo", "ft-time", "ft-score", "ft-transport"):
        assert f'id="{ident}"' in html, ident
    assert html.index('id="ft-score"') < html.index('id="ft-video"')             # the score is above the video
    assert "const FT_SPEEDS = [1, 0.5, 0.25];" in js and "function stepFrame(" in js and "function undoLast(" in js
    asked = set(re.findall(r"byId\('([^']+)'\)", js)) - {"ft-dot"}          # the dot is drawn by the script itself
    assert asked <= set(re.findall(r'\bid="([^"]+)"', html)), sorted(asked - set(re.findall(r'\bid="([^"]+)"', html)))


def test_the_review_pages_ask_only_for_parts_they_have():
    for page, script in (("review.html", "review.js"), ("final.html", "final.js"), ("stats.html", "stats.js")):
        html, js = read(page), read(script)
        asked = set(re.findall(r"byId\('([^']+)'\)", js))
        have = set(re.findall(r'\bid="([^"]+)"', html))
        assert asked <= have, (page, sorted(asked - have))
    assert "'/api/footage/' + enc(fr.stem)" in read("final.js") and "'/api/footage/' + enc(ai.stem)" in read("review.js")
    assert "tag.html" not in read("final.js") + read("review.js") + read("stats.js")
