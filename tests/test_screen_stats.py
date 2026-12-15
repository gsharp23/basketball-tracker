"""Game Stats, the first tab of a game (web/stats.html, web/stats.js): one page, two views.

The page head as the design draws it: back link, title, one line, the six game tabs; under it the game picker and
the switch Box score · Shot chart, which swaps only the centre. Box score is the design's: the points per quarter,
both teams' box scores (click a player to see their shots) and the opponent's roster & colours, then the
play-by-play (tests/test_game_stats_design.py has the rest); Shot chart has five shooting tiles, the filters as pills, the court and the clip
panel with its playlist. A draft banner shows while AI Review flags are open. The view is kept in the address
(stats.html?game=<stem>&view=shots). Text and markup only: no browser.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "stats.html").read_text(encoding="utf-8")
JS = (WEB / "stats.js").read_text(encoding="utf-8")


def ids(text):
    return set(re.findall(r'\bid="([^"]+)"', text))


def test_the_page_head_has_the_game_tabs_and_the_box_or_chart_switch():
    head = HTML.split('id="st-head"', 1)[1].split('id="st-sub"', 1)[0]
    assert '<h1 class="gm-title">Game stats</h1>' in head
    assert 'id="game-tabs"' in head and "fillGameTabs(stem, 'stats')" in JS
    sub = HTML.split('id="st-sub"', 1)[1].split('id="st-draft"', 1)[0]
    tabs = sub.split('id="view-tabs"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r">([^<>]+)</(?:button|a)>", tabs) == ["Box score", "Shot chart", "Heat map"]
    assert 'data-view="box"' in tabs and 'data-view="shots"' in tabs
    assert 'id="f-scope"' not in HTML and "tab-camera" not in HTML       # the scope pills and the Camera tab are cut


def test_the_picker_the_notices_and_the_draft_banner():
    sub = HTML.split('id="st-sub"', 1)[1].split('id="st-early"', 1)[0]
    assert 'id="game-pick"' in sub and 'id="st-score"' in sub
    assert 'id="st-line"' in HTML.split('id="st-head"', 1)[1].split('id="st-sub"', 1)[0]      # the line under the title
    assert '<div class="callout" id="st-early" hidden>' in HTML          # the amber Early stats notice
    assert 'id="st-empty"' in HTML and 'id="st-empty-text"' in HTML and 'id="st-season"' in HTML
    # the gate: open AI Review flags make the numbers a draft, with a link to resolve them
    assert 'id="st-draft" hidden' in HTML and "'/api/ai-review/' + encodeURIComponent(stem)" in JS.replace("enc(stem)", "encodeURIComponent(stem)")
    assert "Resolve them in AI Review" in JS


def test_both_views_are_in_the_page_and_the_view_is_kept_in_the_address():
    # Box score: the quarters first, the two teams' box scores, the opponent's roster card, the play-by-play.
    box = HTML.split('id="gs-box"', 1)[1]
    assert box.index('id="gs-quarters"') < box.index('id="gs-us"') < box.index('id="gs-them"') < box.index('id="opp-card"') < box.index('id="st-pbp"')
    assert "showPlayerShots(p.number)" in JS                              # a player's line opens that player's shots
    # Shot chart: the tiles, the filters, the court and the clip panel.
    for ident in ("st-main", "court-card", "court", "st-tiles", "st-filters", "clip-panel", "panel-video", "clip-head", "clip-fix",
                  "clip-open", "pl-title", "playlist", "pl-prev", "pl-next", "pl-count"):
        assert ident in ids(HTML), ident
    assert "urlParam('view') === 'shots' || urlParam('view') === 'heat' ? 'shots' : 'box'" in JS     # the heat map is a view of the chart
    assert "history.replaceState" in JS
    # One layout function swaps the centre.
    for ident in ("gs-box", "st-main", "st-tiles", "st-filters", "st-season"):
        assert "byId('" + ident + "').hidden" in JS, ident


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
    for ident, values in (("f-view", ["shots", "zones", "heat"]), ("f-team", ["us", "them"]), ("f-type", ["", "2PT", "3PT", "FT"]),
                          ("f-half", ["", "1st", "2nd", "OT"]), ("f-result", ["", "made", "miss"])):
        group = filters.split('id="' + ident + '"', 1)[1].split("</div>", 1)[0]
        assert re.findall(r'data-v="([^"]*)"', group) == values, ident
    assert 'id="f-game"' in filters and 'id="f-player"' in filters
    assert "byId('g-game').hidden = !season" in JS                    # a pill per game only in the season scope
    for ident in ("f-view", "f-game", "f-team", "f-type", "f-half", "f-result", "f-player"):
        assert "'" + ident + "':" in JS, ident


def test_the_court_says_what_it_shows_and_what_to_do_when_it_is_empty():
    assert "'Half court'" in JS and "plural(fg.length, 'field-goal attempt')" in JS
    assert "'Made'" in JS and "'Missed (X)'" in JS and "Zone view shades the court by FG%" in JS
    assert 'id="court-empty"' in HTML
    assert "'No shots tagged yet'" in JS and "'Review shots in Shot Review'" in JS and "withParams('camera.html', { game: stem })" in JS
    assert "'No shot matches'" in JS and "'Clear the filters'" in JS


def test_the_clip_panel_links_and_the_playlist():
    # Fix spot / # opens Tags at the shot; Open in Shot Review opens Shot Review at it (both take "shot" and "t").
    assert ">Fix spot / #</a>" in HTML and ">Open in Shot Review</a>" in HTML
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
    assert "From the tagged shots: no final score has been typed in yet." in JS     # the quarters say where they come from


def test_the_box_score_has_only_the_columns_the_reply_has():
    table = JS.split("function boxCard(side)", 1)[1].split("\n}\n", 1)[0]
    assert "['#', 'Player', 'PTS', 'FG', '3P', 'FT']" in table
    for missing in ("'MIN'", "'REB'", "'BLK'", "'PF'"):
        assert missing not in JS, missing
    assert "st.data.box[side]" in JS and "boxCard('us')" in JS and "boxCard('them')" in JS and "st.data.play_by_play" in JS


def test_the_ids_the_script_asks_for_are_in_the_page():
    asked = set(re.findall(r"byId\('([^']+)'\)", JS)) | {key for key in re.findall(r"'((?:f|roster)-[a-z]+)':", JS)}
    made_by_script = {"stats-season-pick"}
    assert asked - made_by_script <= ids(HTML), sorted(asked - made_by_script - ids(HTML))
    for kept in ("clip", "clip-video", "clip-cap", "clip-again", "clip-camera", "clip-close", "game-pick", "st-score", "st-line"):
        assert kept in ids(HTML), kept
    assert "/api/stats/games" in JS and "/api/stats/season/" in JS and "'/api/stats/' + enc(stem)" in JS
