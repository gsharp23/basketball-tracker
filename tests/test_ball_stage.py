"""Item 3: the "ball" stage (src/ball_stage.py), its shot suggestions in the Camera review queue (src/suggestions.py),
the seven-stage lists and the ball on the court view (src/tactical_view.py). No video, no model: a small tracks.json."""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import api_seasons     # noqa: E402
import ball_stage      # noqa: E402
import config          # noqa: E402
import drive_link      # noqa: E402
import main            # noqa: E402
import review          # noqa: E402
import shots           # noqa: E402
import suggestions     # noqa: E402
import tactical_view   # noqa: E402

STEM = "ball_game"
VIDEO = f"clips/{STEM}.mp4"
ROOT = Path(__file__).resolve().parent.parent


def flight():
    """A made shot into the right hoop: thrown from (600, 700), through the rim (1030, 300) on frame 30, out the net."""
    points = []
    for frame in range(0, 31, 3):
        share = frame / 30
        points.append((frame, 600 + share * 430, 700 + share * (300 - 700) - 250 * 4 * share * (1 - share)))
    points += [(33, 1030.0, 340.0), (36, 1030.0, 400.0), (39, 1030.0, 460.0)]
    return points


def tracks_with_a_shot(ball_every=1):
    """tracks.json for 60 looked-at frames (every 3rd), a hoop on the right and a ball on its way in."""
    ball = {frame: (x, y) for frame, x, y in flight()}
    frames = []
    for number, frame in enumerate(range(0, 180, 3)):
        record = {"frame": frame, "players": [{"id": 7, "bbox": [560.0, 600.0, 640.0, 800.0], "conf": 0.9}],
                  "refs": [], "ball": [], "hoops": [{"bbox": [1000.0, 285.0, 1060.0, 385.0], "conf": 0.8}]}
        if frame in ball and number % ball_every == 0:
            x, y = ball[frame]
            record["ball"].append({"bbox": [x - 6, y - 6, x + 6, y + 6], "conf": 0.7})
        frames.append(record)
    return {"video": VIDEO, "fps": 30.0, "width": 1280, "height": 720, "frame_count": 180, "stride": 3,
            "model": "detector_v4.pt", "frames": frames}


@pytest.fixture
def game(tmp_path, monkeypatch):
    for name in ("clips", "data", "outputs"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    folder = tmp_path / "data" / STEM
    folder.mkdir()
    (folder / "tracks.json").write_text(json.dumps(tracks_with_a_shot()), encoding="utf-8")
    return folder


# ---------------------------------------------------------------- the stage

def test_the_stage_writes_the_ball_and_the_shot_it_suggests(game, capsys):
    ball, proposals = ball_stage.run(VIDEO)
    on_disk = json.loads((game / "ball.json").read_text())
    assert on_disk["summary"] == ball["summary"]
    assert {point["source"] for point in on_disk["frames"]} == {"detected"}
    assert ball["summary"]["looked"] == 60 and ball["summary"]["detected"] == 14
    listed = json.loads((game / "shot_proposals.json").read_text())["proposals"]
    assert len(listed) == 1
    shot = listed[0]
    assert shot["id"] == shot["frame"] and shot["hoop"] == "right" and shot["made"] is True
    assert 0 < shot["confidence"] <= 1 and shot["frame"] < shot["through_frame"]
    assert "Ball seen in 23% of frames (23% detected, 0% filled)" in capsys.readouterr().out


def test_gaps_are_filled_and_counted_apart(game):
    (game / "tracks.json").write_text(json.dumps(tracks_with_a_shot(ball_every=2)), encoding="utf-8")
    ball, _ = ball_stage.run(VIDEO)
    sources = {point["frame"]: point["source"] for point in ball["frames"]}
    assert sources[0] == "detected" and sources[3] == "filled"
    summary = ball["summary"]
    assert summary["detected"] + summary["filled"] == len(ball["frames"])
    assert summary["seen_pct"] == summary["detected_pct"] + summary["filled_pct"] or \
        abs(summary["seen_pct"] - summary["detected_pct"] - summary["filled_pct"]) <= 1


def test_no_ball_still_writes_both_files(game):
    tracks = tracks_with_a_shot()
    for record in tracks["frames"]:
        record["ball"] = []
    (game / "tracks.json").write_text(json.dumps(tracks), encoding="utf-8")
    ball, proposals = ball_stage.run(VIDEO)
    assert ball["frames"] == [] and proposals["proposals"] == [] and ball["summary"]["seen_pct"] == 0


def test_the_seen_line_reads_as_the_game_page_shows_it():
    assert ball_stage.seen_words({"seen_pct": 71, "detected_pct": 54, "filled_pct": 17}) == \
        "Ball seen in 71% of frames (54% detected, 17% filled)"


def test_a_marked_hoop_stands_in_where_the_detector_saw_none(game):
    tracks = tracks_with_a_shot()
    for record in tracks["frames"]:
        record["hoops"] = []
    (game / "tracks.json").write_text(json.dumps(tracks), encoding="utf-8")
    assert ball_stage.run(VIDEO)[1]["proposals"] == []
    (game / "hoops.json").write_text(json.dumps({"hoops": {"left": None, "right": {"view": 0, "rim_px": [[1000, 300], [1060, 300]]}}}))
    found = ball_stage.run(VIDEO)[1]["proposals"]
    assert len(found) == 1 and found[0]["hoop"] == "right"


# ---------------------------------------------------------------- seven stages

def test_the_pipeline_has_seven_stages_with_the_ball_after_detect(game):
    assert main.STAGES == ["detect", "ball", "court", "teams", "jerseys", "tactical", "stats"]
    inputs, outputs = main.stage_files(VIDEO, "ball")
    assert [path.name for path in inputs] == ["tracks.json"]
    assert [path.name for path in outputs] == ["ball.json", "shot_proposals.json"]
    assert "ball.json" in [path.name for path in main.stage_files(VIDEO, "tactical")[0]]
    assert "ball" not in main.NEEDS_COURT


def test_every_stage_has_words_on_the_heartbeat_and_the_dashboard():
    for words in (drive_link.STAGE_WORDS, api_seasons.STEP_WORDS, main.WHAT_IT_DOES):
        assert set(main.STAGES) <= set(words)
    game_js = (ROOT / "web" / "game.js").read_text(encoding="utf-8")
    listed = re.search(r"const STEP_WORDS = \{(.*?)\};", game_js, re.S).group(1)
    for stage in main.STAGES:
        assert re.search(rf"\b{stage}:", listed), stage


def test_the_heartbeat_reads_stage_two_of_seven():
    assert drive_link.stage_from("Stage 2 of 7: ball - 40 of 600 frames") == ("ball", 2, 7)
    assert drive_link.STAGE_WORDS["ball"] == "following the ball"


# ---------------------------------------------------------------- the review queue

def test_a_proposal_waits_in_the_review_queue_least_sure_first(game):
    (game / "shot_proposals.json").write_text(json.dumps({"fps": 30, "proposals": [
        {"id": 1, "frame": 90, "through_frame": 96, "hoop": "left", "made": True, "x": 0, "y": 0, "confidence": 0.9},
        {"id": 2, "frame": 300, "through_frame": 306, "hoop": "right", "made": None, "x": 0, "y": 0, "confidence": 0.4}]}))
    state = review.state(STEM, [])
    assert [s["key"] for s in state["suggestions"]] == ["shot:2", "shot:1"]
    assert state["counts"]["suggestions"] == 2
    assert state["suggestions"][0]["words"] == "Shot at the right hoop, made or missed not sure"
    with pytest.raises(review.Problem):
        review.set_done(STEM, True, [])
    suggestions.act(STEM, VIDEO, "shot:2", "reject")
    state = review.state(STEM, [])
    assert [s["key"] for s in state["suggestions"]] == ["shot:1"]
    assert state["counts"]["suggestions_rejected"] == 1
    suggestions.act(STEM, VIDEO, "", "reject_rest")
    assert review.state(STEM, [])["suggestions"] == []
    assert review.set_done(STEM, True, [])["done"] is True


def test_a_shot_the_coach_tagged_hides_the_same_proposal(game):
    (game / "shot_proposals.json").write_text(json.dumps({"fps": 30, "proposals": [
        {"id": 1, "frame": 90, "through_frame": 96, "hoop": "left", "made": True, "x": 0, "y": 0, "confidence": 0.9}]}))
    (game / "shots.json").write_text(json.dumps({"next_id": 2, "shots": [{"id": 1, "time_s": 3.5, "source": "coach"}]}))
    assert review.state(STEM, [])["suggestions"] == []


def test_accepting_records_a_model_shot_by_the_player_nearest_the_ball(game, monkeypatch):
    ball, proposals = ball_stage.run(VIDEO)
    key = f"shot:{proposals['proposals'][0]['id']}"
    added = {}
    monkeypatch.setattr(shots, "load_moments", lambda video: {"fps": 30.0, "frames": list(range(0, 180, 3))})
    monkeypatch.setattr(shots, "players_at", lambda video, index: [
        {"tag": 7, "team": "white", "number": "5", "box": [560.0, 600.0, 640.0, 800.0]},
        {"tag": 9, "team": "blue", "number": "11", "box": [100.0, 100.0, 150.0, 200.0]}])

    def add_shot(video, index, team, number, made, tag=None, source="coach", extra=None, **rest):
        added.update({"team": team, "number": number, "made": made, "tag": tag, "source": source, **(extra or {})})
        return {"id": 4, "made": made}
    monkeypatch.setattr(shots, "add_shot", add_shot)
    entry = suggestions.act(STEM, VIDEO, key, "accept")
    assert added["source"] == "model" and added["suggested_by"] == "ball_track" and added["made"] is True
    assert added["tag"] == 7 and added["team"] == "white"
    assert entry["action"] == "accepted" and entry["shot_id"] == 4 and entry["model_said"] is True
    assert 4 in review.load(STEM)["accepted"]
    with pytest.raises(review.Problem):
        suggestions.act(STEM, VIDEO, key, "accept")            # dealt with already


def test_an_unknown_result_needs_made_or_missed(game, monkeypatch):
    (game / "shot_proposals.json").write_text(json.dumps({"fps": 30, "proposals": [
        {"id": 1, "frame": 90, "through_frame": 96, "hoop": "left", "made": None, "x": 0, "y": 0, "confidence": 0.5}]}))
    with pytest.raises(review.Problem, match="Made or Missed"):
        suggestions.act(STEM, VIDEO, "shot:1", "accept")


def test_the_ai_review_page_asks_about_the_ais_plays():
    # Shot Review is gone: the AI's shots, steals, turnovers and assists are accepted or left out on AI Review,
    # one by one or a whole kind at once.
    page = (ROOT / "web" / "review.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "review.js").read_text(encoding="utf-8")
    assert 'id="ai-bulk"' in page and "/resolve-all'" in script
    assert "'Yes, add it'" in script and "'No, leave it out'" in script
    assert not (ROOT / "web" / "camera.js").exists() and "footage.html" in (ROOT / "web" / "camera.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the ball on the court view

def test_the_ball_is_filled_where_seen_and_hollow_where_filled_in():
    seen, filled = np.zeros((40, 40, 3), np.uint8), np.zeros((40, 40, 3), np.uint8)
    tactical_view.draw_ball(seen, (20, 20), "detected")
    tactical_view.draw_ball(filled, (20, 20), "filled")
    assert tuple(seen[20, 20]) == tactical_view.BALL_COLOUR
    assert tuple(filled[20, 20]) == (0, 0, 0)
    assert tuple(filled[20, 20 + tactical_view.BALL_RADIUS]) != (0, 0, 0)


def test_the_ball_goes_into_court_feet():
    spot = tactical_view.ball_on_court(np.eye(3), (40.0, 20.0, "filled"), 84, 50)
    assert spot == {"x": 40.0, "y": 20.0, "source": "filled"}
    assert tactical_view.ball_on_court(np.eye(3), (400.0, 20.0, "detected"), 84, 50) is None
    assert tactical_view.ball_on_court(None, (40.0, 20.0, "detected"), 84, 50) is None


def test_the_game_page_shows_the_ball_line(game):
    import api_game
    assert api_game.ball_line(STEM) is None
    ball_stage.run(VIDEO)
    assert api_game.ball_line(STEM)["words"].startswith("Ball seen in 23% of frames")
    assert "summary.ball.words" in (ROOT / "web" / "game.js").read_text(encoding="utf-8")


def test_a_decision_stays_on_its_shot_when_the_stage_runs_again_with_one_more_proposal():
    """Proposals were numbered by their place in the list, so one more proposal early in the game moved every later
    decision onto a different shot. The number is the shot's own frame now."""
    class Hoops:
        pass
    found = [{"frame": 300, "through_frame": 310, "end": "left", "made": True, "x": 0, "y": 0, "confidence": 0.8},
             {"frame": 900, "through_frame": 910, "end": "left", "made": False, "x": 0, "y": 0, "confidence": 0.7}]
    import ball_track
    real = ball_track.propose_shots
    try:
        ball_track.propose_shots = lambda track, hoops: list(found)
        first = ball_stage.proposals_of([], {"frames": []})
        found.insert(0, {"frame": 120, "through_frame": 130, "end": "right", "made": None, "x": 0, "y": 0, "confidence": 0.3})
        second = ball_stage.proposals_of([], {"frames": []})
    finally:
        ball_track.propose_shots = real
    assert [p["id"] for p in first] == [300, 900]
    assert {p["frame"]: p["id"] for p in second} == {120: 120, 300: 300, 900: 900}
