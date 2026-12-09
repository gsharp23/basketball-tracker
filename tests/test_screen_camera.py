"""Shot review (web/camera.html, camera.js, camera.css), the game's step 5, as the design draws it (01c).

The head: back link, title and line, the score, the six game tabs. One card under it: the video with its boxes, the
playback bar (track with a dot per shot or suggestion, the buttons, the speed, the clock, full screen, the keys), and
the review queue on the right (hidden and shown with the side-panel button): the current suggestion with Accept,
Fix and Reject, the fix-in-place chips, + Made / + Miss (they open Tags), the list of shots and suggestions in game
order, and Mark the game reviewed. Text and markup only: no browser.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "camera.html").read_text(encoding="utf-8")
JS = (WEB / "camera.js").read_text(encoding="utf-8")
CSS = (WEB / "camera.css").read_text(encoding="utf-8")


def ids(text):
    return set(re.findall(r'\bid="([^"]+)"', text))


def test_the_head_has_the_title_the_score_and_the_six_game_tabs():
    head = HTML[HTML.index('id="cam-head"'):HTML.index('id="not-ready"')]
    assert '<h1 class="sr-title">Shot review</h1>' in head
    assert head.index('id="head-score"') < head.index('id="game-tabs"')
    assert "fillGameTabs(" in JS and "'review'" in JS


def test_the_score_is_from_the_game_or_a_dash():
    for ident in ("score-us", "score-them", "score-us-name", "score-them-name"):
        assert ident in ids(HTML), ident
    assert not re.search(r'id="score-(us|them)">\d', HTML)          # never a number written into the page


def test_the_playback_bar_has_the_track_the_buttons_the_speed_and_the_keys():
    bar = HTML[HTML.index('id="bar"'):HTML.index('id="queue"')]
    buttons = dict(re.findall(r'id="(back5|frame-back|frame-fwd|fwd5|prev-shot|next-shot)"[^>]*>([^<]+)<', bar))
    assert buttons == {"back5": "-5s", "frame-back": "◀ Frame", "frame-fwd": "Frame ▶", "fwd5": "+5s",
                       "prev-shot": "◀ Prev", "next-shot": "Next ▶"}
    for ident in ("track", "marks", "play", "speed", "clock", "full-screen", "keys"):
        assert ident in ids(bar), ident


def test_the_queue_panel_in_the_order_of_the_design():
    queue = HTML[HTML.index('id="queue"'):]
    order = ["q-count", "panel-hide", "q-card", "accept", "fix", "reject", "q-fix", "add-made", "add-miss", "s-reject-rest", "q-items", "mark-done"]
    places = [queue.index('id="%s"' % ident) for ident in order]
    assert places == sorted(places)
    assert "srCols" not in CSS and "grid-template-columns: minmax(0, 1fr) 360px" in CSS      # shown: the design's 360px panel


def test_everything_the_screen_did_is_still_wired():
    for call in ("'/accept', { id: shot.id, on: true }", "deleteJSON(tagBase() + '/shots/' + shot.id)",
                 "putJSON(tagBase() + '/shots/' + cam.current.id, { changes: changes, watching: watching() })",
                 "'/suggestion', body)", "{ action: 'reject_rest' }", "'/done', { done: !cam.review.done }",
                 "location.href = tagLink({ made: '1' })", "location.href = tagLink({ made: '0' })",
                 "tagLink({ shot: String(cam.current.id), t: String(shotTime(cam.current).toFixed(2)) })", "from: 'camera'",
                 "byId('not-ready').hidden = false"):
        assert call in JS, call
    for name in ("accept", "fix", "reject", "add-made", "add-miss", "s-reject-rest", "mark-done", "ed-made", "ed-kind",
                 "ed-period", "panel-hide", "panel-show", "full-screen"):
        assert "byId('%s').addEventListener('click'" % name in JS, name


def test_the_page_keeps_its_styles_in_its_own_file():
    assert '<link rel="stylesheet" href="camera.css">' in HTML and 'href="app.css"' in HTML
    assert "<style>" not in HTML and '<script src="camera.js"></script>' in HTML


def test_the_ids_the_script_asks_for_are_in_the_page():
    asked = set(re.findall(r"byId\('([^']+)'\)", JS))
    assert asked <= ids(HTML), sorted(asked - ids(HTML))
