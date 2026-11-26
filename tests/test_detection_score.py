"""The per-game detection score (src/detection_score.py): mAP50, precision and recall from hand-built boxes.

Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_detection_score.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import detection_score as ds   # noqa: E402

CLASSES = ["Ball", "Referee", "Player", "Hoop"]


def box(cls, cx, cy, w=20, h=40, conf=None):
    out = {"cls": cls, "cx": cx, "cy": cy, "w": w, "h": h}
    if conf is not None:
        out["conf"] = conf
    return out


def test_iou_same_box_is_one_and_apart_is_zero():
    a = box("Player", 100, 100)
    assert ds.iou(a, dict(a)) == 1.0
    assert ds.iou(a, box("Player", 500, 500)) == 0.0


def test_iou_half_shift():
    # shifted by half the width: overlap 10x40=400, union 1200 -> 1/3
    assert abs(ds.iou(box("Player", 100, 100), box("Player", 110, 100)) - 1 / 3) < 1e-9


def test_perfect_match_scores_one():
    truth = [box("Player", 100, 100), box("Ball", 300, 50, 8, 8), box("Hoop", 600, 80, 30, 20)]
    predicted = [dict(b, conf=0.9) for b in truth]
    score = ds.score_frames([(predicted, truth)] * 3, CLASSES)
    assert score["map50"] == 1.0
    assert score["precision"] == 1.0 and score["recall"] == 1.0
    assert score["frames"] == 3
    assert score["per_class"]["Referee"]["ap50"] is None     # no confirmed referee: left out of the mean
    assert score["per_class"]["Player"]["tp"] == 3


def test_a_missed_box_lowers_recall_not_precision():
    truth = [box("Player", 100, 100), box("Player", 300, 100)]
    predicted = [box("Player", 100, 100, conf=0.9)]
    score = ds.score_frames([(predicted, truth)], CLASSES)
    player = score["per_class"]["Player"]
    assert player["precision"] == 1.0 and player["recall"] == 0.5
    assert player["ap50"] == 0.5 and player["fn"] == 1


def test_a_false_positive_lowers_precision():
    truth = [box("Player", 100, 100)]
    predicted = [box("Player", 100, 100, conf=0.9), box("Player", 700, 400, conf=0.3)]
    score = ds.score_frames([(predicted, truth)], CLASSES)
    player = score["per_class"]["Player"]
    assert player["precision"] == 0.5 and player["recall"] == 1.0
    # the false positive is the least confident, so the curve reaches recall 1 at precision 1 first
    assert player["ap50"] == 1.0


def test_a_confident_false_positive_costs_ap():
    truth = [box("Player", 100, 100)]
    predicted = [box("Player", 700, 400, conf=0.95), box("Player", 100, 100, conf=0.5)]
    assert ds.score_frames([(predicted, truth)], CLASSES)["per_class"]["Player"]["ap50"] == 0.5


def test_class_confusion_is_a_miss_and_a_false_positive():
    truth = [box("Referee", 100, 100)]
    predicted = [box("Player", 100, 100, conf=0.9)]
    score = ds.score_frames([(predicted, truth)], CLASSES)
    assert score["per_class"]["Referee"]["ap50"] == 0.0
    assert score["per_class"]["Player"]["fp"] == 1
    assert score["map50"] == 0.0
    assert score["precision"] == 0.0 and score["recall"] == 0.0


def test_one_box_matches_only_one_truth():
    truth = [box("Player", 100, 100)]
    predicted = [box("Player", 100, 100, conf=0.9), box("Player", 101, 100, conf=0.8)]
    player = ds.score_frames([(predicted, truth)], CLASSES)["per_class"]["Player"]
    assert player["tp"] == 1 and player["fp"] == 1


def test_no_boxes_at_all():
    score = ds.score_frames([([], [])], CLASSES)
    assert score["map50"] is None and score["precision"] is None and score["recall"] is None


def test_overall_map_is_the_mean_of_scored_classes():
    truth = [box("Player", 100, 100), box("Ball", 300, 50, 8, 8)]
    predicted = [box("Player", 100, 100, conf=0.9)]                # ball missed
    score = ds.score_frames([(predicted, truth)], CLASSES)
    assert score["per_class"]["Ball"]["ap50"] == 0.0
    assert score["map50"] == 0.5
