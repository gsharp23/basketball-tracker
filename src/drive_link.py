"""The link between this laptop and Google Colab: a Google Drive folder that Google Drive for desktop keeps on this computer.

    python src/drive_link.py                    is Drive connected, what is in the folder, every game on Colab
    python src/drive_link.py --send test        copy clips/test.mp4 (and its court files) into the inbox, with progress;
                                                refused while the court is not set up, unless --anyway is given too
    python src/drive_link.py --status test      one game's status, in the words the pages show
    python src/drive_link.py --import test      bring a finished game's results back now
    python src/drive_link.py --poll             one pass of what the dashboard does every minute
    --drive-root FOLDER                         use this folder instead of the one in the settings (a test on the laptop)

No web code in here: api_drive.py answers the browser with these functions. Nothing here talks to
the internet: Google Drive for desktop carries the files; this module only copies them to and from
a folder on this computer.

The Drive folder (settings "drive_folder_path"; colab_worker.py documents the same layout from the Colab side)
    inbox/<stem>.mp4            a game for Colab (written as <stem>.mp4.part while it is being copied)
    inbox/<stem>/               its court files, when the court is marked here: court_setup.json,
                                court_calibration.json, hoops.json, court_views/
    outbox/<stem>/status.json   what Colab says: "state" running | done | needs_court | failed, "progress",
                                "how_far", "stages", "message", "started", "finished", "updated"; the heartbeat
                                "stage", "frame", "frames", "heartbeat", "heartbeat_at" (written every 30 seconds
                                while it runs); after a failure "error": {"stage", "error", "traceback", "when"}
    outbox/<stem>/data|outputs|crops   the results, brought back into data/<stem>, outputs/<stem>, crops/<stem>
    models/player_detector.pt   the player finder Colab uses; copied there with the first game when it is missing
    worker.log                  everything the Colab worker printed

What this laptop remembers: data/_dashboard/drive.json
    {"games": {"<stem>": {"sent", "video_bytes", "court_sent", "imported", "imported_state",
                          "imported_finished", "kept"}},
     "last_import": {"stem", "when", "state", "copied", "kept", "deleted_video"},
     "last_poll": {"when", "did": [...]}}

How results come back without the coach doing anything
    start_watching() runs a thread inside the dashboard (api_drive.py starts it when the dashboard
    starts). Every minute it reads outbox/<stem>/status.json for each game marked processed_on
    "colab" whose results are not all here, and imports them as soon as Colab says done or
    needs_court. A local file newer than Colab's copy is kept and named in the report; the coach's
    own files (shots, possessions, game info) are never replaced. With "drive_delete_after" on, the
    video is deleted from the inbox after a "done" import. The outbox is never deleted.
"""
import argparse
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

import colab_worker       # the folder layout the Colab side expects: COURT_FILES, COURT_VIEWS, changed(), read_status()
import config
import court_mapper
import dash_common
import drive_layout
import library
import main

Problem = library.Problem

CHUNK = 8 * 1024 * 1024            # a video is copied 8 MB at a time, so progress can be shown
STALE_MINUTES = 10                 # Colab's heartbeat comes every 30 seconds while it runs; silence this long means it stopped
POLL_SECONDS = 60                  # how often the watcher looks in the outbox
# The processing notebook on GitHub, opened in Colab: the one click a laptop cannot do for the coach.
PROCESS_NOTEBOOK_URL = "https://colab.research.google.com/github/gsharp23/basketball-tracker/blob/main/colab/process_games.ipynb"
MODEL_NAME = "player_detector.pt"  # the file name the Colab worker expects in models/
# Files only the coach writes on this laptop: never replaced by Colab's copy.
COACH_FILES = {"game_info.json", "shots.json", "possessions.json"}
# Plain words for the pipeline's stages, as Colab names them in its progress line.
STAGE_WORDS = {"detect": "finding the players", "ball": "following the ball", "court": "mapping the court", "teams": "sorting the players into teams",
               "jerseys": "reading the jersey numbers", "tactical": "drawing the court view", "stats": "working out the stats"}
FINISHED_STATES = ("done", "needs_court")

OVERRIDE_ROOT = None      # set by --drive-root; the settings decide otherwise

_sending = {}             # stem -> the copy going on now (see send_game)
_record_lock = threading.Lock()
_last_poll = {"when": None, "did": []}
_watching = False


# ---------------------------------------------------------------- the Drive folder

def drive_root():
    """The Drive folder as a Path, or None when no folder is set."""
    if OVERRIDE_ROOT:
        return Path(OVERRIDE_ROOT)
    path = config.local_path(dash_common.load_settings()["drive_folder_path"])
    return Path(path) if path else None


def connection():
    """Is the Drive folder there and writable? {"connected", "folder", "windows_path", "message"}."""
    root = drive_root()
    if root is None:
        return {"connected": False, "folder": "", "windows_path": "",
                "message": "Google Drive is not connected: no Drive folder is set. On the Settings page, type where "
                           "Google Drive for desktop keeps the Hoops Tracker folder on this computer."}
    windows = main.windows_path(root)
    stale = False
    try:
        there = root.is_dir()
    except OSError as why:
        # "No such device": the Linux side's link to the Windows drive letter died when Google Drive for
        # desktop restarted. Mounting again needs the coach's password, so the message says how.
        there, stale = False, getattr(why, "errno", None) == 19
    if not there:
        if stale and len(root.parts) >= 3 and root.parts[1] == "mnt" and len(root.parts[2]) == 1:
            letter, mount_point = root.parts[2].upper(), f"/mnt/{root.parts[2]}"
            return {"connected": False, "folder": str(root), "windows_path": windows,
                    "message": f"Google Drive is there, but this computer's Linux side lost its link to the {letter}: drive "
                               "(Google Drive for desktop restarted). In the Ubuntu terminal run:  "
                               f"sudo umount -l {mount_point} && sudo mount -t drvfs {letter}: {mount_point}  "
                               "(it asks for your password), or in Windows PowerShell, with no password:  "
                               f'wsl.exe -d Ubuntu -u root -e sh -c "umount -l {mount_point}; mount -t drvfs {letter}: {mount_point}"  '
                               "then press the button again. See docs/drive_mount.md."}
        return {"connected": False, "folder": str(root), "windows_path": windows,
                "message": f"Google Drive is not connected: the folder {windows} cannot be found. "
                           "Is Google Drive for desktop running?"}
    if not os.access(root, os.W_OK):
        return {"connected": False, "folder": str(root), "windows_path": windows,
                "message": f"Google Drive is not connected: the folder {windows} cannot be written to."}
    return {"connected": True, "folder": str(root), "windows_path": windows, "message": f"Connected: {windows}"}


def is_connected():
    return connection()["connected"]


def require_connected():
    """The Drive folder, or a Problem in plain words."""
    check = connection()
    if not check["connected"]:
        raise Problem(check["message"])
    return Path(check["folder"])


def paths(root):
    """The folders inside the Drive folder (none is created here)."""
    return {"inbox": root / "inbox", "outbox": root / "outbox", "models": root / "models", "log": root / "worker.log"}


def make_folders(root):
    where = paths(root)
    for key in ("inbox", "outbox", "models"):
        where[key].mkdir(exist_ok=True)
    return where


def read_status(root, stem):
    """Colab's status.json for a game, or {} when there is none yet (or it is damaged)."""
    return colab_worker.read_status(colab_worker.Drive(root), stem)


# ---------------------------------------------------------------- the season folders
#
# The Drive folder holds the old top level (inbox/ outbox/ models/ training/) and one folder per season
# ("2026-27 season/", each with the same subfolders). See drive_layout.py. drive_season_dir() is the one place that
# names a season's folder; everything below asks it (or a root that came from it).

def season_mode():
    """The setting "drive_season_folders": auto (follow the notebook's layout.json), on or off."""
    return str(dash_common.load_settings().get("drive_season_folders") or "auto")


def drive_season_dir(season_id, create=True):
    """The Drive folder of a season ("<Drive folder>/2026-27 season"), made with its subfolders when create is True.

    None when Drive is not connected or there is no season id.
    """
    if not season_id:
        return None
    check = connection()
    if not check["connected"]:
        return None
    return drive_layout.season_dir(Path(check["folder"]), season_id, create=create)


def ensure_season_folders():
    """Make the Drive folder of every season of the library that has none yet. Returns the folder names it made."""
    check = connection()
    if not check["connected"]:
        return []
    top, made = Path(check["folder"]), []
    for season_id in library.load_seasons()["seasons"]:
        folder = drive_layout.season_dir(top, season_id)
        if not all((folder / name).is_dir() for name in drive_layout.SUBFOLDERS):
            drive_layout.season_dir(top, season_id, create=True)
            made.append(folder.name)
    return made


def game_season(stem):
    """The season id of a game that is in a real season of the library, else None (not assigned: it stays at the top level)."""
    try:
        season_id = library.game_info(stem)["season_id"]
        return season_id if season_id in library.load_seasons()["seasons"] else None
    except (OSError, KeyError, ValueError):
        return None


def video_name_of(stem):
    video = library.video_of(stem)
    return config.video_path(video).name if video else f"{stem}.mp4"


def roots_of(stem, top):
    """Where a game may be in the Drive folder, best first: its own season folder, the old top level, the other seasons."""
    own = game_season(stem)
    roots = [drive_layout.season_dir(top, own)] if own else []
    roots.append(top)
    roots += dash_common.noted(("season_dirs", str(top)), lambda: list(drive_layout.season_dirs(top)))
    unique = []
    for root in roots:
        if root not in unique and (root == top or dash_common.noted(("is_dir", str(root)), root.is_dir)):
            unique.append(root)
    return unique


def existing_root(stem, top):
    """The place that already has this game: results (outbox/<stem>/status.json) first, else its video in an inbox. None if nowhere."""
    roots, name = roots_of(stem, top), video_name_of(stem)
    for root in roots:
        if (root / "outbox" / stem / "status.json").is_file():
            return root
    for root in roots:
        if (root / "inbox" / name).exists() or (root / "inbox" / (name + ".part")).exists():
            return root
    return None


def root_of(stem, top):
    """The place to read a game from: where it already is, else the top level."""
    return existing_root(stem, top) or top


def send_root(stem, top):
    """The place to send a game to. A game that is in Drive already stays where it is (a game waiting in the old
    top-level inbox is not moved from under Colab). A new one goes into its season's folder (made if needed), unless
    its season is not set, season folders are off, or the Colab notebook has not said yet that it reads them."""
    there = existing_root(stem, top)
    if there:
        return there
    own = game_season(stem)
    if own and drive_layout.routing_on(top, "process", season_mode()):
        return drive_layout.season_dir(top, own, create=True)
    return top


# ---------------------------------------------------------------- what this laptop remembers

def record_file():
    return dash_common.DASH_DIR / "drive.json"


def load_record():
    saved = dash_common.read_json(record_file(), {})
    saved = saved if isinstance(saved, dict) else {}
    games = saved.get("games") if isinstance(saved.get("games"), dict) else {}
    return {"games": games, "last_import": saved.get("last_import"), "last_poll": saved.get("last_poll")}


def remember(stem=None, top=None, **fields):
    """Change the record: the fields of one game (stem given) and/or a top-level entry (top={"last_import": ...})."""
    with _record_lock:
        record = load_record()
        if stem is not None:
            record["games"].setdefault(stem, {}).update(fields)
        if top:
            record.update(top)
        dash_common.DASH_DIR.mkdir(exist_ok=True)
        config.save_json(record_file(), record, indent=2)


# ---------------------------------------------------------------- small helpers

def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def short_time(text, moment=None):
    """"2026-10-10 18:32:07" -> "18:32" today, "10 Oct 18:32" on another day; "" when there is no time.

    `moment` (seconds since 1970, as the worker writes beside its words) wins when given: the words are in
    Colab's clock (UTC), the moment is shown in this laptop's."""
    if moment:
        try:
            when = time.localtime(float(moment))
        except (TypeError, ValueError, OverflowError):
            when = None
        if when:
            same_day = time.strftime("%Y-%m-%d", when) == time.strftime("%Y-%m-%d")
            return time.strftime("%H:%M" if same_day else "%d %b %H:%M", when)
    if not text:
        return ""
    try:
        when = time.strptime(str(text), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(text)
    same_day = time.strftime("%Y-%m-%d", when) == time.strftime("%Y-%m-%d")
    return time.strftime("%H:%M" if same_day else "%d %b %H:%M", when)


def minutes_since(text, moment=None):
    """How many minutes ago a status time was (None when it cannot be read). `moment` (seconds since 1970) wins."""
    if moment:
        try:
            return (time.time() - float(moment)) / 60
        except (TypeError, ValueError):
            pass
    try:
        return (time.time() - time.mktime(time.strptime(str(text), "%Y-%m-%d %H:%M:%S"))) / 60
    except (ValueError, TypeError, OverflowError):
        return None


def fmt_bytes(count):
    count = float(count or 0)
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{count / 1e6:.0f} MB"


def fmt_left(seconds):
    """"about 2 min left" from a number of seconds."""
    if seconds is None:
        return ""
    if seconds < 60:
        return "less than a minute left"
    if seconds < 3600:
        return f"about {round(seconds / 60)} min left"
    return f"about {seconds / 3600:.1f} hours left"


def safe_stem(stem):
    """A game's name as it is used in the Drive folder's file names; anything else is refused."""
    stem = str(stem or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}", stem) or ".." in stem:
        raise Problem("That is not a game name.")
    return stem


def video_for(stem):
    video = library.video_of(stem)
    if not video:
        raise Problem("That game is not in the clips folder any more.")
    return video


def stage_from(line):
    """("jerseys", 5, 7) from Colab's progress line "Stage 5 of 7: jerseys - read 40 of 600 frames"."""
    found = re.match(r"Stage (\d+) of (\d+): (\w+)", str(line or ""))
    return (found[3], int(found[1]), int(found[2])) if found else ("", 0, 0)


def heartbeat_of(saved):
    """When Colab last said it was alive: (words, moment), for short_time and minutes_since.

    The heartbeat (every 30 seconds while a game runs) wins; a status.json from an older worker has only "updated",
    written with the progress line. The words lose their " UTC" so short_time can read them when the moment is missing."""
    if saved.get("heartbeat_at"):
        return str(saved.get("heartbeat") or "").replace(" UTC", ""), saved.get("heartbeat_at")
    return saved.get("updated"), saved.get("updated_at")


def stage_words_of(saved):
    """Plain words for the stage Colab is in (or was in): "sorting the players into teams". The heartbeat's "stage"
    wins; an older status.json says it in its progress line only. The worker's own steps ("copying the video in")
    are plain words already."""
    stage = str(saved.get("stage") or "") or stage_from(saved.get("progress"))[0]
    return STAGE_WORDS.get(stage, stage) if stage else "starting"


def frame_words_of(saved):
    """" (frame 3,000 of 100,809)" from the heartbeat, or "" when it counted nothing."""
    frame, frames = saved.get("frame"), saved.get("frames")
    if isinstance(frame, int) and isinstance(frames, int) and frames:
        return f" (frame {frame:,} of {frames:,})"
    return ""


# ---------------------------------------------------------------- sending a game

def court_marked(video):
    return not court_mapper.setup_missing(video)


def require_court(stem, video):
    """A Problem in plain words when the court of this game is not set up (the same check as the rows' court_marked
    and Process a game's step 2: court_mapper.setup_missing). Nothing happens when the court is ready."""
    todo = court_mapper.setup_todo(video)
    if todo:
        raise Problem(f"{stem} was not sent to Colab: its court is not set up yet. {' '.join(todo)} "
                      "Set up the court first (the Court steps on the game's page), then send the game.")


def send_court_files(stem, video, inbox):
    """Copy the court set-up into inbox/<stem>/ (only what changed). True when the court is marked and was sent."""
    source, target = config.data_dir(video), inbox / stem
    for name in colab_worker.GAME_FILES:          # the game's own model choice goes even before the court is marked
        if (source / name).exists() and target.is_dir() and colab_worker.changed(source / name, target / name):
            colab_worker.copy_file(source / name, target / name)
    if not court_marked(video):
        return False
    target.mkdir(exist_ok=True)
    for name in colab_worker.GAME_FILES:
        if (source / name).exists() and colab_worker.changed(source / name, target / name):
            colab_worker.copy_file(source / name, target / name)
    for name in colab_worker.COURT_FILES:
        if (source / name).exists() and colab_worker.changed(source / name, target / name):
            colab_worker.copy_file(source / name, target / name)
    colab_worker.copy_tree(source / colab_worker.COURT_VIEWS, target / colab_worker.COURT_VIEWS)
    return True


def copy_with_progress(source, target, job):
    """Copy one file in pieces, as <name>.part renamed into place at the end, adding to job["done"] as it goes.

    The worker and Google Drive only see the finished file under its real name; a copy cut short
    (the dashboard closed) leaves a .part file that the next send replaces.
    """
    part = target.with_name(target.name + ".part")
    with open(source, "rb") as reading, open(part, "wb") as writing:
        while True:
            piece = reading.read(CHUNK)
            if not piece:
                break
            writing.write(piece)
            job["done"] += len(piece)
    try:
        shutil.copystat(source, part)   # the same modification time, so changed() sees the copy as up to date
    except OSError:
        pass                            # Google Drive's folder refuses to set times; the copy is still good
    os.replace(part, target)


def send_plan(stem, root, top=None):
    """What a send would copy: [(source, target)] for the video (unless it is there already) and the models (once):
    the player finder, the newest jersey digits model (models/jersey_vN.pt) and the newest net classifier
    (models/net_vN.pt), each with its card.

    root is the place the game goes to; top is the Drive folder (the model lives there, shared by every season)."""
    top = top or root
    video = video_for(stem)
    where = paths(root)
    source = config.video_path(video)
    todo = []
    if colab_worker.changed(source, where["inbox"] / source.name):
        todo.append((source, where["inbox"] / source.name))
    model = config.detector_path()
    if not any((place / "models" / MODEL_NAME).exists() for place in (top, root)) and model.exists():
        todo.append((model, top / "models" / MODEL_NAME))
    # The game's own model (its Pipeline tab), by its own name, once: player_detector.pt is never replaced by it.
    own = config.game_detector(video)
    if own and (config.MODELS_DIR / own).is_file() and not any((place / "models" / own).exists() for place in (top, root)):
        todo.append((config.MODELS_DIR / own, top / "models" / own))
        card = (config.MODELS_DIR / own).with_suffix(".json")
        if card.is_file():
            todo.append((card, top / "models" / card.name))
    # The jersey digits model and the net classifier go the same way (Colab reads our team's numbers with the
    # first and calls the unsure shots with the second), once each, by their own names.
    import shot_outcome
    for side in (config.jersey_model_path(), shot_outcome.net_model_path()):
        if side is None or any((place / "models" / side.name).exists() for place in (top, root)):
            continue
        todo.append((side, top / "models" / side.name))
        card = side.with_suffix(".json")
        if card.is_file():
            todo.append((card, top / "models" / card.name))
    return video, todo


def send_game(stem, background=True, anyway=False):
    """Send a game to Colab through the Drive folder. Returns {"message", "copying", "files", "court_sent"}.

    The video is copied into inbox/ by a thread (status(stem) shows how far it is and the time
    left), the player model goes with the first game, then the court files when the court is
    marked, and the game is marked processed_on "colab". A video that is in the inbox already is
    not copied again: only the court files are sent, which is how a "needs_court" game is finished.
    A game whose court is not set up is refused (require_court), so Colab gets the whole game in
    one go; anyway=True sends it regardless, and Colab does the long steps, then waits for the court.
    Raises Problem with plain words when it cannot (court not set up, not connected, running here, no room...).
    background=False does the copy in this thread (the command line).
    """
    stem = safe_stem(stem)
    if not anyway:
        require_court(stem, video_for(stem))
    top = require_connected()
    root = send_root(stem, top)
    video, todo = send_plan(stem, root, top)
    if dash_common.is_running(video):
        raise Problem(f"{stem} is being processed on this laptop right now. Wait for it to finish, or stop it, "
                      "before sending it to Colab.")
    job = _sending.get(stem)
    if job and job["finished"] is None:
        raise Problem(f"{stem} is being copied to the Drive folder already.")
    total = sum(source.stat().st_size for source, _ in todo)
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        free = None
    if total and free is not None and free < total + 50_000_000:
        raise Problem(f"Not enough room on the drive that holds the Drive folder: {fmt_bytes(total)} to copy, "
                      f"{fmt_bytes(free)} free.")
    where = make_folders(root)
    (top / "models").mkdir(exist_ok=True)
    job = _sending[stem] = {"stem": stem, "total": total, "done": 0, "started": time.time(), "finished": None,
                            "error": "", "files": [target.name for _, target in todo], "court_sent": False}

    def work():
        try:
            for source, target in todo:
                copy_with_progress(source, target, job)
            job["court_sent"] = send_court_files(stem, video, where["inbox"])
            library.save_game_info(stem, {"processed_on": "colab"})
            remember(stem, sent=now_text(), video_bytes=config.video_path(video).stat().st_size,
                     court_sent=job["court_sent"], imported=None, imported_state=None, imported_finished=None, kept=[])
        except (OSError, SystemExit, Problem) as why:
            job["error"] = f"The copy to the Drive folder stopped: {why}"
            for _, target in todo:
                target.with_name(target.name + ".part").unlink(missing_ok=True)
        finally:
            job["finished"] = time.time()

    thread = threading.Thread(target=work, daemon=True, name=f"drive-send-{stem}")
    thread.start()
    if not background:
        while thread.is_alive():            # the command line: show how far the copy is, once a second
            thread.join(1)
            if job["total"]:
                print("  " + copying_status(job)["message"], flush=True)
        if job["error"]:
            raise Problem(job["error"])

    video_name = config.video_path(video).name
    sizes = {target.name: source.stat().st_size for source, target in todo}     # the video and the model are named apart
    if video_name in sizes:
        message = (f"{'Copying' if background else 'Copied'} {video_name} ({fmt_bytes(sizes[video_name])}) into the Drive folder. "
                   "Google Drive for desktop uploads it from there, and Colab starts on it once its notebook is running.")
    else:
        message = f"{video_name} is in the Drive folder already."
    if MODEL_NAME in sizes:
        message += f" The player model ({fmt_bytes(sizes[MODEL_NAME])}) goes with it (only this once)."
    if root != top:
        message += f" It is in the \"{root.name}\" folder."
    if court_marked(video):
        message += (" The court files are sent too, so Colab can finish the positions and stats."
                    if "already" not in message else
                    " The court files were sent: Colab carries on with the positions and stats the next time it looks.")
    else:
        message += " The court is not marked yet: Colab does the long steps, then waits for the court."
    return {"message": message, "copying": bool(todo), "files": job["files"], "court_sent": court_marked(video),
            "folder": root.name if root != top else ""}


# ---------------------------------------------------------------- the status of a game

def copying_status(job):
    """The words while the copy into the Drive folder is going."""
    how_far = job["done"] / job["total"] if job["total"] else 1.0
    taken = time.time() - job["started"]
    left = fmt_left((job["total"] - job["done"]) / (job["done"] / taken)) if job["done"] and taken > 1 else ""
    percent = round(100 * how_far)
    return {"state": "copying", "words": " · ".join(filter(None, [f"Copying to Drive · {percent}%", left])),
            "message": f"Copying into the Drive folder: {fmt_bytes(job['done'])} of {fmt_bytes(job['total'])}"
                       + (f", {left}." if left else "."),
            "progress": {"how_far": how_far, "left": left, "line": f"{fmt_bytes(job['done'])} of {fmt_bytes(job['total'])}",
                         "stage": "copy", "stage_words": "copying the video", "step_number": 0, "step_count": 0}}


def colab_status(saved, known, in_inbox):
    """The words for what Colab's status.json says about a game (and whether its results are here)."""
    state = str(saved.get("state") or "")
    finished = short_time(saved.get("finished"), saved.get("finished_at"))
    imported = known.get("imported_state") == state and known.get("imported_finished") == saved.get("finished")
    reply = {"state": state, "progress": None, "stale": False, "can_import": state in FINISHED_STATES and not imported,
             "imported": known.get("imported") if imported else None, "error": None,
             "heartbeat": short_time(*heartbeat_of(saved))}
    if state == "running":
        stage, number, count = stage_from(saved.get("progress"))
        how_far = saved.get("how_far")
        how_far = float(how_far) if isinstance(how_far, (int, float)) else None
        stage_words = stage_words_of(saved)
        words = ["On Colab"] + ([f"{round(100 * how_far)}%"] if how_far is not None else []) + [stage_words]
        message = f"Colab is working on it: step {number} of {count}, {stage_words}." if stage else "Colab has started on it."
        # The heartbeat comes every 30 seconds while Colab runs; ten minutes of silence means the runtime dropped
        # or the tab was closed (the stall of 23 Nov: frame 3,000 of the teams stage, and nothing more, ever).
        last_words, last_at = heartbeat_of(saved)
        age = minutes_since(last_words, last_at)
        if age is not None and age > STALE_MINUTES:
            last = short_time(last_words, last_at)
            reply["stale"] = True
            words.append(f"no word since {last}")
            message = (f"Colab seems to have stopped during {stage_words} at {last}{frame_words_of(saved)} - open Colab "
                       "and press Run all again (finished stages are kept).")
        reply.update(words=" · ".join(words), message=message,
                     progress={"how_far": how_far, "left": "", "line": str(saved.get("progress") or ""), "stage": stage,
                               "stage_words": stage_words, "step_number": number, "step_count": count})
    elif state == "done":
        if imported:
            reply.update(words=f"Back from Colab · results brought back {short_time(known.get('imported'))}",
                         message=f"The results are here. Colab finished at {finished}.")
        else:
            reply.update(words="Done on Colab · bringing the results back",
                         message=f"Colab finished at {finished}. The results are brought back within a minute "
                                 "(or press Import now).")
        reply["progress"] = {"how_far": 1.0, "left": "", "line": "", "stage": "", "stage_words": "", "step_number": 0, "step_count": 0}
    elif state == "needs_court":
        if imported:
            reply.update(words="Colab needs the court · mark the court here, then send again",
                         message="Detection, teams and jersey numbers are back. Mark the court on the game page and press "
                                 "Send to Colab again: the court files go to Colab and it finishes the positions and stats.")
        else:
            reply.update(words="Colab needs the court · bringing back what is done",
                         message=f"Colab did the long steps by {finished} and waits for the court. What is done is "
                                 "brought back within a minute (or press Import now).")
    elif state == "failed":
        logged = saved.get("error") if isinstance(saved.get("error"), dict) else None
        if logged:
            # The worker wrote the stage, the error and the traceback down (colab_worker.fail): say them plainly.
            stage = str(logged.get("stage") or "")
            stage_words = STAGE_WORDS.get(stage, stage) or "starting"
            when = short_time(str(logged.get("when") or "").replace(" UTC", ""), saved.get("finished_at"))
            error_lines = str(logged.get("error") or "").strip().splitlines()
            message = (f"Colab failed during {stage_words}" + (f" at {when}" if when else "")
                       + f": {error_lines[0] if error_lines else 'an error with no words'}")
            reply["error"] = {"stage": stage, "stage_words": stage_words, "when": when, "error": str(logged.get("error") or ""),
                              "traceback": str(logged.get("traceback") or "")}
        else:
            # An older worker's words: the first line only ("main.py stopped with exit code 1. Its last lines:" loses its tail).
            first = str(saved.get("message") or "").splitlines()
            message = (first[0] if first else "Colab stopped with an error.").replace(" Its last lines:", "")
        reply.update(words="Failed on Colab", message=message.rstrip(".: ")
                     + ". Open Colab and press Run all again: it tries once more (finished stages are kept). "
                     "worker.log in the Drive folder has the whole story.")
    else:
        reply.update(state="unknown", words="On Colab · status not understood",
                     message="Colab's status file could not be read. It is written again every minute while Colab runs.")
    if not in_inbox and state in ("running", "needs_court", "failed"):
        reply["message"] += " (The video is no longer in the Drive inbox.)"
    return reply


def status(stem):
    """What the game cards say about a game on Colab, in plain words.

    Returns {"connected", "stem", "state", "words", "message", "progress", "stages", "sent", "updated",
             "finished", "imported", "stale", "can_import", "in_inbox", "court_sent", "heartbeat", "error"}.
      state     "not sent" | "copying" | "copy failed" | "waiting" | "running" | "done" | "needs_court" | "failed" | "unknown"
      words     the one-line version for a card: "On Colab · 57% · reading the jersey numbers"
      message   a sentence or two with what to do; stale=True when Colab's heartbeat is older than STALE_MINUTES
                and the message says during which stage and when it went quiet
      progress  {"how_far": 0..1 or None, "left", "line", "stage", "stage_words", "step_number", "step_count"} or None
      heartbeat when Colab last said it was alive, in this laptop's clock ("10:40"), or ""
      error     after a failure the worker wrote down: {"stage", "stage_words", "when", "error", "traceback"}, else None
    When Drive is not connected: {"connected": False, "state": "not connected", "message": why}.
    """
    stem = safe_stem(stem)
    check = connection()
    base = {"connected": check["connected"], "stem": stem, "state": "", "words": "", "message": "", "progress": None,
            "stages": None, "sent": None, "updated": None, "finished": None, "imported": None, "stale": False,
            "can_import": False, "in_inbox": False, "court_sent": False, "heartbeat": "", "error": None}
    if not check["connected"]:
        return dict(base, state="not connected", words="Drive not connected", message=check["message"])
    root = root_of(stem, Path(check["folder"]))      # where the game is: its season's folder, or the old top level
    where = paths(root)
    known = load_record()["games"].get(stem, {})
    base.update(sent=known.get("sent"), court_sent=bool(known.get("court_sent")))
    video = library.video_of(stem)
    video_name = config.video_path(video).name if video else f"{stem}.mp4"
    base["in_inbox"] = (where["inbox"] / video_name).exists()

    job = _sending.get(stem)
    if job and job["finished"] is None:
        return dict(base, **copying_status(job))
    if job and job["error"]:
        return dict(base, state="copy failed", words="Copy to Drive failed",
                    message=job["error"] + " Press Send to Colab to try again.")

    saved = read_status(root, stem)
    if saved.get("state"):
        base.update(stages=saved.get("stages"), updated=saved.get("updated"), finished=saved.get("finished"))
        return dict(base, **colab_status(saved, known, base["in_inbox"]))
    if base["in_inbox"]:
        court = " The court files went with it." if known.get("court_sent") else ""
        return dict(base, state="waiting", words="Sent to Drive · waiting for Colab",
                    message=f"The video is in the Drive folder (sent {short_time(known.get('sent')) or 'by hand'}). Google Drive "
                            "for desktop uploads it; Colab starts on it when its notebook is running (Run all)." + court)
    if known.get("sent"):
        return dict(base, state="not sent", words="Not in the Drive inbox",
                    message=f"The video was sent {short_time(known['sent'])} but is not in the Drive inbox any more, and "
                            "Colab has not reported on it. Press Send to Colab to send it again.")
    return dict(base, state="not sent", words="Not sent to Drive", message="This game has not been sent to Colab.")


# ---------------------------------------------------------------- bringing the results back

def mirror_in(source, target):
    """Copy the files under `source` into `target`: new files, and files Colab's copy is newer than.

    A local file that is newer than Colab's is kept and listed; the coach's own files (COACH_FILES)
    always are. copy2 keeps the modification times, which main.py uses to tell what is up to date.
    Returns (how many files were copied, [kept paths, relative]).
    """
    copied, kept = 0, []
    if not source.is_dir():
        return copied, kept
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.name.endswith(".tmp"):
            continue
        relative = path.relative_to(source)
        local = target / relative
        if path.name in COACH_FILES:            # Colab has nothing to say about the coach's own files
            if local.exists():
                kept.append(str(relative))
            continue
        if local.exists():
            theirs, mine = path.stat(), local.stat()
            if mine.st_mtime > theirs.st_mtime + 1:
                kept.append(str(relative))
                continue
            if mine.st_size == theirs.st_size and abs(mine.st_mtime - theirs.st_mtime) <= 1:
                continue                                    # the same file already
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, local)
        copied += 1
    return copied, kept


def promised_stages(saved):
    """The stages Colab's status calls done, in order. An older status without "stages" promises every stage
    ("done") or the ones before the court."""
    stages = saved.get("stages") if isinstance(saved.get("stages"), dict) else {}
    if stages:
        return [stage for stage in main.STAGES if stages.get(stage) == "done"]
    return [stage for stage in main.STAGES if saved.get("state") == "done" or stage not in main.NEEDS_COURT]


def settle_times(video, saved):
    """Put the modification times of the results Colab finished back in the order the stages made them.

    main.py calls a stage done when its output files are not older than its input files. Google Drive does not
    keep a file's time: each file gets the moment Drive synced it, in no set order, so a finished game can come
    back with tracks.json a second "newer" than court_frames.json, and the court stage (and so the whole game)
    reads as not done for ever. For every stage Colab calls done, an output that is older than one of the stage's
    inputs that Colab also made is given that input's time. Inputs made on this laptop (the video, the court
    clicks, the roster) are left out of this: a change there after the send must still make the stage stale.
    Returns the names of the files whose time was moved.
    """
    done = promised_stages(saved)
    made = {path for stage in done for path in main.stage_files(video, stage)[1]}
    moved = []
    for stage in done:
        inputs, outputs = main.stage_files(video, stage)
        times = [path.stat().st_mtime for path in inputs if path in made and path.exists()]
        if not times:
            continue
        newest = max(times)
        for path in outputs:
            if path.exists() and path.stat().st_mtime < newest:
                os.utime(path, (newest, newest))
                moved.append(path.name)
    return moved


def results_missing(video, saved):
    """The result files Colab's status promises that are not here yet, by name ([] when they all are).

    Google Drive syncs a folder's files in no set order, and status.json is the smallest, so a game can
    read as "done" before its big result files have arrived. The stages the status calls done must have
    their files (positions, stats...); the videos are not waited for, as a worker run without them never
    sends any. An older status without "stages" promises every stage ("done") or the ones before the court.
    """
    missing = []
    for stage in promised_stages(saved):
        for path in main.stage_files(video, stage)[1]:
            if path.suffix.lower() != ".mp4" and not path.exists():
                missing.append(path.name)
    return missing


_crop_threads = []        # the background copies of player pictures (see import_results)


def import_results(stem):
    """Bring a game's results back from outbox/<stem>/ into data/, outputs/ and crops/.

    Only when Colab's state is done or needs_court. The result files (data/, outputs/) come first and the
    game counts as back; the player pictures (crops/) follow in a background thread. A local file newer
    than Colab's copy is kept and named in "kept" (the coach's shots, possessions and game info are never replaced). The
    game is marked processed_on "colab"; with the setting "drive_delete_after" on, the video is
    deleted from the inbox after a "done" import (never after needs_court: Colab still needs it).
    Returns {"state", "copied", "kept", "deleted_video", "missing", "message"}; while result files the status
    promises are still missing (Drive has not brought them yet) the import is not recorded, so the next look
    tries again. Raises Problem in plain words.
    """
    stem = safe_stem(stem)
    root = root_of(stem, require_connected())
    video = video_for(stem)
    saved = read_status(root, stem)
    state = str(saved.get("state") or "")
    if state == "running":
        how_far = saved.get("how_far")
        percent = f" ({round(100 * how_far)}%)" if isinstance(how_far, (int, float)) else ""
        raise Problem(f"Colab is still working on {stem}{percent}. The results come back when it is done.")
    if state == "failed":
        raise Problem(f"Colab failed on {stem}, so there are no results to bring back. "
                      "Run the notebook again, or press Run here.")
    if state not in FINISHED_STATES:
        raise Problem(f"Colab has not reported anything about {stem} yet.")
    if dash_common.is_running(video):
        raise Problem(f"{stem} is being processed on this laptop right now; the results from Colab would clash with it. "
                      "Wait for it to finish.")
    outbox = paths(root)["outbox"] / stem
    copied, kept = 0, []
    for name, target in (("data", config.data_dir(video)), ("outputs", config.output_dir(video))):
        count, left_alone = mirror_in(outbox / name, target)
        copied += count
        kept += [f"{name}/{path}" for path in left_alone]
    # The player pictures (crops/: thousands of small files, which Google Drive hands over one at a time)
    # come afterwards in the background: the game counts as back once its result files are here.
    crops_thread = threading.Thread(target=lambda: mirror_in(outbox / "crops", config.crops_dir(video)),
                                    daemon=True, name=f"drive-crops-{stem}")
    crops_thread.start()
    _crop_threads.append(crops_thread)          # the command line waits for these before it exits
    library.save_game_info(stem, {"processed_on": "colab"})
    when = now_text()
    result = {"stem": stem, "when": when, "state": state, "copied": copied, "kept": kept, "deleted_video": False,
              "missing": results_missing(video, saved)}
    if result["missing"]:
        # Not recorded as imported: the next look (every minute) copies the rest when it has arrived.
        remember(stem, top={"last_import": result}, kept=kept)
        return dict(result, message=f"{copied} file(s) brought back from Colab so far, but the results are not all here yet "
                                    f"({', '.join(result['missing'][:3])}{'...' if len(result['missing']) > 3 else ''}). "
                                    "Google Drive is still bringing them; looking again in a minute.")
    settle_times(video, saved)           # Drive does not keep file times; see there
    if state == "done" and dash_common.load_settings()["drive_delete_after"]:
        inbox_video = paths(root)["inbox"] / config.video_path(video).name
        if inbox_video.exists():
            inbox_video.unlink()
            result["deleted_video"] = True
    deleted = result["deleted_video"]
    remember(stem, top={"last_import": result}, imported=when, imported_state=state,
             imported_finished=saved.get("finished"), kept=kept)
    if state == "done":
        message = f"{copied} file(s) brought back from Colab; {stem} is processed."
    else:
        message = (f"{copied} file(s) brought back from Colab. {stem} still needs the court: mark it on the game page, "
                   "then press Send to Colab again.")
    if kept:
        message += f" Kept {len(kept)} newer file(s) of this laptop's own: " + ", ".join(kept[:5]) + ("..." if len(kept) > 5 else "") + "."
    if deleted:
        message += " The video was deleted from the Drive inbox."
    return dict(result, message=message)


# ---------------------------------------------------------------- the watcher

def games_on_colab():
    """The games marked processed_on "colab" whose results are not all here yet, by name."""
    found = []
    for path in dash_common.video_files():
        if library.game_info(path.stem)["processed_on"] != "colab":
            continue
        stages = dash_common.stage_statuses(dash_common.clip_name(path))
        if all(state == "done" for state in stages.values()):
            continue
        found.append(path.stem)
    return found


def poll_once():
    """What the watcher does every minute: import every game Colab has finished and this laptop has not imported.

    Returns the lines of what happened (empty when there was nothing to do).
    """
    did = []
    check = connection()
    if not check["connected"]:
        return did
    top = Path(check["folder"])
    try:
        ensure_season_folders()         # a season made on the Seasons screen gets its Drive folder within a minute
    except (OSError, ValueError) as why:
        did.append(f"The season folders in Drive could not be made: {why}")
    known = load_record()["games"]
    for stem in games_on_colab():
        saved = read_status(root_of(stem, top), stem)
        if saved.get("state") not in FINISHED_STATES:
            continue
        before = known.get(stem, {})
        if before.get("imported_state") == saved["state"] and before.get("imported_finished") == saved.get("finished"):
            continue
        try:
            did.append(f"{stem}: {import_results(stem)['message']}")
        except (Problem, OSError, SystemExit) as why:
            did.append(f"{stem}: the results could not be brought back: {why}")
    _last_poll.update(when=now_text(), did=did)
    if did:
        remember(top={"last_poll": dict(_last_poll)})
    return did


def start_watching(seconds=POLL_SECONDS):
    """Start the thread that brings results back every minute. Once per program; api_drive.py calls it at start-up."""
    global _watching
    if _watching:
        return
    _watching = True

    def watch():
        while True:
            time.sleep(seconds)
            try:
                poll_once()
            except (Exception, SystemExit) as why:        # whatever goes wrong, the watcher must keep going
                _last_poll.update(when=now_text(), did=[f"The look in the Drive folder failed: {why}"])

    threading.Thread(target=watch, daemon=True, name="drive-watch").start()


# ---------------------------------------------------------------- the whole picture

def summary():
    """Everything the Settings page and GET /api/drive show: the connection, what is in the folder, the games.

    {"connected", "folder", "windows_path", "message", "delete_after", "inbox": [{"name", "bytes", "copying"}],
     "outbox": [{"stem", "state", "finished", "updated"}], "model": {"name", "bytes"} or None,
     "worker_log": {"updated", "last_line"} or None, "last_import", "last_poll", "watching", "games": [status()...]}
    """
    settings = dash_common.load_settings()
    reply = dict(connection(), delete_after=bool(settings["drive_delete_after"]), inbox=[], outbox=[], model=None,
                 worker_log=None, last_import=load_record()["last_import"], last_poll=dict(_last_poll),
                 watching=_watching, games=[])
    stems = set(_sending)
    for path in dash_common.video_files():
        if library.game_info(path.stem)["processed_on"] == "colab":
            stems.add(path.stem)
    if not reply["connected"]:
        reply["games"] = [status(stem) for stem in sorted(stems)]
        return reply
    top = Path(reply["folder"])
    where = paths(top)
    seasons = drive_layout.season_dirs(top)
    reply["season_folders"] = [folder.name for folder in seasons]
    try:
        for root in [top] + seasons:                # the old top level first, then each season folder
            here, tag = paths(root), ("" if root == top else root.name)
            if here["inbox"].is_dir():
                for path in sorted(here["inbox"].iterdir()):
                    name = path.name
                    copying = name.endswith(".part")
                    if path.is_file() and (copying or path.suffix.lower() in colab_worker.VIDEO_TYPES):
                        reply["inbox"].append({"name": name[:-5] if copying else name, "bytes": path.stat().st_size,
                                               "copying": copying, "season": tag})
            if here["outbox"].is_dir():
                for path in sorted(here["outbox"].iterdir()):
                    if path.is_dir():
                        saved = read_status(root, path.name)
                        reply["outbox"].append({"stem": path.name, "state": saved.get("state") or "unknown", "season": tag,
                                                "finished": saved.get("finished"), "updated": saved.get("updated")})
        for root in [top] + seasons:
            model = root / "models" / MODEL_NAME
            if model.is_file():
                reply["model"] = {"name": MODEL_NAME, "bytes": model.stat().st_size}
                break
        if where["log"].is_file():
            lines = [line for line in dash_common.tail(where["log"], 4000).splitlines() if line.strip()]
            reply["worker_log"] = {"updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(where["log"].stat().st_mtime)),
                                   "last_line": lines[-1] if lines else ""}
    except OSError as why:
        reply["message"] += f" (Some of the folder could not be read: {why})"
    reply["games"] = [status(stem) for stem in sorted(stems)]
    return reply


# ---------------------------------------------------------------- the command line

def parse_args():
    parser = argparse.ArgumentParser(description="The Google Drive link to Colab: send a game, see its status, bring results back.")
    parser.add_argument("--send", metavar="GAME", help="copy clips/<GAME>.mp4 and its court files into the Drive inbox")
    parser.add_argument("--anyway", action="store_true", help="with --send: send the game even though its court is not set up")
    parser.add_argument("--status", metavar="GAME", help="one game's status, in the words the pages show")
    parser.add_argument("--import", dest="bring", metavar="GAME", help="bring a finished game's results back now")
    parser.add_argument("--poll", action="store_true", help="one pass of what the dashboard does every minute")
    parser.add_argument("--drive-root", help="use this folder instead of the one in the settings")
    return parser.parse_args()


def print_summary():
    picture = summary()
    print(picture["message"])
    if not picture["connected"]:
        return
    print(f"Inbox: {len(picture['inbox'])} video(s)" + "".join(f"\n    {row['name']}  {fmt_bytes(row['bytes'])}"
                                                                + ("  (copying)" if row["copying"] else "") for row in picture["inbox"]))
    print(f"Outbox: {len(picture['outbox'])} game(s)" + "".join(f"\n    {row['stem']}  {row['state']}" for row in picture["outbox"]))
    print("Model in Drive: " + (f"{picture['model']['name']} ({fmt_bytes(picture['model']['bytes'])})" if picture["model"]
                                else f"missing (it is copied with the first game: models/{MODEL_NAME})"))
    if picture["worker_log"]:
        print(f"Colab's last line ({picture['worker_log']['updated']}): {picture['worker_log']['last_line']}")
    print("Games on Colab:" + ("".join(f"\n    {row['stem']}: {row['words']}" for row in picture["games"]) or " none"))


def run(args):
    global OVERRIDE_ROOT
    OVERRIDE_ROOT = args.drive_root
    if args.send:
        reply = send_game(args.send, background=False, anyway=args.anyway)
        print(reply["message"])
    elif args.status:
        reply = status(args.status)
        print(f"{reply['stem']}: {reply['words']}\n{reply['message']}")
    elif args.bring:
        print(import_results(args.bring)["message"])
        for thread in _crop_threads:
            if thread.is_alive():
                print("Bringing the player pictures too...", flush=True)
            thread.join()
    elif args.poll:
        did = poll_once()
        print("\n".join(did) if did else "Nothing to bring back.")
    else:
        print_summary()


if __name__ == "__main__":
    try:
        run(parse_args())
    except Problem as why:
        sys.exit(str(why))
