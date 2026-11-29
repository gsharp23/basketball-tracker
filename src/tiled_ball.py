"""Tiled ball search, on Colab only: the ball is a few pixels wide in a wide shot, so besides the normal full-frame
pass the frame is also cut into 640-pixel tiles (20% overlap) and the detector looks for the ball in each tile. The
tiles are put back together with the sahi package (https://docs.ultralytics.com/guides/sahi-tiled-inference).

    The full-frame pass still gives every Player, Referee and Hoop box. The tiled pass only ADDS Ball boxes; a tiled
    box of any other kind is thrown away. Full-frame and tiled ball boxes are merged with NMS (one box per ball).

Turned on by config.COLAB_TILED_BALL (True by default) and only when config.on_colab(): detect_track.py imports this
file only then, and sahi is imported only when the first tile is looked at, so the laptop never needs sahi. Colab
installs it (process_games.ipynb's %pip line; config.COLAB_PACKAGES lists the Colab-only packages).

The first time a game is processed with tiling, the ball-seen share with and without the tiles goes into the game's
run_log.txt ("Ball seen in 41% of frames without tiles, 63% with them") and into data/<game>/tiled_ball.json, so the
two can be compared on one game.
"""
import json

import numpy as np

import config

TILE = 640
OVERLAP = 0.2
MERGE_IOU = 0.5               # a full-frame and a tiled ball box that overlap this much are the same ball
BALL_NAMES = ("ball", "basketball", "sports ball")
COMPARE_FILE = "tiled_ball.json"


def wanted():
    """True when this run should also look for the ball in tiles."""
    return config.on_colab() and bool(getattr(config, "COLAB_TILED_BALL", False))


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def merge(boxes, confs, more_boxes, more_confs, threshold=MERGE_IOU):
    """NMS over two sets of ball boxes: the most confident of each overlapping group is kept. Returns (boxes, confs)
    as numpy arrays in the shape detect_track.detect gives them."""
    all_boxes = [list(map(float, box)) for box in boxes] + [list(map(float, box)) for box in more_boxes]
    all_confs = [float(c) for c in confs] + [float(c) for c in more_confs]
    order = sorted(range(len(all_boxes)), key=lambda index: -all_confs[index])
    kept = []
    for index in order:
        if all(iou(all_boxes[index], all_boxes[other]) < threshold for other in kept):
            kept.append(index)
    kept.sort()
    return (np.array([all_boxes[index] for index in kept], dtype=np.float32).reshape(-1, 4),
            np.array([all_confs[index] for index in kept], dtype=np.float32))


class Tiler:
    """Looks for the ball in tiles of one frame with the same detector the full-frame pass uses."""

    def __init__(self, model_path, device, conf, loader=None, slicer=None):
        self.model_path, self.device, self.conf = str(model_path), device, conf
        self.loader, self.slicer = loader, slicer       # stand-ins in the tests
        self.model = None
        self.frames = 0
        self.seen_full = 0
        self.seen_tiled = 0

    def load(self):
        if self.model is None:
            if self.loader is None:
                from sahi import AutoDetectionModel
                self.loader = lambda: AutoDetectionModel.from_pretrained(
                    model_type="ultralytics", model_path=self.model_path, confidence_threshold=self.conf, device=self.device)
            self.model = self.loader()
        if self.slicer is None:
            from sahi.predict import get_sliced_prediction
            self.slicer = get_sliced_prediction
        return self.model

    def balls(self, frame):
        """(boxes, confs) of the Ball boxes the tiled pass finds in one frame (every other kind is dropped)."""
        model = self.load()
        result = self.slicer(frame, model, slice_height=TILE, slice_width=TILE, overlap_height_ratio=OVERLAP,
                             overlap_width_ratio=OVERLAP, postprocess_type="NMS", verbose=0)
        boxes, confs = [], []
        for found in getattr(result, "object_prediction_list", []) or []:
            name = str(getattr(found.category, "name", "")).strip().lower()
            if name not in BALL_NAMES:
                continue
            boxes.append(list(found.bbox.to_xyxy()))
            confs.append(float(found.score.value))
        return boxes, confs

    def add_balls(self, frame, ball):
        """The full-frame ball boxes `ball` (boxes, confs) with the tiled ones merged in. Counts the frames for the
        comparison."""
        boxes, confs = ball
        more_boxes, more_confs = self.balls(frame)
        merged = merge(boxes, confs, more_boxes, more_confs)
        self.frames += 1
        self.seen_full += bool(len(boxes))
        self.seen_tiled += bool(len(merged[0]))
        return merged

    def comparison(self):
        def share(count):
            return round(100 * count / self.frames) if self.frames else 0
        return {"frames": self.frames, "ball_seen_without_tiles": share(self.seen_full),
                "ball_seen_with_tiles": share(self.seen_tiled), "tile": TILE, "overlap": OVERLAP}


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
            f"{found['frames']} frames)")
    print(line, flush=True)
    return line
