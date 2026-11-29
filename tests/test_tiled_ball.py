"""Item 6: the tiled ball search on Colab (src/tiled_ball.py), with sahi replaced by a stand-in."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config            # noqa: E402
import tiled_ball        # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def found(name, box, score):
    return SimpleNamespace(category=SimpleNamespace(name=name), bbox=SimpleNamespace(to_xyxy=lambda: box),
                           score=SimpleNamespace(value=score))


def fake_slicer(predictions):
    calls = []

    def slicer(frame, model, **options):
        calls.append(options)
        return SimpleNamespace(object_prediction_list=predictions)
    return slicer, calls


def test_tiled_ball_boxes_are_added_and_other_kinds_ignored():
    slicer, calls = fake_slicer([found("Ball", [100, 100, 110, 110], 0.6), found("Player", [0, 0, 50, 150], 0.9),
                                 found("Hoop", [800, 50, 860, 100], 0.8), found("ball", [400, 300, 409, 309], 0.4)])
    tiler = tiled_ball.Tiler("detector_v3.pt", "cuda:0", 0.25, loader=lambda: "model", slicer=slicer)
    full = (np.array([[101, 101, 111, 111]], np.float32), np.array([0.3], np.float32))    # the same ball, less sure
    boxes, confs = tiler.add_balls(np.zeros((1080, 1920, 3), np.uint8), full)
    assert len(boxes) == 2                                          # the merged ball and the second one
    assert sorted(round(float(c), 2) for c in confs) == [0.4, 0.6]  # the surer copy of the overlapping ball kept
    assert calls[0]["slice_width"] == 640 and calls[0]["overlap_width_ratio"] == 0.2 and calls[0]["postprocess_type"] == "NMS"


def test_the_full_frame_ball_stays_when_the_tiles_find_none():
    slicer, _ = fake_slicer([found("Player", [0, 0, 50, 150], 0.9)])
    tiler = tiled_ball.Tiler("m.pt", "cpu", 0.25, loader=lambda: "model", slicer=slicer)
    full = (np.array([[5, 5, 15, 15]], np.float32), np.array([0.7], np.float32))
    boxes, confs = tiler.add_balls(np.zeros((10, 10, 3), np.uint8), full)
    assert boxes.tolist() == [[5, 5, 15, 15]] and confs.shape == (1,)


def test_the_comparison_is_written_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "data_dir", lambda video: tmp_path)
    slicer, _ = fake_slicer([found("Ball", [1, 1, 9, 9], 0.5)])
    tiler = tiled_ball.Tiler("m.pt", "cpu", 0.25, loader=lambda: "model", slicer=slicer)
    empty = (np.zeros((0, 4), np.float32), np.zeros(0, np.float32))
    some = (np.array([[1, 1, 9, 9]], np.float32), np.array([0.5], np.float32))
    for ball in (empty, empty, some, empty):
        tiler.add_balls(np.zeros((10, 10, 3), np.uint8), ball)
    line = tiled_ball.report("clips/g.mp4", tiler)
    assert line.startswith("Ball seen in 25% of frames without tiles, 100% with them")
    assert json.loads((tmp_path / "tiled_ball.json").read_text())["ball_seen_with_tiles"] == 100
    assert tiled_ball.report("clips/g.mp4", tiler) is None          # only the first time


def test_tiling_only_on_colab(monkeypatch):
    monkeypatch.delenv("HOOPS_ON_COLAB", raising=False)
    assert not tiled_ball.wanted()
    monkeypatch.setenv("HOOPS_ON_COLAB", "1")
    assert tiled_ball.wanted() is config.COLAB_TILED_BALL is True
    source = (ROOT / "src" / "detect_track.py").read_text(encoding="utf-8")
    assert "import sahi" not in source and "from sahi" not in source
    assert source.index("if config.on_colab() and config.COLAB_TILED_BALL:") < source.index("import tiled_ball")
    assert "sahi" not in (ROOT / "requirements.txt").read_text()                         # never on the laptop
    assert "sahi" in config.COLAB_PACKAGES
    assert config.COLAB_PACKAGES["sahi"] in (ROOT / "colab" / "process_games.ipynb").read_text()
