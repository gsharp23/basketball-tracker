"""Step 5, Reviewed: the Camera screen's review state of one game, kept in data/<stem>/review.json.

    {"accepted": [shot ids the coach accepted on Camera], "updated": "...",
     "suggestions": {"shot:3": {"action": "accepted" | "rejected", "at": "...", "shot_id": 12, ...}}}

"suggestions" is what the coach did with each of the models' suggestions (suggestions.py: the shots the ball track
proposes and, later, the made/miss calls and the turnovers and assists from tracking). A rejected one stays here, so
it is never suggested again and the misses of a model can be counted.

A shot the coach tagged himself (source "coach", on the Tag screen) counts as accepted: he made it. A shot from
anywhere else (the model's suggestions, once the shot proposer is wired in) waits in the queue until accepted,
fixed (Fix opens the Tag screen, which saves it as the coach's) or rejected (deleted, with the Tag screen's undo).
When the queue is empty the coach marks the game reviewed: data/<stem>/review_done.json, the file pipeline.py
reads for step 5. Marking it again is allowed; un-marking deletes the file.

    state(stem, shots)          {"accepted": [...], "pending": [...ids], "done": bool, "done_at", "counts": {...},
                                 "suggestions": [the models' suggestions still waiting, least sure first]}
    accept(stem, shot_id)       / unaccept(stem, shot_id)
    set_done(stem, done, shots) raises Problem while shots are pending
"""
import datetime
import json

import config

RECORD = "review.json"
DONE = "review_done.json"            # pipeline.REVIEW_FLAG


class Problem(Exception):
    """Something the coach can put right; the text says what."""


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def folder(stem):
    return config.DATA_DIR / stem


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=1)
    temp.replace(path)


def load(stem):
    record = read_json(folder(stem) / RECORD, {})
    accepted = record.get("accepted") if isinstance(record.get("accepted"), list) else []
    done = record.get("suggestions") if isinstance(record.get("suggestions"), dict) else {}
    return {"accepted": sorted({int(i) for i in accepted if str(i).lstrip("-").isdigit()}), "updated": record.get("updated"),
            "suggestions": done}


def save(stem, record):
    write_json(folder(stem) / RECORD, {"accepted": sorted(record["accepted"]), "updated": now_text(),
                                       "suggestions": record.get("suggestions") or {}})


def is_accepted(shot, accepted):
    return shot.get("source", "coach") == "coach" or int(shot["id"]) in accepted


def state(stem, shots):
    import suggestions              # here, not at the top: suggestions.py uses this file
    record = load(stem)
    pending = [shot["id"] for shot in shots if not is_accepted(shot, record["accepted"])]
    waiting = suggestions.waiting(stem, record["suggestions"])
    flag = folder(stem) / DONE
    done = read_json(flag, {}) if flag.is_file() else None
    made = sum(1 for shot in shots if shot.get("made"))
    return {"accepted": [shot["id"] for shot in shots if is_accepted(shot, record["accepted"])], "pending": pending,
            "done": done is not None, "done_at": done.get("reviewed") if done else None,
            "counts": {"shots": len(shots), "made": made, "missed": len(shots) - made, "pending": len(pending),
                       "suggestions": len(waiting),
                       "suggestions_accepted": sum(1 for d in record["suggestions"].values() if d.get("action") == "accepted"),
                       "suggestions_rejected": sum(1 for d in record["suggestions"].values() if d.get("action") == "rejected")},
            "suggestions": waiting}


def accept(stem, shot_id, on=True):
    record = load(stem)
    ids = set(record["accepted"])
    if on:
        ids.add(int(shot_id))
    else:
        ids.discard(int(shot_id))
    record["accepted"] = sorted(ids)
    save(stem, record)
    return sorted(ids)


def set_done(stem, done, shots):
    path = folder(stem) / DONE
    if not done:
        if path.exists():
            path.unlink()
        return state(stem, shots)
    current = state(stem, shots)
    if current["pending"]:
        count = len(current["pending"])
        raise Problem(f"{count} shot{'s are' if count != 1 else ' is'} still waiting: accept, fix or reject {'them' if count != 1 else 'it'} first.")
    if current["suggestions"]:
        count = len(current["suggestions"])
        raise Problem(f"{count} suggestion{'s are' if count != 1 else ' is'} still waiting: accept or reject "
                      f"{'them' if count != 1 else 'it'} first (Reject the rest clears them all).")
    write_json(path, {"reviewed": now_text(), "shots": current["counts"]["shots"], "made": current["counts"]["made"]})
    return state(stem, shots)
