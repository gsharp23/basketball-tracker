"""Model upgrades, items 1 and 2: pictures 1280 wide on Colab (640 stays on the laptop), and yolov8m as the Colab
base model while the laptop keeps yolov8n. Everything happens in temp folders; no model is loaded.
Run:  python -m pytest -q tests --ignore=tests/test_click_page_close.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import colab_worker      # noqa: E402
import config            # noqa: E402
import detect_track      # noqa: E402
import model_score       # noqa: E402
from training_fixture import build, training   # noqa: E402,F401


# ---------------------------------------------------------------- item 1: picture size

def test_colab_and_laptop_sizes():
    assert config.COLAB_IMGSZ == 1280 and config.LAPTOP_IMGSZ == 640
    assert detect_track.PICTURE_SIZE == 640


def test_run_size_takes_imgsz_then_the_card(tmp_path):
    model = tmp_path / "detector_v1.pt"
    model.write_bytes(b"x")
    assert detect_track.run_size(model) == 640                  # no card: the laptop size
    assert detect_track.run_size(model, 1280) == 1280           # the Colab worker's --imgsz
    (tmp_path / "detector_v1.json").write_text(json.dumps({"picture_size": 960}))
    assert detect_track.run_size(model) == 960
    assert detect_track.run_size(model, 99999) == 960           # nonsense is ignored


def test_the_worker_runs_main_at_the_colab_size():
    command = colab_worker.pipeline_command("clips/game.mp4")
    assert command[-2:] == ["--imgsz", str(config.COLAB_IMGSZ)]


def test_a_build_carries_imgsz_and_model_score_reads_it_back(training):
    info = build()
    assert info["imgsz"] == 1280 and info["base_model"] == config.COLAB_BASE_MODEL
    saved = json.loads((training / "versions" / f"v{info['number']}" / "version.json").read_text())
    assert saved["imgsz"] == 1280
    model = training.parent / "models" / "detector_v1.pt"
    model.write_bytes(b"x")
    assert model_score.scoring_size(saved, model) == 1280


def test_an_old_version_keeps_scoring_at_640(tmp_path):
    model = tmp_path / "detector_v1.pt"
    model.write_bytes(b"x")
    assert model_score.scoring_size({"built": "2026-10-01"}, model) == 640


def test_the_notebook_trains_and_scores_at_1280():
    notebook = json.loads((ROOT / "colab" / "train_detector.ipynb").read_text())
    code = "".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert "PICTURE_SIZE = 1280" in code
    assert "imgsz=PICTURE_SIZE" in code
    first = "".join(notebook["cells"][0]["source"])
    assert "doubles the training time" in first
