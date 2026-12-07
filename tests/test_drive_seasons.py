"""The Drive folder by season: "<season id> season/" folders, and where games, results, datasets and models go.

    <Drive folder>/inbox outbox models training          the old top level (still read, and still used for work in it)
    <Drive folder>/2026-27 season/{inbox,outbox,models,training,decks}

Everything happens in temp folders (no real game, model or Drive folder is touched).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import datetime
import json
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import api_models      # noqa: E402
import colab_worker    # noqa: E402
import config          # noqa: E402
import dash_common     # noqa: E402
import drive_layout    # noqa: E402
import drive_link      # noqa: E402
import library         # noqa: E402

OLD, NEW = "2025-26", "2026-27"
CURRENT_GAME, OLD_GAME, LOOSE_GAME = "game_now", "game_then", "game_loose"


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A pretend laptop: three games (one per season, one in none), the player model, an empty Drive folder. Returns the Drive folder."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    for stem in (CURRENT_GAME, OLD_GAME, LOOSE_GAME):
        (tmp_path / "clips" / f"{stem}.mp4").write_bytes(b"a few bytes of video " + stem.encode())
    (tmp_path / "models" / "player_detector.pt").write_bytes(b"the player finder")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "PLAYER_MODEL", tmp_path / "models" / "player_detector.pt")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    monkeypatch.setattr(library, "today", lambda: datetime.date(2026, 11, 26))     # so the first season is 2026-27
    library.load_seasons()
    library.create_season(OLD, start="2025-11-01")
    library.assign_game(CURRENT_GAME, season_id=NEW)
    library.assign_game(OLD_GAME, season_id=OLD)
    drive = tmp_path / "drive"
    drive.mkdir()
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(drive))
    monkeypatch.setattr(drive_link, "_sending", {})
    return drive


def court_done(stem):
    folder = config.DATA_DIR / stem
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "court_setup.json").write_text(json.dumps({"court": {"length": 84, "width": 50}, "views": []}), encoding="utf-8")
    (folder / "court_calibration.json").write_text(json.dumps({"landmarks": []}), encoding="utf-8")


def worker_knows_seasons(drive, key="process"):
    drive_layout.mark_layout(drive, key)


def names(folder):
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


# ---------------------------------------------------------------- the names

def test_the_folder_is_named_from_the_season_id_and_made_with_its_subfolders(tmp_path):
    assert drive_layout.folder_name("2026-27") == "2026-27 season"
    assert drive_layout.folder_name("a/b: c") == "a-b- c season"
    with pytest.raises(ValueError):
        drive_layout.folder_name("  ")
    path = drive_layout.season_dir(tmp_path, "2026-27")
    assert not path.exists()                                     # looking does not make anything
    drive_layout.season_dir(tmp_path, "2026-27", create=True)
    assert names(path) == sorted(drive_layout.SUBFOLDERS) == ["decks", "inbox", "models", "outbox", "training"]
    (tmp_path / "inbox").mkdir()
    (tmp_path / "somebody else").mkdir()
    assert drive_layout.season_dirs(tmp_path) == [path]          # only "<x> season" folders
    assert drive_layout.all_roots(tmp_path) == [tmp_path, path]
    assert drive_layout.season_dirs(tmp_path / "gone") == []


def test_layout_marker_and_routing_modes(tmp_path):
    assert drive_layout.read_layout(tmp_path) == {}
    assert not drive_layout.routing_on(tmp_path, "process")                 # auto: wait for the notebook
    assert drive_layout.routing_on(tmp_path, "process", "on") and not drive_layout.routing_on(tmp_path, "process", "off")
    drive_layout.mark_layout(tmp_path, "process")
    assert drive_layout.routing_on(tmp_path, "process") and not drive_layout.routing_on(tmp_path, "train")
    assert not drive_layout.routing_on(tmp_path, "process", "off")
    drive_layout.mark_layout(tmp_path, "train")
    assert set(drive_layout.read_layout(tmp_path)) == {"process", "train"}
    (tmp_path / "layout.json").write_text("not json", encoding="utf-8")
    assert drive_layout.read_layout(tmp_path) == {}


def test_drive_season_dir_is_the_one_helper(scratch):
    path = drive_link.drive_season_dir(OLD)
    assert path == scratch / "2025-26 season" and names(path) == sorted(drive_layout.SUBFOLDERS)
    assert drive_link.drive_season_dir(NEW, create=False) == scratch / "2026-27 season"
    assert not (scratch / "2026-27 season").exists()
    assert drive_link.drive_season_dir("") is None


def test_every_season_gets_its_folder_and_a_new_one_gets_it_on_the_next_look(scratch):
    assert sorted(drive_link.ensure_season_folders()) == ["2025-26 season", "2026-27 season"]
    assert drive_link.ensure_season_folders() == []                          # nothing left to make
    library.create_season("2027-28", start="2027-11-01")
    assert drive_link.poll_once() == []                                      # the watcher's look makes it
    assert (scratch / "2027-28 season" / "inbox").is_dir()
    assert names(scratch) == ["2025-26 season", "2026-27 season", "2027-28 season"]    # nothing else was made or moved


# ---------------------------------------------------------------- sending a game

def test_a_game_goes_into_its_seasons_inbox_once_the_notebook_knows_season_folders(scratch):
    worker_knows_seasons(scratch)
    court_done(OLD_GAME)
    reply = drive_link.send_game(OLD_GAME, background=False)
    season = scratch / "2025-26 season"
    assert names(season / "inbox") == [OLD_GAME, f"{OLD_GAME}.mp4"]          # the video and its court files
    assert not (scratch / "inbox").exists() or names(scratch / "inbox") == []
    assert reply["folder"] == "2025-26 season" and '"2025-26 season" folder' in reply["message"]
    # the player model is shared: it went to the top level, not into the season
    assert (scratch / "models" / "player_detector.pt").is_file() and not (season / "models" / "player_detector.pt").exists()
    # the status finds it there
    state = drive_link.status(OLD_GAME)
    assert state["state"] == "waiting" and state["in_inbox"]
    # and a second game of the other season goes to its own folder, without the model again
    drive_link.send_game(CURRENT_GAME, background=False, anyway=True)
    assert f"{CURRENT_GAME}.mp4" in names(scratch / "2026-27 season" / "inbox")
    assert names(scratch / "models") == ["player_detector.pt"]


def test_the_old_layout_is_kept_until_the_notebook_says_it_reads_season_folders(scratch):
    drive_link.send_game(CURRENT_GAME, background=False, anyway=True)
    assert names(scratch / "inbox") == [f"{CURRENT_GAME}.mp4"]               # auto without layout.json: legacy
    assert drive_layout.season_dirs(scratch) == []                           # no season folder was made either


def test_the_setting_forces_season_folders_on_or_off(scratch):
    dash_common.save_settings({"drive_season_folders": "on"})
    drive_link.send_game(CURRENT_GAME, background=False, anyway=True)
    assert f"{CURRENT_GAME}.mp4" in names(scratch / "2026-27 season" / "inbox")
    worker_knows_seasons(scratch)
    dash_common.save_settings({"drive_season_folders": "off"})
    drive_link.send_game(OLD_GAME, background=False, anyway=True)
    assert f"{OLD_GAME}.mp4" in names(scratch / "inbox")
    with pytest.raises(ValueError):
        dash_common.save_settings({"drive_season_folders": "sometimes"})


def test_a_game_without_a_season_stays_at_the_top_level(scratch):
    worker_knows_seasons(scratch)
    drive_link.send_game(LOOSE_GAME, background=False, anyway=True)
    assert names(scratch / "inbox") == [f"{LOOSE_GAME}.mp4"] and drive_layout.season_dirs(scratch) == []


def test_a_game_waiting_in_the_old_inbox_is_not_moved_or_resent_elsewhere(scratch):
    """The old-inbox case: the video is in the old top-level inbox, waiting for Colab. Nothing moves it."""
    worker_knows_seasons(scratch)
    old_inbox = scratch / "inbox"
    old_inbox.mkdir()
    shutil.copy2(config.CLIPS_DIR / f"{CURRENT_GAME}.mp4", old_inbox / f"{CURRENT_GAME}.mp4")      # it is there, whole
    before = (old_inbox / f"{CURRENT_GAME}.mp4").stat().st_mtime_ns
    court_done(CURRENT_GAME)
    drive_link.send_game(CURRENT_GAME, background=False)
    assert names(old_inbox) == [CURRENT_GAME, f"{CURRENT_GAME}.mp4"]         # the court files joined it, in the old inbox
    assert (old_inbox / f"{CURRENT_GAME}.mp4").stat().st_mtime_ns == before                  # not copied again
    assert drive_layout.season_dirs(scratch) == []
    assert drive_link.status(CURRENT_GAME)["in_inbox"]


# ---------------------------------------------------------------- results coming back

def put_results(root, stem, state="done"):
    outbox = root / "outbox" / stem
    (outbox / "data").mkdir(parents=True)
    (outbox / "data" / "tracks.json").write_text("{}", encoding="utf-8")
    (outbox / "status.json").write_text(json.dumps({"state": state, "stages": {"detect": "pending"},
                                                    "finished": "2026-11-26 09:00:00"}), encoding="utf-8")


@pytest.mark.parametrize("where", ["2026-27 season", ""])
def test_results_come_back_from_the_season_folder_or_the_old_outbox(scratch, where):
    root = scratch / where if where else scratch
    put_results(root, CURRENT_GAME)
    assert drive_link.status(CURRENT_GAME)["state"] == "done"
    reply = drive_link.import_results(CURRENT_GAME)
    assert reply["copied"] == 1 and (config.DATA_DIR / CURRENT_GAME / "tracks.json").is_file()
    assert drive_link.summary()["outbox"] == [{"stem": CURRENT_GAME, "state": "done", "season": where,
                                                "finished": "2026-11-26 09:00:00", "updated": None}]


def test_the_watcher_imports_from_either_place(scratch):
    put_results(scratch / "2025-26 season", OLD_GAME)
    put_results(scratch, CURRENT_GAME)                                       # a 2026-27 game finished in the old outbox
    library.save_game_info(OLD_GAME, {"processed_on": "colab"})
    library.save_game_info(CURRENT_GAME, {"processed_on": "colab"})
    did = drive_link.poll_once()
    assert len(did) == 2 and all("brought back" in line for line in did), did
    assert (config.DATA_DIR / OLD_GAME / "tracks.json").is_file() and (config.DATA_DIR / CURRENT_GAME / "tracks.json").is_file()


def test_the_summary_lists_both_inboxes_and_the_season_folders(scratch):
    (scratch / "inbox").mkdir()
    (scratch / "inbox" / "old-game.mp4").write_bytes(b"x")
    drive_link.ensure_season_folders()
    (scratch / "2026-27 season" / "inbox" / "next.mp4").write_bytes(b"yy")
    reply = drive_link.summary()
    assert reply["season_folders"] == ["2025-26 season", "2026-27 season"]
    assert [(row["name"], row["season"]) for row in reply["inbox"]] == [("old-game.mp4", ""), ("next.mp4", "2026-27 season")]


# ---------------------------------------------------------------- the Colab worker

def test_the_worker_looks_in_every_inbox_and_keeps_models_and_log_shared(scratch):
    drive_link.ensure_season_folders()
    for folder in (scratch / "inbox", scratch / "2026-27 season" / "inbox"):
        folder.mkdir(exist_ok=True)
    (scratch / "inbox" / "old.mp4").write_bytes(b"x")
    (scratch / "2026-27 season" / "inbox" / "new.mp4").write_bytes(b"y")
    drives = colab_worker.drives_of(scratch)
    assert [each.root.name for each in drives] == ["drive", "2025-26 season", "2026-27 season"]
    todo = [(each.root.name, video.name) for each in drives for video in colab_worker.games_to_do(each, {})]
    assert todo == [("drive", "old.mp4"), ("2026-27 season", "new.mp4")]
    season = drives[2]
    assert season.log_file == scratch / "worker.log" and season.easyocr == scratch / "models" / "easyocr"
    assert season.model_dirs == [scratch / "models", scratch / "2026-27 season" / "models"]
    assert season.outbox == scratch / "2026-27 season" / "outbox"          # its results go next to its inbox
    # a game that failed in one inbox is not retried in this run, but the same name elsewhere is a different game
    assert colab_worker.games_to_do(season, {f"{season.root}/new": "failed"}) == []
    assert [v.name for v in colab_worker.games_to_do(drives[0], {f"{season.root}/old": "failed"})] == ["old.mp4"]


def test_the_worker_says_it_knows_season_folders(scratch, monkeypatch):
    drive_link.ensure_season_folders()
    monkeypatch.setattr(colab_worker, "process_game", lambda *args: "done")
    colab_worker.run(scratch, once=True)
    assert "process" in drive_layout.read_layout(scratch)
    assert "Season folders: 2025-26 season, 2026-27 season" in (scratch / "worker.log").read_text(encoding="utf-8")
    assert drive_link.drive_season_dir(OLD, create=False).is_dir() and drive_layout.routing_on(scratch, "process")


def test_the_worker_processes_a_game_from_a_season_inbox_into_that_outbox(scratch, monkeypatch):
    drive_link.ensure_season_folders()
    inbox = scratch / "2026-27 season" / "inbox"
    (inbox / "new.mp4").write_bytes(b"y")
    seen = []
    monkeypatch.setattr(colab_worker, "process_game", lambda each, video, no_videos: seen.append((each.root.name, video.name)) or "done")
    colab_worker.run(scratch, once=True)
    assert seen == [("2026-27 season", "new.mp4")]


# ---------------------------------------------------------------- datasets and models

def a_version(tmp_path, number=8, games=(CURRENT_GAME, OLD_GAME)):
    folder = tmp_path / "data" / "_training" / "versions" / f"v{number}"
    folder.mkdir(parents=True)
    (folder / "dataset.zip").write_bytes(b"zip")
    config.save_json(folder / "version.json", {"games": list(games), "megabytes": 0.1}, indent=2)
    return {"number": number, "games": list(games), "zip_path": str(folder / "dataset.zip"), "megabytes": 0.1}


def send_dataset(version, drive, base="fresh"):
    api_models.run_send(version, base, "normal", str(drive))
    assert api_models.sending["error"] is None, api_models.sending["error"]
    return api_models.sending["result"]


def test_a_dataset_goes_to_the_current_season_and_records_which_seasons_it_has(scratch, tmp_path):
    drive_layout.mark_layout(scratch, "train")
    result = send_dataset(a_version(tmp_path), scratch)
    home = scratch / "2026-27 season"
    assert (home / "training" / "dataset_v8.zip").is_file() and not (scratch / "training").exists()
    request = json.loads((home / "training" / "request.json").read_text(encoding="utf-8"))
    assert request["season"] == NEW and request["seasons_included"] == [OLD, NEW] and request["dataset_version"] == 8
    assert result["season"] == NEW and result["seasons_included"] == [OLD, NEW]
    note = json.loads((tmp_path / "data" / "_training" / "versions" / "v8" / "version.json").read_text(encoding="utf-8"))
    assert note["seasons"] == [OLD, NEW]


def test_a_dataset_stays_at_the_top_level_until_the_training_notebook_knows_seasons(scratch, tmp_path):
    result = send_dataset(a_version(tmp_path), scratch)
    assert (scratch / "training" / "dataset_v8.zip").is_file() and drive_layout.season_dirs(scratch) == []
    assert result["season"] is None and result["seasons_included"] == [OLD, NEW]
    request = json.loads((scratch / "training" / "request.json").read_text(encoding="utf-8"))
    assert request["season"] is None


def test_the_model_to_start_from_is_found_in_any_models_folder(scratch, tmp_path):
    drive_layout.mark_layout(scratch, "train")
    (scratch / "models").mkdir()
    (scratch / "models" / "detector_v6.pt").write_bytes(b"in the old models folder")
    (config.MODELS_DIR / "detector_v6.pt").write_bytes(b"on the laptop")
    send_dataset(a_version(tmp_path), scratch, base="detector_v6.pt")
    assert api_models.sending["result"]["base_copied"] is False              # not copied again
    (config.MODELS_DIR / "detector_v5.pt").write_bytes(b"on the laptop")
    send_dataset(a_version(tmp_path, 9), scratch, base="detector_v5.pt")
    assert api_models.sending["result"]["base_copied"] is True
    assert (scratch / "2026-27 season" / "models" / "detector_v5.pt").is_file()


def test_colab_status_models_and_requests_are_read_from_every_place(scratch):
    drive_layout.season_dir(scratch, NEW, create=True)
    old_training = scratch / "training"
    old_training.mkdir()
    now = datetime.datetime.now()
    status = lambda line, ago: json.dumps({"state": "done", "line": line, "updated": (now - datetime.timedelta(minutes=ago)).isoformat(timespec="seconds")})
    (old_training / "status.json").write_text(status("v7 finished", 60), encoding="utf-8")
    time.sleep(0.05)                                                          # Windows can stamp two quick writes alike
    (scratch / "2026-27 season" / "training" / "status.json").write_text(status("v8 finished", 1), encoding="utf-8")
    info = {"connected": True, "path": str(scratch)}
    assert api_models.colab_status(info)["line"] == "Colab: v8 finished"      # the newest one, wherever it is
    (scratch / "2026-27 season" / "training" / "status.json").unlink()
    assert api_models.colab_status(info)["line"] == "Colab: v7 finished"      # the old one still counts
    # request.json: the newest across places
    (old_training / "request.json").write_text("{}", encoding="utf-8")
    time.sleep(0.05)
    (scratch / "2026-27 season" / "training" / "request.json").write_text('{"dataset_version": 8}', encoding="utf-8")
    assert api_models.newest_in_drive(scratch, "training", "request.json") == scratch / "2026-27 season" / "training" / "request.json"
    assert api_models.newest_in_drive(scratch, "training", "nothing.json") is None
    # models: waiting in Drive, in the old models and in a season's, once each
    (scratch / "models").mkdir()
    (scratch / "models" / "detector_v7.pt").write_bytes(b"1")
    (scratch / "2026-27 season" / "models" / "detector_v8.pt").write_bytes(b"22")
    (scratch / "2026-27 season" / "models" / "detector_v7.pt").write_bytes(b"333")
    assert [row["name"] for row in api_models.waiting_in_drive(info)] == ["detector_v7.pt", "detector_v8.pt"]
