"""Archive to Drive and Bring back (api_archive.py; the Game Library and the Game page).

A finished game's heavy files leave the laptop for the Hoops Tracker folder on Google Drive:

    <Drive folder>/games/<season>/<stem>/data/<folder>/...  the picture folders inside data/<stem> (court_views, ...)
    <Drive folder>/games/<season>/<stem>/outputs/...        outputs/<stem>: tracked.mp4, tactical.mp4, the check pictures
    <Drive folder>/games/<season>/<stem>/crops/...          crops/<stem>: the jersey crops
    <Drive folder>/videos/<season>/<stem>.mp4               the game video, from the videos (clips) folder

<season> is the season id ("2025-26"), or "no season" for a game that is in none (drive_layout.archive_dirs).
The small files stay on the laptop: every data/<stem>/*.json (game_info, stats, shots, positions...), so the box
score, the play-by-play and the season totals still count the game. data/<stem>/archived.json marks it:

    {"when": "2026-12-07 01:12:00", "season": "2025-26", "video": "clips/2025-2026/game1.mp4",
     "drive_folder": "G:\\My Drive\\Hoops Tracker\\games\\2025-26\\game1",
     "drive_video": "G:\\My Drive\\Hoops Tracker\\videos\\2025-26\\game1.mp4",
     "seconds": 3118.0, "finished": true, "court_marked": true, "stages": {"detect": "done", ...},
     "bytes": 3210000000, "files": 14}

The Game Library lists an archived game under "On Drive" (dash_common.list_games, status "archived"); the Game page
offers Bring back, which copies everything back from Drive (the Drive copy stays, as a backup) and removes the marker.
Both copies run in a thread; status(stem) says how far. Nothing is deleted from the laptop until every file has
been copied to Drive and its size checked, and a copy that fails leaves the laptop as it was.

Clean up (a training video, training_film.py) is the same copy with its own rule: everything is kept for good in
the Model Training Games folder on Drive, and only the working copy of the video leaves this computer.

    <Drive folder>/Model Training Games/<stem>.mp4          the video (the coach's original; copied there if missing)
    <Drive folder>/Model Training Games/<stem>/data/...     all of data/<stem>, the JSON files too
    <Drive folder>/Model Training Games/<stem>/outputs/...  outputs/<stem>
    <Drive folder>/Model Training Games/<stem>/crops/...    crops/<stem>

It waits until every stage's results are back, never replaces a different video of the same name on Drive, and
deletes nothing but the video in the videos folder: the results, the stats, the marks and the labels all stay on
this computer as well, so no number and no training label changes. The marker says "film": true.
"""
import os
import shutil
import threading
import time
from pathlib import Path

import config
import court_mapper
import dash_common
import drive_layout
import drive_link
import library
from library import Problem

CHUNK = 8 * 1024 * 1024
KINDS = ("video", "outputs", "crops", "data")          # what moves; keep=("video",) leaves the video file where it is
NO_SEASON = "no season"
FILM_KEEP = ("outputs", "crops", "data")               # Clean up of a training video: everything but the video stays here

_jobs = {}                  # stem -> the copy going on (or the last one): see job_view
_lock = threading.Lock()


# ---------------------------------------------------------------- the marker

def marker_file(stem):
    return config.DATA_DIR / stem / config.ARCHIVE_FILE


def read_marker(stem):
    """The game's archived.json as a dict, or None when the game is not archived."""
    return dash_common.archived_games().get(str(stem))


def is_archived(stem):
    return read_marker(stem) is not None


def local(path_text):
    """A path saved in a marker, as this computer spells it (a marker written on the Linux side names the Drive
    letter the Linux way; config.local_path turns it round)."""
    return Path(config.local_path(str(path_text or "")))


# ---------------------------------------------------------------- where things go

def season_label(stem):
    """The season folder on Drive: the game's season id, or "no season"."""
    known = library.load_seasons()["seasons"]
    season_id = library.game_info(stem)["season_id"]
    return season_id if season_id in known else NO_SEASON


def folder_copies(folder, target, kind):
    """(source, target, kind) for every file under folder, in name order."""
    found = []
    if not Path(folder).is_dir():
        return found
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file():
            found.append((path, Path(target) / path.relative_to(folder), kind))
    return found


def not_running(stem):
    busy = dash_common.what_is_running()
    if stem in dash_common.running_videos() or stem in busy:
        raise Problem(f"{stem} is being processed right now. Wait for it to finish, or stop it first.")


def archive_plan(stem):
    """What archiving a game would copy: {"copies": [(source, target, kind)], "bytes", "video", "season",
    "games_dir", "videos_dir"}. A Problem in plain words when it cannot be done."""
    stem = str(stem or "").strip()
    if not stem or stem != Path(stem).name:
        raise Problem("That is not a game name.")
    if is_archived(stem):
        raise Problem(f"{stem} is on Google Drive already.")
    top = drive_link.require_connected()
    video = library.video_of(stem)
    if not video:
        raise Problem(f"There is no game called {stem} in the videos folder.")
    not_running(stem)
    import training_film            # here, not at the top: training_film uses this file's copy_file
    film = training_film.is_film(stem, video)
    source = config.video_path(video)
    if film:
        label = training_film.FILM_FOLDER
        games_dir, videos_dir = training_film.clean_up_dirs(stem, video)
        stages = dash_common.stage_statuses(video)
        waiting = [stage for stage, state in stages.items() if state != "done"]
        if waiting:
            raise Problem(f"Clean up waits until every result of {stem} is back from Colab (still to do: "
                          f"{', '.join(waiting)}). Nothing was changed.")
        on_drive = videos_dir / source.name
        if source.is_file() and on_drive.is_file() and not same_file(source, on_drive):
            raise Problem(f"A different video called {source.name} is in {label} on Google Drive (not the same size as "
                          "the one on this computer). Nothing was changed: rename one of them first.")
    else:
        label = season_label(stem)
        games_dir, videos_dir = drive_layout.archive_dirs(top, label, stem)
    copies = []
    if source.is_file():
        copies.append((source, videos_dir / source.name, "video"))
    copies += folder_copies(config.OUTPUTS_DIR / stem, games_dir / "outputs", "outputs")
    copies += folder_copies(config.CROPS_DIR / stem, games_dir / "crops", "crops")
    data = config.DATA_DIR / stem
    if data.is_dir():
        for child in sorted(data.iterdir()):
            if child.is_dir():
                copies += folder_copies(child, games_dir / "data" / child.name, "data")
            elif film and child.is_file() and child.name != config.ARCHIVE_FILE and not child.name.endswith(".part"):
                copies.append((child, games_dir / "data" / child.name, "data"))     # a training video: the JSON files too
    return {"copies": copies, "bytes": sum(size_of(source) for source, _, _ in copies), "video": video,
            "season": label, "games_dir": games_dir, "videos_dir": videos_dir, "film": film}


def back_plan(stem):
    """What bringing a game back would copy, from its marker: the same keys as archive_plan plus "marker"."""
    stem = str(stem or "").strip()
    marker = read_marker(stem)
    if marker is None:
        raise Problem(f"{stem} is not on Google Drive: there is nothing to bring back.")
    drive_link.require_connected()
    games_dir, drive_video = local(marker.get("drive_folder")), local(marker.get("drive_video"))
    video = marker.get("video") or f"clips/{stem}.mp4"
    if not games_dir.is_dir() and not drive_video.is_file():
        raise Problem(f"The game's folder on Drive cannot be found: {marker.get('drive_folder')}. "
                      "Is Google Drive for desktop running, and has it finished syncing?")
    copies = []
    target = config.video_path(video)
    if drive_video.is_file() and not same_file(drive_video, target):
        copies.append((drive_video, target, "video"))
    copies += folder_copies(games_dir / "outputs", config.OUTPUTS_DIR / stem, "outputs")
    copies += folder_copies(games_dir / "crops", config.CROPS_DIR / stem, "crops")
    if (games_dir / "data").is_dir():
        for child in sorted((games_dir / "data").iterdir()):
            if child.is_dir():
                copies += folder_copies(child, config.DATA_DIR / stem / child.name, "data")
    return {"copies": copies, "bytes": sum(size_of(source) for source, _, _ in copies), "video": video,
            "season": marker.get("season"), "games_dir": games_dir, "videos_dir": drive_video.parent, "marker": marker}


def size_of(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def same_file(source, target):
    """True when target is already a copy of source (same size)."""
    try:
        return Path(target).is_file() and Path(target).stat().st_size == Path(source).stat().st_size
    except OSError:
        return False


# ---------------------------------------------------------------- copying

def copy_file(source, target, job):
    """Copy one file in pieces as <name>.part, then into place; its size is checked. A copy already there is kept."""
    source, target = Path(source), Path(target)
    size = size_of(source)
    if same_file(source, target):
        job["done"] += size
        job["files_done"] += 1
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with open(source, "rb") as reading, open(part, "wb") as writing:
        while True:
            piece = reading.read(CHUNK)
            if not piece:
                break
            writing.write(piece)
            job["done"] += len(piece)
    try:
        shutil.copystat(source, part)
    except OSError:
        pass                                # Google Drive's folder may refuse to set times; the copy is still good
    os.replace(part, target)
    if size_of(target) != size:
        raise OSError(f"the copy of {source.name} is not the same size as the original")
    job["files_done"] += 1


def remove_sources(copies, keep):
    """Delete the laptop's copies of files that are now on Drive, then the folders left empty. Returns how many."""
    removed = 0
    folders = set()
    for source, _, kind in copies:
        if kind in keep:
            continue
        try:
            Path(source).unlink()
            removed += 1
            folders.add(Path(source).parent)
        except OSError:
            pass
    for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
        prune(folder)
    return removed


def prune(folder):
    """Remove the folder and then its parents while they are empty. Never a top folder (outputs, crops, data, the
    videos folder), never data/<stem> itself (it keeps the JSON files) and never a folder inside the videos folder."""
    folder = Path(folder)
    tops = {config.OUTPUTS_DIR, config.CROPS_DIR, config.DATA_DIR, config.CLIPS_DIR}
    while folder not in tops and folder.parent not in (config.DATA_DIR, config.CLIPS_DIR):
        # On Windows a file just deleted lingers while another program (the dashboard reading it, Drive, the
        # virus scanner) still holds it open, and the folder counts as not empty for a moment: a few tries.
        for attempt in range(5):
            try:
                if any(folder.iterdir()):
                    if attempt == 4:
                        return
                    time.sleep(0.5)
                    continue
                folder.rmdir()
                break
            except OSError:
                return
        folder = folder.parent


def new_job(stem, kind, found):
    return {"stem": stem, "kind": kind, "state": "copying", "done": 0, "total": found["bytes"], "files_done": 0,
            "files": len(found["copies"]), "started": time.time(), "finished": None, "message": "", "removed": 0}


def start(stem, kind, found, keep=(), background=True):
    with _lock:
        going = _jobs.get(stem)
        if going and going["state"] == "copying":
            raise Problem(f"{stem} is being copied right now.")
        job = _jobs[stem] = new_job(stem, kind, found)
    if background:
        thread = threading.Thread(target=run_job, args=(job, found, keep), daemon=True, name=f"{kind}-{stem}")
        thread.start()
    else:
        run_job(job, found, keep)
    return job


def run_job(job, found, keep):
    stem = job["stem"]
    try:
        for source, target, _ in found["copies"]:
            copy_file(source, target, job)
        if job["kind"] == "archive":
            marker = make_marker(stem, found)
            config.save_json(marker_file(stem), marker, indent=2)
            job["removed"] = remove_sources(found["copies"], keep)
            if found.get("film"):
                job["message"] = (f"{stem} is cleaned up: the video and {job['files'] - 1} result file(s) are kept in "
                                  f"{found['season']} on Google Drive, and the working copy of the video is off this "
                                  "computer. Its results, marks and labels are still here. Bring back copies the video again.")
            else:
                job["message"] = (f"{stem} is on Google Drive: {drive_link.fmt_bytes(job['total'])} in {job['files']} file(s). "
                                  "Its stats still count here. Bring back puts the files back on this laptop.")
        else:
            try:
                marker_file(stem).unlink()
            except OSError:
                pass
            job["message"] = (f"{stem} is back on this laptop: {drive_link.fmt_bytes(job['total'])} in {job['files']} file(s). "
                              "The copy on Drive stays as a backup.")
        job["state"] = "done"
    except (OSError, Problem) as why:
        job["state"] = "failed"
        job["message"] = (f"The copy stopped part-way: {why}. Nothing was removed from this laptop; "
                          "press the button again to carry on where it left off.")
    finally:
        job["finished"] = time.time()


def make_marker(stem, found):
    video = found["video"]
    stages = dash_common.stage_statuses(video)
    return {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "season": found["season"], "video": video,
            "drive_folder": str(found["games_dir"]), "drive_video": str(found["videos_dir"] / Path(video).name),
            "seconds": dash_common.video_seconds(config.video_path(video)),
            "finished": all(state == "done" for state in stages.values()), "stages": stages,
            "court_marked": not court_mapper.setup_missing(video),
            "bytes": found["bytes"], "files": len(found["copies"]),
            # A training video (Clean up): only the working copy of the video left this computer.
            **({"film": True, "kept_here": list(FILM_KEEP)} if found.get("film") else {})}


# ---------------------------------------------------------------- the two actions and their status

def archive_game(stem, keep=(), background=True):
    """Start moving a game's heavy files to Drive. Returns status(stem). keep: kinds whose laptop copy stays."""
    bad = [kind for kind in keep if kind not in KINDS]
    if bad:
        raise Problem(f"Unknown kind to keep: {', '.join(bad)}.")
    found = archive_plan(stem)
    if found.get("film"):
        keep = FILM_KEEP            # Clean up: the results stay on this computer, only the video's working copy goes
    start(stem, "archive", found, keep, background)
    return status(stem)


def bring_back(stem, background=True):
    """Start copying a game's files back from Drive. Returns status(stem)."""
    start(stem, "back", back_plan(stem), (), background)
    return status(stem)


def job_view(job):
    if not job:
        return None
    how_far = (job["done"] / job["total"]) if job["total"] else (1.0 if job["state"] == "done" else 0.0)
    verb = "Copying to Drive" if job["kind"] == "archive" else "Copying back from Drive"
    if job["state"] == "copying":
        words = f"{verb} · {drive_link.fmt_bytes(job['done'])} of {drive_link.fmt_bytes(job['total'])} · {job['files_done']} of {job['files']} files"
    else:
        words = job["message"]
    return {"kind": job["kind"], "state": job["state"], "done": job["done"], "total": job["total"], "files_done": job["files_done"],
            "files": job["files"], "how_far": round(min(1.0, how_far), 3), "words": words, "message": job["message"],
            "started": job["started"], "finished": job["finished"]}


def status(stem):
    """{"stem", "archived", "marker", "job", "connected", "words"} for one game."""
    stem = str(stem or "").strip()
    marker = read_marker(stem)
    check = drive_link.connection()
    job = job_view(_jobs.get(stem))
    if marker:
        words = f"On Google Drive since {marker.get('when', '')[:10]}: {marker.get('drive_folder', '')}"
    else:
        words = "On this laptop"
    return {"stem": stem, "archived": marker is not None, "marker": marker, "job": job, "connected": check["connected"],
            "drive_message": check["message"], "words": words}


def archived_list():
    """Every archived game: [{"stem", "season", "when", "bytes", "drive_folder"}], newest first."""
    rows = [{"stem": stem, "season": marker.get("season"), "when": marker.get("when"), "bytes": marker.get("bytes"),
             "drive_folder": marker.get("drive_folder")} for stem, marker in dash_common.archived_games().items()]
    rows.sort(key=lambda row: row["when"] or "", reverse=True)
    return rows
