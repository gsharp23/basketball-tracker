"""Made or missed, called from the ball track (item 9). Every call is a SUGGESTION: the Camera review queue shows it
next to the shot, and the coach's accept or fix is the truth.

Works on ball.json (ball_stage.py) and the hoop boxes (the detector's Hoop boxes in tracks.json, else the hoops the
coach marked in hoops.json). All frames are frames of the game video.

    The RIM ZONE is the hoop box widened by 30% (15% more on each side, above and below). The RIM LINE is where the
    rim is in the box (ball_stage.RIM_DOWN_SHARE of the way down), and the RIM WIDTH the box's own left to right.

    A SHOT ATTEMPT is an arc: the ball rises, then falls, and enters the rim zone on the way down (attempts()).

    The call, from the entry on (judge()):
        made     the ball is above the rim line and inside the rim width on one frame, and below the rim line and
                 still inside the rim width within the next MADE_WITHIN_FRAMES (15) frames
        missed   it leaves the rim zone sideways, or bounces up again (back above the zone, or up by more than a
                 ball's height after it had started down through the rim)
        unsure   the ball is lost inside the zone (hidden by the net or a hand): no detected position for more than
                 LOST_FRAMES frames, or the track ends there
    Only DETECTED positions decide: a position the ball stage filled in is a guess, and a guess inside the net is
    exactly where a made shot and a miss look alike.

    For an unsure call, a small picture classifier "ball in net / not" (models/net_vN.pt, trained by
    colab/train_net_classifier.ipynb, yolov8n-cls) looks at a 96 x 96 crop of the rim on the 10 frames after the
    entry and makes the call instead (NetReader, apply_net_model). Without that model the call stays unsure and the
    coach presses Made or Missed.

What the coach did with each call is kept (review.json "model_said" next to the shot's "made"; a coach's own tag
next to the proposal it covers), so agreement() can say "made/miss agreement 84% on 120 reviewed shots"
(the status page, data/_training/status.md).

    python src/shot_outcome.py --export-net-crops     the rim crops of the reviewed shots, for the net classifier
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

import config

WIDEN = 0.30
MADE_WITHIN_FRAMES = 15
LOST_FRAMES = 12              # ball_stage.MAX_GAP_FRAMES: a longer gap with no detection inside the zone is "lost"
LOOK_FRAMES = 90              # an entry is followed this long at most
ARC_FRAMES = 60               # the top of the arc is looked for this far before the entry
ARC_RISE_SHARE = 0.5          # the ball must have risen at least this many rim widths before it fell into the zone
NET_FRAMES = 10
NET_CROP = 96
NET_MODEL_PREFIX = "net_v"
NET_MADE_CLASS = "in_net"
CONFIDENCE = {"made": 0.85, "missed": 0.75, "unsure": 0.3}


# ---------------------------------------------------------------- the geometry

def rim_zone(box, widen=WIDEN):
    """The rim zone [x1, y1, x2, y2] of a hoop box: the box widened by `widen` in both directions."""
    x1, y1, x2, y2 = box
    dx, dy = (x2 - x1) * widen / 2, (y2 - y1) * widen / 2
    return [x1 - dx, y1 - dy, x2 + dx, y2 + dy]


def rim_line(box):
    import ball_stage
    return box[1] + ball_stage.RIM_DOWN_SHARE * (box[3] - box[1])


def inside(point, box):
    return box[0] <= point["x"] <= box[2] and box[1] <= point["y"] <= box[3]


def detected(points):
    return [point for point in points if point.get("source", "detected") == "detected"]


# ---------------------------------------------------------------- attempts and calls

def attempts(points, hoops_at):
    """Shot attempts in ball.json's points: [{"frame" (entry), "hoop", "box", "peak_frame"}].

    hoops_at: frame -> {"left": hoop box, "right": hoop box} (ball_stage.hoops_by_frame(..., raw=True)).
    An attempt is a detected point inside a rim zone, coming down, with the point before outside it, after the
    ball rose by at least ARC_RISE_SHARE rim widths within the ARC_FRAMES before.
    """
    seen = detected(points)
    found, last = [], {}
    for index in range(1, len(seen)):
        point, before = seen[index], seen[index - 1]
        for end, box in (hoops_at(point["frame"]) or {}).items():
            zone = rim_zone(box)
            if not inside(point, zone) or inside(before, zone) or before["y"] >= point["y"]:
                continue
            if end in last and point["frame"] - last[end] < ARC_FRAMES:
                continue
            arc = [p for p in seen[:index + 1] if point["frame"] - p["frame"] <= ARC_FRAMES]
            peak = min(arc, key=lambda p: p["y"])
            low_before = max((p["y"] for p in arc if p["frame"] < peak["frame"]), default=peak["y"])
            if low_before - peak["y"] < ARC_RISE_SHARE * (box[2] - box[0]) or peak["y"] >= zone[1]:
                continue                    # no rise to a top above the zone: a pass or a dribble near the hoop
            found.append({"frame": point["frame"], "hoop": end, "box": list(box), "peak_frame": peak["frame"]})
            last[end] = point["frame"]
    return found


def judge(points, box, entry_frame):
    """The call on one attempt: {"call": "made" | "missed" | "unsure", "confidence", "why"}.

    points: ball.json's points; box: the hoop box [x1, y1, x2, y2]; entry_frame: when the ball entered the zone
    (the proposal's through_frame).
    """
    zone, line = rim_zone(box), rim_line(box)
    seen = [p for p in detected(points) if entry_frame - LOST_FRAMES <= p["frame"] <= entry_frame + LOOK_FRAMES]
    after = [p for p in seen if p["frame"] >= entry_frame]
    if not after:
        return {"call": "unsure", "confidence": CONFIDENCE["unsure"], "why": "the ball was not seen in the rim zone"}
    above = None             # the last frame the ball was above the rim line and inside the rim width
    lowest = None            # the lowest the ball got after starting down through the rim
    previous = None
    for point in [p for p in seen if p["frame"] < entry_frame][-1:] + after:
        if previous is not None and inside(previous, zone) and point["frame"] - previous["frame"] > LOST_FRAMES:
            return {"call": "unsure", "confidence": CONFIDENCE["unsure"], "why": "lost inside the rim zone"}
        within = box[0] <= point["x"] <= box[2]
        if within and point["y"] < line:
            above = point["frame"]
        if within and point["y"] > line and above is not None and point["frame"] - above <= MADE_WITHIN_FRAMES:
            return {"call": "made", "confidence": CONFIDENCE["made"], "why": "down through the rim"}
        if point["frame"] >= entry_frame:
            if point["y"] < zone[1]:
                return {"call": "missed", "confidence": CONFIDENCE["missed"], "why": "bounced up out of the zone"}
            if point["x"] < zone[0] or point["x"] > zone[2]:
                return {"call": "missed", "confidence": CONFIDENCE["missed"], "why": "out of the zone sideways"}
            if point["y"] > zone[3]:
                return {"call": "missed", "confidence": CONFIDENCE["missed"], "why": "fell past the rim"}
            if lowest is not None and lowest - point["y"] > (box[2] - box[0]) * 0.5:
                return {"call": "missed", "confidence": CONFIDENCE["missed"], "why": "bounced up off the rim"}
            if point["y"] > line:
                lowest = point["y"] if lowest is None else max(lowest, point["y"])
        previous = point
    return {"call": "unsure", "confidence": CONFIDENCE["unsure"], "why": "lost inside the rim zone"}


def made_of(call):
    return {"made": True, "missed": False}.get(call)


def call_proposals(ball, proposals, hoops_at):
    """Put the rim rule's call on each proposal (in place): "made", "call", "call_confidence", "called_by", "why".
    The proposal's own confidence (how much of its approach was seen) becomes the lower of the two."""
    points = ball.get("frames") or []
    for proposal in proposals:
        box = (hoops_at(proposal["through_frame"]) or {}).get(proposal.get("hoop"))
        if box is None:
            found = {"call": "unsure", "confidence": CONFIDENCE["unsure"], "why": "no hoop box here"}
        else:
            found = judge(points, box, proposal["through_frame"])
        proposal.update(call=found["call"], made=made_of(found["call"]), call_confidence=found["confidence"],
                        called_by="rim rule", why=found["why"])
        proposal["confidence"] = round(min(proposal.get("confidence", 1), found["confidence"]), 2)
    return proposals


# ---------------------------------------------------------------- the net classifier, for unsure calls

def net_model_path():
    found = config.numbered_models(NET_MODEL_PREFIX)
    return found[-1][1] if found else None


def rim_crop(picture, box, size=NET_CROP):
    """A square crop around the rim (the hoop box, a little bigger), resized to size x size."""
    import cv2
    x1, y1, x2, y2 = box
    side = max(x2 - x1, y2 - y1) * 1.5
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    height, width = picture.shape[:2]
    left, top = int(max(cx - side / 2, 0)), int(max(cy - side / 2, 0))
    right, bottom = int(min(cx + side / 2, width)), int(min(cy + side / 2, height))
    crop = picture[top:bottom, left:right]
    if not crop.size:
        return None
    return cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)


class NetReader:
    """models/net_vN.pt: the probability that a rim crop shows the ball in the net."""

    def __init__(self, path):
        from ultralytics import YOLO
        self.path = Path(path)
        self.model = YOLO(str(path), task="classify")
        names = {int(k): str(v) for k, v in self.model.names.items()}
        self.made_index = next((k for k, v in names.items() if v == NET_MADE_CLASS), 0)

    def in_net(self, crops):
        results = self.model([crop for crop in crops], imgsz=NET_CROP, verbose=False, device=config.device())
        values = [float(result.probs.data[self.made_index]) for result in results]
        return sum(values) / len(values) if values else None


def crops_after(video, box, entry_frame, frames=NET_FRAMES):
    """The rim crops of the `frames` video frames after the entry."""
    import cv2
    capture = cv2.VideoCapture(str(config.video_path(video)), cv2.CAP_FFMPEG)
    capture.set(cv2.CAP_PROP_POS_FRAMES, entry_frame)
    crops = []
    for _ in range(frames):
        ok, picture = capture.read()
        if not ok:
            break
        crop = rim_crop(picture, box)
        if crop is not None:
            crops.append(crop)
    capture.release()
    return crops


def apply_net_model(video, proposals, hoops_at, reader=None, crops_of=crops_after):
    """Let the net classifier call the unsure proposals (in place), when models/net_vN.pt exists. Returns how many
    it called."""
    unsure = [p for p in proposals if p.get("call") == "unsure"]
    if not unsure:
        return 0
    if reader is None:
        path = net_model_path()
        if path is None:
            return 0
        reader = NetReader(path)
    called = 0
    for proposal in unsure:
        box = (hoops_at(proposal["through_frame"]) or {}).get(proposal.get("hoop"))
        if box is None:
            continue
        crops = crops_of(video, box, proposal["through_frame"])
        chance = reader.in_net(crops) if crops else None
        if chance is None:
            continue
        call = "made" if chance >= 0.5 else "missed"
        sure = round(chance if call == "made" else 1 - chance, 2)
        proposal.update(call=call, made=made_of(call), call_confidence=sure, called_by="net model",
                        why=f"the net classifier is {round(100 * sure)}% sure")
        proposal["confidence"] = sure
        called += 1
    return called


# ---------------------------------------------------------------- how often the coach agreed

def marked_made(stem):
    """[(time_s, made)] of the field goals the coach marked on Game Footage (footage.py), or None for a game that
    was not marked there (a game from before, whose shots were tagged one by one: shots.json)."""
    import footage
    if not footage.has_marks(stem):
        return None
    return [(mark["time_s"], bool(mark["made"])) for mark in footage.shot_marks(stem) if mark["worth"] != 1]


def settled_by_marks(stem, proposals, fps, marked):
    """[(proposal, made)]: each proposal a marked shot covers (footage.same_shot: the key press comes a moment after
    the ball leaves the hand), and what the coach marked (made or missed). A mark settles one proposal, the nearest."""
    import footage
    settled, used = [], set()
    for time_s, made in sorted(marked):
        near = [p for p in proposals if p["id"] not in used and footage.same_shot(time_s, p["frame"] / fps)]
        if near:
            best = min(near, key=lambda p: abs(p["frame"] / fps - time_s))
            used.add(best["id"])
            settled.append((best, made))
    return settled


def agreement_of(stem):
    """{"reviewed", "agree"} for one game. A game marked on Game Footage: every proposal with a call that a marked
    shot covers, the proposal's call against the mark. A game from before: accepted shot suggestions with a call
    (review.json "model_said" against the shot as saved), and the coach's own tags that cover a proposal with a
    call (the proposal's call against the tag)."""
    import review
    import suggestions
    reviewed = agree = 0
    marked = marked_made(stem)
    if marked is not None:
        found = suggestions.read(config.DATA_DIR / stem / "shot_proposals.json", {})
        called = [p for p in found.get("proposals") or [] if p.get("made") is not None]
        for proposal, made in settled_by_marks(stem, called, found.get("fps") or 30, marked):
            reviewed += 1
            agree += bool(proposal["made"]) == made
        return {"reviewed": reviewed, "agree": agree}
    shots = suggestions.read(config.DATA_DIR / stem / "shots.json", {}).get("shots") or []
    made_now = {shot.get("id"): shot.get("made") for shot in shots}
    for key, entry in (review.load(stem).get("suggestions") or {}).items():
        if entry.get("action") != "accepted" or entry.get("model_said") is None:
            continue
        coach = made_now.get(entry.get("shot_id"), entry.get("made"))
        reviewed += 1
        agree += coach == entry["model_said"]
    tagged = [shot for shot in shots if shot.get("source", "coach") == "coach"]
    for proposal in suggestions.shot_suggestions(stem):
        if proposal.get("made") is None:
            continue
        near = [shot for shot in tagged if abs(shot.get("time_s", 0) - proposal["time_s"]) <= suggestions.SAME_SHOT_SECONDS]
        if near:
            reviewed += 1
            agree += near[0].get("made") == proposal["made"]
    return {"reviewed": reviewed, "agree": agree}


def agreement(stems):
    """{"reviewed", "agree", "share", "words"} over several games."""
    reviewed = agree = 0
    for stem in stems:
        found = agreement_of(stem)
        reviewed += found["reviewed"]
        agree += found["agree"]
    share = round(100 * agree / reviewed) if reviewed else None
    words = (f"made/miss agreement {share}% on {reviewed} reviewed shot{'s' if reviewed != 1 else ''}" if reviewed
             else "made/miss agreement: no reviewed shots yet")
    return {"reviewed": reviewed, "agree": agree, "share": share, "words": words}


# ---------------------------------------------------------------- crops of our own shots, for the net classifier

MIN_OWN_SHOTS = 200


def reviewed_shots(stem):
    """[(proposal, made)] of one game: proposals whose made/miss the coach settled. A game marked on Game Footage:
    the proposals a marked shot covers, with the mark's made or missed. A game from before: the proposals accepted
    on Shot Review, or tagged by hand."""
    import review
    import suggestions
    found = suggestions.read(config.DATA_DIR / stem / "shot_proposals.json", {}).get("proposals") or []
    marked = marked_made(stem)
    if marked is not None:
        fps = suggestions.read(config.DATA_DIR / stem / "shot_proposals.json", {}).get("fps") or 30
        return settled_by_marks(stem, found, fps, marked)
    by_key = {suggestions.key_of("shot", p["id"]): p for p in found}
    shots = suggestions.read(config.DATA_DIR / stem / "shots.json", {}).get("shots") or []
    made_now = {shot.get("id"): shot.get("made") for shot in shots}
    settled = []
    for key, entry in (review.load(stem).get("suggestions") or {}).items():
        if entry.get("action") == "accepted" and key in by_key:
            settled.append((by_key[key], bool(made_now.get(entry.get("shot_id"), entry.get("made")))))
    fps = suggestions.read(config.DATA_DIR / stem / "shot_proposals.json", {}).get("fps") or 30
    tagged = [shot for shot in shots if shot.get("source", "coach") == "coach"]
    for proposal in found:
        near = [shot for shot in tagged if abs(shot.get("time_s", 0) - proposal["frame"] / fps) <= suggestions.SAME_SHOT_SECONDS]
        if near:
            settled.append((proposal, bool(near[0].get("made"))))
    return settled


def export_net_crops(stems, target=None):
    """Write data/net_crops/<in_net|not_in_net>/<game>_<frame>.jpg for every reviewed shot (the 10 crops after
    each entry; a made shot's crops are in_net, a miss's not_in_net). Returns {"shots", "crops", "words"}."""
    import cv2
    import ball_stage
    target = Path(target) if target else config.DATA_DIR / "net_crops"
    if target.exists():
        shutil.rmtree(target)
    shots = crops_written = 0
    rows = []
    for stem in stems:
        settled = reviewed_shots(stem)
        if not settled:
            continue
        video = f"clips/{stem}.mp4"
        tracks = suggestions_tracks(stem)
        hoops_at = ball_stage.hoops_by_frame(tracks, marked=ball_stage.marked_hoops(video), raw=True)
        for proposal, made in settled:
            box = (hoops_at(proposal["through_frame"]) or {}).get(proposal.get("hoop"))
            if box is None:
                continue
            label = NET_MADE_CLASS if made else "not_in_net"
            crops = crops_after(video, box, proposal["through_frame"])
            for number, crop in enumerate(crops):
                path = target / label / f"{stem}_{proposal['through_frame']:07d}_{number}.jpg"
                path.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(path), crop)
                rows.append([path.relative_to(target).as_posix(), label, stem])
                crops_written += 1
            shots += 1
    if rows:
        with open(target / "crops.csv", "w", encoding="utf-8", newline="") as f:
            table = csv.writer(f)
            table.writerow(["path", "label", "game"])
            table.writerows(rows)
    note = "" if shots >= MIN_OWN_SHOTS else f" (the notebook mixes them in from {MIN_OWN_SHOTS} shots on)"
    return {"shots": shots, "crops": crops_written, "words": f"{shots} reviewed shots, {crops_written} crops{note}"}


def suggestions_tracks(stem):
    import suggestions
    return suggestions.read(config.DATA_DIR / stem / "tracks.json", {})


def parse_args():
    parser = argparse.ArgumentParser(description="Made or missed from the ball track.")
    parser.add_argument("--export-net-crops", action="store_true", help="the rim crops of the reviewed shots")
    parser.add_argument("--agreement", action="store_true", help="how often the coach agreed with the calls")
    return parser.parse_args()


def game_stems():
    return sorted(path.parent.name for path in config.DATA_DIR.glob("*/shot_proposals.json"))


if __name__ == "__main__":
    args = parse_args()
    if args.export_net_crops:
        print(export_net_crops(game_stems())["words"])
    elif args.agreement:
        print(agreement(game_stems())["words"])
    else:
        sys.exit("Say --export-net-crops or --agreement.")
