"""The top-down video is made in parts, so a Colab session that drops loses minutes of it, not all of it.

A run that is stopped keeps its finished parts (the worker copies them to Drive); the next run carries on after the
last one and the joined video has the same pictures as a video made in one go. Parts made from other data are not
used. Everything here happens in temp folders with a tiny video.
"""
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import tactical_view   # noqa: E402

FRAMES = 30
VIDEO = "clips/tiny.mp4"


@pytest.fixture
def game(tmp_path, monkeypatch):
    """A 30-frame video (brightness = 8 x frame number) and the least a render needs, with the drawing replaced by
    a plain grey picture of the frame's brightness."""
    source = tmp_path / "tiny.mp4"
    writer = subprocess.Popen([config.ffmpeg_path(), "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
                               "-s", "64x48", "-r", "24", "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p",
                               str(source)], stdin=subprocess.PIPE)
    for number in range(FRAMES):
        writer.stdin.write(np.full((48, 64), 8 * number, np.uint8).tobytes())
    writer.stdin.close()
    assert writer.wait() == 0
    data, out = tmp_path / "data", tmp_path / "out"
    data.mkdir(), out.mkdir()
    (data / "positions.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "data_dir", lambda video: data)
    monkeypatch.setattr(config, "output_dir", lambda video: out)
    monkeypatch.setattr(config, "require_video", lambda video: source)
    tracks = {"frames": [{"frame": number} for number in range(FRAMES)], "width": 64, "height": 48, "fps": 24, "stride": 1}
    monkeypatch.setattr(tactical_view, "load_tracks", lambda video: tracks)
    monkeypatch.setattr(tactical_view.court_mapper, "load_homographies", lambda video: {})
    monkeypatch.setattr(tactical_view, "load_team_colours", lambda video: ({}, []))
    monkeypatch.setattr(tactical_view, "load_numbers", lambda video: {})
    monkeypatch.setattr(tactical_view, "load_ball", lambda video: {})
    monkeypatch.setattr(tactical_view, "blank_diagram", lambda *args: None)
    monkeypatch.setattr(tactical_view, "VIDEO_WIDTH", 64)
    monkeypatch.setattr(tactical_view, "DIAGRAM_HEIGHT", 16)
    monkeypatch.setattr(tactical_view, "PART_FRAMES", 4)
    drawn = []

    def game_view(frame, size, record, *rest):
        drawn.append(record["frame"])
        return cv2.resize(frame, size)

    monkeypatch.setattr(tactical_view, "draw_game_view", game_view)
    monkeypatch.setattr(tactical_view, "draw_diagram", lambda *args: np.zeros((16, 64, 3), np.uint8))
    return {"data": data, "out": out, "drawn": drawn, "positions": {"court": {"length_ft": 94, "width_ft": 50}, "frames": []}}


def pictures(path):
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    found = []
    while True:
        ok, picture = capture.read()
        if not ok:
            break
        found.append(picture)
    capture.release()
    return found


def stop_at(monkeypatch, game, frame):
    """Make the render stop (as Ctrl+C or a dropped session would) when it reaches this frame."""
    drawn = game["drawn"]

    def game_view(picture, size, record, *rest):
        if record["frame"] == frame:
            raise KeyboardInterrupt
        drawn.append(record["frame"])
        return cv2.resize(picture, size)

    monkeypatch.setattr(tactical_view, "draw_game_view", game_view)


def test_a_stopped_video_carries_on_after_its_last_part_and_ends_the_same(game, monkeypatch):
    original = tactical_view.draw_game_view
    whole = tactical_view.render(VIDEO, game["positions"])
    in_one_go = pictures(whole)
    assert len(in_one_go) == FRAMES and not tactical_view.parts_dir(VIDEO).exists()      # parts tidied away
    whole.unlink()
    game["drawn"].clear()

    stop_at(monkeypatch, game, 10)
    with pytest.raises(SystemExit) as stopped:
        tactical_view.render(VIDEO, game["positions"])
    assert "8 frames of the video made so far are kept" in str(stopped.value)
    parts = tactical_view.parts_dir(VIDEO)
    assert sorted(path.name for path in parts.iterdir()) == ["part_0000.mp4", "part_0001.mp4", "parts.json"]
    assert not (game["out"] / "tactical.mp4").exists()

    game["drawn"].clear()
    monkeypatch.setattr(tactical_view, "draw_game_view", original)
    again = tactical_view.render(VIDEO, game["positions"])
    assert game["drawn"] == list(range(8, FRAMES))                   # frames 0-7 were not drawn again
    in_two_goes = pictures(again)
    assert len(in_two_goes) == FRAMES
    assert all(np.array_equal(a, b) for a, b in zip(in_one_go, in_two_goes))
    assert not parts.exists()


def test_parts_made_from_other_data_or_cut_short_are_not_used(game, monkeypatch):
    original = tactical_view.draw_game_view
    stop_at(monkeypatch, game, 10)
    with pytest.raises(SystemExit):
        tactical_view.render(VIDEO, game["positions"])
    # A part that did not reach Drive whole (the session dropped while it was copied): it and what follows go.
    part = tactical_view.parts_dir(VIDEO) / "part_0001.mp4"
    part.write_bytes(part.read_bytes()[:-10])
    monkeypatch.setattr(tactical_view, "draw_game_view", original)
    game["drawn"].clear()
    stop_at(monkeypatch, game, 10)
    with pytest.raises(SystemExit):
        tactical_view.render(VIDEO, game["positions"])
    assert game["drawn"] == list(range(4, 10))
    # The jersey numbers were read again since: nothing of the old video is kept.
    (game["data"] / "jerseys.json").write_text('{"tracks": {}}', encoding="utf-8")
    monkeypatch.setattr(tactical_view, "draw_game_view", original)
    game["drawn"].clear()
    tactical_view.render(VIDEO, game["positions"])
    assert game["drawn"] == list(range(FRAMES))
