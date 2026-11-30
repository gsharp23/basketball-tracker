"""Item 5: the locked test set. The first build picks it, every build tests on it and never trains on it, and only
"Re-pick test set" changes it. No model is run."""
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import training_versions as tv     # noqa: E402
from training_fixture import build, make_labels, training   # noqa: E402,F401

ROOT = Path(__file__).resolve().parent.parent


def zip_ids(info, part):
    with zipfile.ZipFile(info["zip_path"]) as archive:
        names = [name for name in archive.namelist() if name.startswith(f"images/{part}/")]
    return names


def test_the_first_build_locks_60_pictures_with_at_least_20_balls(training):
    make_labels(training, per_game=100)              # 300 checked pictures: a fifth of them is the full 60
    assert tv.load_project()["test_set"] is None
    build()
    project = tv.load_project()
    assert len(project["test_set"]) == 60 and project["test_set_hash"]
    entries = {tv.picture_id(entry): entry for entry in tv.load_labels()}
    assert sum(1 for key in project["test_set"] if tv.has_ball(entries[key])) >= 20
    assert {key.split("/")[0] for key in project["test_set"]} == {"game1", "game2", "game3"}    # spread over the games
    assert len({tv.condition_of(entries[key]) for key in project["test_set"]}) > 1               # and the conditions


def test_a_build_never_trains_or_checks_on_a_test_set_picture(training):
    info = build()
    ids = set(tv.load_project()["test_set"])
    checked = tv.checked_entries(tv.load_labels())
    parts, split = tv.split_entries(checked, None, ids)
    assert not ids & {tv.picture_id(entry) for entry in parts["train"] + parts["val"]}
    assert {tv.picture_id(entry) for entry in parts["test"]} == ids
    assert len(zip_ids(info, "test")) == 24          # a fifth of the 120 checked pictures
    saved = json.loads((training / "versions" / f"v{info['number']}" / "version.json").read_text())
    assert saved["test_set_size"] == 24 and saved["test_set_hash"] == tv.set_hash(ids)


def test_every_later_version_tests_on_the_same_pictures(training):
    first = build()
    second = build()
    assert first["test_set_hash"] == second["test_set_hash"]
    assert sorted(zip_ids(first, "test")) == sorted(zip_ids(second, "test"))


def test_repick_changes_the_hash(training):
    build()
    before = tv.load_project()
    # more checked pictures arrive, so a new pick can choose differently
    make_labels(training, games=("game1", "game2", "game3", "game4"))
    after = tv.lock_test_set(again=True)
    assert after["test_set_hash"] != before["test_set_hash"]


def test_a_picture_confirmed_after_a_full_lock_does_not_join_the_set(training):
    make_labels(training, per_game=100)
    build()
    locked = list(tv.load_project()["test_set"])
    make_labels(training, games=("game1", "game2", "game3", "game4"), per_game=100)     # game4 is confirmed after the lock
    info = build()
    assert tv.load_project()["test_set"] == locked and len(locked) == 60
    assert not [key for key in locked if key.startswith("game4/")]
    assert info["test_set_size"] == 60


def test_a_few_first_pictures_lock_a_fifth_and_the_build_works(training):
    """The first build used to lock 60 whatever there was: with 40 pictures that was every one, nothing was left
    to train on, the build failed, and the set stayed locked like that."""
    make_labels(training, games=("game1",), per_game=40)
    info = build()
    assert len(tv.load_project()["test_set"]) == 8 and info["counts"]["train"] > 20 and info["counts"]["val"] > 0


def test_a_build_that_cannot_be_made_leaves_no_test_set_behind(training):
    make_labels(training, games=("game1",), per_game=40)
    labels = json.loads((training / "labels.json").read_text())
    for key in list(labels["frames"])[2:]:
        labels["frames"][key]["status"] = "unchecked"            # two checked pictures: nothing to build from
    (training / "labels.json").write_text(json.dumps(labels))
    try:
        build()
    except ValueError:
        pass
    assert tv.load_project()["test_set"] is None


def test_a_small_set_grows_with_the_pictures_and_keeps_what_it_had(training):
    build()
    small = set(tv.load_project()["test_set"])
    assert len(small) == 24
    make_labels(training, games=("game1", "game2", "game3", "game4"))     # 160 checked now
    info = build()
    grown = set(tv.load_project()["test_set"])
    assert small < grown and len(grown) == 32 and info["test_set_size"] == 32
    assert info["test_set_hash"] == tv.set_hash(grown)


def test_pictures_taken_back_are_made_up_for(training):
    make_labels(training, per_game=100)
    build()
    project = tv.load_project()
    gone = set(project["test_set"][:19])
    labels = json.loads((training / "labels.json").read_text())
    for key in gone:
        labels["frames"][key]["status"] = "unchecked"            # taken back by the coach
    (training / "labels.json").write_text(json.dumps(labels))
    info = build()
    assert info["test_set_size"] == 56                           # a fifth of the 281 still checked
    assert set(project["test_set"]) <= set(tv.load_project()["test_set"])


def test_a_new_season_can_be_built_after_the_set_was_locked(training, monkeypatch):
    """The set was locked from last season's games only; this season's own build found no test picture and failed
    for ever. Now the set is topped up from the season being built."""
    seasons = {"game1": "old", "game2": "old", "game3": "old", "game4": "new", "game5": "new", "game6": "new"}
    monkeypatch.setattr(tv, "game_season", lambda stem, known=None: seasons[stem])
    monkeypatch.setattr(tv, "pick_season", lambda season: season or tv.ALL)
    monkeypatch.setattr(tv, "season_words", lambda season: str(season))
    make_labels(training, per_game=100)
    build()
    locked = set(tv.load_project()["test_set"])
    make_labels(training, games=tuple(seasons), per_game=100)             # the new season's pictures are confirmed
    step = None
    for step in tv.build_version(None, "new"):
        pass
    info = step["result"]
    now = set(tv.load_project()["test_set"])
    added = now - locked
    assert locked < now and len(added) == 20 and all(seasons[key.split("/")[0]] == "new" for key in added)
    assert info["counts"]["test"] == 20 and info["season"] == "new"
    assert not {name for name in zip_ids(info, "train")} & {f"images/train/{key.replace('/', '_')}" for key in now}


def test_a_version_is_scored_on_the_locked_set_only_when_it_was_built_with_it(training, tmp_path):
    import model_score
    info = build()
    classes = tv.load_project()["classes"]
    pictures, set_hash = model_score.write_locked_set(tmp_path / "a", classes, info)
    assert pictures == 24 and set_hash == info["test_set_hash"]
    # built before the set was locked, or before it grew: it may have trained on pictures that are in it now
    assert model_score.write_locked_set(tmp_path / "b", classes, {"counts": {}}) == (0, None)
    assert model_score.write_locked_set(tmp_path / "c", classes, dict(info, test_set_hash="an older set")) == (0, None)


def test_the_header_counts(training):
    build()
    checked = tv.checked_entries(tv.load_labels())
    assert tv.test_set_counts(checked)["words"] == "120 confirmed · 24 locked for testing · 96 for training"


def test_the_chart_words_say_when_sets_differ():
    import api_models
    same = [{"label": "Model v1", "before_training": False, "test_set_hash": "a", "test_set_size": 60},
            {"label": "Model v2", "before_training": False, "test_set_hash": "a", "test_set_size": 60}]
    assert api_models.chart_words(same, "a") == "All versions scored on the same 60 pictures"
    mixed = same + [{"label": "Model v0", "before_training": False, "test_set_hash": None, "test_set_size": None}]
    assert api_models.chart_words(mixed, "a").startswith("Model v0 scored on different pictures")


def test_the_screens_show_the_test_set():
    page = (ROOT / "web" / "dataset.html").read_text(encoding="utf-8")
    assert 'id="repick-test-set"' in page and "Re-pick test set" in page and "stop being comparable" in page
    assert "Test set" in (ROOT / "web" / "dataset.js").read_text(encoding="utf-8")
    assert 'id="pic-test-set"' in (ROOT / "web" / "annotate.html").read_text(encoding="utf-8")


def test_the_dataset_reply_carries_the_counts_and_repick_works(training):
    import api_models
    reply = api_models.dataset_reply()
    assert reply["test_set_locked"] is False and reply["test_set"]["locked"] == 24     # what the first build would lock
    assert sum(row["test_set"] for row in reply["games"]) == 24
    build()
    before = tv.load_project()["test_set_hash"]
    make_labels(training, games=("game1", "game2", "game3", "game4"))
    reply = api_models.repick_test_set()
    assert reply["test_set_locked"] is True and tv.load_project()["test_set_hash"] != before
