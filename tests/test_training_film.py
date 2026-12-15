"""Training Film from the Drive folder (src/training_film.py, the film layout of src/archive.py, web/random.html).

The list of training videos is read from <Drive folder>/Model Training Games/: nothing is typed in. A video that is
only on Drive gets "Copy to this computer" as step 1 of the same six steps as a game; its level is kept in the plan.
Clean up keeps the video and every result in that Drive folder for good and deletes only the working copy of the
video from this computer; nothing is ever deleted on Drive.
Everything happens in temp folders (no real game, model or Drive folder is touched).
Run:  python -m pytest -q tests/test_training_film.py
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import archive            # noqa: E402
import config             # noqa: E402
import court_mapper       # noqa: E402
import dash_common        # noqa: E402
import drive_link         # noqa: E402
import library            # noqa: E402
import main               # noqa: E402
import pipeline           # noqa: E402
import tag_learning       # noqa: E402
import training_film      # noqa: E402
import training_plan      # noqa: E402
import training_versions  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FILM = "team-a-vs-team-b-2026-02-11"
OTHER = "evening-game-2026-02-06 (1)"
VIDEO = b"training video bytes " * 4000


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A pretend computer with an empty videos folder, and a Drive folder with two videos in Model Training Games."""
    for name in ("clips", "data", "models", "outputs", "crops"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(dash_common, "DASH_DIR", tmp_path / "data" / "_dashboard")
    monkeypatch.setattr(training_versions, "training_dir", lambda: tmp_path / "data" / "_training")
    monkeypatch.setattr(dash_common, "video_seconds", lambda path: 3000.0)
    monkeypatch.setattr(court_mapper, "setup_missing", lambda video: [])
    drive = tmp_path / "drive"
    folder = drive / training_film.FILM_FOLDER
    folder.mkdir(parents=True)
    (folder / f"{FILM}.mp4").write_bytes(VIDEO)
    (folder / f"{OTHER}.mp4").write_bytes(VIDEO + b"more")
    (folder / "notes.txt").write_text("not a video", encoding="utf-8")
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(drive))
    monkeypatch.setattr(archive, "_jobs", {})
    monkeypatch.setattr(training_film, "_jobs", {})
    return drive


def finish(tmp_path, monkeypatch, stem=FILM):
    """Colab's results are back for the video: every stage done, with a few result files on this computer."""
    monkeypatch.setattr(dash_common, "stage_statuses", lambda video: {stage: "done" for stage in main.STAGES})
    data = tmp_path / "data" / stem
    (data / "court_views").mkdir(parents=True, exist_ok=True)
    (data / "court_views" / "view_1.jpg").write_bytes(b"picture " * 50)
    (data / "stats.json").write_text(json.dumps({"players": []}), encoding="utf-8")
    (data / "footage_marks.json").write_text(json.dumps({"marks": []}), encoding="utf-8")
    out = tmp_path / "outputs" / stem
    out.mkdir(parents=True, exist_ok=True)
    (out / "tracked.mp4").write_bytes(b"tracked video " * 2000)
    crops = tmp_path / "crops" / stem / "7"
    crops.mkdir(parents=True, exist_ok=True)
    (crops / "crop_1.jpg").write_bytes(b"jersey crop")


def drive_files(drive):
    return {str(path.relative_to(drive)).replace("\\", "/"): path.stat().st_size for path in drive.rglob("*") if path.is_file()}


# ---------------------------------------------------------------- the list comes from the Drive folder

def test_the_list_is_read_from_the_drive_folder(scratch):
    films = training_film.films()
    assert [row["stem"] for row in films] == [OTHER, FILM]                 # date order, as the Schedule list
    film = training_film.film(FILM)
    assert film["name"] == "Team a vs team b" and film["date"] == "2026-02-11" and film["date_words"] == "Feb 11"
    assert film["on_drive"] is True and film["local"] is False and film["cleaned"] is False
    assert film["bytes"] == len(VIDEO) and film["level"] == ""
    other = training_film.film(OTHER)
    assert other["name"] == "Evening game (1)" and other["date"] == "2026-02-06"


def test_a_working_copy_and_an_old_hand_added_video_are_listed_too(scratch, tmp_path):
    folder = tmp_path / "clips" / training_plan.RANDOM_FOLDER
    folder.mkdir()
    (folder / "gym-two.mp4").write_bytes(b"x" * 100)
    training_plan.add_random("somewhere-else", "A scrimmage", "MS")
    rows = {row["stem"]: row for row in training_film.films()}
    assert rows["gym-two"]["local"] is True and rows["gym-two"]["on_drive"] is False
    assert rows["somewhere-else"]["name"] == "A scrimmage" and rows["somewhere-else"]["level"] == "MS"
    assert training_film.is_film("gym-two", "clips/Training Videos/gym-two.mp4") is True
    assert training_film.is_film("a-real-game", "clips/2026-2027/a-real-game.mp4") is False


def test_no_drive_folder_still_lists_what_is_on_this_computer(scratch, tmp_path, monkeypatch):
    folder = tmp_path / "clips" / training_plan.RANDOM_FOLDER
    folder.mkdir()
    (folder / "gym-two.mp4").write_bytes(b"x" * 100)
    monkeypatch.setattr(drive_link, "OVERRIDE_ROOT", str(tmp_path / "not-there"))
    assert [row["stem"] for row in training_film.films()] == ["gym-two"]


def test_the_level_and_the_name_are_kept_per_video(scratch):
    saved = training_film.save(FILM, level="Varsity")
    assert saved["level"] == "Varsity" and saved["name"] == "Team a vs team b"
    saved = training_film.save(FILM, name="Last season, home")
    assert saved["level"] == "Varsity" and saved["name"] == "Last season, home"        # one change keeps the other
    assert training_film.save(FILM, level="MS")["level"] == "MS"
    with pytest.raises(library.Problem):
        training_film.save(FILM, level="College")
    with pytest.raises(library.Problem):
        training_film.save("not-a-video", level="MS")


# ---------------------------------------------------------------- step 1: copy to this computer

def test_a_video_on_drive_only_has_copy_to_this_computer_as_step_one(scratch):
    game = pipeline.game_pipeline(FILM)
    assert game is not None and game["stem"] is None and game["pending_stem"] == FILM
    assert game["film"]["name"] == "Team a vs team b" and game["title"] == "Team a vs team b"
    assert game["current"] == 1 and game["status_label"] == "On Google Drive"
    step = game["steps"][0]
    assert step["button"] == "Copy to this computer" and step["url"] == f"game.html?game={FILM}"
    assert "Model Training Games" in game["video"]["message"]
    assert pipeline.game_pipeline("not-a-video") is None


def test_copying_brings_a_working_copy_and_leaves_drive_alone(scratch, tmp_path):
    before = drive_files(scratch)
    reply = training_film.bring(FILM, background=False)
    assert reply["state"] == "done" and reply["how_far"] == 1.0
    copy = tmp_path / "clips" / training_plan.RANDOM_FOLDER / f"{FILM}.mp4"
    assert copy.read_bytes() == VIDEO
    assert drive_files(scratch) == before
    film = training_film.film(FILM)
    assert film["local"] is True and film["on_drive"] is True and film["video"] == f"clips/Training Videos/{FILM}.mp4"
    assert training_film.pending_row(FILM) is None                         # a game like any other from here on
    with pytest.raises(library.Problem):
        training_film.bring(FILM, background=False)                        # it is here already
    with pytest.raises(library.Problem):
        training_film.bring("not-a-video", background=False)


def test_no_copy_when_the_videos_drive_is_full(scratch, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda path: type("Usage", (), {"free": 10})())
    with pytest.raises(library.Problem) as said:
        training_film.bring(FILM, background=False)
    assert "Not enough room" in str(said.value)


# ---------------------------------------------------------------- Clean up: all of it kept on Drive, only the working copy goes

def test_clean_up_keeps_everything_on_drive_and_deletes_only_the_working_copy(scratch, tmp_path, monkeypatch):
    training_film.bring(FILM, background=False)
    finish(tmp_path, monkeypatch)
    before = drive_files(scratch)
    reply = archive.archive_game(FILM, background=False)
    assert reply["archived"] and reply["job"]["state"] == "done", reply
    after = drive_files(scratch)
    for name, size in before.items():                                      # nothing on Drive was deleted or changed
        assert after.get(name) == size, name
    kept = scratch / training_film.FILM_FOLDER / FILM
    assert (kept / "outputs" / "tracked.mp4").read_bytes() == b"tracked video " * 2000
    assert (kept / "crops" / "7" / "crop_1.jpg").is_file()
    assert (kept / "data" / "court_views" / "view_1.jpg").is_file()
    assert (kept / "data" / "stats.json").is_file() and (kept / "data" / "footage_marks.json").is_file()
    # this computer: only the working copy of the video is gone; every result, stat and mark is still here
    assert not (tmp_path / "clips" / training_plan.RANDOM_FOLDER / f"{FILM}.mp4").exists()
    assert (tmp_path / "outputs" / FILM / "tracked.mp4").is_file()
    assert (tmp_path / "crops" / FILM / "7" / "crop_1.jpg").is_file()
    assert (tmp_path / "data" / FILM / "court_views" / "view_1.jpg").is_file()
    assert (tmp_path / "data" / FILM / "stats.json").is_file()
    marker = json.loads((tmp_path / "data" / FILM / "archived.json").read_text(encoding="utf-8"))
    assert marker["film"] is True and marker["season"] == training_film.FILM_FOLDER
    assert Path(marker["drive_video"]) == scratch / training_film.FILM_FOLDER / f"{FILM}.mp4"
    film = training_film.film(FILM)
    assert film["cleaned"] is True and film["local"] is False and film["on_drive"] is True
    game = pipeline.game_pipeline(FILM)
    assert game["archived"]["film"] is True and game["film"]["name"] == "Team a vs team b"


def test_clean_up_puts_the_video_on_drive_when_it_was_only_on_this_computer(scratch, tmp_path, monkeypatch):
    folder = tmp_path / "clips" / training_plan.RANDOM_FOLDER
    folder.mkdir()
    (folder / "gym-two.mp4").write_bytes(b"only here " * 300)
    finish(tmp_path, monkeypatch, "gym-two")
    assert archive.archive_game("gym-two", background=False)["job"]["state"] == "done"
    assert (scratch / training_film.FILM_FOLDER / "gym-two.mp4").read_bytes() == b"only here " * 300
    assert not (folder / "gym-two.mp4").exists()


def test_clean_up_waits_for_the_results_and_never_replaces_another_video(scratch, tmp_path, monkeypatch):
    training_film.bring(FILM, background=False)
    monkeypatch.setattr(dash_common, "stage_statuses", lambda video: {stage: "todo" for stage in main.STAGES})
    with pytest.raises(library.Problem) as said:
        archive.archive_game(FILM, background=False)
    assert "waits until every result" in str(said.value)
    copy = tmp_path / "clips" / training_plan.RANDOM_FOLDER / f"{FILM}.mp4"
    assert copy.is_file()
    # a different video of the same name on Drive: nothing is copied over it and nothing is deleted
    finish(tmp_path, monkeypatch)
    copy.write_bytes(b"another recording")
    with pytest.raises(library.Problem) as said:
        archive.archive_game(FILM, background=False)
    assert "different video" in str(said.value)
    assert copy.is_file() and (scratch / training_film.FILM_FOLDER / f"{FILM}.mp4").read_bytes() == VIDEO


def test_bring_back_copies_the_video_again_and_drive_keeps_its_copy(scratch, tmp_path, monkeypatch):
    training_film.bring(FILM, background=False)
    finish(tmp_path, monkeypatch)
    archive.archive_game(FILM, background=False)
    before = drive_files(scratch)
    assert archive.bring_back(FILM, background=False)["job"]["state"] == "done"
    assert (tmp_path / "clips" / training_plan.RANDOM_FOLDER / f"{FILM}.mp4").read_bytes() == VIDEO
    assert not (tmp_path / "data" / FILM / "archived.json").exists()
    assert drive_files(scratch) == before


def test_a_game_of_the_season_is_still_archived_the_old_way(scratch, tmp_path, monkeypatch):
    (tmp_path / "clips" / "a-real-game.mp4").write_bytes(b"game " * 500)
    finish(tmp_path, monkeypatch, "a-real-game")
    assert archive.archive_game("a-real-game", background=False)["job"]["state"] == "done"
    assert (scratch / "games" / "no season" / "a-real-game" / "outputs" / "tracked.mp4").is_file()
    assert not (tmp_path / "outputs" / "a-real-game").exists()             # the heavy files left, as before
    marker = json.loads((tmp_path / "data" / "a-real-game" / "archived.json").read_text(encoding="utf-8"))
    assert "film" not in marker


def test_the_marks_of_a_cleaned_up_video_still_count_as_labels(scratch, tmp_path, monkeypatch):
    training_film.bring(FILM, background=False)
    finish(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(tag_learning, "labels_of", lambda stem, video: (seen.append(stem) or ([], "")))
    archive.archive_game(FILM, background=False)
    try:
        tag_learning.learn(say=lambda words: None)
    except Exception:           # the rest of learn() needs real labels; which games it looked at is what matters
        pass
    assert FILM in seen


# ---------------------------------------------------------------- the pages

def test_the_training_film_page_has_no_add_form_and_the_menu_has_the_tree():
    web = ROOT / "web"
    page, script = (web / "random.html").read_text(encoding="utf-8"), (web / "random.js").read_text(encoding="utf-8")
    assert "Add a training video" not in page and 'id="add-form"' not in page and "add-video" not in script
    assert "/api/training/film" in script and "Clean up" in script and "Archive to Drive" not in script
    app = (web / "app.js").read_text(encoding="utf-8")
    assert "/api/training/film/side" in app and "function fillSideFilm" in app
    # a training video's page lights Training Film, not Home and its Schedule
    assert "home.classList.remove('active')" in app and "training.classList.add('active')" in app
    game = (web / "game.js").read_text(encoding="utf-8")
    assert "function showFilmHead" in game and "if (film) { showFilmHead(filmFacts()); return; }" in game
    assert "'/api/training/film/' + enc(film.stem), { level: level }" in game
    pipe = (web / "game_pipeline.js").read_text(encoding="utf-8")
    assert "Copy to this computer" in pipe and "/bring'" in pipe and "function cleanUpButton" in pipe
