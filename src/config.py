"""Shared paths, constants and small helpers for the basketball tracker.

Every stage imports this instead of hard-coding paths:

    import config
    tracks = config.load_json(config.data_dir(video) / "tracks.json")

What is in here
    PROJECT_ROOT, CLIPS_DIR, MODELS_DIR, DATA_DIR, OUTPUTS_DIR, CROPS_DIR   folders
    ROSTER_PATH, DEFAULT_VIDEO                                              files
    PLAYER_MODEL, YOLOV8N_MODEL          model weight files
    LAPTOP_MODEL, COLAB_BASE_MODEL       the small base model for the laptop, the bigger one for Colab
    LAPTOP_IMGSZ, COLAB_IMGSZ            picture width the detector runs at: 640 on the laptop, 1280 on Colab
    COLAB_TILED_BALL                     on Colab, also look for the ball in 640-pixel tiles
    COLAB_TILE_SKIP_CONF                 None = tile every frame; a number skips frames whose ball is already that sure
    gpu_name(), cpu_count()              "Tesla T4, 15 GB" and how many CPU cores, for the run log
    gpu_tier(), gpu_advice()             which of Colab's cards this is (G4, A100, L4, T4) and which to pick next
    detect_batch(), half_precision()     how many pictures go to the graphics card at once, and in half precision
    on_colab()                           True inside the Colab worker (it sets HOOPS_ON_COLAB=1)
    detector_path()                      the model the pipeline finds players with (the dashboard's choice)
    CLASS_NAMES                          class numbers of the downloaded player model
    FRAME_STRIDE                         look at every 3rd frame by default
    COURT_LENGTH_FT, COURT_WIDTH_FT      court size in feet (change for your gym)

    video_path(video)     full path of a video given as "clips/test.mp4"
    require_video(video)  the same, but stop with a plain message if the file is not there
    video_stem(video)     "clips/test.mp4" -> "test"
    data_dir(video)       data/<stem>/     (created if missing)
    output_dir(video)     outputs/<stem>/  (created if missing)
    lock_video(video)     stop if another program is already working on this video
    load_json(path)       read a JSON file; stop with a plain message if it is damaged
    save_json(path, obj)  write a JSON file safely and check it by reading it back
    require_file(path, command)   stop with a plain message if an input is missing
    ffmpeg_path()         the ffmpeg program that comes with imageio-ffmpeg
    device()              "cpu" on the laptop, "cuda:0" on a computer with a graphics card (Colab)

The big folders (clips, models, data, outputs, crops) live outside the code. On Linux the five names in the
project folder are links to them (see README.md). On Windows they are plain folders inside one data root named
in folders.json next to README.md (default <project>/data-root); the videos folder may be on another drive.
"""
import json
import os
import re
import sys
from pathlib import Path

import locks

# Nothing here may talk to the internet. Ultralytics (the detector library) checks whether it is online when it
# is imported; this setting makes it skip that check. Every module imports config before the detector.
os.environ.setdefault("YOLO_OFFLINE", "1")
# A model file (.pt) is a Python "pickle": opened the usual way, it can run whatever code it holds. This setting
# makes the detector library open every model the safe way (only the known model classes are allowed), so a model
# file from the wrong place cannot run anything. The project's own models all open this way.
os.environ.setdefault("ULTRALYTICS_SAFE_LOAD", "1")

# The repo folder, worked out from where this file is, so scripts work from any folder.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

ON_WINDOWS = os.name == "nt"
ARCHIVE_FILE = "archived.json"       # in data/<stem>/ while the game's heavy files are on Google Drive (archive.py)

# Windows cannot send a program Ctrl+C from outside. The dashboard stops a job with Ctrl+Break instead
# (dash_common.stop_job); this turns it into the same KeyboardInterrupt, so a stage saves its progress the way
# it does on Ctrl+C. Only the main thread may set this, which is where every program imports config.
if ON_WINDOWS:
    import signal as _signal

    def _ctrl_break(signal_number, frame):
        raise KeyboardInterrupt

    try:
        _signal.signal(_signal.SIGBREAK, _ctrl_break)
    except (ValueError, AttributeError):
        pass

# folders.json (next to README.md, never in git) names where the data lives:
#   {"data_root": "C:\\HoopsTracker\\data-root", "videos": "E:\\hoops-videos"}
# "data_root" holds the folders models, data, outputs and crops (and clips, unless "videos" names another folder
# for the game videos). The Settings screen (Storage) writes this file; a change is used at the next start.
FOLDERS_FILE = PROJECT_ROOT / "folders.json"
DATA_ROOT_NAME = "data-root"


def read_folders():
    """The contents of folders.json: {} when it is missing or unreadable (the defaults are used then)."""
    try:
        with open(FOLDERS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def default_data_root():
    """Where the data is when folders.json names nothing: on Linux the project folder itself (the five names
    there are links, see README.md); on Windows the plain folder <project>/data-root."""
    return PROJECT_ROOT / DATA_ROOT_NAME if ON_WINDOWS else PROJECT_ROOT


def data_folders(saved=None):
    """The data root and the five folders, from folders.json (or `saved`): {"root", "clips", "models", ...}."""
    saved = read_folders() if saved is None else saved
    root = Path(str(saved.get("data_root") or "").strip() or default_data_root())
    clips = Path(str(saved.get("videos") or "").strip() or root / "clips")
    return {"root": root, "clips": clips, "models": root / "models", "data": root / "data",
            "outputs": root / "outputs", "crops": root / "crops"}


_folders = data_folders()
DATA_ROOT = _folders["root"]
CLIPS_DIR = _folders["clips"]
MODELS_DIR = _folders["models"]
DATA_DIR = _folders["data"]
OUTPUTS_DIR = _folders["outputs"]
CROPS_DIR = _folders["crops"]


def ensure_data_folders():
    """On Windows, make the data root and its folders if they are not there yet (an empty start must work).

    Nothing is made on Linux (the five names in the project folder are links the coach made), and a videos
    folder outside the data root is never made: if that drive is unplugged, the pages say so instead.
    """
    if not ON_WINDOWS or DATA_ROOT == PROJECT_ROOT:
        return
    for folder in (DATA_ROOT, MODELS_DIR, DATA_DIR, OUTPUTS_DIR, CROPS_DIR, CLIPS_DIR):
        if folder == CLIPS_DIR and DATA_ROOT not in folder.parents:
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

ROSTER_PATH = PROJECT_ROOT / "roster.json"
DEFAULT_VIDEO = "clips/test.mp4"

# Basketball-trained model: finds players, referees, hoop (and, unreliably, the ball).
PLAYER_MODEL = MODELS_DIR / "player_detector.pt"
# The base models. The project began CPU-only, so everything pointed at the smallest one. Now there are two:
# LAPTOP_MODEL is the only base the laptop ever loads (any detect that runs on the laptop, Try on a clip included);
# COLAB_BASE_MODEL is what the training notebook starts from ("Fresh model") and what a game processed on Colab falls
# back to when no trained detector is there. Nothing on the laptop path opens the Colab one.
LAPTOP_MODEL = "yolov8n.pt"
COLAB_BASE_MODEL = "yolov8m.pt"
# Official small model: fast, but only knows "person" (and "sports ball").
YOLOV8N_MODEL = MODELS_DIR / LAPTOP_MODEL

# Picture width the detector runs at. The ball is about 10 pixels wide at 640, so on Colab (a graphics card) the
# frames are shrunk only to 1280. The laptop stays at 640: 1280 is about four times slower per frame on a CPU.
LAPTOP_IMGSZ = 640
COLAB_IMGSZ = 1280
# On Colab only: also look for the ball in 640-pixel tiles of the frame, which keeps a small ball at its own size
# (src/tiled_ball.py).
COLAB_TILED_BALL = True
# None: the tiles of EVERY frame are looked at, so no ball the tiles could find is lost (the default: quality first).
# A number (0.4, say) skips the tiles of a frame whose full-frame ball is already that sure. That is faster (the
# full-frame pass already had a ball box in 65% and 76% of the frames of the first two tiled games), but a second
# ball candidate the tiles would have added on those frames is then not there.
COLAB_TILE_SKIP_CONF = None
# The highest jersey number in the coach's league. A number read above it is never given to a player: it is set
# aside in jerseys.json ("out_of_range") and the pages highlight it for review. HOOPS_MAX_JERSEY overrides it.
# web/app.js has the same number (MAX_JERSEY) for the pages; tests/test_jersey_range.py keeps the two the same.
try:
    MAX_JERSEY_NUMBER = int(os.environ.get("HOOPS_MAX_JERSEY", "").strip() or 50)
except ValueError:
    MAX_JERSEY_NUMBER = 50
# The graphics cards Colab offers, best first for a game: how many frames the detector looks at in one go on each.
# Colab decides which card a session gets (Runtime > Change runtime type); the code cannot choose, it finds out which
# one it was given (gpu_tier) and sets itself up for it. A card not in the list is set up by its memory (GPU_BATCH).
# The CPU always takes one frame at a time, exactly as before. HOOPS_BATCH overrides the number. When a card still
# runs out of memory the detect stage halves the number by itself and carries on.
#   (name in Colab's menu, words found in the card's own name, frames at a time)
GPU_TIERS = [
    ("G4", ("rtx pro 6000", "rtx 6000", "blackwell"), 32),      # 96 GB, the fastest offered below the H100
    ("H100", ("h100",), 32),
    ("A100", ("a100",), 16),                                    # 40 or 80 GB
    ("L4", ("l4",), 8),                                         # 24 GB
    ("T4", ("t4",), 8),                                         # 16 GB, the slowest
]
# The order to try them in, in Colab's menu, when one is not to be had.
GPU_ORDER = ["G4", "A100", "L4", "T4"]
GPU_BATCH = [(70, 32), (30, 16), (12, 8), (0, 4)]          # for a card not named above: (memory in GB from, frames)

# Packages only the Colab notebooks install (their %pip lines name the same ones). requirements.txt, the laptop's
# list, never has them, and nothing the laptop runs imports them. The tests stand in for them.
COLAB_PACKAGES = {
    "autodistill": "autodistill>=0.1",                           # auto_label.ipynb: Label assist
    "autodistill-grounding-dino": "autodistill-grounding-dino>=0.1",
}

# Class numbers used by player_detector.pt. (detect_track.py matches classes by NAME, so a model
# trained by the dashboard, with other numbers and "Referee" for "Ref", works the same way.)
CLASS_NAMES = {0: "Ball", 1: "Clock", 2: "Hoop", 3: "Overlay", 4: "Player", 5: "Ref", 6: "Scoreboard"}


def on_colab():
    """True when this program runs inside the Colab worker (colab_worker.py sets HOOPS_ON_COLAB=1 for main.py)."""
    return os.environ.get("HOOPS_ON_COLAB", "").strip() == "1"


def detector_path():
    """The model the pipeline finds players with: models/<detector_model> as the dashboard's settings say.

    The Settings and Models screens write "detector_model" into data/_dashboard/settings.json
    ("Use this one"). Nothing saved, or no settings file at all, means PLAYER_MODEL, so a laptop
    without the dashboard behaves as it always did. A name that is not a plain .pt file name
    is ignored. The file itself may be missing: detect_track.py then stops with a plain message.

    One game may have its own model (data/<video>/detector.json, chosen on its Pipeline tab): whoever starts main.py
    for that game puts the name in the HOOPS_DETECTOR setting of the run (detector_env), and it wins here.
    """
    chosen = os.environ.get("HOOPS_DETECTOR", "")
    if plain_model_name(chosen):
        return MODELS_DIR / chosen
    try:
        with open(DATA_DIR / "_dashboard" / "settings.json", "r", encoding="utf-8") as f:
            name = str(json.load(f).get("detector_model") or "").strip()
    except (OSError, ValueError, AttributeError):
        name = ""
    if plain_model_name(name):
        return MODELS_DIR / name
    return PLAYER_MODEL


# data/<video>/camera.json {"camera": "xbotgo" | "veo"}: the camera this game was filmed with, picked in the court
# set-up before the lines are marked (each shows the court's lines a little differently). Kept with the game and
# sent to Colab with the court files. It changes the marking guidance; no stage changes its results by it.
CAMERA_FILE = "camera.json"
CAMERAS = {"xbotgo": "XbotGo", "veo": "Veo"}
GAME_DETECTOR_FILE = "detector.json"   # data/<video>/detector.json {"model": "detector_v8.pt"}: this game's own model


def plain_model_name(name):
    """True for a plain model file name like "detector_v8.pt" (no folders)."""
    name = str(name or "")
    return bool(name) and name.endswith(".pt") and "/" not in name and "\\" not in name and name not in (".pt", "..pt")


def game_detector(video):
    """The model file name this game was given on its Pipeline tab, or "" (none: the usual model)."""
    try:
        with open(data_dir(video) / GAME_DETECTOR_FILE, "r", encoding="utf-8") as f:
            name = str(json.load(f).get("model") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""
    return name if plain_model_name(name) else ""


def detector_env(video):
    """{"HOOPS_DETECTOR": name} for a run of main.py on this game when it has its own model and the file is here;
    {} otherwise (the run then uses the usual model)."""
    name = game_detector(video)
    return {"HOOPS_DETECTOR": name} if name and (MODELS_DIR / name).is_file() else {}

def detector_version_label(model_path):
    """The short version label of a detector file: "V6". From the card next to it (<name>.json, "dataset_version":
    the dataset version it was trained from), else from a name like detector_v6.pt; "" when neither says."""
    path = Path(model_path)
    try:
        with open(path.with_suffix(".json"), "r", encoding="utf-8") as f:
            number = json.load(f).get("dataset_version")
    except (OSError, ValueError, AttributeError):
        number = None
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        return f"V{number}"
    found = re.match(r"detector_v(\d+)", path.stem)
    return f"V{int(found.group(1))}" if found else ""


# The jersey digits model (colab/train_jerseys.ipynb): models/jersey_v<N>.pt, trained on our own players' crops.
# jersey_id.py reads our team's numbers with the newest one and keeps EasyOCR for the opponent.
JERSEY_MODEL_PREFIX = "jersey_v"
JERSEY_CROP_SIZE = 64          # the crops it is trained on and reads, in pixels (square)
# Models in models/ that are not player detectors (kept off the detector lists of the Models screen).
SIDE_MODEL_PREFIXES = ("jersey_v", "net_v", "court_keypoints_v")


def is_side_model(name):
    """True for a models/ file that is not a player detector: the jersey digits, net or court landmark models."""
    return str(name).startswith(SIDE_MODEL_PREFIXES)


def numbered_models(prefix, folder=None):
    """[(N, path)] of models/<prefix><N>.pt, oldest first."""
    folder = folder or MODELS_DIR
    found = []
    for path in folder.glob(f"{prefix}*.pt") if folder.is_dir() else []:
        tail = path.stem[len(prefix):]
        if tail.isdigit():
            found.append((int(tail), path))
    return sorted(found)


def jersey_model_path():
    """The newest models/jersey_v<N>.pt, or None when there is none (then EasyOCR reads every number)."""
    found = numbered_models(JERSEY_MODEL_PREFIX)
    return found[-1][1] if found else None


# Look at every 3rd frame (about 10 per second). Every frame would take 3x as long.
FRAME_STRIDE = 3

# US high school court. Change these two numbers if your court is a different size.
COURT_LENGTH_FT = 84
COURT_WIDTH_FT = 50

# Shown whenever one of the data folders cannot be reached.
if ON_WINDOWS:
    SD_CARD_HELP = ("The data folders are named in folders.json (Settings > Storage). Check in Windows Explorer\n"
                    "that the folder is still there and has not been renamed or moved. Videos on a removable\n"
                    "drive (E:) need that drive plugged in.")
else:
    SD_CARD_HELP = ("That folder is a link to the data folder (ls -l shows where it points), and the folder\n"
                    "it points to cannot be reached. If the data was moved, make the links again: see\n"
                    "\"If a data folder cannot be reached\" in README.md. Data on a removable drive (D:)\n"
                    "has to be attached first:  sudo mount -t drvfs D: /mnt/d")

# The video locks this program holds (see lock_video).
_video_locks = {}


def local_path(text):
    """A path saved or typed on the other side of WSL, as this computer spells it.

    On Windows "/mnt/g/My Drive/Hoops Tracker" becomes "G:\\My Drive\\Hoops Tracker"; on Linux (WSL) "G:\\My Drive"
    becomes "/mnt/g/My Drive". Any other path is returned as it is, so a settings file copied from the WSL copy
    works on Windows and the other way round.
    """
    text = str(text or "").strip().strip('"')
    if ON_WINDOWS:
        match = re.match(r"^/mnt/([a-zA-Z])(/.*)?$", text)
        if match:
            return f"{match.group(1).upper()}:" + (match.group(2) or "/").replace("/", "\\")
    elif re.match(r"^[A-Za-z]:[\\/]", text):
        return f"/mnt/{text[0].lower()}/" + text[3:].replace("\\", "/")
    return text


def video_path(video):
    """Full path of a video. "clips/test.mp4" means that file in the clips (videos) folder, wherever that is."""
    path = Path(video)
    if path.is_absolute():
        return path
    if path.parts and path.parts[0] == "clips":
        return CLIPS_DIR.joinpath(*path.parts[1:])
    return PROJECT_ROOT / path


def require_video(video):
    """Full path of a video. Stops with a plain message (not a traceback) if the file is not there."""
    path = video_path(video)
    if not path.parent.is_dir():
        sys.exit(f"Cannot reach the folder {path.parent}\n{SD_CARD_HELP}")
    if not path.exists():
        sys.exit(f"Cannot find the video {path}\nCheck the file name (the videos are in the clips folder).")
    return path


def video_stem(video):
    """File name without folder or extension: "clips/test.mp4" -> "test"."""
    return Path(video).stem


def card_folder(top, video):
    """The folder <top>/<stem>/ for one video, created if missing.

    top itself (data, outputs) is never created here (on Linux it is a link to the data folder, on Windows
    the dashboard makes it at start): if it cannot be reached the data folder is missing, and we say so.
    """
    if not top.is_dir():
        sys.exit(f"Cannot reach the folder {top}\n{SD_CARD_HELP}")
    folder = top / video_stem(video)
    folder.mkdir(exist_ok=True)
    return folder


def data_dir(video):
    """Folder for this video's data files (data/<stem>/). Created if missing."""
    return card_folder(DATA_DIR, video)


def crops_dir(video):
    """Folder for this video's jersey check pictures (crops/<stem>/). Created if missing."""
    return card_folder(CROPS_DIR, video)


def output_dir(video):
    """Folder for this video's output videos and pictures (outputs/<stem>/). Created if missing."""
    return card_folder(OUTPUTS_DIR, video)


def lock_video(video):
    """Stop if another program is already working on this video.

    Two long jobs on one video would overwrite each other's saved progress, and the
    laptop does not have the memory for two models. The lock is an empty file in the
    computer's temp folder (locks.video_lock_path) that this program holds on to; it is
    let go when the program ends, however it ends. Asking twice in one program is harmless.
    """
    stem = video_stem(video)
    if stem in _video_locks:
        return
    held = locks.acquire(locks.video_lock_path(stem), wait=False)
    if held is None:
        sys.exit(f"Another run on {video} is already going, probably in another terminal.\n"
                 "Let it finish (or stop it there with Ctrl+C), then run this again.")
    _video_locks[stem] = held


def load_json(path):
    """Read a JSON file and return its contents.

    Stops with a plain message if the file is damaged (cut short or full of rubbish),
    which a failing SD card did to files before.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        sys.exit(f"{path} is damaged and cannot be read.\n"
                 "Delete that file, then run  python src/main.py --video <your video>  again:\n"
                 "it makes the file again, or tells you which step to redo.")


def save_json(path, obj, indent=None):
    """Write obj to a JSON file safely.

    A failing SD card corrupted files before, so: write to a temporary file first,
    rename it into place (an interrupted write can never leave a half-written
    file under the real name), then read it back and check it is what we wrote.
    Use indent=2 for small files a person may want to read.
    """
    path = Path(path)
    text = json.dumps(obj, indent=indent)
    temp = path.with_name(path.name + ".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
    with open(path, "r", encoding="utf-8") as f:
        if f.read() != text:
            raise IOError(f"{path} did not read back the same as it was written. "
                          "The disk may be failing; run the command again.")


def require_file(path, command):
    """Stop with a plain message (not a traceback) if an input file is missing.

    command is the earlier step that makes the file, for example
    "python src/detect_track.py --video clips/test.mp4".
    """
    if not Path(path).exists():
        sys.exit(f"Cannot find {path}\nRun this first:  {command}")


def device():
    """Where the two models run: "cpu" on the laptop, "cuda:0" on a computer with a graphics card.

    The environment variable HOOPS_DEVICE decides: "auto" (the default) takes the graphics
    card when torch can see one, else the CPU; "cpu" forces the CPU even when there is a
    graphics card. On the laptop there is no graphics card, so nothing changes there.
    """
    wanted = os.environ.get("HOOPS_DEVICE", "").strip().lower() or "auto"
    if wanted != "auto":
        return wanted
    import torch
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def gpu_memory_gb(which=None):
    """The memory of the graphics card in GB (0 when there is none)."""
    which = which or device()
    if which == "cpu":
        return 0.0
    try:
        import torch
        return torch.cuda.get_device_properties(which).total_memory / 2 ** 30
    except Exception:           # noqa: BLE001  no card after all, or a torch without graphics card support
        return 0.0


def gpu_name(which=None):
    """The graphics card in words for the run log: "Tesla T4, 15 GB"; "" on the CPU."""
    which = which or device()
    if which == "cpu":
        return ""
    try:
        import torch
        return f"{torch.cuda.get_device_name(which)}, {gpu_memory_gb(which):.0f} GB"
    except Exception:           # noqa: BLE001
        return "unknown graphics card"


def cpu_count():
    """How many CPU cores this program may use (Colab: 2 on a standard machine, 8 with High-RAM)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def gpu_tier(name=None):
    """Which of Colab's cards this is, by its name in Colab's menu: "G4", "A100", "L4", "T4" (or "H100"); "" for
    the CPU or a card not in GPU_TIERS. `name` is the card's own name ("Tesla T4", "NVIDIA L4", "NVIDIA A100-SXM4-40GB",
    "NVIDIA RTX PRO 6000 Blackwell Server Edition"); default: the card this program runs on."""
    if name is None:
        name = gpu_name()
    words = " " + "".join(c if c.isalnum() else " " for c in str(name).lower()) + " "
    for tier, keys, _ in GPU_TIERS:
        if any(f" {key} " in words or (" " in key and key in words) for key in keys):
            return tier
    return ""


def gpu_advice(name=None):
    """One or two plain sentences for the run log and the notebook: which card this session has, and which to pick
    next time for a faster run (the order GPU_ORDER). "" on the CPU."""
    if name is None:
        name = gpu_name()
    if not name:
        return ""
    tier = gpu_tier(name)
    order = ", then ".join(GPU_ORDER)
    if not tier:
        return f"Graphics card: {name}. It is not one of the cards this was tuned for ({order}); it is set up by its memory."
    if tier not in GPU_ORDER or GPU_ORDER.index(tier) == 0:
        return f"Graphics card: {name} (Colab's {tier}). That is the fastest one to pick."
    better = GPU_ORDER[:GPU_ORDER.index(tier)]
    return (f"Graphics card: {name} (Colab's {tier}). It works, but a game is faster on "
            f"{' or '.join(better)}: in Colab, Runtime > Change runtime type, and try them in this order: {order}.")


def detect_batch(which=None):
    """How many frames the detector looks at in one go: 1 on the CPU; on a graphics card the number of its row in
    GPU_TIERS, or by its memory (GPU_BATCH) for a card not named there. The environment variable HOOPS_BATCH (a whole
    number from 1 up) overrides it."""
    asked = os.environ.get("HOOPS_BATCH", "").strip()
    if asked.isdigit() and int(asked) >= 1:
        return int(asked)
    which = which or device()
    if which == "cpu":
        return 1
    tier = gpu_tier(gpu_name(which))
    for name, _, batch in GPU_TIERS:
        if name == tier:
            return batch
    memory = gpu_memory_gb(which)
    return next(batch for least, batch in GPU_BATCH if memory >= least)


def half_precision(which=None):
    """True on a graphics card: the models then work in half precision (16-bit numbers), which is about twice as
    fast on Colab's cards and finds the same boxes to within a rounding. HOOPS_HALF=0 turns it off."""
    which = which or device()
    return which != "cpu" and os.environ.get("HOOPS_HALF", "").strip() != "0"


def ffmpeg_path():
    """Path of the ffmpeg program bundled with imageio-ffmpeg (there is no system ffmpeg)."""
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()
