"""Score this version: run a trained model on the pictures a dataset version kept aside for testing, and store
the result with the version (mAP50 overall and per class) so the Dashboard chart and the versions list can show
it. Every version is scored on the LOCKED TEST SET (training_versions.py: the same pictures, never trained on), as
they are labelled now, so the scores of different versions compare. A version built before the set was locked, with
no set locked yet, is scored on the test pictures in its own zip, as before.

    python src/model_score.py --video clips/test.mp4 --score-version 5 --model detector_v5.pt
        (the --video is the job framework's; any clip in the clips folder does. The dashboard runs this as the
         "score_model" job, one model at a time on this laptop.)

Writes into data/_training/versions/v<n>/version.json:
    "score": {"map50": 0.58, "per_class": {"Ball": 0.41, ...}, "scored": "2026-10-18", "model": "detector_v5.pt",
              "test_pictures": 60, "test_game": "game2" or null, "picture_size": 1280,
              "test_set_size": 60, "test_set_hash": "3f9c0a1b2c4d" (null when scored on the zip's own test pictures)}
and "map50" into models/<model>.json (the model's card), so the detector box can say "score 0.58".
mAP50 is the usual detection score: how well the model's boxes match the marked ones at half overlap, 1.0 is perfect.
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ.setdefault("YOLO_OFFLINE", "1")
os.environ.setdefault("ULTRALYTICS_SAFE_LOAD", "1")

import config
import locks
import detect_track
import training_versions as tv


SCORE_BATCH = 1          # pictures scored at once (see score(): memory, not speed, is what runs out)


def scoring_size(info, model_path):
    """The picture width a version is scored at: the width it was trained at.

    version.json's "imgsz" (written by every build since 1280 became the Colab size); an older version has none, and
    is scored as before: at its model card's picture_size, else 640. So an old 640 version keeps scoring at 640.
    """
    try:
        size = int(info.get("imgsz") or 0)
    except (TypeError, ValueError, AttributeError):
        size = 0
    if 320 <= size <= 1920:
        return size
    return detect_track.picture_size_of(model_path)


def write_locked_set(work, classes, info=None):
    """Write the locked test set into work/ as a dataset with only a test part (data.yaml, images/test, labels/test).
    Returns (pictures, hash), or (0, None) when no set is locked, none of its pictures is still checked, or the
    version (info: its version.json) was not built with this set: a version built before the set was locked, grown
    or re-picked may have TRAINED on pictures that are in it now, so it is scored on its own zip's test pictures."""
    project = tv.load_project()
    ids = set(project["test_set"] or [])
    if not ids:
        return 0, None
    if info is not None and info.get("test_set_hash") != project["test_set_hash"]:
        return 0, None
    entries = [entry for entry in tv.checked_entries(tv.load_labels()) if tv.picture_id(entry) in ids]
    if not entries:
        return 0, None
    (work / "images" / "test").mkdir(parents=True, exist_ok=True)
    (work / "labels" / "test").mkdir(parents=True, exist_ok=True)
    for entry in entries:
        width, height = tv.picture_size(entry, entry["path"])
        name = tv.file_name(entry)
        shutil.copyfile(entry["path"], work / "images" / "test" / f"{name}.jpg")
        (work / "labels" / "test" / f"{name}.txt").write_text(tv.yolo_lines(entry, classes, width, height), encoding="utf-8")
    yaml = ("# The locked test set\ntrain: images/test\nval: images/test\ntest: images/test\nnames:\n"
            + "".join(f"  {index}: {name}\n" for index, name in enumerate(classes)))
    (work / "data.yaml").write_text(yaml, encoding="utf-8")
    return len(entries), project["test_set_hash"]


def score(number, model_name):
    folder = tv.versions_dir() / f"v{number}"
    info = tv.read_json(folder / "version.json", {})
    zip_path = folder / "dataset.zip"
    if not zip_path.is_file():
        sys.exit(f"Version {number} has no dataset.zip (build it on the Dataset screen first).")
    model_path = tv.models_dir() / model_name
    if "/" in model_name or not model_path.is_file():
        sys.exit(f"There is no model called {model_name} in the models folder.")
    size = scoring_size(info, model_path)
    print(f"Scoring {model_name} on the test pictures of version {number} (pictures {size} wide)...", flush=True)
    work = Path(tempfile.mkdtemp(prefix="hoops_score_"))
    try:
        classes = info.get("classes") or tv.load_project()["classes"]
        pictures, set_hash = write_locked_set(work, classes, info)
        if pictures:
            print(f"  {pictures} pictures of the locked test set (the same for every version, never trained on)", flush=True)
        else:
            with zipfile.ZipFile(zip_path) as archive:
                wanted = [name for name in archive.namelist()
                          if name == "data.yaml" or name.startswith("images/test/") or name.startswith("labels/test/")]
                for name in wanted:
                    archive.extract(name, work)
            pictures = sum(1 for name in wanted if name.startswith("images/test/"))
            if not pictures:
                sys.exit(f"Version {number} has no test pictures to score on.")
            if tv.load_project()["test_set"]:
                print("  This version was not built with the test set locked now, so it is scored on its own test pictures "
                      "(its score does not compare with versions built since).", flush=True)
            print(f"  {pictures} test pictures" + (f", all from {info.get('test_game')} (a game the model never saw)" if info.get("test_game") else
                                                 " (cut out of the same games the model trained on: a weaker test)"), flush=True)
        lock = locks.acquire(locks.HEAVY_LOCK)   # noqa: F841  kept until this program ends: one model at a time
        from ultralytics import YOLO
        model = YOLO(str(model_path))
        # One picture at a time and no helper processes: the default (32 pictures at once, eight loaders) needs more
        # memory at 1280 wide than a small laptop has, and WSL was shut down for it. The score is the same.
        result = model.val(data=str(work / "data.yaml"), split="test", imgsz=size, device=config.device(), verbose=False,
                           batch=SCORE_BATCH, workers=0, plots=False, project=str(work / "runs"), name="score", exist_ok=True)
        names = result.names if isinstance(result.names, dict) else dict(enumerate(result.names))
        per_class = {}
        for index, ap in zip(list(result.box.ap_class_index), list(result.box.ap50)):
            per_class[str(names.get(int(index), index))] = round(float(ap), 3)
        for name in names.values():
            per_class.setdefault(str(name), 0.0)              # a class with no test box scores nothing
        map50 = round(float(result.box.map50), 3)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    scored = {"map50": map50, "per_class": per_class, "scored": datetime.date.today().isoformat(), "model": model_name,
              "test_pictures": pictures, "test_game": info.get("test_game"), "picture_size": size,
              "test_set_size": pictures if set_hash else None, "test_set_hash": set_hash}
    info["score"] = scored
    config.save_json(folder / "version.json", info, indent=2)
    card_path = model_path.with_suffix(".json")
    card = tv.read_json(card_path, {})
    card = card if isinstance(card, dict) else {}
    card["map50"] = map50
    card["scored_on_version"] = number
    card["test_set_hash"] = set_hash
    card["test_set_size"] = pictures if set_hash else None
    config.save_json(card_path, card, indent=2)
    words = ", ".join(f"{name} {value:.2f}" for name, value in per_class.items())
    print(f"  Score {map50:.2f} ({words}). Written into version {number} and the model's card.", flush=True)
    import status_page
    status_page.write()
    print("=== Scoring is done", flush=True)
    return scored


def parse_args():
    parser = argparse.ArgumentParser(description="Score a model on a dataset version's test pictures.")
    parser.add_argument("--video", default=config.DEFAULT_VIDEO, help="any clip (the job framework needs one)")
    parser.add_argument("--score-version", type=int, required=True, help="the dataset version whose test pictures to use")
    parser.add_argument("--model", required=True, help="the model file in models/, like detector_v5.pt")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    score(args.score_version, args.model)
