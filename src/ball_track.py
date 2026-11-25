"""The ball's path from its detections: join them up, throw out the wrong ones, fill the gaps, smooth the
result, and read shots off it where the ball drops through a hoop.

Not part of the pipeline yet (see docs/ball_detection_plan.md for how it will be wired in). Nothing in
here reads a file or a model: it takes plain numbers and gives plain numbers back, so it can be tested
on made-up tracks (tests/test_ball_track.py) and run on Colab or the laptop alike. Only numpy is needed.

    import ball_track
    points = ball_track.detections_from_tracks(tracks)              # tracks.json -> [(frame, x, y, conf)]
    track = ball_track.fill_track(points, max_gap=15)               # one point per frame, gaps filled, smoothed
    hoops = ball_track.hoop_boxes_from_rims({"left": [[x, y], [x, y]], "right": None})
    shots = ball_track.propose_shots(track, hoops)                  # [{"frame", "end", "made", ...}]

The detections
    A detection is (frame, x, y, conf): the frame number of the game video, the middle of the ball box in
    pixels of that video, and the model's confidence. A dict with those keys does as well. A frame may have
    several detections (the ball and an elbow); the model's own threshold should be LOW here (0.15 or so),
    because this module tells the ball from the elbows by how they move, not by how sure the model was.

How the wrong detections are thrown out (fill_track)
    1. Detections are linked into chains: a detection joins the chain whose predicted position (last point
       plus its speed) it is nearest to, if it is within reach (max_speed pixels per frame times the frames
       between, plus a little slack). Otherwise it starts a chain of its own. A chain is left behind once it
       has gone max_gap frames without a detection.
    2. A chain with fewer than min_points detections is dropped: an elbow is seen once, the ball again and
       again. Where two chains cover the same frames, the one with more confidence in it wins those frames.
    3. What is left is one sequence of accepted detections. Gaps of up to max_gap frames between them are
       filled by a straight line at constant speed (the ball in the air very nearly is one, between two looks
       a tenth of a second apart). A longer gap ends a segment and the next detection starts a new one.
    4. Each segment is smoothed with a Kalman smoother (constant speed, forward then backward), which takes
       the jitter out of the boxes' middles without lagging behind the ball.

Units
    Pixels of the game video and frame numbers of the game video, whatever the stride. The defaults are for
    a 1920 by 1080 picture at 30 frames a second, where a hard pass moves the ball about 60 pixels a frame:
    max_speed=80 (pixels per frame), slack=25 pixels, max_gap=15 frames (half a second). A track made from
    every 3rd frame (the pipeline's stride) still works: the frames between are filled in, with step=3 the
    output stays on the frames that were looked at.
"""
import math

import numpy as np

MAX_SPEED_PX = 80.0         # the fastest the ball moves, pixels per frame of the game video (about a hard pass)
SLACK_PX = 25.0             # how far a detection may be from where the ball was expected, on top of the speed
MAX_GAP_FRAMES = 15         # longest gap that is filled in (half a second at 30 frames a second)
MIN_POINTS = 2              # a chain seen fewer times than this is a mistake, not the ball
MEASURE_NOISE_PX = 4.0      # how far a box's middle typically is from the ball's middle
PROCESS_NOISE_PX = 1.5      # how much the ball's speed may change from one frame to the next (pixels per frame per frame)


# ---------------------------------------------------------------- detections in and out of files

def detections_from_tracks(tracks):
    """The ball boxes of tracks.json as detections: [(frame, x, y, conf)], the middle of each box.

    tracks is the dictionary tracks.json holds ({"frames": [{"frame": n, "ball": [{"bbox": [...], "conf": c}]}]}).
    Every ball box is kept, however unsure; fill_track sorts out the wrong ones.
    """
    found = []
    for record in tracks.get("frames", []):
        for box in record.get("ball") or []:
            x1, y1, x2, y2 = box["bbox"]
            found.append((int(record["frame"]), (x1 + x2) / 2, (y1 + y2) / 2, float(box.get("conf", 0.0))))
    return found


def as_points(detections):
    """The detections as a numpy table with columns frame, x, y, conf, sorted by frame then by confidence (surest first)."""
    rows = []
    for item in detections:
        if isinstance(item, dict):
            rows.append((item["frame"], item["x"], item["y"], item.get("conf", 1.0)))
        else:
            frame, x, y = item[0], item[1], item[2]
            rows.append((frame, x, y, item[3] if len(item) > 3 else 1.0))
    if not rows:
        return np.zeros((0, 4))
    table = np.array(rows, dtype=float)
    order = np.lexsort((-table[:, 3], table[:, 0]))
    return table[order]


# ---------------------------------------------------------------- linking the detections into chains

class Chain:
    """One run of detections that could be the same thing moving: the ball, or an elbow seen a few times."""

    def __init__(self, index, point):
        self.indices = [index]              # rows of the points table, in frame order
        self.frames = [point[0]]
        self.xy = [point[1:3]]
        self.conf = point[3]

    @property
    def last_frame(self):
        return self.frames[-1]

    def predict(self, frame):
        """Where this chain's thing should be at a frame: the last point carried on at the last speed."""
        if len(self.frames) < 2:
            return self.xy[-1]
        dt = self.frames[-1] - self.frames[-2]
        speed = (self.xy[-1] - self.xy[-2]) / dt
        return self.xy[-1] + speed * (frame - self.frames[-1])

    def add(self, index, point):
        self.indices.append(index)
        self.frames.append(point[0])
        self.xy.append(point[1:3])
        self.conf += point[3]


def link(points, max_speed=MAX_SPEED_PX, slack=SLACK_PX, max_gap=MAX_GAP_FRAMES):
    """Join the detections into chains (see the top of this file, step 1). Returns a list of Chain."""
    chains = []
    taken_this_frame = set()            # chains that already got a detection in the frame being looked at
    current_frame = None
    for index, point in enumerate(points):
        frame = point[0]
        if frame != current_frame:
            current_frame = frame
            taken_this_frame = set()
        best, best_distance = None, None
        for number, chain in enumerate(chains):
            if number in taken_this_frame or frame <= chain.last_frame:
                continue
            dt = frame - chain.last_frame
            if dt > max_gap:
                continue
            reach = slack + max_speed * dt
            distance = min(float(np.hypot(*(point[1:3] - chain.predict(frame)))),
                           float(np.hypot(*(point[1:3] - chain.xy[-1]))))
            if distance <= reach and (best is None or distance < best_distance):
                best, best_distance = number, distance
        if best is None:
            chains.append(Chain(index, point))
            taken_this_frame.add(len(chains) - 1)
        else:
            chains[best].add(index, point)
            taken_this_frame.add(best)
    return chains


def accepted_points(points, chains, min_points=MIN_POINTS):
    """The detections that are taken to be the ball, one per frame at most, as rows of the points table.

    Chains with fewer than min_points detections are dropped. Chains that share frames are taken in order
    of their total confidence, and a weaker chain keeps only the frames the stronger ones did not claim.
    Returns (accepted rows, rejected rows), both sorted by frame.
    """
    claimed = {}                # frame -> row index
    for chain in sorted(chains, key=lambda chain: -chain.conf):
        if len(chain.indices) < min_points:
            continue
        mine = [(frame, index) for frame, index in zip(chain.frames, chain.indices) if frame not in claimed]
        if len(mine) < min_points:
            continue
        for frame, index in mine:
            claimed[frame] = index
    kept = sorted(claimed.values())
    dropped = sorted(set(range(len(points))) - set(kept))
    return points[kept], points[dropped]


# ---------------------------------------------------------------- filling and smoothing

def segments_of(accepted, max_gap=MAX_GAP_FRAMES):
    """Split the accepted detections where more than max_gap frames pass without one. A list of row tables."""
    if len(accepted) == 0:
        return []
    cuts = np.where(np.diff(accepted[:, 0]) > max_gap)[0] + 1
    return np.split(accepted, cuts)


def fill_segment(segment, step=1):
    """Every `step` frames from the segment's first to its last detection, with the gaps filled by straight lines.

    Returns (frames, xy, conf, seen): seen is True where a detection was, False where the point was filled in.
    The filled frames are counted on from the detection before them, so with step=3 and detections on every
    3rd frame the output stays on those frames.
    """
    frames, xy, conf, seen = [], [], [], []
    for number in range(len(segment)):
        frame, x, y, c = segment[number]
        frames.append(frame)
        xy.append((x, y))
        conf.append(c)
        seen.append(True)
        if number + 1 < len(segment):
            next_frame, next_x, next_y, _ = segment[number + 1]
            dt = next_frame - frame
            for between in range(step, int(dt), step):
                share = between / dt
                frames.append(frame + between)
                xy.append((x + share * (next_x - x), y + share * (next_y - y)))
                conf.append(0.0)
                seen.append(False)
    return np.array(frames), np.array(xy, dtype=float), np.array(conf), np.array(seen)


def kalman_smooth(frames, xy, seen, measure_noise=MEASURE_NOISE_PX, process_noise=PROCESS_NOISE_PX):
    """Smooth a path with a constant-speed Kalman filter forward and a Rauch-Tung-Striebel pass backward.

    frames: the frame numbers (increasing); xy: positions; seen: True where the position came from a detection.
    Filled positions are not measured: the smoother carries the speed across them and the backward pass
    bends the carried line to meet the next detection. Returns (smoothed xy, speeds) as arrays.
    """
    count = len(frames)
    if count == 0:
        return xy.copy(), np.zeros((0, 2))
    H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])
    R = np.eye(2) * measure_noise ** 2

    # a first guess of the speed, from the first two detections
    state = np.array([xy[0, 0], xy[0, 1], 0.0, 0.0])
    looked = np.where(seen)[0]
    if len(looked) >= 2:
        a, b = looked[0], looked[1]
        state[2:] = (xy[b] - xy[a]) / (frames[b] - frames[a])
    cov = np.diag([measure_noise ** 2, measure_noise ** 2, 100.0, 100.0])

    filtered_state, filtered_cov = np.zeros((count, 4)), np.zeros((count, 4, 4))
    predicted_state, predicted_cov = np.zeros((count, 4)), np.zeros((count, 4, 4))
    transitions = np.zeros((count, 4, 4))
    for number in range(count):
        if number == 0:
            F = np.eye(4)
            pred_state, pred_cov = state, cov
        else:
            dt = float(frames[number] - frames[number - 1])
            F = np.array([[1.0, 0.0, dt, 0.0], [0.0, 1.0, 0.0, dt], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
            # a constant-speed model's process noise: the speed may wander by process_noise per frame
            G = np.array([[dt * dt / 2, 0.0], [0.0, dt * dt / 2], [dt, 0.0], [0.0, dt]])
            Q = G @ G.T * process_noise ** 2
            pred_state = F @ state
            pred_cov = F @ cov @ F.T + Q
        transitions[number], predicted_state[number], predicted_cov[number] = F, pred_state, pred_cov
        if seen[number]:
            residual = xy[number] - H @ pred_state
            S = H @ pred_cov @ H.T + R
            K = pred_cov @ H.T @ np.linalg.inv(S)
            state = pred_state + K @ residual
            cov = (np.eye(4) - K @ H) @ pred_cov
        else:
            state, cov = pred_state, pred_cov
        filtered_state[number], filtered_cov[number] = state, cov

    # backward: each estimate is corrected by what the later frames showed
    smoothed = filtered_state.copy()
    for number in range(count - 2, -1, -1):
        F = transitions[number + 1]
        gain = filtered_cov[number] @ F.T @ np.linalg.pinv(predicted_cov[number + 1])
        smoothed[number] = filtered_state[number] + gain @ (smoothed[number + 1] - predicted_state[number + 1])
    return smoothed[:, :2], smoothed[:, 2:]


def fill_track(detections, max_gap=MAX_GAP_FRAMES, max_speed=MAX_SPEED_PX, slack=SLACK_PX, min_points=MIN_POINTS,
               step=1, smooth=True, measure_noise=MEASURE_NOISE_PX, process_noise=PROCESS_NOISE_PX):
    """The ball's track from its detections: a list of points, one per frame (per `step` frames), in frame order.

    Each point is {"frame", "x", "y", "vx", "vy", "conf", "seen", "segment"}:
        x, y        where the ball is (smoothed when smooth=True), in pixels of the game video
        vx, vy      its speed in pixels per frame (0 when smooth=False)
        conf        the detection's confidence, 0.0 for a filled point
        seen        True for a detection, False for a point filled in between two detections
        segment     counts up from 0; a new segment starts after a gap longer than max_gap frames
    Detections that were thrown out are not in the track; rejected_detections() lists them.
    """
    points = as_points(detections)
    accepted, _ = accepted_points(points, link(points, max_speed, slack, max_gap), min_points)
    track = []
    for number, segment in enumerate(segments_of(accepted, max_gap)):
        frames, xy, conf, seen = fill_segment(segment, step)
        speeds = np.zeros_like(xy)
        if smooth:
            xy, speeds = kalman_smooth(frames, xy, seen, measure_noise, process_noise)
        for frame, (x, y), (vx, vy), c, was_seen in zip(frames, xy, speeds, conf, seen):
            track.append({"frame": int(frame), "x": round(float(x), 1), "y": round(float(y), 1),
                          "vx": round(float(vx), 2), "vy": round(float(vy), 2),
                          "conf": round(float(c), 3), "seen": bool(was_seen), "segment": number})
    return track


def rejected_detections(detections, max_gap=MAX_GAP_FRAMES, max_speed=MAX_SPEED_PX, slack=SLACK_PX, min_points=MIN_POINTS):
    """The detections fill_track threw out, as [(frame, x, y, conf)], for checking what it did."""
    points = as_points(detections)
    _, dropped = accepted_points(points, link(points, max_speed, slack, max_gap), min_points)
    return [(int(frame), float(x), float(y), float(conf)) for frame, x, y, conf in dropped]


# ---------------------------------------------------------------- shots: the ball dropping through a hoop

# The hoop box, in rim widths: it reaches this far out from the rim's ends on each side...
HOOP_BOX_SIDE = 0.25
# ...this far above the rim (the ball dropping in is above the rim just before)...
HOOP_BOX_ABOVE = 0.6
# ...and this far below it (the net; a made shot comes out at the bottom).
HOOP_BOX_BELOW = 1.2
# The ball is "on its way to the hoop" within this many rim widths sideways of the rim's middle.
APPROACH_WIDTH = 2.5
# A shot has to drop into the hoop box within this many frames of being seen above it, heading down.
APPROACH_FRAMES = 30
# Two proposals at one hoop closer together than this are one shot (a rebound tipped back in is rare and the coach can add it).
MIN_FRAMES_APART = 60
# After entering the hoop box, the ball has this many frames to come out at the bottom (made) or go back up (missed).
SETTLE_FRAMES = 20


def hoop_box_from_rim(rim_px, side=HOOP_BOX_SIDE, above=HOOP_BOX_ABOVE, below=HOOP_BOX_BELOW):
    """A box round a hoop from the two ends of its rim ([[x, y], [x, y]], as hoops.json and court_mapper give them).

    Returns (left, top, right, bottom) in pixels. The sizes are in rim widths, so the box fits a near hoop
    and a far one alike. None in gives None out.
    """
    if rim_px is None or rim_px[0] is None or rim_px[1] is None:
        return None
    (x1, y1), (x2, y2) = rim_px
    width = max(math.hypot(x2 - x1, y2 - y1), 1.0)
    rim_y = (y1 + y2) / 2
    return (min(x1, x2) - side * width, rim_y - above * width, max(x1, x2) + side * width, rim_y + below * width)


def hoop_boxes_from_rims(rims):
    """{"left": rim or None, "right": rim or None} -> {"left": box, "right": box}, hoops without a rim left out."""
    boxes = {}
    for end, rim in rims.items():
        box = hoop_box_from_rim(rim)
        if box is not None:
            boxes[end] = box
    return boxes


def _boxes_at(hoops, frame):
    """The hoop boxes at one frame: hoops is {end: box} for a camera that does not move, or a function of the frame."""
    if callable(hoops):
        return hoops(frame) or {}
    return hoops


def propose_shots(track, hoops, approach_width=APPROACH_WIDTH, approach_frames=APPROACH_FRAMES,
                  min_frames_apart=MIN_FRAMES_APART, settle_frames=SETTLE_FRAMES):
    """Shot candidates: every time the ball comes down into a hoop box from above.

    track   what fill_track returned
    hoops   {end: (left, top, right, bottom)} in pixels of the game video, or, when the camera pans, a function
            frame -> that dictionary (court_mapper.hoops_in_frame with hoop_boxes_from_rims gives it)

    Returns a list in frame order of
        "frame"          when the ball started coming down toward the hoop: the moment the Tag page should jump to
        "through_frame"  when it entered the hoop box
        "end"            which hoop, as the hoops dictionary names it ("left" or "right")
        "made"           True when the ball came out at the bottom of the box, False when it went back up above
                         the rim (a rim-out), None when the track lost the ball before either (unknown)
        "x", "y"         where the ball entered the box
        "confidence"     0 to 1: the share of the approach that was seen rather than filled in
    A shot proposal is a suggestion for the coach to confirm, never a record on its own.
    """
    proposals = []
    last_at = {}                # end -> the through_frame of the last proposal there
    by_segment = {}
    for point in track:
        by_segment.setdefault(point["segment"], []).append(point)
    for segment in by_segment.values():
        number = 0
        while number < len(segment):
            point = segment[number]
            boxes = _boxes_at(hoops, point["frame"])
            entered = None
            for end, box in boxes.items():
                if number == 0 or not _inside(point, box):
                    continue
                before = segment[number - 1]
                if _inside(before, _boxes_at(hoops, before["frame"]).get(end, box)):
                    continue                    # still inside from the frame before: not a new entry
                if before["y"] >= point["y"] or before["y"] > box[1]:
                    continue                    # not coming down from above the box
                if end in last_at and point["frame"] - last_at[end] < min_frames_apart:
                    continue
                entered = end
                break
            if entered is None:
                number += 1
                continue
            start = _approach_start(segment, number, boxes[entered], approach_width, approach_frames)
            approach = segment[start:number + 1]
            made = _outcome(segment, number, hoops, entered, settle_frames)
            proposals.append({"frame": approach[0]["frame"], "through_frame": point["frame"], "end": entered, "made": made,
                              "x": point["x"], "y": point["y"],
                              "confidence": round(sum(1 for p in approach if p["seen"]) / len(approach), 2)})
            last_at[entered] = point["frame"]
            number += 1
    proposals.sort(key=lambda shot: shot["frame"])
    return proposals


def _inside(point, box):
    return box[0] <= point["x"] <= box[2] and box[1] <= point["y"] <= box[3]


def _approach_start(segment, entry, box, approach_width, approach_frames):
    """The index of the point where the ball began its final descent toward the hoop (the top of its arc, or the
    first point within reach), looking back from the entry by at most approach_frames frames."""
    middle = (box[0] + box[2]) / 2
    reach = approach_width * (box[2] - box[0])
    start = entry
    while start - 1 >= 0:
        earlier = segment[start - 1]
        if segment[entry]["frame"] - earlier["frame"] > approach_frames:
            break
        if abs(earlier["x"] - middle) > reach:
            break
        if earlier["y"] > segment[start]["y"]:
            break                       # the ball was lower before: this is the top of the arc
        start -= 1
    return start


def _outcome(segment, entry, hoops, end, settle_frames):
    """True when the ball comes out at the bottom of the hoop box, False when it goes back up above the rim, None otherwise."""
    entered = segment[entry]
    for later in segment[entry + 1:]:
        if later["frame"] - entered["frame"] > settle_frames:
            break
        box = _boxes_at(hoops, later["frame"]).get(end)
        if box is None:
            break
        if later["y"] > box[3] and box[0] <= later["x"] <= box[2]:
            return True
        if later["y"] < box[1]:
            return False
    return None
