"""The download step: a game's video is fetched the moment the game is added, with no button to press.

Where the video comes from, in this order (docs/workflow.md, "The download step"):
    1. It is already in the clips folder (or one season folder down): the nightly download, or a file the coach
       saved there. The step is done at once and the pages say "Uploaded" with the file's size.
    2. A download command is set in Settings ("download_script"). It is run once per game, in a background
       thread, with the opponent, the date and where to put the file. Its output is read for "NN%" lines; when
       it prints none, how far it is comes from the size of the file (or <file>.part) it writes against a total
       it printed ("Content-Length: 1234" or "total 1234"), when it printed one.
    3. Neither: the game waits ("Waiting for the nightly download"), and the pages say whether a command is set.

Every state is kept in the game's own data folder, data/<stem>/download.json, so a dashboard restart loses
nothing: resume() finishes a download whose file has since arrived, starts an interrupted one again, and a
sweep every minute notices a waiting game's video turning up. A game waiting for a download that does not have
a video yet is a fixture on the season's schedule; the record remembers it (season_id, fixture_id) and links the
video to it the moment the file is there (library.update_fixture), which fills the game's info in.

    status(stem)                the live state of one game's download (see STATE_WORDS)
    start(stem, opponent, date, season_id, fixture_id)   the trigger: called by POST /api/pipeline/add
    all_status()                every game with a record, for the Home page's poll
    resume()                    at the dashboard's start; also starts the minute sweep
    expected_stem(opponent, date)   "Opponent A", "2026-11-17" -> "Opponent-A_2026-11-17"

The record: {"stem", "opponent", "date", "season_id", "fixture_id", "state": "queued" | "downloading" | "done" |
"failed" | "waiting", "percent" (0..100 or None), "bytes", "total" (or None), "error", "started", "finished",
"destination", "command" (what was run, for the log)}.
"""
import datetime
import os
import re
import shlex
import subprocess
import threading
import time
from pathlib import Path

import config
import dash_common
import library

RECORD = "download.json"
SWEEP_SECONDS = 60
CHECK_STALE_SECONDS = 120      # Home says "Clips folder last checked 3 min ago" once the last look is older than this
PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
TOTAL = re.compile(r"(?:content-length|total)\D{0,4}(\d{6,})", re.I)
PLACEHOLDERS = ("{opponent}", "{date}", "{dest}", "{stem}")
STATES = ("queued", "downloading", "done", "failed", "waiting")

# The pill on the Home and Games pages, by state.
STATE_WORDS = {"queued": "Queued", "downloading": "Downloading", "done": "Uploaded", "failed": "Download failed",
               "waiting": "Waiting", "missing": "No video"}

_jobs = {}          # stem -> {"process": Popen or None, "thread": Thread}
_lock = threading.Lock()
_sweeper = None


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def fmt_bytes(count):
    count = float(count or 0)
    if count >= 1e9:
        return f"{count / 1e9:.1f} GB"
    if count >= 1e6:
        return f"{count / 1e6:.0f} MB"
    return f"{count / 1e3:.0f} KB"


# ---------------------------------------------------------------- names and files

def expected_stem(opponent, date):
    """The file name the nightly download gives a game: <Opponent-Name>_<YYYY-MM-DD>, spaces as hyphens, so that
    library.guess_from_name reads the same opponent and date back out of it."""
    words = re.sub(r"[^A-Za-z0-9 '&.-]+", "", str(opponent or "")).replace("-", " ").split()
    name = "-".join(words) or "Game"
    return f"{name}_{library.check_date(date)}"


def record_file(stem):
    return config.DATA_DIR / stem / RECORD


def read_record(stem):
    saved = dash_common.read_json(record_file(stem), None)
    return saved if isinstance(saved, dict) and saved.get("stem") == stem else None


def write_record(stem, record):
    path = record_file(stem)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        config.save_json(path, record, indent=2)
    except (OSError, SystemExit):
        pass            # a card that cannot be written: the state is still kept in memory until the next write


def season_folder_name(date):
    """The season folder a game's video belongs in, by its date: "2026-12-08" -> "2026-2027" (August to July, as
    library.season_name_for counts). "" when there is no real date."""
    try:
        day = datetime.date.fromisoformat(str(date or "").strip())
    except ValueError:
        return ""
    first = day.year if day.month >= 8 else day.year - 1
    return f"{first}-{first + 1}"


def destination(stem, date=""):
    """Where a downloaded video is put: the season's folder in the videos folder (E:\\hoops-videos\\2026-2027\\<stem>.mp4),
    by the game's date (the one given, else the one in the name). Without a date, the videos folder itself."""
    folder = season_folder_name(date) or season_folder_name(library.guess_from_name(stem)["date"])
    return config.CLIPS_DIR / folder / f"{stem}.mp4" if folder else config.CLIPS_DIR / f"{stem}.mp4"


_index = (None, {})     # (what the folders looked like, {stem: (video, size)}): the clips folder is on a slow drive
_checked_at = None      # time.time() of the last link_new_videos pass that could read the clips folder


def checked():
    """When the clips folder was last looked at for new videos (the minute sweep, or Refresh in Settings > Add a game):
    {"seconds_ago": int or None (never yet), "stale": True when older than CHECK_STALE_SECONDS or never, "words"}.
    Reads nothing on the drive, so Home never waits on it."""
    if _checked_at is None:
        return {"seconds_ago": None, "stale": True, "words": "Clips folder not checked yet"}
    ago = max(0, int(time.time() - _checked_at))
    minutes = round(ago / 60)
    when = "just now" if ago < 60 else f"{minutes} min ago" if minutes < 60 else f"{round(ago / 3600)} h ago"
    return {"seconds_ago": ago, "stale": ago > CHECK_STALE_SECONDS, "words": f"Clips folder last checked {when}"}


def folders_signature():
    """The clips folder and the folders one level down, each with its modification time: a file added, renamed or
    removed changes its folder's time, so this says whether the index is still good. None when it cannot be read."""
    try:
        clips = config.CLIPS_DIR
        parts = [(str(clips), clips.stat().st_mtime_ns)]
        for path in sorted(clips.iterdir()):
            if path.is_dir() and not path.name.startswith((".", "_")):
                parts.append((str(path), path.stat().st_mtime_ns))
        return tuple(parts)
    except OSError:
        return None


def video_index():
    """{stem: ("clips/...", size)} for every video in the clips folder, read again only when a folder changed: a page
    that asks about forty games (or the Home poll every 2 seconds) reads the folder once, not forty times."""
    global _index
    signature = dash_common.noted(("folders_signature", str(config.CLIPS_DIR)), folders_signature)
    if signature is None:
        return {}
    seen, found = _index
    if seen != signature:
        found = {}
        for path in dash_common.video_files():
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            found[path.stem] = (dash_common.clip_name(path), size)
        _index = (signature, found)
    return found


def forget_index():
    global _index
    _index = (None, {})


def video_size(stem):
    """(the video as "clips/...", its size) when the game's video is in the clips folder, else (None, 0)."""
    return video_index().get(stem, (None, 0))


def script_setting():
    return str(dash_common.load_settings().get("download_script") or "").strip()


def command_for(template, opponent, date, dest, stem):
    """The command to run: the template's words with {opponent}, {date}, {dest} and {stem} filled in; a template that
    names none of them gets  --opponent X --date Y --dest Z  added at the end."""
    # shlex reads a backslash as an escape (the Unix way); Windows paths are full of them, so each is doubled first.
    words = shlex.split(template.replace("\\", "\\\\") if config.ON_WINDOWS else template)
    filled = {"{opponent}": str(opponent or ""), "{date}": str(date or ""), "{dest}": str(dest), "{stem}": stem}
    if any(mark in word for word in words for mark in PLACEHOLDERS):
        out = []
        for word in words:
            for mark, value in filled.items():
                word = word.replace(mark, value)
            out.append(word)
        return out
    return words + ["--opponent", filled["{opponent}"], "--date", filled["{date}"], "--dest", filled["{dest}"]]


# ---------------------------------------------------------------- the state the pages show

def running(stem):
    job = _jobs.get(stem)
    return bool(job and job["thread"].is_alive())


def view(stem, record, video, size):
    """The record as the pages get it, with the words and the percent worked out."""
    state = record.get("state") if record else None
    if video:
        state = "done"
    elif state not in STATES:
        state = "missing"
    percent = record.get("percent") if record else None
    total = record.get("total") if record else None
    done_bytes = size if video else (record.get("bytes") if record else 0) or 0
    if percent is None and state == "downloading" and total:
        percent = round(100 * done_bytes / total)
    if state == "done":
        percent = 100
    script = script_setting()
    if state == "done":
        message = f"Video in, {fmt_bytes(size)}" if size else "Video in"
    elif state == "downloading":
        message = f"Downloading{f' · {fmt_bytes(done_bytes)}' if done_bytes else ''}{f' of {fmt_bytes(total)}' if total else ''}"
    elif state == "queued":
        message = "Starting the download"
    elif state == "failed":
        message = record.get("error") or "The download failed."
    elif state == "waiting":
        message = "Waiting for the nightly download" + ("" if script else " (no download command set in Settings)")
    else:
        message = "No video in the clips folder yet"
    words = STATE_WORDS[state]
    if state == "downloading" and percent is not None:
        words = f"Downloading {int(percent)}%"
    return {"stem": stem, "state": state, "words": words, "message": message, "percent": percent, "bytes": done_bytes,
            "total": total, "size_words": fmt_bytes(size) if size else "", "video": video, "error": record.get("error") if record else None,
            "started": record.get("started") if record else None, "finished": record.get("finished") if record else None,
            "opponent": record.get("opponent", "") if record else "", "date": record.get("date", "") if record else "",
            "season_id": record.get("season_id") if record else None, "fixture_id": record.get("fixture_id") if record else None,
            "script_set": bool(script), "active": state in ("queued", "downloading")}


def status(stem):
    """The live download state of one game. A video that has turned up settles the record (and links its fixture)."""
    stem = str(stem or "").strip()
    record = read_record(stem)
    video, size = video_size(stem)
    if video and record and record.get("state") != "done":
        record = finish(stem, record, size)
    elif record and record.get("state") == "downloading" and not running(stem):
        # The thread is gone (the dashboard was closed mid-download and resume() did not take it up): say so.
        record = dict(record, state="failed", error="The download was interrupted (the dashboard was closed). Press Try again.")
        write_record(stem, record)
    return view(stem, record, video, size)


def all_status():
    """{stem: status} for every game with a download record (a dropped or nightly video without one is "done" when
    asked for by name, and needs no record)."""
    found = {}
    try:
        folders = sorted(path for path in config.DATA_DIR.iterdir() if path.is_dir() and not path.name.startswith(("_", ".")))
    except OSError:
        return found
    for folder in folders:
        if (folder / RECORD).is_file():
            found[folder.name] = status(folder.name)
    return found


def any_active(statuses=None):
    statuses = statuses if statuses is not None else all_status()
    return any(item["active"] for item in statuses.values())


# ---------------------------------------------------------------- finishing: the file is there

_finish_lock = threading.Lock()


def finish(stem, record, size=None):
    """The video is in the clips folder: the record says done, and the fixture (if any) takes the video.

    One at a time: the download thread and a page asking for the status can both see the file arrive at the same
    moment, and two threads writing the game's files at once would garble them. The second one finds it done."""
    with _finish_lock:
        current = read_record(stem)
        if current and current.get("state") == "done":
            return current
        if size is None:
            size = video_size(stem)[1]
        record = dict(record, state="done", percent=100, bytes=size, error=None, finished=record.get("finished") or now_text())
        # The fixture first, then the record: whoever sees "done" must also find the game linked.
        link_fixture(record)
        write_record(stem, record)
        return record


def link_fixture(record):
    """A game added before its video existed is a fixture on the schedule: give it the video now, which copies the
    opponent, date, home and squad into the game's info (library.push_fixture_into_game)."""
    stem, season_id, fixture_id = record.get("stem"), record.get("season_id"), record.get("fixture_id")
    if not (stem and season_id and fixture_id):
        return
    try:
        season = library.load_seasons()["seasons"].get(season_id)
        fixture = next((row for row in (season or {}).get("schedule", []) if row["id"] == fixture_id), None)
        if fixture and fixture.get("stem") != stem:
            library.update_fixture(season_id, fixture_id, {"stem": stem})
    except (library.Problem, OSError, KeyError):
        pass        # the fixture was removed, or the video is linked elsewhere: the game still has its video


def forget(stem):
    """Drop a pending record (the game got its video under another name). The folder goes too when it is empty."""
    path = record_file(stem)
    try:
        path.unlink()
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------- starting

def start(stem, opponent="", date="", season_id=None, fixture_id=None):
    """Start the download for a game (or settle it at once when the video is already there). Returns status(stem)."""
    stem = str(stem or "").strip()
    forget_index()                      # a game is being added: the folder may have changed since the last look
    old = read_record(stem) or {}
    record = {"stem": stem, "opponent": str(opponent or old.get("opponent") or ""), "date": str(date or old.get("date") or ""),
              "season_id": season_id or old.get("season_id"), "fixture_id": fixture_id or old.get("fixture_id"),
              "state": "queued", "percent": None, "bytes": 0, "total": None, "error": None, "started": now_text(),
              "finished": None, "destination": None, "command": None}
    record["destination"] = str(destination(stem, record["date"]))
    video, size = video_size(stem)
    if video:
        finish(stem, record, size)
        return status(stem)
    if running(stem):
        return status(stem)
    template = script_setting()
    if not template:
        record["state"] = "waiting"
        write_record(stem, record)
        return status(stem)
    write_record(stem, record)
    thread = threading.Thread(target=run_download, args=(stem,), daemon=True, name=f"download_{stem}")
    with _lock:
        _jobs[stem] = {"process": None, "thread": thread}
    thread.start()
    return status(stem)


def run_download(stem):
    """The thread: run the command, follow its output, then check the file is there."""
    record = read_record(stem) or {"stem": stem}
    dest = destination(stem, record.get("date"))
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)      # the season folder, the first time a game of it is fetched
    except OSError:
        pass                                                # the drive is away: the command fails and says so
    try:
        command = command_for(script_setting(), record.get("opponent"), record.get("date"), dest, stem)
    except ValueError as why:
        write_record(stem, dict(record, state="failed", error=f"The download command could not be read: {why}", finished=now_text()))
        return
    record.update(state="downloading", command=" ".join(command), started=now_text())
    write_record(stem, record)
    last_line, last_write = "", 0.0
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   cwd=str(config.PROJECT_ROOT), errors="replace")
    except OSError as why:
        write_record(stem, dict(record, state="failed", error=f"The download command could not be started: {why}", finished=now_text()))
        return
    with _lock:
        if stem in _jobs:
            _jobs[stem]["process"] = process
    for line in process.stdout:
        line = line.strip()
        if not line:
            continue
        last_line = line
        found = PERCENT.findall(line)
        if found:
            record["percent"] = max(0, min(100, int(float(found[-1]))))
        total = TOTAL.search(line)
        if total:
            record["total"] = int(total.group(1))
        record["bytes"] = file_bytes(dest)
        if time.time() - last_write > 1.0:
            write_record(stem, record)
            last_write = time.time()
    code = process.wait()
    forget_index()                      # the file was just written: look at the folder afresh
    video, size = video_size(stem)
    if video:
        finish(stem, record, size)
        return
    why = f"The download command ended with code {code} and no video called {stem} is in the clips folder."
    if last_line:
        why += f" Its last line: {last_line[:200]}"
    write_record(stem, dict(record, state="failed", error=why, finished=now_text()))


def file_bytes(dest):
    """How much of the file is written so far: the file itself, or the .part file a careful downloader writes."""
    for path in (dest, dest.with_name(dest.name + ".part")):
        try:
            return path.stat().st_size
        except OSError:
            continue
    return 0


# ---------------------------------------------------------------- at the start, and every minute

def fixture_taken(record):
    """True when the fixture this pending record waits for already has a video (added under another name)."""
    season_id, fixture_id = record.get("season_id"), record.get("fixture_id")
    if not (season_id and fixture_id):
        return False
    try:
        season = library.load_seasons()["seasons"].get(season_id) or {}
    except library.Problem:
        return False
    fixture = next((row for row in season.get("schedule", []) if row["id"] == fixture_id), None)
    return bool(fixture and fixture.get("stem") and fixture["stem"] != record.get("stem"))


# ---------------------------------------------------------------- the clips-folder watcher

def name_key(text):
    """"Opponent A School" / "opponent-a-school" / "Opponent-A" -> "opponentaschool"."""
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def same_opponent(from_file, names):
    """The file's opponent ("Opponent A") is the fixture's team when one name starts the other
    (a file may drop "School" or "Academy"). Empty names never match."""
    key = name_key(from_file)
    if len(key) < 3:
        return False
    for name in names:
        other = name_key(name)
        if len(other) >= 3 and (key == other or key.startswith(other) or other.startswith(key)):
            return True
    return False


def unclaimed_videos():
    """Stems of the videos in the clips folder that are no game yet (no opponent typed, no season)."""
    found = []
    for path in dash_common.video_files():
        stem = path.stem
        info = library.game_info(stem)
        if info.get("opponent") or info.get("opponent_id") or info.get("season_id") not in (None, "", library.UNASSIGNED):
            continue
        if info.get("duplicate_of"):          # a second copy of a game that is already linked
            continue
        found.append(stem)
    return found


def link_new_videos():
    """The nightly download's files land in the clips folder as <Opponent>_<YYYY-MM-DD>.mp4. A file whose name
    matches a game on a season's schedule (same day, same opponent, no video yet) is linked to it at once
    (library.update_fixture), which fills the game's info: the game is then at Mark the court with no button
    pressed. A file that matches nothing stays a "new video" for the one-click add. Returns [(stem, season_id,
    fixture_id)] linked.
    It reads the clips folder (a slow drive that may be asleep), so it runs only in the minute sweep thread and when
    Refresh is pressed in Settings > Add a game, never inside a page's answer (pipeline.home)."""
    global _checked_at
    linked = []
    try:
        stems = unclaimed_videos()
    except OSError:
        return linked
    if config.CLIPS_DIR.is_dir():
        _checked_at = time.time()
    if not stems:
        return linked
    try:
        seasons = library.load_seasons()["seasons"]
        teams = library.load_teams()["teams"]
    except (library.Problem, OSError):
        return linked
    for stem in stems:
        guess = library.guess_from_name(stem)
        if not guess["date"]:
            continue
        for season_id, season in seasons.items():
            fixture = next((row for row in season.get("schedule", []) if not row.get("stem") and row.get("date") == guess["date"]
                            and same_opponent(guess["opponent"], [row.get("opponent_id"), teams.get(row.get("opponent_id"), {}).get("name"),
                                                                  row.get("opponent")])), None)
            if fixture is None:
                continue
            try:
                library.update_fixture(season_id, fixture["id"], {"stem": stem})
            except (library.Problem, OSError):
                continue
            fixture["stem"] = stem              # this pass must not give the fixture a second file
            pending = expected_stem(teams.get(fixture.get("opponent_id"), {}).get("name") or guess["opponent"], guess["date"])
            if pending != stem and read_record(pending):
                forget(pending)                 # a download record waiting under the schedule's spelling
            record = read_record(stem)
            if record and record.get("state") != "done":
                finish(stem, record)
            linked.append((stem, season_id, fixture["id"]))
            break
    return linked


def sweep():
    """Look at every record that is not done: a video that turned up finishes it, a command set since starts it,
    an interrupted download is started again. Returns the stems touched."""
    touched = [stem for stem, _, _ in link_new_videos()]
    for stem, item in all_status().items():
        if item["state"] == "done" or running(stem):
            continue
        record = read_record(stem) or {}
        if fixture_taken(record):
            forget(stem)
            touched.append(stem)
            continue
        if item["state"] in ("waiting", "queued") and script_setting():
            start(stem, record.get("opponent"), record.get("date"), record.get("season_id"), record.get("fixture_id"))
            touched.append(stem)
    return touched


def resume():
    """At the dashboard's start: a download cut short by the last stop is started again; then the minute sweep runs."""
    global _sweeper
    for stem, item in all_status().items():
        record = read_record(stem) or {}
        if item["state"] == "failed" and "interrupted" in str(record.get("error") or "") and script_setting():
            start(stem, record.get("opponent"), record.get("date"), record.get("season_id"), record.get("fixture_id"))
    sweep()
    if _sweeper is None or not _sweeper.is_alive():
        _sweeper = threading.Thread(target=sweep_forever, daemon=True, name="download_sweep")
        _sweeper.start()


def sweep_forever():
    while True:
        time.sleep(SWEEP_SECONDS)
        try:
            sweep()
        except Exception:       # noqa: BLE001  a sweep must never end the thread
            pass


def stop_all():
    """At the dashboard's stop: end the download commands still running (their records say "interrupted" next start)."""
    with _lock:
        jobs = list(_jobs.values())
    for job in jobs:
        process = job.get("process")
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
