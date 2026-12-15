"""Learn from the coach's marks: the training step for shots and events (Model Training > Learn from your marks).

The detector learns from confirmed boxes. This step is for everything else the coach marks: shots (when, made or
missed, 2 or 3, who) and steals, turnovers, assists and rebounds. It reads them from every game and:

  1. Collects them as LABELS, one line per mark, in data/_training/event_labels.jsonl:
         {"stem", "video", "source" ("footage" | "tags"), "kind", "time_s", "frame", "period", "team" ("us" | "them"),
          "number", "made", "worth", "spot"}
     Game Footage marks (footage.py) are used for a game that has them; otherwise the shots tagged one by one on
     Tags / Shot Review by the coach (shots.json, "source": "coach"). This file is what a shot / event model trained
     on Colab reads; nothing on Colab reads it yet (see LEFT below).
  2. Checks the ball track's own shot finder against the labels, game by game (shot_proposals.json from Colab):
     how many marked shots it found within SAME_SHOT_SECONDS, how many it proposed that nobody marked, and how often
     its made / missed call agrees with the coach.
  3. LEARNS the one setting this can tune today: the lowest proposal confidence worth showing. Every confidence
     the proposals have is tried as the cut-off and the one with the best F1 (found shots against wrong ones) on
     all the marked games is kept. Shot Review then leaves out the proposals under it (suggestions.py), so the
     queue holds fewer wrong shots. It is only used once at least MIN_SHOTS marked shots back it.

    learn(say=print)   do all three; writes data/_training/tag_learning.json and returns it
    last()             the last result, or None
    min_confidence()   the learned cut-off, or None (not learned, or too few shots)

LEFT (the bigger step, not built yet): training a shot / event model on Colab from event_labels.jsonl and the
tracks (who had the ball, the ball's path), so that shooter, made/missed and steals improve, not only which shots
are shown. The labels and the score card here are what it needs to start, and what it will be measured against.
"""
import datetime
import json

import config
import dash_common
import footage
import library

SAME_SHOT_SECONDS = 1.5          # a proposal this close to a marked shot is that shot (suggestions.SAME_SHOT_SECONDS)
MIN_SHOTS = 30                   # the cut-off is only used when this many marked shots stand behind it
RESULT = "tag_learning.json"
LABELS = "event_labels.jsonl"


def training_dir():
    return config.DATA_DIR / "_training"


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read(path, default):
    try:
        value = config.load_json(path)
    except (OSError, ValueError, SystemExit):
        return default
    return value if isinstance(value, type(default)) else default


def labels_of(stem, video):
    """The coach's labels for one game: Game Footage marks, else the coach's own tagged shots. (labels, source)."""
    marks = footage.load(stem)["marks"]
    if marks:
        # The frame of the game video the mark is at, when Colab told the video's frames a second (so a model
        # trained on these labels can find the moment); None for a game Colab has not looked at.
        fps = read(config.DATA_DIR / stem / "shot_proposals.json", {}).get("fps")
        return [dict(mark, stem=stem, video=video, source="footage",
                     frame=int(round(mark["time_s"] * fps)) if isinstance(fps, (int, float)) and fps > 0 else None)
                for mark in marks], "footage"
    data = read(config.DATA_DIR / stem / "shots.json", {})
    who = None
    found = []
    for shot in data.get("shots") or []:
        if not isinstance(shot, dict) or shot.get("source") == "model":
            continue
        if who is None:
            try:
                who = library.sides(stem)
            except Exception:                      # a game whose teams cannot be read: its sides stay unknown
                who = {"our_team": None}
        found.append({"stem": stem, "video": video, "source": "tags", "kind": "shot", "time_s": shot.get("time_s"),
                      "frame": shot.get("frame"), "period": str(shot.get("period") or "1"),
                      "team": "us" if shot.get("team") == who.get("our_team") else "them", "number": str(shot.get("number") or ""),
                      "made": bool(shot.get("made")), "worth": shot.get("worth") or 2, "spot": None})
    return found, "tags" if found else ""


def proposals_of(stem):
    """The ball track's shot proposals: [{"time_s", "confidence", "made"}] (empty when Colab has not proposed any)."""
    found = read(config.DATA_DIR / stem / "shot_proposals.json", {})
    fps = found.get("fps") or 30
    return [{"time_s": round(row["frame"] / fps, 2), "confidence": float(row.get("confidence") or 0), "made": row.get("made")}
            for row in found.get("proposals") or [] if isinstance(row, dict) and isinstance(row.get("frame"), (int, float))]


def match(shots, proposals, cut=0.0):
    """Pair each marked shot with the nearest unused proposal within SAME_SHOT_SECONDS (a Game Footage mark: within
    footage.same_shot's window, since the key is pressed a moment after the shot); proposals under `cut` are left
    out. Returns (pairs [(shot, proposal)], unmatched shots, unmatched proposals)."""
    kept = sorted([p for p in proposals if p["confidence"] >= cut], key=lambda p: p["time_s"])
    used, pairs, missed = set(), [], []
    for shot in sorted(shots, key=lambda s: s["time_s"] or 0):
        best = None
        for index, proposal in enumerate(kept):
            if index in used:
                continue
            gap = abs(proposal["time_s"] - (shot["time_s"] or 0))
            # A Game Footage mark is made a moment after the shot (the key press): footage.same_shot allows for it.
            near = footage.same_shot(shot["time_s"], proposal["time_s"]) if shot.get("source") == "footage" else gap <= SAME_SHOT_SECONDS
            if near and (best is None or gap < best[0]):
                best = (gap, index)
        if best is None:
            missed.append(shot)
        else:
            used.add(best[1])
            pairs.append((shot, kept[best[1]]))
    extra = [proposal for index, proposal in enumerate(kept) if index not in used]
    return pairs, missed, extra


def score(games, cut):
    """Found, missed and extra shots over the games at one cut-off, with precision, recall and F1."""
    found = missed = extra = agree = called = 0
    for game in games:
        pairs, lost, more = match(game["shots"], game["proposals"], cut)
        found += len(pairs)
        missed += len(lost)
        extra += len(more)
        for shot, proposal in pairs:
            if proposal["made"] is not None:
                called += 1
                agree += 1 if bool(proposal["made"]) == bool(shot["made"]) else 0
    precision = found / (found + extra) if found + extra else None
    recall = found / (found + missed) if found + missed else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
    return {"cut": round(cut, 3), "found": found, "missed": missed, "extra": extra, "precision": precision, "recall": recall,
            "f1": round(f1, 3), "made_agree": agree, "made_called": called}


def learn(say=print):
    """Collect the labels, check the shot finder, learn the cut-off. Writes and returns the result."""
    games, labels = [], []
    # Every video in the videos folder, then every game whose video has left this computer (archived, or a training
    # video that was cleaned up): its marks are still here, and they keep counting as labels.
    wanted = [(path.stem, dash_common.clip_name(path)) for path in dash_common.video_files()]
    here = {stem for stem, _ in wanted}
    wanted += [(stem, marker.get("video") or f"clips/{stem}.mp4") for stem, marker in sorted(dash_common.archived_games().items())
               if stem not in here]
    for stem, video in wanted:
        rows, source = labels_of(stem, video)
        if not rows:
            continue
        labels.extend(rows)
        shots = [row for row in rows if row["kind"] == "shot" and row["worth"] != 1 and row["time_s"] is not None]
        proposals = proposals_of(stem)
        games.append({"stem": stem, "source": source, "marks": len(rows), "shots": shots, "proposals": proposals})
    folder = training_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / LABELS, "w", encoding="utf-8") as out:
        for row in labels:
            out.write(json.dumps({key: row.get(key) for key in ("stem", "video", "source", "kind", "time_s", "frame", "period",
                                                                "team", "number", "made", "worth", "spot")}) + "\n")
    checked = [game for game in games if game["proposals"]]
    before = score(checked, 0.0)
    cuts = sorted({0.0} | {p["confidence"] for game in checked for p in game["proposals"]})
    best = max((score(checked, cut) for cut in cuts), key=lambda row: (row["f1"], -row["cut"])) if checked else before
    marked_shots = sum(len(game["shots"]) for game in checked)
    result = {"learned": now_text(), "labels": len(labels), "label_file": f"_training/{LABELS}",
              "kinds": {kind: sum(1 for row in labels if row["kind"] == kind) for kind in footage.KINDS},
              "games": [{"stem": game["stem"], "source": game["source"], "marks": game["marks"], "shots": len(game["shots"]),
                         "proposals": len(game["proposals"]),
                         "before": score([game], 0.0) if game["proposals"] else None,
                         "after": score([game], best["cut"]) if game["proposals"] else None} for game in games],
              "before": before, "after": best, "marked_shots": marked_shots,
              "min_confidence": best["cut"] if checked and marked_shots >= MIN_SHOTS and best["cut"] > 0 else None,
              "enough": marked_shots >= MIN_SHOTS, "min_shots": MIN_SHOTS}
    config.save_json(folder / RESULT, result)
    say(f"{len(labels)} labels from {len(games)} games; {marked_shots} marked shots checked against the shot finder.")
    return result


def last():
    found = read(training_dir() / RESULT, {})
    return found or None


def min_confidence():
    found = last()
    value = found.get("min_confidence") if found else None
    return float(value) if isinstance(value, (int, float)) else None


if __name__ == "__main__":
    learn()
