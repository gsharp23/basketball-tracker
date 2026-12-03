"""The Stats screen (web/stats.html, web/stats.js): one page, two views.

The page head is one row: the title with the scope pills (This game / Season, and links to Team and Players), the
score, and the view tabs Box score · Shot chart · Camera. Box score has the court, the roster, the box score table and
the play-by-play; Shot chart has five shooting tiles, the filters as pills, the court and the clip panel with its
playlist. The view is kept in the address (stats.html?game=<stem>&view=shots). Text and markup only: no browser.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "stats.html").read_text(encoding="utf-8")
JS = (WEB / "stats.js").read_text(encoding="utf-8")


def ids(text):
    return set(re.findall(r'\bid="([^"]+)"', text))


def test_the_page_head_has_the_scope_pills_the_score_and_the_view_tabs():
    head = HTML.split('id="st-head"', 1)[1].split('id="st-sub"', 1)[0]
    assert '<h1 class="title st-h1">Stats</h1>' in head
    scope = head.split('id="f-scope"', 1)[1].split("</div>", 1)[0]
    assert 'data-v="game"' in scope and ">This game</button>" in scope
    assert 'data-v="season"' in scope and ">Season</button>" in scope
    # Team and Players are links to pages that exist.
    for page in re.findall(r'href="([a-z_]+\.html)', scope):
        assert (WEB / page).exists(), page
    assert 'id="link-team" href="teams.html?view=ours"' in scope and 'id="link-players" href="players.html"' in scope
    assert 'class="head-score" id="st-score"' in head
    tabs = head.split('class="view-tabs" id="view-tabs"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r">([^<>]+)</(?:button|a)>", tabs) == ["Box score", "Shot chart", "Camera"]
    assert 'data-view="box"' in tabs and 'data-view="shots"' in tabs and 'id="tab-camera" href="camera.html"' in tabs


def test_the_pickers_the_season_page_link_and_the_notices_are_still_there():
    sub = HTML.split('id="st-sub"', 1)[1].split('id="st-early"', 1)[0]
    assert 'id="game-pick"' in sub and 'href="season.html">Season page</a>' in sub and 'id="st-line"' in sub
    assert "seasonSelect(choices, scope.season, { id: 'stats-season-pick' })" in JS
    assert '<div class="callout" id="st-early" hidden>' in HTML          # the amber Early stats notice
    assert 'id="st-empty"' in HTML and 'id="st-empty-text"' in HTML and 'id="st-season"' in HTML


def test_both_views_are_in_the_page_and_the_view_is_kept_in_the_address():
    # Box score: the court, the roster, the two box scores and the play-by-play.
    for ident in ("st-main", "court-card", "court", "st-strip", "st-caption", "cap-words", "cap-camera", "st-legend", "st-note",
                  "roster-card", "roster-title", "roster", "st-tables", "tabs", "tab-box", "tab-opp", "tab-pbp", "st-behind"):
        assert ident in ids(HTML), ident
    assert ">Open clip in Camera</a>" in HTML
    # Shot chart: the tiles, the filters and the clip panel.
    for ident in ("st-tiles", "st-filters", "clip-panel", "panel-video", "clip-head", "clip-fix", "clip-open", "pl-title",
                  "playlist", "pl-prev", "pl-next", "pl-count"):
        assert ident in ids(HTML), ident
    assert "urlParam('view') === 'shots' ? 'shots' : 'box'" in JS
    assert "view: view" in JS and "scope: 'season'" in JS and "history.replaceState" in JS
    # The older address of the season totals still opens them.
    assert "urlParam('scope') === 'season' || urlParam('view') === 'season'" in JS
    # One layout function decides which parts show.
    for ident in ("st-tiles", "st-filters", "st-main", "st-tables", "st-season", "roster-card", "clip-panel"):
        assert "byId('" + ident + "').hidden" in JS, ident
    # Camera is one game's video: left out in the season scope.
    assert "byId('tab-camera').hidden = season || !stem" in JS


def test_the_five_tiles_are_counted_from_the_filtered_shots():
    tiles = HTML.split('id="st-tiles"', 1)[1].split('id="st-filters"', 1)[0]
    assert re.findall(r'id="(tile-[a-z0-9]+)"', tiles) == ["tile-fg", "tile-2pt", "tile-3pt", "tile-ft", "tile-efg"]
    assert re.findall(r'<div class="tile-label">([^<]+)</div>', tiles) == ["FG", "2PT", "3PT", "FT", "eFG%"]
    draw = JS.split("function drawTiles()", 1)[1].split("\n}\n", 1)[0]
    assert "const rows = filtered();" in draw
    assert "(madeOf(fg) + 0.5 * madeOf(threes)) / fg.length" in draw           # eFG% = (FG made + half the threes made) / FG tried
    # No attempts: a dash, written as an escape, never a made-up number.
    assert "const NONE = '\\u2014';" in JS and "value === null ? NONE : value" in JS
    assert "—" not in JS and "—" not in HTML


def test_the_filters_are_rows_of_pills_and_none_was_lost():
    filters = HTML.split('id="st-filters"', 1)[1].split('id="st-main"', 1)[0]
    assert re.findall(r'<span class="lab">([^<]+)</span>', filters) == ["View", "Game", "Team", "Type", "Half", "Result", "Player"]
    for ident, values in (("f-view", ["shots", "zones"]), ("f-team", ["us", "them"]), ("f-type", ["", "2PT", "3PT", "FT"]),
                          ("f-half", ["", "1st", "2nd", "OT"]), ("f-result", ["", "made", "miss"])):
        group = filters.split('id="' + ident + '"', 1)[1].split("</div>", 1)[0]
        assert re.findall(r'data-v="([^"]*)"', group) == values, ident
    assert 'id="f-game"' in filters and 'id="f-player"' in filters
    assert "byId('g-game').hidden = !season" in JS                    # a pill per game only in the season scope
    for ident in ("f-view", "f-game", "f-team", "f-type", "f-half", "f-result", "f-player", "roster-team"):
        assert "'" + ident + "':" in JS, ident


def test_the_court_says_what_it_shows_and_what_to_do_when_it_is_empty():
    assert "'Half court'" in JS and "plural(fg.length, 'field-goal attempt')" in JS
    assert "'Made'" in JS and "'Missed (X)'" in JS and "Zone view shades the court by FG%" in JS
    assert 'id="court-empty"' in HTML
    assert "'No shots tagged yet'" in JS and "'Review shots on Camera'" in JS and "withParams('camera.html', { game: stem })" in JS
    assert "'No shot matches'" in JS and "'Clear the filters'" in JS


def test_the_clip_panel_links_and_the_playlist():
    # Fix spot / # opens shot tagging at the shot; Open in Camera opens Camera at it (both take "shot" and "t").
    assert ">Fix spot / #</a>" in HTML and ">Open in Camera</a>" in HTML
    assert "withParams('tag.html', { game: stemOf(row), shot: String(row.id), t: shotAt(row).toFixed(2) })" in JS
    assert "withParams('camera.html', { game: stemOf(row), shot: String(row.id), t: at.toFixed(2) })" in JS
    for page, words in (("tag.js", ("urlParam('t')", "urlParam('shot')")), ("camera.js", ("urlParam('t')", "urlParam('shot')"))):
        text = (WEB / page).read_text(encoding="utf-8")
        assert all(word in text for word in words), page
    assert "Previous</button>" in HTML and ">Next" in HTML
    assert "(at + 1) + ' of ' + list.length" in JS
    assert "const BEFORE = 4, AFTER = 2;" in JS and "d.watch.url" in JS       # the clip is played from the game's own video


def test_the_score_is_only_what_the_reply_gives():
    head = JS.split("function drawGameHead()", 1)[1].split("\n}\n", 1)[0]
    assert "score.typed_us" in head and "score.typed_them" in head and "'Final score'" in head
    assert "'Tagged points so far'" in head and "'No score yet'" in head
    assert "known(value) ? String(value) : NONE" in head
    assert "'tagged pt'" in JS                                        # the box score tabs say their points are tagged ones


def test_the_box_score_has_only_the_columns_the_reply_has():
    table = JS.split("function boxTable(box)", 1)[1].split("\n}\n", 1)[0]
    assert "['Player', 'PTS', 'FG', 'FG%', '3P', '3P%', 'FT', 'FT%'].concat(tracked ? ['AST', 'TO', 'STL'] : [])" in table
    for missing in ("'MIN'", "'REB'", "'BLK'", "'PF'"):
        assert missing not in JS, missing
    assert "st.data.box.us" in JS and "st.data.box.them" in JS and "st.data.play_by_play" in JS


def test_the_ids_the_script_asks_for_are_in_the_page():
    asked = set(re.findall(r"byId\('([^']+)'\)", JS)) | {key for key in re.findall(r"'((?:f|roster)-[a-z]+)':", JS)}
    made_by_script = {"stats-season-pick"}
    assert asked - made_by_script <= ids(HTML), sorted(asked - made_by_script - ids(HTML))
    for kept in ("clip", "clip-video", "clip-cap", "clip-again", "clip-camera", "clip-close", "game-pick", "st-score", "st-line"):
        assert kept in ids(HTML), kept
    assert "/api/stats/games" in JS and "/api/stats/season/" in JS and "'/api/stats/' + enc(stem)" in JS
