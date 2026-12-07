"""The Game Flow Redesign, stages 2 to 4: the five game tabs, AI Review (src/ai_review.py), the draft gate, the
possessions started from the ball track (possessions.auto_starts), a game's own model (src/game_model.py, config) and
the Tags tab. Made-up games in a temporary folder: nothing here reads the real data or Drive.
"""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ai_review       # noqa: E402
import colab_worker    # noqa: E402
import config          # noqa: E402
import game_model      # noqa: E402
import possessions     # noqa: E402
import review          # noqa: E402
import shots           # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- the five tabs on every game page

@pytest.mark.parametrize("page,script,tab", [("stats.html", "stats.js", "stats"), ("game.html", "game.js", "pipeline"),
                                             ("camera.html", "camera.js", "review"), ("tag.html", "tag.js", "tags"),
                                             ("review.html", "review.js", "ai")])
def test_every_game_page_has_the_five_tabs_with_its_own_lit(page, script, tab):
    assert 'id="game-tabs"' in read(page)
    assert re.search(r"fillGameTabs\([\w.]+, ?'" + tab + "'\\)", read(script)), script


def test_the_ai_review_tab_carries_the_number_of_open_flags():
    app = read("app.js")
    body = app[app.index("function fillGameTabs("):app.index("function houseIcon(")]
    assert "'/api/ai-review/' + encodeURIComponent(stem) + '?count=1'" in body and "reply.open" in body


def test_no_page_says_capture_or_tag_shots_and_plays_any_more():
    for path in WEB.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert ">Capture<" not in text and "<title>Tag shots and plays" not in text, path.name
    assert "<title>Tags · Hoops Tracker</title>" in read("tag.html") and '<h1 class="gm-title">Tags</h1>' in read("tag.html")
    assert "<title>Shot Review" in read("camera.html")


def test_every_game_opens_on_game_stats_from_the_schedule_and_the_menu():
    # Guy: a game always starts on Game Stats, not Pipeline (finished or not, video or not).
    assert "href: 'stats.html?game=' + encodeURIComponent(stem)" in read("sched.js")
    assert "withParams('stats.html', { game: stem })" in read("home.js")
    assert "href: withParams('stats.html', { game: game.stem })" in read("app.js")


# ---------------------------------------------------------------- AI Review: compare, mark, correct

@pytest.fixture
def game(tmp_path, monkeypatch):
    """A made-up game: shots.json and shot_proposals.json in a temporary data folder; the rest stubbed."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    stem = "Test-Opponent_2026-01-01"
    folder = tmp_path / stem
    folder.mkdir()
    state = {"shots": [], "edits": [], "acts": [], "review": {}}
    monkeypatch.setattr(shots, "load_shots", lambda video: {"shots": state["shots"]})
    monkeypatch.setattr(shots, "court_size", lambda video: None)
    monkeypatch.setattr(shots, "judge", lambda shot, court: {"worth": 2})
    monkeypatch.setattr(shots, "edit_shot", lambda video, ident, changes: state["edits"].append((ident, changes)))
    monkeypatch.setattr(review, "load", lambda s: {"suggestions": state["review"]})
    monkeypatch.setattr(ai_review.suggestions, "act", lambda s, v, key, action: state["acts"].append((key, action)))
    monkeypatch.setattr(ai_review, "roster_numbers", lambda s: {"4", "10", "23"})
    monkeypatch.setattr(ai_review, "our_team", lambda s: "white")
    monkeypatch.setattr(ai_review, "model_shooter", lambda s, v, p: None)

    def proposals(*found):
        (folder / "shot_proposals.json").write_text(json.dumps({"fps": 10, "proposals": list(found)}), encoding="utf-8")
    state["proposals"] = proposals
    state["stem"] = stem
    return state


def shot(ident, time_s, **more):
    return dict({"id": ident, "time_s": time_s, "team": "white", "number": "4", "made": True, "kind": "field goal",
                 "worth": 2, "worth_from": "position", "source": "coach"}, **more)


def test_each_kind_of_disagreement_is_flagged_in_game_order(game):
    game["proposals"]({"id": 1, "frame": 100, "made": True},          # 10 s: no tag near it -> missing in your tags
                      {"id": 2, "frame": 300, "made": False})         # 30 s: your tag says made -> made / missed
    game["shots"] += [shot(7, 30.5),                                   # paired with proposal 2
                      shot(8, 50.0),                                   # no proposal near -> the model missed it
                      shot(9, 70.0, number="99"),                      # not on the roster -> jersey
                      shot(10, 90.0, worth=3, worth_from="coach")]     # its spot says 2 -> 2 vs 3
    reply = ai_review.flags(game["stem"], "clips/x.mp4")
    kinds = [(flag["kind"], flag["clock"]) for flag in reply["flags"]]
    assert ("missing_tag", "0:10") in kinds and ("made_miss", "0:30") in kinds and ("jersey", "1:10") in kinds
    assert ("two_three", "1:30") in kinds and ("missing_model", "0:50") in kinds
    assert [flag["time_s"] for flag in reply["flags"]] == sorted(flag["time_s"] for flag in reply["flags"])
    assert reply["open"] == reply["total"] == len(kinds) and not reply["gate_open"]
    assert "The stats stay a draft" in reply["summary"]
    # the count is kept, so Home and the tab badge know the game is a draft without working it out again
    assert ai_review.open_count(game["stem"]) == reply["open"] and ai_review.drafts([game["stem"], "other"]) == [game["stem"]]


def test_a_rejected_suggestion_and_a_model_shot_raise_no_missing_flag(game):
    game["proposals"]({"id": 1, "frame": 100, "made": True}, {"id": 2, "frame": 400, "made": True})
    game["review"]["shot:1"] = {"action": "rejected"}
    game["shots"].append(shot(5, 40.0, source="model", suggestion="shot:2"))
    reply = ai_review.flags(game["stem"], "clips/x.mp4")
    assert reply["flags"] == [] and reply["gate_open"] and reply["summary"].startswith("No disagreements")
    assert ai_review.drafts([game["stem"]]) == []


def test_the_coach_decides_each_flag_and_the_gate_opens_after_the_last(game):
    game["proposals"]({"id": 1, "frame": 100, "made": True}, {"id": 2, "frame": 300, "made": False})
    game["shots"].append(shot(7, 30.0))
    stem = game["stem"]
    first = ai_review.flags(stem, "clips/x.mp4")
    keys = {flag["kind"]: flag["key"] for flag in first["flags"]}
    assert set(keys) == {"missing_tag", "made_miss"}
    # "Model is right" on made / missed changes only that one thing, on that one shot
    after = ai_review.resolve(stem, "clips/x.mp4", keys["made_miss"], "model")
    assert game["edits"] == [(7, {"made": False})] and after["open"] == 1
    # "My tag is right" on a missing tag rejects the suggestion, as Shot Review's Reject does
    done = ai_review.resolve(stem, "clips/x.mp4", keys["missing_tag"], "mine")
    assert ("shot:1", "reject") in game["acts"] and done["open"] == 0 and done["gate_open"]
    assert done["summary"].startswith("All 2 flags resolved") and ai_review.drafts([stem]) == []
    # opened again, it counts once more
    again = ai_review.resolve(stem, "clips/x.mp4", keys["missing_tag"], "reopen")
    assert again["open"] == 1 and ai_review.drafts([stem]) == [stem]


def test_a_flag_with_nothing_to_change_cannot_be_given_to_the_model(game):
    game["proposals"]()
    game["shots"].append(shot(9, 70.0, number="99"))
    key = ai_review.flags(game["stem"], "clips/x.mp4")["flags"][0]["key"]
    with pytest.raises(ai_review.Problem):
        ai_review.resolve(game["stem"], "clips/x.mp4", key, "model")
    with pytest.raises(ai_review.Problem):
        ai_review.resolve(game["stem"], "clips/x.mp4", key, "maybe")


def test_a_game_never_checked_is_not_a_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert ai_review.open_count("never") is None and ai_review.drafts(["never", ""]) == []


def test_the_season_totals_leave_the_draft_games_out():
    library = (ROOT / "src" / "library.py").read_text(encoding="utf-8")
    body = library[library.index("def season_summary("):]
    assert "ai_review.drafts(" in body and 'row["stem"] not in drafts' in body and '"drafts": drafts' in body


def test_the_ai_review_page_steps_through_the_flags_and_lets_the_coach_decide():
    html, js = read("review.html"), read("review.js")
    for ident in ("ai-words", "ai-kinds", "ai-gate", "video", "ai-track", "ai-now", "ai-list", "ai-prev", "ai-next"):
        assert f'id="{ident}"' in html, ident
    assert "'My tag is right'" in js and "'Model is right'" in js and "'Fix in Tags'" in js
    assert "if (flag.fix) actions.push" in js                             # the model's way only where there is one change
    assert "from: 'review'" in js and "const BEFORE = 4, AFTER = 2;" in js
    assert "/resolve'" in js and "choice: choice" in js


# ---------------------------------------------------------------- Tags: undecided dots and possessions started for the coach

def test_possessions_are_started_from_who_held_the_ball():
    fps = 10
    holds = [{"team": "white", "number": "4", "start": 0, "end": 20},        # 0-2 s white
             {"team": "white", "number": "10", "start": 50, "end": 80},      # 5-8 s white again: the same possession
             {"team": "black", "number": "3", "start": 100, "end": 103},     # 10-10.3 s: too short, a loose ball
             {"team": "black", "number": "3", "start": 300, "end": 340},     # 30-34 s black
             {"team": None, "number": None, "start": 400, "end": 500}]       # nobody's: left out
    found = possessions.auto_starts(holds, fps)
    assert found == [{"start_s": 0.0, "end_s": 8.0, "team": "white", "numbers": ["4", "10"]},
                     {"start_s": 30.0, "end_s": 34.0, "team": "black", "numbers": ["3"]}]
    # one already tagged by the coach is not suggested again
    assert [p["team"] for p in possessions.auto_starts(holds, fps, taken=[(29.5, 35.0)])] == ["white"]
    assert possessions.auto_starts([], fps) == []


def test_the_tags_page_has_the_dots_the_scrub_bar_and_the_suggested_possessions():
    html, js = read("tag.html"), read("tag.js")
    assert 'class="train-main gm-main tg-main"' in html and '<link rel="stylesheet" href="tag.css">' in html     # the design's Tags (01d)
    assert html.index('id="scrub"') < html.index('id="undecided"') < html.index('id="u-line"')   # the scrub bar stays
    assert 'id="auto-wrap"' in html and 'id="auto-list"' in html and "corrections only" in html
    assert "base() + '/possessions/suggested'" in js and "'Use'" in js and "'Skip'" in js
    assert "'Next undecided ▶'" in js and "u-dot' + (flag.resolved ? '' : ' open')" in js
    assert "urlParam('from') === 'review'" in js and "'← Back to AI Review'" in js
    api = (ROOT / "src" / "api_tag.py").read_text(encoding="utf-8")
    assert '@router.get("/{stem}/possessions/suggested")' in api


# ---------------------------------------------------------------- a game's own model

@pytest.fixture
def models(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "PLAYER_MODEL", tmp_path / "models" / "player_detector.pt")
    monkeypatch.delenv("HOOPS_DETECTOR", raising=False)
    (tmp_path / "models").mkdir()
    (tmp_path / "data").mkdir()
    for name in ("player_detector.pt", "detector_v6.pt", "detector_v8.pt"):
        (tmp_path / "models" / name).write_bytes(b"x")
    monkeypatch.setattr(game_model.library, "video_of", lambda stem: f"clips/{stem}.mp4")
    monkeypatch.setattr(game_model, "drive_models", lambda: {})
    monkeypatch.setattr(game_model, "started_on_colab", lambda stem: False)
    return tmp_path


def test_a_game_can_name_its_own_model_and_the_run_uses_it(models, monkeypatch):
    video = "clips/g1.mp4"
    assert config.game_detector(video) == "" and config.detector_env(video) == {}
    reply = game_model.choose("g1", "detector_v8.pt")
    assert reply["chosen"] == "detector_v8.pt" and not reply["locked"]
    assert [m["name"] for m in reply["models"]] == ["detector_v8.pt", "detector_v6.pt"]
    assert config.detector_env(video) == {"HOOPS_DETECTOR": "detector_v8.pt"}
    monkeypatch.setenv("HOOPS_DETECTOR", "detector_v8.pt")
    assert config.detector_path() == models / "models" / "detector_v8.pt"
    monkeypatch.setenv("HOOPS_DETECTOR", "../evil.pt")                 # not a plain file name: ignored
    assert config.detector_path() == models / "models" / "player_detector.pt"
    # back to the usual model
    assert game_model.choose("g1", "")["chosen"] == "" and config.detector_env(video) == {}


def test_the_usual_model_file_is_never_written_and_unknown_models_are_refused(models):
    before = (models / "models" / "player_detector.pt").read_bytes()
    with pytest.raises(game_model.Problem):
        game_model.choose("g1", "detector_v9.pt")
    game_model.choose("g1", "detector_v8.pt")
    assert (models / "models" / "player_detector.pt").read_bytes() == before


def test_the_choice_is_locked_once_players_are_being_found(models):
    folder = config.data_dir("clips/g2.mp4")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tracks.json").write_text("{}", encoding="utf-8")
    reply = game_model.choices("g2")
    assert reply["locked"] and "keeps the model it started with" in reply["why_locked"]
    with pytest.raises(game_model.Problem):
        game_model.choose("g2", "detector_v8.pt")


def test_the_choice_travels_with_the_game_to_colab():
    assert config.GAME_DETECTOR_FILE in colab_worker.GAME_FILES
    assert config.GAME_DETECTOR_FILE not in colab_worker.COURT_FILES      # it does not count as "the court is marked"
    worker = (ROOT / "src" / "colab_worker.py").read_text(encoding="utf-8")
    assert "for name in COURT_FILES + GAME_FILES:" in worker and "env.update(config.detector_env(local))" in worker
    link = (ROOT / "src" / "drive_link.py").read_text(encoding="utf-8")
    assert "colab_worker.GAME_FILES" in link and "config.game_detector(video)" in link
    common = (ROOT / "src" / "dash_common.py").read_text(encoding="utf-8")
    assert "**config.detector_env(video)" in common


def test_the_pipeline_tab_has_the_model_picker():
    html, js = read("game.html"), read("game.js")
    assert 'id="model-card"' in html and 'id="model-pick"' in html
    assert "'/api/pipeline/' + enc(current.name) + '/model'" in js and "pick.disabled = reply.locked" in js
