"""The dashboard: everything the tool can do, in the web browser, with no commands to type.

    python src/dashboard.py                    then open http://127.0.0.1:7860 (7870 on Windows)
    python src/dashboard.py --open-browser     the same, and open the Windows browser by itself
    python src/dashboard.py --make-shortcut    write "Hoops Tracker.bat" to the Windows desktop

It is served by this laptop to this laptop only (address 127.0.0.1). Nothing is uploaded.

How it is put together
    web/            the screens: plain HTML, CSS and JavaScript, one html + js per screen,
                    web/app.css and web/app.js shared. Served as they are, index.html first.
                    index.html is the start page and the only door between the two areas,
                    "Game analysis" (seasons, teams, games, players) and "Model training".
    /api/...        JSON answers the screens ask for. dash_api.py holds the shared ones
                    (games, seasons, teams, jobs, settings, branding) and its docstring is the
                    contract; api_settings.py and the seven screen modules named in
                    SCREEN_ROUTERS are included too, each only if its file exists.
    src/library.py  the data model: seasons, teams, game info, the numbers the screens share.
    /files/<folder>/<path>   files from the data folders for the browser: videos (with seeking),
                    pictures, result files. Only outputs/, crops/, clips/, data/ and the
                    branding folder; never the home folder or the code, and never data/_library
                    or data/_dashboard (the names, the settings, the logs: the pages get what
                    they need from /api).

Who may talk to it: only this laptop's own browser, at http://127.0.0.1:<port> or
http://localhost:<port>. A web page from anywhere else, open in the same browser, could
otherwise send it requests (and, with a DNS trick, read the answers), so own_pages_only
below refuses any other address, and accepts a PUT, POST or DELETE only with the X-Hoops
header that web/app.js adds to every request. A request body bigger than a logo is refused
before it is read.

The school's name, logo, colours and artwork come from the branding folder
(data/_dashboard/branding/) while the program runs. They are never written in the
code. Without that folder the dashboard shows a neutral title.
"""
import argparse
import html
import importlib
import logging
import importlib.util
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

import config
import dash_common

PORT = 7870 if config.ON_WINDOWS else 7860      # the Windows copy answers at 7870, the Ubuntu one at 7860
WEB_DIR = config.PROJECT_ROOT / "web"
SRC_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Hoops Tracker", docs_url=None, redoc_url=None, openapi_url=None)

# The biggest thing a page ever sends is the logo (5 MB; videos never travel through the dashboard). A body
# bigger than this is refused (413) before it is read, so a huge or endless upload cannot fill the memory.
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=10_000_000)

# The only addresses the dashboard answers to (see own_pages_only below).
OWN_HOSTS = ("127.0.0.1", "localhost")


# ---------------------------------------------------------------- the API routers

# The screen modules of v3 (see the contract in dash_api.py), in the order they are included.
# Each is included only if its file exists, so a screen can be added without touching this file.
SCREEN_ROUTERS = ["api_seasons", "api_teams", "api_game", "api_tag", "api_training", "api_models", "api_drive", "api_process", "api_map", "api_export",
                  "api_pipeline", "api_detections", "api_review", "api_stats", "api_ai_review", "api_training_plan", "api_final",
                  "api_archive", "api_footage"]


class ClosedConnectionNoise(logging.Filter):
    """On Windows the browser often drops a connection (a video it stops reading, a page it leaves) and asyncio's
    Proactor loop prints "ConnectionResetError: [WinError 10054] An existing connection was forcibly closed by the
    remote host" with a whole traceback. Nothing is wrong and nothing is lost: those lines are left out. Every other
    asyncio message is still printed."""

    def filter(self, record):
        error = record.exc_info[1] if record.exc_info else None
        if isinstance(error, (ConnectionResetError, ConnectionAbortedError)):
            return False
        return "WinError 10054" not in record.getMessage()


def quiet_closed_connections():
    logging.getLogger("asyncio").addFilter(ClosedConnectionNoise())


def include_routers():
    """dash_api.py and api_settings.py always; each screen module of SCREEN_ROUTERS when its file is there.

    A screen module that exists but fails to import stops the start with its own error, so the
    mistake is seen at once rather than hidden behind a missing screen.
    """
    for name in ["dash_api", "api_settings"]:
        app.include_router(importlib.import_module(name).router)
    missing = []
    for name in SCREEN_ROUTERS:
        if importlib.util.find_spec(name) is None:
            missing.append(name)
            continue
        module = importlib.import_module(name)
        if not hasattr(module, "router"):
            sys.exit(f"src/{name}.py has no `router`. Every screen module defines router = APIRouter(prefix=...).")
        app.include_router(module.router)
    if missing:
        print("Screens not built yet (no file in src/): " + ", ".join(f"{name}.py" for name in missing), flush=True)


# ---------------------------------------------------------------- the browser-tab icon

# A plain basketball, drawn here: no image file may be kept in the repo (see .gitignore).
FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<circle cx="16" cy="16" r="14" fill="#d81e27"/>
<g fill="none" stroke="#141112" stroke-width="2"><path d="M16 2v28M2 16h28M6 6c5 5 5 15 0 20M26 6c-5 5-5 15 0 20"/></g>
</svg>"""


@app.get("/favicon.svg")
def favicon():
    return Response(FAVICON, media_type="image/svg+xml")


# ---------------------------------------------------------------- the landing page

@app.get("/")
def landing():
    """"/" is Home (web/home.html). index.html stays as a redirect to it for old links; the emblem and every other
    page come from the web/ mount below (/img/emblem.png is web/img/emblem.png, never tracked by git)."""
    return FileResponse(WEB_DIR / "home.html")


# ---------------------------------------------------------------- files from the data folders

@app.api_route("/files/{folder}/{path:path}", methods=["GET", "HEAD"])
def serve_file(folder: str, path: str):
    """A file from one of the served folders. FileResponse answers Range requests, so videos can seek."""
    root = dash_common.SERVED_DIRS.get(folder)
    if root is None:
        raise HTTPException(404, "Not a folder the dashboard serves.")
    target = root / path
    try:
        root_real = root.resolve(strict=True)
        folder_real = target.parent.resolve(strict=True)
    except OSError:
        raise HTTPException(404, "No such file.")
    # The check is on the real path of the file's folder (the folders are links to the data folder), so ".."
    # cannot lead out. The file itself may be a link to a video kept elsewhere on the laptop (clips/game1.mp4).
    if (folder_real != root_real and root_real not in folder_real.parents) or not target.is_file():
        raise HTTPException(404, "No such file.")
    # The names file, the settings and the logs are never handed out as files: the pages get what they need
    # from /api, and the logo has its own entry (/files/branding/). Checked on the real path, so a spelling
    # like "./_library/..." or "x/../_dashboard/..." does not get round it.
    if folder == "data":
        for private in ("_library", "_dashboard"):
            private_real = root_real / private
            if folder_real == private_real or private_real in folder_real.parents:
                raise HTTPException(404, "No such file.")
    return FileResponse(target)


# ---------------------------------------------------------------- when a data folder cannot be reached

def missing_card_page():
    """One plain page saying which data folder cannot be reached and what to do."""
    folders = {"clips": config.CLIPS_DIR, "models": config.MODELS_DIR, "data": config.DATA_DIR,
               "outputs": config.OUTPUTS_DIR, "crops": config.CROPS_DIR}
    missing = [name for name, folder in folders.items() if not dash_common.folder_reachable(folder)]
    def where_is(folder):
        """What the card names: the folder a Linux link points to, else the folder itself (a plain folder on Windows)."""
        try:
            return os.readlink(folder) if folder.is_symlink() else str(folder)
        except OSError:
            return str(folder)
    links = "".join(f"<li><code>{html.escape(name)}</code> should be at <code>{html.escape(str(where))}</code></li>"
                    for name, where in ((name, where_is(folders[name])) for name in missing))
    if config.ON_WINDOWS:
        moved = ("type where it is now under Settings &gt; Storage (or in folders.json next to README.md), "
                 "then close Hoops Tracker and start it again")
    else:
        moved = 'the links have to be made again: see "If a data folder cannot be reached" in README.md. Then reload this page'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hoops Tracker</title><link rel="stylesheet" href="/app.css"></head>
<body class="plain-page"><main class="problem">
  <h1>A data folder was not found</h1>
  <p>Hoops Tracker keeps the videos, the results and the pictures in five folders on this laptop, and it cannot
     reach {"this one" if len(missing) == 1 else "these"} now: {html.escape(", ".join(missing))}.</p>
  <ul>{links}</ul>
  <p><b>1.</b> In Windows Explorer, check that the folder is still there and has not been renamed or moved.</p>
  <p><b>2.</b> If the data is on a removable drive, plug it in, then close the black Hoops Tracker window and
     double-click the Hoops Tracker shortcut again.</p>
  <p><b>If the data was moved</b>, {moved}.</p>
</main></body></html>"""


class OneLookMiddleware:
    """Each request reads the clips folder (a slow drive) once, however many helpers ask (dash_common.one_look).
    A request that changes things (PUT, POST, DELETE) is left out: it may add or move a video and then list them."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("GET", "HEAD"):
            return await self.inner(scope, receive, send)
        with dash_common.one_look():
            await self.inner(scope, receive, send)


app.add_middleware(OneLookMiddleware)


@app.middleware("http")
async def need_the_card(request: Request, call_next):
    """While a data folder cannot be reached every screen shows the page above, and the API says so."""
    path = request.url.path
    if not dash_common.sd_card_ok() and path != "/api/health" and not path.endswith((".css", ".js")) and not path.startswith("/img/"):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "A data folder cannot be reached. Reload the page: it says which one."}, 503)
        return HTMLResponse(missing_card_page(), 503)
    return await call_next(request)


@app.middleware("http")
async def fresh_pages(request: Request, call_next):
    """The pages, scripts and styles are never served from the browser's cache without asking first.

    Without this header the browser keeps a copy of a page for a while and shows the old one after the
    program was updated ("nothing has changed"). Videos and pictures under /files/ keep normal caching."""
    response = await call_next(request)
    if not request.url.path.startswith("/files/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def own_pages_only(request: Request, call_next):
    """Answer this laptop's own browser only, and let only the dashboard's own pages change things.

    The server listens on 127.0.0.1, but a web page from somewhere else, open in the same browser, can
    still send requests to it. So: (1) a request addressed to any name but 127.0.0.1 or localhost is
    refused (a page that made its own name point at this laptop could otherwise read every answer);
    (2) a PUT, POST or DELETE is accepted only with the header X-Hoops, which web/app.js adds to every
    request and no other website's page can add (the browser would ask this server first, and it says no),
    and only when the page's own address (the Origin header, when the browser sends one) is this laptop.
    """
    if request.url.hostname not in OWN_HOSTS:
        port = (request.scope.get("server") or ("", PORT))[1]
        return JSONResponse({"detail": f"Hoops Tracker answers only at http://127.0.0.1:{port} on this laptop. "
                                       "Open that address instead."}, 403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = urlsplit(request.headers.get("origin", "")).hostname
        if request.headers.get("x-hoops") != "1" or (origin and origin not in OWN_HOSTS):
            return JSONResponse({"detail": "Only the dashboard's own pages may change things."}, 403)
    return await call_next(request)


# ---------------------------------------------------------------- the Windows shortcut

# The text of the .bat file that starts the dashboard. A .bat file cannot be kept in git (only code and text
# are allowed there), so it is kept here and written with --make-shortcut; the words in capitals are filled in by
# shortcut_text(). On Windows it is "Start Hoops Tracker.bat" in the project folder and runs this copy's own
# Python (PROJECT, PYTHON, ADDRESS, OPTIONS); from Ubuntu (WSL) it is "Hoops Tracker.bat" on the Windows desktop
# and starts the dashboard inside Ubuntu (DISTRO, ATTACH_CARD, PROJECT, ACTIVATE, ADDRESS, OPTIONS).
SHORTCUT_WINDOWS = r"""@echo off
title Hoops Tracker
echo.
echo    HOOPS TRACKER
echo.
echo    Starting. Your web browser opens by itself in about half a minute.
echo    If it does not, open this address in the browser yourself:
echo.
echo        ADDRESS
echo.
echo    Keep this window open while you use Hoops Tracker.
echo    TO STOP IT: close this window.
echo    (That also stops a game that is being processed. Nothing saved is lost:
echo    start Hoops Tracker again and press the same button to carry on.)
echo.
rem Start the dashboard with this copy's own Python (the .venv folder). This line runs until it is stopped.
cd /d "PROJECT"
"PYTHON" src\dashboard.py OPTIONS
echo.
echo    Hoops Tracker has stopped. You can close this window.
pause >nul
"""
SHORTCUT = r"""@echo off
title Hoops Tracker
echo.
echo    HOOPS TRACKER
echo.
echo    Starting. Your web browser opens by itself in about half a minute.
echo    If it does not, open this address in the browser yourself:
echo.
echo        ADDRESS
echo.
echo    Keep this window open while you use Hoops Tracker.
echo    TO STOP IT: close this window.
echo    (That also stops a game that is being processed. Nothing saved is lost:
echo    start Hoops Tracker again and press the same button to carry on.)
echo.
ATTACH_CARD
rem Start the dashboard inside Ubuntu. This line runs until the dashboard is stopped.
wsl.exe -d DISTRO -e bash -c "cd 'PROJECT' && source 'ACTIVATE' && python src/dashboard.py OPTIONS"
echo.
echo    Hoops Tracker has stopped. You can close this window.
pause >nul
"""


def shortcut_text(options="--open-browser"):
    """The text of the Windows shortcut for this copy of the project."""
    if config.ON_WINDOWS:
        text = SHORTCUT_WINDOWS
        for word, value in (("PROJECT", str(config.PROJECT_ROOT)), ("PYTHON", sys.executable),
                            ("ADDRESS", f"http://127.0.0.1:{PORT}"), ("OPTIONS", options)):
            text = text.replace(word, value)
        return text
    distro = os.environ.get("WSL_DISTRO_NAME", "Ubuntu")
    # Where the data folder is, worked out from where the data link points. On a removable Windows drive
    # (/mnt/d/hoops-tracker/data) the shortcut attaches the drive to Ubuntu first; on Ubuntu's own disk
    # (/home/.../hoops-data/data) there is nothing to attach.
    card = Path(os.readlink(config.DATA_DIR)).parent if config.DATA_DIR.is_symlink() else Path("/")
    if len(card.parts) > 2 and card.parts[1] == "mnt" and len(card.parts[2]) == 1:
        letter = card.parts[2]
        attach = ("rem Attach the drive with the data to Ubuntu if it is not attached yet. This needs no password.\n"
                  f'wsl.exe -d {distro} -u root -e sh -c '
                  f'"[ -d \'{card}\' ] || (mkdir -p /mnt/{letter} && mount -t drvfs {letter.upper()}: /mnt/{letter})"')
    else:
        attach = "rem (the data folders are on Ubuntu's own disk, so there is nothing to attach)"
    text = SHORTCUT
    for word, value in (("ATTACH_CARD", attach), ("DISTRO", distro), ("PROJECT", str(config.PROJECT_ROOT)),
                        ("ACTIVATE", str(Path(sys.prefix) / "bin" / "activate")),
                        ("ADDRESS", f"http://127.0.0.1:{PORT}"), ("OPTIONS", options)):
        text = text.replace(word, value)
    return text


def shortcut_path():
    """Where the shortcut goes: on Windows "Start Hoops Tracker.bat" in the project folder (not the desktop: the
    coach makes a desktop shortcut to it if wanted); from Ubuntu (WSL) "Hoops Tracker.bat" on the Windows desktop."""
    if config.ON_WINDOWS:
        return config.PROJECT_ROOT / "Start Hoops Tracker.bat"
    return windows_desktop() / "Hoops Tracker.bat"


def windows_desktop():
    """The Windows desktop folder as Ubuntu (WSL) sees it. Windows is asked, because the desktop may be inside OneDrive."""
    try:
        asked = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                               capture_output=True, text=True, cwd="/mnt/c", timeout=60)
        folder = subprocess.run(["wslpath", "-u", asked.stdout.strip()], capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        folder = ""
    if not folder or not Path(folder).is_dir():
        sys.exit("Could not find the Windows desktop folder from Ubuntu.\n"
                 "Run this from the Ubuntu terminal on the laptop itself, with the environment switched on.")
    return Path(folder)


def make_shortcut():
    """Write the .bat file that starts the dashboard (again): see shortcut_path()."""
    target = shortcut_path()
    # Windows line ends; on Windows the console's own character set, so a path with an accent still works.
    with open(target, "w", encoding="mbcs" if config.ON_WINDOWS else "ascii", newline="\r\n") as f:
        f.write(shortcut_text())
    print(f"Wrote the shortcut:  {target}")
    if config.ON_WINDOWS:
        print('Double-click "Start Hoops Tracker" in that folder to start the dashboard.')
    else:
        print("Double-click \"Hoops Tracker\" on the Windows desktop to start the dashboard.")


# ---------------------------------------------------------------- starting and stopping

def already_answering(port):
    """True if something is already serving on this laptop at that port (most likely a dashboard started earlier)."""
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def open_browser(address):
    """Open the address in the Windows default browser."""
    try:
        if config.ON_WINDOWS:
            os.startfile(address)           # noqa: S606  Windows opens an address with the default browser
            return
        # From Ubuntu (WSL) the browser is in Windows: ask Windows to open it.
        subprocess.run(["cmd.exe", "/c", "start", address], cwd="/mnt/c", timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        print(f"Could not open the browser by itself. Open this address yourself:  {address}")


def open_browser_when_ready(address, port):
    """Wait (in the background) until the server answers, then open the browser."""
    def wait_then_open():
        for _ in range(60):
            if already_answering(port):
                open_browser(address)
                return
            time.sleep(1)
    threading.Thread(target=wait_then_open, daemon=True).start()


def parse_args():
    parser = argparse.ArgumentParser(description="The Hoops Tracker dashboard, in the web browser, on this laptop only.")
    parser.add_argument("--port", type=int, default=PORT, help=f"port of the address (default {PORT})")
    parser.add_argument("--open-browser", action="store_true", help="open the Windows browser at the address once it answers")
    parser.add_argument("--make-shortcut", action="store_true",
                        help='write "Hoops Tracker.bat" to the Windows desktop and stop')
    return parser.parse_args()


def run():
    args = parse_args()
    if args.make_shortcut:
        make_shortcut()
        return
    address = f"http://127.0.0.1:{args.port}"
    if already_answering(args.port):
        print(f"Hoops Tracker is already running (something answers at {address}).")
        print("Use that one. To start afresh, first close the window it was started from.")
        if args.open_browser:
            open_browser(address)
        sys.exit(1)

    config.ensure_data_folders()         # Windows: an empty data root is made, so a first start has somewhere to write
    quiet_closed_connections()
    include_routers()
    # The screens themselves, last, so that /api and /files are looked at first.
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")

    # 127.0.0.1: this laptop only, never the network.
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning"))

    def stop(signal_number, frame):
        """Closing the window (SIGHUP on Linux, Ctrl+Break on Windows) or being asked to end (SIGTERM) stops the
        server like Ctrl+C."""
        server.should_exit = True
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, stop)
    signal.signal(signal.SIGTERM, stop)

    print()
    print(f"Hoops Tracker is running. Open this address in your web browser:   {address}")
    print("It can only be reached from this laptop.")
    print("To stop it: press Ctrl+C here, or close this window.", flush=True)
    if not dash_common.sd_card_ok():
        print("A data folder cannot be reached: the page says which one and what to do.", flush=True)
    if args.open_browser:
        open_browser_when_ready(address, args.port)
    try:
        server.run()            # uvicorn turns Ctrl+C into a clean stop
    finally:
        # Also reached on Ctrl+C: no background job is left running.
        print("\nStopping Hoops Tracker...")
        dash_common.stop_all_jobs()
        try:
            importlib.import_module("downloader").stop_all()      # a download command still running ends too
        except Exception:        # noqa: BLE001  stopping must never fail
            pass


if __name__ == "__main__":
    run()
