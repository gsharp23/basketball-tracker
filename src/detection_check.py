"""Check detections (pipeline step 4): the coach confirms the model's boxes on about 40 pictures of ONE game, and
the game gets a detection score from them.

The pictures are the training pictures of that game (training_data.py, data/_training): the Annotate editor already
shows them, label assist already puts the model's boxes on them (source "model", with a confidence), and the boxes
the coach confirms become training labels for the next detector, which is what they are for anyway. What this module
adds is a per-game record, data/<stem>/detection_check.json:

    {"stem", "target": 40, "started", "detector",
     "frames": [frame numbers in the check, time order],
     "model": {"<frame>": [the model's boxes on that picture as label assist left them, before the coach touched them]},
     "score": detection_score.score_frames(...) + {"scored", "detector", "confirmed"}   (once every picture is confirmed)}

Why a copy of the model's boxes: the editor saves the coach's answer over the picture's boxes, so the model's own
answer would be lost. It is copied when a picture joins the check (refresh), and again just before an answer is saved
(api_training's PUT calls before_answer), whichever comes first. A picture joins only while it is still unchecked
and carries model boxes, so the copy is always the model's untouched answer.

When every picture in the check is confirmed, the score is worked out and data/<stem>/detections_checked.json is
written: that is the file pipeline.py reads for step 4.

    status(stem)           the Game page's card: {"state": "none" | "picking" | "checking" | "done", "target",
                           "in_check", "confirmed", "needed", "score" (final or live), "editor_url", "job_running", ...}
    start(stem)            the button: takes more pictures of the game if it has too few (the existing pick_frames
                           job, with label assist), then refreshes; returns status()
    refresh(stem, labels)  add unchecked, model-boxed pictures to the check up to the target, copying their boxes
    before_answer(game, frame, record)   called with a picture's record just before the coach's answer is saved
    score(stem, labels)    the score over the confirmed pictures of the check (None when none is confirmed)
"""
import datetime
import json
from pathlib import Path

import config
import detection_score
import training_data as td

TARGET = 40
RECORD = "detection_check.json"
FLAG = "detections_checked.json"          # pipeline.DETECTIONS_FLAG


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def record_path(stem):
    return config.DATA_DIR / stem / RECORD


def read(stem):
    path = record_path(stem)
    try:
        with open(path, "r", encoding="utf-8") as f:
            record = json.load(f)
        return record if isinstance(record, dict) else None
    except (OSError, ValueError):
        return None


def write(stem, record):
    path = record_path(stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1)
    temp.replace(path)


def new_record(stem):
    return {"stem": stem, "target": TARGET, "started": now_text(), "detector": td.detector_name(), "frames": [], "model": {}}


def model_boxes(record):
    return [dict(box) for box in record.get("boxes", []) if box.get("source") == "model"]


def can_join(record):
    return record.get("status") == "unchecked" and bool(model_boxes(record))


def spread(items, count):
    """`count` items picked evenly over the list (all of them when there are not more)."""
    if len(items) <= count:
        return list(items)
    step = len(items) / count
    return [items[int(i * step)] for i in range(count)]


def refresh(stem, labels, check=None, save=True):
    """Fill the check up to its target with this game's unchecked pictures that carry the model's boxes."""
    check = check or read(stem)
    if check is None:
        return None
    room = check.get("target", TARGET) - len(check["frames"])
    if room > 0:
        taken = set(check["frames"])
        candidates = [r for r in td.records_of(labels, stem) if r["frame"] not in taken and can_join(r)]
        added = spread(candidates, room)
        for record in added:
            check["model"][str(record["frame"])] = model_boxes(record)
        if added:
            check["frames"] = sorted(taken | {r["frame"] for r in added})
            if save:
                write(stem, check)
    return check


def before_answer(game, frame, record):
    """The coach is about to answer this picture: if it belongs (or may still join) the game's check, keep the
    model's boxes first. Never raises: the answer must be saved whatever happens here."""
    try:
        check = read(game)
        if check is None or record is None:
            return
        key = str(int(frame))
        if key in check["model"]:
            return
        if int(frame) in check["frames"] or (len(check["frames"]) < check.get("target", TARGET) and can_join(record)):
            check["model"][key] = model_boxes(record)
            if int(frame) not in check["frames"]:
                check["frames"] = sorted(check["frames"] + [int(frame)])
            write(game, check)
    except (OSError, ValueError, KeyError, TypeError):
        pass


def truth_boxes(record):
    return [{key: box[key] for key in ("cls", "cx", "cy", "w", "h")} for box in record.get("boxes", [])]


def confirmed_frames(stem, labels, check):
    """[(frame, record)] of the check's pictures the coach has confirmed ("checked")."""
    out = []
    for frame in check["frames"]:
        record = labels["frames"].get(td.frame_key(stem, frame))
        if record and record.get("status") == "checked" and str(frame) in check["model"]:
            out.append((frame, record))
    return out


def score(stem, labels, check=None, classes=None):
    check = check or read(stem)
    if not check:
        return None
    pairs = [(check["model"][str(frame)], truth_boxes(record)) for frame, record in confirmed_frames(stem, labels, check)]
    if not pairs:
        return None
    classes = classes or td.load_project()["classes"]
    return detection_score.score_frames(pairs, classes)


def finish_if_done(stem, labels, check):
    """Every picture in a full check confirmed: keep the score and write the pipeline's flag. Returns the check."""
    confirmed = len(confirmed_frames(stem, labels, check))
    target = check.get("target", TARGET)
    if confirmed and confirmed >= min(target, len(check["frames"])) and len(check["frames"]) >= target:
        result = score(stem, labels, check)
        old = check.get("score") or {}
        if old.get("confirmed") != confirmed or old.get("map50") != result.get("map50"):
            check["score"] = dict(result, scored=now_text(), detector=check.get("detector"), confirmed=confirmed)
            write(stem, check)
            flag = config.DATA_DIR / stem / FLAG
            with open(flag, "w", encoding="utf-8") as f:
                json.dump({"checked": now_text(), "pictures": confirmed, "map50": result.get("map50"),
                           "detector": check.get("detector")}, f, indent=1)
    return check


def editor_url(stem):
    return f"annotate.html?game={stem}&check=1"


def status(stem, labels=None, job_running=False):
    check = read(stem)
    if check is None:
        return {"state": "none", "target": TARGET, "in_check": 0, "confirmed": 0, "needed": TARGET, "score": None,
                "editor_url": editor_url(stem), "job_running": job_running}
    labels = labels if labels is not None else td.load_labels()
    check = refresh(stem, labels, check)
    check = finish_if_done(stem, labels, check)
    confirmed = len(confirmed_frames(stem, labels, check))
    target = check.get("target", TARGET)
    if check.get("score") and confirmed >= target:
        state, shown, final = "done", check["score"], True
    else:
        state = "picking" if job_running and len(check["frames"]) < target else "checking"
        shown, final = score(stem, labels, check), False
    return {"state": state, "target": target, "in_check": len(check["frames"]), "confirmed": confirmed,
            "needed": max(0, target - confirmed), "score": shown, "final": final, "started": check.get("started"),
            "detector": check.get("detector"), "editor_url": editor_url(stem), "job_running": job_running,
            "frames": check["frames"]}


def pictures_needed(stem, labels, check):
    """How many pictures the game should have in total so the check can fill up (for pick_frames --frames)."""
    records = td.records_of(labels, stem)
    taken = set(check["frames"])
    free = sum(1 for r in records if r["frame"] not in taken and can_join(r))
    short = check.get("target", TARGET) - len(check["frames"]) - free
    return len(records) + short if short > 0 else 0
