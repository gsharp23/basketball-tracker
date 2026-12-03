"""The box editor (web/annotate.html) after the "05 Check detections" restyle (2026-12-02).

One page, two jobs: Training's "Confirm the boxes" (annotate.html, annotate.html?game=<stem>) and a game's step 4,
Check detections (annotate.html?game=<stem>&check=1). One row of page head (the title, where we are, the count, back,
Finish later), the picture on a black stage with "FRAME n OF m" over it and a caption under it, a bar (Previous,
Confirm, Next, Draw a box, Undo, the count) with one line of keys, and a panel on the right: progress, the keys of
this frame, one row per box, then the working controls (classes, the frames either side, which frames first, label
assist, this picture) and Confirm frame / No ball / Can't tell at the foot. Text checks only: the page is not opened
here.  Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_screen_detections.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "annotate.html").read_text(encoding="utf-8")
JS = (WEB / "annotate.js").read_text(encoding="utf-8")
MAIN = HTML[HTML.index("<main"):HTML.index("</main>")]


def block(start, end):
    """The page between two markers, so a check looks at one part of it."""
    return MAIN[MAIN.index(start):MAIN.index(end, MAIN.index(start))]


def function(name):
    """The text of one function of annotate.js (up to the next one that starts a line)."""
    start = re.search(r"^(async )?function %s\(" % re.escape(name), JS, re.M).start()
    after = re.search(r"^(async )?function \w+\(", JS[start + 10:], re.M)
    return JS[start:start + 10 + after.start()] if after else JS[start:]


def in_order(text, *marks):
    places = [text.index(mark) for mark in marks]
    assert places == sorted(places), list(zip(marks, places))


def test_every_id_the_script_asks_for_is_on_the_page():
    asked = set(re.findall(r"byId\('([\w-]+)'\)", JS))
    for group in re.findall(r"for \(const id of \[((?:'[\w-]+',?\s*)+)\]\)", JS):
        asked |= set(re.findall(r"'([\w-]+)'", group))
    on_page = set(re.findall(r'id="([\w-]+)"', HTML))
    assert asked and not asked - on_page, sorted(asked - on_page)


def test_the_ids_of_the_screen_before_the_restyle_are_all_still_there():
    for name in ("side-bar", "modes", "progress-words", "progress-where", "progress-bar", "editor", "picture", "boxes", "draft",
                 "inset", "inset-words", "editor-words", "btn-right", "btn-noball", "btn-skip", "btn-undo", "btn-draw",
                 "assist", "assist-words", "classes", "pic-game", "pic-time", "pic-condition", "pic-reason",
                 "pic-first-boxes", "pic-test-set", "shots-words", "filmstrip"):
        assert 'id="%s"' % name in HTML, name


def test_the_head_is_one_row_title_line_count_back_finish_later():
    head = block('id="det-head"', 'class="det-body"')
    in_order(head, "Confirm the boxes", 'id="progress-where"', 'id="progress-words"', 'id="back-link"', 'id="finish-later"')
    assert re.search(r'<a class="btn btn-outline btn-sm" id="back-link"', head)
    assert re.search(r'<a class="btn btn-red btn-sm" id="finish-later"[^>]*>Finish later</a>', head)
    assert "<title>Confirm the boxes · Hoops Tracker</title>" in HTML


def test_the_two_jobs_have_their_own_head_words_and_links():
    head = function("showHead")
    assert "page.isCheck ? 'Back to game' : 'Back to training'" in head
    # Finish later leaves to the same place as the back link: the game and its score, or the six steps of Training
    assert "back.href = later.href = page.isCheck ? gameLink() : 'improve.html'" in head
    assert "withParams('game.html', { game: page.game }) + '#detections'" in function("gameLink")
    progress = function("showProgress")
    assert "'Check detections' + (game ? ' · ' + game : '')" in progress
    assert "' of ' + num(total) + ' frames'" in progress
    assert "page.isCheck = !!reply.check" in JS


def test_finish_later_loses_nothing_because_every_answer_and_change_is_saved_at_once():
    assert "putJSON('/api/training/frame/' + encodeURIComponent(record.game) + '/' + record.frame, body)" in function("save")
    assert "await save(kind === 'skip' ? 'skipped' : 'checked')" in function("answer")
    for name in ("chooseClass", "onPointerUp", "deleteSelected"):          # a change to a box saves too
        assert "save();" in function(name), name
    assert "nothing is lost" in block('id="finish-later"', "</a>")


def test_the_picture_stands_on_a_stage_with_the_frame_over_it_and_a_caption_under_it():
    stage = block('class="det-stage"', 'class="det-bar"')
    in_order(stage, 'id="frame-label"', 'class="stage-fit"', 'id="editor"', 'id="picture"', 'id="boxes"', 'id="caption"')
    assert ".det-stage {" in HTML and "background: #000000" in HTML[HTML.index(".det-stage {"):HTML.index(".stage-line {")]
    # as large as the window allows: as wide as the stage or as tall, by the picture's own shape
    assert "width: min(100cqw, calc(100cqh * var(--ratio" in HTML
    assert "style.setProperty('--ratio', String(W() / H()))" in function("openFrame")
    words = function("showFrameWords")
    assert "'Frame ' + num(where.n) + ' of ' + num(where.m)" in words
    assert "'Video ' + time" in words and "gameWords(current.words)" in words


def test_the_bar_previous_confirm_next_then_one_line_of_keys():
    bar = block('class="det-bar"', 'class="key-line det-keys"')
    in_order(bar, 'id="btn-prev"', 'id="btn-right"', 'id="btn-next"', 'id="btn-draw"', 'id="btn-undo"', 'id="bar-count"')
    assert re.search(r'<button class="btn btn-red btn-sm" id="btn-right"[^>]*>Confirm · Space</button>', bar)
    assert "Previous</button>" in bar and re.search(r">Next [^<]*</button>", bar)
    assert MAIN.index('class="det-bar"') < MAIN.index('class="key-line det-keys"') < MAIN.index('id="det-panel"')


def test_previous_and_next_only_look():
    step = function("step")
    assert "openFrame(to.game, to.frame)" in step
    assert "save(" not in step and "putJSON" not in step and "answer(" not in step
    wire = function("wire")
    assert "byId('btn-prev').addEventListener('click', function () { tryToast(function () { return step(-1); }); });" in wire
    assert "byId('btn-next').addEventListener('click', function () { tryToast(function () { return step(1); }); });" in wire


def test_every_key_the_page_lists_is_a_key_the_script_answers():
    keys = function("onKey")
    answers = {"Space": "key === ' '", "N": "key === 'n' || key === 'N'", "?": "key === '?'", "S": "key === 's' || key === 'S'",
               "B": "key === 'b' || key === 'B'", "Z": "key === 'z' || key === 'Z'", "Del": "key === 'Delete'",
               "Esc": "key === 'Escape'", "1": "key >= '1' && key <= '9'", "4": "key >= '1' && key <= '9'"}
    line = block('class="key-line det-keys"', "</section>")
    legend = block('class="key-legend"', "</div>")
    listed = re.findall(r'<span class="kbd"[^>]*>([^<]+)</span>', line + legend)
    assert {"Space", "N", "?", "B", "Z", "Del", "Esc"} <= set(listed)
    for key in listed:
        if key == "Drag":                      # the mouse, not a key
            continue
        assert key in answers and answers[key] in keys, key
    # "?" is the same answer as S (can't tell)
    assert "key === 's' || key === 'S' || key === '?') tryToast(function () { return answer('skip'); });" in keys


def test_the_panel_progress_this_frame_the_boxes_then_the_working_controls():
    panel = block('id="det-panel"', "</aside>")
    in_order(panel, ">Progress<", 'id="progress-big"', 'id="progress-bar"', ">On this frame<", 'class="key-legend"',
             'id="box-list"', 'id="classes"', 'id="filmstrip"', 'id="modes"', 'id="assist"', 'id="pic-game"',
             'class="panel-foot"', 'id="btn-right-panel"', 'id="btn-noball"', 'id="btn-skip"')
    assert 'id="progress-left"' in panel and 'class="progress progress-red progress-thin"' in panel
    assert re.findall(r'data-mode="(\w+)"', panel) == ["hard", "order", "unsure"]
    assert re.search(r'<button class="btn btn-red btn-block" id="btn-right-panel"[^>]*>Confirm frame · Space</button>', panel)
    assert ">N · No ball</button>" in panel and ">? · Can't tell</button>" in panel
    progress = function("showProgress")
    assert "num(counts.checked) + ' / ' + num(total)" in progress and "+ ' left'" in progress
    wire = function("wire")
    for name in ("btn-right", "btn-right-panel", "btn-noball", "btn-skip", "btn-undo", "btn-draw"):
        assert "byId('%s').addEventListener('click'" % name in wire, name


def test_one_row_per_box_with_ok_fix_or_unsure_and_a_click_picks_the_box():
    rows = function("showBoxList")
    assert "shownBoxes()" in rows                                   # the boxes the page already holds
    assert "['fix', 'state-fix'" in rows and "['?', 'state-unsure'" in rows and "['ok', 'state-ok'" in rows
    assert "onclick: function () { pickBox(item.index); }" in rows
    pick = function("pickBox")
    assert "page.selected = index;" in pick and "save(" not in pick
    for name in ("state-ok", "state-fix", "state-unsure"):
        assert "." + name + " {" in HTML, name
    # the picked box is red on the picture, its tag says the class
    draw = function("render")
    assert "const colour = picked ? RED : (CLASS_COLOURS[box.cls] || '#8a919c');" in draw
    assert "const RED = '#d81e27';" in JS


def test_a_page_that_keeps_to_one_game_shows_that_games_counts_after_a_save():
    assert "if (page.game) countsOfThisGame(record, reply.record); else page.counts = reply.counts;" in function("save")
    counts = function("countsOfThisGame")
    assert "if (before.status === after.status) return;" in counts
    assert "withParams('/api/training/queue', { mode: mode, game: page.game, check: page.check })" in counts


def test_the_shared_classes_and_the_pages_own_style():
    assert 'class="key-line det-keys"' in MAIN and 'class="kbd"' in MAIN and 'class="panel-title"' in MAIN
    assert HTML.count("<style>") == 1 and 'href="app.css"' in HTML
    assert "var(--font-condensed)" in HTML and "var(--red)" in HTML


def test_nothing_from_the_mockup_is_made_up_on_the_page():
    # the mockup's sample numbers and descriptions (its sample names are left out of this file on purpose: no names in git)
    for words in ("Q1", "6:14", "12 of 40", "12 / 40", "28 left", "Nov 15", "Backboard", "sideline", "jersey"):
        assert words not in HTML and words not in JS, words
    assert "—" not in HTML and "—" not in JS              # a dash placeholder is written as an escape
    assert "const DASH = '\\u2014';" in JS
