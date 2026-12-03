"""Item 1: a game is added in one place, Settings > Add a game (settings.html#add-game).

Scans every file in web/ and src/ and fails if any link (an href, or a URL built in code) still points to
games.html#add. Comments do not count, and neither does the redirect check in web/games.html (it reads
location.hash and never names games.html, so it is not a link)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAD = re.compile(r"games\.html[^\n]{0,80}?#add")


def strip_comments(text, suffix):
    if suffix in (".js", ".css"):
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(^|[\s;{}()])//[^\n]*", r"\1", text)
    if suffix == ".html":
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(^|[\s;{}()])//[^\n]*", r"\1", text)
    if suffix == ".py":
        text = re.sub(r'""".*?"""', '""', text, flags=re.S)
        text = re.sub(r"(^|\s)#[^\n]*", r"\1", text)
    return text


def offenders():
    found = []
    for folder in ("web", "src"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix not in (".js", ".html", ".py", ".css") or "__pycache__" in path.parts:
                continue
            text = strip_comments(path.read_text(encoding="utf-8", errors="ignore"), path.suffix)
            for number, line in enumerate(text.splitlines(), 1):
                if BAD.search(line):
                    found.append(f"{path.relative_to(ROOT)}: {line.strip()}")
    return found


def test_no_link_points_to_games_add():
    assert offenders() == [], "Links to games.html#add found (use settings.html#add-game):\n" + "\n".join(offenders())


def test_the_scan_catches_a_link():
    assert BAD.search('<a href="games.html#add">')
    assert BAD.search("withParams('games.html', { game: stem }) + '#add'")
    assert not BAD.search(strip_comments("// old games.html#add goes to Settings", ".js"))


def test_home_has_the_add_button():
    # Home is the schedule of every game now (the Games screen opens Home), so the button lives there.
    html = (ROOT / "web" / "home.html").read_text(encoding="utf-8")
    assert 'href="settings.html#add-game"' in html and "+ Add a game" in html


def test_old_links_still_redirect():
    # games.html is only a redirect: the old add and edit addresses open Settings, everything else opens Home.
    html = (ROOT / "web" / "games.html").read_text(encoding="utf-8")
    assert "location.hash === '#add'" in html and "#add-game" in html and "home.html" in html
    assert not (ROOT / "web" / "games.js").exists()
