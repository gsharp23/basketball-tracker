"""Small helpers shared by the three click pages (select_court.py,
select_court_keypoints.py, select_hoops.py).

The pages are made with Gradio and open in your web browser, but they are served by
this computer to this computer only (address 127.0.0.1). Nothing is uploaded, and the
"share" option of Gradio, which would put the page on the internet, is never used:
the pictures show children.

How a click becomes a pixel
    Gradio reports a click as [x, y] in pixels of the picture that was SENT to the
    browser, as long as the browser shows that picture at its own size or smaller.
    (Checked in the code of the installed Gradio 6.29.1.) If the browser had to
    ENLARGE a picture the numbers would be wrong. So the pages always send
    full-size pictures, and the "enlarged" picture for exact clicking is enlarged
    here in Python (zoom_picture), never by the browser.
"""
import json
import os
import shutil
import sys
import threading
import time

import cv2

ZOOM = 4            # the enlarged picture shows a quarter of the width and height, 4x bigger


def zoom_picture(picture, x, y):
    """Enlarge the area around a click for exact clicking.

    Returns (the enlarged picture, same size as the original, and (x0, y0) = the
    top-left corner of the enlarged area in the original picture).
    """
    height, width = picture.shape[:2]
    area_width, area_height = width // ZOOM, height // ZOOM
    # Centre the area on the click, but keep it inside the picture.
    x0 = int(min(max(x - area_width / 2, 0), width - area_width))
    y0 = int(min(max(y - area_height / 2, 0), height - area_height))
    return enlarge(picture, x0, y0), (x0, y0)


def enlarge(picture, x0, y0):
    """The area of the picture whose top-left corner is (x0, y0), made ZOOM times bigger."""
    height, width = picture.shape[:2]
    area_width, area_height = width // ZOOM, height // ZOOM
    area = picture[y0:y0 + area_height, x0:x0 + area_width]
    return cv2.resize(area, (area_width * ZOOM, area_height * ZOOM), interpolation=cv2.INTER_CUBIC)


def zoom_to_full(x0, y0, zoom_x, zoom_y):
    """A click in the enlarged picture -> the same spot in the original picture."""
    return x0 + zoom_x / ZOOM, y0 + zoom_y / ZOOM


def full_to_zoom(x0, y0, x, y):
    """A spot in the original picture -> where it is in the enlarged picture."""
    return (x - x0) * ZOOM, (y - y0) * ZOOM


def draw_cross(picture, x, y, colour, size=14, thickness=2):
    """Mark an exact spot with a cross that leaves the spot itself visible."""
    x, y = int(round(x)), int(round(y))
    gap = max(2, size // 4)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        cv2.line(picture, (x + dx * gap, y + dy * gap), (x + dx * size, y + dy * size), colour, thickness, cv2.LINE_AA)


def draw_label(picture, text, x, y, colour, scale=0.8):
    """Write text with a dark outline so it can be read on any background.

    The text is moved left or down if it would otherwise run off the picture.
    """
    (text_width, text_height), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    x = int(max(5, min(x, picture.shape[1] - text_width - 5)))
    y = int(max(text_height + 5, y))
    cv2.putText(picture, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 5, cv2.LINE_AA)
    cv2.putText(picture, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 2, cv2.LINE_AA)


def to_browser(picture):
    """OpenCV keeps colours as blue-green-red; the browser wants red-green-blue."""
    return cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)


def load_answers(path):
    """Read an --answers file (None if no file was given). Stops with a plain message if it is missing."""
    if not path:
        return None
    if not os.path.exists(path):
        sys.exit(f"Cannot find the answers file {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except ValueError as problem:
        sys.exit(f"The answers file {path} is not valid JSON: {problem}")


def load_gradio(temp_dir):
    """Import Gradio with its usage reporting off and its temporary pictures in temp_dir.

    Both settings must be in place BEFORE Gradio is imported, which is why the pages
    call this instead of writing "import gradio" at the top of the file.
    """
    os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
    os.environ["GRADIO_TEMP_DIR"] = str(temp_dir)
    import gradio
    return gradio


# After "Save and close" has saved, the page says "Saved" and closes its own tab BEFORE the server goes
# away. Without this the browser shows Gradio's red "Connection to the server was lost. Attempting
# reconnection..." the moment the page is shut down, which looks like a failure although nothing failed.
#
# The steps chained onto the Save click (close_tab_after), in order:
#   1. server   saved = was the save accepted? (the page sets done_event only on a successful save)
#   2. browser  if saved: replace the whole page with "Saved" (SHOW_SAVED_JS)
#   3. server   if saved: set shown_event, so run_page knows "Saved" is on the screen
#   4. browser  if saved: close the tab (CLOSE_TAB_JS)
# run_page shuts the server down only after step 3 (or a timeout if the browser has gone away),
# then a moment for step 4. So the browser never sees the server vanish from under a live page.
#
# Step 2 replaces the body, which detaches Gradio's own elements from the page. Gradio puts its
# toasts, including "Connection lost", inside those elements, so once the server stops the toast
# goes into a detached tree and is never seen. That matters when the tab cannot close itself:
# the browser allows window.close() only in a tab that a script opened (the dashboard opens the
# page that way, see startClickPage in web/game.js). A page opened by hand stays on "Saved".
# Step 2 also disarms setInterval: on losing the server, Gradio starts a timer that polls the
# address and RELOADS the page when a server answers again. Left armed, a tab that stayed on
# "Saved" would turn into the next click page the dashboard starts on the same port.
SHOW_SAVED_JS = """
(saved) => {
  if (!saved) return;
  document.body.innerHTML = '<div style="font: 20px Arial, sans-serif; color: #111; background: #fff; min-height: 100vh; padding: 60px 20px; text-align: center">'
    + '<h1 style="font-size: 32px; margin: 0 0 12px">Saved</h1>'
    + '<p>Back to Hoops Tracker. This tab closes by itself; if it stays open, close it.</p></div>';
  window.setInterval = () => 0;
}
"""
CLOSE_TAB_JS = """
(saved) => { if (saved) window.close(); }
"""

SHOWN_TIMEOUT = 10.0    # seconds run_page waits for the browser to report that "Saved" is on the screen
CLOSE_GRACE = 1.0       # then: seconds for the browser to close the tab before the server goes away


def close_tab_after(save_event, done_event, gr):
    """Chain onto the "Save and close" click: when the save went through (done_event is set) the
    browser shows "Saved" and closes the tab; a refused save leaves the page as it is.
    Call inside the page's `with gr.Blocks()` block. Returns the event that is set once the browser
    has shown "Saved"; give it to run_page."""
    shown_event = threading.Event()
    saved = gr.Checkbox(value=False, visible=False)

    def report_shown(is_saved):
        if is_saved:
            shown_event.set()

    (save_event
     .then(lambda: done_event.is_set(), None, saved)
     .then(None, saved, None, js=SHOW_SAVED_JS)
     .then(report_shown, saved, None)
     .then(None, saved, None, js=CLOSE_TAB_JS))
    return shown_event


def run_page(demo, done_event, shown_event, temp_dir):
    """Show a page on this computer only, wait for "Save and close", then shut it down.

    done_event: set by the page when a save went through. shown_event: from close_tab_after."""
    try:
        # Plain system fonts: the default theme would make the browser fetch fonts from Google.
        gradio = load_gradio(temp_dir)
        theme = gradio.themes.Default(font=["Arial", "sans-serif"], font_mono=["Consolas", "monospace"])
        demo.launch(server_name="127.0.0.1", share=False, inbrowser=False, prevent_thread_lock=True,
                    quiet=True, theme=theme, footer_links=[])
        print()
        print(f"Open this address in your web browser:   {demo.local_url}")
        print("When you are done, press \"Save and close\" on the page.  (Ctrl+C here cancels.)", flush=True)
        done_event.wait()
        # Wait until the browser has shown "Saved" (the timeout covers a browser that has gone away),
        # then give it a moment to close its tab, and only then take the server away.
        shown_event.wait(SHOWN_TIMEOUT)
        time.sleep(CLOSE_GRACE)
    except KeyboardInterrupt:
        print("\nCancelled.")
    finally:
        # Also reached on Ctrl+C, so no server is ever left running.
        demo.close(verbose=False)
        shutil.rmtree(temp_dir, ignore_errors=True)
