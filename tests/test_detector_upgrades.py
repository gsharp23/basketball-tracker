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


# ---------------------------------------------------------------- item 2: the base models

def test_config_has_both_base_models():
    assert config.LAPTOP_MODEL == "yolov8n.pt" and config.COLAB_BASE_MODEL == "yolov8m.pt"
    assert config.YOLOV8N_MODEL.name == config.LAPTOP_MODEL


def test_the_laptop_never_falls_back_to_the_colab_model(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(config, "PLAYER_MODEL", tmp_path / "player_detector.pt")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.delenv("HOOPS_ON_COLAB", raising=False)
    assert detect_track.detector_for_run().name == "player_detector.pt"      # missing: detect stops with a message
    monkeypatch.setenv("HOOPS_ON_COLAB", "1")
    assert detect_track.detector_for_run().name == config.COLAB_BASE_MODEL    # Colab: the base model instead
    (tmp_path / "player_detector.pt").write_bytes(b"x")
    assert detect_track.detector_for_run().name == "player_detector.pt"      # a real detector always wins


def test_nothing_on_the_laptop_path_names_the_medium_model():
    """Only config.py holds the name; the laptop's detect, label assist and Try on a clip never load it."""
    for name in ("detect_track.py", "training_versions.py", "training_data.py", "api_models.py", "jersey_id.py"):
        assert "yolov8m.pt" not in (ROOT / "src" / name).read_text(), name
    source = (ROOT / "src" / "training_versions.py").read_text()
    try_model = source[source.index("def try_model"):source.index("def nice_hours")]
    assert "COLAB_BASE_MODEL" not in try_model


def test_base_model_classes_map_to_ours():
    assert detect_track.class_numbers({0: "person", 32: "sports ball"}) == {"Player": 0, "Ref": None, "Ball": 32, "Hoop": None}


def test_the_models_list_says_the_base_and_the_size():
    import api_models
    card = {"trained": "2026-11-29", "base": "fresh", "base_model": "yolov8m.pt", "picture_size": 1280, "imgsz": 1280}
    assert api_models.models_list_label("v4", card) == "v4 · from yolov8m · 1280 px"
    assert api_models.models_list_label("v3", {"trained": "x", "base": "fresh", "picture_size": 1280}) == "v3 · 1280 px"


def test_the_training_notebook_starts_from_the_colab_base_with_a_quarter_batch():
    notebook = json.loads((ROOT / "colab" / "train_detector.ipynb").read_text())
    code = "".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert f'FRESH_MODEL = "{config.COLAB_BASE_MODEL}"' in code
    assert "BATCH // 4" in code and '"base_model"' in code
