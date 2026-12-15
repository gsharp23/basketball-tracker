"""Process the games in a Google Drive folder, one after another, on Google Colab.

    python src/colab_worker.py                       keep looking for games until stopped
    python src/colab_worker.py --once                do what is there now, then exit
    python src/colab_worker.py --drive-root /some/folder     a test on a laptop

The Drive folder (made by the coach, filled by the dashboard or by hand)
    models/player_detector.pt      the player finder, uploaded once (without it, the Colab base model yolov8m is used,
                                   see config.COLAB_BASE_MODEL; the notebook puts yolov8m.pt there)
    models/jersey_vN.pt            the jersey digits model (colab/train_jerseys.ipynb writes it here; the laptop sends
                                   its newest with a game): our team's numbers are read with it, the opponent's by EasyOCR
    models/easyocr/                the number reader's model files, kept here so they are not
                                   downloaded again in every Colab session
    inbox/<game>.mp4               a game to process
    inbox/<game>/                  the court set-up for it, if the coach has done it on the laptop:
                                   court_setup.json, court_calibration.json, hoops.json, court_views/
    outbox/<game>/data/            every file of data/<game> (tracks, teams, jerseys, positions, stats)
    outbox/<game>/outputs/         the videos and pictures
    outbox/<game>/crops/           the jersey check pictures
    outbox/<game>/status.json      done | failed | needs_court | running, with what happened
    worker.log                     everything this program and main.py printed
    <season id> season/            one folder per season ("2026-27 season"), with its own inbox/, outbox/ (and
                                   models/, training/, decks/): the dashboard sends a game into the folder of its
                                   season. The worker looks in the top-level inbox/ AND in every season folder,
                                   and each game's results go back into the outbox/ next to the inbox it came from.
                                   models/player_detector.pt and models/easyocr/ stay at the top and are shared.
    layout.json                    written when the worker starts: it tells the dashboard that this worker knows the
                                   season folders, so the dashboard may start sending games into them

What it does for each game
    Copies the video, the court files and the models to the usual folders of the project,
    runs main.py (which skips what is done and carries on with what was stopped), copies
    the results to outbox/<game>/ every minute and at the end, writes status.json, and
    deletes the local copy of the video. The video in the inbox is never touched: the
    dashboard decides when it goes.

The heartbeat (how the dashboard knows Colab stopped)
    While a game runs, status.json says every 30 seconds that the worker is alive: "stage"
    (main.py's stage, or the worker's own step: copying the video in, starting main.py,
    copying the results out), "frame" and "frames" (how far that stage is), "heartbeat"
    (the time, UTC) and "heartbeat_at" (the same moment as a number). The same line goes
    into worker.log. It is written whether or not main.py is printing anything. A status
    that says "running" with a heartbeat older than ten minutes is a game Colab stopped on
    (the runtime dropped, the tab was closed): the dashboard says so, with the stage and
    the time, and Run all carries on where it stopped.
    When something goes wrong, status.json says "failed" with "error": {"stage", "error",
    "traceback", "when"}, and the same goes into worker.log.

Stopping and starting
    A free Colab session ends after about 12 hours, or sooner when it is left idle.
    Because the results are copied to the outbox every minute, nothing is lost: the
    next session copies them back and main.py carries on where it stopped.
    A game whose status is "done" is left alone. "needs_court" waits for the court files
    to appear in inbox/<game>/. "failed" is tried again once per start of this program.

This file is plain Python with nothing Colab-specific, so it can be tested on the laptop
with --drive-root pointing at any folder laid out as above.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import config
import court_mapper                     # which court files are missing
import drive_layout                     # the "<season> season" folders in the Drive folder
import main                             # the stage names and "is this stage done" checks
from concurrent.futures import ThreadPoolExecutor

from dash_common import read_progress   # reads main.py's printed lines the way the dashboard does

DEFAULT_DRIVE_ROOT = "/content/drive/MyDrive/Hoops Tracker"
VIDEO_TYPES = (".mp4", ".mov", ".m4v", ".avi", ".mkv")
# The court set-up made on the laptop (see "Mark the court" in README.md): two files it needs,
# one optional file and the folder of reference pictures.
COURT_FILES = ["court_setup.json", "court_calibration.json", "hoops.json"]
# Sent with the court files but not part of "the court is marked": the game's own detector (config.GAME_DETECTOR_FILE).
# and which camera filmed it (config.CAMERA_FILE).
GAME_FILES = [config.GAME_DETECTOR_FILE, config.CAMERA_FILE]
COURT_NEEDED = ["court_setup.json", "court_calibration.json"]
COURT_VIEWS = "court_views"
# How often status.json and worker.log say the worker is alive (during every stage, printing or not).
HEARTBEAT_SECONDS = 30
# How often the outbox is brought up to date while main.py runs.
UPDATE_SECONDS = 60


def parse_args():
    parser = argparse.ArgumentParser(description="Process the games in a Google Drive folder.")
    parser.add_argument("--drive-root", default=DEFAULT_DRIVE_ROOT,
                        help="the Drive folder with models/, inbox/ and outbox/ (default: %(default)s)")
    parser.add_argument("--once", action="store_true", help="process what is there now and exit, instead of polling")
    parser.add_argument("--poll-seconds", type=int, default=60, help="how often to look in the inbox (default 60)")
    parser.add_argument("--idle-minutes", type=int, default=15,
                        help="stop by itself after this long with nothing to do (default 15; 0 = keep waiting)")
    parser.add_argument("--no-videos", action="store_true",
                        help="leave the videos (tracked.mp4, tactical.mp4) out of the outbox; they are big")
    parser.add_argument("--need-gpu", action="store_true",
                        help="stop at once when this machine has no graphics card (the notebook passes this: a game "
                             "on Colab's CPU takes days and uses compute units all the while)")
    parser.add_argument("--no-topdown-video", action="store_true",
                        help="do not make the top-down video (tactical.mp4); the positions and stats are made all the same")
    return parser.parse_args()


# ---------------------------------------------------------------- the Drive folder

class Drive:
    """The paths inside one place of the Drive folder (the top level, or one season folder), and the log file.

    A season folder has its own inbox/ and outbox/ (and models/), but the log, the number reader's files and the
    player finder are shared with the top level (`top`), so nothing is uploaded twice.
    """

    def __init__(self, root, top=None):
        self.root = Path(root)
        self.top = Path(top) if top else self.root
        self.models = self.root / "models"
        # Where models are looked for, the top level first: a season's own models/ may add to them.
        self.model_dirs = [self.models] if self.top == self.root else [self.top / "models", self.models]
        self.easyocr = self.top / "models" / "easyocr"
        self.inbox = self.root / "inbox"
        self.outbox = self.root / "outbox"
        self.log_file = self.top / "worker.log"

    def make_folders(self):
        if not self.top.is_dir():
            sys.exit(f"Cannot find the Drive folder {self.top}\n"
                     "Is Google Drive mounted, and is the folder name at the top of the notebook right?")
        folders = [self.models, self.inbox, self.outbox] + ([self.easyocr] if self.top == self.root else [])
        for folder in folders:
            folder.mkdir(exist_ok=True)
        # On Colab the project is a fresh copy from GitHub, which has no data folders (on the
        # laptop they are links to the data folder; those are left as they are).
        for folder in (config.CLIPS_DIR, config.MODELS_DIR, config.DATA_DIR, config.OUTPUTS_DIR, config.CROPS_DIR):
            folder.mkdir(exist_ok=True)

    def log(self, text, screen=True):
        """One line from this program: on the screen and in worker.log, with the time (screen=False: the log only)."""
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}"
        if screen:
            print(line, flush=True)
        with open(self.log_file, "a", encoding="utf-8") as log:
            log.write(line + "\n")

    def videos(self):
        """The game videos in the inbox, in name order."""
        return sorted(path for path in self.inbox.iterdir()
                      if path.is_file() and path.suffix.lower() in VIDEO_TYPES and not path.name.startswith("."))

    def court_files_ready(self, stem):
        return all((self.inbox / stem / name).exists() for name in COURT_NEEDED)


# ---------------------------------------------------------------- copying files

def changed(source, target):
    """True when target is missing, or source is bigger/smaller or newer (by more than a second)."""
    if not target.exists():
        return True
    a, b = source.stat(), target.stat()
    return a.st_size != b.st_size or a.st_mtime > b.st_mtime + 1


def copy_file(source, target):
    """Copy one file, keeping its modification time when the target folder allows it.

    Google Drive's folder on the laptop (a drvfs mount) refuses to set times and permissions, so a plain
    shutil.copy2 would copy the file and then stop with "Operation not permitted". The file matters;
    the time is kept where it can be.
    """
    shutil.copyfile(source, target)
    try:
        shutil.copystat(source, target)
    except OSError:
        pass


# How many files are copied at once. Google Drive hands small files over one at a time and slowly (a game has
# tens of thousands of jersey pictures); several at once is several times quicker. The copies are the same.
COPY_THREADS = 8
# A folder copy with this many files or more says how far it is (in worker.log and the Colab cell).
TELL_EVERY = 2000


def copy_tree(source, target, mirror=False, skip_videos=False, leave_out=None, tell=None):
    """Copy the files under source to target, only the new and changed ones, COPY_THREADS at a time.

    mirror=True also deletes files in target that are no longer under source (the
    pipeline removes its unfinished-work folders when a stage finishes; the outbox must not
    keep them, or the next session would "carry on" with work that is already done).
    The copy keeps the modification times where the folder allows it (Google Drive's folder on the laptop
    refuses to set them: there the copy is still made, and changed() falls back to the size).
    leave_out: a top folder name under source that is not copied now (and not deleted by mirror either).
    tell(done, total): called every TELL_EVERY files, so a long copy can say how far it is.
    Returns how many files were looked at.
    """
    source, target = Path(source), Path(target)
    if not source.is_dir():
        return 0

    def wanted(path, top):
        if skip_videos and path.suffix.lower() == ".mp4":
            return False
        return not (leave_out and path.relative_to(top).parts[0] == leave_out)

    def bring(path):
        copy = target / path.relative_to(source)
        if changed(path, copy):
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy_file(path, copy)

    paths = [path for path in source.rglob("*") if path.is_file() and wanted(path, source)]
    with ThreadPoolExecutor(COPY_THREADS) as pool:
        for count, _ in enumerate(pool.map(bring, paths), 1):
            if tell and count % TELL_EVERY == 0:
                tell(count, len(paths))
    if mirror and target.is_dir():
        for path in target.rglob("*"):
            if path.is_file() and wanted(path, target) and not (source / path.relative_to(target)).exists():
                path.unlink()
        for folder in sorted(target.rglob("*"), reverse=True):      # deepest first
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
    return len(paths)


TIMES_FILE = "file_times.json"


def note_times(outbox, folders):
    """Write down when each result file was made (outbox/<game>/file_times.json): {"data/tracks.json": 1796.., ...}.

    Which stages are done is read off the files' times (main.up_to_date: a stage is done while its files are no
    older than what they were made from). Google Drive does not keep those times: a file there gets the moment it
    was copied, in whatever order the copy went. So a session that carried on from the outbox could find finished
    stages looking unfinished and do hours of work again. The times are kept in this file instead and put back by
    put_times_back."""
    times = {}
    for name, folder in folders.items():
        folder = Path(folder)
        if folder.is_dir():
            for path in folder.rglob("*"):
                if path.is_file():
                    times[f"{name}/{path.relative_to(folder).as_posix()}"] = path.stat().st_mtime
    temp = outbox / (TIMES_FILE + ".tmp")
    outbox.mkdir(parents=True, exist_ok=True)
    temp.write_text(json.dumps(times), encoding="utf-8")
    os.replace(temp, outbox / TIMES_FILE)


def put_times_back(outbox, folders):
    """Give the files just copied in from the outbox the times note_times wrote down. A file not in the list, or an
    outbox with no list (made by an older worker), keeps the time the copy gave it."""
    try:
        times = json.loads((outbox / TIMES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    done = 0
    for key, stamp in times.items():
        name, _, rest = key.partition("/")
        path = Path(folders[name]) / rest if name in folders else None
        if path is not None and path.is_file():
            try:
                os.utime(path, (float(stamp), float(stamp)))
                done += 1
            except (OSError, TypeError, ValueError):
                pass
    return done


def read_status(drive, stem):
    path = drive.outbox / stem / "status.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        return {}


def write_status(drive, stem, status):
    """Write status.json in one go (a temporary file renamed into place), so a reader never sees half of it."""
    folder = drive.outbox / stem
    folder.mkdir(parents=True, exist_ok=True)
    status["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    # The words above are in this machine's clock (UTC on Colab); the numbers below are the moment itself,
    # so the laptop can show the times in its own clock.
    status["updated_at"] = time.time()
    if status.get("started") and not status.get("started_at"):
        status["started_at"] = time.time()
    if status.get("finished") and not status.get("finished_at"):
        status["finished_at"] = time.time()
    temp = folder / "status.json.tmp"
    temp.write_text(json.dumps(status, indent=2), encoding="utf-8")
    os.replace(temp, folder / "status.json")


# ---------------------------------------------------------------- one game

def local_video(drive, video):
    """Copy the video to clips/ (once; a copy cut short by the session ending is done again)."""
    target = config.CLIPS_DIR / video.name
    if changed(video, target):
        drive.log(f"Copying {video.name} to the clips folder ({video.stat().st_size / 1e6:.0f} MB)...")
        copy_file(video, target)
    return f"clips/{video.name}"


def bring_in(drive, stem, video):
    """Everything main.py needs, into the project's folders: the models, the video, the court files
    and the results so far (from the outbox, after a session ended part-way)."""
    for folder in drive.model_dirs:
        copy_tree(folder, config.MODELS_DIR)
    if not config.PLAYER_MODEL.exists():
        # No trained detector and no player finder: the detect stage falls back to the Colab base model
        # (config.COLAB_BASE_MODEL, yolov8m), which knows people and balls but not referees or hoops.
        drive.log(f"No player_detector.pt in {drive.top / 'models'}: finding players with {config.COLAB_BASE_MODEL} instead "
                  "(it knows people and the ball, not referees or hoops). Upload a trained detector for better results.")
    local = local_video(drive, video)
    outbox = drive.outbox / stem
    # The result files first (few, and all the stages need them), the pictures last: tens of thousands of small
    # files, which Google Drive hands over slowly. Each step says what it is doing, so a long one is not silent.
    for name, folder in (("data", config.data_dir(local)), ("outputs", config.output_dir(local)),
                         ("crops", config.crops_dir(local))):
        drive.log(f"Bringing back the earlier results: {name}/ ...")
        count = copy_tree(outbox / name, folder,
                          tell=lambda done, total, name=name: drive.log(f"  {name}/: {done} of {total} files"))
        drive.log(f"  {name}/: {count} files, done.")
    # Before the court files: one the coach marked again since must stay newer than the results made from the old one.
    put_times_back(outbox, {"data": config.data_dir(local), "outputs": config.output_dir(local)})
    court = drive.inbox / stem
    for name in COURT_FILES + GAME_FILES:
        if (court / name).exists() and changed(court / name, config.data_dir(local) / name):
            copy_file(court / name, config.data_dir(local) / name)
    copy_tree(court / COURT_VIEWS, config.data_dir(local) / COURT_VIEWS)
    return local, ""


AFTER_JERSEYS = main.STAGES[main.STAGES.index("jerseys") + 1:]
DIGITS = "digits"       # crops/<game>/digits: every jersey picture read, small. Tens of thousands of files.


def send_out(drive, stem, local, no_videos, pictures=True):
    """The results so far, to the outbox: the result files first, the pictures after them.

    pictures=False leaves the jersey pictures (crops/<game>/digits) for later: looking through tens of thousands
    of files on Google Drive takes many minutes, and the result files must not wait for that. PictureSender sends
    them on the side; the copy when the game ends (pictures=True) brings everything up to date.
    """
    outbox = drive.outbox / stem
    copy_tree(config.data_dir(local), outbox / "data", mirror=True)
    note_times(outbox, {"data": config.data_dir(local), "outputs": config.output_dir(local)})
    copy_tree(config.output_dir(local), outbox / "outputs", mirror=True, skip_videos=no_videos)
    copy_tree(config.crops_dir(local), outbox / "crops", mirror=True, leave_out=None if pictures else DIGITS)
    # The number reader's model files, so the next session does not download them again.
    copy_tree(config.MODELS_DIR / "easyocr", drive.easyocr)


class PictureSender:
    """Sends the jersey pictures (crops/<game>/digits) to the outbox on the side, one round at a time, so the
    result files and the heartbeat never wait for them. A round only copies new and changed pictures."""

    def __init__(self, drive, stem, local):
        self.source = config.crops_dir(local) / DIGITS
        self.target = drive.outbox / stem / "crops" / DIGITS
        self.thread = None

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self):
        """Start a round, unless one is still going."""
        if not self.busy():
            self.thread = threading.Thread(target=self.round, daemon=True, name="jersey-pictures-out")
            self.thread.start()

    def round(self):
        try:
            copy_tree(self.source, self.target)
        except OSError:
            pass        # Drive hiccup: the next round, or the copy when the game ends, brings them

    def wait(self):
        if self.thread is not None:
            self.thread.join()


class Pulse:
    """The heartbeat, in a thread of its own: status.json and worker.log say "still alive" every HEARTBEAT_SECONDS
    for as long as a game is worked on, also while files are copied in or out (which can take an hour with Google
    Drive). Before, the heartbeat stopped during those copies and the dashboard said Colab had stopped."""

    def __init__(self, drive, stem, status, seconds=None):
        self.drive, self.stem, self.status = drive, stem, status
        self.seconds = HEARTBEAT_SECONDS if seconds is None else seconds
        self.stage = ""
        self.lines = None           # what main.py printed so far, once it runs
        self.seen = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.beat_on, daemon=True, name="heartbeat")

    def beat(self, stage=None, screen=False):
        """One heartbeat now (and from now on the stage is `stage`)."""
        with self.lock:
            if stage is not None:
                self.stage = stage
            lines = self.lines[:] if self.lines is not None else None
            # On the screen only when main.py has been silent since the last one; its own lines say the same otherwise.
            heartbeat(self.drive, self.stem, self.status, self.stage, lines,
                      screen=screen or (lines is not None and len(lines) == self.seen))
            self.seen = len(lines) if lines is not None else 0

    def beat_on(self):
        while not self.stop.wait(self.seconds):
            try:
                self.beat()
            except OSError:
                pass        # Drive hiccup: the next beat says it

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(10)
        with self.lock:     # a beat that is being written finishes before the game's last status is
            pass


def stages_done(local):
    return {stage: main.stage_status(local, stage) for stage in main.STAGES}


def progress_line(lines):
    """One plain line from what main.py printed so far: "Stage 1 of 7: detect - frame 300 of 6000 (5%) ..."."""
    progress = read_progress(lines)
    if not progress["step"]:
        return "starting", None
    line = f"Stage {progress['step_number']} of {progress['step_count']}: {progress['step']}"
    if progress["detail"]:
        line += " - " + progress["detail"]
    return line, progress["how_far"]


def frames_from(detail):
    """(3000, 100809) from main.py's progress line "frame 3000 of 100809 (3%) | ..." (or "read 40 of 600 frames");
    (None, None) when the line counts nothing."""
    found = re.match(r"(?:frame |read )?(\d+) of (\d+)", str(detail or "").strip())
    return (int(found[1]), int(found[2])) if found else (None, None)


def utc_now():
    """The time as the heartbeat writes it, in words: "2026-11-23 10:40:12 UTC"."""
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())


def heartbeat(drive, stem, status, stage, lines=None, screen=True):
    """Say "still alive" in status.json and worker.log: the stage, the frame it is at and the time (UTC).

    This is what the dashboard watches: a status that says running with a heartbeat older than ten minutes is a
    game Colab stopped on. `stage` is the worker's own step ("copying the video in", "starting main.py", "copying
    the results out"); with `lines` (what main.py has printed so far) main.py's stage and frame count win once it
    has reached a stage. screen=False keeps the line out of the Colab cell's output (worker.log always gets it).
    """
    frame = frames = None
    if lines is not None:
        progress = read_progress(lines)
        if progress["step"]:
            stage = progress["step"]
            frame, frames = frames_from(progress["detail"])
        status["progress"], status["how_far"] = progress_line(lines)
    status.update(stage=stage, frame=frame, frames=frames, heartbeat=utc_now(), heartbeat_at=time.time())
    write_status(drive, stem, status)
    where = f"frame {frame} of {frames}" if frames else ""
    drive.log(f"heartbeat: {stage}" + (f" - {where}" if where else "") + f" - {status['heartbeat']}", screen=screen)


def pipeline_command(local):
    """The main.py command for one game. On Colab the detector looks at pictures config.COLAB_IMGSZ wide (1280), so
    the ball stays about 20 pixels wide; the laptop keeps 640."""
    return [sys.executable, str(config.PROJECT_ROOT / "src" / "main.py"), "--video", local,
            "--imgsz", str(config.COLAB_IMGSZ)]


def run_pipeline(drive, stem, local, status, no_videos, pulse=None):
    """Run main.py on the video, showing and logging its output, with a heartbeat in status.json every 30 seconds
    and the outbox brought up to date every minute, whether or not main.py is printing anything.

    Returns main.py's exit code and the lines it printed.
    """
    command = pipeline_command(local)
    drive.log("Running: " + " ".join(command))
    # PYTHONUNBUFFERED: every printed line arrives at once. HOOPS_ON_COLAB tells main.py's stages they are on Colab
    # (the bigger base model as a fallback, the ball tiles).
    env = dict(os.environ, PYTHONUNBUFFERED="1", HOOPS_ON_COLAB="1")
    # The game's own detector (chosen on its Pipeline tab), when that model file came in with the others.
    own = config.game_detector(local)
    env.update(config.detector_env(local))
    if own and "HOOPS_DETECTOR" not in env:
        drive.log(f"{stem} asks for {own}, which is not in Drive's models folder: using the usual model instead.")
    elif own:
        drive.log(f"{stem} is processed with its own model, {own}.")
    process = subprocess.Popen(command, cwd=config.PROJECT_ROOT, env=env, text=True, errors="replace",
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines = []
    log = open(drive.log_file, "a", encoding="utf-8", buffering=1)       # 1 = save line by line

    def read_output():
        # Its own thread: main.py's lines arrive whenever it prints them, and the loop below keeps time by itself,
        # so a stage that prints nothing for a while (the top-down video), or one that hangs, still gets heartbeats.
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
            lines.append(line.rstrip("\n"))

    reader = threading.Thread(target=read_output, daemon=True, name="main-py-output")
    reader.start()
    last_heartbeat = last_update = time.time()
    seen = 0            # how many lines main.py had printed at the last heartbeat
    pictures = PictureSender(drive, stem, local)
    pictures_sent = False
    if pulse:
        pulse.lines = lines         # the heartbeat thread reads main.py's stage and frame from these
    try:
        while reader.is_alive():
            reader.join(1)
            now = time.time()
            if not pulse and now - last_heartbeat >= HEARTBEAT_SECONDS:
                # On the screen only when main.py has been silent since the last one; its own lines say the same otherwise.
                heartbeat(drive, stem, status, "starting main.py", lines[:], screen=len(lines) == seen)
                seen = len(lines)
                last_heartbeat = now
            if now - last_update >= UPDATE_SECONDS:
                # The result files every minute. The jersey pictures go once, on the side, when the jersey stage is
                # over: Colab uploads to Drive through one waiting line, and tens of thousands of pictures put into
                # it while the numbers are still being read would hold the result files up behind them.
                send_out(drive, stem, local, no_videos, pictures=False)
                if not pictures_sent and read_progress(lines[:])["step"] in AFTER_JERSEYS:
                    pictures.start()
                    pictures_sent = True
                last_update = time.time()
    except KeyboardInterrupt:
        # Ctrl+C, or the notebook cell was interrupted. main.py gets the same signal and
        # saves its progress; give it time to do so.
        drive.log("Stopping... (main.py is saving its progress)")
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            process.kill()
        raise
    finally:
        reader.join(5)
        log.close()
        pictures.wait()         # one round at a time: the copy that follows brings the rest
    return process.wait(), lines


def failure_from(lines, code):
    """What went wrong in main.py, from what it printed: (stage, error, traceback).

    The stage is the last "=== Stage n of m: name" line. The traceback is Python's, from "Traceback (most recent
    call last):" to its last line, which names the error. A stage that stopped itself with plain words (sys.exit)
    prints no traceback: then its last lines are the error.
    """
    stage = read_progress(lines)["step"] or "starting main.py"
    starts = [index for index, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")]
    if starts:
        trace = "\n".join(lines[starts[-1]:]).rstrip()
        error = next((line.strip() for line in reversed(lines[starts[-1]:]) if line.strip() and not line.startswith(" ")), "")
        return stage, error or "an error with no words", trace
    tail = [line for line in lines if line.strip()][-5:]
    error = f"main.py stopped with exit code {code}."
    if code in (-9, 137):
        error += " (Exit code -9 means the machine ran out of memory.)"
    return stage, error + " Its last lines:\n" + "\n".join(tail), ""


def fail(drive, stem, status, stage, error, trace=""):
    """Write a failure down, in status.json and worker.log: the stage, the error and the traceback; state failed."""
    status.update(state="failed", finished=time.strftime("%Y-%m-%d %H:%M:%S"), progress="", how_far=None,
                  message=f"Failed in the '{stage}' stage: {error}",
                  error={"stage": stage, "error": error, "traceback": trace, "when": utc_now()})
    write_status(drive, stem, status)
    drive.log(f"--- {stem}: failed in the '{stage}' stage: {error}" + (f"\n{trace}" if trace else ""))


def process_game(drive, video, no_videos):
    """Run one game through the pipeline. Returns the state written to status.json.

    Every step is wrapped: whatever goes wrong is written to status.json and worker.log with the stage, the error
    and the traceback (see fail), the status says failed, and the worker goes on to the next game.
    """
    stem = video.stem
    earlier = read_status(drive, stem)
    status = {"state": "running", "started": earlier.get("started") or time.strftime("%Y-%m-%d %H:%M:%S"),
              "finished": None, "stages": {}, "progress": "preparing", "how_far": None, "message": "", "error": None,
              "stage": "", "frame": None, "frames": None, "heartbeat": None, "heartbeat_at": None}
    stage = "copying the video in"
    drive.log(f"--- {video.name}: starting" + (" (carrying on from an earlier session)" if earlier else ""))
    local = None
    pulse = Pulse(drive, stem, status)
    pulse.beat(stage)
    try:
        with pulse:
            local, problem = bring_in(drive, stem, video)
            if problem:
                stage = None
            else:
                # Which stages are done already is worked out before and after the run, not every minute:
                # the check reads tracks.json, which is big for a full game.
                status["stages"] = stages_done(local)
                stage = "starting main.py"
                pulse.beat(stage)
                code, lines = run_pipeline(drive, stem, local, status, no_videos, pulse)
                pulse.lines = None
                stage = "copying the results out"
                pulse.beat(stage)
                # The result files first: they are in Drive within a minute, whatever the pictures take.
                send_out(drive, stem, local, no_videos, pictures=False)
                drive.log("The result files are in the outbox. Sending the jersey pictures...")
                send_out(drive, stem, local, no_videos)
                stages = stages_done(local)
        if problem:
            fail(drive, stem, status, "copying the video in", problem)
            return "failed"
    except KeyboardInterrupt:
        if local:
            send_out(drive, stem, local, no_videos)
            status["stages"] = stages_done(local)
        status.update(state="failed", finished=time.strftime("%Y-%m-%d %H:%M:%S"), progress="",
                      message="Stopped by hand. Run the worker again and it carries on where it stopped.")
        write_status(drive, stem, status)
        drive.log(f"--- {video.name}: stopped by hand; the results so far are in the outbox")
        raise
    except Exception as why:        # noqa: BLE001  anything else: written down with its traceback, then the next game
        fail(drive, stem, status, stage, f"{type(why).__name__}: {why}", traceback.format_exc())
        return "failed"

    status["stages"] = stages
    if code == 0 and all(state == "done" for state in stages.values()):
        state, message = "done", "Every stage is done."
    elif court_mapper.setup_missing(local) and all(stages[s] == "done" for s in main.STAGES if s not in main.NEEDS_COURT):
        state = "needs_court"
        message = ("Detection, teams and jersey numbers are done. Mark the court on the laptop and put "
                   f"the court files in inbox/{stem}/; the positions and stats are made then.")
    else:
        fail(drive, stem, status, *failure_from(lines, code))
        (config.CLIPS_DIR / video.name).unlink(missing_ok=True)
        return "failed"
    status.update(state=state, finished=time.strftime("%Y-%m-%d %H:%M:%S"), progress="", how_far=None, message=message)
    write_status(drive, stem, status)
    # The local copy of the video is not needed any more (the inbox keeps the original). The
    # results stay local too, but the outbox has them all, and on Colab the local disk is wiped anyway.
    (config.CLIPS_DIR / video.name).unlink(missing_ok=True)
    drive.log(f"--- {video.name}: {state}. {message.splitlines()[0]}")
    return state


# ---------------------------------------------------------------- the loop

def games_to_do(drive, attempted):
    """The inbox videos that want work: not done, not waiting for the court, not failed in this run."""
    todo = []
    for video in drive.videos():
        state = read_status(drive, video.stem).get("state")
        if state == "done":
            continue
        if state == "needs_court" and not drive.court_files_ready(video.stem):
            continue
        if attempted.get(f"{drive.root}/{video.stem}") == "failed":
            continue
        todo.append(video)
    return todo


def drives_of(top):
    """The old top level, then each season folder: every place that has an inbox to look in."""
    return [Drive(top)] + [Drive(folder, top=top) for folder in drive_layout.season_dirs(top)]


NO_GPU = ("This machine has no graphics card, so nothing was started: a game on the CPU takes days.\n"
          "In Colab: Runtime > Change runtime type, pick a GPU (try them in this order: {order}) and Run all again.\n"
          "If Colab says a card is not available, pick the next one in that order, or try again a little later.")


def machine_words():
    """What this machine is, for the log: the graphics card (and which to pick next time) and the CPU cores."""
    card = config.gpu_advice() or "No graphics card: everything runs on the CPU."
    return f"{card} CPU cores: {config.cpu_count()}."


def run(drive_root, once=False, poll_seconds=60, no_videos=False, idle_minutes=15, need_gpu=False, topdown_video=True):
    drive = Drive(drive_root)
    drive.make_folders()
    drive.log(machine_words())
    if need_gpu and config.device() == "cpu":
        drive.log(NO_GPU.format(order=", ".join(config.GPU_ORDER)))
        return 2
    if not topdown_video:
        # Here too, not only for main.py: this program asks main.stage_status which stages are done.
        os.environ["HOOPS_SKIP_TOPDOWN_VIDEO"] = "1"
        drive.log("The top-down video (tactical.mp4) is left out of this run, as asked.")
    drive_layout.mark_layout(drive.root, "process")   # tells the dashboard it may send games into the season folders
    # (Which device the models run on is printed by main.py when the detection starts.)
    drive.log(f"Worker started. Drive folder: {drive.root}")
    seasons = [each.root.name for each in drives_of(drive.root)[1:]]
    if seasons:
        drive.log("Season folders: " + ", ".join(seasons))
    attempted = {}      # "<folder>/<game>" -> the state it ended in, in this run of the program
    idle_since = None   # when the inboxes last had nothing to do
    while True:
        places = drives_of(drive.root)          # looked at again every round: a season folder made meanwhile counts
        for each in places[1:]:
            each.make_folders()
        todo = [(each, video) for each in places for video in games_to_do(each, attempted)]
        for each, video in todo:
            attempted[f"{each.root}/{video.stem}"] = process_game(each, video, no_videos)
        if once:
            drive.log(f"{len(todo)} game(s) processed; stopping (--once).")
            return
        if todo:
            idle_since = None
        else:
            idle_since = idle_since or time.time()
            waited = (time.time() - idle_since) / 60
            if idle_minutes and waited >= idle_minutes:
                # Stopping by itself: a Colab session that waits all night costs compute units for nothing.
                drive.log(f"Nothing to do for {idle_minutes} minutes; stopping. Run the notebook again when a game is in the inbox.")
                return
            left = f"{max(1, round(idle_minutes - waited))} min" if idle_minutes else "never"
            print(f"Nothing to do. Looking again in {poll_seconds} seconds (stops by itself in {left}; "
                  "Ctrl+C or the stop button stops it now).", flush=True)
        time.sleep(poll_seconds)


if __name__ == "__main__":
    args = parse_args()
    try:
        sys.exit(run(args.drive_root, args.once, args.poll_seconds, args.no_videos, args.idle_minutes,
                     need_gpu=args.need_gpu, topdown_video=not args.no_topdown_video))
    except KeyboardInterrupt:
        print("\nWorker stopped. Start it again and it carries on with whatever was not finished.")
