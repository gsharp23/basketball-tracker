"""Stage 1, step 1: find the players, referees, hoop and ball, and follow each person.

    python src/detect_track.py --video clips/test.mp4

What it does
    1. Reads every 3rd frame of the video (--stride).
    2. Runs the detector model on it and keeps Player, Ref, Ball and Hoop boxes.
       The model is the one the dashboard's settings name (config.detector_path(); the downloaded
       player_detector.pt unless the coach chose a model trained on his own games). The classes
       are matched by NAME ("Referee" counts as "Ref"), because every model numbers them differently.
    3. Follows players and referees from frame to frame so each keeps an ID number.
    4. Writes data/<video>/tracks.json and an annotated video outputs/<video>/tracked.mp4.

Long runs
    A full game takes hours, so the work is saved in parts every few minutes
    (data/<video>/tracks_parts/). If the run stops for any reason, run the same
    command with --resume and it continues after the last saved part.
    Ctrl+C stops cleanly: it finishes the current frame, saves, and exits.
    tracks.json and tracked.mp4 are only written when the end of the video is
    reached, so a run that is stopped early never replaces finished results.
    A finished video is not done again unless you add --start-again.

Known limits
    One real player usually gets several ID numbers over a game (the ID changes
    when the player is hidden or leaves the picture). Ball boxes are recorded
    but are mostly wrong with the current model: do not build stats on them.
"""
import argparse
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import time
import warnings

import cv2
import numpy as np

import config

# Save a part after this many processed frames (a few minutes of work).
# If the laptop dies, at most this much work is redone.
SAVE_EVERY = 200

# The model reports boxes down to this confidence. The low ones are only used
# to keep following a player we are already tracking, never to start a new one.
DETECT_CONF = 0.1
# A new ID is only started for a box the model is at least this sure about.
# (Lower lets more spectators in; higher misses players who are partly hidden.)
TRACK_START_CONF = 0.5
# A box needs this confidence to count as a hoop or ball at all.
OBJECT_CONF = 0.25
# A lost player keeps their ID if they are found again within this many seconds.
# Longer than this and the tracker starts picking up the wrong person.
LOST_SECONDS = 2
# The model often draws a second, smaller box on part of a player it already
# boxed. A box with this much of its area inside a surer box is thrown away.
INNER_FRACTION = 0.9
# A video file often claims a few more frames than can be read (the test clip: 12).
# If reading stops more than this many seconds before the claimed end, the file is
# probably damaged and the coach is warned.
SHORT_READ_SECONDS = 2

# A note left in the video parts folder when joining them into tracked.mp4 failed.
JOIN_FAILED = "join_failed.txt"

VIDEO_WIDTH = 1280      # width of the annotated video; the height follows the shape of the game video
# Colours are (blue, green, red).
PLAYER_COLOUR = (0, 220, 0)
REF_COLOUR = (255, 0, 255)
HOOP_COLOUR = (0, 165, 255)
BALL_COLOUR = (255, 255, 255)

# Set by Ctrl+C so the main loop can stop between frames instead of mid-frame.
stop_requested = False


def request_stop(signum, frame):
    global stop_requested
    stop_requested = True
    print("\nStopping after this frame and saving...", flush=True)


def parse_args():
    parser = argparse.ArgumentParser(description="Detect and track players, refs, hoop and ball.")
    parser.add_argument("--video", default=config.DEFAULT_VIDEO, help="video file (default clips/test.mp4)")
    parser.add_argument("--stride", type=int, default=config.FRAME_STRIDE,
                        help="look at every Nth frame (default %(default)s)")
    parser.add_argument("--max-frames", type=int, default=None,
                        help="stop after this many frames in this run (a quick speed test; "
                             "what was done is kept as unfinished work)")
    parser.add_argument("--no-video", action="store_true", help="do not write the annotated video")
    parser.add_argument("--resume", action="store_true", help="continue a run that was stopped")
    parser.add_argument("--start-again", action="store_true",
                        help="do a finished video again from the first frame (every player gets new ID numbers)")
    parser.add_argument("--imgsz", type=int, default=None,
                        help="picture width for the model (default: the model's card, else 640; the Colab worker "
                             f"passes {config.COLAB_IMGSZ})")
    return parser.parse_args()


# ---------------------------------------------------------------- detection

# The four kinds of thing the pipeline uses, and the names a model may give them (in lower case).
# The downloaded model says "Ref", a model trained by the dashboard says "Referee".
# The official base models (yolov8n, yolov8m) know everyday things: their "person" is a Player and their "sports ball" a
# Ball. A basketball model's own "Player" class always wins, because a model never has both.
WANTED = {"Player": ("player", "person"), "Ref": ("ref", "referee"), "Ball": ("ball", "basketball", "sports ball"),
          "Hoop": ("hoop", "rim", "basket")}
# Frames are shrunk to this width for the model unless the model's score card (or --imgsz) asks for another size.
PICTURE_SIZE = config.LAPTOP_IMGSZ


def class_numbers(names):
    """Which class number of a model is which kind: {"Player": 4, "Ref": 5, "Ball": 0, "Hoop": 2}, by name.

    `names` is the model's own list (model.names). A kind the model does not know gets None,
    and its boxes are simply empty.
    """
    lower = {int(number): str(name).strip().lower() for number, name in names.items()}
    return {kind: next((number for number, name in lower.items() if name in aliases), None)
            for kind, aliases in WANTED.items()}


def picture_size_of(model_path):
    """The picture width a model was trained at, from its score card (models/<name>.json), else PICTURE_SIZE.

    A model trained by the training notebook is trained at a larger size so a small ball stays
    visible; running it smaller would lose the ball again. The downloaded model has no card.
    """
    card = model_path.with_suffix(".json")
    try:
        with open(card, "r", encoding="utf-8") as f:
            size = int(json.load(f).get("picture_size") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        size = 0
    return size if 320 <= size <= 1920 else PICTURE_SIZE


def split_by_kind(result, numbers):
    """One model result as {kind: (boxes, confidences)} for the four kinds in WANTED."""
    boxes = result.boxes.xyxy.cpu().numpy()
    confs = result.boxes.conf.cpu().numpy()
    classes = result.boxes.cls.cpu().numpy().astype(int)
    found = {}
    for kind, number in numbers.items():
        keep = classes == number if number is not None else np.zeros(len(classes), dtype=bool)
        found[kind] = (boxes[keep], confs[keep])
    return found


def detect(model, frame, numbers, device="cpu", size=PICTURE_SIZE):
    """Run the model on one frame. Returns {kind: (boxes, confidences)} for the four kinds in WANTED."""
    # agnostic_nms: one box per person, so nobody is reported as both Player and Ref.
    result = model(frame, imgsz=size, conf=DETECT_CONF, agnostic_nms=True, verbose=False, device=device)[0]
    return split_by_kind(result, numbers)


def half_options(half):
    """The model option that asks for half precision, as this Ultralytics names it: {} when half is off.

    Newer Ultralytics (the pinned 8.4.172 among them) calls it quantize=16 and prints a warning at every call for
    the old name half=True; older ones only know half."""
    if not half:
        return {}
    try:
        from ultralytics.cfg import DEFAULT_CFG_DICT
        return {"quantize": 16} if "quantize" in DEFAULT_CFG_DICT else {"half": True}
    except Exception:       # noqa: BLE001  an Ultralytics laid out differently: the old name
        return {"half": True}


def out_of_memory(error):
    """True when an error from the model says the graphics card ran out of memory."""
    return "out of memory" in str(error).lower()


class Detector:
    """The detector model with how it is run: the picture width, the device, half precision and how many pictures
    go to the graphics card in one go (`batch`, counted in full-size frames).

    One frame at a time, the graphics card waits for Python between frames. Several at once keep it busy, and half
    precision (16-bit numbers) is about twice as fast on Colab's cards. On the CPU batch is 1 and half is off, so
    the laptop does exactly what it did before. When the card runs out of memory the batch is halved and the same
    pictures are tried again; only a single picture that does not fit stops the run.
    """

    def __init__(self, model, numbers, device="cpu", size=PICTURE_SIZE, batch=1, half=False):
        self.model, self.numbers, self.device, self.size = model, numbers, device, size
        self.batch = max(1, int(batch))
        self.half = bool(half) and device != "cpu"
        self.precision = half_options(self.half)
        # The width a ball tile is looked at: the model's own picture width (the one it was trained at), so a
        # 640-pixel tile of a model trained at 1280 is enlarged twice and the ball with it. That is what the sahi
        # package did, and the tiles give the same boxes as they did with it.
        try:
            own = int((getattr(model, "overrides", None) or {}).get("imgsz") or 0)
        except (TypeError, ValueError):
            own = 0
        self.tile_size = own if 320 <= own <= 1920 else PICTURE_SIZE

    def run(self, pictures, size, per_frame=1, **options):
        """The model's results for a list of pictures, in order. per_frame: how many of these pictures cost as much
        as one full-size frame (4 for 640-pixel tiles beside 1280-wide frames), so a batch of tiles is bigger."""
        results = []
        start = 0
        while start < len(pictures):
            count = max(1, self.batch * per_frame)
            chunk = pictures[start:start + count]
            try:
                results.extend(self.model(chunk, imgsz=size, conf=DETECT_CONF, verbose=False, device=self.device,
                                          **self.precision, **options))
            except RuntimeError as error:
                if not out_of_memory(error) or self.batch <= 1:
                    raise
                self.batch = max(1, self.batch // 2)
                print(f"  The graphics card ran out of memory: now {self.batch} frame(s) at a time.", flush=True)
                try:
                    import torch
                    torch.cuda.empty_cache()
                except Exception:       # noqa: BLE001  nothing to empty
                    pass
                continue
            start += len(chunk)
        return results

    def warm_up(self):
        """The model's first run is slow. Do it once on a black picture so the speed shown is honest."""
        self.run([np.zeros((360, 640, 3), np.uint8)], self.size)

    def detect(self, frames):
        """One {kind: (boxes, confidences)} per frame."""
        # agnostic_nms: one box per person, so nobody is reported as both Player and Ref.
        return [split_by_kind(result, self.numbers) for result in self.run(frames, self.size, agnostic_nms=True)]

    def balls(self, tiles, size=None):
        """One (boxes, confidences) per tile picture: the Ball boxes only, in the tile's own pixels. This is what
        tiled_ball.Tiler looks at its tiles with: the same model as the full-frame pass, each tile at
        self.tile_size."""
        number = self.numbers.get("Ball")
        if number is None:
            return [(np.zeros((0, 4), np.float32), np.zeros(0, np.float32)) for _ in tiles]
        size = size or self.tile_size
        per_frame = max(1, round((self.size / size) ** 2))
        results = self.run(tiles, size, per_frame=per_frame, classes=[number])
        return [(result.boxes.xyxy.cpu().numpy(), result.boxes.conf.cpu().numpy()) for result in results]


def drop_inner_boxes(boxes, confs):
    """Remove the extra boxes the model draws inside another person's box.

    Go through the boxes from most to least confident and keep a box unless
    nearly all of it (INNER_FRACTION) lies inside a box we already kept.
    Without this one player is often counted twice and their ID jumps.
    """
    kept = []
    for i in np.argsort(-confs):
        x1, y1, x2, y2 = boxes[i]
        inner = False
        for k in kept:
            overlap_w = min(x2, boxes[k][2]) - max(x1, boxes[k][0])
            overlap_h = min(y2, boxes[k][3]) - max(y1, boxes[k][1])
            if overlap_w > 0 and overlap_h > 0 and overlap_w * overlap_h > INNER_FRACTION * (x2 - x1) * (y2 - y1):
                inner = True
        if not inner:
            kept.append(i)
    return boxes[kept], confs[kept]


def make_tracker(tracked_fps):
    """A ByteTrack tracker set up for the reduced frame rate (about 10 per second)."""
    import supervision as sv
    # supervision 0.30 prints a notice that ByteTrack will move to another package later.
    warnings.filterwarnings("ignore", category=FutureWarning)
    return sv.ByteTrack(
        frame_rate=tracked_fps,
        # ByteTrack adds 0.1 to this number before starting a new ID.
        track_activation_threshold=TRACK_START_CONF - 0.1,
        # ByteTrack counts this in "frames at 30 per second", so 30 * seconds.
        lost_track_buffer=30 * LOST_SECONDS,
        # We skip frames and the camera pans, so boxes move more between looks
        # than usual. 0.9 accepts a match with less overlap than the default 0.8.
        minimum_matching_threshold=0.9,
    )


def track(tracker, boxes, confs, id_map, state):
    """Give each box an ID that follows the person. Returns a list for tracks.json.

    The tracker counts from 1 every time the program starts. We hand out our own
    numbers from state["next_id"] instead, which is saved with every part, so IDs
    from before and after a --resume can never be the same.
    """
    import supervision as sv
    boxes, confs = drop_inner_boxes(boxes, confs)
    tracked = tracker.update_with_detections(sv.Detections(xyxy=boxes, confidence=confs))
    people = []
    for box, conf, tracker_id in zip(tracked.xyxy, tracked.confidence, tracked.tracker_id):
        tracker_id = int(tracker_id)
        if tracker_id not in id_map:
            id_map[tracker_id] = state["next_id"]
            state["next_id"] += 1
        people.append({"id": id_map[tracker_id], "bbox": round_box(box), "conf": round(float(conf), 3)})
    return people


def untracked(boxes, confs):
    """Hoop and ball boxes: no IDs, just the confident ones."""
    return [{"bbox": round_box(box), "conf": round(float(conf), 3)}
            for box, conf in zip(boxes, confs) if conf >= OBJECT_CONF]


def round_box(box):
    return [round(float(v), 1) for v in box]


# ---------------------------------------------------------------- annotated video

def open_video_writer(path, fps, size):
    """Start ffmpeg; we feed it raw pictures (size = width, height) and it writes an H.264 mp4."""
    command = [config.ffmpeg_path(), "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "%dx%d" % size, "-r", f"{fps:.3f}", "-i", "-",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(path)]
    # start_new_session keeps Ctrl+C away from ffmpeg so it can finish its file.
    return subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True)


def close_video_writer(writer):
    writer.stdin.close()
    if writer.wait() != 0:
        sys.exit("ffmpeg could not write the annotated video part. Run again with --resume.")


def draw(frame, record):
    """Shrink the frame to 1280 wide and draw the boxes and ID numbers on it."""
    scale = VIDEO_WIDTH / frame.shape[1]
    # Same shape as the game video, with an even number of rows (H.264 needs that).
    height = 2 * round(scale * frame.shape[0] / 2)
    picture = cv2.resize(frame, (VIDEO_WIDTH, height), interpolation=cv2.INTER_AREA)

    def box(item, colour, label, thickness=2):
        x1, y1, x2, y2 = [int(v * scale) for v in item["bbox"]]
        cv2.rectangle(picture, (x1, y1), (x2, y2), colour, thickness)
        if label:
            (w, h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(picture, (x1, y1 - h - 6), (x1 + w + 4, y1), colour, -1)
            cv2.putText(picture, label, (x1 + 2, y1 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)

    for item in record["hoops"]:
        box(item, HOOP_COLOUR, "hoop")
    for item in record["ball"]:
        box(item, BALL_COLOUR, "ball?", thickness=1)
    for item in record["refs"]:
        box(item, REF_COLOUR, "ref %d" % item["id"])
    for item in record["players"]:
        box(item, PLAYER_COLOUR, str(item["id"]))
    label = "frame %d" % record["frame"]
    (w, h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1)
    cv2.rectangle(picture, (6, 6), (14 + w, 18 + h), (0, 0, 0), -1)
    cv2.putText(picture, label, (10, 12 + h), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return picture


# ---------------------------------------------------------------- saved parts

def parts_dir(video):
    return config.data_dir(video) / "tracks_parts"


def video_parts_dir(video):
    return config.output_dir(video) / "tracked_parts"


def load_parts(video):
    """All saved parts, in order. Empty list if there are none."""
    folder = parts_dir(video)
    if not folder.exists():
        return []
    return [config.load_json(path) for path in sorted(folder.glob("part_*.json"))]


def save_part(video, part_number, frames, stride, next_id):
    parts_dir(video).mkdir(exist_ok=True)
    config.save_json(parts_dir(video) / ("part_%05d.json" % part_number),
                     {"stride": stride, "next_id": next_id, "frames": frames})


# ---------------------------------------------------------------- the main loop

def detector_for_run():
    """The model file this run finds players with.

    The detector the dashboard chose (config.detector_path()). On Colab only, when that file is not there (no trained
    detector and no player_detector.pt uploaded), the Colab base model config.COLAB_BASE_MODEL (yolov8m) is used
    instead, from the models folder or by name (Ultralytics downloads it on Colab). The laptop never falls back to it:
    there a missing detector stops with a plain message, and the laptop's own base stays config.LAPTOP_MODEL.
    """
    chosen = config.detector_path()
    if chosen.exists() or not config.on_colab():
        return chosen
    return config.MODELS_DIR / config.COLAB_BASE_MODEL


def run_size(model_path, imgsz=None):
    """The picture width this run uses: --imgsz when given (the Colab worker gives config.COLAB_IMGSZ), else the
    model's card, else 640. A width outside 320 to 1920 is ignored."""
    if imgsz and 320 <= int(imgsz) <= 1920:
        return int(imgsz)
    return picture_size_of(model_path)


def process_video(video, stride, max_frames, make_video, start_frame, next_id, part_number, imgsz=None):
    """Detect and track from start_frame on, saving a part every SAVE_EVERY frames.

    Returns True if the end of the video was reached.
    Only one frame is held in memory at a time.
    """
    from ultralytics import YOLO

    cap = cv2.VideoCapture(str(config.video_path(video)), cv2.CAP_FFMPEG)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    tracked_fps = fps / stride
    if start_frame > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    device = config.device()        # "cpu" on the laptop, the graphics card on Colab
    detector = detector_for_run()
    size = run_size(detector, imgsz)
    batch, half = config.detect_batch(device), config.half_precision(device)
    card = config.gpu_name(device)
    where = "the CPU" if device == "cpu" else f"the graphics card, {device} ({card})"
    how = "" if device == "cpu" else f", {batch} at a time{', half precision' if half else ''}"
    print(f"Loading the model {detector.name}... (running on {where}, pictures {size} wide{how}; "
          f"{config.cpu_count()} CPU cores)", flush=True)
    if card:
        print(config.gpu_advice(card), flush=True)
    # The Colab base model may not be in the models folder yet: then Ultralytics fetches it by its name.
    model = YOLO(str(detector) if detector.exists() else detector.name)
    numbers = class_numbers(model.names)
    unknown = [kind for kind, number in numbers.items() if number is None]
    if unknown:
        print(f"NOTE: the model {detector.name} has no class for {', '.join(unknown)}, so those boxes stay empty.", flush=True)
    finder = Detector(model, numbers, device, size, batch, half)
    finder.warm_up()
    tiler = None
    if config.on_colab() and config.COLAB_TILED_BALL:
        import tiled_ball            # Colab only
        tiler = tiled_ball.Tiler(finder.balls, config.COLAB_TILE_SKIP_CONF)
        print(f"Also looking for the ball in {tiled_ball.TILE}-pixel tiles ({int(tiled_ball.OVERLAP * 100)}% overlap, "
              f"each looked at {finder.tile_size} wide)"
              + ("." if config.COLAB_TILE_SKIP_CONF is None else
                 f", on the frames where the full picture shows no ball at least {config.COLAB_TILE_SKIP_CONF} sure."),
              flush=True)
    player_tracker = make_tracker(tracked_fps)
    ref_tracker = make_tracker(tracked_fps)
    player_ids, ref_ids = {}, {}
    state = {"next_id": next_id}

    frames = []          # the part being built (at most SAVE_EVERY small records)
    writer = None
    done = 0
    frame_index = start_frame
    finished = False
    started = last_print = time.time()

    def close_part():
        nonlocal frames, writer, part_number
        if writer is not None:
            close_video_writer(writer)      # the video part is complete before the data part is saved
            writer = None
        if frames:
            save_part(video, part_number, frames, stride, state["next_id"])
            part_number += 1
            frames = []

    while not stop_requested and not finished and (max_frames is None or done < max_frames):
        # Read the next few frames (finder.batch of them; 1 on the CPU), then look at them in one go.
        want = finder.batch if max_frames is None else min(finder.batch, max_frames - done)
        batch_frames = []
        while len(batch_frames) < want:
            ok, frame = cap.read()
            if not ok:
                finished = True
                break
            batch_frames.append((frame_index, frame))
            # Skip the frames in between without decoding them fully.
            for _ in range(stride - 1):
                cap.grab()
            frame_index += stride
        if not batch_frames:
            break

        pictures = [frame for _, frame in batch_frames]
        founds = finder.detect(pictures)
        if tiler is not None:
            for found, ball in zip(founds, tiler.add_balls(pictures, [found["Ball"] for found in founds])):
                found["Ball"] = ball

        # The tracking goes frame by frame, in order, exactly as when the frames were looked at one at a time.
        for (index, frame), found in zip(batch_frames, founds):
            record = {
                "frame": index,
                "players": track(player_tracker, *found["Player"], player_ids, state),
                "refs": track(ref_tracker, *found["Ref"], ref_ids, state),
                "ball": untracked(*found["Ball"]),
                "hoops": untracked(*found["Hoop"]),
            }
            frames.append(record)

            if make_video:
                picture = draw(frame, record)
                if writer is None:
                    video_parts_dir(video).mkdir(exist_ok=True)
                    writer = open_video_writer(video_parts_dir(video) / ("part_%05d.mp4" % part_number), tracked_fps,
                                               (picture.shape[1], picture.shape[0]))
                writer.stdin.write(picture.tobytes())

            done += 1
            if len(frames) >= SAVE_EVERY:
                close_part()

        now = time.time()
        if now - last_print >= 30:
            last_print = now
            speed = done / (now - started)
            at = batch_frames[-1][0]
            left = max(frame_count - at, 0) / stride / speed
            print(f"  frame {at} of {frame_count} ({100 * at / frame_count:.0f}%)"
                  f" | {speed:.2f} frames/sec | about {nice_time(left)} left", flush=True)

    close_part()
    cap.release()
    if tiler is not None:
        tiled_ball.report(video, tiler)
    seconds = time.time() - started
    if done:
        print(f"Processed {done} frames in {nice_time(seconds)} ({done / seconds:.2f} frames/sec).")
    return finished


def nice_time(seconds):
    if seconds < 90:
        return "%d sec" % seconds
    if seconds < 5400:
        return "%d min" % round(seconds / 60)
    return "%.1f hours" % (seconds / 3600)


# ---------------------------------------------------------------- final files

def check_video_opens(source):
    """Stop with a plain message if the file cannot be read as a video (a failed copy looks like this)."""
    cap = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
    ok = cap.isOpened() and cap.get(cv2.CAP_PROP_FPS) > 0 and cap.read()[0]
    cap.release()
    if not ok:
        sys.exit(f"{source} could not be opened as a video.\n"
                 "The file may be damaged: copy it to the clips folder again.")


def join_parts(video, stride, parts):
    """The saved parts as one dictionary, in the form of tracks.json."""
    cap = cv2.VideoCapture(str(config.video_path(video)), cv2.CAP_FFMPEG)
    tracks = {
        "video": str(video),
        "fps": round(cap.get(cv2.CAP_PROP_FPS), 3),
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "frame_count": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
        "stride": stride,
        "model": detector_for_run().name,
        # "V6": which detector version this was (the Home schedule's Model column). Before "frames", so it is in the
        # head of the file and can be read without parsing the frames.
        "model_version": config.detector_version_label(detector_for_run()),
        "frames": [record for part in parts for record in part["frames"]],
    }
    cap.release()
    return tracks


def clock(seconds):
    """75.3 -> "01:15"."""
    return "%02d:%02d" % (int(seconds) // 60, int(seconds) % 60)


def short_read_warning(tracks):
    """A warning text if the video stopped being readable well before its end, else None.

    Reading stops at the first frame that cannot be read. On a damaged file (the SD
    card has damaged files before) that can be in the middle of the game, and every
    later step would then quietly work on a shortened game.
    """
    reached = tracks["frames"][-1]["frame"] + tracks["stride"]
    missing_seconds = (tracks["frame_count"] - reached) / tracks["fps"]
    if missing_seconds <= SHORT_READ_SECONDS:
        return None
    return (f"The video could only be read up to {clock(reached / tracks['fps'])} of "
            f"{clock(tracks['frame_count'] / tracks['fps'])}, so everything after that is missing from the results. "
            f"The file may be damaged: copy it to the clips folder again, then run  "
            f"python src/main.py --video {tracks['video']} --force")


def write_video(video, part_files):
    """Join the video parts into outputs/<video>/tracked.mp4.

    Returns False only when the join itself failed; the parts must then be kept.
    """
    if not part_files or not all(path.exists() for path in part_files):
        print("No annotated video: some of this run was done with --no-video.")
        return True
    list_file = video_parts_dir(video) / "parts.txt"
    list_file.write_text("".join("file '%s'\n" % path.name for path in part_files))
    target = config.output_dir(video) / "tracked.mp4"
    # Joined under another name first, so a failed join cannot spoil an earlier tracked.mp4.
    unfinished = config.output_dir(video) / "tracked.part.mp4"
    command = [config.ffmpeg_path(), "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
               "-i", str(list_file), "-c", "copy", "-movflags", "+faststart", str(unfinished)]
    if subprocess.run(command).returncode != 0:
        unfinished.unlink(missing_ok=True)
        (video_parts_dir(video) / JOIN_FAILED).write_text("joining these parts into tracked.mp4 failed\n")
        print("Could not join the video parts into tracked.mp4 (is the disk full?).")
        print("They are kept in", video_parts_dir(video))
        print(f"To try the join again:  python src/detect_track.py --video {video} --resume")
        return False
    os.replace(unfinished, target)
    print(f"Wrote {target}")
    return True


def print_summary(tracks):
    frames = tracks["frames"]
    if not frames:
        print("No frames were processed.")
        return
    tracked_fps = tracks["fps"] / tracks["stride"]
    seen = {}       # player ID -> number of frames it appears in
    for record in frames:
        for player in record["players"]:
            seen[player["id"]] = seen.get(player["id"], 0) + 1
    ref_ids = {ref["id"] for record in frames for ref in record["refs"]}
    players_per_frame = sum(len(record["players"]) for record in frames) / len(frames)
    with_hoop = sum(1 for record in frames if record["hoops"])
    with_ball = sum(1 for record in frames if record["ball"])
    short = sum(1 for count in seen.values() if count < tracked_fps)

    print()
    print("Summary")
    print(f"  Frames looked at:     {len(frames)} (every {tracks['stride']} frames, "
          f"{len(frames) / tracked_fps:.0f} seconds of video)")
    print(f"  Players per frame:    {players_per_frame:.1f} on average")
    print(f"  Player ID numbers:    {len(seen)} (a real player gets a new number each time the tracker loses them)")
    if seen:
        print(f"  Typical ID lasts:     {statistics.median(seen.values()) / tracked_fps:.1f} seconds; "
              f"{short} of {len(seen)} last under 1 second")
    print(f"  Referee ID numbers:   {len(ref_ids)}")
    print(f"  Hoop found in:        {100 * with_hoop / len(frames):.0f}% of frames")
    print(f"  Ball box reported in: {100 * with_ball / len(frames):.0f}% of frames (often wrong - do not trust)")


def run(video, stride=config.FRAME_STRIDE, max_frames=None, make_video=True, resume=False, start_again=False, imgsz=None):
    """Do the whole step for one video. Returns the tracks (as in tracks.json).

    resume=True continues unfinished work. start_again=True allows a video whose
    detection is already finished to be done again from the first frame.
    imgsz: the picture width for the model (None: the model's card, else 640).
    """
    source = config.require_video(video)
    detector = detector_for_run()
    if not detector.exists() and not config.on_colab():
        sys.exit(f"Cannot find the model {detector}\nIs the models folder in place? (See README.md.) If the dashboard's "
                 "Settings name a model that was deleted, choose another one there.")
    check_video_opens(source)       # before the slow model load, not after it
    config.lock_video(video)

    parts = load_parts(video)
    tracks_file = config.data_dir(video) / "tracks.json"
    if parts and not resume:
        sys.exit(f"There is unfinished work saved for this video ({sum(len(p['frames']) for p in parts)} frames).\n"
                 f"Add --resume to continue it, or delete the folder {parts_dir(video)} to start again.")
    if tracks_file.exists() and not parts and resume:
        if (video_parts_dir(video) / JOIN_FAILED).exists():     # only the annotated video is still missing
            if write_video(video, sorted(video_parts_dir(video).glob("part_*.mp4"))):
                shutil.rmtree(video_parts_dir(video), ignore_errors=True)
        print(f"{tracks_file} is already finished. Nothing to resume.")
        return config.load_json(tracks_file)
    if tracks_file.exists() and not parts and not start_again:
        # Doing it again takes hours and gives every player new ID numbers, so it must be asked for.
        sys.exit(f"The detection of {video} is already finished ({tracks_file}). Nothing was done.\n"
                 f"To do it again from the first frame:  python src/main.py --video {video} --from detect\n"
                 "(every player then gets new ID numbers, so the later stages are done again too)")
    if parts and parts[0]["stride"] != stride:
        sys.exit(f"The saved work used --stride {parts[0]['stride']}. Resume with the same stride.")

    start_frame, next_id = 0, 1
    if parts:
        start_frame = parts[-1]["frames"][-1]["frame"] + stride
        next_id = parts[-1]["next_id"]
        print(f"Resuming {video} at frame {start_frame}. Players get new ID numbers from {next_id} on.")
    else:
        print(f"Tracking {video}, every {stride} frames.")
    part_count = len(parts)
    del parts       # keep memory free while the model runs

    # While the video is being processed, Ctrl+C means "finish this frame, save, stop".
    # Afterwards Ctrl+C goes back to normal so it still works in later steps.
    global stop_requested
    stop_requested = False
    old_int = signal.signal(signal.SIGINT, request_stop)
    old_term = signal.signal(signal.SIGTERM, request_stop)
    try:
        finished = process_video(video, stride, max_frames, make_video, start_frame, next_id, part_count, imgsz)
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)

    parts = load_parts(video)
    if not parts:
        # Nothing to write, and whatever was there before (a finished tracks.json) is left alone.
        if finished:
            sys.exit(f"No frame of {source} could be read. The file may be damaged: copy it to the clips folder again.")
        sys.exit("Stopped before any frame was processed. Nothing was changed. Run the same command again.")
    tracks = join_parts(video, stride, parts)

    if not finished:
        # tracks.json and tracked.mp4 are only written at the end of the video, so an
        # earlier finished result is never replaced by half a one.
        print(f"\nStopped before the end of the video. The {len(tracks['frames'])} frames done so far are saved")
        print("as unfinished work; tracks.json and tracked.mp4 are written when the end is reached.")
        print(f"To continue:  python src/detect_track.py --video {video} --stride {stride} --resume")
        print_summary(tracks)
        if stop_requested:
            sys.exit("Stopped by Ctrl+C. Progress is saved.")
        return tracks

    warning = short_read_warning(tracks)
    if warning:
        tracks["warning"] = warning     # stats.py repeats it under the stats table
    config.save_json(tracks_file, tracks)
    print(f"Wrote {tracks_file}")
    part_files = [video_parts_dir(video) / ("part_%05d.mp4" % number) for number in range(len(parts))]
    joined = write_video(video, part_files) if make_video else True
    # Everything is in the final files now, so the parts are no longer needed
    # (the video parts are kept if joining them failed).
    shutil.rmtree(parts_dir(video), ignore_errors=True)
    if joined:
        shutil.rmtree(video_parts_dir(video), ignore_errors=True)
    print_summary(tracks)
    if warning:
        print(f"\nWARNING: {warning}")
    return tracks


if __name__ == "__main__":
    args = parse_args()
    run(args.video, args.stride, args.max_frames, not args.no_video, args.resume, args.start_again, args.imgsz)
