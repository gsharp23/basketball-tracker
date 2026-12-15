"""SCS Training and Random Games choose which games the next detector version is built from (src/training_plan.py).

The rules that keep the scores comparable: with nothing chosen a build is unchanged; the locked test pictures and
the game kept for testing are never taken away; a game left out, or a kind of game the training mix leaves out,
is not trained on. The plan file goes to a temporary folder here, never the coach's.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_training_plan.py
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import training_plan as plan_file   # noqa: E402
import training_versions as tv      # noqa: E402


def entries(game, frames):
    return [{"game": game, "frame": frame} for frame in frames]


PICTURES = entries("Team-A_2026-11-17", [1, 2]) + entries("Team-B_2026-12-01", [3]) + entries("Random-1", [4, 5])
KINDS = {"Team-A_2026-11-17": "scs", "Team-B_2026-12-01": "scs", "Random-1": "random"}


def plan(**changes):
    base = {"left_out": [], "mix": "both", "scs_share": 70, "random": []}
    base.update(changes)
    return base


def games_of(kept):
    return sorted({entry["game"] for entry in kept})


def test_nothing_chosen_changes_nothing():
    assert plan_file.keep_for_build(PICTURES, plan=plan(), kinds=KINDS) == PICTURES


def test_a_game_left_out_is_not_trained_on():
    kept = plan_file.keep_for_build(PICTURES, plan=plan(left_out=["Team-B_2026-12-01"]), kinds=KINDS)
    assert games_of(kept) == ["Random-1", "Team-A_2026-11-17"]


def test_the_training_mix_keeps_one_kind():
    assert games_of(plan_file.keep_for_build(PICTURES, plan=plan(mix="scs"), kinds=KINDS)) == ["Team-A_2026-11-17", "Team-B_2026-12-01"]
    assert games_of(plan_file.keep_for_build(PICTURES, plan=plan(mix="other"), kinds=KINDS)) == ["Random-1"]


def test_the_test_pictures_and_the_test_game_always_stay():
    test_ids = {tv.picture_id({"game": "Team-B_2026-12-01", "frame": 3})}
    kept = plan_file.keep_for_build(PICTURES, test_ids=test_ids, plan=plan(left_out=["Team-B_2026-12-01"], mix="other"), kinds=KINDS)
    assert {"game": "Team-B_2026-12-01", "frame": 3} in kept
    kept = plan_file.keep_for_build(PICTURES, test_game="Team-A_2026-11-17", plan=plan(left_out=["Team-A_2026-11-17"]), kinds=KINDS)
    assert games_of(kept) == ["Random-1", "Team-A_2026-11-17", "Team-B_2026-12-01"]


@pytest.fixture
def training_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tv, "training_dir", lambda: tmp_path)
    return tmp_path


def test_the_plan_is_saved_and_checked(training_dir):
    assert plan_file.load_plan() == plan()                       # no file: the defaults, nothing left out
    saved = plan_file.save_plan({"left_out": ["Team-A_2026-11-17", "Team-A_2026-11-17"], "mix": "scs", "scs_share": 60.4})
    assert saved["left_out"] == ["Team-A_2026-11-17"] and saved["mix"] == "scs" and saved["scs_share"] == 60
    assert (training_dir / "plan.json").exists()
    for wrong in ({"mix": "most"}, {"scs_share": 120}, {"scs_share": True}, {"left_out": "Team-A"}):
        with pytest.raises(plan_file.Problem):
            plan_file.save_plan(wrong)
    assert plan_file.load_plan()["mix"] == "scs"                 # a refused change leaves the plan as it was


def test_a_damaged_plan_file_reads_as_the_defaults(training_dir):
    (training_dir / "plan.json").write_text("{not json", encoding="utf-8")
    assert plan_file.load_plan() == plan()


def test_the_pages_call_the_plan():
    web = ROOT / "web"
    random_html = (web / "random.html").read_text(encoding="utf-8")
    random_js = (web / "random.js").read_text(encoding="utf-8")
    assert "/api/training/plan" in random_js and ("renderSidebar('random')" in random_js or "renderHeader('random')" in random_js)
    # No "Use in next build" button: a tick saves by itself, and a tick now means "leave this video out".
    assert "Use in next build" not in random_html + random_js and 'id="random-save"' not in random_html
    assert "Leave out" in random_html and "left_out" in random_js
    # SCS Training is gone: its two controls are a card on Model Training (improve_games.js), an old link lands there.
    assert not (web / "scs.js").exists() and "improve.html#games" in (web / "scs.html").read_text(encoding="utf-8")
    games_js = (web / "improve_games.js").read_text(encoding="utf-8")
    improve_html = (web / "improve.html").read_text(encoding="utf-8")
    assert "/api/training/plan" in games_js and "left_out" in games_js and "test_game" in games_js
    assert 'id="games"' in improve_html and 'id="test-game"' in improve_html and '<script src="improve_games.js">' in improve_html
    # Training Film has no "Add a training video" form any more: the list comes from the Drive folder by itself
    # (tests/test_training_film.py), and the level is set on each video's own page.
    assert 'id="add-form"' not in random_html and "Model Training Games" in random_html
