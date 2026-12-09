"""Tiled ball search, on Colab only: the ball is a few pixels wide in a wide shot, so besides the normal full-frame
pass the frame is also cut into 640-pixel tiles (20% overlap) and the detector looks for the ball in each tile.

    The full-frame pass still gives every Player, Referee and Hoop box. The tiled pass only ADDS Ball boxes; a tiled
    box of any other kind is thrown away. Full-frame and tiled ball boxes are merged with NMS (one box per ball).

Speed (a full game took 10.7 hours in the detect stage while every frame was tiled, one tile at a time):
    - Tiles are only looked at when the full-frame pass did NOT find a ball it is sure of (config.COLAB_TILE_SKIP_CONF).
      A frame whose ball is already found skips its 8 tiles.
    - The tiles of a whole batch of frames go to the graphics card together, through the SAME model the full-frame
      pass uses (detect_track.Detector). No second copy of the model and no sahi package any more: the cutting into
      tiles is done here (tile_boxes cuts the frame the way sahi did).

Turned on by config.COLAB_TILED_BALL (True by default) and only when config.on_colab(): detect_track.py imports this
file only then.

The first time a game is processed with tiling, the ball-seen share with and without the tiles goes into the game's
run_log.txt ("Ball seen in 41% of frames without tiles, 63% with them") and into data/<game>/tiled_ball.json, so the
two can be compared on one game. It also says on how many frames the tiles were looked at.
"""
import json

import numpy as np

import config

TILE = 640
OVERLAP = 0.2
MERGE_IOU = 0.5               # a full-frame and a tiled ball box that overlap this much are the same ball
TILE_MERGE_IOS = 0.5          # two tiled boxes: this much of the smaller one inside the other is the same ball
COMPARE_FILE = "tiled_ball.json"


def wanted():
    """True when this run should also look for the ball in tiles."""
    return config.on_colab() and bool(getattr(config, "COLAB_TILED_BALL", False))


def tile_boxes(width, height, tile=TILE, overlap=OVERLAP):
    """The tiles of a picture as [(x1, y1, x2, y2), ...]: `tile` pixels square, each overlapping the one before by
    `overlap`; the last tile of a row or column is moved back so it ends at the edge (so every tile is full size
    when the picture is at least one tile big). 1920 x 1080 gives 4 x 2 = 8 tiles."""
    step = max(1, tile - int(tile * overlap))
    boxes = []
    y = 0
    while True:
        y2 = min(y + tile, height)
        y1 = max(0, y2 - tile)
        x = 0
        while True:
            x2 = min(x + tile, width)
            x1 = max(0, x2 - tile)
            boxes.append((x1, y1, x2, y2))
            if x2 >= width:
                break
            x += step
        if y2 >= height:
            break
        y += step
    return boxes


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def ios(a, b):
    """Intersection over the SMALLER box: a ball cut by a tile edge is a part-box inside the whole one."""
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return inter / smaller if smaller > 0 else 0.0


def merge(boxes, confs, more_boxes, more_confs, threshold=MERGE_IOU, overlap=iou):
    """NMS over two sets of ball boxes: the most confident of each overlapping group is kept. Returns (boxes, confs)
    as numpy arrays in the shape detect_track.detect gives them."""
    all_boxes = [list(map(float, box)) for box in boxes] + [list(map(float, box)) for box in more_boxes]
    all_confs = [float(c) for c in confs] + [float(c) for c in more_confs]
    order = sorted(range(len(all_boxes)), key=lambda index: -all_confs[index])
    kept = []
    for index in order:
        if all(overlap(all_boxes[index], all_boxes[other]) < threshold for other in kept):
            kept.append(index)
    kept.sort()
    return (np.array([all_boxes[index] for index in kept], dtype=np.float32).reshape(-1, 4),
            np.array([all_confs[index] for index in kept], dtype=np.float32))


class Tiler:
    """Looks for the ball in tiles of the frames the full-frame pass found no sure ball in.

    find_balls(pictures) is what looks at the tiles: it takes a list of tile pictures and gives back one
    (boxes, confs) per tile, Ball boxes only, in the tile's own pixels (detect_track.Detector.balls; the tests
    pass a stand-in). skip_conf: a frame whose full-frame ball is at least this sure is not tiled (None: every
    frame is tiled, as before).
    """

    def __init__(self, find_balls, skip_conf=None):
        self.find_balls = find_balls
        self.skip_conf = skip_conf
        self.frames = 0
        self.tiled = 0              # frames whose tiles were looked at
        self.seen_full = 0
        self.seen_tiled = 0

    def needs_tiles(self, ball):
        """True when the full-frame pass has no ball box sure enough to trust without the tiles."""
        confs = ball[1]
        return self.skip_conf is None or not len(confs) or float(max(confs)) < self.skip_conf

    def balls(self, frames):
        """One (boxes, confs) per frame: the Ball boxes the tiles of that frame give, in the frame's pixels, with
        the copies of a ball seen in two overlapping tiles merged. Besides its tiles each frame is also looked at
        whole, shrunk to the tile size (as sahi did). Everything of all the frames is sent to find_balls in one go
        (it cuts it into batches for the graphics card)."""
        pictures, owners = [], []
        for number, frame in enumerate(frames):
            height, width = frame.shape[:2]
            boxes = tile_boxes(width, height)
            for x1, y1, x2, y2 in boxes:
                pictures.append(frame[y1:y2, x1:x2])
                owners.append((number, x1, y1))
            if len(boxes) > 1:
                pictures.append(frame)              # the whole frame once more, at the tile size
                owners.append((number, 0, 0))
        per_frame = [([], []) for _ in frames]
        if pictures:
            for (number, x1, y1), (boxes, confs) in zip(owners, self.find_balls(pictures)):
                for box, conf in zip(boxes, confs):
                    per_frame[number][0].append([float(box[0]) + x1, float(box[1]) + y1,
                                                 float(box[2]) + x1, float(box[3]) + y1])
                    per_frame[number][1].append(float(conf))
        empty = (np.zeros((0, 4), np.float32), np.zeros(0, np.float32))
        return [merge(boxes, confs, *empty, threshold=TILE_MERGE_IOS, overlap=ios) for boxes, confs in per_frame]

    def add_balls(self, frames, balls):
        """`balls` is the full-frame (boxes, confs) of each frame in `frames`. Returns the same list with the tiled
        ball boxes merged in for the frames that needed their tiles. Counts the frames for the comparison."""
        todo = [number for number, ball in enumerate(balls) if self.needs_tiles(ball)]
        found = dict(zip(todo, self.balls([frames[number] for number in todo]))) if todo else {}
        merged = []
        for number, (boxes, confs) in enumerate(balls):
            if number in found:
                boxes, confs = merge(boxes, confs, *found[number])
            else:
                boxes, confs = merge(boxes, confs, [], [])
            self.frames += 1
            self.tiled += number in found
            self.seen_full += bool(len(balls[number][0]))
            self.seen_tiled += bool(len(boxes))
            merged.append((boxes, confs))
        return merged

    def comparison(self):
        def share(count):
            return round(100 * count / self.frames) if self.frames else 0
        return {"frames": self.frames, "ball_seen_without_tiles": share(self.seen_full),
                "ball_seen_with_tiles": share(self.seen_tiled), "tile": TILE, "overlap": OVERLAP,
                "frames_tiled": share(self.tiled), "skip_conf": self.skip_conf}


def report(video, tiler):
    """Write the with/without comparison the first time a game is processed with tiles (run_log.txt gets the line
    from the print, since main.py copies everything printed there). Returns the line, or None when it was there."""
    target = config.data_dir(video) / COMPARE_FILE
    if target.exists() or not tiler.frames:
        return None
    found = tiler.comparison()
    target.write_text(json.dumps(found, indent=2), encoding="utf-8")
    line = (f"Ball seen in {found['ball_seen_without_tiles']}% of frames without tiles, "
            f"{found['ball_seen_with_tiles']}% with them ({TILE}-pixel tiles, {int(OVERLAP * 100)}% overlap, "
            f"{found['frames']} frames; the tiles were looked at on {found['frames_tiled']}% of them)")
    print(line, flush=True)
    return line
