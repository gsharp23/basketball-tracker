"""The game-flow redesign, stage 1: the menu (Home with the six game steps under it, Games, Training, Settings),
Home (Season, the 12-slot roster, the season's stats) and the workflow page each step opens. Static checks of
web/*.html and *.js, plus the server side (step 1 now opens Games)."""
from pathlib import Path

from src import pipeline

WEB = Path(__file__).resolve().parents[1] / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


def test_the_menu_is_the_designs_home_schedule_library_training_settings():
    app = read("app.js")
    assert "const GAME_STEPS = ['Downloads', 'Mark the court', 'Colab processing', 'Check detections', 'Reviewed', 'Stats'];" in app
    assert "[['home', 'Home', 'home.html'], ['library', 'Game Library', 'games.html']" in app
    assert "['training', 'Model Training', 'improve.html']" in app
    # SCS Training is not a screen any more: its two controls are on Model Training
    assert "const TRAINING_SUBS = [['random', 'Training Film', 'random.html']];" in app and "'SCS Training'" not in app
    # Under Home: the season's games, each opening its Game Stats tab, the open game lit.
    assert "function fillSideSchedule(list, season, openStem)" in app and "withParams('stats.html', { game: game.stem })" in app
    assert "'/api/pipeline/side'" in app and "game.stem === openStem" in app
    # The menu folds to a strip and stays folded, remembered.
    assert "remember('menu-folded'" in app and "'Show side panel' : 'Hide side panel'" in app
    # The game screens light Home; the Games page is the Game Library; Training's screens light Model Training.
    aliases = app[app.index("const SIDEBAR_ALIASES"):app.index("const GAME_SCREENS")]
    for screen in ("camera: 'home'", "game: 'home'", "stats: 'home'", "tag: 'home'", "review: 'home'", "games: 'library'", "annotate: 'training'"):
        assert screen in aliases, screen
    css = read("app.css")
    assert "flex: 0 0 232px; width: 232px" in css and ".side-bar.folded { flex-basis: 64px; width: 64px" in css


def test_the_menu_schedule_comes_from_the_cheap_side_answer(tmp_path):
    rows = [{"date": "2026-11-17", "stem": "g1", "opponent": "Team A", "home": True},
            {"date": "2026-11-13", "stem": None, "opponent": "Team B", "home": False}]
    games = pipeline.side_games(rows)
    assert [game["title"] for game in games] == ["@ Team B", "vs Team A"]
    assert games[0]["date_words"] == "Nov 13" and games[0]["stem"] and games[1]["stem"] == "g1"


def test_the_six_steps_match_the_pipeline():
    assert [pipeline.step_url(key, "x").split("?")[0].split("#")[0] for key in ("downloads", "court", "colab", "detections", "reviewed", "stats")] == \
        ["games.html", "game.html", "game.html", "game.html", "footage.html", "stats.html"]
    assert pipeline.BUTTONS["downloads"] == "Open Games"


def test_home_is_the_season_roster_and_stats_and_the_cut_parts_are_gone():
    html, js = read("home.html"), read("home.js")
    for gone in ("pipe-strip", "next-up", "sched-filters", "schedule-rows", "sum-cards", "new-hidden"):
        assert gone not in html and gone not in js, gone
    assert 'id="roster-grid"' in html and 'id="team-tiles"' in html and 'id="player-panel"' in html and 'id="roster-flags"' in html
    # The design's order: Season stats, then the roster beside the shot chart, then the season schedule.
    assert html.index('id="season-stats"') < html.index('id="roster-card"') < html.index('id="player-panel"') < html.index('id="schedule"')
    assert "const ROSTER_HEAD = ['#', 'Player', 'GP', 'PTS', 'PPG', 'FG', '3P', 'FT'];" in js
    assert 'id="roster-add"' in html and "Add player" in html and 'id="month-chips"' in html
    assert "'All dates · ' + games.length" in js and "'/api/pipeline?season='" in js
    assert "'/api/seasons/' + encodeURIComponent(season) + '/players'" in js and "/summary'" in js
    # Saving sends the team name, squads and merges back unchanged, so editing names never loses them.
    assert "name: old.name || '', players: read.players, squads: old.squads || {}, merges: old.merges || {}" in js
    assert "putJSON('/api/seasons/' + encodeURIComponent(home.season), { roster: roster })" in js
    # The numbers the AI read that no roster player explains are flagged.
    assert "home.players.unmatched" in js and "not on the roster" in js
    # Home is one season: "All videos" falls back to the current season.
    assert "pickedSeason(false)" in js


def test_unknown_numbers_never_show_as_zero():
    js = read("home.js")
    assert "pair && pair.tried ? pair.made + '–' + pair.tried : '—'" in js and "'—'" in js
    assert "pair && pair.tried ? (Math.round(1000 * pair.made / pair.tried) / 10).toFixed(1) + '%' : '—'" in js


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
