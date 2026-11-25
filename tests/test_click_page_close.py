"""Browser test for "Save and close" on the click pages (src/click_tools.py: close_tab_after + run_page).

After Save and close the page must say "Saved" and close its own tab, and the browser must NEVER show
Gradio's red "Connection to the server was lost" toast when the page's server goes away: not when the
tab closes itself (the dashboard opens the page with window.open, so the browser lets it close), and not
when the browser refuses to close the tab (a page opened by hand, where the tab stays on "Saved").

Run (Playwright lives in its own venv, and Chromium needs five system libraries unpacked under pwlibs):

    cd /home/gshar/aicloudops/basketball-tracker-fixes
    PYTHONPATH=/home/gshar/aicloudops/fixes-run/pwvenv/lib/python3.12/site-packages \\
    LD_LIBRARY_PATH=/home/gshar/aicloudops/fixes-run/pwlibs/usr/lib/x86_64-linux-gnu \\
    /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_click_page_close.py

One-off set-up that made that work (no sudo, nothing added to the hoops venv, which has no pytest either):
    python3 -m venv /home/gshar/aicloudops/fixes-run/pwvenv
    /home/gshar/aicloudops/fixes-run/pwvenv/bin/pip install playwright==1.63.0 pytest   # 1.63.0 uses the cached chromium-1243
    cd /home/gshar/aicloudops/fixes-run/pwlibs/debs && apt-get download libnspr4 libnss3 libasound2t64
    cd .. && for d in debs/*.deb; do dpkg -x "$d" .; done

Without PYTHONPATH (the plain `pytest -q tests` run) playwright cannot be imported and the test is skipped.
"""
import sys
import threading
import time
import unittest
from pathlib import Path

try:
    import pytest
    from playwright import sync_api as playwright_api
except ImportError as missing:
    # A clean skip under both runners: pytest, and `python -m unittest discover tests` (the hoops venv has neither package).
    raise unittest.SkipTest(f"needs pytest and playwright, see the top of this file ({missing})")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import click_tools  # noqa: E402

LOST = "Connection to the server was lost"
QUIET_SECONDS = 5.0          # how long after the server stops we keep checking the tab for the toast
STARTED = time.monotonic()


def log(words):
    """Progress with elapsed seconds, visible with pytest -s (the Gradio page load is the slow part)."""
    print(f"  [{time.monotonic() - STARTED:6.1f}s] {words}", flush=True)


class Page:
    """A minimal click page: an "Allow the save" tick box and a "Save and close" button, wired exactly
    like the real pages (done set only on a successful save, close_tab_after, run_page in a thread).

    It also has a Gradio timer ticking on the server. A Gradio page only notices that its server has
    gone when something is in flight at that moment: a page with nothing in flight shows no toast at
    all, even hours later, so without the timer the test could not tell a good page from a bad one.
    With the timer the "Connection to the server was lost" toast appears within a second of the server
    stopping on a page that did not switch to "Saved" (checked by disabling SHOW_SAVED_JS)."""

    def __init__(self, tmp_path):
        self.temp_dir = tmp_path / "page_tmp"
        self.done = threading.Event()
        self.saves = []
        self.ticks = []
        self.problem = None
        gr = click_tools.load_gradio(self.temp_dir)

        def save_and_close(allowed):
            if not allowed:
                return "### Not saved. Tick the box first."
            self.saves.append(time.monotonic())
            self.done.set()
            return "## Saved."

        with gr.Blocks(title="Test click page") as demo:
            gr.Markdown("# Test click page")
            allowed = gr.Checkbox(value=True, label="Allow the save")
            message = gr.Markdown()
            save_button = gr.Button("Save and close", variant="primary")
            gr.Timer(0.5).tick(lambda: self.ticks.append(time.monotonic()), None, None)
            self.shown = click_tools.close_tab_after(save_button.click(save_and_close, allowed, message), self.done, gr)
        self.demo = demo
        self.url = None
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def serve(self):
        try:
            click_tools.run_page(self.demo, self.done, self.shown, self.temp_dir)
        except BaseException as problem:  # noqa: BLE001  (reported by the test)
            self.problem = problem

    def start(self):
        """Start the page in its thread; run_page lets Gradio pick a free port, so the address is read back."""
        self.thread.start()
        deadline = time.monotonic() + 60
        while not self.demo.is_running:
            if self.problem or time.monotonic() > deadline:
                raise RuntimeError(f"the page did not start: {self.problem!r}")
            time.sleep(0.1)
        self.url = self.demo.local_url.rstrip("/")
        self.stopped_at = None

    def wait_until_stopped(self, timeout=30):
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "run_page did not shut the server down after Save and close"
        assert self.problem is None, f"run_page failed: {self.problem!r}"
        self.stopped_at = time.monotonic()


def text_of(tab):
    """The visible text of the page's body, '' if the tab has gone."""
    if tab.is_closed():
        return ""
    try:
        return tab.inner_text("body")
    except playwright_api.Error:
        return ""


def check_quiet_after_stop(page, tab):
    """For QUIET_SECONDS after the server stopped: the tab is closed or says Saved, and the toast never shows.
    Returns True if the tab closed."""
    while time.monotonic() - page.stopped_at < QUIET_SECONDS:
        if tab.is_closed():
            return True
        text = text_of(tab)
        html = "" if tab.is_closed() else tab.content()
        assert LOST not in text and LOST not in html, f"the connection-lost toast appeared:\n{text}"
        assert "Saved" in text or tab.is_closed(), f"the tab neither closed nor says Saved:\n{text}"
        time.sleep(0.25)
    return tab.is_closed()


@pytest.fixture
def browser():
    try:
        with playwright_api.sync_playwright() as p:
            try:
                launched = p.chromium.launch(headless=True)
            except playwright_api.Error as problem:
                pytest.skip(f"headless Chromium could not start (see the top of this file): {str(problem).splitlines()[0]}")
            try:
                yield launched
            finally:
                launched.close()
    except playwright_api.Error as problem:      # the driver itself could not start
        pytest.skip(f"Playwright could not start: {str(problem).splitlines()[0]}")


def test_tab_opened_by_script_says_saved_and_closes(browser, tmp_path):
    """The dashboard's way: window.open from the opener page, so the tab may close itself."""
    page = Page(tmp_path)
    page.start()
    log(f"page up at {page.url}")
    context = browser.new_context()
    opener = context.new_page()
    opener.set_content("<title>Hoops Tracker</title><p>dashboard stand-in</p>")
    with context.expect_page() as popup:
        # Like startClickPage in web/game.js: open an empty tab, then send it to the page's address.
        opener.evaluate("url => { const tab = window.open('', '_blank'); tab.location = url; }", page.url)
    tab = popup.value
    tab.wait_for_load_state()
    toasts = []
    tab.on("console", lambda msg: toasts.append(msg.text) if LOST in msg.text else None)

    tab.get_by_role("button", name="Save and close").click()
    log("Save and close pressed")
    page.wait_until_stopped()
    log("server stopped")
    assert len(page.saves) == 1

    closed = check_quiet_after_stop(page, tab)
    log(f"quiet period over, tab closed: {closed}")
    assert closed, "a tab opened by a script should have closed itself"
    assert page.ticks, "the timer never ticked, so nothing was in flight and the test proved nothing"
    assert not toasts
    assert not opener.is_closed()
    assert LOST not in text_of(opener)


def test_tab_opened_by_hand_stays_on_saved_without_toast(browser, tmp_path):
    """A page the browser refuses to close (not opened by a script, more than one page in its history):
    a refused save leaves the page up; a real save shows Saved and the toast never appears."""
    page = Page(tmp_path)
    page.start()
    log(f"page up at {page.url}")
    context = browser.new_context()
    tab = context.new_page()
    tab.goto(page.url + "/gradio_api/info")    # a first page, so that window.close() is refused
    tab.goto(page.url)
    tab.wait_for_load_state()
    assert tab.evaluate("history.length") >= 2
    log("page loaded")

    # A refused save: done is not set, the server stays up, the page stays as it is.
    tab.get_by_label("Allow the save").uncheck()
    tab.get_by_role("button", name="Save and close").click()
    tab.get_by_text("Not saved").wait_for(timeout=15000)
    time.sleep(1.5)
    assert page.thread.is_alive() and not page.done.is_set() and page.saves == []
    assert tab.get_by_role("button", name="Save and close").is_visible()
    log("refused save checked")

    # The real save.
    tab.get_by_label("Allow the save").check()
    tab.get_by_role("button", name="Save and close").click()
    log("Save and close pressed")
    page.wait_until_stopped()
    log("server stopped")
    assert len(page.saves) == 1

    closed = check_quiet_after_stop(page, tab)
    log(f"quiet period over, tab closed: {closed}")
    assert not closed, "the browser was expected to refuse window.close() here"
    text = text_of(tab)
    assert "Saved" in text and LOST not in text
    assert not tab.get_by_role("button", name="Save and close").is_visible()
    assert page.ticks, "the timer never ticked, so nothing was in flight and the test proved nothing"

    # The dashboard starts the next click page on the same port. The tab left on "Saved" must stay
    # on "Saved": Gradio's reconnect timer would otherwise reload it into the new page.
    second = Page(tmp_path / "second")
    second.start()
    log(f"second page up at {second.url}")
    try:
        assert second.url == page.url, "Gradio was expected to reuse the port (both pages let it choose)"
        time.sleep(QUIET_SECONDS)
        text = text_of(tab)
        assert "Saved" in text and "Test click page" not in text and LOST not in text, f"the stale tab changed:\n{text}"
    finally:
        second.done.set()
        second.shown.set()
        second.thread.join(30)
