"""The Colab worker's copies to and from Google Drive (9 Dec: a game that finished on Colab never reached Drive).

On 9 Dec the worker spent 40+ minutes copying tens of thousands of small jersey pictures to Drive. The heartbeat and
the result files waited for that copy, so the dashboard said "Colab stopped" and the session ended before the last
results were sent. The next session was silent for an hour while it brought the pictures back. Now: files are copied
several at a time, the heartbeat has a thread of its own (also while files are copied in and out), the result files
go to Drive before the pictures, and a long copy says how far it is.

Everything here happens in temp folders.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import colab_worker    # noqa: E402
import config          # noqa: E402

STEM = "game"


def fill(folder, names, text="x"):
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + name, encoding="utf-8")


def files(folder):
    return {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
            for path in folder.rglob("*") if path.is_file()}


def test_a_folder_copied_several_files_at_a_time_is_the_same_folder(tmp_path):
    names = [f"digits/{n}.jpg" for n in range(300)] + ["digits/digits.csv", "faces/a.jpg"]
    fill(tmp_path / "from", names)
    told = []
    count = colab_worker.copy_tree(tmp_path / "from", tmp_path / "to", tell=lambda done, total: told.append((done, total)))
    assert count == 302 and files(tmp_path / "to") == files(tmp_path / "from")
    assert told == []                                    # a small folder says nothing


def test_a_long_copy_says_how_far_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(colab_worker, "TELL_EVERY", 100)
    fill(tmp_path / "from", [f"{n}.jpg" for n in range(250)])
    told = []
    colab_worker.copy_tree(tmp_path / "from", tmp_path / "to", tell=lambda done, total: told.append((done, total)))
    assert told == [(100, 250), (200, 250)]


def test_mirror_still_deletes_what_is_gone_but_not_what_was_left_out(tmp_path):
    fill(tmp_path / "from", ["digits/new.jpg", "faces/a.jpg"])
    fill(tmp_path / "to", ["digits/old.jpg", "faces/gone.jpg"])
    colab_worker.copy_tree(tmp_path / "from", tmp_path / "to", mirror=True, leave_out="digits")
    assert sorted(files(tmp_path / "to")) == ["digits/old.jpg", "faces/a.jpg"]       # digits untouched both ways
    colab_worker.copy_tree(tmp_path / "from", tmp_path / "to", mirror=True)
    assert sorted(files(tmp_path / "to")) == ["digits/new.jpg", "faces/a.jpg"]


def worker_folders(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", project)
    for name in ("CLIPS_DIR", "MODELS_DIR", "DATA_DIR", "OUTPUTS_DIR", "CROPS_DIR"):
        monkeypatch.setattr(config, name, project / name.split("_")[0].lower())
    (tmp_path / "drive").mkdir()
    drive = colab_worker.Drive(tmp_path / "drive")
    drive.make_folders()
    return drive


def test_the_result_files_go_out_without_the_jersey_pictures_and_the_last_copy_brings_them(tmp_path, monkeypatch):
    drive = worker_folders(tmp_path, monkeypatch)
    local = f"clips/{STEM}.mp4"
    fill(config.data_dir(local), ["stats.json", "jerseys.json"])
    fill(config.crops_dir(local), ["digits/1.jpg", "digits/digits.csv", "7_100.jpg"])
    outbox = drive.outbox / STEM
    colab_worker.send_out(drive, STEM, local, no_videos=False, pictures=False)
    assert sorted(files(outbox / "data")) == ["jerseys.json", "stats.json"]
    assert sorted(files(outbox / "crops")) == ["7_100.jpg"]
    colab_worker.send_out(drive, STEM, local, no_videos=False)
    assert files(outbox / "crops") == files(config.crops_dir(local))


def test_the_picture_sender_sends_the_jersey_pictures_on_the_side(tmp_path, monkeypatch):
    drive = worker_folders(tmp_path, monkeypatch)
    local = f"clips/{STEM}.mp4"
    fill(config.crops_dir(local), ["digits/1.jpg", "digits/digits.csv"])
    sender = colab_worker.PictureSender(drive, STEM, local)
    sender.start()
    sender.wait()
    assert files(drive.outbox / STEM / "crops" / "digits") == files(config.crops_dir(local) / "digits")


def test_the_heartbeat_goes_on_while_files_are_copied(tmp_path, monkeypatch):
    drive = worker_folders(tmp_path, monkeypatch)
    status = {"state": "running", "started": "2026-12-09 21:56:53"}
    pulse = colab_worker.Pulse(drive, STEM, status, seconds=0.1)
    pulse.beat("copying the video in")
    first = json.loads((drive.outbox / STEM / "status.json").read_text(encoding="utf-8"))["heartbeat_at"]
    with pulse:
        time.sleep(0.6)                 # a slow copy: nothing else in the worker runs meanwhile
    saved = json.loads((drive.outbox / STEM / "status.json").read_text(encoding="utf-8"))
    assert saved["stage"] == "copying the video in" and saved["heartbeat_at"] > first
    assert drive.log_file.read_text(encoding="utf-8").count("heartbeat: copying the video in") >= 3


def test_a_game_carried_on_brings_the_old_results_in_and_sends_the_new_ones_out(tmp_path, monkeypatch):
    """The whole of process_game with a pretend main.py: the earlier session's files come in (the pictures too, and
    the worker says so), the heartbeat names each step, and the outbox ends with everything."""
    drive = worker_folders(tmp_path, monkeypatch)
    (config.PROJECT_ROOT / "src").mkdir()
    (config.PROJECT_ROOT / "src" / "main.py").write_text(
        "import pathlib, sys\n"
        f"data = pathlib.Path(r'{config.PROJECT_ROOT}') / 'data' / '{STEM}'\n"
        "assert (data / 'tracks.json').exists()\n"
        "(data / 'stats.json').write_text('new')\n"
        "print('=== Stage 7 of 7: stats (the box score)', flush=True)\n", encoding="utf-8")
    video = drive.inbox / f"{STEM}.mp4"
    video.write_bytes(b"video")
    outbox = drive.outbox / STEM
    fill(outbox / "data", ["tracks.json"])
    fill(outbox / "crops", ["digits/1.jpg", "digits/digits.csv"])
    monkeypatch.setattr(colab_worker, "stages_done", lambda local: {stage: "done" for stage in colab_worker.main.STAGES})
    monkeypatch.setattr(colab_worker.court_mapper, "setup_missing", lambda local: False)
    assert colab_worker.process_game(drive, video, no_videos=False) == "done"
    assert sorted(files(outbox / "data")) == ["stats.json", "tracks.json"]
    assert sorted(files(outbox / "crops")) == ["digits/1.jpg", "digits/digits.csv"]      # brought in, so not deleted
    saved = json.loads((outbox / "status.json").read_text(encoding="utf-8"))
    assert saved["state"] == "done" and saved["message"] == "Every stage is done."
    log = drive.log_file.read_text(encoding="utf-8")
    for words in ("Bringing back the earlier results: crops/ ...", "crops/: 2 files, done.",
                  "heartbeat: copying the video in", "heartbeat: copying the results out",
                  "The result files are in the outbox. Sending the jersey pictures..."):
        assert words in log


def test_the_notebook_waits_for_drive_before_it_lets_the_machine_go():
    """10 Dec: a game said "Every stage is done" and its results never reached Drive: the machine was released
    while Colab's upload line to Drive was still 25 minutes long."""
    notebook = json.loads((Path(__file__).resolve().parent.parent / "colab" / "process_games.ipynb").read_text(encoding="utf-8"))
    cell = next("".join(cell["source"]) for cell in notebook["cells"] if "runtime.unassign()" in "".join(cell["source"]))
    assert "drive.flush_and_unmount()" in cell
    assert cell.index("drive.flush_and_unmount()") < cell.index("runtime.unassign()")
    assert "if DRIVE_DONE:" in cell                      # no release when the upload could not be checked


def test_the_jersey_pictures_wait_until_the_numbers_are_read():
    assert colab_worker.AFTER_JERSEYS == ["tactical", "stats"]
