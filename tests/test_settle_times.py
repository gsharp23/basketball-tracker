"""Results back from Colab keep their stage order: Google Drive gives each file the moment it synced it, so a
finished game could come back with tracks.json "newer" than court_frames.json and never read as finished."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import drive_link      # noqa: E402
import main            # noqa: E402
from test_colab_gate import STEM, mark_court, scratch   # noqa: E402,F401

VIDEO = f"clips/{STEM}.mp4"


def put(path, when):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"frames": [1], "complete": True}), encoding="utf-8")
    os.utime(path, (when, when))


def test_a_finished_game_reads_as_finished_whatever_order_drive_synced_it_in(scratch):
    data = config.DATA_DIR / STEM
    mark_court()
    for name in ("court_setup.json", "court_calibration.json"):
        os.utime(data / name, (900, 900))
    os.utime(config.CLIPS_DIR / f"{STEM}.mp4", (800, 800))
    put(data / "court_frames.json", 1000)
    put(data / "tracks.json", 1002)             # synced two seconds after the file made from it
    put(data / "teams.json", 1100)
    assert main.stage_status(VIDEO, "court") == "todo"
    moved = drive_link.settle_times(VIDEO, {"state": "done", "stages": {"detect": "done", "court": "done", "teams": "done"}})
    assert moved == ["court_frames.json"]
    assert main.stage_status(VIDEO, "court") == "done" and main.stage_status(VIDEO, "teams") == "done"


def test_court_clicks_changed_on_the_laptop_still_make_the_court_stage_stale(scratch):
    data = config.DATA_DIR / STEM
    mark_court()
    os.utime(config.CLIPS_DIR / f"{STEM}.mp4", (800, 800))
    put(data / "tracks.json", 1000)
    put(data / "court_frames.json", 1001)
    for name in ("court_setup.json", "court_calibration.json"):
        os.utime(data / name, (2000, 2000))     # the coach marked the court again after the send
    assert drive_link.settle_times(VIDEO, {"state": "done", "stages": {"detect": "done", "court": "done"}}) == []
    assert main.stage_status(VIDEO, "court") == "todo"


def test_a_stage_colab_did_not_finish_is_left_alone(scratch):
    data = config.DATA_DIR / STEM
    put(data / "teams.json", 1000)
    put(data / "tracks.json", 1002)
    assert drive_link.settle_times(VIDEO, {"state": "needs_court", "stages": {"detect": "done"}}) == []
