"""Item 6: the tiled ball search on Colab (src/tiled_ball.py), with the detector replaced by a stand-in."""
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


EMPTY = (np.zeros((0, 4), np.float32), np.zeros(0, np.float32))


def fake_finder(per_tile):
    """A stand-in for detect_track.Detector.balls: `per_tile(number, picture)` gives the (boxes, confs) of one tile.
    Remembers the pictures it was handed, one list per call."""
    calls = []

    def find(pictures):
        calls.append(pictures)
        return [per_tile(number, picture) for number, picture in enumerate(pictures)]
    return find, calls


def test_a_1080p_frame_is_cut_into_the_eight_tiles_sahi_cut():
    boxes = tiled_ball.tile_boxes(1920, 1080)
    assert boxes == [(0, 0, 640, 640), (512, 0, 1152, 640), (1024, 0, 1664, 640), (1280, 0, 1920, 640),
                     (0, 440, 640, 1080), (512, 440, 1152, 1080), (1024, 440, 1664, 1080), (1280, 440, 1920, 1080)]
    assert tiled_ball.tile_boxes(500, 300) == [(0, 0, 500, 300)]                # smaller than a tile: the picture itself
    assert all(x2 - x1 == 640 and y2 - y1 == 640 for x1, y1, x2, y2 in tiled_ball.tile_boxes(3840, 2160))


def test_tiled_ball_boxes_are_moved_to_the_frame_and_merged_with_the_full_frame_ones():
    # tile 1 starts at x=512: its ball at (10, 20) is at (522, 20) in the frame. Tile 4 (0, 440) finds another one.
    answers = {1: (np.array([[10, 20, 20, 30]], np.float32), np.array([0.6], np.float32)),
               4: (np.array([[400, 100, 409, 109]], np.float32), np.array([0.4], np.float32))}
    find, calls = fake_finder(lambda number, picture: answers.get(number, EMPTY))
    tiler = tiled_ball.Tiler(find)
    full = (np.array([[523, 21, 533, 31]], np.float32), np.array([0.3], np.float32))    # the same ball, less sure
    frame = np.zeros((1080, 1920, 3), np.uint8)
    (boxes, confs), = tiler.add_balls([frame], [full])
    assert len(calls) == 1 and len(calls[0]) == 9                   # the 8 tiles and the whole frame, in one go
    assert [picture.shape[:2] for picture in calls[0]] == [(640, 640)] * 8 + [(1080, 1920)]
    assert sorted(round(float(c), 2) for c in confs) == [0.4, 0.6]  # the surer copy of the overlapping ball kept
    assert sorted(boxes.tolist()) == [[400.0, 540.0, 409.0, 549.0], [522.0, 20.0, 532.0, 30.0]]


def test_the_tiles_see_the_frame_in_its_own_colours():
    # The sahi package took the frame for red-green-blue and turned it round, so the old tiles saw an orange ball
    # as a blue one. The tiles are now cut straight out of the frame.
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[..., 0], frame[..., 2] = 10, 200          # blue 10, red 200 (OpenCV's order)
    find, calls = fake_finder(lambda number, picture: EMPTY)
    tiled_ball.Tiler(find).add_balls([frame], [EMPTY])
    assert all(picture[0, 0].tolist() == [10, 0, 200] for picture in calls[0])


def test_a_ball_in_two_overlapping_tiles_is_one_ball():
    # x 512 to 640 is in tile 0 and tile 1: the whole ball in one, a part of it (cut by the tile edge) in the other.
    answers = {0: (np.array([[600, 100, 620, 120]], np.float32), np.array([0.7], np.float32)),
               1: (np.array([[90, 100, 108, 120]], np.float32), np.array([0.5], np.float32))}
    find, _ = fake_finder(lambda number, picture: answers.get(number, EMPTY))
    (boxes, confs), = tiled_ball.Tiler(find).balls([np.zeros((1080, 1920, 3), np.uint8)])
    assert boxes.tolist() == [[600.0, 100.0, 620.0, 120.0]] and [round(float(c), 2) for c in confs] == [0.7]


def test_the_full_frame_ball_stays_when_the_tiles_find_none():
    find, _ = fake_finder(lambda number, picture: EMPTY)
    tiler = tiled_ball.Tiler(find)
    full = (np.array([[5, 5, 15, 15]], np.float32), np.array([0.7], np.float32))
    (boxes, confs), = tiler.add_balls([np.zeros((10, 10, 3), np.uint8)], [full])
    assert boxes.tolist() == [[5, 5, 15, 15]] and confs.shape == (1,)


def test_every_frame_is_tiled_unless_a_skip_is_asked_for():
    assert config.COLAB_TILE_SKIP_CONF is None                      # quality first: no ball the tiles find is lost
    sure = (np.array([[5, 5, 15, 15]], np.float32), np.array([0.7], np.float32))
    unsure = (np.array([[5, 5, 15, 15]], np.float32), np.array([0.2], np.float32))
    frames = [np.zeros((1080, 1920, 3), np.uint8)] * 3
    find, calls = fake_finder(lambda number, picture: EMPTY)
    tiler = tiled_ball.Tiler(find)
    tiler.add_balls(frames, [sure, unsure, EMPTY])
    assert len(calls[0]) == 27 and tiler.comparison()["frames_tiled"] == 100       # all three frames, in one go
    find, calls = fake_finder(lambda number, picture: EMPTY)
    tiler = tiled_ball.Tiler(find, skip_conf=0.4)                   # the faster way, only when asked for
    merged = tiler.add_balls(frames, [sure, unsure, EMPTY])
    assert len(calls[0]) == 18 and tiler.comparison()["frames_tiled"] == 67        # the sure frame is left alone
    assert merged[0][0].tolist() == [[5, 5, 15, 15]]


def test_the_comparison_is_written_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "data_dir", lambda video: tmp_path)
    ball = (np.array([[1, 1, 9, 9]], np.float32), np.array([0.5], np.float32))
    find, _ = fake_finder(lambda number, picture: ball if number == 0 else EMPTY)
    tiler = tiled_ball.Tiler(find)
    for full in (EMPTY, EMPTY, ball, EMPTY):
        tiler.add_balls([np.zeros((10, 10, 3), np.uint8)], [full])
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
    assert source.index("if config.on_colab() and config.COLAB_TILED_BALL:") < source.index("import tiled_ball")
    # The sahi package is not used any more: the same model looks at the tiles, in batches.
    for name in ("src/detect_track.py", "src/tiled_ball.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "import sahi" not in text and "from sahi" not in text
    assert "sahi" not in (ROOT / "requirements.txt").read_text()
    assert "sahi" not in config.COLAB_PACKAGES
    assert "sahi" not in (ROOT / "colab" / "process_games.ipynb").read_text()
