"""Archive to Drive and Bring back (src/archive.py, src/api_archive.py, the Game Library's "On Drive" chip).

A finished game's heavy files (its video, outputs/<stem>, crops/<stem>, the picture folders inside data/<stem>)
move to <Drive folder>/games/<season>/<stem>/ and <Drive folder>/videos/<season>/; the small JSON results stay,
so the stats still count. data/<stem>/archived.json marks the game; Bring back copies everything back.
Everything happens in temp folders (no real game, model or Drive folder is touched).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_archive.py
"""
import datetime
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import api_seasons     # noqa: E402
import archive         # noqa: E402
import config          # noqa: E402
import court_mapper    # noqa: E402
import dash_common     # noqa: E402
import drive_layout    # noqa: E402
import drive_link      # noqa: E402
import library         # noqa: E402
import main            # noqa: E402

OLD, NEW = "2025-26", "2026-27"
STEM = "game_then"
STATE_JS = Path(__file__).resolve().parent.parent / "web" / "library_state.js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A pretend laptop with one finished game of last season and an empty Drive folder. Returns the Drive folder."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    (tmp_path / "clips" / f"{STEM}.mp4").write_bytes(b"a few bytes of video " * 1000)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    monkeypatch.setattr(library, "today", lambda: datetime.date(2026, 11, 26))
    library.load_seasons()
    library.create_season(OLD, start="2025-11-01")
    library.assign_game(STEM, season_id=OLD, opponent="Team B", date="2026-01-13")
    folder = tmp_path / "data" / STEM
    (folder / "stats.json").write_text(json.dumps({"players": [{"number": "7", "identified": True, "points": 12}]}), encoding="utf-8")
    (folder / "shots.json").write_text(json.dumps({"shots": [], "reviewed": True}), encoding="utf-8")
    (folder / "detections_checked.json").write_text("{}", encoding="utf-8")
    (folder / "court_views").mkdir()
    (folder / "court_views" / "view_1.jpg").write_bytes(b"picture " * 50)
    out = tmp_path / "outputs" / STEM
    out.mkdir()
    (out / "tracked.mp4").write_bytes(b"tracked video " * 2000)
    (out / "court_check.jpg").write_bytes(b"check picture")
    crops = tmp_path / "crops" / STEM / "7"
    crops.mkdir(parents=True)
    (crops / "crop_1.jpg").write_bytes(b"jersey crop")
    # The pretend video cannot be opened: the stages, the court and the length are what a finished game has.
    monkeypatch.setattr(dash_common, "stage_statuses", lambda video: {stage: "done" for stage in main.STAGES})
    monkeypatch.setattr(dash_common, "video_seconds", lambda path: 3118.0)
    monkeypatch.setattr(court_mapper, "setup_missing", lambda video: [])
    drive = tmp_path / "drive"
    drive.mkdir()
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(drive))
    monkeypatch.setattr(archive, "_jobs", {})
    return drive


def laptop_files(tmp_path):
    return sorted(str(path.relative_to(tmp_path)).replace("\\", "/") for path in tmp_path.rglob("*")
                  if path.is_file() and path.parts[len(tmp_path.parts)] != "drive")


def test_archive_moves_heavy_files_and_keeps_the_json(scratch, tmp_path):
    before = laptop_files(tmp_path)
    reply = archive.archive_game(STEM, background=False)
    assert reply["archived"] and reply["job"]["state"] == "done", reply
    game_dir = scratch / "games" / OLD / STEM
    assert (game_dir / "outputs" / "tracked.mp4").read_bytes() == b"tracked video " * 2000
    assert (game_dir / "outputs" / "court_check.jpg").is_file()
    assert (game_dir / "crops" / "7" / "crop_1.jpg").is_file()
    assert (game_dir / "data" / "court_views" / "view_1.jpg").is_file()
    assert (scratch / "videos" / OLD / f"{STEM}.mp4").stat().st_size == len(b"a few bytes of video " * 1000)
    # the laptop: the heavy files and their folders are gone, the JSON stays
    assert not (tmp_path / "outputs" / STEM).exists()
    assert not (tmp_path / "crops" / STEM).exists()
    assert not (tmp_path / "data" / STEM / "court_views").exists()
    assert not (tmp_path / "clips" / f"{STEM}.mp4").exists()
    assert (tmp_path / "clips").is_dir()
    assert (tmp_path / "data" / STEM / "stats.json").is_file()
    assert (tmp_path / "data" / STEM / "game_info.json").is_file()
    marker = json.loads((tmp_path / "data" / STEM / "archived.json").read_text(encoding="utf-8"))
    assert marker["season"] == OLD and marker["video"] == f"clips/{STEM}.mp4" and marker["finished"] is True
    assert marker["court_marked"] is True and marker["files"] == 5 and marker["bytes"] > 0
    assert Path(marker["drive_folder"]) == game_dir and Path(marker["drive_video"]) == scratch / "videos" / OLD / f"{STEM}.mp4"
    assert any(name.startswith(f"outputs/{STEM}/") for name in before)
    assert archive.status(STEM)["words"].startswith("On Google Drive since")


def test_archived_game_stays_in_the_library_as_on_drive(scratch, tmp_path):
    archive.archive_game(STEM, background=False)
    games = {game["name"]: game for game in dash_common.list_games()}
    assert STEM in games
    game = games[STEM]
    assert game["status"] == "archived" and game["archived"]["season"] == OLD and game["video"] == f"clips/{STEM}.mp4"
    assert game["seconds"] == 3118.0 and game["court_marked"] is True and game["running"] is False
    assert library.video_of(STEM) == f"clips/{STEM}.mp4"
    row = api_seasons.with_status(library.game_row(game | {"info": library.game_info(STEM), "season_id": OLD}))
    assert row["status_words"] == "On Google Drive" and row["action"] == "bring back" and row["archived"]
    # the season still counts the game: its stats are on the laptop
    assert library.has_stats(STEM)
    assert [g["name"] for g in library.games_in(season_id=OLD)] == [STEM]


def test_pipeline_shows_an_archived_game_as_done_with_the_video_on_drive(scratch):
    import pipeline
    archive.archive_game(STEM, background=False)
    game = pipeline.game_pipeline(STEM)
    assert game is not None and game["archived"]["season"] == OLD
    assert game["done"] is True and game["current"] == 7
    assert game["video"]["state"] == "done" and game["video"]["words"] == "On Google Drive"
    import api_process
    _, rows = api_process.game_rows()
    row = next(r for r in rows if r["stem"] == STEM)
    assert row["where"].startswith("On Google Drive · archived ")


def test_bring_back_copies_everything_back_and_keeps_the_drive_copy(scratch, tmp_path):
    archive.archive_game(STEM, background=False)
    reply = archive.bring_back(STEM, background=False)
    assert reply["job"]["state"] == "done" and reply["archived"] is False, reply
    assert (tmp_path / "outputs" / STEM / "tracked.mp4").read_bytes() == b"tracked video " * 2000
    assert (tmp_path / "crops" / STEM / "7" / "crop_1.jpg").is_file()
    assert (tmp_path / "data" / STEM / "court_views" / "view_1.jpg").is_file()
    assert (tmp_path / "clips" / f"{STEM}.mp4").is_file()
    assert not (tmp_path / "data" / STEM / "archived.json").exists()
    assert (scratch / "games" / OLD / STEM / "outputs" / "tracked.mp4").is_file()        # the backup stays
    games = {game["name"]: game for game in dash_common.list_games()}
    assert games[STEM]["status"] != "archived" and "archived" not in games[STEM]


def test_the_video_can_stay_where_it_is(scratch, tmp_path):
    archive.archive_game(STEM, keep=("video",), background=False)
    assert (tmp_path / "clips" / f"{STEM}.mp4").is_file()
    assert (scratch / "videos" / OLD / f"{STEM}.mp4").is_file()
    assert not (tmp_path / "outputs" / STEM).exists()
    games = {game["name"]: game for game in dash_common.list_games()}
    assert games[STEM]["status"] == "archived"          # the marker wins over the file that is still there
    # bringing it back does not copy the video again
    plan = archive.back_plan(STEM)
    assert all(kind != "video" for _, _, kind in plan["copies"])


def test_refusals_in_plain_words(scratch, monkeypatch):
    monkeypatch.setattr(dash_common, "running_videos", lambda: [STEM])
    with pytest.raises(library.Problem, match="being processed right now"):
        archive.archive_game(STEM, background=False)
    monkeypatch.setattr(dash_common, "running_videos", lambda: [])
    with pytest.raises(library.Problem, match="no game called"):
        archive.archive_game("nobody", background=False)
    with pytest.raises(library.Problem, match="not on Google Drive"):
        archive.bring_back(STEM, background=False)
    archive.archive_game(STEM, background=False)
    with pytest.raises(library.Problem, match="on Google Drive already"):
        archive.archive_game(STEM, background=False)
    with pytest.raises(ValueError, match="Press Bring back"):
        dash_common.start_job("run", f"clips/{STEM}.mp4")
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(scratch / "gone"))
    with pytest.raises(library.Problem, match="not connected"):
        archive.bring_back(STEM, background=False)


def test_a_copy_that_fails_removes_nothing(scratch, tmp_path, monkeypatch):
    before = laptop_files(tmp_path)
    real = archive.copy_file
    calls = {"n": 0}

    def flaky(source, target, job):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("the Drive folder went away")
        real(source, target, job)
    monkeypatch.setattr(archive, "copy_file", flaky)
    reply = archive.archive_game(STEM, background=False)
    assert reply["archived"] is False and reply["job"]["state"] == "failed"
    assert "Nothing was removed" in reply["job"]["message"] and "went away" in reply["job"]["message"]
    assert laptop_files(tmp_path) == before
    # the second try carries on: the files copied already are kept, the rest are copied
    monkeypatch.setattr(archive, "copy_file", real)
    reply = archive.archive_game(STEM, background=False)
    assert reply["archived"] is True and reply["job"]["state"] == "done"


def test_the_routes(scratch):
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    import api_archive
    app = FastAPI()
    app.include_router(api_archive.router)
    client = TestClient(app)
    assert client.get(f"/api/archive/{STEM}").json()["archived"] is False
    assert client.post(f"/api/archive/{STEM}/back").status_code == 409
    reply = client.post(f"/api/archive/{STEM}", json={"keep": ["video"]})
    assert reply.status_code == 200 and reply.json()["job"]["kind"] == "archive"
    for _ in range(50):
        status = client.get(f"/api/archive/{STEM}").json()
        if status["job"]["state"] != "copying":
            break
        import time
        time.sleep(0.1)
    assert status["archived"] is True and status["job"]["state"] == "done", status
    assert client.get("/api/archive").json()["games"][0]["stem"] == STEM
    assert client.post(f"/api/archive/{STEM}").status_code == 409        # already there


def test_archive_folders_have_safe_names():
    games, videos = drive_layout.archive_dirs("/drive", "2025-26", "game1")
    assert games == Path("/drive/games/2025-26/game1") and videos == Path("/drive/videos/2025-26")
    games, videos = drive_layout.archive_dirs("/drive", None, 'Team "A" vs B: 12/15')
    assert games == Path("/drive/games/no season/Team -A- vs B- 12-15") and videos == Path("/drive/videos/no season")


def test_local_path_reads_the_other_side_of_wsl(monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", True)
    assert config.local_path("/mnt/g/My Drive/Hoops Tracker") == "G:\\My Drive\\Hoops Tracker"
    assert config.local_path("/mnt/g") == "G:\\"
    assert config.local_path("G:\\My Drive") == "G:\\My Drive"
    assert config.local_path("/home/coach/x") == "/home/coach/x"
    monkeypatch.setattr(config, "ON_WINDOWS", False)
    assert config.local_path("G:\\My Drive\\Hoops Tracker") == "/mnt/g/My Drive/Hoops Tracker"
    assert config.local_path('"G:/My Drive"') == "/mnt/g/My Drive"
    assert config.local_path("/mnt/g/My Drive") == "/mnt/g/My Drive"


@needs_node
def test_the_library_words_for_an_archived_game():
    def run(expression):
        script = f"const L = require({json.dumps(str(STATE_JS))}); console.log(JSON.stringify({expression}));"
        return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    game = {"stem": STEM, "current": 7, "done": True, "video": {"state": "done"}, "archived": {"season": OLD},
            "steps": [{"key": k} for k in ("downloads", "court", "colab", "detections", "reviewed", "stats")]}
    assert run(f"L.libraryState({json.dumps(game)})") == "drive"
    assert run(f"L.libraryNote({json.dumps(game)}, 'drive')") == "Stats final · files on Drive"
    assert run(f"L.libraryHref({json.dumps(game)}, 'drive')") == f"game.html?game={STEM}"
    assert run(f"L.libraryWhere({json.dumps(game)})") == "Drive"
    assert run("L.libraryWhere({stem: 'x'})") == "Laptop"
    assert run("L.libraryWhere({stem: null, pending_stem: 'x'})") == "—"
    assert run("L.LIBRARY_CHIPS.map(c => c[0])") == ["all", "review", "processing", "notdl", "done", "drive", "upcoming"]
    assert run(f"L.libraryCounts([{json.dumps(game)}])")["drive"] == 1
