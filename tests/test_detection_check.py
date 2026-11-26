"""Check detections per game (src/detection_check.py): which pictures join the check, the copy of the model's boxes
kept before the coach's answer, the live and final score, and the flag the pipeline reads for step 4.
Everything is in temp folders. Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_detection_check.py
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config               # noqa: E402
import detection_check as dc  # noqa: E402
import training_data as td  # noqa: E402

STEM = "Crossroads-Christian_2026-11-17"


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv("HOOPS_TRAINING_DIR", str(tmp_path / "training"))
    monkeypatch.setattr(td, "detector_name", lambda: "detector_test.pt")
    monkeypatch.setattr(dc, "TARGET", 4)
    return tmp_path


def model_box(cls="Player", cx=100, conf=0.9):
    return {"cls": cls, "cx": cx, "cy": 200, "w": 30, "h": 80, "source": "model", "conf": conf}


def labels_with(count, game=STEM, status="unchecked", assisted=True):
    frames = {}
    for i in range(count):
        frame = (i + 1) * 100
        record = td.new_record(game, frame, (1280, 720))
        record["status"] = status
        if assisted:
            record["boxes"] = [model_box(), model_box("Ball", 400, 0.7)]
        frames[td.frame_key(game, frame)] = record
    return {"version": 3, "frames": frames}


def confirm(labels, frame, boxes, game=STEM):
    record = labels["frames"][td.frame_key(game, frame)]
    dc.before_answer(game, frame, record)
    record["boxes"] = [dict(b, source="coach", conf=None) for b in boxes]
    record["status"] = "checked"


def start(stem=STEM):
    check = dc.new_record(stem)
    check["target"] = dc.TARGET
    dc.write(stem, check)
    return check


def test_no_check_yet(folders):
    reply = dc.status(STEM, labels_with(3))
    assert reply["state"] == "none" and reply["confirmed"] == 0
    assert reply["editor_url"] == f"annotate.html?game={STEM}&check=1"


def test_refresh_takes_unchecked_model_boxed_pictures_up_to_the_target(folders):
    labels = labels_with(10)
    other = labels_with(3, game="game1")
    labels["frames"].update(other["frames"])
    start()
    check = dc.refresh(STEM, labels)
    assert len(check["frames"]) == 4
    assert all(f % 100 == 0 for f in check["frames"])
    assert set(check["model"]) == {str(f) for f in check["frames"]}
    assert check["frames"] == sorted(check["frames"])


def test_pictures_without_model_boxes_or_already_checked_do_not_join(folders):
    labels = labels_with(3, assisted=False)
    labels["frames"].update(labels_with(2, status="checked")["frames"])
    start()
    assert dc.refresh(STEM, labels)["frames"] == []


def test_pictures_needed_asks_for_the_shortfall(folders):
    labels = labels_with(1)
    check = start()
    check = dc.refresh(STEM, labels, check)
    assert dc.pictures_needed(STEM, labels, check) == 1 + 3      # one picture now, three short of 4


def test_model_boxes_are_kept_before_the_answer_and_the_score_compares_them(folders):
    labels = labels_with(4)
    start()
    dc.refresh(STEM, labels)
    # picture 100: the coach keeps the player and moves the ball far away (the model's ball was wrong)
    confirm(labels, 100, [model_box(), model_box("Ball", 900)])
    reply = dc.status(STEM, labels)
    assert reply["state"] == "checking" and reply["confirmed"] == 1 and not reply["final"]
    score = reply["score"]
    assert score["per_class"]["Player"]["ap50"] == 1.0
    assert score["per_class"]["Ball"]["ap50"] == 0.0
    assert score["map50"] == 0.5
    assert not (config.DATA_DIR / STEM / dc.FLAG).exists()


def test_all_confirmed_gives_the_final_score_and_the_pipeline_flag(folders):
    labels = labels_with(4)
    start()
    dc.refresh(STEM, labels)
    for frame in (100, 200, 300, 400):
        confirm(labels, frame, [model_box(), model_box("Ball", 400)])
    reply = dc.status(STEM, labels)
    assert reply["state"] == "done" and reply["final"]
    assert reply["score"]["map50"] == 1.0 and reply["score"]["precision"] == 1.0 and reply["score"]["recall"] == 1.0
    flag = json.loads((config.DATA_DIR / STEM / dc.FLAG).read_text())
    assert flag["pictures"] == 4 and flag["map50"] == 1.0 and flag["detector"] == "detector_test.pt"
    kept = dc.read(STEM)["score"]
    assert kept["confirmed"] == 4 and kept["frames"] == 4


def test_a_check_with_too_few_pictures_never_finishes(folders):
    labels = labels_with(2)
    start()
    dc.refresh(STEM, labels)
    for frame in (100, 200):
        confirm(labels, frame, [model_box(), model_box("Ball", 400)])
    reply = dc.status(STEM, labels)
    assert reply["state"] == "checking" and reply["confirmed"] == 2 and reply["needed"] == 2
    assert not (config.DATA_DIR / STEM / dc.FLAG).exists()


def test_before_answer_does_nothing_without_a_check_and_never_raises(folders):
    labels = labels_with(1)
    record = labels["frames"][td.frame_key(STEM, 100)]
    dc.before_answer(STEM, 100, record)
    assert dc.read(STEM) is None
    dc.before_answer(STEM, 100, None)


def test_before_answer_keeps_the_first_copy(folders):
    labels = labels_with(1)
    start()
    dc.refresh(STEM, labels)
    record = labels["frames"][td.frame_key(STEM, 100)]
    record["boxes"] = []                                  # the coach deleted everything and saves again
    dc.before_answer(STEM, 100, record)
    assert len(dc.read(STEM)["model"]["100"]) == 2


def test_spread_picks_evenly():
    assert dc.spread(list(range(10)), 5) == [0, 2, 4, 6, 8]
    assert dc.spread([1, 2], 5) == [1, 2]


def test_pipeline_step_four_goes_to_the_game_page():
    import pipeline
    assert pipeline.step_url("detections", STEM) == f"game.html?game={STEM}#detections"
