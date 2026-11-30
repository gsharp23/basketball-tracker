"""The "ball" stage of the pipeline: the ball's path from the detector's ball boxes, and the shots it suggests.

    python src/ball_stage.py --video clips/test.mp4

Runs after detect and before court (main.py), on tracks.json alone, so it needs no court marking and takes
seconds, not hours. What it does (docs/ball_detection_plan.md, section 3c):

    1. Takes every ball box in tracks.json (ball_track.detections_from_tracks), links them by how they move, throws
       out the ones that do not move like a ball (an elbow seen once), fills gaps of up to MAX_GAP_FRAMES frames and
       smooths the path (ball_track.fill_track, on the frames that were looked at).
    2. Writes data/<video>/ball.json: one point per looked-at frame where the ball is known,
           {"frame", "x", "y", "source": "detected" | "filled"}
       plus a summary: the share of looked-at frames with the ball, detected and filled.
    3. Reads the hoops off the same tracks.json (the detector's Hoop boxes, the left and the right one by where they
       are in the picture) and proposes the shots: every time the ball comes down into a hoop from above
       (ball_track.propose_shots). Writes data/<video>/shot_proposals.json:
           {"proposals": [{"id", "frame", "through_frame", "hoop", "made", "x", "y", "confidence"}]}
       "hoop" is the nearest hoop ("left" or "right"). "made" (True, False or None), "call" (made, missed or
       unsure), "call_confidence", "called_by" and "why" are shot_outcome.py's call on it: the rim rule, and for an
       unsure one the net classifier when models/net_vN.pt exists.

A shot proposal is a SUGGESTION. The Camera screen's review queue lists it with its confidence; the coach accepts
it (it becomes a shot), fixes it, or rejects it (kept, so it is never suggested again and can be counted). Nothing
here is a fact until the coach says so.

When the detector boxes no ball at all (an old model), both files are still written, empty, so the later stages and
the Game page can say so.
"""
import argparse
import bisect

import ball_track
import config

# Gaps between ball detections are filled up to this many frames of the game video (0.4 s at 30 frames a second).
MAX_GAP_FRAMES = 12
# A hoop box is kept for this many frames after the detector last saw it (the camera pans; the hoop is often
# hidden for a moment behind a player or out of the top of the picture).
HOOP_CARRY_FRAMES = 90
# The rim is this far down the detector's Hoop box (the box takes in the rim and the net; the rim is at its top).
RIM_DOWN_SHARE = 0.15


def parse_args():
    parser = argparse.ArgumentParser(description="The ball's path and the shots it suggests, from tracks.json.")
    parser.add_argument("--video", default=config.DEFAULT_VIDEO, help="video file (default clips/test.mp4)")
    return parser.parse_args()


# ---------------------------------------------------------------- the ball

def ball_points(tracks, max_gap=MAX_GAP_FRAMES):
    """The ball's path as ball.json lists it: [{"frame", "x", "y", "source"}], on the looked-at frames."""
    stride = int(tracks.get("stride") or config.FRAME_STRIDE)
    track = ball_track.fill_track(ball_track.detections_from_tracks(tracks), max_gap=max_gap, step=stride)
    return [{"frame": point["frame"], "x": point["x"], "y": point["y"],
             "source": "detected" if point["seen"] else "filled"} for point in track], track


def summary_of(points, looked):
    """{"looked", "detected", "filled", "seen_pct", "detected_pct", "filled_pct"}: shares of the looked-at frames."""
    detected = sum(1 for point in points if point["source"] == "detected")
    filled = len(points) - detected
    share = (lambda count: round(100 * count / looked) if looked else 0)
    return {"looked": looked, "detected": detected, "filled": filled, "seen_pct": share(detected + filled),
            "detected_pct": share(detected), "filled_pct": share(filled)}


def seen_words(summary):
    """"Ball seen in 71% of frames (54% detected, 17% filled)": the Game page's line."""
    return (f"Ball seen in {summary['seen_pct']}% of frames ({summary['detected_pct']}% detected, "
            f"{summary['filled_pct']}% filled)")


# ---------------------------------------------------------------- the hoops

def rim_of(box):
    """The rim's two ends ([[x, y], [x, y]]) from a detector Hoop box [x1, y1, x2, y2]."""
    x1, y1, x2, y2 = box
    rim_y = y1 + RIM_DOWN_SHARE * (y2 - y1)
    return [[x1, rim_y], [x2, rim_y]]


def marked_hoops(video, raw=False):
    """The hoops the coach marked with select_hoops.py (hoops.json), as hoop boxes: {end: box}. {} when none.
    raw=True: as a detector's Hoop box would be (raw_box_of_rim), for shot_outcome's rim zone."""
    path = config.data_dir(video) / "hoops.json"
    if not path.is_file():
        return {}
    hoops = (config.load_json(path) or {}).get("hoops") or {}
    rims = {end: (hoop or {}).get("rim_px") for end, hoop in hoops.items()}
    if raw:
        return {end: raw_box_of_rim(rim) for end, rim in rims.items() if rim}
    return ball_track.hoop_boxes_from_rims(rims)


def raw_box_of_rim(rim):
    """The Hoop box a detector would draw around a marked rim ([[x, y], [x, y]]): the rim's width, about as tall
    as it is wide (rim and net), with the rim RIM_DOWN_SHARE of the way down."""
    (ax, ay), (bx, by) = rim
    x1, x2 = min(ax, bx), max(ax, bx)
    y = (ay + by) / 2
    height = x2 - x1
    return [x1, y - RIM_DOWN_SHARE * height, x2, y + (1 - RIM_DOWN_SHARE) * height]


def hoops_by_frame(tracks, carry=HOOP_CARRY_FRAMES, marked=None, raw=False):
    """A function frame -> {"left": hoop box, "right": hoop box} from the detector's Hoop boxes in tracks.json.

    The surest Hoop box of a frame on the left half of the picture is the left hoop, on the right half the right one.
    A hoop not boxed in a frame keeps its last box for `carry` frames. The boxes are ball_track's hoop boxes
    (the rim, widened, with room above it and the net below). A hoop the detector has not boxed (yet, or lately)
    falls back to the one the coach marked (`marked`, from hoops.json), when there is one.
    raw=True gives the detector's own Hoop boxes instead (shot_outcome.py widens them into its rim zone); then
    `marked` must be marked_hoops(video, raw=True).
    """
    marked = marked or {}
    middle = (tracks.get("width") or 1920) / 2
    known = {}          # frame -> {end: box}
    last = {}           # end -> (frame, box)
    for record in tracks.get("frames", []):
        frame = int(record["frame"])
        surest = {}
        for hoop in record.get("hoops") or []:
            x1, _, x2, _ = hoop["bbox"]
            end = "left" if (x1 + x2) / 2 < middle else "right"
            if end not in surest or hoop.get("conf", 0) > surest[end].get("conf", 0):
                surest[end] = hoop
        for end, hoop in surest.items():
            last[end] = (frame, list(hoop["bbox"]) if raw else ball_track.hoop_box_from_rim(rim_of(hoop["bbox"])))
        known[frame] = {end: box for end, (seen, box) in last.items() if frame - seen <= carry}
    frames = sorted(known)

    def at(frame):
        if frame in known:
            boxes = known[frame]
        else:
            index = bisect.bisect_right(frames, frame) - 1
            boxes = known[frames[index]] if index >= 0 else {}
        return {**marked, **boxes}
    return at


def proposals_of(track, tracks, marked=None):
    """The shot proposals as shot_proposals.json lists them. A proposal's "id" is the frame the shot starts at, not
    its place in the list: the coach's accept or reject is kept under "shot:<id>" (review.json), and this file is
    written again every time the stage runs. With a place number, one more or one fewer proposal moved every
    decision after it onto a different shot."""
    found = ball_track.propose_shots(track, hoops_by_frame(tracks, marked=marked))
    listed, used = [], set()
    for shot in found:
        number = int(shot["frame"])
        while number in used:
            number += 1
        used.add(number)
        listed.append({"id": number, "frame": shot["frame"], "through_frame": shot["through_frame"], "hoop": shot["end"],
                       "made": shot["made"], "x": shot["x"], "y": shot["y"], "confidence": shot["confidence"]})
    return listed


# ---------------------------------------------------------------- the stage

def build(tracks, max_gap=MAX_GAP_FRAMES, marked=None, marked_raw=None):
    """(ball.json contents, shot_proposals.json contents) from tracks.json's contents. No files.
    marked: the hoop boxes the coach marked (marked_hoops), used where the detector boxed no hoop; marked_raw the
    same as raw boxes (marked_hoops(video, raw=True)) for the made-or-missed call (shot_outcome.py)."""
    import shot_outcome
    points, track = ball_points(tracks, max_gap)
    looked = len(tracks.get("frames", []))
    ball = {"video": tracks.get("video"), "fps": tracks.get("fps"), "stride": tracks.get("stride"),
            "width": tracks.get("width"), "height": tracks.get("height"), "max_gap_frames": max_gap,
            "model": tracks.get("model"), "summary": summary_of(points, looked), "frames": points}
    proposals = {"video": tracks.get("video"), "fps": tracks.get("fps"), "made_by": "ball_track",
                 "called_by": "shot_outcome", "proposals": proposals_of(track, tracks, marked)}
    shot_outcome.call_proposals(ball, proposals["proposals"], hoops_by_frame(tracks, marked=marked_raw, raw=True))
    return ball, proposals


def run(video=config.DEFAULT_VIDEO):
    """Write ball.json and shot_proposals.json for one video. Returns (ball, proposals)."""
    folder = config.data_dir(video)
    tracks_file = folder / "tracks.json"
    config.require_file(tracks_file, f"python src/detect_track.py --video {video}")
    tracks = config.load_json(tracks_file)
    import shot_outcome
    ball, proposals = build(tracks, marked=marked_hoops(video), marked_raw=marked_hoops(video, raw=True))
    try:
        called = shot_outcome.apply_net_model(video, proposals["proposals"],
                                              hoops_by_frame(tracks, marked=marked_hoops(video, raw=True), raw=True))
    except Exception as problem:       # the net classifier is a help, never a reason for the stage to fail
        called = 0
        print(f"  NOTE: the net classifier could not run ({problem}); unsure shots stay unsure.")
    if called:
        print(f"  The net classifier called {called} shot(s) the rim rule was unsure of")
    config.save_json(folder / "ball.json", ball)
    config.save_json(folder / "shot_proposals.json", proposals, indent=1)
    print(f"  {seen_words(ball['summary'])}")
    print(f"  {len(proposals['proposals'])} shot(s) suggested for the Camera review queue")
    print(f"  Wrote {folder / 'ball.json'} and {folder / 'shot_proposals.json'}")
    return ball, proposals


if __name__ == "__main__":
    run(parse_args().video)
