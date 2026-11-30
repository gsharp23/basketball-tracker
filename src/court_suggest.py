"""Court landmarks suggested by a model (item 11): the "Suggest the landmarks" button on the Mark the court page.

    python src/court_suggest.py --export      zip the landmarks already clicked, for colab/train_court_keypoints.ipynb

The model is a small pose model (yolov8n-pose) trained on colab/train_court_keypoints.ipynb: one "court" object
whose 20 keypoints are court_model.landmarks() in their usual order (corners, lane, free-throw line, centre ...).
It is trained on the landmarks the coach already clicked (court_calibration.json of every game), and on a public
court keypoint dataset only if the coach downloads one himself after reading its licence (the one Roboflow's sports
repo points at, "basketball court detection 2", had a licence that could not be read when this was written).

The newest models/court_keypoints_v<N>.pt is used (it comes from Drive's models/ folder with "Bring it back" on the
Models screen). On the Mark the court page, "Suggest the landmarks" places every point it is sure of on every
reference picture; the coach moves any that are off (choose it in the list, click again) and presses Save. The save
is the same one as for clicks (select_court_keypoints.save), so the court is solved and checked the same way.
court_calibration.json then says "court_source": "model" (some points are the model's) or "clicks" (all the
coach's), and each landmark has "source".

Export (for the notebook): data/court_keypoints/images/<game>_<frame>.jpg and labels/<same>.txt in YOLO pose form
(class 0, the box round the visible points, then x y visibility for all 20 points, 0 0 0 where not clicked),
zipped to the Drive folder's training/court_keypoints.zip.
"""
import argparse
import shutil
import sys
from pathlib import Path

import config
import court_model

MODEL_PREFIX = "court_keypoints_v"
MIN_CONF = 0.5                 # a point the model is less sure of than this is left for the coach to click
SOURCE_MODEL = "model"
SOURCE_CLICKS = "clicks"
EXPORT_FOLDER = "court_keypoints"


def model_path():
    found = config.numbered_models(MODEL_PREFIX)
    return found[-1][1] if found else None


def point_names(court):
    """The 20 landmark names in the order the model's keypoints come in."""
    return list(court_model.landmarks(court["length_ft"], court["width_ft"], **court_model.extra(court)))


class Reader:
    """The pose model, loaded the first time it is asked. points(picture) -> [(x, y, conf)] for the 20 points, or []."""
    def __init__(self, path, loader=None):
        self.path, self.loader, self.model = path, loader, None

    def points(self, picture):
        if self.model is None:
            if self.loader is None:
                from ultralytics import YOLO
                self.loader = YOLO
            self.model = self.loader(str(self.path))
        found = self.model(picture, verbose=False)
        if not found or found[0].keypoints is None or not len(found[0].keypoints):
            return []
        best = int(found[0].boxes.conf.argmax()) if found[0].boxes is not None and len(found[0].boxes) else 0
        xy = found[0].keypoints.xy[best].tolist()
        conf = found[0].keypoints.conf[best].tolist() if found[0].keypoints.conf is not None else [1.0] * len(xy)
        return [(x, y, c) for (x, y), c in zip(xy, conf)]


def suggest(setup, pictures, reader, min_conf=MIN_CONF):
    """[{"name", "view", "px", "conf", "source": "model"}] on every reference picture.
    pictures: {view frame: picture}. A point off the picture, or less sure than min_conf, is left out."""
    names = point_names(setup["court"])
    placed = []
    for view in setup["views"]:
        picture = pictures.get(view["frame"])
        if picture is None:
            continue
        height, width = picture.shape[:2]
        for name, (x, y, conf) in zip(names, reader.points(picture)):
            if conf >= min_conf and 0 <= x < width and 0 <= y < height:
                placed.append({"name": name, "view": view["frame"], "px": [round(float(x), 1), round(float(y), 1)],
                               "conf": round(float(conf), 2), "source": SOURCE_MODEL})
    return placed


def merge(landmarks, suggested):
    """The coach's own clicks stay; a suggested point is added only where that landmark is not clicked on that
    picture yet. Returns how many were added."""
    have = {(mark["name"], mark["view"]) for mark in landmarks}
    added = 0
    for mark in suggested:
        if (mark["name"], mark["view"]) not in have:
            landmarks.append(dict(mark))
            have.add((mark["name"], mark["view"]))
            added += 1
    return added


def source_of(landmarks):
    """"model" when any saved point is still the model's, else "clicks"."""
    return SOURCE_MODEL if any(mark.get("source") == SOURCE_MODEL for mark in landmarks) else SOURCE_CLICKS


# ---------------------------------------------------------------- export for the notebook

def label_line(names, marks, width, height):
    """One YOLO pose line: class 0, the box round the clicked points (a little bigger), then all 20 points."""
    by_name = {mark["name"]: mark["px"] for mark in marks}
    xs = [p[0] for p in by_name.values()]
    ys = [p[1] for p in by_name.values()]
    pad_x, pad_y = 0.05 * width, 0.05 * height
    x1, x2 = max(0, min(xs) - pad_x), min(width, max(xs) + pad_x)
    y1, y2 = max(0, min(ys) - pad_y), min(height, max(ys) + pad_y)
    parts = [0, (x1 + x2) / 2 / width, (y1 + y2) / 2 / height, (x2 - x1) / width, (y2 - y1) / height]
    for name in names:
        if name in by_name:
            parts += [by_name[name][0] / width, by_name[name][1] / height, 2]
        else:
            parts += [0, 0, 0]
    return " ".join(str(round(p, 6)) if isinstance(p, float) else str(p) for p in parts)


def clicked_games():
    """[stem] of games with a court_calibration.json that the coach clicked (not provisional)."""
    found = []
    for path in sorted(config.DATA_DIR.glob("*/court_calibration.json")):
        try:
            saved = config.load_json(path)
        except (OSError, ValueError, SystemExit):
            continue
        if not saved.get("provisional") and saved.get("landmarks"):
            found.append(path.parent.name)
    return found


def export(target_zip=None, load_picture=None):
    """Write data/court_keypoints/ from every clicked game. Returns {"pictures", "games", "words", "zip"}."""
    import cv2
    folder = config.DATA_DIR / EXPORT_FOLDER
    if folder.exists():
        shutil.rmtree(folder)
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    pictures, games = 0, 0
    for stem in clicked_games():
        saved = config.load_json(config.DATA_DIR / stem / "court_calibration.json")
        setup = config.load_json(config.DATA_DIR / stem / "court_setup.json") \
            if (config.DATA_DIR / stem / "court_setup.json").is_file() else None
        if not setup:
            continue
        names = point_names(saved.get("court") or setup["court"])
        used = False
        for view in setup.get("views") or []:
            marks = [mark for mark in saved["landmarks"] if mark["view"] == view["frame"]]
            if len(marks) < 4:
                continue
            picture = (load_picture or (lambda entry: cv2.imread(str(config.DATA_DIR / stem / entry["picture"]))))(view)
            if picture is None:
                continue
            height, width = picture.shape[:2]
            name = f"{stem}_{view['frame']}"
            cv2.imwrite(str(folder / "images" / f"{name}.jpg"), picture, [cv2.IMWRITE_JPEG_QUALITY, 92])
            (folder / "labels" / f"{name}.txt").write_text(label_line(names, marks, width, height) + "\n")
            pictures += 1
            used = True
        games += used
    (folder / "points.txt").write_text("\n".join(point_names({"length_ft": 84, "width_ft": 50})) + "\n")
    words = f"{pictures} court picture{'s' if pictures != 1 else ''} from {games} game{'s' if games != 1 else ''}"
    made = None
    if target_zip and pictures:
        target = Path(target_zip)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        made_at = shutil.make_archive(str(part), "zip", root_dir=folder)
        Path(made_at).replace(target)
        made = str(target)
    return {"pictures": pictures, "games": games, "words": words, "zip": made}


def parse_args():
    parser = argparse.ArgumentParser(description="Court landmarks from a model, and the export to train it.")
    parser.add_argument("--export", action="store_true", help="export the clicked landmarks for the notebook")
    parser.add_argument("--zip", help="also zip the export to this file (for example the Drive training folder)")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if not args.export:
        sys.exit("Nothing to do. Use --export (the suggestions are made from the Mark the court page).")
    found = export(args.zip)
    print(found["words"])
    if found["zip"]:
        print(f"Wrote {found['zip']}")
