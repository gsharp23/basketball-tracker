"""Game stats as the design draws it (01a): the box score by quarter, both teams' box scores, and the opponent's
roster & colours card that is saved to the team so the next game against them starts with it.

Backend: shot_chart.quarters, the opponent's names in their box score, library's jersey colours on a team, and
GET /api/stats/<stem>/opponent (last_game_against). Page: the markup and the calls the card makes.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_game_stats_design.py
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import api_stats       # noqa: E402
import config          # noqa: E402
import library         # noqa: E402
import shot_chart      # noqa: E402

WEB = ROOT / "web"
HTML = (WEB / "stats.html").read_text(encoding="utf-8")
JS = (WEB / "stats.js").read_text(encoding="utf-8")


def shot(us, period, made=True, worth=2, kind="jump shot"):
    return {"us": us, "period": period, "made": made, "worth": worth, "kind": kind}


# ---------------------------------------------------------------- the quarters

def test_quarters_add_up_each_teams_points_by_period():
    rows = [shot(True, "1"), shot(True, "1", worth=3), shot(False, "1"), shot(True, "2", made=False),
            shot(False, "3", kind="free throw"), shot(True, "4", kind="free throw"), shot(False, "4", worth=3)]
    q = shot_chart.quarters(rows)
    assert q["periods"] == ["1", "2", "3", "4"]
    assert q["us"] == {"1": 5, "2": 0, "3": 0, "4": 1}
    assert q["them"] == {"1": 2, "2": 0, "3": 1, "4": 3}
    assert (q["us_total"], q["them_total"]) == (6, 6)


def test_quarters_add_overtime_only_when_a_shot_was_tagged_there():
    assert shot_chart.quarters([])["periods"] == ["1", "2", "3", "4"]
    q = shot_chart.quarters([shot(True, "OT2"), shot(False, "OT"), shot(True, "2")])
    assert q["periods"] == ["1", "2", "3", "4", "OT", "OT2"]
    assert q["us"]["OT2"] == 2 and q["them"]["OT"] == 2 and q["them"]["OT2"] == 0


def test_the_opponents_box_score_uses_their_saved_names():
    rows = [{"number": "21", "made": True, "worth": 2, "kind": "jump shot"}, {"number": "4", "made": False, "worth": 3, "kind": "jump shot"}]
    box = shot_chart.box_score(rows, {"21": "Player 1"})
    names = {line["number"]: line["name"] for line in box["players"]}
    assert names == {"21": "Player 1", "4": ""}


# ---------------------------------------------------------------- the team's jersey colours

@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


def test_a_team_keeps_its_jersey_colours_and_roster(data_dir):
    team_id, row = library.create_team("Team A")
    assert row["jersey"] == "" and row["our_jersey"] == ""
    library.update_team(team_id, {"jersey": "Black", "our_jersey": "white", "roster": {"30": "Player 1", "4": ""}})
    saved = library.load_teams()["teams"][team_id]
    assert saved["jersey"] == "black" and saved["our_jersey"] == "white"
    assert saved["roster"] == {"30": "Player 1", "4": ""}
    # A colour that is not one of the eight swatches is "not said", never a made-up one.
    library.update_team(team_id, {"jersey": "purple"})
    assert library.load_teams()["teams"][team_id]["jersey"] == ""
    assert library.JERSEY_COLOURS == ("white", "black", "red", "navy", "gray", "royal", "green", "gold")


def test_a_number_twice_in_the_roster_is_refused(data_dir):
    team_id, _ = library.create_team("Team B")
    with pytest.raises(library.Problem):
        library.update_team(team_id, {"roster": {"x1": "Player 1"}})


# ---------------------------------------------------------------- the game it was carried over from

def game(stem, date):
    return {"name": stem, "info": {"date": date}}


def test_the_roster_is_carried_over_from_the_newest_earlier_game(monkeypatch):
    games = [game("a", "2025-12-09"), game("b", "2026-01-10"), game("this", "2026-11-17"), game("later", "2026-12-08")]
    monkeypatch.setattr(library, "games_in", lambda team_id=None, **_: games)
    assert api_stats.last_game_against("this", "team-a", "2026-11-17") == {"stem": "b", "date": "2026-01-10"}
    # The first game of the two: the later one is the only other game, so it is named.
    assert api_stats.last_game_against("a", "team-a", "2025-12-09") == {"stem": "later", "date": "2026-12-08"}


def test_a_first_meeting_has_no_game_to_carry_over_from(monkeypatch):
    monkeypatch.setattr(library, "games_in", lambda team_id=None, **_: [game("this", "2026-11-17")])
    assert api_stats.last_game_against("this", "team-a", "2026-11-17") is None


# ---------------------------------------------------------------- the page

def ids(text):
    return set(re.findall(r'\bid="([^"]+)"', text))


def test_the_page_has_the_designs_cards_in_order():
    box = HTML.split('id="gs-box"', 1)[1]
    order = ["gs-quarters", "gs-us", "gs-them", "opp-card", "st-pbp"]
    assert [box.index('id="' + ident + '"') for ident in order] == sorted(box.index('id="' + ident + '"') for ident in order)
    for ident in ("opp-title", "opp-carried", "jersey-them", "jersey-us", "opp-slots", "opp-count", "opp-add", "opp-save", "opp-run"):
        assert ident in ids(HTML), ident
    assert ">Add slot</button>" in HTML and ">Save roster</button>" in HTML and ">Save and run Colab</button>" in HTML
    assert '<h1 class="gm-title">Game stats</h1>' in HTML


def test_the_card_reads_and_saves_the_team():
    assert "'/api/stats/' + enc(stem) + '/opponent'" in JS
    assert "putJSON('/api/teams/' + enc(opp.team.id), { roster: roster, jersey: opp.jersey, our_jersey: opp.ourJersey })" in JS
    # Save and run Colab saves first, then asks the shared question (it never sends without the coach saying yes).
    run = JS.split("byId('opp-run').addEventListener", 1)[1].split("\n});\n", 1)[0]
    assert run.index("saveOpponent()") < run.index("sendGameToColab(")
    assert "const MIN_SLOTS = 14;" in JS
    swatches = re.findall(r"\['([a-z]+)', '[A-Z][a-z]+', '#[0-9a-f]{6}'\]", JS)
    assert tuple(swatches) == library.JERSEY_COLOURS


def test_the_quarters_and_the_final_never_make_up_a_number():
    draw = JS.split("function drawQuarters()", 1)[1].split("\n}\n", 1)[0]
    # a quarter is the one typed in, else the tagged shots' points, else a dash
    assert "const value = typed !== null ? typed : fromShots;" in draw and "tagged && q[side]" in draw and "NONE" in draw
    final = JS.split("function finalOf(side)", 1)[1].split("\n}\n", 1)[0]
    assert "typed_us" in final and "return st.data.shots.length ?" in final
