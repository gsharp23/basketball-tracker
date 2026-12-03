"""The Camera screen (web/camera.html, step 5 Reviewed) after the "06 Reviewed" restyle (2026-12-02).

One row of page head (the title, the score of the game, Review · Capture · Stats), the video with the state and the
frame over it, a playback bar (a track with one dot per shot or suggestion, the buttons, the speed, the keys), and
the review queue: the current shot or suggestion with Accept / Fix / Reject and the fix in place chips, + Made and
+ Miss, then every shot and every waiting suggestion in game order. Text checks only: the page is not opened here.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "camera.html").read_text(encoding="utf-8")
JS = (WEB / "camera.js").read_text(encoding="utf-8")
MAIN = HTML[HTML.index("<main"):HTML.index("</main>")]


def block(start, end):
    """The page between two markers, so a check looks at one part of it."""
    return MAIN[MAIN.index(start):MAIN.index(end, MAIN.index(start))]


def test_every_id_the_script_asks_for_is_on_the_page():
    asked = set(re.findall(r"byId\('([\w-]+)'\)", JS))
    for group in re.findall(r"\[((?:'[\w-]+',?\s*)+)\]\.forEach\(function \(id\)", JS):
        asked |= set(re.findall(r"'([\w-]+)'", group))
    for name in re.findall(r"setOn\('([\w-]+)'", JS):
        asked.add(name)
    on_page = set(re.findall(r'id="([\w-]+)"', HTML))
    assert asked and not asked - on_page, sorted(asked - on_page)


def test_the_ids_of_the_screen_before_the_restyle_are_all_still_there():
    for name in ("site-header", "back-link", "cam-line", "link-stats", "not-ready", "not-ready-text", "cam", "stage", "video",
                 "boxes", "cam-state", "cam-frame", "caption", "track", "played", "marks", "head", "back5", "frame-back",
                 "play", "frame-fwd", "fwd5", "prev-shot", "next-shot", "speed", "clock", "q-count", "q-card", "q-eyebrow",
                 "q-what", "q-sub", "accept", "fix", "reject", "ed-made", "ed-kind", "ed-period", "add-made", "add-miss",
                 "s-box", "s-reject-rest", "s-items", "q-items", "mark-done", "done-words"):
        assert 'id="%s"' % name in HTML, name


def test_the_head_is_one_row_title_score_and_three_tabs():
    head = block('id="cam-head"', 'id="not-ready"')
    assert head.index('id="back-link"') < head.index("Review queue") < head.index('id="cam-line"')
    assert head.index('id="cam-line"') < head.index('class="head-score"') < head.index('class="view-tabs"')
    tabs = re.findall(r'<a ([^>]*)>([^<]+)</a>', head[head.index('class="view-tabs"'):])
    assert [words for attrs, words in tabs] == ["Review", "Capture", "Stats"]
    assert 'class="on"' in tabs[0][0] and 'href="camera.html"' in tabs[0][0] and 'aria-current="page"' in tabs[0][0]
    assert 'href="tag.html"' in tabs[1][0] and 'class="on"' not in tabs[1][0]
    assert 'href="stats.html"' in tabs[2][0] and 'class="on"' not in tabs[2][0]


def test_the_tabs_and_the_back_link_carry_the_game():
    assert "byId('back-link').href = 'game.html?game=' + enc(cam.stem)" in JS
    assert "byId('tab-review').href = withParams('camera.html', { game: cam.stem })" in JS
    assert "byId('tab-capture').href = withParams('tag.html', { game: cam.stem })" in JS
    assert "byId('link-stats').href = 'stats.html?game=' + enc(cam.stem)" in JS


def test_the_score_is_from_the_game_or_a_dash_never_a_number_in_the_page():
    score = block('class="head-score"', "</nav>")
    score = score[:score.index("<nav")]
    assert 'class="side us"' in score and 'class="points"' in score and 'class="dash"' in score
    assert score.count('class="name"') == 2 and score.count('class="sub"') == 2
    assert not re.search(r">\s*\d+\s*<", score)                      # no points written into the page itself
    assert "info.score_us" in JS and "info.score_them" in JS and "cam.points[setup.our_team]" in JS
    assert "us == null ? NO_SCORE : String(us)" in JS and "them == null ? NO_SCORE : String(them)" in JS
    assert "const NO_SCORE = '\\u2014'" in JS
    assert "'Tagged shots so far'" in JS and "'No score yet'" in JS   # a tally of tags is said to be one


def test_the_stage_has_the_state_the_frame_the_caption_and_the_boxes():
    stage = block('id="stage"', 'id="bar"')
    for name in ("video", "boxes", "cam-state", "cam-frame", "caption"):
        assert 'id="%s"' % name in stage, name
    assert stage.index('id="cam-state"') < stage.index('id="cam-frame"') < stage.index('id="caption"')
    assert "'Paused' + (cam.shooterShown ? ' · shooter highlighted' : '')" in JS and "'Playing'" in JS
    assert "cam.shooterShown = shown" in JS                           # said only when a box is really drawn as the shooter


def test_the_playback_bar_has_the_track_the_buttons_the_speed_and_the_keys():
    bar = block('id="bar"', "<aside")
    assert bar.index('id="track"') < bar.index('id="controls"') < bar.index('id="keys"')
    for name in ("played", "marks", "head"):
        assert 'id="%s"' % name in bar[:bar.index('id="controls"')], name
    order = ["back5", "frame-back", "play", "frame-fwd", "fwd5", "prev-shot", "next-shot", "speed", "clock"]
    places = [bar.index('id="%s"' % name) for name in order]
    assert places == sorted(places)
    words = dict(re.findall(r'<button class="btn [^"]*" type="button" id="([\w-]+)"[^>]*>([^<]+)</button>', bar))
    assert words == {"back5": "−5s", "frame-back": "◀ Frame", "play": "▶", "frame-fwd": "Frame ▶", "fwd5": "+5s",
                     "prev-shot": "◀ Prev", "next-shot": "Next ▶"}
    assert 'class="btn btn-red play"' in bar
    speed = bar[bar.index('id="speed"'):bar.index('id="clock"')]
    assert re.findall(r'data-v="([\d.]+)"', speed) == ["0.5", "1", "1.5", "2"] and 'data-v="1" class="on"' in speed
    assert '<div class="key-line" id="keys">' in bar
    keys = bar[bar.index('id="keys"'):]
    assert re.findall(r'<span class="kbd">([^<]+)</span>', keys) == ["Space", "←", "→", ",", ".", "P", "N", "A", "F", "R"]


def test_the_keys_in_the_hint_line_are_the_keys_the_script_listens_for():
    actions = JS[JS.index("const actions = {"):JS.index("const action = actions[key]")]
    for key in ("' ': togglePlay", "ArrowLeft:", "ArrowRight:", "',':", "'.':", "n:", "p:", "a: accept", "f: fix", "r: reject"):
        assert key in actions, key
    assert len(re.findall(r"(?:'[^']+'|\w+):", actions)) == 10       # no new shortcut came with the restyle


def test_one_dot_per_shot_or_suggestion_and_a_click_goes_there():
    marks = JS[JS.index("function drawMarks()"):JS.index("function scrubTo(")]
    assert "items().map(" in marks and "pick(item, true)" in marks and "'mk ' + itemKind(item)" in marks
    assert "return itemPending(item) ? 'pending' : item.shot.made ? 'made' : 'miss';" in JS
    for kind, colour in (("made", "var(--green)"), ("pending", "var(--amber-soft)"), ("miss", "#8a8a93")):
        rule = re.search(r"\.track \.mk\.%s \{([^}]*)\}" % kind, HTML).group(1)
        assert colour in rule, kind
    assert "function nextShot(direction)" in JS and "byId('prev-shot').addEventListener('click', function () { nextShot(-1); });" in JS


def test_the_queue_panel_in_the_order_of_the_mockup():
    queue = MAIN[MAIN.index("<aside"):MAIN.index("</aside>")]
    order = ['class="panel-title"', 'id="q-count"', 'id="q-eyebrow"', 'id="q-what"', 'id="q-sub"', 'id="accept"', 'id="fix"',
             'id="reject"', 'id="ed-made"', 'id="ed-kind"', 'id="ed-period"', "Fix opens capture", 'id="add-made"',
             'id="add-miss"', "Shots · chronological", 'id="s-reject-rest"', 'id="q-items"', 'id="mark-done"']
    places = [queue.index(mark) for mark in order]
    assert places == sorted(places)
    assert 'class="btn btn-green" type="button" id="accept"' in queue and 'class="btn btn-fix" type="button" id="fix"' in queue
    assert 'class="btn btn-outline" type="button" id="reject"' in queue
    assert 'class="btn btn-green" type="button" id="add-made"' in queue and 'class="btn btn-outline" type="button" id="add-miss"' in queue
    assert re.findall(r'data-v="(\w+)"', queue[queue.index('id="ed-made"'):queue.index('id="ed-period"')]) == ["1", "0", "2", "3", "ft"]


def test_the_pill_counts_what_is_really_waiting():
    assert "cam.review.counts.pending + (cam.review.counts.suggestions || 0)" in JS
    assert "left ? left + ' to review' : plural(cam.shots.length, 'shot')" in JS


def test_shots_and_suggestions_are_one_list_in_game_order_with_their_buttons():
    assert "return list.sort(function (a, b) { return a.time - b.time; });" in JS
    assert "item.sug ? suggestionRow(item.sug) : shotRow(item.shot)" in JS
    row = JS[JS.index("function suggestionRow("):JS.index("function drawList()")]
    for words in ("'Accept'", "'Made'", "'Missed'", "'Reject'", "'Pending · ' + sureWords(s)"):
        assert words in row, words
    shot = JS[JS.index("function shotRow("):JS.index("function suggestionRow(")]
    assert "'Pending'" in shot and "'Tagged'" in shot and "'Accepted'" in shot
    assert ".q-item.on { background: var(--red-bg); border-left-color: var(--red); }" in HTML


def test_everything_the_screen_did_is_still_wired():
    for call in ("'/accept', { id: cam.current.id, on: true }", "deleteJSON(tagBase() + '/shots/' + cam.current.id)",
                 "putJSON(tagBase() + '/shots/' + cam.current.id, { changes: changes, watching: watching() })",
                 "'/suggestion', body)", "{ action: 'reject_rest' }", "'/done', { done: !cam.review.done }",
                 "location.href = tagLink({ made: '1' })", "location.href = tagLink({ made: '0' })",
                 "tagLink({ shot: String(cam.current.id), t: String(shotTime(cam.current).toFixed(2)) })", "from: 'camera'",
                 "byId('not-ready').hidden = false"):
        assert call in JS, call
    for name in ("accept", "fix", "reject", "add-made", "add-miss", "s-reject-rest", "mark-done", "ed-made", "ed-kind", "ed-period"):
        assert "byId('%s').addEventListener('click'" % name in JS, name


def test_the_page_keeps_its_own_styles_and_the_shared_ones_come_from_app_css():
    style = HTML[HTML.index("<style>"):HTML.index("</style>")]
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for shared in ("\n.view-tabs {", "\n.head-score {", "\n.kbd {", "\n.key-line {", "\n.panel-title {"):
        assert shared not in style, shared                            # used from app.css, never defined again here
        assert shared in css, shared
    assert 'href="app.css"' in HTML and '<script src="camera.js"></script>' in HTML
