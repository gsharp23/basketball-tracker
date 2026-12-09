"""Settings as the design draws it (05 · Settings): the head with "Save settings", the section menu on the left and one
card per section in the menu's order, every field the page saved before still in place, and the school's name and
emblem kept out of git. Reads only the files in web/ (and runs one pure function of settings.js under node).
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

# The design's menu, in its order: [anchor, words].
MENU = [("add-game", "Add a game"), ("downloads", "Downloads"), ("school", "School"), ("storage", "Storage"),
        ("drive", "Google Drive"), ("colab", "Colab"), ("processing", "Processing"), ("roster", "Roster"),
        ("plays", "Play types"), ("about", "About")]


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


def test_the_page_has_its_own_stylesheet_after_app_css():
    html = read("settings.html")
    assert html.index('href="app.css"') < html.index('href="settings.css"')
    assert (WEB / "settings.css").exists()
    assert "renderHeader('settings')" in read("settings.js")


def test_the_head_is_back_home_the_title_and_save_settings():
    html = read("settings.html")
    head = html[html.index('class="st-head"'):html.index('class="st-body"')]
    assert 'href="home.html"' in head and "← Home" in head
    assert '<h1 class="st-title">Settings</h1>' in head
    assert 'class="st-line"' in head
    assert re.search(r'<button class="st-btn-red[^"]*" id="save-all"[^>]*>Save settings</button>', head)


def test_the_menu_lists_the_designs_sections_in_order_and_each_has_its_card():
    html = read("settings.html")
    menu = html[html.index('id="side-nav"'):html.index("</nav>")]
    links = re.findall(r'<a href="#([a-z-]+)"[^>]*>([^<]+)</a>', menu)
    assert links == MENU
    assert '<a href="#add-game" class="on">' in menu          # lit before the script runs
    # The cards come in the menu's order, each a design card.
    cards = re.findall(r'<section id="([a-z-]+)" class="st-card"', html)
    assert cards == [anchor for anchor, _ in MENU]


def test_the_menu_is_styled_as_the_design_draws_it():
    css = read("settings.css")
    lit = re.search(r"\.st-menu a\.on \{([^}]*)\}", css).group(1)
    assert "background: #232327" in lit and "box-shadow: inset 3px 0 0 var(--red)" in lit
    card = re.search(r"\.st-card \{([^}]*)\}", css).group(1)
    assert "#161618" in card and "#232327" in card and "border-radius: 10px" in card
    title = re.search(r"\.st-title \{([^}]*)\}", css).group(1)
    assert "font-style: italic" in title and "font-size: 34px" in title


def test_add_a_game_keeps_every_field_game_rows_uses():
    html = read("settings.html")
    card = html[html.index('<section id="add-game"'):html.index('<section id="downloads"')]
    for wanted in ["Not a pipeline step", "Back to home", "Final score (us – them)", "This is a test clip",
                   "Add game and mark the court"]:
        assert wanted in card, wanted
    # game_rows.js reads and fills these by id.
    for name in ["add-panel", "assign-form", "add-title", "add-words", "add-close", "assign-opponent", "team-names",
                 "assign-date", "assign-home", "assign-season", "assign-squad", "assign-game", "clips-folder",
                 "add-refresh", "assign-us", "assign-them", "assign-test", "assign-save", "new-videos"]:
        assert f'id="{name}"' in card, name
    assert card.index("Opponent") < card.index("Game date") < card.index("Home or away") < card.index("Season") \
        < card.index("Squad") < card.index("Video")
    assert 'data-home="true"' in card and 'data-home="false"' in card
    # The videos not yet a game: the design's words, as chips.
    js = read("settings.js")
    assert "New videos downloaded, not a game yet" in js and "st-chip-btn" in js


def test_downloads_and_school_cards():
    html = read("settings.html")
    downloads = html[html.index('<section id="downloads"'):html.index('<section id="school"')]
    assert 'id="download-script"' in downloads and "Download command" in downloads
    school = html[html.index('<section id="school"'):html.index('<section id="storage"')]
    for name in ["logo-drop", "logo-file", "school-name", "team-name"]:
        assert f'id="{name}"' in school, name
    assert "Kept on this laptop only" in school and ">Mascot<" in school


def test_every_saved_setting_still_has_its_box():
    # Save settings sends these (PUT /api/settings and /api/settings/school); the roster and play types save on their own.
    html = read("settings.html")
    js = read("settings.js")
    for name in ["court-size", "make-videos", "drive-folder", "drive-path", "drive-delete", "detector-model",
                 "download-script", "school-name", "team-name", "drive-check", "roster-rows", "roster-team-name",
                 "roster-add", "roster-save", "plays-offense", "plays-defense", "plays-save", "check-all",
                 "check-results", "storage-chip", "storage-bar", "drive-chip", "colab-line"]:
        assert f'id="{name}"' in html, name
    for call in ["putJSON('/api/settings'", "putJSON('/api/settings/school'", "'/api/play-types'",
                 "'/api/seasons/'", "'/api/settings/check'", "/api/settings/logo"]:
        assert call in js, call
    # The roster rows are the page's own: readRoster() reads the same rows rosterRow() makes.
    assert "class: 'st-roster-row'" in js and "querySelectorAll('.st-roster-row')" in js


def test_the_add_game_anchor_other_screens_link_to_is_still_there():
    html = read("settings.html")
    assert '<section id="add-game"' in html and '<section id="drive"' in html
    linked = [name for name in ("games.html", "season.html", "upload.html") if "settings.html#add-game" in read(name)]
    assert linked


def test_no_school_name_is_written_into_the_page():
    # The school's name, mascot and emblem come from local settings and web/img/emblem.png at run time only.
    html = read("settings.html")
    for name in ["school-name", "team-name"]:
        tag = re.search(rf'<input id="{name}"[^>]*>', html).group(0)
        assert "value=" not in tag and "placeholder=" not in tag
    assert "img/emblem.png" not in html
    ignored = subprocess.run(["git", "check-ignore", "-q", "web/img/emblem.png"], cwd=ROOT)
    assert ignored.returncode == 0


def run_section_in_view(tops, line, at_bottom):
    js = read("settings.js")
    start = js.index("function sectionInView(")
    end = js.index("\n}\n", start) + 3
    script = js[start:end] + f"\nconsole.log(JSON.stringify(sectionInView({json.dumps(tops)}, {line}, {json.dumps(at_bottom)})));"
    reply = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(reply.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's function")
def test_the_menu_lights_the_card_in_view():
    assert run_section_in_view([100, 900, 1800], 140, False) == 0          # the first card at the top
    assert run_section_in_view([-800, 120, 1000], 140, False) == 1        # the second has passed the line
    assert run_section_in_view([-2000, -1000, 400], 140, True) == 2       # the bottom of the page: the last card
    assert run_section_in_view([300, 900], 140, False) == 0               # nothing passed yet: still the first
