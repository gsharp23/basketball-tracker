"""The Game Library as the design draws it (03): every season's games as cards (or a table), newest season first,
with status chips that filter them. The words for each game come from web/library_state.js, run here with node.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_game_library_design.py
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "games.html").read_text(encoding="utf-8")
JS = (WEB / "games.js").read_text(encoding="utf-8")
STATE = WEB / "library_state.js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(expression):
    """The JSON value of one expression, with library_state.js loaded."""
    script = f"const L = require({json.dumps(str(STATE))}); console.log(JSON.stringify({expression}));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


def game(**fields):
    base = {"stem": "Team-A_2026-11-17", "current": 1, "done": False, "video": {}, "steps": [
        {"key": "downloads"}, {"key": "court"}, {"key": "colab"}, {"key": "detections"}, {"key": "reviewed"}, {"key": "stats"}]}
    base.update(fields)
    return json.dumps(base)


@needs_node
def test_each_game_lands_in_one_of_the_five_places():
    cases = [
        (game(done=True), "done"),
        (game(video={"scheduled": True}), "upcoming"),
        (game(video={"state": "downloading", "active": True}), "processing"),
        (game(video={}), "notdl"),
        (game(current=2), "review"),                   # mark the court: waits on the coach
        (game(current=4), "review"),                   # check the detections
        (game(current=3), "processing"),               # Colab is working on it
    ]
    for text, expected in cases:
        assert run(f"L.libraryState({text})") == expected, text


@needs_node
def test_the_percent_is_only_what_was_said():
    assert run("L.libraryPercent(" + game(current=3, steps=[{}, {}, {"key": "colab", "detail": "Colab 57% through"}]) + ")") == 57
    assert run("L.libraryPercent(" + game(current=3) + ")") is None          # nobody said: no number made up
    assert run("L.libraryNote(" + game(done=True) + ", 'done')") == "Stats final"
    assert run("L.libraryNote(" + game(current=2) + ", 'review')") == "Mark the court"


@needs_node
def test_a_finished_game_opens_on_its_stats_and_others_on_the_game():
    assert run("L.libraryHref(" + game(done=True) + ", 'done')") == "stats.html?game=Team-A_2026-11-17"
    href = run("L.libraryHref(" + game(current=4, next={"url": "game.html?game=x#detections"}) + ", 'review')")
    assert href == "game.html?game=Team-A_2026-11-17#detections"


@needs_node
def test_seasons_are_grouped_newest_first_with_their_record():
    games = json.dumps([
        {"season_id": "2025-26", "date": "2025-12-01", "result": "W"},
        {"season_id": "2026-27", "date": "2026-12-01", "result": "L"},
        {"season_id": "2026-27", "date": "2026-11-10", "result": "W"},
        {"season_id": "unassigned", "date": ""},
    ])
    seasons = json.dumps([{"id": "2026-27", "name": "2026-27"}, {"id": "2025-26", "name": "2025-26"}])
    groups = run(f"L.libraryGroups({games}, {seasons}).map(g => [g.label, g.sub, g.games.map(x => x.date)])")
    assert groups == [["2026–27 Season", "2 games · 1–1", ["2026-11-10", "2026-12-01"]],
                      ["2025–26 Season", "1 game · 1–0", ["2025-12-01"]],
                      ["Not in a season", "1 game", [""]]]
    assert run("L.LIBRARY_CHIPS.map(c => c[1])") == ["All games", "Ready for review", "Processing", "Not downloaded", "Done", "On Drive", "Upcoming"]


def test_the_page_has_the_designs_parts():
    for ident in ("games-line", "gl-chips", "gl-view-grid", "gl-view-list", "gl-groups", "new-hidden", "colab-line"):
        assert f'id="{ident}"' in HTML, ident
    assert '<h1 class="gl-title">Game Library</h1>' in HTML
    assert '<link rel="stylesheet" href="library.css">' in HTML and '<script src="library_state.js"></script>' in HTML
    assert "const TABLE_HEAD = ['Date', 'Opponent', 'Site', 'Result', 'Status', 'Where', 'Model'];" in JS
    assert "remembered('library-view')" in JS                     # cards or table, kept for the next visit
    assert re.search(r"renderHeader\('(games|library)'\)|renderSidebar\('(games|library)'\)", JS)
