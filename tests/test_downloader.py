"""The download step (src/downloader.py): a game's video is fetched the moment the game is added.

Three sources, in order: the file is already in the clips folder ("Uploaded" at once); a download command set in
Settings is run in the background and its "NN%" lines become the progress; neither, and the game waits. The state
lives in data/<stem>/download.json so it survives a restart. Everything happens in a temp folder (the pretend laptop
of test_colab_gate). Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import scratch   # noqa: E402,F401  (the fixture comes along with the import)

import config          # noqa: E402
import dash_common     # noqa: E402
import downloader      # noqa: E402
import library         # noqa: E402

# A pretend download, a Python program so it runs on Linux and Windows alike: prints percentages, writes the
# file, exits 0. Arguments: --opponent X --date Y --dest Z
FAKE_SCRIPT = """import sys, time
dest = sys.argv[sys.argv.index("--dest") + 1]
print("Content-Length: 4000000", flush=True)
print("starting 0%", flush=True)
time.sleep(0.2)
print("halfway 50%", flush=True)
time.sleep(0.2)
with open(dest, "w", encoding="utf-8") as f:
    f.write("not really a video")
print("done 100%", flush=True)
"""


def set_script(tmp_path, text=FAKE_SCRIPT, name="fake_download.py"):
    """Set the download command to run `text` (a Python program) with this very Python."""
    script = tmp_path / name
    script.write_text(text, encoding="utf-8")
    dash_common.save_settings({"download_script": f'"{sys.executable}" "{script}"'})
    return script


def wait_for(stem, state, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        item = downloader.status(stem)
        if item["state"] == state:
            return item
        time.sleep(0.05)
    return downloader.status(stem)


@pytest.fixture
def quiet_jobs(monkeypatch):
    monkeypatch.setattr(downloader, "_jobs", {})


# ---------------------------------------------------------------- the name of the file

@pytest.mark.parametrize("opponent, date, stem", [
    ("Opponent A", "2026-11-17", "Opponent-A_2026-11-17"),
    ("  Opponent   B ", "2026-11-20", "Opponent-B_2026-11-20"),
    ("St Sample's Prep", "2025-12-02", "St-Sample's-Prep_2025-12-02"),
    ("Maple-Test", "2026-02-20", "Maple-Test_2026-02-20"),
])
def test_the_expected_name_reads_back_as_the_same_opponent_and_date(opponent, date, stem):
    assert downloader.expected_stem(opponent, date) == stem
    guess = library.guess_from_name(stem)
    assert guess["date"] == date and guess["opponent"] == " ".join(opponent.replace("-", " ").split())


def test_the_command_gets_the_game_filled_in():
    words = downloader.command_for("python3 /x/get.py --who {opponent} --when {date} --to {dest}", "Opponent B", "2026-11-20", Path("/c/a b.mp4"), "s")
    # {dest} is the path as this computer writes it (Windows: \c\a b.mp4)
    assert words == ["python3", "/x/get.py", "--who", "Opponent B", "--when", "2026-11-20", "--to", str(Path("/c/a b.mp4"))]
    plain = downloader.command_for("/x/get.sh", "Opponent B", "2026-11-20", Path("/c/a.mp4"), "s")
    assert plain == ["/x/get.sh", "--opponent", "Opponent B", "--date", "2026-11-20", "--dest", str(Path("/c/a.mp4"))]


# ---------------------------------------------------------------- source 1: the file is already there

def test_a_video_already_in_the_clips_folder_is_uploaded_at_once(scratch, quiet_jobs):
    item = downloader.start("gate_game", "Gate", "2026-11-17")
    assert item["state"] == "done" and item["words"] == "Uploaded" and item["percent"] == 100
    assert item["size_words"] and "Video in" in item["message"]
    saved = json.loads((config.DATA_DIR / "gate_game" / "download.json").read_text())
    assert saved["state"] == "done" and saved["finished"]
    # A nightly video nobody asked about has no record and is still "done" when asked by name.
    (config.CLIPS_DIR / "Dropped_2026-11-18.mp4").write_bytes(b"x" * 10)
    assert downloader.status("Dropped_2026-11-18")["state"] == "done"
    assert "Dropped_2026-11-18" not in downloader.all_status()


# ---------------------------------------------------------------- source 3: nothing to fetch it with

def test_without_a_command_the_game_waits_and_says_why(scratch, quiet_jobs):
    item = downloader.start("Opponent-B_2026-11-20", "Opponent B", "2026-11-20")
    assert item["state"] == "waiting" and item["words"] == "Waiting" and not item["script_set"]
    assert "no download command" in item["message"]
    assert downloader.all_status()["Opponent-B_2026-11-20"]["state"] == "waiting"
    assert not downloader.any_active()
    # The nightly download drops the file: the next look says Uploaded, record and all.
    (config.CLIPS_DIR / "Opponent-B_2026-11-20.mp4").write_bytes(b"x" * 2000)
    item = downloader.status("Opponent-B_2026-11-20")
    assert item["state"] == "done" and item["bytes"] == 2000
    assert json.loads((config.DATA_DIR / "Opponent-B_2026-11-20" / "download.json").read_text())["state"] == "done"


# ---------------------------------------------------------------- source 2: the command

def test_the_command_runs_in_the_background_with_progress(scratch, quiet_jobs, tmp_path):
    set_script(tmp_path)
    stem = "Opponent-B_2026-11-20"
    item = downloader.start(stem, "Opponent B", "2026-11-20")
    assert item["state"] in ("queued", "downloading") and item["active"]
    seen = set()
    end = time.time() + 10
    while time.time() < end:
        item = downloader.status(stem)
        seen.add((item["state"], item["percent"]))
        if item["state"] == "done":
            break
        time.sleep(0.05)
    assert item["state"] == "done", item
    assert item["bytes"] == len(b"not really a video") and item["video"] == f"clips/2026-2027/{stem}.mp4"
    assert any(state == "downloading" for state, _ in seen), seen
    saved = json.loads((config.DATA_DIR / stem / "download.json").read_text())
    assert saved["total"] == 4000000 and "--dest" in saved["command"] and saved["finished"]


def test_a_command_that_leaves_no_file_is_a_failure_in_plain_words(scratch, quiet_jobs, tmp_path):
    set_script(tmp_path, "print('cloud said no')\nraise SystemExit(3)\n", "bad.py")
    stem = "Lost-Game_2026-11-21"
    downloader.start(stem, "Lost Game", "2026-11-21")
    item = wait_for(stem, "failed")
    assert item["state"] == "failed" and item["words"] == "Download failed"
    assert "code 3" in item["message"] and "cloud said no" in item["message"]
    # "Try again" starts it afresh.
    set_script(tmp_path)
    downloader.start(stem)
    assert wait_for(stem, "done")["state"] == "done"


def test_a_command_that_cannot_start_is_a_failure_too(scratch, quiet_jobs):
    dash_common.save_settings({"download_script": "/no/such/program.sh"})
    stem = "Nowhere_2026-11-22"
    downloader.start(stem, "Nowhere", "2026-11-22")
    item = wait_for(stem, "failed")
    assert item["state"] == "failed" and "could not be started" in item["message"]


# ---------------------------------------------------------------- the fixture gets the video

def test_a_finished_download_links_the_scheduled_game(scratch, quiet_jobs, tmp_path):
    season_id = library.current_season_id()
    fixture = library.add_fixture(season_id, {"date": "2026-11-20", "opponent": "Opponent B", "home": True, "squad": "black"})
    assert fixture["stem"] is None
    set_script(tmp_path)
    stem = downloader.expected_stem("Opponent B", "2026-11-20")
    downloader.start(stem, "Opponent B", "2026-11-20", season_id, fixture["id"])
    assert wait_for(stem, "done")["state"] == "done"
    season = library.load_seasons()["seasons"][season_id]
    assert season["schedule"][0]["stem"] == stem
    info = library.game_info(stem)
    assert info["opponent"] == "Opponent B" and info["date"] == "2026-11-20" and info["home"] is True
    assert info["season_id"] == season_id and info["squad"] == "black"


# ---------------------------------------------------------------- after a restart

def test_an_interrupted_download_is_said_and_taken_up_again(scratch, quiet_jobs, tmp_path):
    stem = "Cut-Short_2026-11-23"
    folder = config.DATA_DIR / stem
    folder.mkdir(parents=True)
    (folder / "download.json").write_text(json.dumps({"stem": stem, "opponent": "Cut Short", "date": "2026-11-23", "state": "downloading",
                                                      "percent": 40, "bytes": 0, "total": None, "error": None, "started": "x", "finished": None}))
    item = downloader.status(stem)          # the thread that was writing it is gone with the old dashboard
    assert item["state"] == "failed" and "interrupted" in item["message"]
    set_script(tmp_path)
    downloader.resume()
    assert wait_for(stem, "done")["state"] == "done"


def test_a_waiting_game_starts_once_a_command_is_set(scratch, quiet_jobs, tmp_path):
    stem = "Later_2026-11-24"
    assert downloader.start(stem, "Later", "2026-11-24")["state"] == "waiting"
    set_script(tmp_path)
    assert stem in downloader.sweep()
    assert wait_for(stem, "done")["state"] == "done"


def test_a_pending_record_goes_when_its_fixture_got_another_video(scratch, quiet_jobs):
    season_id = library.current_season_id()
    fixture = library.add_fixture(season_id, {"date": "2026-11-20", "opponent": "Opponent B"})
    stem = downloader.expected_stem("Opponent B", "2026-11-20")
    downloader.start(stem, "Opponent B", "2026-11-20", season_id, fixture["id"])
    assert (config.DATA_DIR / stem / "download.json").is_file()
    # The coach added the game from a video with another name (gate_game): the fixture takes that one.
    library.update_fixture(season_id, fixture["id"], {"stem": "gate_game"})
    assert stem in downloader.sweep()
    assert not (config.DATA_DIR / stem).exists()


def test_a_download_lands_in_the_seasons_folder(scratch, quiet_jobs, tmp_path):
    """A game of December 2026 is fetched into <videos>/2026-2027, a game of January 2026 into <videos>/2025-2026,
    and a name without a date into the videos folder itself. The folder is made when it is not there yet."""
    assert downloader.season_folder_name("2026-12-08") == "2026-2027"
    assert downloader.season_folder_name("2027-02-02") == "2026-2027"
    assert downloader.season_folder_name("2026-01-13") == "2025-2026"
    assert downloader.season_folder_name("not a date") == ""
    assert downloader.destination("Opponent-A_2026-12-08") == config.CLIPS_DIR / "2026-2027" / "Opponent-A_2026-12-08.mp4"
    assert downloader.destination("game1", "2026-01-13") == config.CLIPS_DIR / "2025-2026" / "game1.mp4"
    assert downloader.destination("game1") == config.CLIPS_DIR / "game1.mp4"
    set_script(tmp_path)
    stem = downloader.expected_stem("Opponent C", "2026-12-12")
    downloader.start(stem, "Opponent C", "2026-12-12")
    item = wait_for(stem, "done")
    assert item["state"] == "done"
    assert (config.CLIPS_DIR / "2026-2027" / f"{stem}.mp4").is_file()
    assert library.video_of(stem) == f"clips/2026-2027/{stem}.mp4"
