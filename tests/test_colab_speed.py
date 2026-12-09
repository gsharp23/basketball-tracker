"""The Colab speed-up: the same results, sooner.

    - the detector looks at several frames in one go, in half precision, and halves the number when the graphics card
      runs out of memory (detect_track.Detector)
    - the code finds out which of Colab's cards it was given (G4, A100, L4, T4) and sets itself up for it; with no
      card the notebook and the worker stop instead of running for days on the CPU
    - the court stage matches details on the graphics card (the same pairs as on the CPU)
    - the game video is read in a background thread (frame_reader): the same frames, in order
    - the top-down video can be left out, and the stage still counts as done
"""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config            # noqa: E402
import court_mapper      # noqa: E402
import detect_track      # noqa: E402
import frame_reader      # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NUMBERS = {"Player": 2, "Ref": 1, "Ball": 0, "Hoop": 3}


class Tensor:
    def __init__(self, values):
        self.values = np.array(values, np.float32)

    def cpu(self):
        return self

    def numpy(self):
        return self.values


class FakeModel:
    """Stands in for the YOLO model: one result per picture, a Ball box whose x says which picture it was (the
    picture's top-left pixel), so the order of the results can be checked. Remembers every call."""
    overrides = {"imgsz": 1280}

    def __init__(self, fits=None):
        self.calls = []
        self.fits = fits            # more pictures than this in one call: "CUDA out of memory"

    def __call__(self, pictures, **options):
        self.calls.append((len(pictures), options))
        if self.fits is not None and len(pictures) > self.fits:
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        results = []
        for picture in pictures:
            tag = float(picture[0, 0, 0])
            boxes = SimpleNamespace(xyxy=Tensor([[tag, 0, tag + 5, 5], [50, 50, 90, 150]]),
                                    conf=Tensor([0.5, 0.9]), cls=Tensor([0, 2]))
            results.append(SimpleNamespace(boxes=boxes))
        return results


def pictures(count):
    return [np.full((8, 8, 3), number, np.uint8) for number in range(count)]


def test_frames_go_to_the_model_in_batches_and_come_back_in_order():
    model = FakeModel()
    finder = detect_track.Detector(model, NUMBERS, "cuda:0", 1280, batch=4, half=True)
    found = finder.detect(pictures(10))
    assert [count for count, _ in model.calls] == [4, 4, 2]
    assert [frame["Ball"][0][0][0] for frame in found] == list(range(10))           # frame by frame, in order
    assert all(len(frame["Player"][0]) == 1 and len(frame["Ref"][0]) == 0 for frame in found)
    options = model.calls[0][1]
    assert options["imgsz"] == 1280 and options["agnostic_nms"] is True and options["conf"] == detect_track.DETECT_CONF
    assert options.get("quantize") == 16 or options.get("half") is True             # half precision, by either name


def test_the_laptop_still_takes_one_frame_at_a_time_in_full_precision(monkeypatch):
    monkeypatch.delenv("HOOPS_BATCH", raising=False)
    monkeypatch.delenv("HOOPS_HALF", raising=False)
    assert config.detect_batch("cpu") == 1 and config.half_precision("cpu") is False
    model = FakeModel()
    finder = detect_track.Detector(model, NUMBERS, "cpu", 640, batch=config.detect_batch("cpu"), half=True)
    finder.detect(pictures(3))
    assert [count for count, _ in model.calls] == [1, 1, 1]
    assert "quantize" not in model.calls[0][1] and "half" not in model.calls[0][1]


def test_out_of_memory_halves_the_batch_and_loses_no_frame(capsys):
    model = FakeModel(fits=2)
    finder = detect_track.Detector(model, NUMBERS, "cuda:0", 1280, batch=8, half=True)
    found = finder.detect(pictures(7))
    assert [frame["Ball"][0][0][0] for frame in found] == list(range(7))
    assert finder.batch == 2                                                        # 8 -> 4 -> 2, and it stays there
    assert "ran out of memory" in capsys.readouterr().out
    one = detect_track.Detector(FakeModel(fits=0), NUMBERS, "cuda:0", 1280, batch=1)
    with pytest.raises(RuntimeError):                                               # one picture that does not fit
        one.detect(pictures(1))
    other = detect_track.Detector(FakeModel(), NUMBERS, "cuda:0", 1280, batch=4)
    other.model = lambda pictures, **options: (_ for _ in ()).throw(RuntimeError("something else"))
    with pytest.raises(RuntimeError, match="something else"):                       # other errors are not swallowed
        other.detect(pictures(2))


def test_ball_tiles_are_looked_at_the_models_own_width_and_only_for_balls():
    model = FakeModel()
    finder = detect_track.Detector(model, NUMBERS, "cuda:0", 1280, batch=4)
    assert finder.tile_size == 1280             # a 640 tile of a 1280 model is enlarged twice, as sahi did
    balls = finder.balls(pictures(6))
    assert [count for count, _ in model.calls] == [4, 2]
    assert model.calls[0][1]["imgsz"] == 1280 and model.calls[0][1]["classes"] == [0]
    assert len(balls) == 6 and balls[3][0].shape == (2, 4)
    model.overrides = {}
    assert detect_track.Detector(model, NUMBERS, "cpu", 640).tile_size == 640
    none = detect_track.Detector(model, dict(NUMBERS, Ball=None), "cpu", 640)
    assert [len(boxes) for boxes, _ in none.balls(pictures(2))] == [0, 0]


CARDS = {"Tesla T4, 15 GB": ("T4", 8), "NVIDIA L4, 22 GB": ("L4", 8), "NVIDIA A100-SXM4-40GB, 40 GB": ("A100", 16),
         "NVIDIA A100-SXM4-80GB, 80 GB": ("A100", 16), "NVIDIA RTX PRO 6000 Blackwell Server Edition, 95 GB": ("G4", 32)}


def test_each_of_colabs_cards_is_known_and_set_up(monkeypatch):
    monkeypatch.delenv("HOOPS_BATCH", raising=False)
    assert config.GPU_ORDER == ["G4", "A100", "L4", "T4"]
    for name, (tier, batch) in CARDS.items():
        assert config.gpu_tier(name) == tier
        monkeypatch.setattr(config, "gpu_name", lambda which=None, name=name: name)
        assert config.detect_batch("cuda:0") == batch
    assert config.gpu_tier("Tesla V100-SXM2-16GB, 16 GB") == "" and config.gpu_tier("") == ""
    # a card not in the list: by its memory
    monkeypatch.setattr(config, "gpu_name", lambda which=None: "Some New Card, 48 GB")
    monkeypatch.setattr(config, "gpu_memory_gb", lambda which=None: 48.0)
    assert config.detect_batch("cuda:0") == 16
    monkeypatch.setenv("HOOPS_BATCH", "3")
    assert config.detect_batch("cuda:0") == 3 and config.detect_batch("cpu") == 3


def test_the_log_says_which_card_this_is_and_which_to_pick_next():
    t4 = config.gpu_advice("Tesla T4, 15 GB")
    assert "Colab's T4" in t4 and "G4 or A100 or L4" in t4 and "G4, then A100, then L4, then T4" in t4
    assert "faster on G4" in config.gpu_advice("NVIDIA A100-SXM4-40GB, 40 GB")
    assert "fastest" in config.gpu_advice("NVIDIA RTX PRO 6000 Blackwell Server Edition, 95 GB")
    assert config.gpu_advice("") == ""
    source = (ROOT / "src" / "detect_track.py").read_text(encoding="utf-8")
    assert "config.gpu_advice(card)" in source and "config.cpu_count()" in source


def test_with_no_graphics_card_the_worker_and_the_notebook_stop(tmp_path, monkeypatch):
    import colab_worker
    monkeypatch.setattr(config, "device", lambda: "cpu")
    for name in ("CLIPS_DIR", "MODELS_DIR", "DATA_DIR", "OUTPUTS_DIR", "CROPS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name.lower())
    drive = tmp_path / "drive"
    (drive / "inbox").mkdir(parents=True)
    (drive / "inbox" / "game.mp4").write_bytes(b"not a video")
    assert colab_worker.run(drive, once=True, need_gpu=True) == 2
    log = (drive / "worker.log").read_text(encoding="utf-8")
    assert "no graphics card" in log and "G4, A100, L4, T4" in log
    assert not (drive / "outbox" / "game").exists()                                 # the game was not touched
    notebook = json.loads((ROOT / "colab" / "process_games.ipynb").read_text(encoding="utf-8"))
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert "if not torch.cuda.is_available():\n    raise RuntimeError(" in code
    assert code.index("raise RuntimeError(") < code.index("colab_worker.py")        # before the worker starts
    assert "--need-gpu" in code and "config.gpu_advice()" in code
    words = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "markdown")
    assert "G4, then A100, then L4, then T4" in words


def test_matching_on_the_graphics_card_gives_the_same_pairs_as_the_cpu():
    torch = pytest.importorskip("torch")
    del torch
    rng = np.random.default_rng(1)
    b = rng.integers(0, 256, (400, 128)).astype(np.float32)
    # A: noisy copies of some of B's details (clear matches), some unrelated ones, and exact ties.
    a = np.vstack([np.clip(b[:150] + rng.integers(-6, 7, (150, 128)), 0, 255), rng.integers(0, 256, (100, 128)), b[200:210]])
    a = a.astype(np.float32)
    cpu = court_mapper.clear_pairs_cpu(a, b)
    card = court_mapper.clear_pairs_card(a, b, "cpu")          # the same code as on the card, run on the CPU here
    assert len(cpu[0]) >= 150
    assert np.array_equal(cpu[0], card[0]) and np.array_equal(cpu[1], card[1])
    assert [len(part) for part in court_mapper.clear_pairs_card(a, b[:1], "cpu")] == [0, 0]


def test_a_failing_card_hands_the_matching_back_to_the_cpu(monkeypatch, capsys):
    monkeypatch.setitem(court_mapper._card, "use", True)
    monkeypatch.setattr(config, "device", lambda: "cuda:0")
    monkeypatch.setattr(court_mapper, "clear_pairs_card",
                        lambda *args: (_ for _ in ()).throw(RuntimeError("CUDA error: device lost")))
    rng = np.random.default_rng(2)
    a = rng.integers(0, 256, (40, 128)).astype(np.float32)
    in_a, in_b = court_mapper.clear_pairs(a, a)
    assert np.array_equal(in_a, np.arange(40)) and np.array_equal(in_b, np.arange(40))
    assert court_mapper._card["use"] is False and "using the CPU" in capsys.readouterr().out


def court_picture(shift=0.0, zoom=1.0):
    rng = np.random.default_rng(3)
    base = cv2.GaussianBlur(rng.integers(0, 256, (540, 960, 3)).astype(np.uint8), (0, 0), 3)
    M = np.float32([[zoom, 0, shift - (zoom - 1) * 480], [0, zoom, -(zoom - 1) * 270]])
    return cv2.warpAffine(base, M, (960, 540), borderMode=cv2.BORDER_REFLECT)


def test_the_still_camera_shortcut_is_off_unless_asked_for_and_sees_a_move(monkeypatch):
    monkeypatch.delenv("HOOPS_COURT_STILL", raising=False)
    assert court_mapper.use_still() is False                        # same results first
    monkeypatch.setenv("HOOPS_COURT_STILL", "1")
    assert court_mapper.use_still() is True
    anchor = court_mapper.small_grey(court_picture())
    walking = court_picture()
    cv2.rectangle(walking, (300, 200), (340, 320), (20, 20, 200), -1)       # a player walked in; the camera stood
    assert court_mapper.still_camera(anchor, court_mapper.small_grey(walking), 960)
    assert court_mapper.still_camera(anchor, anchor.copy())
    assert not court_mapper.still_camera(anchor, court_mapper.small_grey(court_picture(shift=6)), 960)     # a turn
    assert not court_mapper.still_camera(anchor, court_mapper.small_grey(court_picture(zoom=1.03)), 960)   # a zoom
    assert not court_mapper.still_camera(None, anchor)


@pytest.fixture
def tiny_video(tmp_path):
    """A 30-frame video whose frame number can be read back from its brightness (8 x the number)."""
    path = tmp_path / "tiny.mp4"
    writer = subprocess.Popen([config.ffmpeg_path(), "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
                               "-s", "64x48", "-r", "24", "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p",
                               str(path)], stdin=subprocess.PIPE)
    for number in range(30):
        writer.stdin.write(np.full((48, 64), 8 * number, np.uint8).tobytes())
    writer.stdin.close()
    assert writer.wait() == 0
    return path


def frame_number(picture):
    return round(float(picture.mean()) / 8)


def test_the_background_reader_hands_over_the_wanted_frames_in_order(tiny_video):
    wanted = set(range(0, 30, 3))
    got = list(frame_reader.read(tiny_video, wanted))
    assert [index for index, _ in got] == sorted(wanted)
    assert [frame_number(picture) for _, picture in got] == sorted(wanted)           # each is the frame it says it is
    # the same pictures as reading the video the old way
    capture = cv2.VideoCapture(str(tiny_video), cv2.CAP_FFMPEG)
    for index in range(7):
        ok, picture = capture.read()
        if index in wanted:
            assert np.array_equal(picture, dict(got)[index])
    capture.release()
    # a video shorter than what is asked for: it stops where the video stops
    assert [index for index, _ in frame_reader.read(tiny_video, {27, 29, 40, 90})] == [27, 29]
    assert list(frame_reader.read(tiny_video, set())) == []
    # stopping early does not hang, and a small waiting room does not lose frames
    reader = frame_reader.read(tiny_video, set(range(30)), ahead=1)
    assert next(reader)[0] == 0 and next(reader)[0] == 1
    reader.close()
    assert [index for index, _ in frame_reader.read(tiny_video, set(range(30)), ahead=1)] == list(range(30))


def test_the_top_down_video_can_be_left_out_and_the_stage_is_still_done(tmp_path, monkeypatch):
    import main
    import tactical_view
    data, out = tmp_path / "data", tmp_path / "out"
    data.mkdir(), out.mkdir()
    monkeypatch.setattr(config, "data_dir", lambda video: data)
    monkeypatch.setattr(config, "output_dir", lambda video: out)
    monkeypatch.delenv("HOOPS_SKIP_TOPDOWN_VIDEO", raising=False)
    assert tactical_view.video_wanted() is True                     # made unless asked not to
    assert out / "tactical.mp4" in main.stage_files("clips/g.mp4", "tactical")[1]
    monkeypatch.setenv("HOOPS_SKIP_TOPDOWN_VIDEO", "1")
    assert tactical_view.video_wanted() is False
    monkeypatch.setattr(tactical_view, "require_inputs", lambda video: None)
    monkeypatch.setattr(tactical_view, "write_positions", lambda video: ({"frames": []}, {}))
    monkeypatch.setattr(tactical_view, "print_positions_summary", lambda *args: None)
    monkeypatch.setattr(tactical_view, "render", lambda *args: pytest.fail("the video was made"))
    tactical_view.run("clips/g.mp4")
    assert (out / tactical_view.SKIPPED_NOTE).exists()
    # The note travels with the results, so the stage is done on the laptop too, where the switch is not set.
    monkeypatch.delenv("HOOPS_SKIP_TOPDOWN_VIDEO")
    assert main.stage_files("clips/g.mp4", "tactical")[1] == [data / "positions.json"]
    # Once the video is there it counts again, note or no note.
    (out / "tactical.mp4").write_bytes(b"x")
    assert out / "tactical.mp4" in main.stage_files("clips/g.mp4", "tactical")[1]
    notebook = (ROOT / "colab" / "process_games.ipynb").read_text(encoding="utf-8")
    assert "TOP_DOWN_VIDEO = True" in notebook and "--no-topdown-video" in notebook
