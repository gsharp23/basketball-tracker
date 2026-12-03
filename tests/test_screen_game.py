"""The Game screen as the "Colab processing" mockup has it (2026-12-02).

The head carries the view tabs (Overview · Camera · Stats · Capture); under the six step cards sit the "what now"
panel for the current step (a pill, a headline, three tiles, small buttons and the one red button) and the Colab
check-in by stage. Everything the page had before is still there: these are text and markup checks of web/game.html,
web/game.js and web/game_pipeline.js.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "game.html").read_text(encoding="utf-8")
GAME_JS = (WEB / "game.js").read_text(encoding="utf-8")
PIPE_JS = (WEB / "game_pipeline.js").read_text(encoding="utf-8")


def block(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


def test_the_head_has_the_four_view_tabs_and_overview_is_on():
    tabs = block(HTML, '<nav class="view-tabs', "</nav>")
    links = re.findall(r'<a href="([^"]+)" id="([^"]+)"([^>]*)>([^<]+)</a>', tabs)
    assert [(href, ident, words) for href, ident, _, words in links] == [
        ("game.html", "link-overview", "Overview"), ("camera.html", "link-camera", "Camera"),
        ("stats.html", "link-stats", "Stats"), ("tag.html", "link-tag", "Capture")]
    assert ['class="on"' in rest for _, _, rest, _ in links] == [True, False, False, False]
    for page in ("camera.html", "stats.html", "tag.html"):
        assert (WEB / page).is_file(), page
    # game.js puts the game in every tab; Capture is the page "Tag shots and plays" opened
    for ident, page in (("link-overview", "game.html"), ("link-camera", "camera.html"), ("link-stats", "stats.html"), ("link-tag", "tag.html")):
        assert f"byId('{ident}').href = withParams('{page}', {{ game: current.name }});" in GAME_JS, ident


def test_our_team_or_opponent_moved_under_the_facts_line_and_still_works():
    head = block(HTML, '<div class="page-head game-head">', "</nav>")
    text, tabs = head[:head.index('<nav class="view-tabs')], head[head.index('<nav class="view-tabs'):]
    assert 'id="link-ours"' in text and 'id="link-opponent"' in text and 'class="segment"' in text
    assert text.index('id="game-title"') < text.index('id="game-line"') < text.index('id="link-ours"')
    assert "link-ours" not in tabs and "link-opponent" not in tabs
    assert "byId('link-ours').href = withParams('game.html'" in GAME_JS
    assert "byId('link-opponent').href = summary.opponent ? withParams('team.html'" in GAME_JS


def test_the_order_of_the_page_steps_then_the_two_panels_then_what_was_there():
    marks = ['id="game-strip"', 'id="now-panel"', 'id="checkin"', 'id="detections"', 'id="video"', 'id="live-court"',
             'id="tiles"', 'id="players"', 'id="heat-court"', 'id="processing"', 'id="court"']
    places = [HTML.index(mark) for mark in marks]
    assert places == sorted(places)
    assert block(HTML, 'id="now-grid"', 'id="detections"').count("</section>") == 2    # the two columns


def test_the_what_now_panel_has_its_pill_headline_tiles_and_one_red_button():
    panel = block(HTML, 'id="now-panel"', "</section>")
    order = ['id="now-pill"', 'id="now-title"', 'id="now-words"', 'id="now-tiles"', 'id="now-others"', 'id="now-primary"']
    places = [panel.index(mark) for mark in order]
    assert places == sorted(places)
    assert "<button" not in panel and "btn-red" not in panel          # nothing fixed in the markup: the step decides
    # one big red button, set as the only child; the small ones are outline buttons
    assert "byId('now-primary').replaceChildren(view.primary);" in PIPE_JS
    assert "class: 'btn btn-red btn-big'" in PIPE_JS and "class: 'btn btn-outline btn-sm'" in PIPE_JS
    for words in ("'Re-mark court'", "'Review shots'", "'Early stats'", "'Check detections'", "'Open stats'"):
        assert words in PIPE_JS, words
    assert "game.early" in PIPE_JS and "checklistButton(step)" in PIPE_JS and "check.editor_url" in PIPE_JS


def test_the_tiles_show_what_the_server_said_or_a_dash():
    assert "const NONE = '—';" in PIPE_JS
    tile = block(PIPE_JS, "function tile(", "function outline(")
    assert "missing ? NONE : String(value)" in tile
    tiles = block(PIPE_JS, "function tilesFor(", "function colabView(")
    for source in ("check.confirmed + ' of ' + check.target", "drive.imported", "videoLength()", "drive.heartbeat", "score.map50", "progress.how_far"):
        assert source in tiles, source
    assert not re.search(r"tile\('[^']+', '\d", tiles)                 # no number typed into a tile by hand


def test_the_check_in_lists_every_stage_of_main_py_with_its_state():
    panel = block(HTML, 'id="checkin"', "</section>")
    assert "Colab check-in by stage" in panel and 'class="panel-title"' in panel
    assert 'id="checkin-when"' in panel and 'id="checkin-rows"' in panel and 'id="checkin-note"' in panel
    main_py = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
    stages = re.findall(r'"(\w+)"', re.search(r"^STAGES = \[(.*?)\]", main_py, re.M).group(1))
    listed = re.findall(r"'(\w+)'", re.search(r"const STAGE_ORDER = \[(.*?)\];", PIPE_JS).group(1))
    assert listed == stages and len(stages) == 7
    what = re.search(r"const STAGE_WHAT = \{(.*?)\};", PIPE_JS, re.S).group(1)
    for stage in stages:
        assert re.search(rf"\b{stage}:", what), stage
    assert "const STAGE_PILLS = { done: 'Done', running: 'Running', half: 'Part-way', todo: 'Waiting' };" in PIPE_JS
    # Colab's own report first (the Drive status), else this laptop's files (the summary); and the page says which
    assert "'/api/drive/status/' + encodeURIComponent(stem)" in PIPE_JS
    assert "colab[stage] || local[stage] || null" in PIPE_JS and "summary.game.stages" in PIPE_JS
    assert "the rows show what the files on this laptop say" in PIPE_JS


def test_game_js_hands_over_what_it_read_instead_of_a_second_request():
    assert "tell('game:summary', summary);" in GAME_JS and "tell('game:checklist', checklist);" in GAME_JS
    assert "document.addEventListener('game:summary'" in PIPE_JS and "document.addEventListener('game:checklist'" in PIPE_JS
    assert "/summary" not in PIPE_JS and "/api/process/game/" not in PIPE_JS


def test_every_id_the_scripts_ask_for_is_in_the_page():
    made_in_js = {"trail", "dots"}                                    # drawn into the live court by game.js
    wanted = set(re.findall(r"byId\('([\w-]+)'\)", GAME_JS + PIPE_JS)) - made_in_js
    for ident in sorted(wanted):
        assert f'id="{ident}"' in HTML, ident
    # the forms and switches of the old head, the Step 4 card, the video and the cards below are all still there
    for ident in ("back-link", "game-title", "game-line", "provisional", "score-form", "our-team", "opponent-form",
                  "pipeline-where", "det-chip", "det-bar", "det-buttons", "det-score", "det-classes", "video", "play",
                  "scrub", "timeline", "filter-made", "filter-presses", "live-court", "tile-fg", "players", "heat-court",
                  "heat-tag", "processing", "checklist", "process-stop", "court", "court-steps", "court-colab", "court-unfold"):
        assert f'id="{ident}"' in HTML, ident
    assert HTML.index('src="app.js"') < HTML.index('src="game.js"') < HTML.index('src="game_pipeline.js"')


def test_the_step_cards_keep_their_three_states_and_the_space_bar_still_plays():
    assert "step.state === 'done' ? 'Done' : step.state === 'current' ? 'Current' : 'Not started'" in PIPE_JS
    assert "class: 'pipe-step ' + step.state" in PIPE_JS and "title: step.detail" in PIPE_JS
    assert "event.key === ' '" in GAME_JS and "location.hash === '#detections'" in PIPE_JS
