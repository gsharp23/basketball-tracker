"""Label assist with a big model on Colab: Grounding DINO draws the first boxes of new training pictures.

Step 1 of Training ("Take pictures") normally has our own detector draw the first boxes on this laptop. The second
choice, "Label assist: big model on Colab", uses Grounding DINO (through the autodistill package) on Colab's graphics
card instead: it has never seen our games, but it knows what a basketball, a referee and a hoop look like from words.

    python src/label_assist_colab.py --send       copy the pictures that have no first boxes yet to Drive
    python src/label_assist_colab.py --bring      import the label files colab/auto_label.ipynb wrote back

In the Drive folder (the training home, as api_models.training_home() gives it)
    label_assist/request.json                   {"classes", "prompts": {prompt: class}, "confidence", "pictures"}
    label_assist/pictures/<game>/<frame>.jpg    the pictures sent (unchecked ones without first boxes)
    label_assist/labels/<game>/<frame>.txt      written by the notebook: YOLO lines "<class> cx cy w h conf"
                                                (shares of the picture; the class number is the place in "classes")
    label_assist/labels_imported/...            the label files already brought in (or left over when a new batch
                                                was sent): each file is imported once, never again

Imported boxes are FIRST BOXES like our detector's: unconfirmed, on pictures still to check, with
"source": "grounding-dino" and the confidence, so the Annotate screen shows which model drew them. A picture the
coach already confirmed (or skipped) is never changed, and the coach's own boxes on a picture always stay.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import training_data as td

SOURCE = "grounding-dino"
FOLDER = "label_assist"
CONFIDENCE = 0.35
# What Grounding DINO is asked to find, and which of our classes each answer is.
PROMPTS = {"basketball": "Ball", "referee in striped shirt": "Referee", "basketball player": "Player",
           "basketball hoop": "Hoop"}


def request_of(labels, classes):
    return {"classes": list(classes), "prompts": PROMPTS, "confidence": CONFIDENCE,
            "pictures": sum(1 for _ in waiting(labels))}


def waiting(labels):
    """The records Label assist on Colab should draw on: unchecked, no first boxes from any model yet."""
    for record in td.records_of(labels):
        if record["status"] == "unchecked" and not any(td.is_model_box(box) for box in record["boxes"]):
            yield record


def send(home):
    """Copy the waiting pictures into <home>/label_assist/pictures and write request.json. Returns
    {"pictures", "folder"}."""
    labels = td.load_labels()
    folder = Path(home) / FOLDER
    pictures = folder / "pictures"
    if pictures.exists():
        shutil.rmtree(pictures)            # what was sent before and drawn already is not sent twice
    # Label files of an earlier batch must not be brought in again over newer first boxes: they are set aside with
    # the ones already imported (bring() does the same for every file it reads).
    for old in sorted((folder / "labels").glob("*/*.txt")):
        set_aside(folder, old)
    sent = 0
    for record in waiting(labels):
        source = td.frame_path(record["game"], record["frame"])
        if not source.is_file():
            continue
        target = pictures / record["game"] / f"{int(record['frame'])}.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        sent += 1
    folder.mkdir(parents=True, exist_ok=True)
    request = dict(request_of(labels, td.load_project()["classes"]), pictures=sent)
    (folder / "request.json").write_text(json.dumps(request, indent=2), encoding="utf-8")
    return {"pictures": sent, "folder": folder}


DONE = "labels_imported"


def set_aside(folder, label_file):
    """Move a label file out of labels/ into labels_imported/<game>/, so no later Bring reads it again."""
    target = Path(folder) / DONE / label_file.parent.name / label_file.name
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        label_file.replace(target)
    except OSError:
        shutil.copyfile(label_file, target)       # a folder that will not rename (Drive): copy, then remove
        label_file.unlink()


def boxes_of(text, classes, size):
    """The first boxes of one label file: YOLO lines to the project's pixel boxes."""
    width, height = size
    found = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            number = int(parts[0])
            cx, cy, w, h = (float(value) for value in parts[1:5])
            conf = float(parts[5]) if len(parts) > 5 else None
        except ValueError:
            continue
        if not 0 <= number < len(classes) or w <= 0 or h <= 0:
            continue
        if conf is not None and conf < CONFIDENCE:
            continue
        found.append({"cls": classes[number], "cx": round(cx * width, 1), "cy": round(cy * height, 1),
                      "w": round(w * width, 1), "h": round(h * height, 1), "source": SOURCE,
                      "conf": round(conf, 2) if conf is not None else None})
    return found


def bring(home):
    """Import <home>/label_assist/labels into labels.json. Returns {"pictures", "boxes", "kept_confirmed", "missing"}."""
    folder = Path(home) / FOLDER
    request = td.read_json(folder / "request.json", {})
    classes = request.get("classes") if isinstance(request, dict) and request.get("classes") else td.load_project()["classes"]
    files = sorted((folder / "labels").glob("*/*.txt"))
    if not files:
        raise td.Problem("No label files are back from Colab yet. Run colab/auto_label.ipynb, then try again.")
    done = {"pictures": 0, "boxes": 0, "kept_confirmed": 0, "missing": 0}
    read_files = []
    with td.labels_lock():
        labels = td.load_labels()
        for path in files:
            game = path.parent.name
            try:
                frame = int(path.stem)
            except ValueError:
                continue
            read_files.append(path)
            record = labels["frames"].get(td.frame_key(game, frame))
            if record is None:
                done["missing"] += 1
                continue
            if record["status"] != "unchecked":
                done["kept_confirmed"] += 1              # confirmed or skipped by the coach: never touched
                continue
            found = boxes_of(path.read_text(encoding="utf-8"), classes, record.get("size") or (1920, 1080))
            # the coach's own boxes stay; first boxes from any model are replaced by these
            record["boxes"] = [box for box in record["boxes"] if not td.is_model_box(box)] + found
            record["queue_reason"] = td.queue_reason(record)
            done["pictures"] += 1
            done["boxes"] += len(found)
        td.save_labels(labels)
    # Each file is brought in once: a second Bring must not put these boxes back over newer ones (our own
    # detector's, or the coach's corrections on a picture still unchecked).
    for path in read_files:
        set_aside(folder, path)
    return done


def parse_args():
    parser = argparse.ArgumentParser(description="Label assist with Grounding DINO on Colab.")
    parser.add_argument("--send", action="store_true", help="copy the pictures without first boxes to Drive")
    parser.add_argument("--bring", action="store_true", help="import the boxes Colab wrote")
    parser.add_argument("--home", help="the Drive training folder (default: the one the dashboard uses)")
    return parser.parse_args()


def default_home():
    import api_models
    drive = api_models.drive_status()
    if not drive["connected"]:
        raise td.Problem(drive["message"])
    return api_models.training_home(drive["path"])[0]


if __name__ == "__main__":
    args = parse_args()
    try:
        home = Path(args.home) if args.home else default_home()
        if args.send:
            print(f"Sent {send(home)['pictures']} pictures to {home / FOLDER}")
        elif args.bring:
            print(bring(home))
        else:
            sys.exit("Say --send or --bring.")
    except td.Problem as problem:
        sys.exit(str(problem))
