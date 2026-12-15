"""Training Film: the videos in the "Model Training Games" folder on Google Drive. No web code in here.

The coach keeps the videos the model learns from (last season's games, other teams' games) in one Drive folder,
inside the Hoops Tracker folder that Google Drive for desktop keeps on this computer:

    <Drive folder>/Model Training Games/<name>.mp4        the videos, put there by the coach. Never moved or deleted.
    <Drive folder>/Model Training Games/<name>/           what Clean up keeps for good (archive.py): data/, outputs/, crops/

The list of training film is read from that folder: nothing is typed in. On top of it come the videos already in
the videos folder's own "Training Videos" folder (the working copies) and any video added by hand in the past
(training_plan's "random" list). A video is known by its file name without the ending, as every game is.

A training video goes through the same six steps as one of the coach's games. Step 1 is "Copy to this computer":
the video is copied from Drive into <videos folder>/Training Videos/ (a working copy), where the court can be marked
and from where it is sent to Colab. After the processing, Clean up (archive.py, the film layout) copies every result
into the Drive folder, checks the copy, and only then deletes the working copy of the video. The small files (stats,
marks, labels) and the results stay on this computer too, so nothing that counts is lost.

    films()            every training video: [{"stem", "name", "date", "date_words", "level", "notes", "on_drive",
                       "local", "video", "bytes", "cleaned", "working"}]: the ones being worked on first, then
                       the ones not started, then the ones cleaned up, each group in date order
    film(stem)         one of them, or None
    is_film(stem, video=None)   True for a training video (cheap: the plan and the folder name, no Drive)
    save(stem, ...)    the name, the level (Varsity / MS / Other) and the notes of one video
    bring(stem)        start copying the video from Drive to this computer; bring_status(stem) says how far
"""
import datetime
import re
import shutil
import threading
import time
from pathlib import Path

import config
import dash_common
import drive_link
import training_plan as plan_file
from library import Problem

FILM_FOLDER = "Model Training Games"
# "team-a-vs-team-b-2026-02-11" and "x-2026-12-11 (1)" end in the day the file was made.
DATE_AT_END = re.compile(r"[-_ ](\d{4}-\d{2}-\d{2})(\s*\(\d+\))?$")
SPARE_BYTES = 500 * 1024 * 1024         # room left on the videos drive after a copy

_jobs = {}                  # stem -> the copy from Drive going on (or the last one)
_lock = threading.Lock()


# ---------------------------------------------------------------- the Drive folder

def film_dir():
    """<Drive folder>/Model Training Games as a Path, or None when no Drive folder is set."""
    root = drive_link.drive_root()
    return root / FILM_FOLDER if root else None


def working_dir():
    """Where the working copies go: the videos folder's own Training Videos folder."""
    return config.CLIPS_DIR / plan_file.RANDOM_FOLDER


def drive_videos():
    """{stem: {"file", "path", "bytes", "modified"}} for the videos in the Drive folder itself (not in its folders).
    {} when Drive is not connected. Read once per page request."""
    def look():
        folder, found = film_dir(), {}
        if folder is None:
            return found
        try:
            paths = sorted(folder.iterdir(), key=lambda path: path.name.lower())
        except OSError:
            return found
        for path in paths:
            try:
                if path.name.startswith(".") or path.suffix.lower() not in dash_common.VIDEO_TYPES or not path.is_file():
                    continue
                facts = path.stat()
            except OSError:
                continue
            found.setdefault(path.stem, {"file": path.name, "path": path, "bytes": facts.st_size, "modified": facts.st_mtime})
        return found
    return dash_common.noted(("film", str(film_dir())), look)


# ---------------------------------------------------------------- names and dates

def name_and_date(stem):
    """What the file's name says: ("Team a vs team b", "2026-02-11"). The date is "" when the
    name does not end in one."""
    text, date = str(stem or "").strip(), ""
    match = DATE_AT_END.search(text)
    if match:
        try:
            date = datetime.date.fromisoformat(match.group(1)).isoformat()
            text = text[:match.start()] + (match.group(2) or "")
        except ValueError:
            date = ""
    words = " ".join(text.replace("_", " ").replace("-", " ").split())
    return (words[:1].upper() + words[1:]) or str(stem), date


def day_words(date):
    """"2026-02-11" -> "Feb 11" (the Schedule list's words); "" when there is no date."""
    try:
        when = datetime.date.fromisoformat(str(date or "")[:10])
    except ValueError:
        return ""
    return f"{when.strftime('%b')} {when.day}"


def is_film(stem, video=None, plan=None):
    """True for a training video: in the Training Videos folder, or on the list kept in the plan. No Drive."""
    plan = plan if plan is not None else plan_file.load_plan()
    return plan_file.in_random_folder(video) or any(row["stem"] == stem for row in plan["random"])


def cleaned(stem):
    """The archived.json of a training video whose working copy Clean up has deleted, or None."""
    marker = dash_common.archived_games().get(str(stem))
    return marker if isinstance(marker, dict) and marker.get("film") else None


def films():
    """Every training video: the Drive folder's videos, the working copies in the Training Videos folder and the
    videos added by hand in the past. The ones being worked on first (see being_worked_on), in date order."""
    plan = plan_file.load_plan()
    added = {row["stem"]: row for row in plan["random"]}
    on_drive = drive_videos()
    local = {}
    for path in dash_common.video_files():
        video = dash_common.clip_name(path)
        if plan_file.in_random_folder(video) or path.stem in added:
            local[path.stem] = video
    archived = dash_common.archived_games()
    rows = []
    done = {stem for stem, marker in archived.items() if isinstance(marker, dict) and marker.get("film")}
    for stem in set(on_drive) | set(local) | set(added) | done:
        mine, drive = added.get(stem), on_drive.get(stem)
        name, date = name_and_date(stem)
        if not date and drive:
            date = datetime.date.fromtimestamp(drive["modified"]).isoformat()
        if not date and mine:
            date = (mine["added"] or "")[:10]
        marker = archived.get(stem) if isinstance(archived.get(stem), dict) else None
        rows.append({"stem": stem, "name": mine["name"] if mine and mine["name"] != stem else name,
                     "date": date, "date_words": day_words(date), "level": mine["level"] if mine else "",
                     "notes": mine["notes"] if mine else "", "on_drive": drive is not None, "local": stem in local,
                     "video": local.get(stem, ""), "bytes": drive["bytes"] if drive else None,
                     "drive_file": drive["file"] if drive else "", "cleaned": bool(marker and marker.get("film"))})
    for row in rows:
        row["working"] = being_worked_on(row)
    # The videos being worked on come first (the working copy is on this computer, or it is being copied here now),
    # then the ones not started, in date order; the ones already cleaned up come last.
    rows.sort(key=lambda row: (not row["working"], row["cleaned"], not row["date"], row["date"] or "", row["name"].lower(), row["stem"]))
    return rows


def being_worked_on(row):
    """True for a training video the coach is working on: its working copy is on this computer (court, Colab,
    Game Footage), or it is being copied here from Drive right now. One that was cleaned up is finished."""
    if row.get("cleaned"):
        return False
    job = _jobs.get(row["stem"])
    return bool(row.get("local")) or bool(job and job["state"] == "copying")


def film(stem):
    return next((row for row in films() if row["stem"] == stem), None)


def light(stem, video=None, plan=None):
    """{"name", "level"} of a training video from the plan and the file name alone (no Drive), or None."""
    plan = plan if plan is not None else plan_file.load_plan()
    if not stem or not is_film(stem, video, plan):
        return None
    mine = next((row for row in plan["random"] if row["stem"] == stem), None)
    name, date = name_and_date(stem)
    return {"name": mine["name"] if mine and mine["name"] != stem else name, "level": mine["level"] if mine else "",
            "date": date}


def save(stem, name=None, level=None, notes=None):
    """Keep the name, the level and the notes of one training video (only what is given changes). Returns film(stem)."""
    row = film(stem)
    if row is None:
        raise Problem(f"There is no training video called {stem}.")
    plan = plan_file.load_plan()
    mine = next((old for old in plan["random"] if old["stem"] == stem), None)
    level = (mine["level"] if mine else "Other") if level is None else level
    if level not in plan_file.LEVELS:
        raise Problem("Level: Varsity, MS or Other.")
    name = (row["name"] if name is None else str(name).strip()) or row["name"]
    notes = (mine["notes"] if mine else "") if notes is None else str(notes)
    kept = plan_file.clean_random({"stem": stem, "name": name, "level": level, "notes": notes,
                                   "added": (mine["added"] if mine else "") or datetime.datetime.now().isoformat(timespec="seconds")})
    plan_file.save_plan({"random": [old for old in plan["random"] if old["stem"] != stem] + [kept]})
    return film(stem)


# ---------------------------------------------------------------- pipeline rows for a video that is only on Drive

def pending_row(stem):
    """A training video that is on Drive and not on this computer, as a pipeline row (pipeline.one): step 1 is
    "Copy to this computer". None for anything else."""
    row = film(stem)
    if row is None or row["local"] or row["cleaned"]:
        return None
    return {"stem": None, "pending_stem": stem, "title": row["name"], "date": row["date"], "opponent": "",
            "court_marked": False, "drive": {}, "season_id": None, "film": row}


def video_view(stem, video):
    """The download state (downloader.view's keys) of a training video that is on Drive only: "drive", or
    "downloading" with a percent while the copy to this computer runs."""
    job = _jobs.get(stem)
    row = film(stem) or {}
    size = drive_link.fmt_bytes(row["bytes"]) if row.get("bytes") else ""
    if job and job["state"] == "copying":
        percent = round(100 * job["done"] / job["total"]) if job["total"] else 0
        return dict(video, state="downloading", active=True, percent=percent, size_words=size, film=True,
                    words=f"Copying {percent}%",
                    message=f"Copying from Google Drive · {drive_link.fmt_bytes(job['done'])} of {drive_link.fmt_bytes(job['total'])}")
    if job and job["state"] == "failed":
        return dict(video, state="failed", active=False, size_words=size, film=True, words="Copy failed", message=job["message"])
    return dict(video, state="drive", active=False, size_words=size, film=True, words="On Google Drive",
                message=f"In {FILM_FOLDER} on Google Drive{f', {size}' if size else ''}. Copy it to this computer to start.")


# ---------------------------------------------------------------- copy to this computer

def bring_plan(stem):
    """(source on Drive, target in the Training Videos folder, bytes). A Problem in plain words when it cannot be done."""
    stem = str(stem or "").strip()
    drive_link.require_connected()
    drive = drive_videos().get(stem)
    if drive is None:
        raise Problem(f"{stem} is not in the {FILM_FOLDER} folder on Google Drive.")
    if any(path.stem == stem for path in dash_common.video_files()):
        raise Problem(f"{stem} is on this computer already.")
    if not dash_common.folder_reachable(config.CLIPS_DIR):
        raise Problem(f"The videos folder {config.CLIPS_DIR} cannot be reached. Is its drive plugged in?")
    try:
        free = shutil.disk_usage(config.CLIPS_DIR).free
    except OSError:
        free = None
    if free is not None and free < drive["bytes"] + SPARE_BYTES:
        raise Problem(f"Not enough room on the videos drive: the video is {drive_link.fmt_bytes(drive['bytes'])} and "
                      f"{drive_link.fmt_bytes(free)} is free.")
    return drive["path"], working_dir() / drive["file"], drive["bytes"]


def bring(stem, background=True):
    """Start copying a training video from Drive into the Training Videos folder. Returns bring_status(stem)."""
    import archive      # its copy_file: in pieces, as <name>.part first, the size checked
    source, target, size = bring_plan(stem)
    with _lock:
        going = _jobs.get(stem)
        if going and going["state"] == "copying":
            raise Problem(f"{stem} is being copied right now.")
        job = _jobs[stem] = {"stem": stem, "state": "copying", "done": 0, "total": size, "files_done": 0, "files": 1,
                             "started": time.time(), "finished": None, "message": ""}

    def work():
        try:
            archive.copy_file(source, target, job)
            job["state"] = "done"
            job["message"] = f"{stem} is on this computer. Mark its court next."
        except OSError as why:
            job["state"] = "failed"
            job["message"] = f"The copy from Google Drive stopped: {why}. Press the button again to carry on."
        finally:
            job["finished"] = time.time()

    if background:
        threading.Thread(target=work, daemon=True, name=f"film-{stem}").start()
    else:
        work()
    dash_common.forget_look()
    return bring_status(stem)


def bring_status(stem):
    """{"state": "copying" | "done" | "failed" | None, "how_far", "words"} of the copy from Drive."""
    job = _jobs.get(stem)
    if not job:
        return {"state": None, "how_far": 0.0, "words": ""}
    how_far = job["done"] / job["total"] if job["total"] else (1.0 if job["state"] == "done" else 0.0)
    words = (f"Copying from Google Drive · {drive_link.fmt_bytes(job['done'])} of {drive_link.fmt_bytes(job['total'])}"
             if job["state"] == "copying" else job["message"])
    return {"state": job["state"], "how_far": round(min(1.0, how_far), 3), "words": words}


# ---------------------------------------------------------------- Clean up (archive.py does the copying)

def clean_up_dirs(stem, video):
    """(<Drive folder>/Model Training Games/<stem>, <Drive folder>/Model Training Games): where Clean up keeps a
    training video's results and its video."""
    folder = film_dir()
    if folder is None:
        raise Problem("Google Drive is not connected: no Drive folder is set.")
    return folder / stem, folder
