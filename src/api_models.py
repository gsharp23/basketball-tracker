"""The Dataset screen's and the Train and Models screen's own API (web/dataset.html, web/models.html).

Everything is under /api/models. The real work is in training_versions.py (the versions, the speed test); this
file answers the two pages, runs the version build in a thread, and talks to the Google Drive folder.

    GET  /api/models/dataset       what the next version would hold, the split, the variations, the versions table
    PUT  /api/models/test-game     body {"game": "<stem>" or null}: keep one whole game for testing (project.json)
    POST /api/models/build         body {"augmentations": ["light", ...]}: build the next version, in a thread
    GET  /api/models/build         how the build is going: {"running", "done", "total", "seconds_left", "checking", "result", "error"}
    GET  /api/models/              the models table, the chart, where it struggles, Drive and Colab, the speed-test job
    POST /api/models/use           body {"name"}: make it the detector in use (settings.detector_model)
    POST /api/models/try           body {"name"}: run it on clips/test.mp4 as the job "try_model" (heavy: one at a time)
    POST /api/models/send          body {"version", "base", "length"}: copy the zip (and the model to start from) to Drive
    GET  /api/models/send          how the copy is going
    POST /api/models/fetch         body {"name"}: copy a finished model (.pt and .json) from Drive's models/ into models/
    GET  /api/models/notebook      the training notebook as a download

The Drive folder (settings.drive_folder_path, kept in step by Google Drive for desktop; the notebook uses the same)
    training/dataset_v<n>.zip      training/request.json {"dataset_version", "base", "length"}      training/status.json
    models/<name>.pt + <name>.json  written by the notebook when it finishes; "fetch" copies them to the laptop

Building a version and copying to Drive load no model, so they run in a thread inside the dashboard and the page
asks every second how far they are. The speed test loads a model, so it is a job (a separate program under the
heavy lock), watched with pollJob('try_model').
"""
import os
import threading
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

import config
import dash_common
import drive_layout
import library
import main as pipeline      # only for windows_path()
import training_versions as tv

router = APIRouter(prefix="/api/models")

NOTEBOOK = config.PROJECT_ROOT / "colab" / "train_detector.ipynb"
# Colab opens a notebook straight from the public GitHub copy of this project with this address.
COLAB_URL = f"https://colab.research.google.com/github/gsharp23/basketball-tracker/blob/main/colab/{NOTEBOOK.name}"
TEST_CLIP = "clips/test.mp4"


def test_clip():
    """The clip "Try on a clip" runs on: clips/test.mp4, or the test.mp4 one folder down (clips/2025-2026/test.mp4)
    when the videos were sorted into season folders. None when there is none."""
    if dash_common.is_clip_video(TEST_CLIP):
        return TEST_CLIP
    wanted = TEST_CLIP.rsplit("/", 1)[-1]
    for path in dash_common.video_files():
        name = dash_common.clip_name(path)
        if path.name == wanted and dash_common.is_clip_video(name):
            return name
    return None


LENGTHS = ("normal", "long")
STALE_MINUTES = 30           # a Colab status line older than this, still saying "running", is probably a closed tab
CONDITION_WORDS = {"dim": "in dim gyms", "blur": "when blurred", "wide": "zoomed out"}

# The speed test: python src/training_versions.py --video clips/test.mp4 --try-model <name>
dash_common.JOB_KINDS["try_model"] = {"script": "training_versions.py", "heavy": True, "name": "try_model",
                                      "options": ["--try-model", "--frames"]}


def windows_name(path):
    return pipeline.windows_path(path)


# ---------------------------------------------------------------- the two long jobs in threads

# One dictionary per job: "running" while the thread works, "error" a plain message when it failed.
building = {"running": False, "done": 0, "total": 0, "seconds_left": None, "checking": False, "result": None, "error": None}
sending = {"running": False, "step": "", "done": 0, "total": 0, "result": None, "error": None}


def run_build(augmentations, season=tv.ALL):
    building.update(running=True, done=0, total=0, seconds_left=None, checking=False, result=None, error=None)
    try:
        for step in tv.build_version(augmentations, season):
            if "result" in step:
                building["result"] = version_row(step["result"], tv.model_cards())
            else:
                building.update(step)
    except (ValueError, OSError) as problem:
        building["error"] = str(problem)
    except Exception as problem:            # a fault in the program: the page must still get a message
        building["error"] = f"The version could not be built: {problem}"
    finally:
        building["running"] = False


def copy_with_progress(source, target, state):
    """Copy a big file in pieces so the page can show how far it is; the file gets its real name only when whole."""
    state.update(total=source.stat().st_size, done=0)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    with open(source, "rb") as src, open(temp, "wb") as dst:
        while True:
            chunk = src.read(8 << 20)
            if not chunk:
                break
            dst.write(chunk)
            state["done"] += len(chunk)
    if temp.stat().st_size != source.stat().st_size:
        temp.unlink(missing_ok=True)
        raise OSError(f"{target.name} did not copy whole. Is the drive full?")
    os.replace(temp, target)


def drive_homes(drive):
    """[the Drive folder, then each "<season> season" folder in it]: every place a dataset, model or status may be."""
    return drive_layout.all_roots(Path(drive))


def drive_models(drive):
    """Every models/ folder in the Drive folder: the old top level one first, then one per season."""
    return [home / "models" for home in drive_homes(drive)]


def newest_in_drive(drive, *parts):
    """The newest existing <home>/<parts> in the Drive folder (top level or a season folder), or None."""
    found = []
    for home in drive_homes(drive):
        path = home.joinpath(*parts)
        try:
            if path.is_file():
                found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return max(found, key=lambda item: item[0])[1] if found else None


def seasons_of(version):
    """The seasons of the games a dataset version was built from (it may span several; "unassigned" for a game with none)."""
    found = set()
    for stem in version.get("games") or []:
        try:
            found.add(library.game_info(str(stem))["season_id"] or library.UNASSIGNED)
        except (OSError, KeyError, ValueError):
            found.add(library.UNASSIGNED)
    return sorted(found)


def training_home(drive):
    """Where a training goes in the Drive folder: (folder, season id). The CURRENT season's folder once the training
    notebook has said it reads season folders (or the setting is "on"); else the old top level and None."""
    mode = str(dash_common.load_settings().get("drive_season_folders") or "auto")
    top = Path(drive)
    if drive_layout.routing_on(top, "train", mode):
        season_id = library.current_season_id()
        return drive_layout.season_dir(top, season_id, create=True), season_id
    return top, None


def run_send(version, base, length, drive):
    sending.update(running=True, step="", done=0, total=0, result=None, error=None)
    try:
        home, season = training_home(drive)
        training = home / "training"
        zip_path = Path(version["zip_path"])
        sending["step"] = f"Copying dataset v{version['number']} ({version.get('megabytes', '?')} MB) to Drive..."
        copy_with_progress(zip_path, training / f"dataset_v{version['number']}.zip", sending)
        copied_base = False
        if base != "fresh" and not any((folder / base).is_file() for folder in drive_models(drive)):
            sending["step"] = f"Copying the model to start from, {base}, to Drive..."
            copy_with_progress(tv.models_dir() / base, home / "models" / base, sending)
            copied_base = True
        seasons = version.get("seasons_included") or seasons_of(version)
        config.save_json(training / "request.json",
                         {"dataset_version": version["number"], "base": base, "length": length,
                          "season": season, "seasons_included": seasons,
                          "sent": datetime.now().isoformat(timespec="seconds")}, indent=2)
        (training / "status.json").unlink(missing_ok=True)      # an old "finished" line must not be taken for this run
        info_file = zip_path.with_name("version.json")          # the laptop's own note of which seasons went into it
        info = dash_common.read_json(info_file, None)
        if isinstance(info, dict):
            config.save_json(info_file, dict(info, seasons=seasons), indent=2)
        sending["result"] = {"zip": f"dataset_v{version['number']}.zip", "base_copied": copied_base,
                             "folder": windows_name(training), "season": season, "seasons_included": seasons}
    except (ValueError, OSError) as problem:
        sending["error"] = str(problem)
    except Exception as problem:
        sending["error"] = f"The copy to Drive did not finish: {problem}"
    finally:
        sending["running"] = False


# ---------------------------------------------------------------- the Dataset screen

def game_words(stem):
    """"vs Opponent D, 24 Jan 2026" from the game's info, or just the stem (a game that is not in the clips folder)."""
    info = dash_common.read_json(config.DATA_DIR / stem / "game_info.json", {})
    info = info if isinstance(info, dict) else {}
    words = f"vs {info['opponent']}" if info.get("opponent") else stem
    conditions = info.get("conditions") if isinstance(info.get("conditions"), dict) else {}
    return {"game": stem, "words": words, "date": info.get("date") or "", "gym": conditions.get("gym") or ""}


def version_row(info, cards):
    """One line of the versions table: the version.json plus the model trained from it (if any) and the words."""
    trained = [card for card in cards if card["card"].get("dataset_version") == info["number"]]
    model = None
    if trained:
        best = max(trained, key=lambda card: card["card"].get("trained") or "")
        model = {"name": best["name"], "label": model_label(best["name"], best["card"]),
                 "ball": percent((best["card"].get("scores") or {}).get("Ball"))}
    zip_file = info.get("zip_file")
    return {"number": info["number"], "built": info.get("built"), "pictures": info["counts"]["pictures"],
            "counts": info["counts"], "games": info.get("games", []), "gyms": info.get("gyms"),
            "variations": tv.variation_words(info.get("augmentations", [])), "augmentations": info.get("augmentations", []),
            "split": info.get("split", {}), "test_game": info.get("test_game"), "megabytes": info.get("megabytes"),
            "model": model, "zip_url": "/files/data/" + zip_file if zip_file else None,
            "imgsz": info.get("imgsz"), "base_model": info.get("base_model"),
            "test_set_size": info.get("test_set_size"), "test_set_hash": info.get("test_set_hash"),
            "season": info.get("season") or tv.ALL, "seasons_included": info.get("seasons_included") or info.get("seasons") or seasons_of(info),
            "label": tv.version_label(info),
            "zip_path": windows_name(info["zip_path"]) if info.get("has_zip") else None}


def dataset_reply(season=None):
    """The Dataset screen. season: the season the next version is built from (the sidebar's pick; "all" for every
    season): the plan, its counts and its lock reason are that season's."""
    entries = tv.load_labels()
    project = tv.load_project()
    plan = tv.plan_version(season=tv.pick_season(season))
    games = []
    known = library.load_seasons()["seasons"]
    # the pictures each game gives the locked test set (the one in use, or the one the first build would lock)
    locked_ids = plan["test_set"]["ids"] if plan.get("test_set") else []
    per_game = {}
    for key in locked_ids:
        per_game[key.rsplit("/", 1)[0]] = per_game.get(key.rsplit("/", 1)[0], 0) + 1
    for row in tv.games_of(entries):
        season_id = game_season(row["game"], known)
        games.append(dict(row, **game_words(row["game"]), is_test=row["game"] == project["test_game"],
                          test_set=per_game.get(row["game"], 0), season_id=season_id,
                          season_name=known[season_id]["name"] if season_id in known else "No season"))
    cards = tv.model_cards()
    versions = []
    for info in tv.list_versions():
        row = version_row(info, cards)
        versions.append(dict(row, seasons=row["seasons_included"]))
    # A version is built from one season's checked pictures (or "all"): the plan above is for plan["season"].
    seasons = [{"id": key, "name": row["name"], "start": row["start"], "current": bool(row["current"])} for key, row in known.items()]
    seasons.sort(key=lambda row: row["start"], reverse=True)
    return {"project": project, "games": games, "checked": plan["checked"], "plan": plan, "seasons": seasons,
            "test_set": plan["test_set"], "test_set_locked": plan["test_set_locked"],
            "variations": tv.VARIATIONS, "versions": versions,
            "build": building, "min_pictures": tv.MIN_PICTURES, "min_season_pictures": tv.MIN_SEASON_PICTURES}


def game_season(stem, known=None):
    """A game's season id, "unassigned" when it has none (or its season is gone)."""
    known = known if known is not None else library.load_seasons()["seasons"]
    try:
        season_id = library.game_info(str(stem))["season_id"]
    except (OSError, KeyError, ValueError):
        return library.UNASSIGNED
    return season_id if season_id in known else library.UNASSIGNED


@router.get("/dataset")
def dataset(season: str = None):
    try:
        return dataset_reply(season)
    except (ValueError, OSError) as problem:
        raise HTTPException(400, str(problem))


@router.put("/test-game")
def set_test_game(body: dict):
    """Keep one whole game for testing: body {"game": "<stem>"} or {"game": null} to keep none."""
    game = body.get("game") if isinstance(body, dict) else None
    if game is not None:
        game = str(game)
        if game not in {row["game"] for row in tv.games_of(tv.load_labels())}:
            raise HTTPException(400, f"No pictures have been picked from \"{game}\" yet.")
    try:
        tv.save_project({"test_game": game})
    except OSError:
        raise HTTPException(503, "Could not write to the training folder.")
    return dataset_reply()


@router.post("/test-set/repick")
def repick_test_set():
    """"Re-pick test set": a new locked test set. Old scores stop being comparable with new ones."""
    if building.get("running"):
        raise HTTPException(409, "Wait for the version being built to finish.")
    checked = tv.checked_entries(tv.load_labels())
    if len(checked) < tv.MIN_PICTURES:
        raise HTTPException(400, f"Check at least {tv.MIN_PICTURES} pictures first.")
    try:
        tv.lock_test_set(checked, again=True)
    except OSError:
        raise HTTPException(503, "Could not write to the training folder.")
    return dataset_reply()


@router.post("/build")
def build(body: dict):
    """Build the next version with these variations ticked, from one season's pictures:
    body {"augmentations": ["light", "blur", ...], "season": "<season id>" or "all" (the default)}."""
    if building["running"]:
        raise HTTPException(409, "A version is being built already. Wait for it to finish.")
    keys = {item["key"] for item in tv.VARIATIONS}
    wanted = body.get("augmentations") if isinstance(body, dict) else None
    if not isinstance(wanted, list):
        wanted = tv.default_augmentations()
    chosen = [key for key in wanted if key in keys]
    season = tv.pick_season(body.get("season") if isinstance(body, dict) else None)
    try:
        plan = tv.plan_version(chosen, season)     # the other checks happen in the thread
    except (ValueError, OSError) as problem:
        raise HTTPException(400, str(problem))
    if plan["locked_reason"]:
        raise HTTPException(400, plan["locked_reason"])
    building["running"] = True          # before the thread starts: a build that ends first must not leave this on
    threading.Thread(target=run_build, args=(chosen, season), daemon=True).start()
    return {"started": True}


@router.get("/build")
def build_progress():
    return building


# ---------------------------------------------------------------- the Train and Models screen

def percent(score):
    """A class score ({"recall": 0.78, ...}) as a whole-number percent of the things found, or None."""
    value = score.get("recall") if isinstance(score, dict) else None
    return None if value is None else round(100 * float(value))


model_label = dash_common.model_label      # "v3", or "Player finder" for a downloaded model: the same words on every screen


def base_words(card):
    """"from yolov8m" for a model trained from the Colab base model; "from detector_v3" when it carried on from one of
    ours; "" when the card does not say (older cards, downloaded models)."""
    base = str(card.get("base_model") or "").strip()
    if not base:
        older = str(card.get("base") or "").strip()
        base = "" if older in ("", "fresh") else older
    return f"from {Path(base).stem}" if base else ""


def models_list_label(label, card):
    """The Models list's name: "v4 · from yolov8m · 1280 px" (the parts the card knows)."""
    size = card.get("imgsz") or card.get("picture_size")
    parts = [label, base_words(card), f"{int(size)} px" if isinstance(size, (int, float)) and size else ""]
    return " · ".join(part for part in parts if part)


def model_row(model, in_use, classes):
    card = model["card"]
    scores = card.get("scores") if isinstance(card.get("scores"), dict) else {}
    by_condition = scores.get("by_condition") if isinstance(scores.get("by_condition"), dict) else {}
    per_class = {name: percent(scores.get(name)) for name in classes}
    conditions = {condition: {name: percent(found.get(name)) for name in classes}
                  for condition, found in by_condition.items() if isinstance(found, dict)}
    return {"name": model["name"], "label": model_label(model["name"], card), "in_use": model["name"] == in_use,
            "trained": card.get("trained"), "downloaded": not card.get("trained"),
            "dataset_version": card.get("dataset_version"), "scored_on_dataset": card.get("scored_on_dataset"),
            "base": card.get("base"), "epochs": card.get("epochs"), "picture_size": card.get("picture_size"),
            "base_model": card.get("base_model"), "full_label": models_list_label(model_label(model["name"], card), card) if card.get("trained") else model_label(model["name"], card),
            "scores": per_class, "by_condition": conditions, "ball_dim": conditions.get("dim", {}).get("Ball"),
            "precision": {name: (round(100 * scores[name]["precision"]) if isinstance(scores.get(name), dict)
                                 and scores[name].get("precision") is not None else None) for name in classes},
            "has_scores": any(value is not None for value in per_class.values()),
            "test": card.get("test") if isinstance(card.get("test"), dict) else {},
            "speed_fps": card.get("speed_fps"), "tried_on": card.get("tried_on") if isinstance(card.get("tried_on"), dict) else None,
            "notes": card.get("notes") if isinstance(card.get("notes"), list) else [], "megabytes": model["megabytes"],
            "test_set_hash": card.get("test_set_hash"), "test_set_size": card.get("test_set_size")}


def test_set_of(row, versions):
    """(hash, size) of the pictures a model was scored on: its card says (model_score.py writes it), else the
    version it was trained from (its test split is the locked set the version was built with). (None, None) for a
    model scored before the locked test set."""
    if row.get("test_set_hash"):
        return row["test_set_hash"], row.get("test_set_size")
    info = versions.get(row.get("scored_on_dataset") or row.get("dataset_version"))
    if info and info.get("test_set_hash"):
        return info["test_set_hash"], info.get("test_set_size")
    return None, None


def chart_words(chart, current_hash):
    """The chart's note: "All versions scored on the same 60 pictures", or which ones were scored on another set."""
    trained = [group for group in chart if not group["before_training"]]
    if not trained:
        return ""
    same = [group for group in trained if group["test_set_hash"] and group["test_set_hash"] == current_hash]
    others = [group["label"] for group in trained if group not in same]
    if not others:
        size = same[0]["test_set_size"]
        return f"All versions scored on the same {size} pictures" if size else "All versions scored on the same pictures"
    if not same:
        return "Scored before the test set was locked, so the bars may not compare fairly"
    return f"{', '.join(others)} scored on different pictures from the rest, so {'its bars' if len(others) == 1 else 'their bars'} may not compare fairly"


def struggles_of(row):
    """The three lowest scores of a model, in words: [{"words": "ball in dim gyms", "percent": 61, "condition": "dim"}]."""
    found = []
    for name, value in row["scores"].items():
        if value is not None:
            found.append({"words": name.lower(), "percent": value, "condition": None})
    for condition, per_class in row["by_condition"].items():
        for name, value in per_class.items():
            if value is not None:
                found.append({"words": f"{name.lower()} {CONDITION_WORDS.get(condition, condition)}", "percent": value, "condition": condition})
    return sorted(found, key=lambda item: item["percent"])[:3]


def drive_status():
    """Is the Google Drive folder connected: {"connected", "path", "windows_path", "training_folder", "message"}."""
    path = dash_common.load_settings()["drive_folder_path"]
    if not path:
        return {"connected": False, "path": "", "windows_path": "", "training_folder": "",
                "message": "Google Drive is not connected: name its folder on the Settings screen, or copy the zip yourself."}
    try:
        info = dash_common.check_drive_folder(path)
    except ValueError as problem:
        return {"connected": False, "path": path, "windows_path": "", "training_folder": "", "message": str(problem)}
    return {"connected": True, "path": info["path"], "windows_path": info["windows_path"],
            "training_folder": windows_name(Path(info["path"]) / "training"), "message": ""}


def colab_status(drive):
    """The Colab line: {"state": "idle" | "running" | "stale" | "done" | "failed", "line", "dot", "updated"}."""
    plain = {"state": "idle", "line": "Colab: not running", "dot": "grey", "updated": None}
    if not drive["connected"]:
        return plain
    newest = newest_in_drive(drive["path"], "training", "status.json")      # the old top level or a season folder
    status = dash_common.read_json(newest, None) if newest else None
    if not isinstance(status, dict) or not status.get("state"):
        return plain
    try:
        age = (datetime.now() - datetime.fromisoformat(str(status.get("updated")))).total_seconds() / 60
    except ValueError:
        age = 0
    line = str(status.get("line") or "")
    state = str(status["state"])
    if state == "running" and age > STALE_MINUTES:
        return {"state": "stale", "dot": "yellow", "updated": status.get("updated"),
                "line": f"Colab: no news for {age:.0f} min (did the tab close?). Last: {line}"}
    dots = {"running": "yellow", "done": "green", "failed": "red"}
    return {"state": state, "dot": dots.get(state, "grey"), "updated": status.get("updated"), "line": f"Colab: {line}"}


def waiting_in_drive(drive):
    """Models the notebook left in Drive's models/ that are not in the laptop's models folder yet."""
    if not drive["connected"]:
        return []
    waiting, seen = [], set()
    try:
        for folder in drive_models(drive["path"]):          # the top level, then each season folder
            for path in sorted(folder.glob("*.pt")) if folder.is_dir() else []:
                if path.name not in seen and not (tv.models_dir() / path.name).exists():
                    seen.add(path.name)
                    waiting.append({"name": path.name, "megabytes": round(path.stat().st_size / 1e6),
                                    "has_card": path.with_suffix(".json").is_file()})
    except OSError:
        pass
    return waiting


def models_reply():
    classes = tv.load_project()["classes"]
    in_use = dash_common.load_settings()["detector_model"]
    rows = [model_row(model, in_use, classes) for model in tv.model_cards()]
    # trained models newest first, then the downloaded ones
    trained = sorted([row for row in rows if not row["downloaded"]], key=lambda row: (row["trained"], row["label"]), reverse=True)
    # The small general model (trained on everyday photos, not basketball) is listed only while it is the one in use.
    rows = trained + [row for row in rows if row["downloaded"] and (row["in_use"] or Path(row["name"]).stem != "yolov8n")]
    scored = [row for row in rows if row["has_scores"]]
    by_number = {info["number"]: info for info in tv.list_versions()}
    chart = []
    for row in sorted(scored, key=lambda row: (not row["downloaded"], row["trained"] or "")):
        set_hash, set_size = test_set_of(row, by_number)
        chart.append({"label": "Before training" if row["downloaded"] else f"Model {row['label']}", "in_use": row["in_use"],
                      "scores": row["scores"], "before_training": row["downloaded"], "test_set_hash": set_hash,
                      "test_set_size": set_size})
    current_hash = tv.load_project()["test_set_hash"]
    for group in chart:
        group["other_set"] = bool(not group["before_training"] and current_hash and group["test_set_hash"] != current_hash)
    chosen = next((row for row in scored if row["in_use"]), scored[0] if scored else None)
    drive = drive_status()
    versions = [{"number": info["number"], "pictures": info["counts"]["pictures"], "built": info.get("built"),
                 "test_game": info.get("test_game"), "has_zip": info["has_zip"]} for info in tv.list_versions()]
    job = dash_common.job_info("try_model")
    return {"models": rows, "classes": classes, "in_use": in_use, "chart": chart, "chart_words": chart_words(chart, current_hash),
            "struggles": {"model": chosen["label"] if chosen else None, "items": struggles_of(chosen) if chosen else []},
            "versions": versions, "lengths": LENGTHS, "drive": drive, "colab": colab_status(drive),
            "waiting_in_drive": waiting_in_drive(drive), "colab_url": COLAB_URL, "notebook_name": NOTEBOOK.name,
            "test_clip": test_clip(),
            "try_job": job if job["known"] else None, "send": sending, "busy": dash_common.what_is_running()}


@router.get("/")
def models():
    try:
        return models_reply()
    except (ValueError, OSError) as problem:
        raise HTTPException(400, str(problem))


def model_or_400(name):
    name = str(name or "").strip()
    if "/" in name or "\\" in name or name not in {model["name"] for model in tv.model_cards()}:
        raise HTTPException(400, f"There is no model file called \"{name}\" in the models folder.")
    return name


@router.post("/use")
def use(body: dict):
    """"Use this one": the pipeline finds players with this model from the next run on."""
    name = model_or_400(body.get("name") if isinstance(body, dict) else "")
    try:
        dash_common.save_settings({"detector_model": name})
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    except (OSError, SystemExit):
        raise HTTPException(503, "Could not write the settings file.")
    return {"detector_model": name}


@router.post("/try")
def try_on_clip(body: dict):
    """"Try on a clip": run the model over the test clip as a job and record its speed in the model's card."""
    name = model_or_400(body.get("name") if isinstance(body, dict) else "")
    clip = test_clip()
    if not clip:
        raise HTTPException(400, f"The test clip {TEST_CLIP} is not in the clips folder or a season folder in it, so there is nothing to try the model on.")
    try:
        job = dash_common.start_job("try_model", clip, ["--try-model", name])
    except ValueError as problem:
        raise HTTPException(409, str(problem))
    return {"name": job}


@router.post("/send")
def send(body: dict):
    """"1 · Send dataset to Drive": body {"version": 3, "base": "fresh" or "<model>.pt", "length": "normal" or "long"}."""
    body = body if isinstance(body, dict) else {}
    try:
        number = int(body.get("version"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a dataset version first.")
    version = next((info for info in tv.list_versions() if info["number"] == number and info["has_zip"]), None)
    if version is None:
        raise HTTPException(400, f"Version {number} has no zip. Build it on the Dataset screen first.")
    counts = (version.get("counts") or {}).get("boxes") or {}
    if "Player" in counts and not counts["Player"]:
        raise HTTPException(400, f"Version {number} has no player boxes, so a model trained from it would stop finding "
                                 "players. Run label assist on the Upload screen, confirm the pictures, build a new version.")
    base = str(body.get("base") or "fresh")
    if base != "fresh":
        base = model_or_400(base)
    length = str(body.get("length") or "normal")
    if length not in LENGTHS:
        raise HTTPException(400, "The length must be normal or long.")
    drive = drive_status()
    if not drive["connected"]:
        return {"sent": False, "message": drive["message"], "zip_path": windows_name(version["zip_path"]),
                "zip_folder": windows_name(Path(version["zip_path"]).parent), "drive_folder": "Hoops Tracker/training"}
    if sending["running"]:
        raise HTTPException(409, "A copy to Drive is going already. Wait for it to finish.")
    sending["running"] = True
    threading.Thread(target=run_send, args=(version, base, length, drive["path"]), daemon=True).start()
    return {"sent": True, "started": True}


@router.get("/send")
def send_progress():
    return sending


@router.post("/fetch")
def fetch(body: dict):
    """"Bring the model back": copy <drive>/models/<name>.pt and its .json into the laptop's models folder."""
    name = str((body or {}).get("name") or "").strip()
    drive = drive_status()
    if not drive["connected"]:
        raise HTTPException(400, drive["message"])
    source = next((folder / name for folder in drive_models(drive["path"]) if (folder / name).is_file()),
                  Path(drive["path"]) / "models" / name)
    if "/" in name or "\\" in name or not name.endswith(".pt") or not source.is_file():
        raise HTTPException(400, f"There is no model called \"{name}\" in the Drive folder's models.")
    target = tv.models_dir() / name
    if target.exists():
        raise HTTPException(409, f"{name} is already in the models folder.")
    state = {}
    try:
        copy_with_progress(source, target, state)
        if source.with_suffix(".json").is_file():
            copy_with_progress(source.with_suffix(".json"), target.with_suffix(".json"), state)
    except OSError as problem:
        raise HTTPException(503, str(problem))
    return models_reply()


@router.get("/notebook")
def notebook():
    if not NOTEBOOK.is_file():
        raise HTTPException(404, "The training notebook is missing from the colab folder.")
    return FileResponse(NOTEBOOK, media_type="application/x-ipynb+json", filename=NOTEBOOK.name)
