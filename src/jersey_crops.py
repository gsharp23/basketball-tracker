"""Jersey crops: the pictures the jersey digits model (colab/train_jerseys.ipynb) learns our players' numbers from.

    python src/jersey_crops.py            export them, and print how many there are per number
    python src/jersey_crops.py --count    only count (nothing is written)

Two sources, both things the coach has already confirmed:
    1. Training pictures (data/_training/labels.json): every Player box on a CONFIRMED picture that the coach gave a
       jersey number ("number" on the box). The crop is the upper body, as jersey_id.py reads it.
    2. Processed games: the small pictures jersey_id.py kept of every look (crops/<game>/digits/, with digits.csv),
       for our team's players whose number the coach stands by on the Players page: a number on the season's
       roster, or one the coach merged into a roster player. A look where the reader saw that same number is a crop
       of that number; a look where it saw nothing is an "unreadable" crop (the back turned, a hand in the way). A
       look where it read some other number is left out (it may be another player in front). Numbers no roster
       player explains, and players with no number, give no crops.

Writes (the folder is emptied first, so a crop the coach took back does not stay)
    data/jersey_crops/<number or "unreadable">/<id>.jpg     64 x 64
    data/jersey_crops/crops.csv                             path, number, game, season, source
The Upload screen (step 1 of Improve the detector) has an "Export jersey crops" button that runs this and shows
"2,140 crops · 12 numbers". The folder is zipped into the Drive folder's training/ for the notebook.

Public crops (item 11, "Import public jersey crops"): a jersey-number dataset the coach downloaded himself, after
reading its licence (Roboflow Universe's "basketball jersey numbers OCR" is one; its licence could not be read when
this was written, so nothing is downloaded for him). Point the import at the unzipped export:
    python src/jersey_crops.py --import-public "D:/Downloads/jersey-numbers"
Folders per label (<split>/<label>/*.jpg or <label>/*.jpg, as a classification export comes) or a _classes.csv
(filename plus one column per label, 1 where it applies) both work. Each label is mapped onto our classes: a number
our own crops have (or, before any export, a roster number) stays that number; any other number becomes
"other number"; "unreadable", "none", "blank" and the like become "unreadable"; anything else is left out. They are
written to data/jersey_public/<class>/<id>.jpg (64 x 64, public.csv beside them), kept apart from our own so an
export does not wipe them, and go into jersey_crops.zip under public/. The notebook shows our own crops 3 times for
every public one.
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

import cv2

import config

UNREADABLE = "unreadable"
OTHER_NUMBER = "other number"
PUBLIC_CSV = "public.csv"
UNREADABLE_LABELS = {"unreadable", "unknown", "none", "null", "blank", "no number", "no_number", "occluded", "?", "-"}
PICTURE_TYPES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
CSV_NAME = "crops.csv"
CSV_HEADER = ["path", "number", "game", "season", "source"]
# Kept from the reader: a look counts as that number only when it was read this surely.
MIN_LOOK_CONF = 0.5


class Problem(Exception):
    """Something the coach can put right; the text says what."""


def crops_dir():
    return config.DATA_DIR / "jersey_crops"


def public_dir():
    return config.DATA_DIR / "jersey_public"


def season_of(stem):
    import library
    try:
        return library.game_info(stem).get("season_id") or library.UNASSIGNED
    except (OSError, KeyError, ValueError, AttributeError, library.Problem):
        return library.UNASSIGNED


# ---------------------------------------------------------------- source 1: the coach's numbered Player boxes

def numbered_boxes():
    """[(id, number, game, frame path, (x1, y1, x2, y2))] from the confirmed training pictures."""
    import jersey_id
    import training_data
    try:
        labels = training_data.load_labels()
    except training_data.Problem:
        return []
    found = []
    for key, record in sorted(labels["frames"].items()):
        if record.get("status") != "checked":
            continue
        width, height = record.get("size") or (1920, 1080)
        for number, box in enumerate(record.get("boxes") or []):
            jersey = str(box.get("number") or "")
            if box.get("cls") != "Player" or not jersey.isdigit():
                continue
            bbox = (box["cx"] - box["w"] / 2, box["cy"] - box["h"] / 2, box["cx"] + box["w"] / 2, box["cy"] + box["h"] / 2)
            crop_id = f"{record['game']}_{int(record['frame']):06d}_{number}"
            found.append((crop_id, jersey, record["game"],
                          training_data.frame_path(record["game"], record["frame"]),
                          jersey_id.torso_box(bbox, width, height)))
    return found


# ---------------------------------------------------------------- source 2: the reads of processed games

def known_numbers(stem):
    """{tracking id: roster number} of our team's players whose number the coach stands by (see the docstring)."""
    import library
    who = library.sides(stem)
    label = who["our_team"]
    if not label:
        return {}
    season = library.game_info(stem).get("season_id") or library.current_season_id()
    names, merges = library.roster_for(season), library.merges_for(season)
    if not names:
        return {}
    teams = library.read_file(config.DATA_DIR / stem / "teams.json", {})
    jerseys = library.read_file(config.DATA_DIR / stem / "jerseys.json", {})
    labels = [teams.get("teams", {}).get(str(index), {}).get("label") for index in (0, 1)]
    if label not in labels:
        return {}
    ours = labels.index(label)
    by_number = {}
    for key, entry in (jerseys.get("tracks") or {}).items():
        number = entry.get("number") if isinstance(entry, dict) else None
        if number and (teams.get("tracks") or {}).get(key) == ours:
            by_number.setdefault(str(number), []).append(int(key))
    mapping, _, reasons = library.roster_map(stem, label, names, merges, by_number)
    return {track_id: mapping[number] for number, track_ids in by_number.items() for track_id in track_ids
            if mapping.get(number) and reasons.get(number) in ("on roster", "merged")}


def game_looks(stem):
    """[(id, number or "unreadable", path)] from one game's kept looks (crops/<stem>/digits/digits.csv)."""
    folder = config.CROPS_DIR / stem / "digits"
    index = folder / "digits.csv"
    if not index.is_file():
        return []
    known = known_numbers(stem)
    if not known:
        return []
    found = []
    with open(index, "r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            try:
                track_id, frame, conf = int(row["track"]), int(row["frame"]), float(row.get("conf") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            number = known.get(track_id)
            if number is None:
                continue
            read = str(row.get("read") or "")
            if not read:
                label = UNREADABLE
            elif read == number and conf >= MIN_LOOK_CONF:
                label = number
            else:
                continue
            path = folder / f"{track_id:05d}_{frame:07d}.jpg"
            if path.is_file():
                found.append((f"{stem}_{track_id:05d}_{frame:07d}", label, path))
    return found


def game_stems():
    if not config.CROPS_DIR.is_dir():
        return []
    return sorted(path.parent.parent.name for path in config.CROPS_DIR.glob("*/digits/digits.csv"))


# ---------------------------------------------------------------- export and count

def plan():
    """Every crop the export would write: [{"id", "number", "game", "source", "box" or None, "from"}]."""
    listed = [{"id": crop_id, "number": number, "game": game, "source": "training picture", "from": path, "box": box}
              for crop_id, number, game, path, box in numbered_boxes()]
    for stem in game_stems():
        listed += [{"id": crop_id, "number": number, "game": stem, "source": "game", "from": path, "box": None}
                   for crop_id, number, path in game_looks(stem)]
    return listed


def counts_of(listed):
    """{"crops", "numbers" (how many different jersey numbers), "per_number": {number: crops}, "words"}."""
    per = {}
    for crop in listed:
        per[crop["number"]] = per.get(crop["number"], 0) + 1
    numbers = sum(1 for number in per if number != UNREADABLE)
    words = f"{len(listed):,} crop{'s' if len(listed) != 1 else ''} · {numbers} number{'s' if numbers != 1 else ''}"
    return {"crops": len(listed), "numbers": numbers, "per_number": dict(sorted(per.items())), "words": words}


def count():
    return counts_of(plan())


def write_crop(crop, target):
    import jersey_id
    picture = cv2.imread(str(crop["from"]))
    if picture is None:
        return False
    if crop["box"] is not None:
        x1, y1, x2, y2 = crop["box"]
        picture = picture[y1:y2, x1:x2]
        if not picture.size:
            return False
    small = jersey_id.square_crop(picture, config.JERSEY_CROP_SIZE)
    target.parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(target), small, [cv2.IMWRITE_JPEG_QUALITY, 92]))


def export():
    """Write data/jersey_crops/ again from scratch. Returns counts_of() the crops written."""
    folder = crops_dir()
    if not folder.parent.is_dir():
        raise Problem(f"Cannot reach the folder {folder.parent}. {config.SD_CARD_HELP.splitlines()[0]}")
    listed = plan()
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    written, seasons = [], {}
    with open(folder / CSV_NAME, "w", encoding="utf-8", newline="") as f:
        table = csv.writer(f)
        table.writerow(CSV_HEADER)
        for crop in listed:
            relative = Path(crop["number"]) / f"{crop['id']}.jpg"
            if not write_crop(crop, folder / relative):
                continue
            if crop["game"] not in seasons:
                seasons[crop["game"]] = season_of(crop["game"])
            table.writerow([relative.as_posix(), crop["number"], crop["game"], seasons[crop["game"]], crop["source"]])
            written.append(crop)
    return counts_of(written)


def zip_to(target):
    """Zip data/jersey_crops/ (and data/jersey_public/ under public/, when there are public crops) into target, the
    notebook's jersey_crops.zip. Returns the target."""
    import zipfile
    folder = crops_dir()
    if not (folder / CSV_NAME).is_file():
        raise Problem("Export the jersey crops first.")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(folder).as_posix())
        public = public_dir()
        if public.is_dir():
            for path in sorted(public.rglob("*")):
                if path.is_file():
                    archive.write(path, "public/" + path.relative_to(public).as_posix())
    part.replace(target)
    return target


# ---------------------------------------------------------------- public crops (item 11)

def our_classes():
    """The jersey numbers our own crops teach (the folders of the last export), else the roster's numbers."""
    folder = crops_dir()
    found = {path.name for path in folder.iterdir() if path.is_dir()} - {UNREADABLE} if folder.is_dir() else set()
    if found:
        return found
    import jersey_id
    return set(jersey_id.roster_numbers())


def class_of(label, ours):
    """Our class for one public label: a number of ours, "other number", "unreadable", or None (left out)."""
    text = str(label or "").strip().lower().replace("#", "")
    if text in UNREADABLE_LABELS:
        return UNREADABLE
    if text.isdigit() and len(text) <= 2:
        return text if text in ours else OTHER_NUMBER
    return None


def public_pictures(source):
    """[(picture path, label)] from an unzipped public export: a _classes.csv, else one folder per label."""
    source = Path(source)
    listed = []
    for table in sorted(source.rglob("_classes.csv")):
        with open(table, encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            header = [name.strip() for name in next(reader, [])]
            for row in reader:
                if not row:
                    continue
                labels = [header[i] for i, value in enumerate(row[1:], 1) if i < len(header) and value.strip() == "1"]
                if len(labels) == 1:                     # a picture with two labels is left out: which is it?
                    listed.append((table.parent / row[0].strip(), labels[0]))
    if listed:
        return listed
    for path in sorted(source.rglob("*")):
        if path.suffix.lower() in PICTURE_TYPES and path.is_file():
            listed.append((path, path.parent.name))
    return listed


def local_folder(text):
    """A folder the coach typed, as a Path here. On Windows it is used as typed (D:\\Downloads\\x); from Ubuntu
    (WSL) a Windows path becomes the Ubuntu one (/mnt/d/Downloads/x)."""
    import re
    text = str(text or "").strip().strip('"')
    if not config.ON_WINDOWS and re.match(r"^[A-Za-z]:[\\/]", text):
        text = f"/mnt/{text[0].lower()}/" + text[3:].replace("\\", "/")
    return Path(text)


def import_public(source, ours=None):
    """Write data/jersey_public/ again from a public export. Returns {"crops", "per_class", "left_out", "words"}."""
    import jersey_id
    source = Path(source)
    if not source.is_dir():
        raise Problem(f"Cannot find the folder {source}. Unzip the public dataset there first.")
    ours = set(ours) if ours is not None else our_classes()
    folder = public_dir()
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    per, left_out, written = {}, 0, 0
    with open(folder / PUBLIC_CSV, "w", encoding="utf-8", newline="") as f:
        table = csv.writer(f)
        table.writerow(["path", "class", "label"])
        for number, (path, label) in enumerate(public_pictures(source), 1):
            target_class = class_of(label, ours)
            picture = cv2.imread(str(path)) if target_class else None
            if picture is None:
                left_out += 1
                continue
            relative = Path(target_class) / f"public_{number}.jpg"
            (folder / relative).parent.mkdir(parents=True, exist_ok=True)
            small = jersey_id.square_crop(picture, config.JERSEY_CROP_SIZE)
            if not cv2.imwrite(str(folder / relative), small, [cv2.IMWRITE_JPEG_QUALITY, 92]):
                left_out += 1
                continue
            table.writerow([relative.as_posix(), target_class, label])
            per[target_class] = per.get(target_class, 0) + 1
            written += 1
    words = f"{written:,} public crop{'s' if written != 1 else ''} imported"
    if left_out:
        words += f", {left_out:,} left out (a label we could not map, or a picture that would not open)"
    return {"crops": written, "per_class": dict(sorted(per.items())), "left_out": left_out, "words": words}


def public_count():
    table = public_dir() / PUBLIC_CSV
    if not table.is_file():
        return 0
    with open(table, encoding="utf-8") as f:
        return max(0, sum(1 for _ in f) - 1)


def parse_args():
    parser = argparse.ArgumentParser(description="Export the jersey crops the jersey digits model learns from.")
    parser.add_argument("--count", action="store_true", help="only count them")
    parser.add_argument("--import-public", metavar="FOLDER", help="import an unzipped public jersey-number dataset")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.import_public:
        try:
            found = import_public(args.import_public)
        except Problem as problem:
            sys.exit(str(problem))
        print(found["words"])
        for name, how_many in found["per_class"].items():
            print(f"  {name:>12}  {how_many}")
        sys.exit(0)
    try:
        found = count() if args.count else export()
    except Problem as problem:
        sys.exit(str(problem))
    print(found["words"])
    for number, how_many in found["per_number"].items():
        print(f"  {number:>10}  {how_many}")
    if not args.count:
        print(f"Wrote {crops_dir()}")
