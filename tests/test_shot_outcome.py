"""Item 9: made or missed from the ball track (src/shot_outcome.py). No model and no video are used."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config            # noqa: E402
import shot_outcome as so  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOOP = [900, 200, 960, 260]            # 60 wide; rim line at 209; rim zone 891..969 by 191..269


def arc(tail, start=1000):
    """A rising-then-falling shot: from the shooter's hands up to the top of the arc, down to the hoop, then `tail`."""
    rise = [(700 + 18 * i, 600 - 50 * i) for i in range(11)]          # up to (880, 100)
    fall = [(905, 150), (915, 180)]                                   # coming down, still above the zone
    points = [{"frame": start + 2 * i, "x": x, "y": y, "source": "detected"} for i, (x, y) in enumerate(rise + fall)]
    frame = points[-1]["frame"]
    for step, (x, y) in tail:
        frame += step
        points.append({"frame": frame, "x": x, "y": y, "source": "detected"})
    return points


def entry_of(points):
    return next(p["frame"] for p in points if so.inside(p, so.rim_zone(HOOP)))


def test_above_then_below_the_rim_inside_its_width_is_made():
    points = arc([(2, (928, 195)), (2, (930, 204)), (4, (931, 225)), (2, (931, 250))])
    found = so.judge(points, HOOP, entry_of(points))
    assert found["call"] == "made"


def test_the_arc_is_found_as_an_attempt():
    points = arc([(2, (928, 195)), (2, (930, 204)), (4, (931, 225))])
    found = so.attempts(points, lambda frame: {"right": HOOP})
    assert len(found) == 1 and found[0]["hoop"] == "right" and found[0]["frame"] == entry_of(points)
    flat = [{"frame": 2 * i, "x": 880 + 5 * i, "y": 230, "source": "detected"} for i in range(12)]   # a pass, no arc
    assert so.attempts(flat, lambda frame: {"right": HOOP}) == []


def test_a_sideways_exit_is_a_miss():
    points = arc([(2, (925, 195)), (2, (950, 200)), (2, (980, 205)), (2, (1010, 215))])
    found = so.judge(points, HOOP, entry_of(points))
    assert found["call"] == "missed" and "sideways" in found["why"]


def test_a_bounce_up_is_a_miss():
    points = arc([(2, (925, 195)), (2, (962, 207)), (2, (965, 185)), (2, (968, 150))])   # off the far rim, back up
    assert so.judge(points, HOOP, entry_of(points))["call"] == "missed"


def test_a_ball_lost_inside_the_zone_is_unsure():
    points = arc([(2, (928, 195))])                                    # then nothing: hidden by the net
    assert so.judge(points, HOOP, entry_of(points))["call"] == "unsure"
    later = arc([(2, (928, 195)), (40, (700, 500))])                   # seen again only long after, far away
    assert so.judge(later, HOOP, entry_of(later))["call"] == "unsure"


def test_filled_positions_never_decide():
    points = arc([(2, (928, 195)), (2, (930, 204)), (4, (931, 225)), (2, (931, 250))])
    for point in points[-2:]:
        point["source"] = "filled"                                    # the ball stage's guesses inside the net
    assert so.judge(points, HOOP, entry_of(points))["call"] == "unsure"


def test_the_proposals_get_the_call_and_the_net_model_calls_the_unsure_ones():
    points = arc([(2, (928, 195))])
    proposals = [{"id": 1, "frame": 1000, "through_frame": entry_of(points), "hoop": "right", "made": True, "confidence": 0.9}]
    so.call_proposals({"frames": points}, proposals, lambda frame: {"right": HOOP})
    assert proposals[0]["call"] == "unsure" and proposals[0]["made"] is None and proposals[0]["confidence"] == 0.3

    class Reader:
        def in_net(self, crops):
            assert len(crops) == 10
            return 0.8
    called = so.apply_net_model("clips/g.mp4", proposals, lambda frame: {"right": HOOP}, reader=Reader(),
                                crops_of=lambda video, box, frame: ["crop"] * 10)
    assert called == 1 and proposals[0]["call"] == "made" and proposals[0]["called_by"] == "net model"
    assert proposals[0]["call_confidence"] == 0.8


def test_without_a_net_model_unsure_stays_unsure(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    proposals = [{"call": "unsure", "through_frame": 5, "hoop": "right"}]
    assert so.apply_net_model("clips/g.mp4", proposals, lambda frame: {"right": HOOP}) == 0


def test_agreement_counts_the_coachs_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    game = tmp_path / "g"
    game.mkdir()
    (game / "shot_proposals.json").write_text(json.dumps({"fps": 30, "proposals": [
        {"id": 1, "frame": 300, "through_frame": 310, "hoop": "left", "made": True, "confidence": 0.8},
        {"id": 2, "frame": 900, "through_frame": 910, "hoop": "left", "made": False, "confidence": 0.8},
        {"id": 3, "frame": 1500, "through_frame": 1510, "hoop": "left", "made": True, "confidence": 0.8}]}))
    (game / "shots.json").write_text(json.dumps({"next_id": 3, "shots": [
        {"id": 1, "time_s": 10.0, "made": True, "source": "model"},       # accepted proposal 1, as called
        {"id": 2, "time_s": 30.2, "made": True, "source": "coach"}]}))    # the coach's own tag over proposal 2
    (game / "review.json").write_text(json.dumps({"accepted": [1], "suggestions": {
        "shot:1": {"action": "accepted", "shot_id": 1, "made": True, "model_said": True},
        "shot:3": {"action": "rejected"}}}))
    found = so.agreement(["g"])
    assert found["reviewed"] == 2 and found["agree"] == 1
    assert found["words"] == "made/miss agreement 50% on 2 reviewed shots"


def test_the_net_classifier_notebook_is_clean_and_leaves_out_unchecked_datasets():
    notebook = json.loads((ROOT / "colab" / "train_net_classifier.ipynb").read_text(encoding="utf-8"))
    assert all(cell.get("outputs", []) == [] for cell in notebook["cells"])
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert "yolov8n-cls.pt" in code and "PICTURE_SIZE = 96" in code and "MIN_OWN_SHOTS = 200" in code
    assert "roboflow.com" not in code                                  # nothing is downloaded from Universe
    text = "\n".join("".join(cell["source"]) for cell in notebook["cells"])
    assert "licences could not be read" in text and "—" not in text
