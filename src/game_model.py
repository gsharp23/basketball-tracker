"""One game's own player-finding model, chosen on the game's Pipeline tab before it is processed.

The usual model is the one Colab finds in Drive's models/player_detector.pt (and, on the laptop, the one the
Settings say). A game may instead name another trained model, such as detector_v8.pt: the choice is saved in
data/<game>/detector.json ({"model": "detector_v8.pt"}), goes to Drive with the game's court files, and the Colab
worker (or the laptop) runs main.py for that game with it (config.detector_env). player_detector.pt itself is never
touched, so a game already running keeps its model.

The choice is locked once detection of the game has started, here or on Colab: one game is found with one model.
The model each game was found with shows on the schedule (the model badge, read from tracks.json).

    choices(stem)        {"chosen", "usual", "locked", "why_locked", "models": [{"name", "label", "on_drive", "here"}]}
    choose(stem, name)   save the choice ("" = back to the usual model); raises Problem when locked or unknown
"""
from pathlib import Path

import config
import detect_track
import library


class Problem(Exception):
    """A choice that cannot be made, in plain words."""


def video_of(stem):
    video = library.video_of(stem)
    if not video:
        raise Problem("That game has no video in the clips folder yet: choose its model once the video is in.")
    return video


def drive_models():
    """{name: path} of the .pt files in every models/ folder of the Drive folder (top level first); {} when not connected."""
    import drive_layout
    import drive_link
    root = drive_link.drive_root()
    found = {}
    if root is None:
        return found
    try:
        for home in drive_layout.all_roots(Path(root)):
            folder = home / "models"
            for path in sorted(folder.glob("*.pt")) if folder.is_dir() else []:
                found.setdefault(path.name, path)
    except OSError:
        pass
    return found


def started_on_colab(stem):
    """True when the Colab worker has started this game (its status.json is in an outbox of the Drive folder)."""
    import drive_layout
    import drive_link
    root = drive_link.drive_root()
    if root is None:
        return False
    try:
        return any((home / "outbox" / stem / "status.json").is_file() for home in drive_layout.all_roots(Path(root)))
    except OSError:
        return False


def why_locked(stem, video):
    """The reason the choice can no longer change, or "" while it can."""
    folder = config.data_dir(video)
    if (folder / "tracks.json").exists() or detect_track.parts_dir(video).exists():
        return "Players have been found in this game already (or are being found now): it keeps the model it started with."
    if started_on_colab(stem):
        return "Colab has started this game: it keeps the model it started with."
    return ""


def trained_models():
    """The trained detectors in the laptop's models folder (detector_v*.pt), newest version first."""
    found = [path for path in config.MODELS_DIR.glob("detector_v*.pt") if path.is_file()]
    return sorted(found, key=lambda path: (config.detector_version_label(path), path.name), reverse=True)


def choices(stem):
    video = video_of(stem)
    on_drive = drive_models()
    # The usual model is the one Colab reads: Drive's player_detector.pt (its card says which version it is).
    usual = on_drive.get("player_detector.pt") or config.MODELS_DIR / "player_detector.pt"
    reason = why_locked(stem, video)
    return {
        "chosen": config.game_detector(video),
        "usual": {"name": usual.name, "label": config.detector_version_label(usual) or "the usual model"},
        "locked": bool(reason), "why_locked": reason,
        "models": [{"name": path.name, "label": config.detector_version_label(path) or path.stem,
                    "on_drive": path.name in on_drive, "here": True} for path in trained_models()],
    }


def choose(stem, name):
    video = video_of(stem)
    name = str(name or "").strip()
    reason = why_locked(stem, video)
    if reason:
        raise Problem(reason)
    target = config.data_dir(video) / config.GAME_DETECTOR_FILE
    if not name:
        if target.exists():
            target.unlink()
        return choices(stem)
    if not config.plain_model_name(name) or not (config.MODELS_DIR / name).is_file():
        raise Problem(f"There is no model called {name} in the models folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    config.save_json(target, {"model": name}, indent=1)
    try:                                   # already in the Drive inbox: the choice goes there now too
        import drive_link
        root = drive_link.drive_root()
        if root is not None:
            import colab_worker
            import drive_layout
            for home in drive_layout.all_roots(Path(root)):
                inbox = home / "inbox" / stem
                if inbox.is_dir():
                    colab_worker.copy_file(target, inbox / config.GAME_DETECTOR_FILE)
    except OSError:
        pass                               # the next send takes it
    return choices(stem)

