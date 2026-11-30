"""Measuring the court from the clicks when the camera shows one end only (court_fit.py)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import court_fit       # noqa: E402
import court_model     # noqa: E402

# A camera on the near sideline looking at the left half: court feet -> pixels (right is +x, down is nearer).
CAMERA = np.array([[22.0, 6.0, 150.0], [0.5, -14.0, 950.0], [0.0, -0.004, 1.0]])
TRUE = dict(length=78.0, width=46.0, lane=10, free_throw=19, three=19.75)      # a small church gym
CHOSEN = {"length_ft": 84, "width_ft": 50, "preset": "high_school"}


def clicks(names, true=TRUE, noise=0.0):
    model = court_model.landmarks(true["length"], true["width"], true["lane"], true["free_throw"], true["three"])
    rng = np.random.default_rng(3)
    marks = []
    for name in names:
        x, y = model[name]["court_ft"]
        px = CAMERA @ [x, y, 1.0]
        marks.append({"name": name, "view": 0, "px": [float(px[0] / px[2] + rng.normal(0, noise)),
                                                      float(px[1] / px[2] + rng.normal(0, noise))]})
    return marks


def setup(court=CHOSEN):
    return {"width": 1920, "height": 1080, "court": dict(court), "views": [{"frame": 0, "to_main": np.eye(3).tolist()}]}


LEFT = ["left_baseline_far_sideline", "left_baseline_near_sideline", "left_lane_far_baseline", "left_lane_near_baseline",
        "left_freethrow_far", "left_freethrow_near", "left_three_far_baseline", "left_three_near_baseline"]
HALF = ["halfcourt_far_sideline", "halfcourt_near_sideline", "centre_circle_far", "centre_circle_near"]


def test_one_end_and_the_half_court_line_measure_the_whole_court():
    found = court_fit.measure(setup(), clicks(LEFT + HALF, noise=0.4))
    court = found["court"]
    assert (court["length_ft"], court["width_ft"]) == (78, 46)
    assert (court["lane_ft"], court["free_throw_ft"], court["three_point_ft"]) == (10, 19, 19.75)
    assert list(found["assumed"]) == ["free_throw_ft"] and found["rms_ft"] < 0.3 < found["before_rms_ft"]
    assert "twice the distance from the baseline to the half-court line" in found["words"]


def test_one_end_without_the_half_court_line_keeps_the_length_and_says_so():
    found = court_fit.measure(setup(), clicks(LEFT))
    court = found["court"]
    assert court["length_ft"] == 84 and "length_ft" in found["assumed"] and "length_ft" not in found["measured"]
    assert court["width_ft"] == 46 and court["lane_ft"] == 10
    assert "Kept as chosen: length 84 ft (click two landmarks on the half-court line to measure it)" in found["words"]


def test_a_marking_nobody_clicked_is_never_guessed():
    names = [name for name in LEFT if "_three_" not in name] + HALF        # no three-point landmark
    found = court_fit.measure(setup(dict(CHOSEN, three_point_ft=21)), clicks(names))
    assert found["court"]["three_point_ft"] == 21 and "three_point_ft" in found["assumed"]
    assert found["court"]["lane_ft"] == 10 and (found["court"]["length_ft"], found["court"]["width_ft"]) == (78, 46)


def test_few_clicks_measure_the_size_but_not_the_markings():
    names = ["left_baseline_far_sideline", "left_baseline_near_sideline", "left_freethrow_far", "left_freethrow_near",
             "halfcourt_far_sideline", "halfcourt_near_sideline"]
    true = dict(TRUE, lane=12)
    found = court_fit.measure(setup(), clicks(names, true))
    assert found["measured"] == ["length_ft", "width_ft"]
    assert (found["court"]["length_ft"], found["court"]["width_ft"]) == (78, 46)
    assert "needs 8 clicks in all, there are 6" in found["assumed"]["lane_ft"]


def test_without_a_free_throw_landmark_there_is_no_ruler_for_the_length():
    names = [name for name in LEFT if "_freethrow_" not in name] + HALF
    found = court_fit.measure(setup(), clicks(names))
    assert found["court"]["length_ft"] == 84 and "ruler along the court" in found["assumed"]["length_ft"]
    assert found["court"]["width_ft"] == 46 and found["court"]["lane_ft"] == 10


def test_the_lane_is_the_ruler_across_when_nothing_else_is_clicked():
    names = [name for name in LEFT if "_three_" not in name] + HALF[:2]       # no three-point marks, no centre circle
    found = court_fit.measure(setup(), clicks(names, dict(TRUE, lane=12)))
    assert "ruler across the court" in found["assumed"]["lane_ft"]
    assert (found["court"]["length_ft"], found["court"]["width_ft"], found["court"]["lane_ft"]) == (78, 46, 12)


def test_both_ends_still_measure_as_before():
    right = [name.replace("left_", "right_") for name in LEFT]
    found = court_fit.measure(setup(), clicks(LEFT + right + HALF[:1]))
    assert (found["court"]["length_ft"], found["court"]["width_ft"], found["court"]["lane_ft"]) == (78, 46, 10)
    assert list(found["assumed"]) == ["free_throw_ft"] and "twice the distance" not in found["words"]


def test_too_few_clicks_at_either_end_is_a_plain_refusal():
    with pytest.raises(ValueError, match="at least 4 landmarks at one end"):
        court_fit.measure(setup(), clicks(LEFT[:3] + HALF))


def test_saving_takes_the_measured_court_only_when_the_clicks_clearly_say_so():
    import select_court_keypoints as page
    marks = clicks(LEFT + HALF)
    court, words = page.measure_for_save({"setup": setup(), "landmarks": marks})
    assert (court["length_ft"], court["width_ft"], court["lane_ft"]) == (78, 46, 10) and "Measured from your clicks" in words
    right_already = {"length_ft": 78, "width_ft": 46, "lane_ft": 10, "free_throw_ft": 19, "three_point_ft": 19.75}
    assert page.measure_for_save({"setup": setup(right_already), "landmarks": marks}) == (None, "")
    assert page.measure_for_save({"setup": setup(), "landmarks": marks[:3]}) == (None, "")      # too few clicks: as chosen
