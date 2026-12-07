"""The Hoops Tracker Google Drive folder, laid out by season.

    <Drive folder>/                          the old top level: inbox/ outbox/ models/ training/ worker.log
                                             (still read, and still written for anything that is in it)
    <Drive folder>/2026-27 season/           one folder per season, named "<season id> season":
        inbox/        the games of that season waiting for Colab (<stem>.mp4, and <stem>/ with the court files)
        outbox/       what Colab sends back, one folder per game (<stem>/status.json, data/, outputs/, crops/)
        models/       trained detectors (detector_v<n>.pt + .json) made while this season was the current one
        training/     dataset_v<n>.zip, request.json, status.json of the trainings sent while it was current
        decks/        slide decks for the season
    <Drive folder>/games/<season>/<stem>/     an archived game's heavy results (archive.py): data/<folder>, outputs/, crops/
    <Drive folder>/videos/<season>/<stem>.mp4 its video. <season> is the season id ("2025-26") or "no season"
    <Drive folder>/layout.json               {"process": "<time>", "train": "<time>"}: written by a Colab notebook the first
                                             time it ran code that knows the season folders. The laptop only sends into a
                                             season folder once the notebook that reads it has said so (mode "auto").

This file has no imports from the rest of the program, so the laptop, colab_worker.py and the tests all use the same
names. The Colab training notebook is self-contained and repeats the two or three lines it needs.
"""
import json
import os
import re
import time
from pathlib import Path

SEASON_SUFFIX = " season"
GAMES_FOLDER, VIDEOS_FOLDER = "games", "videos"       # the archive (archive.py): not read by Colab
SUBFOLDERS = ("inbox", "outbox", "models", "training", "decks")
LAYOUT_FILE = "layout.json"
MODES = ("auto", "on", "off")           # settings "drive_season_folders": follow layout.json, always, never
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def folder_name(season_id):
    """"2026-27" -> "2026-27 season". A character a Windows folder cannot hold becomes "-"."""
    text = _BAD_CHARS.sub("-", str(season_id or "").strip()).strip(". ")
    if not text:
        raise ValueError("A season needs a name before it can have a Drive folder.")
    return text + SEASON_SUFFIX


def safe_name(text, fallback="no season"):
    """A folder name Windows and Drive accept: bad characters become "-"; empty gives the fallback."""
    text = _BAD_CHARS.sub("-", str(text or "").strip()).strip(". ")
    return text or fallback


def archive_dirs(root, season, stem):
    """(<root>/games/<season>/<stem>, <root>/videos/<season>) for an archived game; nothing is created."""
    season_name = safe_name(season)
    return Path(root) / GAMES_FOLDER / season_name / safe_name(stem, "game"), Path(root) / VIDEOS_FOLDER / season_name


def season_dir(root, season_id, create=False):
    """<root>/<season id> season/. create=True makes it and its subfolders (and nothing else is touched)."""
    path = Path(root) / folder_name(season_id)
    if create:
        for name in SUBFOLDERS:
            (path / name).mkdir(parents=True, exist_ok=True)
    return path


def season_dirs(root):
    """The season folders that exist under root, by name. [] when root cannot be read."""
    try:
        return sorted((path for path in Path(root).iterdir()
                       if path.is_dir() and path.name.endswith(SEASON_SUFFIX) and len(path.name) > len(SEASON_SUFFIX)),
                      key=lambda path: path.name)
    except OSError:
        return []


def all_roots(root):
    """[the old top level, then each season folder]: every place a game, a model or a dataset may be."""
    return [Path(root)] + season_dirs(root)


def read_layout(root):
    try:
        data = json.loads((Path(root) / LAYOUT_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_layout(root, key):
    """Say that the notebook `key` ("process" or "train") reads and writes season folders. Never raises."""
    try:
        data = read_layout(root)
        data[key] = time.strftime("%Y-%m-%d %H:%M:%S")
        temp = Path(root) / (LAYOUT_FILE + ".tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temp, Path(root) / LAYOUT_FILE)
    except OSError:
        pass


def routing_on(root, key, mode="auto"):
    """Should new work go into a season folder? "on"/"off" decide; "auto" waits for the notebook `key` to have said so."""
    if mode == "on":
        return True
    if mode == "off":
        return False
    return key in read_layout(root)
