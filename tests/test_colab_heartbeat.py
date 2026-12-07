"""The Colab heartbeat and what the dashboard makes of it (issue 5: the stall of 23 Nov).

On 23 Nov a game stalled at frame 3,000 of 100,809 in the teams stage and nothing was ever logged: the Colab
runtime had dropped, so no code was left to say so. Now the worker (colab_worker.py) writes a heartbeat into
status.json and worker.log every 30 seconds during every stage, and the dashboard (drive_link.colab_status) treats
a "running" status whose heartbeat is older than ten minutes as a game Colab stopped on, naming the stage and the
time. A stage that fails is written down with its error and traceback, and the dashboard says it plainly.

Everything here happens in temp folders: a pretend Drive folder, and for the pipeline test a pretend main.py.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import colab_worker    # noqa: E402
import config          # noqa: E402
import drive_link      # noqa: E402

STEM = "stalled_game"
MINUTE = 60
TEAMS_LINE = "Stage 3 of 6: teams - frame 3000 of 100809 (3%) | about 2 hours left"


def running_status(heartbeat_minutes_ago, **extra):
    """A status.json as the worker writes it while the teams stage runs, with a heartbeat this many minutes old."""
    moment = time.time() - heartbeat_minutes_ago * MINUTE
    words = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(moment))
    saved = {"state": "running", "started": "2026-11-23 09:00:00", "started_at": moment - 3600, "finished": None,
             "stages": {"detect": "done", "teams": "todo"}, "progress": TEAMS_LINE, "how_far": 3000 / 100809, "message": "",
             "stage": "teams", "frame": 3000, "frames": 100809, "heartbeat": words + " UTC", "heartbeat_at": moment,
             "updated": words, "updated_at": moment}
    saved.update(extra)
    return saved


def laptop_time(moment):
    return time.strftime("%H:%M", time.localtime(moment))


# ---------------------------------------------------------------- the dashboard's reading of status.json

def test_a_fresh_heartbeat_is_not_stale():
    reply = drive_link.colab_status(running_status(0.5), {}, True)
    assert reply["state"] == "running" and reply["stale"] is False
    assert reply["message"] == "Colab is working on it: step 3 of 6, sorting the players into teams."
    assert reply["words"] == "On Colab · 3% · sorting the players into teams"
    assert reply["heartbeat"] == laptop_time(time.time() - 30)


def test_nine_minutes_of_silence_is_still_fine():
    assert drive_link.colab_status(running_status(9), {}, True)["stale"] is False


def test_an_old_heartbeat_says_where_and_when_colab_stopped():
    saved = running_status(11)
    reply = drive_link.colab_status(saved, {}, True)
    when = laptop_time(saved["heartbeat_at"])
    assert reply["stale"] is True
    assert reply["message"] == (f"Colab seems to have stopped during sorting the players into teams at {when} "
                                "(frame 3,000 of 100,809) - open Colab and press Run all again (finished stages are kept).")
    assert reply["words"].endswith(f"no word since {when}")
    assert reply["progress"]["stage_words"] == "sorting the players into teams"


def test_the_workers_own_steps_are_named_as_they_are():
    saved = running_status(15, stage="copying the video in", frame=None, frames=None, progress="preparing", how_far=None)
    reply = drive_link.colab_status(saved, {}, True)
    assert reply["stale"] is True
    assert reply["message"].startswith("Colab seems to have stopped during copying the video in at ")
    assert "(frame" not in reply["message"]


def test_an_older_status_without_a_heartbeat_falls_back_to_updated():
    """A status.json from the worker before the heartbeat: "updated" and the progress line are all it has."""
    saved = running_status(12)
    for key in ("stage", "frame", "frames", "heartbeat", "heartbeat_at"):
        del saved[key]
    reply = drive_link.colab_status(saved, {}, True)
    assert reply["stale"] is True
    assert reply["message"].startswith(f"Colab seems to have stopped during sorting the players into teams at {laptop_time(saved['updated_at'])} - open Colab")
    fresh = dict(saved, updated_at=time.time(), updated=time.strftime("%Y-%m-%d %H:%M:%S"))
    assert drive_link.colab_status(fresh, {}, True)["stale"] is False


def test_a_logged_error_is_said_plainly():
    moment = time.time() - 5 * MINUTE
    saved = {"state": "failed", "started": "2026-11-23 09:00:00", "finished": "2026-11-23 10:40:00", "finished_at": moment,
             "stages": {"detect": "done"}, "progress": "", "how_far": None,
             "message": "Failed in the 'teams' stage: ValueError: a frame with no players",
             "error": {"stage": "teams", "error": "ValueError: a frame with no players",
                       "traceback": "Traceback (most recent call last):\n  File \"team_assigner.py\", line 9\nValueError: a frame with no players",
                       "when": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(moment))}}
    reply = drive_link.colab_status(saved, {}, True)
    assert reply["state"] == "failed" and reply["words"] == "Failed on Colab"
    assert reply["message"].startswith(f"Colab failed during sorting the players into teams at {laptop_time(moment)}: ValueError: a frame with no players. ")
    assert "Run all again" in reply["message"]
    assert reply["error"]["stage"] == "teams" and reply["error"]["traceback"].startswith("Traceback")


def test_a_failure_without_the_error_block_keeps_its_first_line():
    saved = {"state": "failed", "finished": "2026-11-23 10:40:00", "message": "main.py stopped with exit code 1. Its last lines:\nboom"}
    reply = drive_link.colab_status(saved, {}, True)
    assert reply["message"].startswith("main.py stopped with exit code 1. Open Colab and press Run all again")
    assert reply["error"] is None


def test_status_reads_the_heartbeat_from_the_drive_folder(tmp_path, monkeypatch):
    """Through drive_link.status: the file in outbox/<stem>/ is what the pages' words come from."""
    for name in ("clips", "data"):
        (tmp_path / name).mkdir()
    (tmp_path / "clips" / f"{STEM}.mp4").write_bytes(b"a few bytes")
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(drive_link.dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    drive = tmp_path / "drive"
    (drive / "outbox" / STEM).mkdir(parents=True)
    (drive / "inbox").mkdir()
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(drive))
    monkeypatch.setattr(drive_link, "_sending", {})
    saved = running_status(25)
    (drive / "outbox" / STEM / "status.json").write_text(json.dumps(saved), encoding="utf-8")
    reply = drive_link.status(STEM)
    assert reply["connected"] and reply["state"] == "running" and reply["stale"] is True
    assert "seems to have stopped during sorting the players into teams" in reply["message"]
    assert reply["heartbeat"] == laptop_time(saved["heartbeat_at"])
    assert reply["stages"] == saved["stages"]


# ---------------------------------------------------------------- the worker's side

@pytest.fixture
def drive(tmp_path):
    folder = tmp_path / "drive"
    for name in ("models", "inbox", "outbox"):
        (folder / name).mkdir(parents=True)
    return colab_worker.Drive(folder)


def read_status(drive):
    return json.loads((drive.outbox / STEM / "status.json").read_text(encoding="utf-8"))


def test_the_heartbeat_writes_stage_frame_and_utc_time(drive, capsys):
    status = {"state": "running", "progress": "preparing", "how_far": None}
    lines = ["Running the pipeline on clips/x.mp4", "", "=== Stage 3 of 6: teams (which team each player is on)",
             "  frame 3000 of 100809 (3%) | about 2 hours left"]
    before = time.time()
    colab_worker.heartbeat(drive, STEM, status, "starting main.py", lines, screen=False)
    saved = read_status(drive)
    assert saved["stage"] == "teams" and saved["frame"] == 3000 and saved["frames"] == 100809
    assert saved["heartbeat"].endswith(" UTC") and before - 1 <= saved["heartbeat_at"] <= time.time() + 1
    assert saved["progress"] == TEAMS_LINE and abs(saved["how_far"] - 3000 / 100809) < 1e-9
    log = drive.log_file.read_text(encoding="utf-8")
    assert "heartbeat: teams - frame 3000 of 100809 - " in log and " UTC" in log
    assert capsys.readouterr().out == ""            # screen=False: worker.log only


def test_the_heartbeat_before_main_py_names_the_workers_step(drive):
    status = {"state": "running", "progress": "preparing", "how_far": None}
    colab_worker.heartbeat(drive, STEM, status, "copying the video in", screen=False)
    saved = read_status(drive)
    assert saved["stage"] == "copying the video in" and saved["frame"] is None and saved["frames"] is None
    assert "heartbeat: copying the video in - " in drive.log_file.read_text(encoding="utf-8")


def test_heartbeats_keep_coming_while_main_py_is_silent(drive, tmp_path, monkeypatch):
    """A pretend main.py prints its stage line, then says nothing for a while: the heartbeat still ticks."""
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "main.py").write_text(
        "import sys, time\n"
        "print('=== Stage 3 of 6: teams (which team each player is on)', flush=True)\n"
        "print('  frame 3000 of 100809 (3%) | about 2 hours left', flush=True)\n"
        "time.sleep(2.6)\n"
        "print(\"    'teams' finished in 3 sec\", flush=True)\n", encoding="utf-8")
    (project / "data").mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", project)
    monkeypatch.setattr(config, "DATA_DIR", project / "data")      # the real data folder is left alone
    monkeypatch.setattr(colab_worker, "HEARTBEAT_SECONDS", 0.5)
    monkeypatch.setattr(colab_worker, "UPDATE_SECONDS", 10 ** 6)        # no outbox copies in this test
    status = {"state": "running", "progress": "preparing", "how_far": None}
    code, lines = colab_worker.run_pipeline(drive, STEM, "clips/x.mp4", status, no_videos=True)
    assert code == 0 and lines[-1].strip() == "'teams' finished in 3 sec"
    saved = read_status(drive)
    assert saved["stage"] == "teams" and saved["frame"] == 3000 and saved["frames"] == 100809
    log = drive.log_file.read_text(encoding="utf-8")
    assert log.count("heartbeat: teams - frame 3000 of 100809") >= 2
    assert "=== Stage 3 of 6: teams" in log                               # main.py's own lines are logged too


def test_failure_from_finds_the_stage_the_error_and_the_traceback():
    lines = ["Running the pipeline on clips/x.mp4", "=== Stage 1 of 6: detect (find and follow the players)",
             "    already done - skipped", "=== Stage 3 of 6: teams (which team each player is on)",
             "  frame 3000 of 100809 (3%)", "Traceback (most recent call last):",
             "  File \"src/main.py\", line 237, in run", "    run_stage(video, stage, resume=(status == \"half\"))",
             "  File \"src/team_assigner.py\", line 9, in run", "    raise ValueError(\"a frame with no players\")",
             "ValueError: a frame with no players"]
    stage, error, trace = colab_worker.failure_from(lines, 1)
    assert stage == "teams" and error == "ValueError: a frame with no players"
    assert trace.startswith("Traceback (most recent call last):") and trace.endswith("ValueError: a frame with no players")


def test_failure_from_without_a_traceback_keeps_the_last_lines():
    lines = ["=== Stage 4 of 6: jerseys (read the jersey numbers)", "  read 40 of 600 frames", "Killed"]
    stage, error, trace = colab_worker.failure_from(lines, -9)
    assert stage == "jerseys" and trace == ""
    assert error.startswith("main.py stopped with exit code -9. (Exit code -9 means the machine ran out of memory.)")
    assert error.endswith("Killed")
    assert colab_worker.failure_from(["Cannot find the video"], 1)[0] == "starting main.py"


def test_fail_writes_the_error_into_status_and_log(drive):
    status = {"state": "running", "progress": TEAMS_LINE, "how_far": 0.03, "stages": {"detect": "done"}}
    trace = "Traceback (most recent call last):\n  File \"x.py\", line 1\nValueError: a frame with no players"
    colab_worker.fail(drive, STEM, status, "teams", "ValueError: a frame with no players", trace)
    saved = read_status(drive)
    assert saved["state"] == "failed" and saved["finished"] and saved["progress"] == "" and saved["how_far"] is None
    assert saved["message"] == "Failed in the 'teams' stage: ValueError: a frame with no players"
    assert saved["error"]["stage"] == "teams" and saved["error"]["traceback"] == trace and saved["error"]["when"].endswith(" UTC")
    assert saved["stages"] == {"detect": "done"}                         # what was finished is still said
    log = drive.log_file.read_text(encoding="utf-8")
    assert f"--- {STEM}: failed in the 'teams' stage: ValueError: a frame with no players" in log and trace in log
    # And the dashboard reads it back in plain words.
    reply = drive_link.colab_status(saved, {}, True)
    assert reply["message"].startswith("Colab failed during sorting the players into teams at ")
    assert reply["error"]["traceback"] == trace


def test_frames_from_reads_both_kinds_of_count():
    assert colab_worker.frames_from("frame 3000 of 100809 (3%) | about 2 hours left") == (3000, 100809)
    assert colab_worker.frames_from("read 40 of 600 frames") == (40, 600)
    assert colab_worker.frames_from("200 of 900 frames (...)") == (200, 900)
    assert colab_worker.frames_from("already done") == (None, None)
    assert colab_worker.frames_from("") == (None, None)
