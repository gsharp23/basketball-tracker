"""The game-flow redesign, stage 1: the menu (Home with the six game steps under it, Games, Training, Settings),
Home (Season, the 12-slot roster, the season's stats) and the workflow page each step opens. Static checks of
web/*.html and *.js, plus the server side (step 1 now opens Games)."""
from pathlib import Path

from src import pipeline

WEB = Path(__file__).resolve().parents[1] / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


def test_six_game_steps_sit_under_home_in_the_menu():
    app = read("app.js")
    assert "const GAME_STEPS = ['Downloads', 'Mark the court', 'Colab processing', 'Check detections', 'Reviewed', 'Stats'];" in app
    assert "function gameStepLinks(active)" in app and "'workflow.html?step=' + number" in app
    assert "if (link[0] === 'home') tabs.push(gameStepLinks(active));" in app
    # Games carries a NEW badge until it has been opened once.
    assert "'NEW'" in app and "remember('seen-games', '1')" in app
    # The game screens light Games; the season screens light Home.
    aliases = app[app.index("const SIDEBAR_ALIASES"):app.index("// Screens that keep the slim top bar")]
    for screen in ("camera: 'games'", "game: 'games'", "stats: 'games'", "workflow: 'home'", "players: 'home'"):
        assert screen in aliases, screen


def test_the_six_steps_match_the_pipeline():
    assert [pipeline.step_url(key, "x").split("?")[0].split("#")[0] for key in ("downloads", "court", "colab", "detections", "reviewed", "stats")] == \
        ["games.html", "game.html", "game.html", "game.html", "camera.html", "stats.html"]
    assert pipeline.BUTTONS["downloads"] == "Open Games"


def test_home_is_the_season_roster_and_stats_and_the_cut_parts_are_gone():
    html, js = read("home.html"), read("home.js")
    for gone in ("pipe-strip", "next-up", "sched-filters", "schedule-rows", "sum-cards", "new-hidden"):
        assert gone not in html and gone not in js, gone
    assert 'id="roster-grid"' in html and 'id="team-tiles"' in html and 'id="player-panel"' in html and 'id="roster-flags"' in html
    assert "const SLOTS = 12;" in js
    assert "'/api/seasons/' + encodeURIComponent(season) + '/players'" in js and "/summary'" in js
    # Saving sends the team name, squads and merges back unchanged, so editing names never loses them.
    assert "name: old.name || '', players: read.players, squads: old.squads || {}, merges: old.merges || {}" in js
    assert "putJSON('/api/seasons/' + encodeURIComponent(home.season), { roster: roster })" in js
    # The numbers the AI read that no roster player explains are flagged.
    assert "home.players.unmatched" in js and "not on the roster" in js
    # Home is one season: "All videos" is not offered on it.
    assert "pickedSeason(false)" in js and "option.value === ALL_VIDEOS" in js


def test_unknown_numbers_never_show_as_zero():
    js = read("home.js")
    assert "fmtPct(pair.pct) : '—'" in js and "'—'" in js


def test_workflow_page_lists_the_games_at_one_step_full_width():
    html, js = read("workflow.html"), read("workflow.js")
    assert 'class="train-main wf-main"' in html and 'id="wf-cards"' in html and 'src="sched.js"' in html
    assert "Number(urlParam('step'))" in js and "Math.min(6, Math.max(1" in js
    assert "if (step === 6) return game.done || game.current === 6;" in js
    assert "!game.done && game.current === step" in js
    # Games not played yet are one line, not a card each.
    assert "not played yet: each one joins this step" in js
    css = read("app.css")
    assert ".wf-main { padding-left: 0; padding-right: 0;" in css
