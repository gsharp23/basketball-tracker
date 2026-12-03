"""Item 3: training keeps seasons apart. A dataset version is built from ONE season's checked pictures (or "all"):
a build for season X never holds a picture from a game in season Y. One season needs 120 checked pictures, or the
Build button stays locked with the reason; "all" keeps MIN_PICTURES. version.json says "season" and "seasons_included".
Everything happens in a temp folder (the pretend laptop of test_colab_gate)."""
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, scratch   # noqa: E402,F401
from test_season_split import OLD, seasons   # noqa: E402,F401

import api_models          # noqa: E402
import config              # noqa: E402
import library             # noqa: E402
import training_versions as tv   # noqa: E402

WEB = Path(__file__).resolve().parent.parent / "web"


def pictures(game, count):
    """count checked pictures of one game, each with a player box, on disk under data/_training/frames/<game>/."""
    folder = tv.training_dir() / "frames" / game
    folder.mkdir(parents=True, exist_ok=True)
    found = {}
    for frame in range(count):
        (folder / f"{frame:06d}.jpg").write_bytes(b"jpeg")
        found[f"{game}/{frame}"] = {"game": game, "frame": frame, "size": [640, 360], "status": "checked",
                                    "boxes": [{"cls": "Player", "cx": 100, "cy": 100, "w": 40, "h": 80}], "conditions": {}}
    return found


@pytest.fixture
def labelled(seasons):
    """STEM (the current season) has 130 checked pictures, OLD (2019-20) has 30."""
    tv.training_dir().mkdir(parents=True, exist_ok=True)
    labels = dict(pictures(STEM, 130), **pictures(OLD, 30))
    (tv.training_dir() / "labels.json").write_text(json.dumps({"frames": labels}), encoding="utf-8")
    return seasons


def build(season):
    for step in tv.build_version(["light"], season):
        if "result" in step:
            return step["result"]


def games_in_zip(result):
    with zipfile.ZipFile(result["zip_path"]) as archive:
        names = [name for name in archive.namelist() if name.startswith("images/")]
    return {Path(name).stem.rsplit("_", 1)[0] for name in names}, len(names)


def test_a_season_build_never_holds_another_seasons_pictures(labelled):
    new_id, old_id = labelled
    result = build(new_id)
    games, count = games_in_zip(result)
    assert games == {STEM} and count == 130
    assert result["season"] == new_id and result["seasons_included"] == [new_id] and result["games"] == [STEM]
    saved = json.loads((tv.versions_dir() / f"v{result['number']}" / "version.json").read_text(encoding="utf-8"))
    assert saved["season"] == new_id and saved["seasons_included"] == [new_id]


def test_all_seasons_takes_every_season(labelled):
    new_id, old_id = labelled
    result = build("all")
    games, count = games_in_zip(result)
    assert games == {STEM, OLD} and count == 160
    assert result["season"] == "all" and sorted(result["seasons_included"]) == sorted([new_id, old_id])


def test_a_small_season_is_locked_with_the_reason(labelled):
    new_id, old_id = labelled
    plan = tv.plan_version(season=old_id)
    assert plan["checked"] == 30
    assert plan["locked_reason"] == "Only 30 confirmed pictures in 2019-20. Pick All seasons or confirm 90 more."
    with pytest.raises(ValueError, match="Pick All seasons"):
        build(old_id)
    assert tv.plan_version(season=new_id)["locked_reason"] is None
    assert tv.plan_version(season="all")["locked_reason"] is None
    assert tv.lock_reason(new_id, 97).startswith("Only 97 confirmed pictures in ") and tv.lock_reason(new_id, 97).endswith("confirm 23 more.")
    assert tv.lock_reason("all", 9) and tv.lock_reason("all", tv.MIN_PICTURES) is None     # "all" keeps today's minimum


def test_the_dataset_screen_plans_one_season_and_labels_versions(labelled):
    new_id, old_id = labelled
    reply = api_models.dataset_reply(old_id)
    assert reply["plan"]["season"] == old_id and reply["plan"]["checked"] == 30 and reply["plan"]["locked_reason"]
    build(new_id)
    reply = api_models.dataset_reply("all")
    assert reply["plan"]["season"] == "all" and reply["plan"]["checked"] == 160
    name = library.load_seasons()["seasons"][new_id]["name"]
    assert reply["versions"][0]["label"] == f"v1 · {name} · 130 pictures"
    assert reply["versions"][0]["season"] == new_id and reply["versions"][0]["seasons_included"] == [new_id]


def test_the_page_builds_the_picked_season():
    js = (WEB / "dataset.js").read_text(encoding="utf-8")
    assert "season: data.plan.season" in js and "pickedSeason(true)" in js and "locked_reason" in js
    # a sidebar season with too few pictures does not leave the screen on a greyed-out button: it opens on All seasons
    assert "if (opening && buildSeason !== 'all' && data.plan.locked_reason)" in js and "{ season: 'all' }" in js
