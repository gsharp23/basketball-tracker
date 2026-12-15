"""Final review, the sixth tab of a game (src/final_review.py, src/api_final.py, web/final.html): the coach's tags
matched against the AI's shots one moment at a time, a decision for each difference, then the final stats locked.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_final_review.py
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import config          # noqa: E402
import final_review    # noqa: E402

WEB = ROOT / "web"
HTML = (WEB / "final.html").read_text(encoding="utf-8")
JS = (WEB / "final.js").read_text(encoding="utf-8")


def side(made=True, worth=2, team="white", number="3", kind="jump shot"):
    return {"made": made, "worth": worth, "team": team, "number": number, "kind": kind}


def test_two_sides_that_agree_match():
    assert final_review.compare(side(), side()) == []
    assert final_review.compare(None, None) == []


def test_a_shot_only_one_side_saw_differs():
    assert final_review.compare(None, side()) == ["not in your tags"]
    assert final_review.compare(side(), None) == ["the AI saw no shot"]


def test_what_differs_is_named():
    assert final_review.compare(side(made=True), side(made=False)) == ["made or missed"]
    assert final_review.compare(side(worth=3), side(worth=2)) == ["2 or 3"]
    assert final_review.compare(side(number="3"), side(number="5")) == ["shooter"]


def test_what_the_ai_cannot_know_is_not_held_against_the_tag():
    # Free throws: the AI cannot tell one, so the points are not compared. An unknown shooter is not a difference.
    assert final_review.compare(side(kind="free throw", worth=1), side(worth=2)) == []
    assert final_review.compare(side(), side(number=None)) == []


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


def test_the_lock_is_kept_per_game_and_unlock_keeps_the_decisions(data_dir):
    stem = "Team-A_2026-11-17"
    assert final_review.locked(stem) is False and final_review.locked("") is False
    final_review.save(stem, {"decisions": {"p1": {"use": "ai"}}, "locked": True})
    assert final_review.locked(stem) is True
    final_review.unlock(stem)
    saved = final_review.load(stem)
    assert saved["locked"] is False and saved["decisions"] == {"p1": {"use": "ai"}} and saved["unlocked_at"]


def test_a_damaged_record_reads_as_nothing_decided(data_dir):
    stem = "Team-A_2026-11-17"
    (data_dir / stem).mkdir()
    (data_dir / stem / final_review.RECORD).write_text("{oops", encoding="utf-8")
    assert final_review.load(stem) == {"decisions": {}} and final_review.locked(stem) is False


def test_the_page_has_the_designs_parts_and_unlocking_asks_first():
    assert '<h1 class="gm-title">Final review</h1>' in HTML and 'id="game-tabs"' in HTML
    assert "fillGameTabs(" in JS and "'final'" in JS
    assert "confirm('Unlock the final stats?" in JS
    assert "'/moments/' + enc(moment.key), { use: use" in JS
    for words in ("Use mine", "Use AI", "Fix on Game Footage"):
        assert words in HTML + JS, words
    asked = set(re.findall(r"byId\('([^']+)'\)", JS))
    assert asked <= set(re.findall(r'\bid="([^"]+)"', HTML)), sorted(asked - set(re.findall(r'\bid="([^"]+)"', HTML)))


def test_a_locked_game_counts_in_the_season_even_with_flags_open():
    library = (ROOT / "src" / "library.py").read_text(encoding="utf-8")
    assert "if not final_review.locked(stem)]" in library
    dashboard = (ROOT / "src" / "dashboard.py").read_text(encoding="utf-8")
    assert '"api_final"' in dashboard
